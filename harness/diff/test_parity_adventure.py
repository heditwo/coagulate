"""Test adventure visibility, live predicate windows and the saved biome."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.diff import parity_advancements as criteria, parity_adventure as adventure, parity_lab, parity_map
from harness.diff import plan
from harness.diff.parity_fixtures import flat_steps


class AdventureTest(unittest.TestCase):
    def setUp(self):
        self.biome = "minecraft:jagged_peaks"
        predicate = {"minecraft:location": {"biomes": self.biome}}
        case = {"advancement": adventure.VISIT, "criterion": self.biome,
                "conditions": {"player": {"type": "minecraft:entity_properties", "entity": "this", "predicate": predicate}}}
        self.row = {"registry": "trigger_type", "variant": "criterion", "entry": adventure.LOCATION, "id": "location",
                    "pos": [8, 65, 8], "details": {"award": True, "ticks": [0, 1], "criterion": case}}
        self.enterContext(patch("harness.suite.parity_map.probes", return_value=[self.row]))
        self.case, self.owners, self.read = parity_lab.prepare([self.row])
        self.steps = flat_steps(self.case)
        self.result = {"steps": self.steps, "server": "java-ref", "scenario": self.case["name"],
                       "bots": {"Probe": {"errors": [], "disconnect_reason": None}}}
        clock = plan.FREEZE_TIME
        for step in self.steps:
            if step["kind"] == "join":
                step["output"] = {"whitelist": "Added Probe to the whitelist", "spawned": True}
            if step["input"] == "tick step 1":
                clock += 1
            step["end_game_time"] = f"The game time is {clock} tick(s)"
            if step["input"] == "time query gametime":
                step["output"] = step["end_game_time"]
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def test_both_predicates_and_saved_block_position(self):
        reads = self.read(self.case, self.owners, self.result)
        self.assertEqual(list(reads.values()), [False, True])
        for index in self.owners:
            positive = self.steps[index]["input"]
            self.assertIn('"minecraft:jagged_peaks":true', positive)
            self.assertEqual(self.steps[index - 1]["input"], positive.replace(":true", ":false"))
            with patch.dict(self.steps[index - 1], output="unknown"), self.assertRaises(ValueError):
                self.read(self.case, self.owners, self.result)
        data = [0] * 64
        data[6] = 1 << 8
        section = {"Y": 4, "biomes": {"palette": ["minecraft:plains", self.biome], "data": data}}
        chunk = {"status": "minecraft:full", "xPos": 0, "zPos": 0, "sections": [section]}
        with (patch.object(adventure, "verify_client_blocks"),
              patch.object(adventure.anvil, "read_chunks", return_value={(0, 0): chunk})):
            window = adventure.verify_action(self.folder, self.result, self.row, 0)
            self.assertTrue(self.steps[window.start]["input"].startswith("fillbiome "))
            data[6] <<= 1
            with self.assertRaisesRegex(ValueError, "biome"):
                adventure.verify_action(self.folder, self.result, self.row, 0)

    def test_award_needs_root_and_trigger_in_separate_windows(self):
        reads = self.read(self.case, self.owners, self.result)
        path = self.folder / "world/players/advancements"
        path.mkdir(parents=True)
        stamp = "2026-12-28 11:22:54 +0000"
        millis = 1798456974554
        root, target = (adventure.ROOT, "killed_something"), (adventure.VISIT, self.biome)
        saved = {"DataVersion": 5141, root[0]: {"criteria": {root[1]: stamp}, "done": True},
                 target[0]: {"criteria": {target[1]: stamp}, "done": False}}
        (path / "abc.json").write_text(json.dumps(saved))
        defs = {root[0]: {"criteria": {root[1]: {}}, "requirements": [[root[1]]]},
                target[0]: {"criteria": {target[1]: {}, "other": {}}, "requirements": [[target[1]], ["other"]]}}
        damage, = [s["step"] for s in self.steps if str(s["input"]).startswith("damage ")]
        start, = [s["step"] for s in self.steps if str(s["input"]).startswith("fillbiome ")]
        packets = {root: (damage, millis)}
        with (patch.object(adventure, "verify_action", return_value=range(start, start + 2)),
              patch.object(criteria, "awards", return_value=("abc", packets)),
              patch.object(criteria, "advancement_definitions", return_value=defs)):
            for index in (start - 1, start, start + 1, start + 2):
                packets[target] = (index, millis)
                diffs = []
                criteria.verify_lane(self.folder, [self.row], self.result, reads, diffs)
                self.assertEqual(bool(diffs), index not in (start, start + 1))
            del packets[root]
            with self.assertRaisesRegex(ValueError, "root"):
                criteria.verify_lane(self.folder, [self.row], self.result, reads, [])
