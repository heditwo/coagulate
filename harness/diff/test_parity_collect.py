"""Check recovery without running a lab or waiting for a network connection."""

from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.diff import parity_collect


class LauncherTest(unittest.TestCase):
    def test_transfer_helper_stays_separate_from_the_pinned_source(self):
        for archived, busy in ((False, ""), (True, ""), ("old", ""), (True, "edge"), (True, "spawn"),
                               (True, "upload")):
            with self.subTest(archived=archived, busy=busy), TemporaryDirectory() as directory:
                root = Path(directory)
                tools = root / ".local/share/coagulate/bin"
                tools.mkdir(parents=True)
                for name, command in {
                    "git": 'case "$*" in *--show-toplevel*) pwd;; archive*) tar -C archive -cf - .;; *) echo 12345678;; esac',
                    "blood": """
                        set -eu
                        touch "$4"
                        printf 'exit 99\n' >> "$HOME/launcher.sh"
                        echo 'raise SystemExit(98)' > "$HOME/harness/diff/parity_collect.py"
                    """,
                    "x570-run": """
                        set -eu
                        mkdir -p "$HOME/$5" "$HOME/locks"
                        cp "$HOME"/.cache/coagulate/scratch/harness/parity-cycle/*/source.tar "$HOME/$5/"
                        if [[ -n "$BUSY" ]]; then
                            exec 7>>"$HOME/locks/compose-coagulate-harness-$BUSY.lock"
                            flock -n 7
                            exec "${@:1:7}" "$(($(date +%s) + 1))"
                        fi
                        exec "$@"
                    """,
                    "rsync": 'echo "$*" >> "$HOME/transfers"; if [[ "$BUSY" == upload ]]; then exit 23; fi',
                }.items():
                    executable = tools / name
                    executable.write_text("#!/bin/bash\n" + command + "\n")
                    executable.chmod(0o755)
                source = root / "archive"
                (source / "tools/codegen").mkdir(parents=True)
                (source / "tools/codegen/gen.py").touch()
                (source / "harness/diff").mkdir(parents=True)
                (source / "harness/diff/orchestrate.py").write_text(
                    'from pathlib import Path\ndef lock_folder(): return Path.home() / "locks"\n')
                (source / "harness/diff/parity_cycle.py").write_text(
                    'from pathlib import Path\nPath.home().joinpath("started").touch()\n')
                (source / "harness/diff/parity_publish.py").write_text(
                    'from pathlib import Path\nPath("../published").touch()\n')
                (root / "harness/diff").mkdir(parents=True)
                helper = Path("harness/diff/parity_collect.py")
                shutil.copyfile(parity_collect.__file__, root / helper)
                if archived == "old":
                    (source / helper).write_text("raise SystemExit(99)")
                elif archived:
                    shutil.copyfile(parity_collect.__file__, source / helper)
                script = root / "launcher.sh"
                shutil.copyfile(Path(parity_collect.__file__).with_name("parity_cycle.sh"), script)
                result = subprocess.run(["bash", script], cwd=root, timeout=10,
                                        env={"HOME": str(root), "PATH": "/usr/bin:/bin", "MISE_QUIET": "1", "BUSY": busy})
                run, = (root / ".cache/coagulate/scratch/harness/parity-cycle").glob("*-12345678")
                self.assertEqual(result.returncode, 23 if busy == "upload" else 75 if busy else 0)
                self.assertEqual((root / "started").exists(), not busy)
                if busy:
                    self.assertFalse((run / "published").exists())
                    self.assertEqual(len((root / "transfers").read_text().splitlines()), 1)
                    continue
                self.assertTrue((run / "published").exists())
                self.assertEqual((run / "source" / helper).exists(), bool(archived))
                self.assertEqual((run / helper.name).exists(), archived is not True)
                if archived == "old":
                    self.assertEqual((run / "source" / helper).read_text(), "raise SystemExit(99)")
                upload, download = (root / "transfers").read_text().splitlines()
                self.assertIn("source.tar", upload)
                self.assertIn("results/latest.json", download)
                self.assertIn("results/sample.json", download)


class CollectionTest(unittest.TestCase):
    def setUp(self):
        self.transfer = self.enterContext(patch.object(parity_collect.subprocess, "run"))
        self.clock = self.enterContext(patch.object(parity_collect, "time"))
        self.clock.time.return_value = 100

    def collect(self, status):
        return parity_collect.collect(Path("run"), "archive", status, 200)

    def test_upload_retries_only_the_pinned_archive_until_the_deadline(self):
        self.clock.time.side_effect = [100, 100, 110, 170]
        self.transfer.side_effect = [subprocess.CompletedProcess([], code) for code in (255, 0)]
        self.assertEqual(parity_collect.upload(Path("run"), "archive", 200), 0)
        self.clock.sleep.assert_called_once_with(60)
        self.assertEqual([call.kwargs["timeout"] for call in self.transfer.call_args_list], [90, 30])
        for call in self.transfer.call_args_list:
            self.assertEqual(call.args[0], ["rsync", "--mkpath", "--timeout=60", "-a",
                                            "run/source.tar", "hedi@x570:archive/"])

    def test_expired_upload_never_starts(self):
        self.assertEqual(parity_collect.upload(Path("run"), "archive", 100), 30)
        self.transfer.assert_not_called()

    def test_disconnect_waits_for_both_reports_without_restarting(self):
        self.transfer.side_effect = [subprocess.CompletedProcess([], code) for code in (255, 23, 0)]
        self.assertEqual(self.collect(255), 0)
        self.assertEqual(self.clock.sleep.call_count, 2)
        self.assertEqual(self.transfer.call_count, 3)
        for attempt in self.transfer.call_args_list:
            self.assertEqual(attempt.args[0], ["rsync", "--timeout=60", "-a",
                             "hedi@x570:archive/results/latest.json", "hedi@x570:archive/results/sample.json", "run/"])

    def test_lab_failure_and_incomplete_success_do_not_retry(self):
        self.assertEqual(self.collect(1), 1)
        self.transfer.assert_not_called()
        self.transfer.return_value.returncode = 23
        self.assertEqual(self.collect(0), 23)
        self.clock.sleep.assert_not_called()

    def test_timeout_after_success_has_short_retry_window(self):
        self.transfer.side_effect = subprocess.TimeoutExpired("rsync", 90)
        self.clock.time.side_effect = [100, 100, 190, 250, 340]
        self.assertEqual(self.collect(0), 30)
        self.clock.sleep.assert_called_once_with(60)

    def test_disconnect_stops_before_next_cycle(self):
        self.clock.time.return_value = 2900
        self.assertEqual(self.collect(255), 30)
        self.transfer.assert_not_called()
        self.clock.sleep.assert_not_called()

    def test_last_transfer_uses_only_the_remaining_budget(self):
        self.clock.time.side_effect = [2800, 2820, 2880, 2900]
        self.transfer.side_effect = [subprocess.CompletedProcess([], 23), subprocess.TimeoutExpired("rsync", 20)]
        self.assertEqual(self.collect(255), 30)
        self.assertEqual([attempt.kwargs["timeout"] for attempt in self.transfer.call_args_list], [90, 20])
        self.clock.sleep.assert_called_once_with(60)

    def test_delayed_retry_preserves_last_failure_without_starting_another_transfer(self):
        self.clock.time.side_effect = [2800, 2810, 2901]
        self.transfer.return_value.returncode = 255
        self.assertEqual(self.collect(255), 255)
        self.transfer.assert_called_once()
