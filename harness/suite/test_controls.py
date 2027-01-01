"""Negative controls through the same comparator used by the lab."""

import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff.compare_runs import compare_steps
from harness.suite.results import block_states, has_change, verify
from harness.suite.scenario import CONTROL_REPLIES, compile_case
from harness.suite.verify_agent import start_lanes


class ComparatorControls(unittest.TestCase):
    def client_case(self, area, name, case):
        setup = [{"join": "Probe"}, *case.get("setup", [])]
        return compile_case(area, name, case | {"setup": setup})

    def setUp(self):
        for key, result in (("complete_trace", True), ("missing_actions", []), ("chat_inputs", []),
                            ("barrier_failure", None)):
            self.enterContext(patch("harness.suite.results." + key, return_value=result))
        states = {"minecraft:redstone_lamp[lit=true]", "minecraft:redstone_lamp[lit=false]",
                  "minecraft:stone", "minecraft:dirt"}
        self.enterContext(patch("harness.suite.results.block_states", return_value=states))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scenario = self.client_case("review", "pulse", {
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
            kind, = step.keys() - {"note", "settle"}
            value = {"pulse": f"minecraft:redstone_lamp[lit={str(tick == 1).lower()}]", "neighbor": "minecraft:stone",
                     "clock": f"The game time is {42 + tick} tick(s)"}.get(field, CONTROL_REPLIES.get(field, ""))
            if kind == "join":
                value = {"spawned": True}
            rows.append({"kind": kind, "input": step[kind], "output": value, "phase": "steps", "step": i})
        self.reference = rows
        self.candidate = copy.deepcopy(rows)

    def compare(self):
        lanes = {"java-ref": {"steps": self.reference}, "coagulate": {"steps": self.candidate}}
        for lane, data in lanes.items():
            data.update(scenario=self.scenario["name"], server=lane, bots={"Probe": {}})
            offset = len(self.scenario.get("prelude", []))
            for row, step in zip(data["steps"][offset:], self.scenario["steps"]):
                tick, field = step["note"]
                end = max(0, tick - 1) if field == "action" else tick
                row["end_game_time"] = f"The game time is {42 + end} tick(s)"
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

    def test_missing_output_difference_in_report(self):
        self.candidate[self.indices[2, "neighbor"]]["output"] = "minecraft:dirt"
        self.compare()
        result = verify(self.root, self.scenario, [], 0, False)
        self.assertEqual((result["status"], result["tick"], result["field"]), ("fail", 2, "neighbor.output"))
        self.assertEqual((result["observations_compared"], result["observations_equal"]), (8, 7))

    def test_missing_initial_hand_in_both_lanes(self):
        hand = {"hold": ["Probe", "minecraft:stone", 0]}
        self.scenario = self.client_case("gameplay", "held", {
            "prelude": [], "ticks": 3, "setup": [hand, {"check_hand": True}],
            "observe": {"pulse": {"client_block": ["Probe", 4, 65, 5]},
                        "neighbor": {"client_block": ["Probe", 5, 65, 5]}}
        })
        for rows in (self.reference, self.candidate):
            rows[3:3] = [dict(kind="hold", input=hand["hold"], output="held", phase="steps"),
                         dict(kind="rcon", input="data get entity Probe Inventory", phase="steps",
                              output='Probe has the following entity data: [{Slot:0b,id:"minecraft:stone",count:1}]')]
            for index, row in enumerate(rows):
                row["step"] = index
        self.assertEqual(self.compare()["observations_compared"], 8)
        for rows in (self.reference, self.candidate):
            rows[4]["output"] = "Probe has the following entity data: []"
        result = self.compare()
        self.assertTrue(result["field"].endswith(".initial_hand"))
        self.assertEqual(result["observations_compared"], 0)

    def test_setup_requires_exactly_one_tagged_target(self):
        command = "execute if entity @e[type=villager,tag=target]"
        index = self.indices[0, "arena"]
        self.scenario["steps"][index] = {"rcon": command, "note": [0, "setup"]}
        for output, count in (("Test passed. Count: 1", 8), ("Test failed", 0), ("Test passed. Count: 2", 0)):
            for rows in (self.reference, self.candidate):
                rows[index].update(input=command, output=output)
            self.assertEqual(self.compare()["observations_compared"], count)

    def test_failed_setup_block_check_excludes_all_ticks(self):
        command = "execute if block 8 65 5 minecraft:oak_door[half=lower]"
        index = self.indices[0, "arena"]
        self.scenario["steps"][index] = {"rcon": command, "note": [0, "setup"]}
        for rows in (self.reference, self.candidate):
            rows[index].update(input=command, output="Test passed")
        self.assertEqual(self.compare()["observations_compared"], 8)
        for rows in (self.candidate, self.reference):
            rows[index]["output"] = "Test failed"
            result = self.compare()
            self.assertTrue(result["field"].endswith(".missing_setup_block"))
            self.assertEqual(result["observations_compared"], 0)

    def test_invalid_inputs_exclude_dependent_readings(self):
        for tick, field, change in (
                (0, "freeze", {"step": False}),
                (0, "arena", {"output": "That position is not loaded"}),
                (1, "advance", {"input": "tick step 2"}),
                (2, "advance", {"error": "timeout"}),
                (3, "advance", {"output": "Unknown command <--[HERE]"})):
            with self.subTest(field=field, tick=tick):
                index = self.indices[tick, field]
                original = self.reference[index]
                self.reference[index] = self.candidate[index] = original | change
                result = self.compare()
                self.assertEqual(result["status"], "fail")
                self.assertEqual(result["observations_compared"], 2 * tick)
                self.reference[index] = self.candidate[index] = original

    def test_unjoined_action_rejected_on_replay(self):
        index = self.indices[1, "advance"]
        target = ["Other", "minecraft:pig"]
        self.scenario["steps"][index] = {"note": [1, "action"], "attack": target}
        for rows in (self.reference, self.candidate):
            rows[index].update(kind="attack", input=target, output="done")
        result = self.compare()
        self.assertEqual((result["status"], result["observations_compared"]), ("fail", 0))

    def test_unseen_target_excludes_later_readings(self):
        index = self.indices[1, "advance"]
        target = ["Probe", "minecraft:pig"]
        for kind in ("interact", "attack"):
            self.scenario["steps"][index] = {"note": [1, "action"], kind: target}
            for rows in (self.reference, self.candidate):
                rows[index].update(kind=kind, input=target, output="no minecraft:pig seen")
            result = self.compare()
            self.assertEqual((result["status"], result["observations_compared"]), ("fail", 2))

    def test_living_fields_require_typed_values(self):
        index = self.indices[0, "pulse"]
        for path, valid, invalid in (("Health", "10.0f", ("10.0d", "NaNf", "1e900f", "10", "１0.0f")),
                                     ("HurtTime", "0s", ("0", "0b", "-1s", "32768s", "1０s"))):
            query = f"data get entity @e[tag=target,limit=1] {path}"
            self.scenario["steps"][index] = {"rcon": query, "note": [0, "pulse"]}
            for value in (valid, *invalid):
                for rows in (self.reference, self.candidate):
                    rows[index].update(kind="rcon", input=query, output=f"Pig has the following entity data: {value}")
                result = self.compare()
                self.assertEqual(result["observations_compared"], 8 if value == valid else 7)

    def test_failed_item_replace_excludes_later_readings(self):
        index = self.indices[1, "advance"]
        command = "item replace block 3 64 5 container.0 with apple 1"
        self.scenario["steps"][index] = {"note": [1, "action"], "rcon": command}
        for rows in (self.reference, self.candidate):
            rows[index].update(input=command, output="Replaced 1 slot(s) at 3, 64, 5 with [Apple]")
        self.assertEqual(self.compare()["status"], "pass")
        for reply in ("No items were replaced", "Replaced 1 slot(s) at 4, 64, 5 with [Apple]"):
            for rows in (self.reference, self.candidate):
                rows[index]["output"] = reply
            failed = self.compare()
            self.assertEqual(failed["field"], "action.item.java-ref.item_replace")
            self.assertEqual(failed["observations_compared"], 2)

    def test_matching_wrong_control_replies_exclude_later_ticks(self):
        for tick, field, output in ((0, "freeze", "The game is running"),
                                    (0, "arena", "No chunks were marked for force loading"),
                                    (2, "advance", "Stepping 2 tick(s)")):
            index = self.indices[tick, field]
            original = self.reference[index]["output"]
            for rows in (self.reference, self.candidate):
                rows[index]["output"] = output
            result = self.compare()
            self.assertTrue(result["field"].endswith(".control_reply"))
            self.assertEqual(result["observations_compared"], tick * 2)
            for rows in (self.reference, self.candidate):
                rows[index]["output"] = original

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
        self.candidate[self.indices[2, "pulse"]]["output"] = "minecraft:stone"
        self.candidate[self.indices[3, "neighbor"]]["output"] = "minecraft:dirt"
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

    def test_entity_count_needs_two_positive_counts(self):
        query = "execute if entity @e[type=item]"
        self.scenario = self.client_case("entities", "merge", {
            "prelude": [], "ticks": 3, "require_change": ["pulse"],
            "observe": {"pulse": query, "neighbor": {"client_block": ["Probe", 5, 65, 5]}}
        })
        for rows in (self.reference, self.candidate):
            for tick in range(4):
                rows[self.indices[tick, "pulse"]].update(kind="rcon", input=query, output="Test passed. Count: 2")
        for reply in ("Test failed", "Test passed. Count: 0", "Test passed. Count: 02", "Test passed. Count: 1"):
            for rows in (self.reference, self.candidate):
                rows[self.indices[2, "pulse"]]["output"] = reply
            result = self.compare()
            self.assertEqual(result["observations_compared"], 8 if reply.endswith(" 1") else 4)
        self.candidate[self.indices[2, "clock"]]["output"] = "The game time is 41 tick(s)"
        self.assertEqual(self.compare()["observations_compared"], 3)

    def test_saddle_slot_exists_before_and_after_equipping(self):
        query = "execute if slots entity @e[tag=target,limit=1] saddle"
        self.scenario = self.client_case("gameplay", "saddle", {
            "prelude": [], "ticks": 3,
            "observe": {"pulse": query, "neighbor": {"client_block": ["Probe", 5, 65, 5]}}
        })
        for rows in (self.reference, self.candidate):
            for tick in range(4):
                rows[self.indices[tick, "pulse"]].update(kind="rcon", input=query, output="Test passed. Count: 1")
        self.assertEqual(self.compare()["observations_compared"], 8)
        for tick in (0, 1, 3):
            for reply in ("Test failed", "Test passed", "Test passed. Count: 2"):
                for rows in (self.reference, self.candidate):
                    rows[self.indices[tick, "pulse"]]["output"] = reply
                self.assertEqual(self.compare()["observations_compared"], 7)
            for rows in (self.reference, self.candidate):
                rows[self.indices[tick, "pulse"]]["output"] = "Test passed. Count: 1"

    def test_saddle_needs_empty_and_occupied_slot(self):
        query = "execute if items entity @e[tag=target,limit=1] saddle minecraft:saddle"
        self.scenario = self.client_case("gameplay", "saddle", {
            "prelude": [], "ticks": 3, "require_change": ["pulse"],
            "observe": {"pulse": query, "neighbor": {"client_block": ["Probe", 5, 65, 5]}}
        })
        for rows in (self.reference, self.candidate):
            for tick in range(4):
                rows[self.indices[tick, "pulse"]].update(kind="rcon", input=query, output="Test failed")
        for reply in ("Test failed", "Test passed", "Test passed. Count: 2", "Test passed. Count: 1"):
            for rows in (self.reference, self.candidate):
                rows[self.indices[1, "pulse"]]["output"] = reply
            result = self.compare()
            self.assertEqual(result["observations_compared"], 8 if reply.endswith(" 1") else 4)

    def test_block_change_needs_both_test_outcomes(self):
        query = "execute if block -1 64 5 observer[powered=true]"
        self.scenario = self.client_case("review", "pulse", {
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
        self.scenario = self.client_case("entities", "fall", {
            "prelude": [], "ticks": 3,
            "observe": {"pulse": query, "neighbor": {"client_block": ["Probe", 5, 65, 5]}}
        })
        valid = ('Item has the following entity data: {Tags:["probe1"],Pos:[1d,2d,3d],Motion:[0d,0d,0d],'
                 'Rotation:[0f,0f],UUID:[I;1,2,3,1]}')
        for rows in (self.reference, self.candidate):
            for tick in range(4):
                rows[self.indices[tick, "pulse"]].update(kind="rcon", input=query, output="No entity was found")
        for bad in ("", "No entity was found", valid.removeprefix("Item"),
                    valid.replace("probe1", "probe2"), valid.replace("1d", "1f"),
                    valid.replace("3d", "1e999d"), valid.replace("0d,0d,0d", "0d,0d"),
                    valid.replace("0f,0f", "0f"), valid.replace("0f,0f", "1e80f,0f"),
                    valid.replace("I;", ""), valid.replace("1,2,3,1", "1,2,3"),
                    valid.replace("1,2,3,1", "1,2,3,2147483648")):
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
            self.candidate[self.indices[tick, "pulse"]]["output"] = f"minecraft:redstone_lamp[lit={str(tick == 2).lower()}]"
        result = self.compare()
        self.assertEqual((result["status"], result["tick"], result["field"]), ("fail", 1, "pulse.output"))

    def test_coordinate_type_changed_in_both_lanes(self):
        for rows in (self.reference, self.candidate):
            index = self.indices[2, "pulse"]
            rows[index]["input"] = ["Probe", 4.0, 65, 5]
        result = self.compare()
        self.assertEqual((result["status"], result["observations_compared"]), ("fail", 7))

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

    def test_missing_block_report(self):
        self.addCleanup(block_states.cache_clear)
        for report in ({}, {"names": {0: "minecraft:air"}, "count": 2}):
            block_states.cache_clear()
            with patch("harness.suite.results.blocks_report", return_value=report), self.assertRaises(ValueError):
                block_states()

    def test_duplicate_client_reading_does_not_add_coverage(self):
        index = self.indices[2, "neighbor"]
        block = self.scenario["steps"][self.indices[2, "pulse"]]["client_block"]
        self.scenario["steps"][index]["client_block"] = block
        for rows in (self.reference, self.candidate):
            rows[index]["input"] = block
            rows[index]["output"] = rows[self.indices[2, "pulse"]]["output"]
        failed = self.compare()
        self.assertIn("Duplicate observation", failed["detail"])
        self.assertEqual(failed["observations_compared"], 0)

    def test_replay_rejects_writes_recorded_as_readings(self):
        index = self.indices[2, "neighbor"]
        command = "execute if entity @a run setblock 0 64 0 stone"
        step = self.scenario["steps"][index]
        del step["client_block"]
        step["rcon"] = command
        for rows in (self.reference, self.candidate):
            rows[index].update(kind="rcon", input=command, output="Changed the block at 0, 64, 0")
        result = self.compare()
        self.assertIn("Unsupported observation", result["detail"])
        self.assertEqual(result["observations_compared"], 0)

    def test_identical_unknown_client_blocks(self):
        for bad in ("42", "minecraft:unknown", "minecraft:redstone_lamp", "minecraft:redstone_lamp[lit=1]"):
            for rows in (self.reference, self.candidate):
                rows[self.indices[1, "neighbor"]]["output"] = bad
            result = self.compare()
            self.assertEqual(result["field"], "neighbor.java-ref.invalid_block_state")
            self.assertEqual(result["observations_compared"], 7)

    def test_wrong_stable_neighbor(self):
        self.candidate[self.indices[1, "neighbor"]]["output"] = "minecraft:dirt"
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


class ChangeChecks(unittest.TestCase):
    def test_absent_path_then_present_is_a_change(self):
        # farm-name-tag (#7807): CustomName is missing before the name tag is used.
        def read(output):
            return dict(kind="rcon", input="data get entity @e[tag=pig,limit=1] CustomName", output=output)
        named = "Pig has the following entity data: \"Rover\""
        missing = "Found no elements matching CustomName"
        self.assertTrue(has_change([read(missing), read(named), read(named)], [0, 1, 2]))
        self.assertFalse(has_change([read(missing), read(missing)], [0, 1]))
        self.assertFalse(has_change([read("No entity was found"), read(named)], [0, 1]))

    def test_missing_parent_of_a_nested_path_is_absent(self):
        # travel rides (#7812): vanilla names the first missing node.
        def read(output):
            return dict(kind="rcon", input="data get entity Probe RootVehicle.Attach", output=output)
        self.assertTrue(has_change([read("Found no elements matching RootVehicle"),
                                    read("Probe has the following entity data: [I; 21, 1, 1, 1]")], [0, 1]))
        self.assertFalse(has_change([read("Found no elements matching Root"),
                                     read("Probe has the following entity data: [I; 21, 1, 1, 1]")], [0, 1]))
