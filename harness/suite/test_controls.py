"""Negative controls through the same comparator used by the lab."""

import copy
import json
from pathlib import Path
import tempfile
import unittest

from harness.diff.compare_runs import compare_steps
from harness.suite.results import verify
from harness.suite.scenario import compile_case
from harness.suite.verify_agent import start_lanes


class ComparatorControls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scenario = compile_case("review", "pulse", {
            "prelude": [],
            "ticks": 3,
            "observe": {"pulse": {"client_block": ["Probe", 4, 65, 5]},
                        "neighbor": {"client_block": ["Probe", 5, 65, 5]}}
        })
        rows = []
        self.indices = {}
        for i, step in enumerate(self.scenario["steps"]):
            tick, field = step["note"]
            self.indices[tick, field] = i
            kind = "rcon" if "rcon" in step else "client_block"
            value = {"pulse": f"lamp[lit={tick == 1}]", "neighbor": "stone",
                     "clock": f"The game time is {42 + tick} tick(s)"}.get(field, "")
            rows.append({"kind": kind, "input": step[kind], "output": value, "phase": "steps", "step": i})
        self.reference = rows
        self.candidate = copy.deepcopy(rows)

    def compare(self):
        lanes = {"java-ref": {"steps": self.reference}, "coagulate": {"steps": self.candidate}}
        for lane, data in lanes.items():
            data.update(scenario=self.scenario["name"], server=lane)
            directory = self.root / lane
            directory.mkdir(exist_ok=True)
            (directory / "result.json").write_text(json.dumps(data))
        diffs = compare_steps(self.scenario["name"], lanes)
        return verify(self.root, self.scenario, diffs, int(bool(diffs)), False)

    def prelude(self, commands):
        self.scenario["prelude"] = commands
        for rows in (self.reference, self.candidate):
            rows[:0] = [dict(phase="prelude", kind="rcon", input=command, output="ok")
                        for command in commands]
            for index, row in enumerate(rows):
                row["step"] = index

    def test_identical_invalid_preludes(self):
        self.prelude(["badcommand"])
        for rows in (self.reference, self.candidate):
            rows[0]["output"] = "Unknown command <--[HERE]"
        result = self.compare()
        self.assertEqual((result["status"], result["step"], result["field"]),
                         ("fail", 0, "prelude.invalid_reference_command"))
        self.assertEqual(result["observations_compared"], 0)

    def test_identical_execution_errors_do_not_pass(self):
        for rows in (self.reference, self.candidate):
            rows[self.indices[2, "advance"]]["output"] = "An unexpected error occurred while trying to execute that command"
        result = self.compare()
        self.assertEqual(result["field"], "advance.java-ref.command_error")
        self.assertEqual((result["tick"], result["observations_compared"]), (2, 4))

    def test_prelude_order_and_presence(self):
        self.prelude(["list", "time query daytime"])
        self.assertEqual(self.compare()["status"], "pass")
        for rows in (self.reference, self.candidate):
            rows[0]["input"], rows[1]["input"] = rows[1]["input"], rows[0]["input"]
        self.assertEqual(self.compare()["status"], "fail")
        for rows in (self.reference, self.candidate):
            del rows[:2]
        self.assertEqual(self.compare()["status"], "fail")

    def test_default_prelude_required(self):
        del self.scenario["prelude"]
        self.assertEqual(self.compare()["status"], "fail")

    def test_unrequested_prelude(self):
        self.prelude(["list"])
        self.scenario["prelude"] = []
        self.assertEqual(self.compare()["status"], "fail")

    def test_candidate_prelude_substitution(self):
        self.prelude(["list"])
        self.candidate[0]["input"] = "say hello"
        self.assertEqual(self.compare()["status"], "fail")

    def test_invalid_prelude_records(self):
        self.prelude(["list"])
        for change in ({"phase": "steps"}, {"kind": "chat"}, {"output": None}, {"error": "timeout"}):
            with self.subTest(change=change):
                self.candidate[0] = self.reference[0] | change
                self.assertEqual(self.compare()["status"], "fail")

    def test_trailing_prelude(self):
        for rows in (self.reference, self.candidate):
            rows.append(dict(phase="prelude", kind="rcon", input="list", output="ok"))
        self.assertEqual(self.compare()["status"], "fail")

    def test_identical_wrong_actions(self):
        for rows in (self.reference, self.candidate):
            rows[self.indices[1, "advance"]]["input"] = "tick step 2"
        self.assertEqual(self.compare()["status"], "fail")

    def test_unplanned_expectation(self):
        for rows in (self.reference, self.candidate):
            rows[self.indices[1, "pulse"]]["expect"] = "anything"
        result = self.compare()
        self.assertEqual((result["status"], result["observations_compared"]), ("fail", 7))

    def test_invalid_baseline_cannot_be_replaced_by_a_later_clock(self):
        for rows in (self.reference, self.candidate):
            rows[self.indices[0, "clock"]]["output"] = "invalid"
        result = self.compare()
        self.assertEqual((result["status"], result["field"]), ("fail", "clock.java-ref.clock"))
        self.assertEqual((result["observations_planned"], result["observations_compared"],
                          result["observations_equal"]), (8, 0, 0))

    def test_missing_candidate_baseline_excludes_all_ticks(self):
        del self.candidate[self.indices[0, "clock"]]["output"]
        result = self.compare()
        self.assertEqual((result["status"], result["observations_compared"], result["observations_equal"]),
                         ("fail", 0, 0))

    def test_invalid_middle_clock_excludes_only_that_tick(self):
        self.reference[self.indices[2, "clock"]]["output"] = "The game time is 43 tick(s)"
        self.candidate[self.indices[2, "pulse"]]["output"] = "other"
        self.candidate[self.indices[3, "neighbor"]]["output"] = "dirt"
        result = self.compare()
        self.assertEqual((result["status"], result["tick"]), ("fail", 2))
        self.assertEqual((result["observations_compared"], result["observations_equal"]), (6, 5))

    def test_change_requires_a_tick_verified_by_both_lanes(self):
        query = "data get entity @e[type=pig,limit=1] Health"
        self.scenario["require_change"] = ["pulse"]
        for tick in range(4):
            index = self.indices[tick, "pulse"]
            self.scenario["steps"][index] = {"rcon": query, "note": [tick, "pulse"]}
            for rows in (self.reference, self.candidate):
                rows[index].update(kind="rcon", input=query, output="Pig has the following entity data: 10.0f")
        self.reference[self.indices[1, "pulse"]]["output"] = "Pig has the following entity data: 9.0f"
        self.candidate[self.indices[2, "pulse"]]["output"] = "Pig has the following entity data: 9.0f"
        self.reference[self.indices[2, "clock"]]["output"] = "invalid"
        self.candidate[self.indices[1, "clock"]]["output"] = "invalid"
        result = self.compare()
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["observations_compared"], 2)

    def test_block_change_needs_both_test_outcomes(self):
        query = "execute if block -1 64 5 observer[powered=true]"
        self.scenario = compile_case("review", "pulse", {
            "prelude": [], "ticks": 3, "require_change": ["pulse"],
            "observe": {"pulse": query, "neighbor": {"client_block": ["Probe", 5, 65, 5]}}
        })
        for rows in (self.reference, self.candidate):
            for tick in range(4):
                rows[self.indices[tick, "pulse"]].update(kind="rcon", input=query, output="Test failed")
        for reply in ("Test failed", "No entity was found", "Test passed"):
            for rows in (self.reference, self.candidate):
                rows[self.indices[2, "pulse"]]["output"] = reply
            result = self.compare()
            if reply == "Test passed":
                self.assertEqual(result["status"], "pass")
            else:
                self.assertEqual((result["status"], result["observations_compared"]), ("fail", 4))

        for rows in (self.reference, self.candidate):
            rows[self.indices[3, "pulse"]]["output"] = "bad reply"
        self.assertEqual(self.compare()["observations_compared"], 7)
        for rows in (self.reference, self.candidate):
            rows[self.indices[3, "pulse"]]["output"] = "Test passed"
        self.scenario["change_from"] = 2
        self.assertEqual(self.compare()["observations_compared"], 4)
        self.scenario["change_from"] = 1
        self.assertEqual(self.compare()["status"], "pass")
        for start in (True, -1, 3, 4, 1.5, "1"):
            with self.assertRaisesRegex(ValueError, "change_from"):
                compile_case("review", "pulse", {"ticks": 3, "observe": {"pulse": query},
                                                 "require_change": ["pulse"], "change_from": start})

    def test_tagged_entity_must_exist_before_it_can_disappear(self):
        query = "data get entity @e[tag=probe1,limit=1]"
        self.scenario = compile_case("entities", "fall", {
            "prelude": [], "ticks": 3,
            "observe": {"pulse": query, "neighbor": {"client_block": ["Probe", 5, 65, 5]}}
        })
        valid = 'Item has the following entity data: {Tags:["probe1"],Pos:[1d,2d,3d],Motion:[0d,0d,0d]}'
        for rows in (self.reference, self.candidate):
            for tick in range(4):
                rows[self.indices[tick, "pulse"]].update(kind="rcon", input=query, output="No entity was found")
        for bad in ("", "No entity was found", valid.replace("probe1", "probe2"), valid.replace("1d", "1f"),
                    valid.replace("3d", "1e999d"), valid.replace("0d,0d,0d", "0d,0d")):
            for rows in (self.reference, self.candidate):
                rows[self.indices[0, "pulse"]]["output"] = bad
            result = self.compare()
            self.assertEqual((result["status"], result["observations_compared"]), ("fail", 4))
        for rows in (self.reference, self.candidate):
            rows[self.indices[0, "pulse"]]["output"] = valid
        self.assertEqual(self.compare()["status"], "pass")

    def test_one_tick_shift(self):
        self.assertEqual(self.compare()["status"], "pass")
        for tick in (1, 2):
            self.candidate[self.indices[tick, "pulse"]]["output"] = f"lamp[lit={tick == 2}]"
        result = self.compare()
        self.assertEqual((result["status"], result["tick"], result["field"]), ("fail", 1, "pulse.output"))

    def test_missing_observation(self):
        del self.candidate[self.indices[2, "pulse"]]
        result = self.compare()
        self.assertEqual((result["status"], result["tick"]), ("fail", 2))
        self.assertEqual(result["field"], "pulse.coagulate.missing_observation")
        self.assertLess(result["observations_compared"], result["observations_planned"])

    def test_same_observation_missing_in_both_lanes(self):
        for rows in (self.reference, self.candidate):
            del rows[self.indices[2, "neighbor"]]["output"]
        result = self.compare()
        self.assertEqual((result["status"], result["tick"], result["observations_compared"]), ("fail", 2, 7))

    def test_wrong_stable_neighbor(self):
        self.candidate[self.indices[1, "neighbor"]]["output"] = "dirt"
        result = self.compare()
        self.assertEqual((result["status"], result["tick"], result["field"]), ("fail", 1, "neighbor.output"))
        self.assertEqual(result["observations_compared"], 8)
        self.assertEqual(result["observations_equal"], 7)

    def test_stock_first(self):
        opts = "-Dmax.bg.threads=1 -javaagent:/suite/agent.jar=/evidence"
        env = {"COAGULATE_JAVA_EXTRA_OPTS": opts}
        observed = []
        start = start_lanes(lambda _, e: observed.append(e["COAGULATE_JAVA_EXTRA_OPTS"]), self.root)
        for _ in range(2):
            start("java-ref", env)
        self.assertEqual(observed, ["-Dmax.bg.threads=1", opts])
