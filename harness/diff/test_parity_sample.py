"""Check stratified parity sampling and estimates with synthetic populations."""

from collections import Counter
import unittest

from harness.diff import parity_sample


def rows(group, count):
    return [{"group": group, "id": f"{group}/{i}", "class": f"Class{i}"} for i in range(count)]


class ParitySampleTest(unittest.TestCase):
    def test_proportional_draw_is_reproducible_without_replacement(self):
        plan = rows("blocks", 80) + rows("items", 20)
        selected, populations = parity_sample.draw(iter(plan), 40, 123)
        self.assertEqual(populations, {"blocks": 80, "items": 20})
        self.assertEqual(Counter(row["group"] for row in selected), {"blocks": 32, "items": 8})
        self.assertEqual(len({row["id"] for row in selected}), 40)
        for row in selected:
            self.assertIn(row, plan)
        self.assertEqual(parity_sample.draw(iter(plan), 40, 123), (selected, populations))

    def test_small_groups_get_two_rows_or_the_only_row(self):
        plan = rows("blocks", 97) + rows("items", 3) + rows("portals", 1)
        selected, populations = parity_sample.draw(iter(plan), 10, 42)
        self.assertEqual(populations, {"blocks": 97, "items": 3, "portals": 1})
        self.assertEqual(Counter(row["group"] for row in selected), {"blocks": 7, "items": 2, "portals": 1})
        self.assertEqual(len({row["id"] for row in selected}), 10)

    def test_duplicate_ids_across_groups_are_rejected(self):
        plan = rows("blocks", 10) + rows("items", 10)
        plan[-1]["id"] = plan[0]["id"]
        with self.assertRaises(ValueError):
            parity_sample.draw(iter(plan), 6, 42)

    def test_oversized_draw_is_a_census_with_zero_uncertainty(self):
        plan = rows("blocks", 3) + rows("items", 1)
        selected, populations = parity_sample.draw(iter(plan), 100, 42)
        self.assertCountEqual(selected, plan)
        statuses = {"blocks/0": "pass", "blocks/1": "fail", "blocks/2": "missing", "items/0": "pass"}
        latest, _ = parity_sample.report("abc12345", 42, populations, selected, statuses)
        self.assertEqual(latest["population"], 4)
        self.assertEqual(latest["sampled"], 4)
        self.assertEqual(latest["estimate_pct"], 50)
        self.assertEqual(latest["ci95_pct"], 0)

    def test_estimate_weights_groups_by_population_and_counts_missing_as_failed(self):
        selected = rows("blocks", 2) + rows("items", 2)
        populations = {"blocks": 90, "items": 10}
        statuses = {"blocks/0": "pass", "blocks/1": "fail", "items/0": "missing"}
        latest, sample = parity_sample.report("abc12345", 17, populations, selected, statuses)
        self.assertEqual(latest["estimate_pct"], 45)
        self.assertEqual(latest["groups"], {
            "blocks": {"population": 90, "sampled": 2, "passed": 1, "failed": 1, "missing": 0},
            "items": {"population": 10, "sampled": 2, "passed": 0, "failed": 2, "missing": 2},
        })
        self.assertEqual([latest[k] for k in ("population", "sampled", "passed", "failed", "missing")],
                         [100, 4, 1, 3, 2])
        self.assertCountEqual(sample, [row | {"status": statuses.get(row["id"], "missing")} for row in selected])

    def test_zero_passes_in_partial_sample_leave_uncertainty(self):
        selected = rows("blocks", 4)
        statuses = {row["id"]: "fail" for row in selected}
        latest, _ = parity_sample.report("abc12345", 17, {"blocks": 100}, selected, statuses)
        self.assertEqual(latest["estimate_pct"], 0)
        self.assertGreater(latest["ci95_pct"], 0)

    def test_unknown_status_is_rejected(self):
        with self.assertRaises(ValueError):
            parity_sample.report("abc12345", 17, {"items": 2}, rows("items", 2), {"items/0": "skipped"})

    def test_status_for_unsampled_id_is_rejected(self):
        with self.assertRaises(ValueError):
            parity_sample.report("abc12345", 17, {"items": 3}, rows("items", 2), {"items/2": "pass"})
