"""Exercise the suite CLI, report reader and verifier with a simulated lab process."""

import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from argparse import Namespace
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from harness.project_lock import lock_project
from harness.suite import __main__ as suite, lab, proof
from harness.suite.scenario import CONTROL_REPLIES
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

    def test_suite_reserves_run_but_allows_orchestrator_to_lock_project(self):
        from harness.diff import orchestrate

        harness = self.out / "harness"
        harness.mkdir()
        run = self.out / "run"
        run.mkdir()
        with patch.dict(os.environ, COAGULATE_LOCK_DIR=str(self.out / "locks")), \
                patch.object(lab, "AGENTS", self.out), patch.object(lab, "HARNESS", harness), \
                patch.object(lab.render, "render", return_value="config"), \
                patch.object(lab.subprocess, "run") as call, redirect_stderr(io.StringIO()):
            with lock_project(lab.PROJECT), self.assertRaisesRegex(RuntimeError, "busy"):
                with lab.lab(run, False, True):
                    self.fail("entered a busy lab")
            call.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "teardown failed"), lab.lab(run, False, True) as env:
                (self.out / "lab.lock").unlink()
                with self.assertRaisesRegex(RuntimeError, "busy"):
                    with lab.lab(run, False, True):
                        self.fail("entered a second suite after cache replacement")
                with patch.object(orchestrate, "project_name", return_value=env["COMPOSE_PROJECT_NAME"]), \
                        patch.object(orchestrate, "run_locked", return_value=0) as driver:
                    self.assertEqual(orchestrate.run(Namespace(out=str(run / "output"))), 0)
                    driver.assert_called_once()
                call.side_effect = RuntimeError("teardown failed")
            with lock_project(lab.PROJECT + "-suite"), lock_project(lab.PROJECT):
                pass

    def test_restart_cleanup_holds_scenario_lock_even_on_failure(self):
        from harness.diff import orchestrate
        from .restart import with_cleanup

        def run(args, out, env):
            raise RuntimeError("restart failed")

        def cleanup(*cmd, env):
            self.assertIsNone(lock_project(lab.PROJECT))
            self.assertEqual(cmd, ("rm", "-sfv", "coagulate"))

        args = Namespace(out=str(self.folder))
        with patch.dict(os.environ, COAGULATE_LOCK_DIR=str(self.out / "locks")), \
                patch.object(orchestrate, "project_name", return_value=lab.PROJECT), \
                patch.object(orchestrate, "run_locked", with_cleanup(run)), \
                patch.object(orchestrate, "compose", side_effect=cleanup) as execute, redirect_stderr(io.StringIO()):
            with lock_project(lab.PROJECT):
                self.assertEqual(orchestrate.run(args), 3)
            execute.assert_not_called()
            with self.assertRaisesRegex(RuntimeError, "restart failed"):
                orchestrate.run(args)
            execute.assert_called_once()

    def test_coverage_dump_holds_scenario_lock_and_releases_on_error(self):
        from harness.diff import orchestrate
        from .coverage.driver import with_recording

        def run(args, out, env):
            self.assertIsNone(lock_project(lab.PROJECT))
            return 1

        def dump(*cmd, env):
            self.assertIsNone(lock_project(lab.PROJECT))
            self.assertEqual(cmd[0], "exec")
            self.assertEqual(cmd[-1], "/record/review--evidence.exec")

        args = Namespace(out=str(self.folder))
        with patch.dict(os.environ, COAGULATE_LOCK_DIR=str(self.out / "locks")), \
                patch.object(orchestrate, "project_name", return_value=lab.PROJECT), \
                patch.object(orchestrate, "run_locked", with_recording(run)), \
                patch.object(orchestrate, "compose", side_effect=dump) as execute, redirect_stderr(io.StringIO()):
            with lock_project(lab.PROJECT):
                self.assertEqual(orchestrate.run(args), 3)
            execute.assert_not_called()
            self.assertEqual(orchestrate.run(args), 1)
            execute.assert_called_once()
            execute.side_effect = RuntimeError("dump failed")
            with self.assertRaisesRegex(RuntimeError, "dump failed"):
                orchestrate.run(args)
            with lock_project(lab.PROJECT) as free:
                self.assertFalse(free.closed)

    def driver(self, cmd, **kwargs):
        if self.coverage:
            self.assertEqual(cmd[2], "harness.suite.coverage.driver")
        self.folder = cmd[cmd.index("--out") + 1]
        self.assertEqual(self.folder, self.out / Path(cmd[3]).stem)
        self.case = self.folder / self.folder.name
        self.assertEqual(list(self.folder.iterdir()), [])
        self.evidence = Path(kwargs["env"]["COAGULATE_SUITE_EVIDENCE"])
        self.assertTrue(self.evidence.is_dir())
        scenario = json.loads(Path(cmd[3]).read_text())
        self.assertEqual(kwargs["env"]["COAGULATE_SUITE_LANE_SECONDS"], str(lab.lane_seconds(scenario)))
        self.case.mkdir()
        (self.case / "scenario.json").write_text(json.dumps(scenario))
        entry = {"scenario": scenario["name"], "ok": True, "unknown": []}
        report = {"ok": True, "self_test": "--self" in cmd, "scenarios": [entry]}
        (self.folder / "report.json").write_text(json.dumps(report))
        for lane in ("java-ref", "coagulate"):
            (self.evidence / f"sites-{lane}.txt").write_text("\n".join(sorted(lab.REQUIRED_SEED_SITES)))
            rows = []
            for i, step in enumerate(scenario["steps"]):
                tick, field = step["note"]
                kind, = step.keys() - {"note", "settle"}
                output = f"The game time is {tick + 17} tick(s)" if field == "clock" else CONTROL_REPLIES.get(field, "ok")
                if kind == "save":
                    output = "Saving the game (this may take a moment!)Saved the game"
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

    def run_case(self, *, empty=False, extra=(), self_test=True):
        args = Namespace(coverage=self.coverage, image=None, real_client=False, verify_agent=False)
        args.self = self_test
        selected = [] if empty else [("review", "evidence", self.spec), *extra]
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

    def test_lab_container_limits(self):
        harness = self.out / "harness"
        harness.mkdir()
        with patch.dict(os.environ, COAGULATE_LOCK_DIR=str(self.out / "locks")), \
                patch.object(lab, "HARNESS", harness), patch.object(lab.render, "render", return_value="config"), \
                patch.object(lab.subprocess, "run"):
            for real_client in (False, True):
                run = self.out / str(real_client)
                run.mkdir()
                with lab.project(lab.PROJECT, run, False, True, image=None, real_client=real_client):
                    services = json.loads((run / "lab.json").read_text())["services"]
                    self.assertEqual(services["java-ref"]["mem_limit"], "2g")
                    self.assertEqual(services["diff-runner"]["mem_limit"], "2g" if real_client else "512m")
                    driver = "harness.suite.real_client" if real_client else "harness.diff.runner"
                    self.assertEqual(services["diff-runner"]["entrypoint"], [
                        "timeout", "--kill-after=10s", "${COAGULATE_SUITE_LANE_SECONDS:-600}", "python3", "-m", driver])
                    mount = f"{harness}/config:/lab/harness/config:ro"
                    self.assertEqual(mount in services["diff-runner"]["volumes"], real_client)
                    self.assertNotIn("MINECRAFT_API_DISCOVERY_HOST", services["coagulate"]["environment"])
                    for name in ("diff-proxy-java-ref", "diff-proxy-coagulate", "mocksession"):
                        self.assertTrue(services[name]["mem_limit"])

    def test_lane_timeout_includes_planned_delays(self):
        scenario = {"steps": [{"sleep": 10}, {"rcon": "list", "settle": 0.5}, {"wait_ticks": 40}]}
        self.assertEqual(lab.lane_seconds(scenario), 319)
        self.assertEqual(lab.lane_seconds(scenario | {"client": "vanilla"}), 619)

    def test_live_mode_must_match_both_drivers(self):
        for self_test in (True, False):
            for value in (not self_test, 0, 1, None, "false", "absent"):
                with self.subTest(self_test=self_test, value=value), tempfile.TemporaryDirectory() as tmp:
                    self.out = Path(tmp)

                    def corrupt():
                        if not self_test:
                            (self.evidence / "sites-coagulate.txt").unlink()
                            self.change_lane("coagulate", lambda data: data.update(server="coagulate"))
                        path = self.folder / "report.json"
                        report = json.loads(path.read_text())
                        if value == "absent":
                            del report["self_test"]
                        else:
                            report["self_test"] = value
                        path.write_text(json.dumps(report))

                    self.corrupt = corrupt
                    self.assertNotEqual(self.run_case(self_test=self_test), 0)
                    self.assertIn("Wrong comparison mode", (self.out / "results.jsonl").read_text())

    def assert_replay_mode(self, image=None):
        path = self.folder / "report.json"
        saved = path.read_text()
        report = json.loads(saved)
        self.assertIs(report.pop("self_test"), image is None)
        for change in ({}, {"self_test": image is not None}, {"self_test": 0}, {"self_test": 1},
                       {"self_test": None}, {"self_test": "true"}):
            path.write_text(json.dumps(report | change))
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Wrong comparison mode"):
                proof.check_run(self.out, candidate_image=image)
        path.write_text(saved)

    def test_self_replay_requires_explicit_reference_mode(self):
        self.assertEqual(self.run_case(), 0)
        self.assert_replay_mode()
        self.assertEqual(proof.check_run(self.out)["review"]["observations"], 2)

    def test_candidate_replay_requires_image_seed_and_distinct_servers(self):
        image = "sha256:" + "1" * 64

        def candidate():
            (self.evidence / "sites-coagulate.txt").unlink()
            self.change_lane("coagulate", lambda data: data.update(server="coagulate"))

        self.corrupt = candidate
        self.assertEqual(self.run_case(self_test=False), 0)
        (self.out / "candidate.txt").write_text(image + "\n")
        service = {"image": f"{lab.PROJECT}/coagulate:local", "environment": {"COAGULATE_TEST_SEED": "1"}}
        config = self.out / "lab.json"
        config.write_text(json.dumps({"services": {"coagulate": service}}))
        result = proof.check_run(self.out, candidate_image=image)
        self.assertEqual(result["candidate_image"], image)
        self.assertEqual(result["areas"]["review"]["observations"], 2)
        self.assert_replay_mode(image)
        for wrong in (None, "sha256:1", "sha256:" + "2" * 64):
            with self.assertRaises(ValueError):
                proof.check_run(self.out, candidate_image=wrong)
        for change in ({"environment": {}}, {"image": "other"}):
            config.write_text(json.dumps({"services": {"coagulate": service | change}}))
            with self.assertRaisesRegex(ValueError, "configuration"):
                proof.check_run(self.out, candidate_image=image)
        config.write_text(json.dumps({"services": {"coagulate": service}}))
        self.change_lane("coagulate", lambda data: data.update(server="java-ref"))
        with self.assertRaisesRegex(ValueError, "wrong_result"):
            proof.check_run(self.out, candidate_image=image)

    def test_complete(self):
        self.assertEqual(self.run_case(), 0)
        self.assertEqual([t["observations"] for t in proof.check(self.folder)["ticks"]], [1, 1])
        counts = json.loads((self.out / "observations.json").read_text())
        self.assertEqual(counts, {"review": {"pass": {"planned": 2, "compared": 2, "equal": 2}}})

    def test_duplicate_evidence_fields_cannot_hide_a_failure(self):
        self.assertEqual(self.run_case(), 0)
        for path, key, value in ((self.out / "results.jsonl", "status", '"fail"'),
                                 (self.folder / "report.json", "ok", "false"),
                                 (self.folder / "driver.json", "exit_code", "1")):
            original = path.read_text()
            path.write_text(original.replace("{", '{"' + key + '":' + value + ',', 1))
            with self.assertRaisesRegex(ValueError, "Duplicate field"):
                proof.check_run(self.out)
            path.write_text(original)

    def test_whole_run_checks_each_case(self):
        extra = [("review", "second", self.spec), ("blocks", "third", self.spec | {"ticks": 2})]
        self.assertEqual(self.run_case(extra=extra), 0)
        self.assertEqual(proof.check_run(self.out), {
            "review": {"cases": 2, "ticks": 4, "observations": 4},
            "blocks": {"cases": 1, "ticks": 3, "observations": 3}})
        self.change_lane("coagulate", lambda data: data["steps"][-1].update(output="lost"))
        with self.assertRaisesRegex(ValueError, "tick 2"):
            proof.check_run(self.out)
        self.assertEqual(proof.check(self.out / "review--evidence")["scenario"], "review--evidence")

    def test_run_cannot_substitute_another_case(self):
        self.assertEqual(self.run_case(extra=[("review", "second", self.spec)]), 0)
        (self.folder / "report.json").write_text((self.out / "review--evidence/report.json").read_text())
        with self.assertRaisesRegex(ValueError, "Wrong scenario"):
            proof.check_run(self.out)

    def test_run_rejects_malformed_totals_and_case_rows(self):
        self.assertEqual(self.run_case(), 0)
        totals = self.out / "parity.json"
        original = totals.read_text()
        for value in (None, [], {"review": []}):
            totals.write_text(json.dumps(value))
            with self.subTest(totals=value), self.assertRaisesRegex(ValueError, "Invalid case totals"):
                proof.run_rows(self.out, 10)
        totals.write_text(original)
        path = self.out / "results.jsonl"
        row = json.loads(path.read_text())
        for value in (None, [], {}, {"area": "review"}, {"area": "review", "case": "x"},
                      row | {"area": False}, row | {"case": []}):
            path.write_text(json.dumps(value))
            with self.subTest(row=value), self.assertRaisesRegex(ValueError, "Invalid case result on line 1"):
                proof.run_rows(self.out, 10)
        for key in ("observations_planned", "observations_compared", "observations_equal"):
            path.write_text(json.dumps({k: v for k, v in row.items() if k != key}))
            with self.subTest(missing=key), self.assertRaisesRegex(ValueError, "Invalid observation counts"):
                proof.run_rows(self.out, 10)

    def test_run_rejects_non_integer_totals(self):
        self.assertEqual(self.run_case(), 0)
        for filename, altered in (("parity.json", {"review": {"pass": True}}),
                                  ("observations.json", {"review": {"pass": {
                                      "planned": 2, "compared": 2, "equal": 2.0}}})):
            path = self.out / filename
            original = path.read_text()
            path.write_text(json.dumps(altered))
            with self.assertRaisesRegex(ValueError, "counts by area"):
                proof.check_run(self.out)
            path.write_text(original)

    def test_case_separator_cannot_change_the_reporting_area(self):
        for area in ("_run", "review-", "review--other"):
            with self.assertRaises(ValueError):
                suite.compile_case(area, "extra", self.spec)
        self.assertEqual(self.run_case(extra=[("review", "other--extra", self.spec)]), 0)
        path = self.out / "results.jsonl"
        rows = list(map(json.loads, path.read_text().splitlines()))
        rows[1].update(area="review--other", case="extra")
        path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        with self.assertRaisesRegex(ValueError, "Invalid case result"):
            proof.check_run(self.out)

    def test_replay_rejects_relabelled_selection(self):
        self.assertEqual(self.run_case(), 0)
        selection = self.out / "selection.json"
        original = json.loads(selection.read_text())
        for change in ({"tier": "exhaustive"}, {"match": "other"}, {"area": "entities"},
                       {"shards": 3, "shard": 2}):
            selection.write_text(json.dumps(original | change, indent=2))
            for verify, path in ((proof.check_run, self.out), (proof.check, self.folder)):
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Run selection"):
                    verify(path)

    def test_selection_flags_require_booleans_even_with_matching_digest(self):
        self.assertEqual(self.run_case(), 0)
        selection = self.out / "selection.json"
        original = json.loads(selection.read_text())
        completed = self.out / "completed.json"
        record = json.loads(completed.read_text())
        for key in ("self", "verify_agent", "coverage", "restart", "real_client"):
            for value in (0, 1, None, "", []):
                selection.write_text(json.dumps(original | {key: value}))
                record["selection_sha256"] = hashlib.sha256(selection.read_bytes()).hexdigest()
                completed.write_text(json.dumps(record))
                for verify, path in ((proof.check_run, self.out), (proof.check, self.folder)):
                    with self.subTest(key=key, value=value, path=path), self.assertRaisesRegex(ValueError, "boolean"):
                        verify(path)

    def test_profile_filter_cannot_relabel_a_default_case(self):
        self.assertEqual(self.run_case(), 0)
        selection = self.out / "selection.json"
        options = json.loads(selection.read_text())
        completed = self.out / "completed.json"
        record = json.loads(completed.read_text())
        selection.write_text(json.dumps(options | {"profile": "flat-redstone"}))
        record["selection_sha256"] = hashlib.sha256(selection.read_bytes()).hexdigest()
        completed.write_text(json.dumps(record))
        with self.assertRaisesRegex(ValueError, "selected profile"):
            proof.check_run(self.out)

    def test_old_completion_lists_still_replay(self):
        self.assertEqual(self.run_case(), 0)
        completed = self.out / "completed.json"
        completed.write_text(json.dumps(json.loads(completed.read_text())["plans"]))
        for path in (self.out / "selection.json", self.folder / "report.json"):
            path.write_text(json.dumps(json.loads(path.read_text()) | {"evidence_version": 8}))
        self.assertEqual(proof.check_run(self.out)["review"]["observations"], 2)

    def test_interrupted_run_with_consistent_partial_totals(self):
        self.assertEqual(self.run_case(extra=[("blocks", "second", self.spec)]), 0)
        for file in ("parity.json", "observations.json"):
            path = self.out / file
            totals = json.loads(path.read_text())
            del totals["blocks"]
            path.write_text(json.dumps(totals))
        results = self.out / "results.jsonl"
        results.write_text(results.read_text().splitlines()[0] + "\n")
        (self.out / "cases/blocks--second.json").unlink()
        with self.assertRaisesRegex(ValueError, "ordered case plans"):
            proof.check_run(self.out)

    def test_completion_requires_teardown(self):
        self.teardown_error = True
        self.assertEqual(self.run_case(), 1)
        self.assertFalse((self.out / "completed.json").exists())

    def test_changed_plan_in_both_copies(self):
        self.assertEqual(self.run_case(), 0)
        for path in (self.case / "scenario.json", self.out / "cases/review--evidence.json"):
            path.write_text(json.dumps(json.loads(path.read_text()) | {"profile": "other"}))
        with self.assertRaisesRegex(ValueError, "ordered case plans"):
            proof.check(self.folder)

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
                     self.out / "observations.json", self.out / "completed.json",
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

    def test_extra_player_in_both_lanes(self):
        def corrupt():
            for lane in ("java-ref", "coagulate"):
                self.change_lane(lane, lambda data: data.update(bots={"Probe": {}}))
        self.corrupt = corrupt
        self.assert_failed()

    def test_unrequested_player_trace(self):
        def corrupt():
            traces = self.case / "coagulate/traces"
            traces.mkdir()
            (traces / "Other.jsonl").touch()
        self.corrupt = corrupt
        self.assert_failed()

    def test_harness_plan_must_keep_argument_types(self):
        def corrupt():
            path = self.case / "scenario.json"
            scenario = json.loads(path.read_text())
            scenario["steps"][0]["note"][0] = False
            path.write_text(json.dumps(scenario))
        self.corrupt = corrupt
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

    def test_saved_world_replay_checks_lane_identity(self):
        self.spec["finish"] = [{"save": True}]

        def prepare():
            for lane in ("java-ref", "coagulate"):
                (self.case / lane / "world").mkdir()
                self.change_lane(lane, add_times)

        def add_times(data):
            for i, step in enumerate(data["steps"]):
                step.update(start=i, end=i + 1)

        self.corrupt = prepare
        with patch("harness.suite.results.world_problem", return_value=None), \
                patch("harness.diff.worlddiff.compare_worlds", return_value=[]) as worlds:
            self.assertEqual(self.run_case(), 0)
            scenario = json.loads((self.case / "scenario.json").read_text())
            self.assertEqual(verify(self.case, scenario, [], 0, True, evidence_version=8)["status"], "pass")
            self.assertEqual(worlds.call_count, 2)
            self.assertEqual(verify(self.case, scenario, [], 0, False)["status"], "fail")
            self.assertEqual(worlds.call_count, 2)
            self.change_lane("coagulate", lambda data: data.update(server="coagulate"))
            self.assertEqual(verify(self.case, scenario, [], 0, False)["status"], "pass")
            self.assertEqual(worlds.call_count, 3)

    def test_packet_order_failure_keeps_the_packet_name_and_equal_reads(self):
        self.assertEqual(self.run_case(), 0)
        scenario = json.loads((self.case / "scenario.json").read_text())
        difference = {"kind": "order", "key": "s2c first-occurrence order",
                      "step": "step 0", "field": "play/s2c/system_chat"}
        result = verify(self.case, scenario, [difference], 1, True)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["step"], 0)
        self.assertTrue(result["field"].endswith(".order.play/s2c/system_chat"))
        self.assertGreater(result["observations_equal"], 0)
        self.assertEqual(result["observations_equal"], result["observations_planned"])

    def test_unreported_world_difference(self):
        self.spec["finish"] = [{"save": True}]
        difference = {"kind": "world", "key": "file level.dat", "field": "content"}
        with patch("harness.suite.results.world_problem", return_value=None), \
                patch("harness.suite.results.compare_runs.compare_scenario",
                      return_value={"diffs": [difference], "unstable": [], "negative_control": False}):
            self.assert_failed()
        self.assertIn("finish.save.content", (self.out / "results.jsonl").read_text())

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

    def test_partial_seed_agent_evidence(self):
        self.assertEqual(self.run_case(), 0)
        path = self.folder / "evidence/sites-java-ref.txt"
        sites = path.read_text().splitlines()
        with self.assertRaisesRegex(ValueError, "seed agent evidence"):
            lab.agent_sites(self.folder, True, False, joined=True)
        for missing in sites:
            path.write_text("\n".join(site for site in sites if site != missing))
            with self.assertRaisesRegex(ValueError, "seed agent evidence"):
                lab.agent_sites(self.folder, True, False)
        path.write_text("\n".join(sites * 2))
        with self.assertRaisesRegex(ValueError, "seed agent evidence"):
            lab.agent_sites(self.folder, True, False)

    def test_recording_digest_and_coverage_option(self):
        self.coverage = True
        directory = self.out / "record"
        directory.mkdir()
        path = directory / "review--evidence.exec"
        header = bytes.fromhex("01c0c0100710 0001 61 0000000000000001 0000000000000002")
        cls = bytes.fromhex("11 123456789abcdef0 000f") + b"net/minecraft/A"
        path.write_bytes(header + cls + b"\x03\x04")
        self.assertEqual(self.run_case(), 0)
        driver = json.loads((self.folder / "driver.json").read_text())
        self.assertEqual(driver["recording_sha256"], lab.recording_digest(path))
        path.write_bytes(header + cls + b"\x03\x02")
        with self.assertRaisesRegex(ValueError, "differs from the dump"):
            proof.check(self.folder)
        selection = self.out / "selection.json"
        selection.write_text(json.dumps(json.loads(selection.read_text()) | {"coverage": False}))
        with self.assertRaisesRegex(ValueError, "coverage option"):
            proof.check(self.folder)

    def test_unsupported_evidence_versions(self):
        self.assertEqual(self.run_case(), 0)
        selection = self.out / "selection.json"
        for version in (True, 0, 1.0, 1000):
            selection.write_text(json.dumps(json.loads(selection.read_text()) | {"evidence_version": version}))
            with self.assertRaisesRegex(ValueError, "Unsupported evidence version"):
                proof.check(self.folder)

    def test_chat_barrier_driver_must_be_recorded(self):
        with patch.object(suite, "EVIDENCE_VERSION", 10), patch.object(lab, "EVIDENCE_VERSION", 10), \
                patch.object(proof, "EVIDENCE_VERSION", 10):
            self.assertEqual(self.run_case(), 0)
            report = self.folder / "report.json"
            legacy = json.loads(report.read_text())
            del legacy["self_test"]
            report.write_text(json.dumps(legacy | {"self_test": False}))
            with self.assertRaisesRegex(ValueError, "Wrong comparison mode"):
                proof.check_run(self.out)
            report.write_text(json.dumps(legacy))
            self.assertEqual(proof.check_run(self.out)["review"]["observations"], 2)
            for driver in ({"exit_code": 0}, {"exit_code": 0, "barrier": "suite"}):
                (self.folder / "driver.json").write_text(json.dumps(driver))
                with self.assertRaisesRegex(ValueError, "barrier driver"):
                    proof.check_run(self.out)

    def test_invalid_driver_exit_types(self):
        self.assertEqual(self.run_case(), 0)
        for code in (False, 0.0, "0", None, 2):
            (self.folder / "driver.json").write_text(json.dumps({"exit_code": code}))
            with self.assertRaisesRegex(ValueError, "driver failed"):
                proof.check(self.folder)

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
