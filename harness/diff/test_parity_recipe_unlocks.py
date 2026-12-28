"""Negative controls for recipe criterion actions and display evidence."""

import unittest
from unittest.mock import patch

from harness.diff import parity_advancements, parity_recipe_unlocks as unlocks, plan
from harness.joinkit.decoders import CLIENTBOUND
from harness.joinkit.wire import Tag, encode_varint


def row(recipe):
    name = "minecraft:" + recipe
    return {"registry": "trigger_type", "variant": "criterion", "id": recipe, "entry": unlocks.TRIGGER,
            "details": {"ticks": [0, 1], "award": True, "criterion": {
                "advancement": "minecraft:recipes/misc/" + recipe, "criterion": "has_the_recipe",
                "conditions": {"recipes": name}}}}


class RecipeUnlockTest(unittest.TestCase):
    def setUp(self):
        displays = {"minecraft:diamond_block": [12], "minecraft:map_cloning": list(range(20, 28)), unlocks.FIRST: [1]}
        self.enterContext(patch.object(unlocks, "displays", return_value=displays))

    def test_grant_counts_and_ownership(self):
        rows = [row("diamond_block"), row("map_cloning")]
        case, owners = parity_advancements.scenario(rows)
        steps = plan.expected(case)
        grants = [s for s in steps if str(s["input"]).startswith("recipe give ")]
        self.assertEqual([s["expect"] for s in grants], ["Unlocked 1 recipe(s) for Probe", "Unlocked 8 recipe(s) for Probe"])
        self.assertEqual([s["input"] for s in grants],
                         ["recipe give Probe minecraft:diamond_block", "recipe give Probe minecraft:map_cloning"])
        self.assertEqual([(r["id"], tick) for r, tick, _ in owners.values()],
                         [(r["id"], tick) for tick in (0, 1) for r in rows])
        for bad in ([row("crafting_table")], [row("missing")], [rows[0], rows[0]]):
            with self.assertRaises(ValueError):
                parity_advancements.scenario(bad)

    def test_display_identity_and_exact_steps(self):
        add = encode_varint(CLIENTBOUND["play"].index("recipe_book_add"))
        entries = [encode_varint(i) + bytes([3, 0, 0, 0, 0, 0, 0, 2 if i == 1 else 3]) for i in range(28)]
        self.enterContext(patch.object(unlocks, "display_entries", return_value=entries))

        def frame(step, raw):
            return step, {"name": "recipe_book_add", "hex": raw.hex()}

        def verify(frames):
            steps = [{"kind": "rcon"}, {"kind": "join"}]
            with patch.object(unlocks, "step_frames", return_value=frames):
                unlocks.verify_displays(None, steps, {"minecraft:diamond_block": 12, "minecraft:map_cloning": 13})

        empty = frame(1, add + b"\x00\x01")
        first = frame(1, add + b"\x01" + entries[1] + b"\x00")
        diamond = frame(12, add + b"\x01" + entries[12] + b"\x00")
        raw = add + b"\x08" + b"".join(entries[20:28]) + b"\x00"
        maps = frame(13, raw)
        valid = [empty, first, diamond, maps]
        verify(valid)
        for index, item in enumerate(valid):
            for replacement in ([], [item, item], [(item[0] + 1, item[1])],
                                [(item[0], {"name": "recipe_book_remove"})]):
                with self.subTest(index=index, replacement=replacement), self.assertRaises(ValueError):
                    verify(valid[:index] + replacement + valid[index + 1:])
        for bad in (raw[:-2], raw + b"\x00", add + b"\x08" + b"".join(entries[20:28][::-1]) + b"\x00"):
            with self.assertRaises(ValueError):
                verify(valid[:-1] + [frame(13, bad)])
        for offset in range(len(raw)):
            changed = bytearray(raw)
            changed[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                verify(valid[:-1] + [frame(13, changed)])

    def test_component_bearing_entries_keep_their_exact_bytes(self):
        add = encode_varint(CLIENTBOUND["play"].index("recipe_book_add"))
        entry = bytes([12, 3, 0, 5, 17, 1, 1, 0, 3, 1, 0, 0, 0, 0, 3])
        with patch.object(unlocks, "display_entries", return_value={12: entry}):
            self.assertEqual(unlocks.grant_packet([12]), add + b"\x01" + entry + b"\x00")

    def test_saved_recipes_and_highlights_match_unlocks(self):
        table = Tag("string", unlocks.FIRST)
        diamond = Tag("string", "minecraft:diamond_block")
        fields = {"recipes": Tag("list", [diamond, table], "string"),
                  "toBeDisplayed": Tag("list", [table, diamond], "string")}
        data = {"recipeBook": Tag("compound", fields)}
        with patch.object(unlocks, "player_data", return_value=data):
            unlocks.verify_saved_book(None, None, [diamond.value])
            for key in fields:
                for invalid in (None, table, Tag("list", [table, diamond], "int"),
                                Tag("list", [table], "string"), Tag("list", [table, table], "string"),
                                Tag("list", [table, diamond, diamond], "string")):
                    with patch.dict(fields, {key: invalid}), self.assertRaisesRegex(ValueError, key):
                        unlocks.verify_saved_book(None, None, [diamond.value])
            with self.assertRaises(ValueError):
                unlocks.verify_saved_book(None, None, [])
            for key in fields:
                fields[key] = Tag("list", [table], "string")
            unlocks.verify_saved_book(None, None, [])
