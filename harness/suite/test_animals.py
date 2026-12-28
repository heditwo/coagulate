import unittest

from . import animals
from .results import player_inventory, verify_records, EVIDENCE_VERSION
from .scenario import authored, compile_case


class AnimalInteractions(unittest.TestCase):
    def test_nightly_roster_and_fixed_targets(self):
        plans = [compile_case(a, n, case) for a, n, case in authored("nightly") if n.startswith("animal-")]
        self.assertEqual(len(plans), 10)
        self.assertEqual({p["name"] for p in plans}, animals.NAMES)
        self.assertFalse(any(n.startswith("animal-") for _, n, _ in authored("fast")))
        for plan in plans:
            steps = plan["steps"]
            summon, = [s["rcon"] for s in steps if s.get("rcon", "").startswith("summon ")]
            interaction, = [s for s in steps if "interact" in s]
            self.assertEqual(interaction["interact"], ["Probe", summon.split()[1]])
            self.assertEqual(interaction["note"], [1, "action"])
            self.assertIn("UUID:[I;71,72,73,74]", summon)
            self.assertEqual([s["note"][0] for s in steps if s["note"][1] == "inventory"], [0, 1, 2, 3])
            self.assertIn("inventory", plan["require_change"])

    def test_target_removal_and_conversion(self):
        for case in ("bucket-axolotl", "bucket-tropical-fish", "shear-mooshroom", "milk-cow"):
            name = "entities--animal-" + case
            self.assertTrue(animals.valid_read(name, "target", 0, "Test passed. Count: 1"))
            self.assertFalse(animals.valid_read(name, "target", 0, "Test failed"))
            self.assertEqual(animals.valid_read(name, "target", 1, "Test failed"), case != "milk-cow")
            self.assertFalse(animals.valid_read(name, "target", 2, "Test passed. Count: 2"))
        name = "entities--animal-shear-mooshroom"
        self.assertTrue(animals.valid_read(name, "items", 1, "Test passed. Count: 5"))
        self.assertFalse(animals.valid_read(name, "items", 1, "Test passed. Count: 4"))
        self.assertTrue(animals.valid_read(name, "cow", 0, "No entity was found"))
        self.assertFalse(animals.valid_read(name, "cow", 1, "No entity was found"))
        self.assertTrue(animals.valid_read(name, "cow", 1, "Cow has the following entity data: 1b"))
        self.assertFalse(animals.valid_read(name, "cow", 1, "Mooshroom has the following entity data: 1b"))

    def test_incomplete_plan_is_rejected_before_comparison(self):
        for args in animals.cases():
            plan = compile_case(*args)
            plan["require_change"].remove("inventory")
            with self.assertRaisesRegex(ValueError, "Incomplete animal"):
                verify_records(None, plan, [], 0, True, EVIDENCE_VERSION, False)

    def test_empty_hand_tool_damage_and_bucket_components(self):
        def valid(case, body):
            inventory = player_inventory("Probe", "Probe has the following entity data: [" + body + "]")
            return animals.valid_inventory("entities--animal-" + case, 1, inventory)

        shears = '{Slot:0b,id:"minecraft:shears",count:1,components:{"minecraft:damage":1}}'
        self.assertTrue(valid("feed-cow", ""))
        self.assertFalse(valid("feed-cow", shears))
        self.assertTrue(valid("shear-sheep", shears))
        self.assertFalse(valid("shear-sheep", shears.replace("1}}", "1b}}")))
        self.assertFalse(valid("shear-sheep", ""))
        fish = ('{Slot:0b,id:"minecraft:tropical_fish_bucket",count:1,components:{'
                '"minecraft:bucket_entity_data":{Health:2.5f,Silent:1b,NoAI:1b},'
                '"minecraft:tropical_fish/base_color":"gray","minecraft:tropical_fish/pattern":"flopper",'
                '"minecraft:tropical_fish/pattern_color":"gray"}}')
        self.assertTrue(valid("bucket-tropical-fish", fish))
        for bad in (fish.replace("pattern_color", "other"), fish.replace("2.5f", "2.5d"), fish.replace("0b", "1b"),
                    fish.replace("gray", "orange"), fish.replace("2.5f", "2.0f")):
            self.assertFalse(valid("bucket-tropical-fish", bad))

    def test_shearing_requires_the_right_drop_and_typed_count(self):
        name = "entities--animal-shear-sheep"
        for count in (1, 2, 3):
            self.assertEqual(animals.valid_read(name, "items", 1, f"Test passed. Count: {count}"), count == 2)
        prefix = "Red Wool has the following entity data: "
        stack = '{id:"minecraft:red_wool",count:1}'
        self.assertTrue(animals.valid_read(name, "loot", 1, prefix + stack))
        self.assertTrue(animals.valid_read(name, "loot", 0, "No entity was found"))
        self.assertFalse(animals.valid_read(name, "loot", 0, prefix + stack))
        for bad in (stack.replace("red_wool", "brown_mushroom"), stack.replace(":1", ":1b"),
                    stack.replace(":1", ":4"), "{}", "{"):
            self.assertFalse(animals.valid_read(name, "loot", 1, prefix + bad))

    def test_animal_fields_require_the_observed_change_at_the_correct_tick(self):
        for case, field, label, value, bad in (
                ("feed-baby-cow", "age", "Cow", "-21599", "-23999"),
                ("feed-cow", "inlove", "Cow", "599", "0"),
                ("dye-sheep", "color", "Sheep", "14b", "16b"),
                ("shear-sheep", "sheared", "Sheep", "1b", "1"),
                ("shear-snow-golem", "pumpkin", "Snow Golem", "0b", "2b"),
                ("tempt-feed-horse", "temper", "Horse", "5", "0")):
            name = "entities--animal-" + case
            prefix = label + " has the following entity data: "
            self.assertTrue(animals.valid_read(name, field, 1, prefix + value))
            for output in ("No entity was found", prefix + bad, "Other " + prefix + value):
                self.assertFalse(animals.valid_read(name, field, 1, output))
