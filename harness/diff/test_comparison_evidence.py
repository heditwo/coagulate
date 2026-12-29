"""Regression controls for the runner evidence consumed by compare_scenario."""

import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness.diff import canon, compare_runs, orchestrate


def result(server):
    return {
        "scenario": "demo", "server": server, "started": 1.0, "finished": 4.0, "error": None,
        "bots": {},
        "steps": [{"step": 0, "phase": "steps", "kind": "rcon", "input": "list",
                   "start": 2.0, "end": 3.0, "output": "No players"}],
    }


class ComparisonEvidenceTest(unittest.TestCase):
    def test_only_startup_failures_can_have_current_container_logs(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        source = root / "demo.json"
        source.write_text(json.dumps({"steps": []}))
        args = SimpleNamespace(scenarios=[str(source)], servers="coagulate",
                               self=False, lab_profile=None, verbose=False)
        for failure in ("rm", "up", "timeout"):
            out = root / failure
            lane = out / "demo/coagulate"
            calls = []

            def compose(*command, **options):
                calls.append(command[0])
                if failure == "timeout" and command[0] == "rm":
                    raise subprocess.TimeoutExpired(command, 5)
                if command[0] == failure:
                    raise RuntimeError(f"{failure} failed")
                if command[0] == "logs":
                    options["log_file"].write(b"CURRENT" if "up" in calls else b"PREVIOUS")

            with (self.subTest(failure=failure), patch.object(orchestrate, "compose", side_effect=compose),
                  patch.object(orchestrate.render, "render", return_value="test"),
                  patch.object(orchestrate.subprocess, "run", return_value=subprocess.CompletedProcess([], 1))):
                if failure == "timeout":
                    with self.assertRaises(subprocess.TimeoutExpired):
                        orchestrate.run_locked(args, str(out), {})
                    self.assertNotIn("logs", calls)
                    continue
                self.assertEqual(orchestrate.run_locked(args, str(out), {}), 1)
                self.assertIn(f"{failure} failed", json.loads((lane / "result.json").read_text())["error"])
                if failure == "rm":
                    self.assertNotIn("logs", calls)
                    self.assertFalse((lane / "server.log").exists())
                else:
                    self.assertEqual((lane / "server.log").read_bytes(), b"CURRENT")

    def test_server_logs_are_saved_before_each_lane_is_replaced(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        source = root / "demo.json"
        source.write_text(json.dumps({"steps": [], "reference_runs": 2}))
        out = root / "out"
        args = SimpleNamespace(scenarios=[str(source)], servers="java-ref,coagulate",
                               self=False, lab_profile=None, verbose=False)
        labels = ["java-ref", "java-ref-2", "coagulate"]
        calls = []

        def start(server, env):
            calls.append(("start", server))
            if len(calls) == 3:
                raise RuntimeError("startup failed")

        def compose(*command, **options):
            if command[0] == "logs":
                calls.append(("log", command[-1]))
                options["log_file"].write(f"log {len(calls)}".encode())
            elif "diff-runner" in command:
                lane = out / "demo" / Path(command[-1]).name
                lane.mkdir()
                data = result(lane.name)
                if lane.name == "coagulate":
                    data["steps"][0]["error"] = "lost connection"
                (lane / "result.json").write_text(json.dumps(data))
                return subprocess.CompletedProcess(command, 0)

        with (patch.object(orchestrate, "fresh_server", side_effect=start),
              patch.object(orchestrate, "compose", side_effect=compose),
              patch.object(orchestrate.render, "render", return_value="test"),
              patch.object(orchestrate, "collect_traces"),
              patch.object(orchestrate.subprocess, "run", return_value=subprocess.CompletedProcess([], 1))):
            self.assertEqual(orchestrate.run_locked(args, str(out), {}), 1)
        self.assertEqual(calls, [(action, server) for server in ("java-ref", "java-ref", "coagulate")
                                 for action in ("start", "log")])
        for number, label in enumerate(labels, 1):
            self.assertEqual((out / "demo" / label / "server.log").read_text(), f"log {number * 2}")

    def test_log_timeout_retains_partial_output_after_deadline(self):
        lane = Path(self.enterContext(TemporaryDirectory())) / "coagulate"
        env = {"COAGULATE_CYCLE_DEADLINE": "1"}

        def timeout(command, **options):
            self.assertEqual(command, ["docker", "compose", "logs", "--no-color", "coagulate"])
            self.assertEqual(options["timeout"], 15)
            self.assertIs(options["env"], env)
            options["stdout"].write(b"partial")
            raise subprocess.TimeoutExpired(command, 15)

        with (patch.object(orchestrate, "ensure_rcon_password"),
              patch.object(orchestrate.subprocess, "run", side_effect=timeout)):
            orchestrate.save_server_log(lane, "coagulate", env)
        self.assertEqual((lane / "server.log").read_bytes(), b"partial")
        self.assertIn("timed out", (lane / "server-log-error.txt").read_text())

    def test_reference_volume_failure_stops_before_startup(self):
        env = {"COMPOSE_PROJECT_NAME": "test-cycle", "DOCKER_CONTEXT": "test"}
        with (patch.object(orchestrate, "compose") as compose,
              patch.object(orchestrate, "project_name", return_value="test-cycle"),
              patch.object(orchestrate.subprocess, "run") as remove):
            remove.return_value.returncode = 1
            remove.return_value.stderr = b"volume is in use"
            with self.assertRaisesRegex(RuntimeError, "test-cycle_java-data .*volume is in use"):
                orchestrate.fresh_server("java-ref", env)
            compose.assert_called_once_with("rm", "-sfv", "java-ref", env=env)
            self.assertEqual(remove.call_args.args[0], ["docker", "volume", "rm", "-f", "test-cycle_java-data"])
            self.assertIs(remove.call_args.kwargs["env"], env)
            remove.return_value.returncode = 0
            orchestrate.fresh_server("java-ref", env)
            self.assertEqual(compose.call_args.args, ("up", "-d", "--wait", "java-ref"))
            orchestrate.fresh_server("coagulate", env)
            self.assertEqual(remove.call_count, 2)

    def test_packet_fields_preserve_json_types_and_missing_keys(self):
        def trace(payload):
            return canon.Canonical([canon.Event(0, "s2c", "play", "test", payload, 1)])

        for left, right in ((True, 1), (1, 1.0), (0.0, -0.0), ({"optional": None}, {})):
            with self.subTest(left=left, right=right):
                a, b = trace({"values": [left]}), trace({"values": [right]})
                diff, = compare_runs.compare_traces("demo", "Probe", a, b, [])
                self.assertEqual((diff["kind"], diff["field"]), ("packet", "values"))
                self.assertTrue(diff["where"][0].startswith("values[0]"))
        diff, = compare_runs.compare_traces("demo", "Probe", trace({}), trace({"optional": None}), [])
        self.assertEqual(diff["field"], "optional")
        self.assertEqual(diff["where"], ['optional: "<missing>" vs null'])

    def test_typed_action_output_and_expectation(self):
        lanes = {name: result(name) for name in ("java-ref", "coagulate")}
        for lane, value in zip(lanes.values(), (True, 1)):
            lane["steps"][0].update(kind="send", input={}, output={"ok": value}, expect={"ok": True})
        assertion, output = compare_runs.compare_steps("demo", lanes)
        self.assertEqual((assertion["kind"], assertion["server"]), ("expect", "coagulate"))
        self.assertEqual((output["kind"], output["field"]), ("observation", "output"))

    def test_cycle_deadline_keeps_teardown_available(self):
        env = {"COAGULATE_CYCLE_DEADLINE": "100"}
        with (patch.object(orchestrate, "ensure_rcon_password"), patch.object(orchestrate.subprocess, "run") as run,
              patch.object(orchestrate.time, "time", return_value=95) as now):
            run.return_value.returncode = 0
            orchestrate.compose("up", "-d", env=env)
            self.assertEqual(run.call_args.kwargs["timeout"], 5)
            now.return_value = 101
            with self.assertRaises(TimeoutError):
                orchestrate.compose("up", "-d", env=env)
            for server in orchestrate.SERVERS:
                orchestrate.compose("ps", "--all", "-q", server, capture=True, env=env)
                self.assertEqual(run.call_args.kwargs["timeout"], 15)
            with self.assertRaises(TimeoutError):
                orchestrate.compose("ps", "-q", "coagulate", capture=True, env=env)
            orchestrate.compose("--profile", "diff", "down", "-v", env=env)
            self.assertEqual(run.call_args.kwargs["timeout"], 120)
            orchestrate.compose("up", "-d", env={})
            self.assertIsNone(run.call_args.kwargs["timeout"])

    def test_negative_control_requires_every_assertion_on_both_lanes(self):
        with TemporaryDirectory() as root:
            folder = Path(root) / "demo"
            folder.mkdir()
            definition = {"negative_control": True, "prelude": [], "steps": [{"rcon": "list", "expect": "wrong"}] * 2}
            (folder / "scenario.json").write_text(json.dumps(definition))
            for lane in ("java-ref", "coagulate"):
                (folder / lane).mkdir()
                data = result(lane)
                data["steps"] = [data["steps"][0] | {"step": i, "start": 2 + i, "end": 3 + i,
                                                     "expect": "wrong"} for i in range(2)]
                (folder / lane / "result.json").write_text(json.dumps(data))
            self.assertEqual([d["kind"] for d in compare_runs.compare_scenario(str(folder))["diffs"]], ["expect"] * 4)
            data["steps"][1]["output"] = "wrong"
            (folder / "coagulate/result.json").write_text(json.dumps(data))
            self.assert_run_failure(compare_runs.compare_scenario(str(folder))["diffs"])

    def test_bad_definition_cannot_turn_a_failure_into_capture_only(self):
        with TemporaryDirectory() as root:
            folder = Path(root) / "demo"
            folder.mkdir()
            path = folder / "scenario.json"
            for raw in ('{"steps":[],"capture_only":"false"}', '{"steps":[],"negative_control":1}',
                        '{"steps":[],"capture_only":false,"capture_only":true}', '{"steps":[{}]}',
                        '{"steps":[{"join":"Alice","rcon":"list"}]}', '{"steps":[],"reference_runs":false}',
                        '{"name":"other","steps":[]}', '[]', '{'):
                with self.subTest(raw=raw):
                    path.write_text(raw)
                    report = compare_runs.compare_scenario(str(folder), skip_capture=True)
                    self.assert_run_failure(report["diffs"])
            path.write_text('{"steps":[{"rcon":"list"}],"capture_only":true}')
            self.assertTrue(compare_runs.compare_scenario(str(folder), skip_capture=True)["capture_only"])

    def test_report_reads_each_pair_once(self):
        with TemporaryDirectory() as root:
            folder = Path(root) / "demo"
            folder.mkdir()
            (folder / "scenario.json").write_text(json.dumps({"prelude": [], "steps": [{"rcon": "list"}]}))
            for lane in ("java-ref", "coagulate"):
                (folder / lane).mkdir()
                (folder / lane / "result.json").write_text(json.dumps(result("java-ref")))
            for args, code in (([], 1), (["--self"], 0)):
                with (patch("sys.argv", ["compare_runs", root, *args]), patch.object(compare_runs, "print_summary"),
                      patch.object(compare_runs, "read_result", wraps=compare_runs.read_result) as read,
                      self.assertRaises(SystemExit) as exit_status):
                    compare_runs.main()
                self.assertEqual(exit_status.exception.code, code)
                self.assertEqual(read.call_count, 2)
                report = json.loads((Path(root) / "report.json").read_text())
                self.assertIs(report["self_test"], "--self" in args)

    def compare(self, reference, candidate, *, extra=None, self_test=False):
        with TemporaryDirectory() as root:
            folder = Path(root) / "demo"
            folder.mkdir()
            definition = {"name": "demo", "prelude": [], "steps": [{"rcon": "list"}]}
            lanes = {"java-ref": reference, "coagulate": candidate}
            if extra is not None:
                definition["reference_runs"] = 2
                lanes["java-ref-2"] = extra
            (folder / "scenario.json").write_text(json.dumps(definition))
            for label, data in lanes.items():
                lane = folder / label
                lane.mkdir()
                if data is not None:
                    text = data if isinstance(data, str) else json.dumps(data)
                    (lane / "result.json").write_text(text)
            return compare_runs.compare_scenario(str(folder), self_test=self_test)["diffs"]

    def assert_run_failure(self, diffs):
        # Missing traces for a malformed bot must not satisfy the evidence check.
        self.assertTrue(any(d["kind"] == "run" and not d["key"].startswith("traces/") for d in diffs), diffs)

    def test_runner_labels(self):
        reference = result("java-ref")
        self.assertEqual(self.compare(reference, result("coagulate")), [])
        self.assertEqual(self.compare(reference, reference, extra=reference, self_test=True), [])
        self.assert_run_failure(self.compare(reference, reference))
        self.assert_run_failure(self.compare(reference, result("coagulate"), self_test=True))

    def test_missing_result(self):
        for label in ("java-ref", "coagulate"):
            with self.subTest(label=label):
                reference = None if label == "java-ref" else result("java-ref")
                candidate = None if label == "coagulate" else result("coagulate")
                diffs = self.compare(reference, candidate)
                self.assertEqual([(d["kind"], d["key"]) for d in diffs], [("run", f"{label}/missing")])

    def test_wrong_lane(self):
        reference, candidate = result("java-ref"), result("coagulate")
        self.assert_run_failure(self.compare(candidate, candidate))
        self.assert_run_failure(self.compare(reference, result("java-ref-2")))
        self.assert_run_failure(self.compare(reference, candidate, extra=candidate))

    def test_malformed_extra_reference_fails_the_scenario(self):
        self.assert_run_failure(self.compare(result("java-ref"), result("coagulate"), extra='{"steps":'))

    def test_wrong_scenario(self):
        for reference, candidate in (("other", "demo"), ("demo", "other"), ("other", "other")):
            with self.subTest(reference=reference, candidate=candidate):
                self.assert_run_failure(self.compare(result("java-ref") | {"scenario": reference},
                                                     result("coagulate") | {"scenario": candidate}))

    def test_invalid_json_in_either_or_both_lanes(self):
        valid = json.dumps(result("java-ref"))
        cases = {
            "truncated": '{"steps":',
            "non-object": "[]",
            "duplicate server": '{"server": "other", ' + valid[1:],
            "duplicate output": valid.replace('"output":', '"output": "other", "output":'),
        }
        for token in ("NaN", "Infinity", "-Infinity", "1e999"):
            cases[token] = valid.replace('"start": 2.0', f'"start": {token}')
        for label, malformed in cases.items():
            for lanes in ("reference", "candidate", "both"):
                with self.subTest(problem=label, lanes=lanes):
                    reference = result("java-ref") if lanes == "candidate" else malformed
                    candidate = malformed.replace("java-ref", "coagulate") if lanes != "reference" else result("coagulate")
                    self.assert_run_failure(self.compare(reference, candidate))

    def test_invalid_run_and_step_windows_fail_even_when_both_lanes_agree(self):
        step = result("java-ref")["steps"][0]
        for change in ({"started": True}, {"finished": None}, {"started": 5}, {"started": 2.5},
                       {"finished": 2.5}, {"steps": [step | {"end": False}]},
                       {"steps": [step | {"end": 1.5}]}):
            with self.subTest(change=change):
                self.assert_run_failure(self.compare(result("java-ref") | change, result("coagulate") | change))

    def test_step_windows_cannot_overlap(self):
        data = result("java-ref")
        step, = data["steps"]
        with TemporaryDirectory() as root:
            path = Path(root) / "result.json"
            for start in (1.5, 2.5, 3):
                data["steps"] = [step, step | {"step": 1, "start": start, "end": 4}]
                path.write_text(json.dumps(data))
                if start < 3:
                    with self.assertRaisesRegex(ValueError, "step time"):
                        compare_runs.read_result(path, "demo", "java-ref")
                else:
                    self.assertEqual(compare_runs.read_result(path, "demo", "java-ref"), data)

    def test_matching_malformed_steps(self):
        step = result("java-ref")["steps"][0]
        for steps in (None, {}, "steps", [None], [[]], [{}], [step | {"step": False}],
                      [step | {"input": []}], [step | {"start": True}], [step | {"start": "2.0"}],
                      [step | {"output": None}], [step | {"output": True}],
                      [{k: v for k, v in step.items() if k != "output"}],
                      [{k: v for k, v in step.items() if k != "start"}]):
            with self.subTest(steps=steps):
                self.assert_run_failure(self.compare(result("java-ref") | {"steps": steps},
                                                     result("coagulate") | {"steps": steps}))

    def test_matching_malformed_bots(self):
        for bots in (None, [], "Probe", {"Probe": None}, {"Probe": []}, {"Probe": {"errors": "failed"}},
                     {"Probe": {"errors": []}}, {"Probe": {"errors": [], "local_port": True}}):
            with self.subTest(bots=bots):
                self.assert_run_failure(self.compare(result("java-ref") | {"bots": bots},
                                                     result("coagulate") | {"bots": bots}))
