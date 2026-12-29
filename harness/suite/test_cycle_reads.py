import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from .cycle_reads import audit


class CycleReads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rows = [dict(id=f"item/{i}", registry="item", entry="item", variant="air",
                          group="items", pos=[8, 65, 8], details={"ticks": [0]}, **{"class": "Item"}) for i in range(10)]
        self.schedule = [dict(queue="items/air", index=i, probes=[row["id"]])
                         for i, row in enumerate(self.rows)]
        self.setup_plan({"items/air": 10})

    def write(self, path, value):
        (self.root / path).write_text(json.dumps(value))

    def setup_plan(self, planned, unsupported=None):
        self.write("selection.json", dict(seed=1, probes=self.rows))
        self.digest = hashlib.sha256((self.root / "selection.json").read_bytes()).hexdigest()
        self.write("planned.json", planned)
        self.write("unsupported.json", unsupported or {})
        self.write("schedule.json", self.schedule)

    def record(self, slot, rows, status="pass", image="sha256:" + "a" * 64):
        folder = self.root / f"{slot:04d}"
        folder.mkdir(exist_ok=True)
        results = [{k: v for k, v in row.items() if k != "group"} |
                   dict(status=status, diffs=int(status == "fail")) for row in rows]
        self.write(folder / "batch.json", dict(candidate_image_id=image, parity=results,
                   differences=[{"kind": "world"}] if status == "fail" else [],
                   unassigned=[0] if status == "fail" else [],
                   missing_reads=[[r["id"], "live", 0] for r in rows] if status == "missing" else []))
        self.write(folder / "parity.json", results)

    def test_strict_threshold_and_inclusive_prefix(self):
        for i, row in enumerate(self.rows):
            self.record(i, [row], "fail" if i == 0 else "pass")
        result = audit(self.root, self.digest, 8)
        self.assertEqual((result["passed"], result["failed"], result["missing"]), (8, 1, 1))
        self.assertEqual(result["failed_by_cause"], {"direct": 0, "shared": 1})
        self.assertEqual(result["earliest_below_ten_percent"], 9)
        self.record(9, self.rows[9:], "missing")
        result = audit(self.root, self.digest, 9)
        self.assertEqual(result["missing_by_reason"]["incomplete_evidence"], 1)
        self.assertIsNone(result["earliest_below_ten_percent"])

    def test_failed_slot_overrides_stale_success_only_for_matching_roster(self):
        self.record(0, self.rows[:1])
        self.write("0000-error.json", self.schedule[0] | {"error": "timeout"})
        result = audit(self.root, self.digest, 0)
        self.assertEqual(result["missing_by_reason"]["batch_error"], 1)
        self.assertEqual(result["passed"], 0)
        self.write("0000-error.json", self.schedule[1])
        with self.assertRaisesRegex(ValueError, "Wrong failed batch"):
            audit(self.root, self.digest, 0)

    def test_reject_changed_schedule_digest_image_and_unfinished_slot(self):
        with self.assertRaises(FileNotFoundError):
            audit(self.root, self.digest, 0)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            audit(self.root, "0" * 64, 0)
        self.record(0, self.rows[:1], image=None)
        with self.assertRaisesRegex(ValueError, "image"):
            audit(self.root, self.digest, 0)
        self.write("schedule.json", self.schedule[::-1])
        with self.assertRaisesRegex(ValueError, "schedule.json"):
            audit(self.root, self.digest, 0)

    def test_compact_positions_and_unsupported_ids(self):
        row = {"group": "blocks", "variant": "gravity", "registry": "block",
               "entry": "sand", "class": "SandBlock", "id": "block/1", "pos": [88, 65, 72],
               "details": {"ticks": [0]}}
        self.rows = [row, self.rows[0] | {"group": "unknown"}]
        self.schedule = [dict(queue="blocks/gravity", index=0, probes=["block/1"])]
        self.setup_plan({"blocks/gravity": 1}, {"item/0": "no runner for unknown/air"})
        self.record(0, [row | {"pos": [8, 65, 8]}])
        self.write("0000-layout.json", [dict(id=row["id"], pos=[8, 65, 8])])
        result = audit(self.root, self.digest, 0)
        self.assertEqual(result["missing_by_reason"]["unsupported"], 1)
        self.assertEqual(result["passed"], 1)
        self.write("0000-layout.json", [dict(id=row["id"], pos=row["pos"])])
        with self.assertRaisesRegex(ValueError, "layout"):
            audit(self.root, self.digest, 0)
