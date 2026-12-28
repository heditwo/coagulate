"""Negative controls for the block entity capture's assembly (review #2683)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "extractor"))
import block_entity_nbt as be  # noqa: E402

TEXT = be.PREFIX + "{id: \"minecraft:hopper\"}"
TREE = {"id": "minecraft:hopper"}


def runs(frozen, one_tick=True):
    one = {}
    for block, value in frozen.items():
        one[block] = value
        if one_tick:
            one[("one_tick", block)] = (TEXT, set(), TREE)
    return [dict(one), dict(one)]


class Assemble(unittest.TestCase):
    def test_a_ticking_type_without_a_block_entity_fails(self):
        first = {"minecraft:hopper": "minecraft:hopper"}
        out = be.assemble(first, runs({"minecraft:hopper": (be.NO_BLOCK_ENTITY, set(), None)}), {"minecraft:hopper"})
        self.assertIn("error", out[0])

    def test_only_the_piston_may_have_no_block_entity(self):
        first = {"minecraft:piston": "minecraft:piston"}
        out = be.assemble(first, runs({"minecraft:piston": (be.NO_BLOCK_ENTITY, set(), None)}, False), set())
        self.assertEqual(out[0].get("no_block_entity"), True)
        self.assertNotIn("error", out[0])

    def test_a_missing_one_tick_record_fails(self):
        first = {"minecraft:hopper": "minecraft:hopper"}
        out = be.assemble(first, runs({"minecraft:hopper": (TEXT, set(), TREE)}, False), {"minecraft:hopper"})
        self.assertEqual(out[0].get("error"), "no one-tick record")

    def test_a_complete_capture_has_both_texts(self):
        first = {"minecraft:hopper": "minecraft:hopper"}
        out = be.assemble(first, runs({"minecraft:hopper": (TEXT, set(), TREE)}), {"minecraft:hopper"})
        self.assertNotIn("error", out[0])
        self.assertIn("text", out[0])
        self.assertIn("one_tick_text", out[0])


if __name__ == "__main__":
    unittest.main()
