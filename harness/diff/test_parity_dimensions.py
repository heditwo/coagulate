"""Generation probes must identify the preset and the full chunk at the planned position."""

from pathlib import Path
import unittest
from unittest.mock import patch

from harness.config.render import read_overrides
from harness.diff import parity_dimensions as dimensions, parity_lab, parity_schedule, plan
from harness.diff.parity_fixtures import flat_steps
from harness.joinkit.wire import Tag


class GenerationTest(unittest.TestCase):
    def setUp(self):
        details = {"seed": 123456789, "preset": "minecraft:normal", "min_y": -64, "height": 384, "ticks": [0]}
        self.row = {"id": "dimension/normal", "registry": "dimension", "variant": "generate",
                    "entry": "minecraft:overworld", "pos": [8, 65, 8], "details": details}
        self.flat = dict(self.row, id="dimension/flat", details=dict(details, preset="minecraft:flat"))
        self.enterContext(patch("harness.suite.parity_map.probes", return_value=[self.row, self.flat]))
        self.case, self.owners, self.read = parity_lab.prepare([self.row])
        self.steps = flat_steps(self.case)
        for step in self.steps:
            if step["input"] == "time query gametime":
                step["output"] = f"The game time is {plan.FREEZE_TIME} tick(s)"
        self.index, = self.owners
        self.steps[self.index]["output"] = "Test passed"
        self.result = {"scenario": self.case["name"], "bots": {}, "steps": self.steps}

    def test_presets_are_isolated_and_use_default_settings(self):
        rows = [self.row, self.flat, dict(self.row, entry="minecraft:the_end"), dict(self.flat, variant="reload")]
        batches = parity_schedule.queues([dict(r, group="dimensions") for r in rows])
        self.assertEqual(batches, {"dimensions/generate": [[self.row], [self.flat],
                                                           [dict(self.row, entry="minecraft:the_end")]],
                                   "dimensions/reload": [[dict(self.flat, variant="reload")]]})
        self.assertEqual(self.case["profile"], "default")
        self.assertEqual(self.case["prelude"], [])
        flat, _, _ = parity_lab.prepare([self.flat])
        self.assertEqual(read_overrides(flat["profile"]), read_overrides("default") | {"level-type": r"minecraft\:flat"})
        with self.assertRaises(ValueError):
            parity_lab.prepare([self.row, self.flat])
        with self.assertRaises(ValueError):
            parity_lab.prepare([dict(self.row, pos=[0, 0, 0])])

    def test_generation_requires_exact_replies_and_frozen_read(self):
        self.assertEqual(self.read(self.case, self.owners, self.result), {(self.row["id"], "live", 0): True})
        for index in range(len(self.steps)):
            with patch.dict(self.steps[index], output="wrong"), self.assertRaises(ValueError):
                self.read(self.case, self.owners, self.result)
        with patch.dict(self.steps[self.index - 1], output="The game time is 59 tick(s)"), self.assertRaises(ValueError):
            self.read(self.case, self.owners, self.result)

    def test_saved_generator_types_sections_and_state(self):
        data = {"seed": Tag("long", 123456789), "generate_structures": Tag("byte", 1),
                "bonus_chest": Tag("byte", 0),
                "dimensions": Tag("compound", {"minecraft:overworld": Tag("compound", {})})}
        root = Tag("compound", {"DataVersion": Tag("int", 5141), "data": Tag("compound", data)})
        sections = [{"Y": y, "block_states": {"palette": ["minecraft:air"]},
                     "biomes": {"palette": ["minecraft:plains"]}} for y in range(-4, 20)]
        chunk = {"DataVersion": 5141, "xPos": 0, "yPos": -4, "zPos": 0, "status": "minecraft:full",
                 "sections": sections}

        def verify():
            reads = self.read(self.case, self.owners, self.result)
            dimensions.verify_save(Path("lane"), self.row, reads)
            return list(reads.values())

        with (patch.object(dimensions.anvil, "read_nbt_file", return_value=root),
              patch.object(dimensions.anvil, "read_region", return_value={(0, 0): chunk})):
            self.assertEqual(verify(), ["minecraft:air"])
            for key, bad in (("seed", Tag("int", 123456789)), ("generate_structures", Tag("byte", 0)),
                             ("dimensions", Tag("string", "x"))):
                with patch.dict(data, {key: bad}), self.assertRaises(ValueError):
                    verify()
            for key, bad in (("sections", sections + sections[:1]), ("status", "minecraft:features"), ("yPos", 0)):
                with patch.dict(chunk, {key: bad}), self.assertRaises(ValueError):
                    verify()
            with patch.dict(self.steps[self.index], output="Test failed"), self.assertRaises(ValueError):
                verify()
