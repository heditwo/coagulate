"""Frozen instance checks for GameTest probes."""

from pathlib import Path
import unittest
from unittest.mock import patch

from harness.diff import parity_gametests as tests, parity_map, plan


class GameTestProbeTest(unittest.TestCase):
    prelude = ("The game time is 19 tick(s)",
               "Game rule spawn_mobs is now set to false",
               "Game rule respawn_radius is now set to 0",
               "Game rule advance_weather is now set to false",
               "Game rule random_tick_speed is now set to 0")

    def lane(self, turn):
        rotation = tests.VARIANTS[turn]
        name = f"commands--always-pass-{turn}"
        replies, _, _ = tests.gametest.start(name)
        row = {"id": f"test_instance/minecraft:always_pass/{rotation}", "registry": "test_instance",
               "entry": "minecraft:always_pass", "variant": rotation, "pos": [4, 65, 7],
               "details": {"ticks": list(range(6)), "setup": list(replies), "observe": "data get block 4 65 7"}}
        with patch.object(tests, "manifest_probes", return_value=[row]):
            case, owners = tests.scenario([row])
        result = {"steps": plan.expected(case), "scenario": name, "bots": {}}
        for record, step in zip(result["steps"], plan.steps(case), strict=True):
            tick, field = step.get("note", (0, "other"))
            output = replies.get(record["input"], tests.CONTROL_REPLIES.get(field, record.get("expect", "Test passed")))
            if record["phase"] == "prelude":
                output = self.prelude[record["step"]]
            if field == "freeze":
                output = plan.frozen_reply(plan.FREEZE_TIME) if "freeze_at" in step else plan.CLEAR_REPLY
            if field == "clock":
                output = f"The game time is {plan.FREEZE_TIME + tick} tick(s)"
            if field == "instance":
                status = "cleared" if tick < 3 else "finished"
                output = ('4, 65, 7 has the following block data: {x:4,y:65,z:7,components:{},'
                          'id:"minecraft:test_instance_block",data:{size:[I;1,1,1],ignore_entities:0b,'
                          f'test:"minecraft:always_pass",rotation:"{rotation}",status:"{status}"}}}}')
            record["output"] = output
        return row, case, owners, result

    def test_all_rotations_and_ticks(self):
        for turn in range(4):
            row, case, owners, result = self.lane(turn)
            self.assertEqual(list(tests.observations(case, owners, result)), parity_map.planned_reads(row))
            with self.assertRaises(ValueError):
                tests.scenario([row, row])
            with patch.object(tests, "manifest_probes", return_value=[row]), self.assertRaises(ValueError):
                tests.scenario([row | {"pos": [4, 66, 7]}])

    def test_only_the_initial_freeze_changes_before_save(self):
        for turn in range(4):
            _, case, owners, result = self.lane(turn)
            original = tests.gametest.expected_plan(case["name"])
            self.assertEqual(case["steps"][2:-1], original["steps"][1:])
            for index, action in enumerate(plan.freeze_steps(), len(plan.PRELUDE)):
                record = result["steps"][index]
                self.assertEqual(record["input"], action[record["kind"]])
                with patch.dict(record, output="The game is frozen"), self.assertRaises(ValueError):
                    tests.observations(case, owners, result)

    def test_saved_instance_matches_final_typed_read(self):
        for turn in range(4):
            row, case, owners, result = self.lane(turn)
            reads = tests.observations(case, owners, result)
            saved = tests.block_data(result["steps"][max(owners)]) | {"keepPacked": "0b"}
            with (patch.object(tests.anvil, "read_chunks", return_value={}),
                  patch("harness.diff.parity_lab.saved_state", return_value="minecraft:test_instance_block") as state,
                  patch.object(tests, "saved_container", return_value=saved)):
                tests.verify_save(Path("."), row, reads)
                for change in ({"keepPacked": "0"}, {"data": saved["data"] | {"status": '"cleared"'}},
                               {"data": saved["data"] | {"rotation": '"invalid"'}}):
                    with patch.dict(saved, change), self.assertRaisesRegex(ValueError, "differs from final"):
                        tests.verify_save(Path("."), row, reads)
                state.return_value = "minecraft:air"
                with self.assertRaisesRegex(ValueError, "missing saved"):
                    tests.verify_save(Path("."), row, reads)

    def test_canonical_game_time_at_every_query(self):
        for turn in range(4):
            _, case, owners, result = self.lane(turn)
            for step in result["steps"]:
                if step["input"] != "time query gametime":
                    continue
                for value in ("9223372036854775808", "-9223372036854775809", "001", "-0", "１９",
                              "0" + str(plan.game_time(step["output"]))):
                    with self.subTest(turn=turn, step=step["step"], value=value), \
                            patch.dict(step, output=f"The game time is {value} tick(s)"), \
                            self.assertRaisesRegex(ValueError, "prelude reply|missing GameTest clock"):
                        tests.observations(case, owners, result)

    def test_identical_prelude_failures_in_both_lanes(self):
        for turn in range(4):
            for index in range(len(plan.PRELUDE)):
                for lane in ("java-ref", "coagulate"):
                    _, case, owners, result = self.lane(turn)
                    result["server"] = lane
                    record = result["steps"][index]
                    for reply in ("Unknown command", "Test passed", self.prelude[index - 1]):
                        with self.subTest(turn=turn, lane=lane, index=index, reply=reply):
                            record["output"] = reply
                            with self.assertRaisesRegex(ValueError, f"prelude reply at step {index}"):
                                tests.observations(case, owners, result)

    def test_missing_clock_or_prelude(self):
        _, case, owners, result = self.lane(0)
        del result["steps"][0]["output"]
        with self.assertRaisesRegex(ValueError, "step 0"):
            tests.observations(case, owners, result)
        case["prelude"] = []
        result["steps"] = result["steps"][len(plan.PRELUDE):]
        for index, record in enumerate(result["steps"]):
            record["step"] = index
        with self.assertRaisesRegex(ValueError, "incomplete"):
            tests.observations(case, owners, result)

    def test_invalid_instance_setup_or_clock(self):
        _, case, owners, result = self.lane(1)
        steps = result["steps"]
        first, _, early, finish, _, last = owners
        for index, old, new in [(first, "always_pass", "other"), (first, "clockwise_90", "none"),
                                (early, "cleared", "finished"), (finish, "finished", "cleared"),
                                (last, 'status:', 'error:"failed",status:'),
                                (finish - 1, str(plan.FREEZE_TIME + 3), str(plan.FREEZE_TIME + 2)),
                                (first - 2, "Test passed", "Test failed"), (-1, "Saved", "Failed")]:
            record = steps[index]
            self.assertIn(old, record["output"])
            with patch.dict(record, output=record["output"].replace(old, new)), self.assertRaises(ValueError):
                tests.observations(case, owners, result)
