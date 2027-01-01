import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import plan
from .placement_reads import check_batch, check_lane, check_saved_cells, placement_batch, selected_states


class PlacementReads(unittest.TestCase):
    def setUp(self):
        self.rows = [{"entry": "minecraft:" + name, "pos": [8, 65, z], "details": {"state": "minecraft:" + name}}
                     for name, z in (("air", 8), ("stone", 24))]
        self.steps = []

        def add(command, output, phase="steps", kind="rcon"):
            self.steps.append(dict(step=len(self.steps), phase=phase, kind=kind, input=command, output=output))

        clock = "time query gametime"
        add(clock, "The game time is 47 tick(s)", "prelude")
        for command in plan.PRELUDE[1:]:
            _, key, value = command.split()
            add(command, f"Game rule {key} is now set to {value}", "prelude")
        add("forceload add 8 8", "Marked chunk [0, 0] in minecraft:overworld to be force loaded")
        add("forceload add 8 24", "Marked chunk [0, 1] in minecraft:overworld to be force loaded")
        add(plan.CLEAR_WEATHER, plan.CLEAR_REPLY)
        add(plan.FREEZE_TIME, plan.frozen_reply(plan.FREEZE_TIME), kind="freeze_at")
        add(clock, f"The game time is {plan.FREEZE_TIME} tick(s)")
        add("setblock 8 65 8 minecraft:air", "Could not set the block")
        add("setblock 8 65 24 minecraft:stone", "Changed the block at 8, 65, 24")
        add("execute if block 8 65 8 minecraft:air", "Test passed")
        add("execute if block 8 65 24 minecraft:stone", "Test passed")
        add(clock, f"The game time is {plan.FREEZE_TIME} tick(s)")
        add(3, None, kind="sleep")
        add(True, "Saving the game (this may take a moment!)Saved the game", kind="save")
        self.result = dict(server="java-ref", scenario="placement", bots={}, steps=self.steps)

    def test_frozen_window_and_exact_step_binding(self):
        self.assertEqual(check_lane(self.rows, "java-ref", self.result), f"The game time is {plan.FREEZE_TIME} tick(s)")
        for value in ("-0", "４９", "049", "9223372036854775808"):
            reply = f"The game time is {value} tick(s)"
            with patch.dict(self.steps[9], output=reply), patch.dict(self.steps[14], output=reply), self.assertRaises(ValueError):
                check_lane(self.rows, "java-ref", self.result)
        for index, change in [(0, {"step": False}), (9, {"output": "ok"}), (10, {"error": "failed"}),
                              (11, {"output": "Could not set the block"}), (12, {"output": "Test failed"}),
                              (13, {"input": self.steps[12]["input"]}), (13, {"expect": "Test failed"}),
                              (14, {"output": "The game time is 50 tick(s)"}), (15, {"input": 1})]:
            with self.subTest(index=index), patch.dict(self.steps[index], change), self.assertRaises(ValueError):
                check_lane(self.rows, "java-ref", self.result)
        for steps in (self.steps[:-1], self.steps + [self.steps[-1]], self.steps[:8] + self.steps[9:]):
            with self.assertRaises(ValueError):
                check_lane(self.rows, "java-ref", self.result | {"steps": steps})
        with self.assertRaises(ValueError):
            check_lane(self.rows, "coagulate", self.result)

    def test_collect_only_explicit_placement_failures_after_validating_the_lane(self):
        rows = [row | {"id": f"probe/{i}"} for i, row in enumerate(self.rows)]
        failed = {"previous"}
        self.steps[12]["output"] = "Test failed"
        with self.assertRaises(ValueError):
            check_lane(rows, "java-ref", self.result | {"errors": ["timeout"]}, failed=failed)
        self.assertEqual(failed, {"previous"})
        with self.assertRaises(ValueError):
            check_lane(rows, "java-ref", self.result)
        for index, change in [(5, {"output": "Test failed", "expect": "Test passed"}),
                              (11, {"output": "Could not set the block"}),
                              (12, {"expect": "Test failed"}), (12, {"error": "bad input"}),
                              (13, {"output": "Test failed", "expect": "Test passed"}), (13, {"output": "Test failed "}),
                              (14, {"output": "The game time is 50 tick(s)"}), (15, {"output": ""})]:
            with self.subTest(index=index, change=change), patch.dict(self.steps[index], change):
                with self.assertRaises(ValueError):
                    check_lane(rows, "java-ref", self.result, failed=failed)
                self.assertEqual(failed, {"previous"})
        self.assertEqual(check_lane(rows, "java-ref", self.result, failed=failed), f"The game time is {plan.FREEZE_TIME} tick(s)")
        self.assertEqual(failed, {"previous", "probe/0"})
        self.steps[13]["output"] = "Test failed"
        check_lane(rows, "java-ref", self.result, failed=failed)
        self.assertEqual(failed, {"previous", "probe/0", "probe/1"})

    def test_debug_reads_share_one_chunk_and_do_not_write_blocks(self):
        rows = [row | {"pos": [1, 70, z]} for row, z in zip(self.rows, (1, 3))]
        frozen = [dict(kind="rcon", phase="steps", input="tick freeze", output="The game is frozen"),
                  dict(kind="rcon", phase="steps", input="time query gametime", output="The game time is 0 tick(s)")]
        steps = [dict(s) for s in self.steps[:6] + frozen + self.steps[12:]]
        steps[3]["output"] = "Game rule advance_weather is already set to false"
        steps[5]["input"] = "forceload add 1 1"
        steps[10]["output"] = "The game time is 0 tick(s)"
        for i, row in enumerate(rows, 8):
            steps[i]["input"] = f"execute if block 1 70 {row['pos'][2]} {row['entry']}"
        for i, step in enumerate(steps):
            step["step"] = i
        result = self.result | {"scenario": "debug", "steps": steps}
        self.assertEqual(check_lane(rows, "java-ref", result, "debug"), "The game time is 0 tick(s)")
        for i, change in [(3, {"output": "Game rule advance_weather is now set to false"}),
                          (6, {"input": 39}), (6, {"output": "done"}), (8, {"input": "setblock 1 70 1 minecraft:air"}),
                          (9, {"input": steps[8]["input"]}), (10, {"output": "The game time is 50 tick(s)"})]:
            with self.subTest(step=i), patch.dict(steps[i], change), self.assertRaises(ValueError):
                check_lane(rows, "java-ref", result, "debug")

    def test_saved_debug_cells_require_the_report_and_the_exact_world_positions(self):
        rows = [row | {"id": f"block/{i}/debug", "pos": [1, 70, z]}
                for i, (row, z) in enumerate(zip(self.rows, (1, 3)))]
        expected = {r["id"]: r["entry"] for r in rows}
        packed = [0] * 256
        packed[6 * 16 + 3] = 1 << 4
        states = {"palette": ["minecraft:air", "minecraft:stone"], "data": packed}
        section = {"Y": 4, "block_states": states}
        chunk = {"xPos": 0, "zPos": 0, "status": "minecraft:full", "sections": [section]}
        with tempfile.TemporaryDirectory() as tmp, patch("harness.diff.worlddiff.defaults", return_value={}), \
                patch("harness.diff.anvil.read_chunks", return_value={(0, 0): chunk}) as read:
            folder = Path(tmp)
            report = folder / "saved-blocks.json"
            report.write_text(json.dumps(expected))
            check_saved_cells(folder, rows)
            read.assert_called_once_with(folder / "world")
            for change in ({"xPos": 1}, {"status": "minecraft:empty"}, {"sections": [section, section]}):
                with patch.dict(chunk, change), self.assertRaises(ValueError):
                    check_saved_cells(folder, rows)
            for data in (packed[:-1], [0] * 256):
                with patch.dict(states, data=data), self.assertRaises(ValueError):
                    check_saved_cells(folder, rows)
            for wrong in ({}, expected | {"extra": "minecraft:air"}, expected | {"block/1/debug": "minecraft:air"}):
                report.write_text(json.dumps(wrong))
                with self.assertRaisesRegex(ValueError, "report"):
                    check_saved_cells(folder, rows)

    def test_explicit_states_bind_order_image_and_both_result_files(self):
        rows = [row | {"id": f"block/{i}/placement", "details": row["details"] | {"state_id": i},
                       "class": "Block", "registry": "block", "variant": "placement"}
                for i, row in zip((8, 139), self.rows)]
        with patch("harness.suite.placement_reads.probes", return_value=rows):
            self.assertEqual(selected_states([139, 8]), rows[::-1])
            for ids in ([], [8, 8], [8, 138], [-1], [True], list(range(257))):
                with self.assertRaises(ValueError):
                    selected_states(ids)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image = "sha256:" + "a" * 64
            results = [row | {"status": "fail", "diffs": 7} for row in rows]
            (folder / "batch.json").write_text(json.dumps({"parity": results, "candidate_image_id": image}))
            parity = folder / "parity.json"
            parity.write_text(json.dumps(results))
            for lane in ("java-ref", "coagulate"):
                path = folder / "placement" / lane
                path.mkdir(parents=True)
                (path / "result.json").write_text(json.dumps(self.result | {"server": lane}))
            check_batch(folder, rows, image)
            self.steps[13]["output"] = "Test failed"
            for lane in ("java-ref", "coagulate"):
                path = folder / "placement" / lane
                (path / "result.json").write_text(json.dumps(self.result | {"server": lane}))
            cells = {row["id"]: "minecraft:air" for row in rows}
            with patch("harness.suite.placement_reads.saved_cells", return_value=cells):
                check_batch(folder, rows, image, saved_cells=True)
                cells[rows[0]["id"]] = "minecraft:stone"
                with self.assertRaisesRegex(ValueError, "expected minecraft:air"):
                    check_batch(folder, rows, image, saved_cells=True)
            for wrong in (image[:-1], "sha256:" + "b" * 64):
                with self.assertRaisesRegex(ValueError, "image"):
                    check_batch(folder, rows, wrong)
            with self.assertRaisesRegex(ValueError, "roster"):
                check_batch(folder, rows[::-1], image)
            parity.write_text(json.dumps(results[:-1]))
            with self.assertRaisesRegex(ValueError, "disagree"):
                check_batch(folder, rows, image)

    def test_regenerate_the_requested_batch_including_a_short_last_batch(self):
        with patch("harness.suite.placement_reads.probes", return_value=self.rows * 2):
            self.assertEqual(placement_batch(1, 3), self.rows[1:])
            for index, size in ((-1, 3), (2, 3), (0, 0), (0, 257)):
                with self.assertRaises(ValueError):
                    placement_batch(index, size)
