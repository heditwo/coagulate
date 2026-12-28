"""Check the JSON types and required fields of recorded scenario steps."""

import unittest
from unittest.mock import patch

from harness.diff import plan


class PlanRecordsTest(unittest.TestCase):
    def setUp(self):
        self.case = {"prelude": [], "steps": [{"wait": {"ticks": 1, "bot": "Probe"}},
                                               {"save": True, "expect": None}]}
        self.records = plan.expected(self.case)

    def test_record_types_and_missing_fields(self):
        for bad in (None, {}, [False, self.records[1]], [self.records[0], []]):
            with self.subTest(bad=bad):
                self.assertTrue(plan.check(self.case, bad))
        for index, changes in ((0, {"step": False}), (1, {"step": 1.0}), (1, {"input": 1}),
                               (0, {"input": {"ticks": True, "bot": "Probe"}})):
            with self.subTest(changes=changes), patch.dict(self.records[index], changes):
                self.assertTrue(plan.check(self.case, self.records))
        del self.records[1]["expect"]
        self.assertTrue(plan.check(self.case, self.records))

    def test_object_order_and_extra_output_fields_are_irrelevant(self):
        self.records[0].update(input={"bot": "Probe", "ticks": 1}, output="ok")
        self.assertEqual(plan.check(self.case, self.records), [])
