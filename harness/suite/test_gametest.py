import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import gametest, results, scenario


class GameTestEvidence(unittest.TestCase):
    def simulated_run(self, name):
        plan = gametest.expected_plan(name)
        rows = [{"phase": "prelude", "kind": "rcon", "input": command, "output": "ok", "step": i}
                for i, command in enumerate(results.PRELUDE)]
        rows[0]["output"] = "The game time is 0 tick(s)"
        for row in rows[1:]:
            _, rule, value = row["input"].split()
            row["output"] = f"Game rule {rule} is now set to {value}"
        replies, _, _ = gametest.start(plan["name"])
        stopped = name in ("commands--test-stop", "commands--test-reset", "commands--test-runfailed")
        end = 13 if name == "commands--test-run-forms" else 3
        for step in plan["steps"]:
            tick, field = step["note"]
            command = step["rcon"]
            output = replies.get(command, scenario.CONTROL_REPLIES.get(field, "Test passed"))
            if field == "clock":
                output = f"The game time is {tick + 20} tick(s)"
            elif field.startswith("wall_") and tick >= end and not stopped:
                output = "Test failed"
            elif name == "commands--test-reset" and field == "wall_roof" and tick >= 2:
                output = "Test failed"
            elif field.startswith("clear_") and tick >= 2:
                output = "Test failed"
            elif field.startswith("air_") and tick < 2:
                output = "Test failed"
            elif field in ("center", "other_chunk"):
                chunk = "[0, 0]" if field == "center" else "[-1, -1]"
                status = "marked" if tick < 3 or stopped else "not marked"
                output = f"Chunk at {chunk} in minecraft:overworld is {status} for force loading"
            elif field == "instance" or field.startswith("instance_"):
                x, y, z = command.split()[-3:]
                verifying = name == "commands--test-verify"
                status = "finished" if tick >= (12 if verifying else end) and not stopped else "cleared"
                rotation = ("none", "clockwise_90", "180", "counterclockwise_90")[min(tick // 3, 3)] if verifying else "none"
                if name == "commands--test-existing":
                    rotation = "counterclockwise_90"
                if name == "commands--test-run-forms" and tick >= 4:
                    rotation = "clockwise_90"
                output = (f'{x}, {y}, {z} has the following block data: {{components:{{}},x:{x},y:{y},z:{z},'
                          'id:"minecraft:test_instance_block",data:{test:"minecraft:always_pass",'
                          f'size:[I;1,1,1],ignore_entities:0b,rotation:"{rotation}",status:"{status}"}}}}')
                if name == "commands--test-create":
                    output = output.replace("minecraft:always_pass", "suite:probe").replace("[I;1,1,1]", "[I;3,2,4]")
                if name == "commands--test-create-limits":
                    output = output.replace("minecraft:always_pass", "suite:probe").replace("[I;1,1,1]", "[I;1,48,1]")
                if name == "commands--test-create-forms":
                    output = output.replace("minecraft:always_pass", "suite:probe").replace("finished", "cleared")
                    if tick < 2:
                        output = output.replace("[I;1,1,1]", "[I;5,5,5]")
            rows.append(dict(phase="steps", step=len(rows), kind="rcon", input=command, output=output))

        def verify():
            with tempfile.TemporaryDirectory() as folder:
                for lane in ("java-ref", "coagulate"):
                    path = Path(folder) / lane
                    path.mkdir()
                    result = dict(server=lane, scenario=plan["name"], steps=rows)
                    (path / "result.json").write_text(json.dumps(result))
                return results.verify(Path(folder), plan, [], 0, False)

        return rows, verify

    def test_identical_invalid_clocks_exclude_unverified_observations(self):
        rows, verify = self.simulated_run("commands--test-create")
        for row in rows[1:len(results.PRELUDE)]:
            with patch.dict(row, output="Unknown command"):
                self.assertEqual(verify()["observations_compared"], 0)
        clocks = [row for row in rows if row["input"] == "time query gametime"]
        for row, count in zip(clocks, (0, 0, 25), strict=True):
            for value in ("001", "-0", "１９", "9223372036854775808", "-9223372036854775809",
                          "0" + row["output"].split()[4]):
                with patch.dict(row, output=f"The game time is {value} tick(s)"):
                    result = verify()
                    self.assertEqual((result["status"], result["observations_compared"]), ("fail", count))

    def test_signed_clock_limits(self):
        for value in (-(1 << 63), -1, 0, (1 << 63) - 1):
            self.assertEqual(results.game_time(f"The game time is {value} tick(s)"), value)
        for value in ("1" * 5000, "+1", "-0", "0\n", "９", "01", "١"):
            self.assertIsNone(results.game_time(f"The game time is {value} tick(s)"))

    def test_oversized_commands_must_leave_the_48_high_instance_unchanged(self):
        rows, verify = self.simulated_run("commands--test-create-limits")
        self.assertEqual(verify()["observations_equal"], 12)
        for query in gametest.TOO_LARGE:
            row = next(row for row in rows if row["input"] == query)
            with patch.dict(row, output="Created test setup for test suite:invalid"):
                self.assertEqual(verify()["observations_compared"], 0)
        row = next(row for row in rows if row["input"] == "execute if block 4 114 8 minecraft:stone")
        with patch.dict(row, output="Test failed"):
            self.assertEqual(verify()["observations_compared"], 11)

    def test_empty_failure_selection_stops_the_live_test_for_all_ten_forms(self):
        rows, verify = self.simulated_run("commands--test-runfailed")
        self.assertEqual(verify()["status"], "pass")
        self.assertEqual(len(set(gametest.FAILED_RUNS)), 10)
        for command in gametest.FAILED_RUNS:
            row = next(row for row in rows if row["input"] == command)
            with patch.dict(row, output="Running 1 test(s)..."):
                self.assertEqual(verify()["observations_compared"], 0)

    def test_camera_checks_both_directions_and_all_three_run_forms(self):
        name = "commands--test-camera"
        plan = gametest.expected_plan(name)
        replies, _, _ = gametest.start(name)
        commands = [step["rcon"] for step in plan["steps"] if "run test " in step.get("rcon", "")]
        self.assertEqual(commands, [gametest.RUN, gametest.CAMERA_MISS, *gametest.CAMERA_RUNS,
                                    gametest.CAMERA + "resetthat", gametest.CAMERA + "clearthat"])
        self.assertEqual(replies[commands[1]], "")
        self.assertEqual(replies["execute if block 4 65 7 minecraft:test_instance_block"], "Test passed")
        self.assertEqual(replies[commands[-1]], "Cleared 1 structure(s)")

    def test_run_forms_preserve_the_last_rotation_until_the_final_run_completes(self):
        rows, verify = self.simulated_run("commands--test-run-forms")
        self.assertEqual(verify()["observations_equal"], 28)
        instances = [row for row in rows if row["input"] == "data get block 4 65 7"]
        for tick, before, after in ((3, "none", "clockwise_90"), (4, "clockwise_90", "none"),
                                    (12, "cleared", "finished"), (13, "finished", "cleared")):
            with patch.dict(instances[tick], output=instances[tick]["output"].replace(before, after)):
                self.assertEqual(verify()["step"], instances[tick]["step"])

    def test_create_forms_check_default_and_unit_sizes_after_clear(self):
        rows, verify = self.simulated_run("commands--test-create-forms")
        self.assertEqual(verify()["observations_equal"], 16)
        instances = [row for row in rows if row["input"] == "data get block 4 65 7"]
        for tick, row in enumerate(instances):
            with patch.dict(row, output=instances[(tick + 2) % 4]["output"]):
                self.assertEqual(verify()["step"], row["step"])

    def test_all_test_command_probes_have_an_execution_plan_and_expected_reply(self):
        from .parity_map import probes

        planned = set()
        for name in gametest.CASES | gametest.EXHAUSTIVE:
            replies, _, _ = gametest.start(name)
            for step in gametest.expected_plan(name)["steps"]:
                command = step.get("rcon", "")
                if command.startswith("test ") or " run test " in command:
                    self.assertIn(command, replies)
                    planned.add(command.split(" run ", 1)[-1] if command.startswith("execute ") else command)
        mapped = {p["details"]["command"] for p in probes("commands") if p["class"] == "TestCommand"}
        self.assertEqual(len(mapped), 41)
        self.assertFalse(mapped - planned, mapped - planned)

    def test_position_requires_one_highlight_with_both_coordinates_in_each_command_step(self):
        rows = [{"input": "join"}, *({"input": command} for command in gametest.POSITIONS)]
        frame = {"hex": (gametest.encode_varint(gametest.CLIENTBOUND["play"].index(gametest.HIGHLIGHT))
                         + bytes.fromhex("000001400000a0430000004000002001")).hex()}
        with patch.object(gametest, "step_frames", return_value=[(1, frame), (2, frame)]):
            self.assertIsNone(gametest.highlight_failure(None, rows, 0))
        for frames in ([], [(0, frame)], [(1, frame)] * 2, [(1, {"hex": frame["hex"] + "00"})],
                       [(1, {"hex": frame["hex"][:-2] + "00"})], [(1, {"hex": frame["hex"].replace("a043", "a044")})]):
            with patch.object(gametest, "step_frames", return_value=frames + [(2, frame)]):
                self.assertIsNotNone(gametest.highlight_failure(None, rows, 0))

    def test_highlight_packets_must_precede_their_own_chat_barrier(self):
        from .test_review import chat_marker

        records = [{"start": i, "input": command} for i, command in enumerate(("Probe", *gametest.POSITIONS))]
        ident = gametest.CLIENTBOUND["play"].index(gametest.HIGHLIGHT)
        payload = gametest.encode_varint(ident) + bytes.fromhex("000001400000a0430000004000002001")
        frames = [chat_marker(0) | {"id": 125}]
        for i in (1, 2):
            frames.append(dict(type="frame", state="play", dir="s2c", name=gametest.HIGHLIGHT, id=ident,
                               t=i + 0.1, hex=payload.hex(), len=len(payload)))
            frames.append(chat_marker(i) | {"id": 125})
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "Probe.jsonl"

            def check():
                lines = [{"type": "header", "started": "1970-01-01T00:00:00+00:00"}]
                lines.extend(frame | {"seq": i} for i, frame in enumerate(frames))
                lines.append({"type": "end", "frames": len(frames), "errors": []})
                path.write_text("".join(json.dumps(row) + "\n" for row in lines))
                return gametest.highlight_failure(path, records, 0)

            self.assertIsNone(check())
            with patch.dict(frames[1], id=ident + 1):
                with self.assertRaisesRegex(ValueError, "packet identity"):
                    check()
            frames[1], frames[2] = frames[2], frames[1]
            self.assertIsNotNone(check())

    def test_locate_requires_empty_and_outside_controls_and_horizontal_distance(self):
        rows, verify = self.simulated_run("commands--test-locate")
        self.assertEqual(verify()["status"], "pass")
        for command in (gametest.LOCATE_EMPTY, gametest.LOCATE_NEAR, gametest.LOCATE_FAR):
            row = next(row for row in rows if row["input"] == command)
            with patch.dict(row, output=row["output"].replace("distance: 5", "distance: 35").replace("Found no", "Found two")):
                self.assertEqual(verify()["observations_compared"], 0)

    def test_existing_runs_keep_the_rotation_and_the_initial_position(self):
        rows, verify = self.simulated_run("commands--test-existing")
        self.assertEqual(verify()["status"], "pass")
        for command in (gametest.EXISTING, gametest.EXISTING_ALL):
            row = next(row for row in rows if row["input"] == command)
            with patch.dict(row, output="No tests to run"):
                self.assertEqual(verify()["observations_compared"], 0)
        instance = next(row for row in rows if row["input"] == "data get block 4 65 7")
        with patch.dict(instance, output=instance["output"].replace("counterclockwise_90", "none")):
            self.assertEqual(verify()["observations_compared"], 17)

    def test_reset_stops_the_run_removes_the_roof_and_keeps_the_chunk(self):
        rows, verify = self.simulated_run("commands--test-reset")
        self.assertEqual(verify()["status"], "pass")
        for command in (gametest.RESET, gametest.RESET_ALL):
            row = next(row for row in rows if row["input"] == command)
            with patch.dict(row, output="Reset 1 structure(s)"):
                self.assertEqual(verify()["observations_compared"], 0)
        for row in rows[-3:]:
            wrong = row["output"].replace("cleared", "finished").replace("is marked", "is not marked")
            with patch.dict(row, output=wrong.replace("Test failed", "Test passed")):
                self.assertEqual(verify()["observations_compared"], 17)

    def test_clear_requires_the_radius_boundary_and_no_remaining_test(self):
        rows, verify = self.simulated_run("commands--test-clear")
        self.assertEqual(verify()["status"], "pass")
        for command in (gametest.OUTSIDE, gametest.CLEAR, gametest.NEARBY):
            row = next(row for row in rows if row["input"] == command)
            with patch.dict(row, output="Cleared 2 structure(s)"):
                self.assertEqual(verify()["observations_compared"], 0)
        for row in rows:
            if row["input"].startswith("execute if block"):
                with patch.dict(row, output="Test failed" if row["output"] == "Test passed" else "Test passed"):
                    self.assertEqual(verify()["observations_compared"], 27)

    def test_create_requires_the_complete_floor_and_cleared_upper_layer(self):
        rows, verify = self.simulated_run("commands--test-create")
        self.assertEqual(verify()["observations_equal"], 50)
        for query in ("execute if block 6 66 11 minecraft:bedrock", "execute if block 4 67 8 minecraft:air"):
            row = next(row for row in rows if row["input"] == query)
            with patch.dict(row, output="Test failed"):
                self.assertEqual(verify()["observations_compared"], 49)
        row = next(row for row in rows if row["input"] == "data get block 4 65 7")
        with patch.dict(row, output=row["output"].replace("[I;3,2,4]", "[I;3,4,2]")):
            self.assertEqual(verify()["observations_compared"], 49)

    def test_batch_releases_both_the_structure_and_unrelated_forced_chunk(self):
        rows, verify = self.simulated_run("commands--test-release")
        self.assertEqual(verify()["status"], "pass")
        for command in ("forceload query 4 8", "forceload query -1 -1"):
            checks = [row for row in rows if row["input"] == command]
            self.assertEqual(len(checks), 6)
            for tick, wrong in ((2, checks[3]["output"]), (3, checks[2]["output"]), (4, "ok")):
                with patch.dict(checks[tick], output=wrong):
                    result = verify()
                    self.assertEqual((result["status"], result["observations_compared"]), ("fail", 17))

    def test_identical_incomplete_enclosures_fail_in_both_lanes(self):
        rows, verify = self.simulated_run("commands--test-enclosure")
        self.assertEqual(verify()["status"], "pass")
        for command in (gametest.PAD, gametest.RUN):
            row = next(row for row in rows if row["input"] == command)
            with patch.dict(row, output="ok"):
                self.assertEqual(verify()["observations_compared"], 0)
        rows[-1]["output"] = "Test passed"
        result = verify()
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["observations_compared"], 100)

    def test_stopped_run_never_finishes_or_releases_the_enclosure(self):
        rows, verify = self.simulated_run("commands--test-stop")
        self.assertEqual(verify()["status"], "pass")
        for command in (*gametest.NO_SELECTION, "test stop"):
            row = next(row for row in rows if row["input"] == command)
            with patch.dict(row, output="ok"):
                self.assertEqual(verify()["observations_compared"], 0)
        for row, value in zip(rows[-3:], (rows[-3]["output"].replace("cleared", "finished"), "Test failed",
                                          rows[-1]["output"].replace("is marked", "is not marked")), strict=True):
            with patch.dict(row, output=value):
                result = verify()
                self.assertEqual((result["status"], result["observations_compared"]), ("fail", 17))

    def test_incomplete_plan_fails_before_reading_either_lane(self):
        for name in (*gametest.CASES, *gametest.EXHAUSTIVE):
            plan = gametest.expected_plan(name)
            plan["steps"].pop(3)
            with self.assertRaisesRegex(ValueError, "Incomplete GameTest"):
                results.verify_records(None, plan, [], 0, True, results.EVIDENCE_VERSION, False)

    def test_verify_rejects_identical_late_rotations_and_early_completion(self):
        rows, verify = self.simulated_run("commands--test-verify")
        self.assertEqual(verify()["observations_equal"], 56)
        last = [row for row in rows if row["input"] == "data get block 58 65 79"]
        for tick in (3, 6, 9, 12):
            with patch.dict(last[tick], output=last[tick - 1]["output"]):
                result = verify()
                self.assertEqual((result["status"], result["observations_compared"]), ("fail", 55))
        with patch.dict(last[11], output=last[12]["output"]):
            self.assertEqual(verify()["observations_compared"], 55)
        start = next(row for row in rows if row["input"] == gametest.VERIFY)
        with patch.dict(start, output="Running 400 test(s)..." + start["output"]):
            self.assertEqual(verify()["observations_compared"], 0)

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
        replies, rotation, completion = gametest.start("commands--test-retry")
        self.assertIn(gametest.RETRY, replies)
        record = {"input": "data get block 4 65 7", "output": output.replace("none", "clockwise_90")}
        self.assertFalse(gametest.successful_instance(record, 3, rotation, completion))
        self.assertFalse(gametest.successful_instance(record, 5, rotation, completion))
        self.assertTrue(gametest.successful_instance(record, 6, rotation, completion))
        self.assertFalse(check(output, 2))
        self.assertTrue(check(output.replace("finished", "cleared"), 2))
        with self.assertRaises(ValueError):
            check(output.replace("z:7", "z:７"), 3)
        for value in ("8", "07", "+7", "7b", "7L", '"7"'):
            with self.assertRaisesRegex(ValueError, "Wrong block coordinates"):
                check(output.replace("z:7", f"z:{value}"), 3)
        with self.assertRaisesRegex(ValueError, "Missing block data"):
            check("The target block is not a block entity", 3)
        for old, new in (("finished", "cleared"), ("finished", "running"), ("always_pass", "other"),
                         ("components:{},", ""), ("components:{}", "components:{a:1}"),
                         ("none", "180"), ("1,1,1", "1,2,1"), ("data:{", "errors:[],data:{"),
                         ("status:", 'error_message:"failure",status:')):
            self.assertFalse(check(output.replace(old, new), 3))
