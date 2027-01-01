"""Check recovery without running a lab or waiting for a network connection."""

import os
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
                               (True, "upload"), (True, "retry"), (True, "killed"), (True, "compile"),
                               (True, "expired"), (True, "unsuffixed"), (True, "missing_archive_dir"),
                               (True, "worktree"), (True, "empty"), (True, "not_executable"), (True, "symlink"),
                               (True, "wrapper_update"), (True, "invalid_wrapper")):
            with self.subTest(archived=archived, busy=busy), TemporaryDirectory() as directory:
                root = Path(directory)
                tools = root / ".local/share/coagulate/bin"
                tools.mkdir(parents=True)
                for name, command in {
                    "git": 'case "$*" in *--show-toplevel*) pwd;; archive*) tar -C archive -cf - .;; *) echo 12345678;; esac',
                    "blood": """
                        set -eu
                        echo "$PWD" >> "$HOME/builds"
                        if [[ "$BUSY" == compile ]]; then exit 1; fi
                        if [[ "$BUSY" == killed || "$BUSY" == expired ||
                              ( "$BUSY" == retry && ! -f "$HOME/first" ) ]]; then
                            touch "$HOME/first"
                            echo partial > "$4"
                            exit 137
                        fi
                        test ! -e "$4"
                        echo candidate > "$4"
                        if [[ "$BUSY" == empty ]]; then : > "$4"; fi
                        if [[ "$BUSY" != not_executable ]]; then chmod +x "$4"; fi
                        if [[ "$BUSY" == symlink ]]; then
                            mv "$4" "$HOME/external"
                            ln -s "$HOME/external" "$4"
                        fi
                        printf 'exit 99\n' >> "$HOME/launcher.sh"
                        echo 'raise SystemExit(98)' > "$HOME/harness/diff/parity_collect.py"
                        if [[ "$BUSY" == wrapper_update ]]; then
                            echo 'exit 97' > "$HOME/.local/share/coagulate/bin/x570-run"
                        fi
                    """,
                    "date": """
                        if [[ "$BUSY" == expired && -e "$HOME/first" && "$1" == +%s ]]; then
                            echo 9999999999
                        else
                            exec /usr/bin/date "$@"
                        fi
                    """,
                    "x570-run": """
                        set -eu
                        mkdir -p "$HOME/$5" "$HOME/locks"
                        cp "$HOME"/.cache/coagulate/scratch/harness/parity-cycle/*/source.tar "$HOME/$5/"
                        test "$X570_MIRROR_SUFFIX" = "cycle-${5##*/}"
                        if [[ "$BUSY" == missing_archive_dir ]]; then mv "$HOME/$5" "$HOME/displaced"; fi
                        mirror="$HOME/Work/worktrees/coagulate/harness"
                        if [[ "$BUSY" != unsuffixed ]]; then mirror+="-$X570_MIRROR_SUFFIX"; fi
                        mkdir -p "$mirror"
                        cd "$mirror"
                        touch marker
                        if [[ "$BUSY" == worktree ]]; then touch .git; fi
                        if [[ "$BUSY" == edge || "$BUSY" == spawn ]]; then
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
                if busy == "invalid_wrapper":
                    (tools / "x570-run").write_text('echo "unterminated')
                wrapper = (tools / "x570-run").read_bytes()
                shutil.copyfile(Path(parity_collect.__file__).with_name("parity_cycle.sh"), script)
                result = subprocess.run(["bash", script], cwd=root, timeout=10,
                                        env={"HOME": str(root), "PATH": "/usr/bin:/bin", "MISE_QUIET": "1", "BUSY": busy})
                run, = (root / ".cache/coagulate/scratch/harness/parity-cycle").glob("*-12345678")
                if busy == "invalid_wrapper":
                    self.assertEqual(result.returncode, 2)
                    for name in ("builds", "transfers", "started"):
                        self.assertFalse((root / name).exists())
                    continue
                attempts = 2 if busy in ("retry", "killed") else 1
                self.assertEqual((root / "builds").read_text().splitlines(), [str(run / "source")] * attempts)
                expected = {"upload": 23, "edge": 75, "spawn": 75, "killed": 137, "compile": 1, "expired": 124,
                            "unsuffixed": 1, "missing_archive_dir": 1, "worktree": 1,
                            "empty": 1, "not_executable": 1, "symlink": 1}
                self.assertEqual(result.returncode, expected.get(busy, 0))
                mirrors = root / "Work/worktrees/coagulate"
                isolated = mirrors / f"harness-cycle-{run.name}"
                if busy == "worktree":
                    self.assertTrue((isolated / "marker").exists())
                else:
                    self.assertFalse(isolated.exists())
                if busy == "unsuffixed":
                    self.assertTrue((mirrors / "harness/marker").exists())
                self.assertEqual((root / "started").exists(), busy not in expected)
                if busy in ("empty", "not_executable", "symlink"):
                    self.assertIn("Expected a nonempty executable file", (run / "build.log").read_text())
                    self.assertFalse((run / "source.tar").exists())
                if busy in ("killed", "compile", "expired", "empty", "not_executable", "symlink"):
                    self.assertFalse((root / "transfers").exists())
                    self.assertFalse((run / "published").exists())
                    continue
                if busy in expected:
                    self.assertFalse((run / "published").exists())
                    self.assertEqual(len((root / "transfers").read_text().splitlines()), 1)
                    continue
                self.assertTrue((run / "published").exists())
                if busy == "wrapper_update":
                    self.assertEqual((run / "x570-run").read_bytes(), wrapper)
                    self.assertFalse((run / "source/x570-run").exists())
                self.assertEqual((run / "source" / helper).exists(), bool(archived))
                self.assertEqual((run / helper.name).exists(), archived is not True)
                if archived == "old":
                    self.assertEqual((run / "source" / helper).read_text(), "raise SystemExit(99)")
                upload, download = (root / "transfers").read_text().splitlines()
                self.assertIn("source.tar", upload)
                self.assertIn("results/latest.json", download)
                self.assertIn("results/sample.json", download)


@unittest.skipUnless(shutil.which("rsync"), "requires rsync")
class TransferContentsTest(unittest.TestCase):
    def test_disconnect_waits_for_remote_latest_despite_stale_local_report(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        local, remote = root / "local", root / "remote"
        local.mkdir()
        results = remote / "results"
        results.mkdir(parents=True)
        (local / "latest.json").write_text("old")
        (results / "sample.json").write_text("sample")
        run = subprocess.run
        codes = []

        def local_rsync(command, **options):
            result = run([arg.removeprefix("hedi@x570:") for arg in command], capture_output=True, **options)
            codes.append(result.returncode)
            return result

        sleep = parity_collect.time.sleep

        def finish_report(seconds):
            # The patch replaces time.sleep for subprocess.run's own wait loop too.
            if seconds != 60:
                return sleep(seconds)
            self.assertEqual(codes, [23])
            self.assertEqual((local / "latest.json").read_text(), "old")
            (results / "latest.json").write_text("new")

        with (patch.object(parity_collect.subprocess, "run", side_effect=local_rsync),
              patch.object(parity_collect.time, "sleep", side_effect=finish_report)):
            self.assertEqual(parity_collect.collect(local, remote, 255, float("inf")), 0)
        self.assertEqual(codes, [23, 0])
        self.assertEqual((local / "latest.json").read_text(), "new")
        self.assertEqual((local / "sample.json").read_text(), "sample")

    def test_equal_sizes_and_timestamps_do_not_hide_stale_files(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        local, remote = root / "local", root / "remote"
        local.mkdir()
        (remote / "results").mkdir(parents=True)
        pairs = [(local / "source.tar", remote / "source.tar")]
        pairs.extend((remote / "results" / name, local / name) for name in ("latest.json", "sample.json"))
        for source, target in pairs:
            source.write_bytes(b"current")
            target.write_bytes(b"expired")
            for path in (source, target):
                os.utime(path, (1000, 1000))

        run = subprocess.run

        def local_rsync(command, **options):
            return run([arg.removeprefix("hedi@x570:") for arg in command], **options)

        with patch.object(parity_collect.subprocess, "run", side_effect=local_rsync):
            self.assertEqual(parity_collect.upload(local, remote, float("inf")), 0)
            self.assertEqual(parity_collect.collect(local, remote, 0, float("inf")), 0)
        for source, target in pairs:
            self.assertEqual(target.read_bytes(), source.read_bytes())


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
            self.assertEqual(call.args[0], ["rsync", "--mkpath", "--timeout=60", "-a", "--checksum",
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
            self.assertEqual(attempt.args[0], ["rsync", "--timeout=60", "-a", "--checksum",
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
