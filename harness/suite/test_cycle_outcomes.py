import json
import unittest

from harness.diff.parity_map import batch_report
from .cycle_outcomes import classify


class CycleOutcomes(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=key, pos=[x, 65, 8], details=dict(ticks=[0])) for x, key in enumerate("abc")]
        self.lanes = {name: {(key, "live", 0): "air" for key in "abc"} for name in ("java-ref", "coagulate")}

    def batch(self, *diffs):
        return json.loads(json.dumps(batch_report(self.rows, self.lanes, diffs)))

    def test_missing_precedes_direct_and_direct_precedes_shared(self):
        del self.lanes["java-ref"]["a", "live", 0]
        report = self.batch(dict(kind="packet"), dict(kind="world", probe_id="a"),
                            dict(kind="world", cells=[[[1, 65, 8], "left", "right"]]))
        expected = {"a": "missing", "b": "direct", "c": "shared"}
        self.assertEqual(classify(report), expected)
        del report["missing_reads_by_server"]
        self.assertEqual(classify(report), expected)
        for indices in ([], [False], [1], [0, 0]):
            with self.subTest(indices=indices), self.assertRaises(ValueError):
                classify(report | {"unassigned": indices})

    def test_run_failure_invalidates_every_row_even_without_missing_reads(self):
        report = self.batch(dict(kind="run", error="timeout"))
        self.assertEqual(classify(report), dict.fromkeys("abc", "missing"))
        report["parity"][1]["status"] = "pass"
        with self.assertRaisesRegex(ValueError, "Stored outcome"):
            classify(report)

    def test_stored_pass_cannot_hide_a_read_or_world_difference(self):
        passed = self.batch()
        self.assertEqual(classify(passed), dict.fromkeys("abc", "pass"))
        self.lanes["coagulate"]["a", "live", 0] = "stone"
        report = self.batch(dict(kind="world"))
        self.assertEqual(classify(report), {"a": "direct", "b": "shared", "c": "shared"})
        for change in ({"status": "pass", "diffs": 0}, {"diffs": 1}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Stored outcome"):
                classify(report | {"parity": [report["parity"][0] | change, *report["parity"][1:]]})

    def test_read_difference_requires_two_distinct_values_at_a_complete_key(self):
        key = ("a", "live", 0)
        self.lanes["coagulate"][key] = "stone"
        for lane in self.lanes:
            other = "java-ref" if lane == "coagulate" else "coagulate"
            for change in ("absent", "null", "equal", "missing"):
                report = self.batch()
                diff, = report["differences"]
                if change == "absent":
                    del diff[lane]
                elif change == "null":
                    diff[lane] = None
                elif change == "equal":
                    diff[lane] = diff[other]
                else:
                    report["missing_reads_by_server"][lane] = report["missing_reads"] = [list(key)]
                    report["parity"][0]["status"] = "missing"
                with self.subTest(lane=lane, change=change), self.assertRaisesRegex(ValueError, "read"):
                    classify(report)

    def test_read_differences_preserve_json_types_and_only_exclude_the_same_tick(self):
        key = ("a", "live", 0)
        for left, right in ((True, 1), (0, 0.0), (0.0, -0.0), ([], {}), ("", False)):
            self.lanes["java-ref"][key] = left
            self.lanes["coagulate"][key] = right
            self.assertEqual(classify(self.batch())["a"], "direct")
        self.rows[0]["details"]["ticks"].append(1)
        self.assertEqual(classify(self.batch())["a"], "missing")

    def test_read_difference_cannot_repeat_a_compared_key(self):
        self.lanes["coagulate"]["a", "live", 0] = "stone"
        for field in ("probe_id", "phase", "tick"):
            report = self.batch()
            del report["differences"][0][field]
            with self.assertRaisesRegex(ValueError, "read difference key"):
                classify(report)
        for duplicate in ({"kind": "read"}, {"kind": "observation", "field": "output"}):
            report = self.batch()
            report["differences"].append(report["differences"][0] | duplicate)
            report["parity"][0]["diffs"] = 2
            with self.assertRaisesRegex(ValueError, "read difference key"):
                classify(report)

    def test_missing_read_lists_require_valid_keys_and_matching_union(self):
        del self.lanes["coagulate"]["b", "live", 0]
        report = self.batch()
        self.assertEqual(classify(report)["b"], "missing")
        for keys in ([], [["b", "live", False]], [["b", "reload", 0]], [["b", "save", 0]],
                     [["x", "live", 0]], report["missing_reads"] * 2):
            with self.subTest(keys=keys), self.assertRaises(ValueError):
                classify(report | {"missing_reads": keys})
        for lanes in (None, {}, {"java-ref": [], "coagulate": []}, report["missing_reads_by_server"] | {"other": []}):
            with self.subTest(lanes=lanes), self.assertRaises(ValueError):
                classify(report | {"missing_reads_by_server": lanes})

    def test_missing_saved_cell_requires_its_recorded_lane(self):
        for server in ("java-ref", "coagulate", "unknown"):
            report = self.batch(dict(kind="world", key="saved block", probe_id="a", tick=0,
                                     server=server, actual=None))
            self.assertEqual(classify(report), {"a": "missing", "b": "pass", "c": "pass"})
            lanes = report["missing_reads_by_server"]
            lanes["coagulate" if server == "java-ref" else "java-ref"] = lanes[server]
            lanes[server] = []
            with self.assertRaises(ValueError):
                classify(report)
