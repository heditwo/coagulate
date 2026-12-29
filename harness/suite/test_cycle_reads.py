import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from .cycle_reads import audit
from .difference_ranking import DifferenceRanking, path_part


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

    def test_ranking_preserves_totals_and_skips_failed_slots(self):
        for i in range(3):
            self.record(i, [self.rows[i]], "fail")
            path = f"{i:04d}/batch.json"
            batch = json.loads((self.root / path).read_text())
            batch["differences"] = [dict(kind="packet", key="play/s2c/block_update", field="count")]
            self.write(path, batch)
        self.write("0000-error.json", self.schedule[0])
        result = audit(self.root, self.digest, 2, top=1)
        self.assertEqual(result.pop("ranking"), [
            dict(kind="packet", name="play/s2c/block_update", field="count", probes=2,
                 example=dict(slot=1, difference=0, probe="item/1"))])
        self.assertEqual(result, audit(self.root, self.digest, 2))
        with self.assertRaises(ValueError):
            audit(self.root, self.digest, 2, top=-1)

    def test_ranking_preserves_typed_properties_and_chunk_coordinates(self):
        for part in (["chunk", -2, 0], ["length"], ["keys"], ["element"], ["bytes"], ["duplicate", 3]):
            self.assertEqual(path_part(part), part)
        for part in (["chunk", True, 0], ["chunk", 0, None], [], [1], ["unknown"], None):
            with self.assertRaises(ValueError):
                path_part(part)

    def test_rank_once_per_failed_owner_and_group_only_numeric_path_indices(self):
        packet = dict(kind="packet", key="play/s2c/block_update", field="count")
        cells = [[["tickets.dat", ["data", i, "pos"]], "left", "right"] for i in (0, 1, "1")]
        saved = dict(kind="world", key="file tickets.dat", cells=cells)
        batch = dict(parity=self.rows[:3], unassigned=[1, 2, 3],
                     differences=[packet | dict(probe_id="item/0"), packet, saved, saved,
                                  packet | dict(probe_id="item/1", field="value"),
                                  packet | dict(probe_id="item/2", field="missing")])
        ranking = DifferenceRanking()
        ranking.add(7, batch, {"item/0": "direct", "item/1": "direct", "item/2": "missing"})
        rows = ranking.top(10)
        self.assertEqual([r["probes"] for r in rows], [2, 2, 2, 1])
        self.assertEqual([r["field"] for r in rows], ["count", ["data", "1", "pos"],
                                                     ["data", None, "pos"], "value"])
        self.assertEqual(rows[-1]["example"], dict(slot=7, difference=4, probe="item/1"))
        for loc in ([], ["wrong.dat"], ["tickets.dat", [True]], ["tickets.dat", "data"]):
            cells[0][0] = loc
            with self.subTest(loc=loc), self.assertRaises(ValueError):
                DifferenceRanking().add(7, batch, {"item/0": "direct"})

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
