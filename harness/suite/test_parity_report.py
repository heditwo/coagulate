import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from .parity_report import all_probes, summarize


class ParityReport(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "parity.json"
        first = {"id": "block/0/debug", "registry": "block", "entry": "minecraft:air",
                 "class": "AirBlock", "variant": "debug"}
        self.plan = [first, first | {"id": "block/1/debug", "entry": "minecraft:void_air"}]
        self.rows = [probe | {"status": "pass", "diffs": 0} for probe in self.plan]

    def check(self, rows):
        self.path.write_text(json.dumps(rows))
        return summarize(self.plan, [self.path])

    def test_entry_and_class_need_all_probes(self):
        self.assertEqual(self.check(self.rows)["total"]["status"], "pass")
        self.assertEqual(self.check([])["total"]["missing"], 2)
        for rows in (self.rows[:1], [self.rows[0], self.rows[1] | {"status": "missing"}]):
            report = self.check(rows)
            self.assertEqual(report["entry"]["minecraft:air"]["status"], "pass")
            self.assertEqual(report["entry"]["minecraft:void_air"]["status"], "fail")
            self.assertEqual(report["class"]["AirBlock"]["missing"], 1)
            self.assertEqual(report["total"]["status"], "fail")
        failed = self.check([self.rows[0], self.rows[1] | {"status": "fail", "diffs": 4}])
        self.assertEqual(failed["class"]["AirBlock"]["failed"], 1)
        self.assertEqual(failed["variant"]["debug"]["status"], "fail")

    def test_combined_report_keeps_equal_names_in_separate_registries(self):
        block = self.plan[0]
        item = block | {"id": "item/air/debug", "registry": "item"}
        self.check(self.rows[:1])
        with patch("harness.suite.parity_report.GROUPS", ("blocks", "items")):
            with patch("harness.suite.parity_report.probes", side_effect=[[block], [item]]):
                report = summarize(all_probes(), [self.path], combined=True)
            with patch("harness.suite.parity_report.probes", side_effect=[[block], []]):
                with self.assertRaisesRegex(ValueError, "Empty parity group"):
                    summarize(all_probes(), [self.path], combined=True)
        self.assertEqual(report["entry"]["block/minecraft:air"]["passed"], 1)
        self.assertEqual(report["entry"]["item/minecraft:air"]["missing"], 1)
        self.assertEqual(report["variant"]["items/debug"]["missing"], 1)
        self.assertEqual(report["class"]["AirBlock"]["status"], "fail")
        self.assertEqual(report["groups"]["items"]["status"], "fail")

    def test_bad_roster_and_contradictory_results(self):
        for change in ({"diffs": False}, {"diffs": -1}, {"diffs": 1}, {"status": "fail"},
                       {"status": "skip"}, {"class": "Other"}, {"entry": "stone"},
                       {"variant": "water"}, {"registry": "entity_type"}, {"id": "other"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.check([self.rows[0] | change, self.rows[1]])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.check(self.rows * 2)
        self.check(self.rows)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            summarize(self.plan, [self.path, self.path])
        with self.assertRaisesRegex(ValueError, "Repeated"):
            summarize(self.plan * 2, [self.path])
        with self.assertRaisesRegex(ValueError, "Empty"):
            summarize([], [self.path])
