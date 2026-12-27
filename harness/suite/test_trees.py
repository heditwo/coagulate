import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import plan
from harness.suite.results import verify
from harness.suite.scenario import CONTROL_REPLIES, compile_case
from harness.suite.trees import check_tree, compare_trees, setup_reply, tree_box, tree_cases


def arena():
    return {(x, z): {"xPos": x, "zPos": z, "status": "minecraft:full",
                     "sections": [{"Y": y, "block_states": {"palette": ["minecraft:air"]}} for y in (3, 4, 5)]}
            for x in (-1, 0) for z in (-1, 0)}


class TreeCases(unittest.TestCase):
    def test_all_inputs(self):
        cases = list(tree_cases())
        self.assertEqual(len(cases), 10)
        for area, name, spec in cases:
            scenario = compile_case(area, name, spec)
            self.assertEqual(scenario["tree"], name.removeprefix("bone-meal-"))
            self.assertTrue(scenario["steps"][-1]["save"])
            self.assertTrue(any(s.get("hold") == ["Probe", "minecraft:bone_meal", 0] for s in scenario["steps"]))
            self.assertEqual(sum("use_on" in s for s in scenario["steps"]), 12)
            with self.assertRaises(ValueError):
                compile_case(area, name, spec | {"finish": []})
            with self.assertRaises(ValueError):
                compile_case(area, name, spec | {"setup": spec["setup"][:-1]})
            with self.assertRaises(ValueError):
                compile_case(area, name, spec | {"at": {}})

    def test_spruce_across_chunk_edges(self):
        cases = list(tree_cases("exhaustive"))
        self.assertEqual(len(cases), 12)
        for (area, name, spec), (x, z) in zip(cases[-2:], [(-1, 0), (0, -1)], strict=True):
            steps = compile_case(area, name, spec)["steps"]
            positions = {(x + dx, z + dz) for dx in range(2) for dz in range(2)}
            self.assertEqual({s["rcon"] for s in steps if "spruce_sapling" in s.get("rcon", "")
                              and s["note"][1] == "setup"},
                             {f"setblock {a} 64 {b} spruce_sapling[stage=1]" for a, b in positions})
            self.assertEqual([s["use_on"] for s in steps if "use_on" in s], [["Probe", 0, 64, 0]] * 12)
            box = tree_box(arena())
            box[0, 76, 0] = "minecraft:spruce_leaves"
            for a, b in positions:
                box[a, 64, b] = "minecraft:spruce_log"
            check_tree(box, spec["tree"])
            box[x, 64, z] = "minecraft:air"
            with self.assertRaises(ValueError):
                check_tree(box, spec["tree"])

    def test_planting_replies(self):
        self.assertEqual(setup_reply("fill -4 64 -4 4 64 4 water"), "Successfully filled 81 block(s)")
        self.assertEqual(setup_reply("setblock 2 64 0 dandelion"), "Changed the block at 2, 64, 0")

    def test_identical_invalid_tree_evidence(self):
        scenario = compile_case(*next(case for case in tree_cases() if case[1] == "bone-meal-oak-flower"))
        scenario["prelude"] = []
        rows = plan.expected(scenario)
        for row, step in zip(rows, scenario["steps"], strict=True):
            tick, field = step["note"]
            time = f"The game time is {42 + tick - (field == 'action')} tick(s)"
            row.update(output=CONTROL_REPLIES.get(field, "ok"), end_game_time=time)
            if field == "clock":
                row["output"] = time
            elif field == "plant":
                row["output"] = "Test failed" if tick else "Test passed"
            elif field == "base":
                row["output"] = "minecraft:oak_log[axis=y]" if tick else "minecraft:oak_sapling[stage=1]"
            elif "join" in step:
                row["output"] = {"spawned": True}
            elif field == "setup" and "rcon" in step:
                row["output"] = setup_reply(step["rcon"])
            elif step.get("rcon") == "save-off":
                row["output"] = "Automatic saving is now disabled"
            elif "save" in step:
                row["output"] = "Saving the game (this may take a moment!)Saved the game"
        box = tree_box(arena())
        box[0, 64, 0] = "minecraft:oak_log"
        box[0, 69, 0] = "minecraft:oak_leaves"
        box[2, 64, 0] = "minecraft:dandelion"
        with (tempfile.TemporaryDirectory() as folder,
              patch("harness.suite.results.block_states", return_value={"minecraft:oak_log[axis=y]",
                                                                        "minecraft:oak_sapling[stage=1]"}),
              patch("harness.suite.results.complete_trace", return_value=True),
              patch("harness.suite.results.barrier_failure", return_value=None),
              patch("harness.suite.results.missing_actions", return_value=[]),
              patch("harness.suite.results.world_problem", return_value=None),
              patch("harness.suite.results.tree_box", return_value=box)):
            def replay():
                for lane in ("java-ref", "coagulate"):
                    path = Path(folder) / lane
                    path.mkdir(exist_ok=True)
                    result = dict(server="java-ref", bots={"Probe": {}}, scenario=scenario["name"], steps=rows)
                    (path / "result.json").write_text(json.dumps(result))
                return verify(Path(folder), scenario, [], 0, True)

            self.assertEqual(replay()["status"], "pass")
            flower = next(row for row in rows if row["input"] == "setblock 2 64 0 dandelion")
            action = next(row for row in rows if row["kind"] == "use_on")
            for row, key, value in ((flower, "output", "Could not set the block"),
                                    (action, "end_game_time", "The game time is 43 tick(s)"),
                                    (rows[-1], "end_game_time", "The game time is 44 tick(s)"),
                                    (rows[-1], "output", "Saving failed")):
                original = row[key]
                row[key] = value
                result = replay()
                self.assertEqual(result["status"], "fail")
                self.assertEqual(result["observations_compared"], 0)
                self.assertNotIn("tree_blocks", result)
                row[key] = original

    def test_missing_flower_and_displaced_trunk(self):
        box = tree_box(arena())
        box[1, 64, 0] = "minecraft:oak_log"
        box[0, 69, 0] = "minecraft:oak_leaves"
        with self.assertRaises(ValueError):
            check_tree(box, "oak")
        box[0, 64, 0] = "minecraft:oak_log"
        with self.assertRaises(ValueError):
            check_tree(box, "oak-flower")
        box[2, 64, 0] = "minecraft:dandelion"
        check_tree(box, "oak-flower")

    def test_saved_positions_and_properties(self):
        chunks = arena()
        state = {"id": "minecraft:oak_leaves", "properties": {"distance": "2"}}
        for x, y, z in ((-8, 63, -8), (-1, 64, 0), (0, 80, -1), (8, 92, 8)):
            section = chunks[x // 16, z // 16]["sections"][y // 16 - 3]
            data = [0] * 256
            data[(y % 16) * 16 + z % 16] = 1 << (4 * (x % 16))
            section["block_states"] = {"palette": ["minecraft:air", state], "data": data}
        box = tree_box(chunks)
        self.assertEqual(len(box), 8670)
        self.assertEqual([pos for pos, block in box.items() if block == state],
                         [(-8, 63, -8), (-1, 64, 0), (0, 80, -1), (8, 92, 8)])
        same = compare_trees(box, box)
        self.assertEqual((same["compared"], same["equal"]), (8670, 8670))
        self.assertEqual(compare_trees(dict(reversed(box.items())), box), same)
        changed = box | {(8, 92, 8): state | {"properties": {"distance": "3"}}}
        result = compare_trees(box, changed)
        self.assertNotEqual(compare_trees(changed, changed)["reference_sha256"], same["reference_sha256"])
        self.assertEqual((result["equal"], result["position"]), (8669, [8, 92, 8]))
        del box[8, 92, 8]
        with self.assertRaises(ValueError):
            compare_trees(box, box)

    def test_invalid_section(self):
        chunks = arena()
        chunk = chunks[-1, 0]
        section = chunk["sections"].pop()
        with self.assertRaises(ValueError):
            tree_box(chunks)
        chunk["sections"].extend([section, section])
        with self.assertRaises(ValueError):
            tree_box(chunks)
        chunk["sections"].pop()
        section["block_states"]["palette"].append("minecraft:dirt")
        with self.assertRaises(ValueError):
            tree_box(chunks)

    def test_missing_growth_and_ceiling(self):
        box = tree_box(arena())
        for _, _, spec in tree_cases():
            with self.assertRaises(ValueError):
                check_tree(box, spec["tree"])
        box[0, 64, 0] = {"id": "minecraft:oak_sapling", "properties": {"stage": "1"}}
        for x in range(-4, 5):
            for z in range(-4, 5):
                box[x, 66, z] = "minecraft:stone"
        check_tree(box, "oak-ceiling")
        box[-4, 66, 4] = "minecraft:air"
        with self.assertRaises(ValueError):
            check_tree(box, "oak-ceiling")
        box[-4, 66, 4] = "minecraft:stone"
        box[0, 65, 0] = "minecraft:oak_log"
        with self.assertRaises(ValueError):
            check_tree(box, "oak-ceiling")
        box[0, 72, 0] = "minecraft:spruce_leaves"
        for x in range(2):
            for z in range(2):
                with self.assertRaises(ValueError):
                    check_tree(box, "spruce-mega")
                box[x, 64, z] = "minecraft:spruce_log"
        check_tree(box, "spruce-mega")
