"""Exercise the suite CLI, report reader and verifier with a simulated lab process."""

import io
import json
import subprocess
import tempfile
import unittest
from argparse import Namespace
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from harness.suite import __main__ as suite, proof
from harness.suite.results import count_observations, verify


class EvidenceControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.folder = self.out / "review--evidence"
        self.case = self.folder / self.folder.name
        self.spec = {"prelude": [], "ticks": 1, "observe": {"players": "list"}}
        self.exit_code = 0
        self.teardown_error = False
        self.coverage = False

    @contextmanager
    def lab(self, *_):
        (self.out / "cases").mkdir()
        yield {}
        if self.teardown_error:
            raise subprocess.CalledProcessError(3, "coverage")

    def driver(self, cmd, **kwargs):
        if cmd[0] == "docker":
            return subprocess.CompletedProcess(cmd, 0)
        self.assertEqual(cmd[cmd.index("--out") + 1], self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])
        self.evidence = Path(kwargs["env"]["COAGULATE_SUITE_EVIDENCE"])
        self.assertTrue(self.evidence.is_dir())
        scenario = json.loads(Path(cmd[3]).read_text())
        self.case.mkdir()
        (self.case / "scenario.json").write_text(json.dumps(scenario))
        entry = {"scenario": scenario["name"], "ok": True, "unknown": []}
        report = {"ok": True, "scenarios": [entry]}
        (self.folder / "report.json").write_text(json.dumps(report))
        for lane in ("java-ref", "coagulate"):
            (self.evidence / f"sites-{lane}.txt").write_text("test/RandomSupport\n")
            rows = []
            for i, step in enumerate(scenario["steps"]):
                tick, field = step["note"]
                kind, = step.keys() - {"note", "settle"}
                output = f"The game time is {tick + 17} tick(s)" if field == "clock" else "ok"
                rows.append(dict(phase="steps", step=i, input=step[kind], kind=kind, output=output))
            data = dict(server="java-ref", scenario=scenario["name"], steps=rows, bots={}, error=None)
            (self.case / lane).mkdir()
            (self.case / lane / "result.json").write_text(json.dumps(data))
        self.corrupt()
        return subprocess.CompletedProcess(cmd, self.exit_code)

    def corrupt(self):
        pass

    def change_lane(self, lane, change):
        path = self.case / lane / "result.json"
        data = json.loads(path.read_text())
        change(data)
        path.write_text(json.dumps(data))

    def run_case(self, *, empty=False):
        args = Namespace(coverage=self.coverage, image=None, real_client=False, verify_agent=False)
        args.self = True
        selected = [] if empty else [("review", "evidence", self.spec)]
        with patch.object(suite, "lab", self.lab), patch("harness.suite.lab.subprocess.run", self.driver), \
                redirect_stdout(io.StringIO()):
            return suite.run(args, selected, self.out)

    def assert_failed(self):
        self.assertNotEqual(self.run_case(), 0)
        self.assertEqual(json.loads((self.out / "parity.json").read_text()), {"review": {"fail": 1}})
        self.assertEqual(json.loads((self.out / "results.jsonl").read_text())["status"], "fail")
        self.assertFalse(json.loads((self.folder / "report.json").read_text())["ok"])
        with self.assertRaises(ValueError):
            proof.check(self.folder)

    def test_complete(self):
        self.assertEqual(self.run_case(), 0)
        self.assertEqual([t["observations"] for t in proof.check(self.folder)["ticks"]], [1, 1])
        counts = json.loads((self.out / "observations.json").read_text())
        self.assertEqual(counts, {"review": {"pass": {"planned": 2, "compared": 2, "equal": 2}}})

    def test_replay_checks_case_roster(self):
        self.assertEqual(self.run_case(), 0)
        missing = self.out / "cases/review--other.json"
        missing.write_text("{}")
        with self.assertRaisesRegex(ValueError, "Reported cases"):
            proof.check(self.folder)
        missing.unlink()
        results = self.out / "results.jsonl"
        results.write_text(results.read_text() * 2)
        with self.assertRaisesRegex(ValueError, "Duplicate case"):
            proof.check(self.folder)

    def test_client_must_match_each_lane(self):
        self.assertEqual(self.run_case(), 0)
        scenario = json.loads((self.case / "scenario.json").read_text())
        real = scenario | {"client": "vanilla"}
        self.assertEqual(verify(self.case, real, [], 0, True, evidence_version=2)["status"], "pass")
        for lane in ("java-ref", "coagulate"):
            result = verify(self.case, real, [], 0, True)
            self.assertIn(lane + ".wrong_client", result["field"])
            self.assertEqual(result["observations_compared"], 0)
            self.change_lane(lane, lambda row: row.update(client="vanilla"))
        self.assertEqual(verify(self.case, real, [], 0, True)["status"], "pass")
        self.assertEqual(verify(self.case, scenario, [], 0, True)["status"], "fail")

    def test_selection_must_match_client(self):
        self.assertEqual(self.run_case(), 0)
        selection = self.out / "selection.json"
        selection.write_text(json.dumps(json.loads(selection.read_text()) | {"real_client": True}))
        with self.assertRaisesRegex(ValueError, "client option"):
            proof.check(self.folder)

    def test_area_counts_separate_failed_cases(self):
        totals = {}
        for area, status in (("blocks", "pass"), ("blocks", "fail"), ("blocks", "pass"),
                             ("entities", "unsupported")):
            count_observations(totals, area, dict(status=status, observations_planned=3,
                               observations_compared=3, observations_equal=3))
        self.assertEqual(totals["blocks"]["pass"]["equal"], 6)
        self.assertEqual(totals["blocks"]["fail"]["equal"], 3)
        self.assertEqual(totals["entities"]["unsupported"]["compared"], 3)

    def test_wrong_area_summary(self):
        self.assertEqual(self.run_case(), 0)
        (self.out / "observations.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "counts by area"):
            proof.check(self.folder)

    def test_missing_failed_case_from_summary(self):
        self.assertEqual(self.run_case(), 0)
        path = self.out / "results.jsonl"
        failed = json.loads(path.read_text()) | {"case": "other", "status": "fail"}
        with path.open("a") as stream:
            print(json.dumps(failed), file=stream)
        with self.assertRaisesRegex(ValueError, "Case counts by area"):
            proof.check(self.folder)

    def test_empty_run(self):
        self.assertNotEqual(self.run_case(empty=True), 0)
        self.assertEqual(json.loads((self.out / "parity.json").read_text())["_run"]["fail"], 1)

    def test_missing_saved_evidence(self):
        self.assertEqual(self.run_case(), 0)
        for path in (self.out / "selection.json", self.folder / "driver.json",
                     self.out / "observations.json",
                     self.out / "parity.json", self.out / "results.jsonl",
                     self.folder / "agent-sites.json", self.folder / "evidence/sites-java-ref.txt",
                     self.out / "cases/review--evidence.json"):
            with self.subTest(path=path):
                content = path.read_bytes()
                path.unlink()
                with self.assertRaises((ValueError, FileNotFoundError)):
                    proof.check(self.folder)
                path.write_bytes(content)

    def test_both_empty_observations(self):
        def corrupt():
            for lane in ("java-ref", "coagulate"):
                self.change_lane(lane, lambda data: data["steps"][-1].update(output=""))
        self.corrupt = corrupt
        self.assert_failed()

    def test_saved_zero_count(self):
        self.assertEqual(self.run_case(), 0)
        path = self.out / "results.jsonl"
        row = json.loads(path.read_text())
        row["observations_compared"] = 0
        path.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError, "Invalid observation counts"):
            proof.check(self.folder)

    def test_same_step_error_with_output(self):
        def corrupt():
            for lane in ("java-ref", "coagulate"):
                self.change_lane(lane, lambda data: data["steps"][-1].update(error="timeout"))
        self.corrupt = corrupt
        self.assert_failed()

    def test_empty_plan(self):
        self.assertEqual(self.run_case(), 0)
        scenario = {"name": self.case.name, "steps": [], "prelude": []}
        for lane in ("java-ref", "coagulate"):
            self.change_lane(lane, lambda data: data.update(steps=[]))
        self.assertEqual(verify(self.case, scenario, [], 0, True)["status"], "fail")

    def test_equal_runner_errors_with_zero_steps(self):
        def corrupt():
            for lane in ("java-ref", "coagulate"):
                self.change_lane(lane, lambda data: data.update(steps=[], error="runner failed"))
        self.corrupt = corrupt
        self.assert_failed()

    def test_reference_error_after_last_step(self):
        self.corrupt = lambda: self.change_lane("java-ref", lambda data: data.update(error="timeout"))
        self.assert_failed()

    def test_candidate_error_after_last_step(self):
        self.corrupt = lambda: self.change_lane("coagulate", lambda data: data.update(error="timeout"))
        self.assert_failed()

    def test_identical_client_errors(self):
        def corrupt():
            for lane in ("java-ref", "coagulate"):
                self.change_lane(lane, lambda data: data.update(bots={"Probe": {"errors": ["timeout"]}}))
        self.corrupt = corrupt
        self.assert_failed()

    def test_both_truncated_after_observations(self):
        self.spec["finish"] = ["list"]
        def corrupt():
            for lane in ("java-ref", "coagulate"):
                self.change_lane(lane, lambda data: data["steps"].pop())
        self.corrupt = corrupt
        self.assert_failed()

    def test_missing_worlds(self):
        self.spec["finish"] = [{"save": True}]
        self.assert_failed()
        self.assertIn("missing_world", (self.out / "results.jsonl").read_text())

    def test_empty_worlds(self):
        self.spec["finish"] = [{"save": True}]
        def corrupt():
            for lane in ("java-ref", "coagulate"):
                world = self.case / lane / "world"
                world.mkdir()
                (world / "level.dat").touch()
        self.corrupt = corrupt
        self.assert_failed()

    def test_missing_result(self):
        self.corrupt = lambda: (self.case / "java-ref/result.json").unlink()
        self.assert_failed()

    def test_malformed_result(self):
        self.corrupt = lambda: (self.case / "coagulate/result.json").write_text("{")
        self.assert_failed()

    def test_missing_scenario(self):
        self.corrupt = lambda: (self.case / "scenario.json").unlink()
        self.assert_failed()

    def test_missing_report(self):
        self.corrupt = lambda: (self.folder / "report.json").unlink()
        self.assert_failed()
        self.assertEqual(json.loads((self.out / "results.jsonl").read_text())["observations_planned"], 2)

    def test_undeclared_reference_lane(self):
        self.corrupt = lambda: (self.case / "java-ref-2").mkdir()
        self.assert_failed()
        self.assertIn("exactly one reference lane", (self.out / "results.jsonl").read_text())

    def test_mask_evidence_with_zero_unstable_count(self):
        def corrupt():
            path = self.folder / "report.json"
            data = json.loads(path.read_text())
            data["scenarios"][0].update(unstable_in_vanilla=0, masked_in_vanilla=[{"cells": 1}])
            path.write_text(json.dumps(data))
        self.corrupt = corrupt
        self.assert_failed()
        row = json.loads((self.out / "results.jsonl").read_text())
        self.assertEqual((row["observations_planned"], row["observations_compared"], row["observations_equal"]),
                         (2, 0, 0))

    def test_empty_report(self):
        self.corrupt = lambda: (self.folder / "report.json").write_text('{"ok":true,"scenarios":[]}')
        self.assert_failed()

    def test_failed_report_with_zero_exit(self):
        def corrupt():
            path = self.folder / "report.json"
            data = json.loads(path.read_text())
            data["scenarios"][0]["ok"] = False
            path.write_text(json.dumps(data))
        self.corrupt = corrupt
        self.assert_failed()

    def test_nonzero_exit_with_passing_report(self):
        self.exit_code = 7
        self.assert_failed()

    def test_missing_agent_evidence(self):
        self.corrupt = lambda: (self.evidence / "sites-coagulate.txt").unlink()
        self.assert_failed()

    def test_missing_recording_after_successful_dump(self):
        self.coverage = True
        (self.out / "record").mkdir()
        self.assert_failed()
        self.assertIn("JaCoCo recording", (self.out / "results.jsonl").read_text())

    def test_failure_after_comparison(self):
        self.teardown_error = True
        self.assertNotEqual(self.run_case(), 0)
        self.assertEqual(json.loads((self.out / "parity.json").read_text())["_run"]["fail"], 1)
        with self.assertRaisesRegex(ValueError, "failed lab run"):
            proof.check(self.folder)
