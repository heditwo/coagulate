"""Negative controls for recipe criterion actions and display evidence."""

import unittest
from unittest.mock import patch

from harness.diff import parity_advancements, parity_recipe_unlocks as unlocks, plan
from harness.joinkit.decoders import CLIENTBOUND
from harness.joinkit.wire import DecodeError, encode_varint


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
        def check(frames, ids=(12,), replace=False):
            packet = {"entries": [{"id": i} for i in ids], "replace": replace}
            with (patch.object(unlocks, "step_frames", return_value=frames),
                  patch.object(unlocks.recipes, "recipe_book_add", return_value=packet)):
                unlocks.verify_displays(None, [], {"minecraft:diamond_block": 12})

        add = {"name": "recipe_book_add", "hex": "00"}
        check([(12, add)])
        for frames in ([], [(11, add)], [(13, add)], [(12, add), (12, add)], [(12, {"name": "recipe_book_remove"})]):
            with self.assertRaises(ValueError):
                check(frames)
        with self.assertRaises(ValueError):
            check([(12, add)], replace=True)
        with self.assertRaises(ValueError):
            check([(12, add)], ids=(13,))

    def test_display_packet_decoding(self):
        def packet(ids, *, replace=False):
            stonecutter = bytes([3, 0, 0, 0])
            entries = b"".join(encode_varint(i) + stonecutter + bytes(4) for i in ids)
            packet_id = CLIENTBOUND["play"].index("recipe_book_add")
            return encode_varint(packet_id) + encode_varint(len(ids)) + entries + bytes([replace])

        def check(data, *prior):
            frames = ((index, {"name": "recipe_book_add", "hex": body.hex()})
                      for index, body in (*prior, (12, data)))
            with patch.object(unlocks, "step_frames", return_value=frames):
                unlocks.verify_displays(None, [], {"minecraft:map_cloning": 12})

        ids = list(range(20, 28))
        valid = packet(ids)
        check(valid)
        check(valid, (1, packet([1], replace=True)))
        with self.assertRaisesRegex(ValueError, "recipe display before grant"):
            check(valid, (1, packet([1, 27], replace=True)))
        with self.assertRaisesRegex(ValueError, "recipe display before grant"):
            check(valid, (11, valid))
        with self.assertRaisesRegex(ValueError, "recipe displays do not match"):
            check(packet(ids[::-1]))
        with self.assertRaises(DecodeError):
            check(valid[:-2])
        with self.assertRaisesRegex(ValueError, "recipe book replaced"):
            check(packet(ids, replace=True))
        with self.assertRaisesRegex(DecodeError, "trailing bytes"):
            check(valid + b"\x00")
