import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import gametest, results, scenario


class GameTestEvidence(unittest.TestCase):
    def test_identical_incomplete_enclosures_fail_in_both_lanes(self):
        plan = gametest.expected_plan("commands--test-enclosure")
        rows = [{"phase": "prelude", "kind": "rcon", "input": command, "output": "ok", "step": i}
                for i, command in enumerate(results.PRELUDE)]
        replies, _ = gametest.start(plan["name"])
        for step in plan["steps"]:
            tick, field = step["note"]
            command = step["rcon"]
            output = replies.get(command, scenario.CONTROL_REPLIES.get(field, "Test passed"))
            if field == "clock":
                output = f"The game time is {tick + 20} tick(s)"
            elif field.startswith("wall_") and tick == 3:
                output = "Test failed"
            elif field == "instance":
                status = "finished" if tick == 3 else "cleared"
                output = ('4, 65, 7 has the following block data: {components:{},x:4,y:65,z:7,'
                          'id:"minecraft:test_instance_block",data:{test:"minecraft:always_pass",'
                          'size:[I;1,1,1],ignore_entities:0b,rotation:"none",status:"' + status + '"}}')
            rows.append(dict(phase="steps", step=len(rows), kind="rcon", input=command, output=output))

        def verify():
            with tempfile.TemporaryDirectory() as folder:
                for lane in ("java-ref", "coagulate"):
                    path = Path(folder) / lane
                    path.mkdir()
                    result = dict(server=lane, scenario=plan["name"], steps=rows)
                    (path / "result.json").write_text(json.dumps(result))
                return results.verify(Path(folder), plan, [], 0, False)

        self.assertEqual(verify()["status"], "pass")
        for command in (gametest.PAD, gametest.RUN):
            row = next(row for row in rows if row["input"] == command)
            with patch.dict(row, output="ok"):
                self.assertEqual(verify()["observations_compared"], 0)
        rows[-1]["output"] = "Test passed"
        result = verify()
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["observations_compared"], 100)

    def test_incomplete_plan_fails_before_reading_either_lane(self):
        for name in (*gametest.CASES, "commands--test-enclosure", "commands--test-grid"):
            plan = gametest.expected_plan(name)
            plan["steps"].pop(3)
            with self.assertRaisesRegex(ValueError, "Incomplete GameTest"):
                results.verify_records(None, plan, [], 0, True, results.EVIDENCE_VERSION, False)

    def test_grid_wraps_after_eight_tests(self):
        case = gametest.grid()
        reads = list(case["observe"].values())
        self.assertEqual(len(set(reads)), 9)
        self.assertEqual(reads[-2:], ["data get block 46 65 7", "data get block 4 65 15"])
        self.assertEqual(case["setup"][0]["rcon"], gametest.GRID_LOAD)
        self.assertEqual(case["setup"][2], gametest.MULTIPLE)
        self.assertEqual(len(case["setup"]), 12)

    def test_enclosure_excludes_center_and_test_block(self):
        case = gametest.enclosure()
        plan = scenario.compile_case("commands", "test-enclosure", case)
        walls = {case["observe"][name] for name in plan["require_change"]}
        self.assertEqual(len(walls), 25)
        for pos in ("4 65 7", "4 66 8"):
            self.assertNotIn(f"execute if block {pos} minecraft:barrier", walls)
        self.assertIn("execute if block 4 67 8 minecraft:barrier", walls)

    def test_rotation_cases_match_the_generated_map(self):
        from . import matrix, parity_map
        cases = list(matrix.generated("nightly", "commands"))
        definition = ("minecraft:always_pass", {}, list(range(6)))
        with patch("harness.suite.gametest_map.instances", return_value=[definition]):
            rows = list(parity_map.gametest_probes({}, gametest.ROTATIONS))
        self.assertEqual(len(cases), 4)
        for (area, name, case), row in zip(cases, rows, strict=True):
            plan = scenario.compile_case(area, name, case)
            command, rotation = gametest.CASES[plan["name"]]
            self.assertEqual(rotation, row["variant"])
            self.assertEqual(command, row["details"]["setup"][1])
            self.assertEqual(case["setup"][:2], row["details"]["setup"])
            self.assertEqual(case["observe"]["instance"], row["details"]["observe"])
            self.assertEqual(list(range(case["ticks"] + 1)), row["details"]["ticks"])

    def test_builtin_test_covers_setup_start_and_completion(self):
        case = next(case for area, name, case in scenario.authored("nightly")
                    if (area, name) == ("commands", "always-pass"))
        self.assertIn(gametest.RUN, case["setup"])
        self.assertEqual(case["ticks"], 5)
        self.assertEqual(case["observe"], {"instance": "data get block 4 65 7"})

    def test_finished_with_an_error_is_not_success(self):
        output = ('4, 65, 7 has the following block data: {components:{},x:4,y:65,z:7,id:"minecraft:test_instance_block",'
                  'data:{test:"minecraft:always_pass",size:[I;1,1,1],ignore_entities:0b,'
                  'rotation:"none",status:"finished"}}')

        def check(text, tick):
            return gametest.successful_instance({"input": "data get block 4 65 7", "output": text}, tick)

        self.assertTrue(check(output, 3))
        self.assertFalse(check(output, 2))
        self.assertTrue(check(output.replace("finished", "cleared"), 2))
        with self.assertRaisesRegex(ValueError, "Wrong block coordinates"):
            check(output.replace("z:7", "z:8"), 3)
        with self.assertRaisesRegex(ValueError, "Missing block data"):
            check("The target block is not a block entity", 3)
        for old, new in (("finished", "cleared"), ("finished", "running"), ("always_pass", "other"),
                         ("components:{},", ""), ("components:{}", "components:{a:1}"),
                         ("none", "180"), ("1,1,1", "1,2,1"), ("data:{", "errors:[],data:{"),
                         ("status:", 'error_message:"failure",status:')):
            self.assertFalse(check(output.replace(old, new), 3))
