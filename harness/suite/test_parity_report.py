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
                 "class": "AirBlock", "variant": "debug", "pos": [1, 70, 1],
                 "details": {"ticks": [0], "state_id": 0, "client": False}}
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

    def test_placement_result_only_applies_to_the_executed_plan(self):
        details = {"state": "minecraft:stone", "state_id": 1, "ticks": [0],
                   "seed": 123456789, "client": False}
        probe = {"id": "block/1/placement", "registry": "block", "entry": "minecraft:stone",
                 "class": "Block", "variant": "placement", "pos": [8, 65, 24], "details": details}
        self.path.write_text(json.dumps([probe | {"status": "pass", "diffs": 0}]))
        self.assertEqual(summarize([probe], [self.path])["total"]["passed"], 1)
        for change in ({"pos": [8, 65, 40]}, {"details": details | {"ticks": [0, 1]}},
                       {"details": details | {"restart": True}}, {"details": details | {"seed": 42}}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "inputs"):
                summarize([probe | change], [self.path])

    def test_positions_and_nested_inputs_must_match_with_exact_types(self):
        original = self.rows[0]
        for field in ("details", "pos"):
            with self.assertRaisesRegex(ValueError, "inputs"):
                self.check([{k: v for k, v in original.items() if k != field}])
        for change in ({"pos": [True, 70, 1]}, {"pos": [1, 70, 3]}, {"extra": True},
                       *({"details": original["details"] | delta} for delta in
                         ({"ticks": [False]}, {"client": 0}, {"state_id": 0.0}, {"ticks": [0, 1]}))):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "inputs"):
                self.check([original | change])

    def test_cross_file_reordered_partitions_and_duplicates(self):
        first, second = self.path, self.path.with_name("second.json")
        first.write_text(json.dumps([self.rows[1]]))
        second.write_text(json.dumps([self.rows[0]]))
        report = summarize(self.plan, [first, second])
        self.assertEqual(report["total"],
                         {"status": "pass", "planned": 2, "passed": 2, "failed": 0, "missing": 0})
        self.assertEqual(report["entry"]["minecraft:air"]["passed"], 1)
        self.assertEqual(report["entry"]["minecraft:void_air"]["passed"], 1)
        self.assertEqual(report["class"]["AirBlock"]["passed"], 2)
        self.assertEqual(report["variant"]["debug"]["passed"], 2)
        second.write_text(json.dumps([self.rows[0], self.rows[1]]))
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            summarize(self.plan, [first, second])
        second.write_text(json.dumps([self.rows[1]]))
        first.write_text(json.dumps([self.rows[0] | {"entry": "minecraft:stone"}]))
        with self.assertRaisesRegex(ValueError, "inputs"):
            summarize(self.plan, [first, second])

    def test_missing_absent_and_explicit_outcomes_totals(self):
        first, second = self.plan
        third = second | {"id": "block/2/debug", "entry": "minecraft:stone", "class": "StoneBlock"}
        fourth = third | {"id": "block/3/placement", "variant": "placement"}
        plan = [first, second, third, fourth]
        self.path.write_text(json.dumps([
            third | {"status": "missing", "diffs": 0},
            second | {"status": "fail", "diffs": 3},
            first | {"status": "pass", "diffs": 0},
        ]))
        report = summarize(plan, [self.path])
        self.assertEqual(report["total"],
                         {"status": "fail", "planned": 4, "passed": 1, "failed": 1, "missing": 2})
        self.assertEqual(report["entry"]["minecraft:air"],
                         {"status": "pass", "planned": 1, "passed": 1, "failed": 0, "missing": 0})
        self.assertEqual(report["entry"]["minecraft:void_air"],
                         {"status": "fail", "planned": 1, "passed": 0, "failed": 1, "missing": 0})
        self.assertEqual(report["entry"]["minecraft:stone"],
                         {"status": "fail", "planned": 2, "passed": 0, "failed": 0, "missing": 2})
        self.assertEqual(report["class"]["AirBlock"]["planned"], 2)
        self.assertEqual(report["class"]["StoneBlock"],
                         {"status": "fail", "planned": 2, "passed": 0, "failed": 0, "missing": 2})
        self.assertEqual(report["variant"]["debug"],
                         {"status": "fail", "planned": 3, "passed": 1, "failed": 1, "missing": 1})
        self.assertEqual(report["variant"]["placement"],
                         {"status": "fail", "planned": 1, "passed": 0, "failed": 0, "missing": 1})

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
