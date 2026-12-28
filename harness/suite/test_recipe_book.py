import unittest
from unittest.mock import patch

from .recipe_book import book_failure


class RecipeBook(unittest.TestCase):
    def test_round_trip_rejects_wrong_count_missing_or_repeated_packets(self):
        records = [{}] + [
            {"kind": "rcon", "input": f"recipe {verb} Probe *", "output": reply}
            for verb, reply in [
                ("take", "Took 1 recipe(s) from Probe"),
                ("give", "Unlocked 1798 recipe(s) for Probe"),
                ("give", "No new recipes were learned"),
                ("take", "Took 1798 recipe(s) from Probe"),
            ]
        ]
        packets = [[b"a", b"b"], [b"c"], [b"d"], [], [b"e"]]
        frames = [(i, {"hex": body.hex()}) for i, group in enumerate(packets) for body in group]
        with patch("harness.suite.recipe_book.book_packets", return_value=(1798, packets)), \
                patch("harness.suite.recipe_book.step_frames", return_value=frames):
            self.assertIsNone(book_failure(None, records, 0))
            frames.append((3, {"hex": "64"}))
            self.assertEqual(book_failure(None, records, 0), 3)
            frames.pop()
            frames.pop()
            self.assertEqual(book_failure(None, records, 0), 4)
            frames[3] = (2, {"hex": "6400"})
            self.assertEqual(book_failure(None, records, 0), 2)
            records[2]["output"] = "Unlocked 1791 recipe(s) for Probe"
            self.assertEqual(book_failure(None, records, 0), 2)
