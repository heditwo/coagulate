"""Brewing requires the exact inventory at each tick and after saving."""

from pathlib import Path
import unittest
from unittest.mock import patch

from harness.diff import parity_block_entities as entities, parity_brewing as brewing, parity_lab, parity_map, snbt
from harness.diff import plan
from harness.diff.parity_fixtures import flat_steps
from harness.suite import saved


class BrewingTest(unittest.TestCase):
    def setUp(self):
        self.potion = {"id": "minecraft:potion", "components": {"minecraft:potion_contents": {"potion": "minecraft:water"}}}
        reagent = {"id": "minecraft:nether_wart"}
        self.row = {"registry": "recipe", "id": "recipe/test", "entry": "minecraft:test", "variant": "brewing_stand",
                    "pos": [8, 65, 8], "details": {"ticks": [0, 1, 400, 401], "grid": [[self.potion, reagent]],
                                                  "fuel": "minecraft:blaze_powder"}}
        output = {"id": "minecraft:potion", "components": {"minecraft:potion_contents": {"potion": "minecraft:awkward"}}}
        self.enterContext(patch.object(brewing, "outputs", return_value={"minecraft:test": output}))
        self.enterContext(patch("harness.suite.parity_map.probes", return_value=[self.row]))
        self.case, self.owners, self.observe = parity_lab.prepare([self.row])
        self.steps = flat_steps(self.case)
        self.result = {"server": "java-ref", "scenario": self.case["name"], "steps": self.steps, "bots": {}}
        clock = plan.FREEZE_TIME
        self.reads = {}
        for step in self.steps:
            command = str(step["input"])
            if command.startswith("tick step "):
                clock += int(command.split()[-1])
            if command == "time query gametime":
                step["output"] = f"The game time is {clock} tick(s)"
            if step["step"] in self.owners:
                _, tick = self.owners[step["step"]]
                self.reads[tick] = step
                potion = "awkward" if tick == 401 else "water"
                slots = ['{Slot:0b,count:1,id:"minecraft:potion",components:{"minecraft:potion_contents":'
                         '{potion:"minecraft:' + potion + '"}}}']
                if tick < 401:
                    slots.append('{Slot:3b,count:1,id:"minecraft:nether_wart"}')
                if tick == 0:
                    slots.append('{Slot:4b,count:1,id:"minecraft:blaze_powder"}')
                step["output"] = ('8, 65, 8 has the following block data: {x:8,y:65,z:8,id:"minecraft:brewing_stand",'
                                  f'BrewTime:{401 - tick if tick else 0},Fuel:{19 if tick else 0},Items:['
                                  + ",".join(slots) + "]}")

    def test_frozen_steps_and_saved_result(self):
        self.assertEqual([s["input"] for s in self.steps if str(s["input"]).startswith("tick step")],
                         ["tick step 1", "tick step 399", "tick step 1"])
        reads = self.observe(self.case, self.owners, self.result)
        self.assertEqual(list(reads), parity_map.planned_reads(self.row))
        for tick in (401, 400):
            live = snbt.parse(reads[self.row["id"], "live", tick])
            saved_tag = saved.component_value(live | {"keepPacked": "0b"})
            with patch.object(entities, "saved_container", return_value=saved_tag):
                if tick == 401:
                    entities.verify_record(Path("."), {}, self.row, reads, "live")
                else:
                    with self.assertRaises(ValueError):
                        entities.verify_record(Path("."), {}, self.row, reads, "live")
        with patch.dict(self.steps[-2], output="The game time is 460 tick(s)"), self.assertRaises(ValueError):
            self.observe(self.case, self.owners, self.result)

    def test_bad_read_keeps_other_times(self):
        for tick, old, new in ((0, "blaze_powder", "coal"), (1, "Fuel:19", "Fuel:20"),
                               (400, "BrewTime:1", "BrewTime:0"), (401, "awkward", "water")):
            step = self.reads[tick]
            diffs = []
            with patch.dict(step, output=step["output"].replace(old, new)):
                reads = self.observe(self.case, self.owners, self.result, diffs=diffs)
            self.assertEqual(list(reads), [k for k in parity_map.planned_reads(self.row) if k[2] != tick])
            self.assertEqual([(d["probe_id"], d["tick"]) for d in diffs], [(self.row["id"], tick)])

    def test_dragon_breath_leaves_bottle(self):
        self.row["details"]["grid"][0][1]["id"] = "minecraft:dragon_breath"
        slots = saved.stacks(brewing.items(self.row, 401))
        self.assertEqual(slots[3][0].value, "minecraft:glass_bottle")
        with self.assertRaises(ValueError):
            brewing.scenario([self.row, self.row])
