"""Client launcher checks without downloads or Docker."""

import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from harness.project_lock import lock_project


class ClientLauncherTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        python = self.root / "python3"
        python.write_text("""#!/bin/bash
if [[ "$1" == -c && "$2" == *lock_folder* ]]; then
    exec "$REAL_PYTHON" "$@"
fi
if [[ "$1 $2" == "-m harness.vanilla_client.fetch" ]]; then
    flock -n "$COAGULATE_LOCK_DIR/compose-client-test.lock" true && exit 43
    exit 42
fi
exit 44
""")
        python.chmod(0o755)

    def launch(self, expected, **settings):
        env = {"HOME": str(self.root), "COAGULATE_LOCK_DIR": str(self.root),
               "CLIENT_PROJECT": "client-test", "REAL_PYTHON": sys.executable,
               "PATH": f"{self.root}:{os.defpath}", **settings}
        result = subprocess.run(["bash", Path(__file__).with_name("run.sh")], env=env,
                                capture_output=True, timeout=5)
        self.assertEqual(result.returncode, expected, result.stderr)

    def test_invalid_inputs_stop_before_fetch(self):
        for value in ("java-ref java-ref", "unknown", " ", "*", "coagulate:java-ref", "-q"):
            with self.subTest(servers=value):
                self.launch(2, CLIENT_SERVERS=value)
        for project in ("coagulate-lab", "../client", "Invalid"):
            with self.subTest(project=project):
                self.launch(2, CLIENT_PROJECT=project)

    def test_switches_are_validated_before_fetch(self):
        switches = ("CLIENT_TRACE", "CLIENT_SELF", "CLIENT_SEEDED", "CLIENT_BUILD_COAGULATE", "KEEP_LAB")
        for switch in switches:
            for value in ("true", "2", "0 "):
                with self.subTest(switch=switch, value=value):
                    self.launch(2, **{switch: value})
        for value in ("0", "1"):
            self.launch(42, **dict.fromkeys(switches, value))

    def test_session_is_validated_before_fetch(self):
        for value in ("smoke", "walk"):
            self.launch(42, CLIENT_SESSION=value, CLIENT_SELF="1")
        for value in ("Walk", "walk ", "0", "walk smoke"):
            self.launch(2, CLIENT_SESSION=value)

    def test_project_lock_precedes_fetch_and_releases_on_failure(self):
        with lock_project("client-test", self.root):
            self.launch(75)
        for servers in ("java-ref", "coagulate", "java-ref coagulate", "coagulate\njava-ref"):
            with self.subTest(servers=servers):
                self.launch(42, CLIENT_SERVERS=servers)
        self.launch(42, CLIENT_SELF="1")
        with lock_project("client-test", self.root):
            pass

    def test_failed_setup_and_cleanup(self):
        for failure, expected in (("render", 11), ("rm", 12), ("volume", 13), ("down", 1),
                                  ("volume down", 13), ("", 0), ("warning", 1), ("blank", 1),
                                  ("other", 1), ("stderr", 0), ("proxy", 0), ("proxy-stop", 1),
                                  ("proxy-log", 1), ("proxy-rm", 1), ("proxy-move", 1), ("proxy-extra", 1)):
            with self.subTest(failure=failure), TemporaryDirectory() as tmp:
                root = Path(tmp)
                script = root / "harness/vanilla_client/run.sh"
                script.parent.mkdir(parents=True)
                script.write_bytes(Path(__file__).with_name("run.sh").read_bytes())
                helper = Path(__file__).parents[1] / "compose_log.py"
                (root / "harness/compose_log.py").write_bytes(helper.read_bytes())
                (root / "server.properties").write_text("online-mode=false\n")
                traced = failure.startswith("proxy")
                if failure == "proxy-move":
                    (root / "mv").write_text("#!/bin/bash\nexit 15\n")
                    (root / "mv").chmod(0o755)
                env = {"HOME": tmp, "PATH": f"{tmp}:{os.defpath}", "CLIENT_SERVERS": "java-ref",
                       "CLIENT_TRACE": "1" if traced else "0",
                       "COAGULATE_CACHE": tmp, "FAIL": failure, "MISE_QUIET": "1"}
                result = subprocess.run(["bash", "-c", """
python3() {
    case "$*" in
        *lock_folder*) echo "$HOME" ;;
        *config.render*) echo "$HOME"; if [[ $FAIL == render ]]; then return 11; fi ;;
        *harness.compose_log*) command python3 "$@" ;;
        *vanilla_client.summary*) echo "summary $4" >> "$HOME/calls"; return "$4" ;;
        *) echo fixture ;;
    esac
}
docker() {
    echo "$*" >> "$HOME/calls"
    case "$*" in
        *" rm -sfv "*) if [[ $FAIL == rm ]]; then return 12; fi ;;
        "volume rm "*) if [[ $FAIL == *volume* ]]; then return 13; fi ;;
        *" down -v") if [[ $FAIL == *down* ]]; then return 14; fi ;;
        *" up "*" proxy-java-ref")
            mkdir -p "$COAGULATE_TRACE_DIR/java-ref"
            if [[ $FAIL == proxy-extra ]]; then echo extra > "$COAGULATE_TRACE_DIR/extra.jsonl"; fi
            echo recording > "$COAGULATE_TRACE_DIR/java-ref/session.jsonl" ;;
        *" stop "*" proxy-java-ref") if [[ $FAIL == proxy-stop ]]; then return 16; fi ;;
        *" logs "*" proxy-java-ref") if [[ $FAIL == proxy-log ]]; then return 17; fi ;;
        *" rm -sf proxy-java-ref") if [[ $FAIL == proxy-rm ]]; then return 18; fi ;;
        *" logs "*)
            case "$FAIL" in
                warning) echo "WARN[0000] Compose warning" >&2 ;;
                blank) echo "java-ref-1  |  " ;;
                other) echo "coagulate-1  | output" ;;
                stderr) echo "java-ref-1  | output" >&2 ;;
                *) echo "java-ref-1  | output" ;;
            esac ;;
    esac
}
export -f python3 docker
bash "$1"
""", "test", script], env=env, capture_output=True, timeout=5)
                self.assertEqual(result.returncode, expected, result.stderr)
                calls = root / "calls"
                if failure == "render":
                    self.assertFalse(calls.exists())
                    continue
                text = calls.read_text()
                self.assertEqual(text.count(" down -v"), 1)
                started = failure not in ("rm", "volume", "volume down")
                self.assertEqual(" up " in text, started)
                self.assertEqual("summary" in text, started)
                if started:
                    self.assertTrue(text.endswith(f"summary {expected}\n"))
                    lane = root / "scratch/harness/client-runs/latest/java-ref"
                    self.assertEqual((lane / "server-log-error.txt").exists(), failure in ("warning", "blank", "other"))
                if traced:
                    folder = "proxy/java-ref" if failure == "proxy-move" else "traces"
                    self.assertEqual((lane / folder / "session.jsonl").read_text(), "recording\n")
                    if failure == "proxy-extra":
                        self.assertEqual((lane / "proxy/extra.jsonl").read_text(), "extra\n")
