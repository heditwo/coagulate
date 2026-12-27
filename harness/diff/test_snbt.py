"""Tests for the SNBT reader of RCON output (harness.diff.snbt)."""

import random
import unittest

from harness.diff import snbt


class SnbtTest(unittest.TestCase):
    def test_typed_numbers_stay_different(self):
        self.assertNotEqual(snbt.parse("1b"), snbt.parse("1"))
        self.assertNotEqual(snbt.parse("1.0f"), snbt.parse("1.0d"))

    def test_compound_order_is_canonical(self):
        self.assertEqual(snbt.canonical(snbt.parse("{b: 2, a: 1}")), snbt.canonical(snbt.parse("{a: 1, b: 2}")))

    def test_nested(self):
        value = snbt.parse('{Items: [{Slot: 0b, id: "minecraft:stone", count: 3}], "quoted key": \'x\'}')
        self.assertEqual(len(value["Items"]), 1)
        self.assertIn("quoted key", value)

    def test_bad_input_raises_snbt_error_only(self):
        for text in ("{a: 1", "[1, 2", '"open', "{a 1}", "1b trailing", ""):
            with self.assertRaises(snbt.SnbtError):
                snbt.parse(text)

    def test_deep_nesting_is_an_error(self):
        with self.assertRaises(snbt.SnbtError):
            snbt.parse("[" * 5000)

    def test_random_input_never_crashes(self):
        generator = random.Random(5)
        alphabet = '{}[]:,;"\'abc019.-+ bBsSlLfFdDI'
        for _ in range(3000):
            text = "".join(generator.choice(alphabet) for _ in range(generator.randrange(0, 24)))
            try:
                snbt.parse(text)
            except snbt.SnbtError:
                pass


if __name__ == "__main__":
    unittest.main()
