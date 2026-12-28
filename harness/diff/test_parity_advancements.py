"""Controls for inventory advancement observations and packet evidence."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import parity_advancements as criteria, parity_lab, parity_map, plan


class InventoryCriteriaTest(unittest.TestCase):
    def setUp(self):
        self.row = {"registry": "trigger_type", "entry": "minecraft:inventory_changed", "pos": [8, 65, 8],
                    "variant": "criterion", "id": "trigger_type/inventory_changed/minecraft:story/mine_diamond/diamond/criterion",
                    "details": {"award": True, "ticks": [0, 1], "criterion": {
                        "advancement": "minecraft:story/mine_diamond", "criterion": "diamond",
                        "conditions": {"items": [{"items": "minecraft:diamond"}]}}}}
        self.case, self.owners, self.read = parity_lab.prepare([self.row])
        self.steps = plan.expected(self.case)
        self.result = {"scenario": self.case["name"], "server": "java-ref", "steps": self.steps,
                       "bots": {"Probe": {"errors": [], "disconnect_reason": None}}}
        clock = 34
        for step in self.steps:
            command = step["input"]
            output = step.get("expect")
            if command == "tick step 1":
                clock += 1
            if command == "time query gametime":
                output = f"The game time is {clock} tick(s)"
            elif step["phase"] == "prelude":
                _, name, value = command.split()
                output = f"Game rule {name} is now set to {value}"
            elif step["kind"] == "join":
                output = {"spawned": True, "whitelist": "Added Probe to the whitelist"}
            elif command == "give Probe minecraft:diamond":
                output = "Gave 1 [Diamond] to Probe"
                self.grant = step["step"]
            step.update(output=output, end_game_time=f"The game time is {clock} tick(s)")

    def test_only_matching_sequences_and_simple_predicates(self):
        for item in (["minecraft:iron_ingot"], "minecraft:diamond\nstop"):
            with patch.dict(self.row["details"]["criterion"], conditions={"items": [{"items": item}]}):
                with self.assertRaises(ValueError):
                    parity_lab.prepare([self.row])
        other = dict(self.row, details=dict(self.row["details"], criterion={
            "advancement": "minecraft:story/smelt_iron", "criterion": "iron",
            "conditions": {"items": [{"items": "minecraft:iron_ingot"}]}}))
        self.assertEqual(criteria.select_item([self.row, other], "minecraft:diamond"), [self.row])
        self.assertEqual(criteria.select_item([self.row, other], "minecraft:air"), [])
        for probes in ([self.row, self.row], [self.row, other]):
            with self.assertRaises(ValueError):
                parity_lab.prepare(probes)

    def test_final_item_separates_incomplete_and_complete_reads(self):
        items = [{"items": f"minecraft:{color}_froglight"} for color in ("ochre", "pearlescent", "verdant")]
        for conditions, count in (({"items": items}, 3), ({"slots": {"occupied": {"min": 10}}}, 10)):
            with patch.dict(self.row["details"]["criterion"], conditions=conditions):
                case, owners = criteria.scenario([self.row])
                first, last = owners
                grants = [(i, step["rcon"]) for i, step in enumerate(plan.steps(case))
                          if step.get("rcon", "").startswith("give Probe ")]
                self.assertEqual(len(grants), count)
                self.assertEqual(len({command for _, command in grants}), count)
                self.assertLess(grants[-2][0], first)
                self.assertLess(first, grants[-1][0])
                self.assertLess(grants[-1][0], last)
        for conditions in ({"items": items * 2}, {"slots": {"occupied": {"min": 11}}},
                           {"items": items, "player": {}}, {"items": []}):
            with patch.dict(self.row["details"]["criterion"], conditions=conditions), self.assertRaises(ValueError):
                criteria.scenario([self.row])

    def test_tag_uses_first_generated_member(self):
        tag = "#minecraft:diamond_tool_materials"
        tags = {}
        with (patch.dict(self.row["details"]["criterion"], conditions={"items": [{"items": tag}]}),
              patch.object(criteria, "item_registry", return_value=({"minecraft:diamond"}, tags))):
            for choices in (None, [], ["minecraft:invalid"]):
                tags[tag] = choices
                with self.assertRaisesRegex(ValueError, "no generated item"):
                    criteria.scenario([self.row])
            tags[tag] = ["minecraft:diamond"]
            self.assertEqual(criteria.select_item([self.row], tag), [self.row])
            self.assertEqual(criteria.scenario([self.row])[0], self.case)

    def test_frozen_reads_and_setup(self):
        first, last = self.owners
        self.assertEqual(self.steps[last]["input"],
                         "execute if entity @a[name=Probe,advancements={minecraft:story/mine_diamond={diamond=true}}]")
        self.assertEqual(self.read(self.case, self.owners, self.result),
                         dict(zip(parity_map.planned_reads(self.row), (False, True))))
        for i, change in [(0, {"output": None}), (3, {"output": "Unknown command"}),
                          (self.grant, {"output": "Unknown item"}), (last, {"end_game_time": "The game time is 34 tick(s)"}),
                          (first + 1, {"output": "The game time is 35 tick(s)"}), (-1, {"output": "Failed"})]:
            with patch.dict(self.steps[i], change), self.assertRaises(ValueError):
                self.read(self.case, self.owners, self.result)
        with patch.dict(self.steps[last], output="Unknown command"):
            self.assertEqual(len(self.read(self.case, self.owners, self.result)), 1)

    def test_packet_and_save_required_even_for_equal_selectors(self):
        name, key = criteria.target(self.row)
        stamp = "2026-12-28 11:22:54 +0000"
        reads = self.read(self.case, self.owners, self.result)
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            save = folder / "world/players/advancements/abc.json"
            save.parent.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "incomplete advancement trace"):
                criteria.verify_lane(folder, [self.row], self.result, reads, [])
            for index, date, before, after, valid in (
                    (self.grant, stamp, False, True, True), (self.grant - 1, stamp, False, True, False),
                    (self.grant + 1, stamp, False, True, False), (None, stamp, False, True, False),
                    (self.grant, None, False, True, False), (self.grant, stamp, True, True, False),
                    (self.grant, stamp.replace(":54 ", ":55 "), False, True, False),
                    (self.grant, stamp, False, False, False)):
                save.write_text(json.dumps({"DataVersion": 5141, name: {"criteria": {key: date}}}))
                values = dict(zip(reads, (before, after)))
                errors = []
                awards = {} if index is None else {(name, key): (index, 1798456974554)}
                with patch.object(criteria, "awards", return_value=("abc", awards)):
                    criteria.verify_lane(folder, [self.row], self.result, values, errors)
                report = parity_map.batch_report([self.row], {"java-ref": values, "coagulate": values}, errors)
                self.assertEqual(report["parity"][0]["status"], "pass" if valid else "missing")
