import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_scenarios  # noqa: E402


class PlanTest(unittest.TestCase):
    def test_given_order_does_not_matter(self):
        _, ab = run_scenarios.plan(["x/a.txt", "x/b.txt"])
        _, ba = run_scenarios.plan(["x/b.txt", "x/a.txt"])
        self.assertEqual(ab, ["a", "b"])
        self.assertEqual(ba, ["a", "b"])

    def test_names_sort_by_scenario_name_not_by_folder(self):
        files, names = run_scenarios.plan(["x/b.txt", "y/a.txt"])
        self.assertEqual(names, ["a", "b"])
        self.assertEqual([os.path.basename(f) for f in files], ["a.txt", "b.txt"])

    def test_repeated_names_are_refused(self):
        with self.assertRaises(SystemExit):
            run_scenarios.plan(["x/a.txt", "x/b.txt", "x/a.txt"])
        with self.assertRaises(SystemExit):
            run_scenarios.plan(["x/a.txt", "y/a.txt"])


class StartRunTest(unittest.TestCase):
    def test_a_run_folder_is_never_reused(self):
        with tempfile.TemporaryDirectory() as out, mock.patch.object(run_scenarios.time, "strftime", return_value="20260101T000000Z"):
            run_dir = run_scenarios.start_run(out, ["a", "b"])
            with open(os.path.join(run_dir, "plan.txt")) as f:
                self.assertEqual(f.read(), "a\nb\n")
            with self.assertRaises(SystemExit):
                run_scenarios.start_run(out, ["a", "b"])


if __name__ == "__main__":
    unittest.main()
