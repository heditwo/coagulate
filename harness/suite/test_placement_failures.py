import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import compare_runs, parity_lab, parity_map
from harness.diff.parity_fixtures import placement_steps
from harness.joinkit.wire import Tag
from .parity_map import probe
from .placement_failures import item_locations, replay


class PlacementFailures(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "0000"
        self.image = "sha256:" + "1" * 64
        self.rows = [probe("block", i, state, "Block", "placement", [8 + 16 * i, 65, 8], [0],
                           state_id=i, state=state) for i, state in enumerate(("minecraft:stone", "minecraft:wire"))]
        self.enterContext(patch("harness.suite.placement_failures.scheduled_batch", return_value=self.rows))
        self.enterContext(patch("harness.suite.placement_reads.probes", return_value=self.rows))
        self.enterContext(patch("harness.suite.placement_failures.item_locations", return_value={}))
        self.case, self.owners = parity_lab.placement(self.rows)
        self.write("cases/placement.json", self.case)
        self.write("placement/scenario.json", self.case)
        self.key = self.rows[-1]["id"]

    def write(self, path, obj):
        path = self.folder / path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj))

    def record(self, failures):
        results = {}
        reads = {}
        cells = {}
        for lane in ("java-ref", "coagulate"):
            steps = placement_steps(self.case)
            cells[lane] = {r["id"]: r["entry"] for r in self.rows}
            if lane in failures:
                steps[max(self.owners)]["output"] = "Test failed"
                cells[lane][self.key] = "minecraft:air"
            result = dict(steps=steps, bots={}, server=lane, scenario="placement")
            results[lane] = result
            self.write(f"placement/{lane}/result.json", result)
            reads[lane] = parity_lab.observations(self.case, self.owners, result)
        diffs = [compare_runs._brief(d) for d in compare_runs.compare_steps("placement", results)]
        for diff in diffs:
            diff["probe_id"] = self.key
        batch = parity_map.batch_report(self.rows, reads, diffs)
        batch["candidate_image_id"] = self.image
        self.write("batch.json", batch)
        self.write("parity.json", batch["parity"])
        self.cells = cells
        return batch

    def check(self):
        with patch("harness.suite.placement_failures.saved_cells", side_effect=lambda path, rows: self.cells[path.name]):
            return replay(self.folder, "digest", self.image)

    def test_one_or_both_lanes_can_fail_without_changing_sibling_credit(self):
        for lanes in (("java-ref",), ("coagulate",), ("java-ref", "coagulate")):
            batch = self.record(lanes)
            entry, = self.check()
            status = "pass" if len(lanes) == 2 else "fail"
            self.assertEqual((entry["id"], entry["status"]), (self.key, status))
            self.assertEqual(batch["missing_reads"], [])
            self.assertEqual([row["status"] for row in batch["parity"]], ["pass", status])
            for lane in self.cells:
                self.assertIs(entry[lane]["failed"], lane in lanes)
                self.assertEqual(entry[lane]["saved"], self.cells[lane][self.key])
            del batch["missing_reads_by_server"]
            self.write("batch.json", batch)
            self.assertEqual(self.check(), [entry])

    def test_saved_cells_still_need_consistent_evidence(self):
        self.record(("java-ref", "coagulate"))
        self.cells["coagulate"][self.key] = "minecraft:stone"
        with self.assertRaisesRegex(ValueError, "saved cells"):
            self.check()
        self.record(("java-ref",))
        self.cells["coagulate"][self.key] = "minecraft:air"
        with self.assertRaisesRegex(ValueError, "saved cells"):
            self.check()

    def test_stale_diagnostics_and_wrong_failure_lane_are_rejected(self):
        batch = self.record(("java-ref",))
        for diff, change in ((batch["differences"][0], {"java": "Test passed"}), (batch["differences"][-1], {"java-ref": "other"})):
            with patch.dict(diff, change), self.assertRaises(ValueError):
                self.write("batch.json", batch)
                self.check()
        batch["missing_reads_by_server"] = {"java-ref": [], "coagulate": [[self.key, "live", 0]]}
        self.write("batch.json", batch)
        with self.assertRaisesRegex(ValueError, "lanes"):
            self.check()
        self.record(())
        with self.assertRaisesRegex(ValueError, "negative placement"):
            self.check()


class ItemLocations(unittest.TestCase):
    def test_absent_entity_directory_differs_from_empty_directory(self):
        with tempfile.TemporaryDirectory() as world:
            self.assertIsNone(item_locations(world))
            (Path(world) / "dimensions/minecraft/overworld/entities").mkdir(parents=True)
            self.assertEqual(item_locations(world), {})

    def test_saved_items_use_the_exact_cell_and_chunk(self):
        point = [-0.1, 65.75, 8.5]
        fields = dict(id=Tag("string", "minecraft:item"),
                      Pos=Tag("list", [Tag("double", n) for n in point], "double"),
                      Item=Tag("compound", dict(id=Tag("string", "minecraft:redstone"), count=Tag("int", 1))))
        chunk = Tag("compound", dict(Position=Tag("int_array", [-1, 0]),
                                     Entities=Tag("list", [Tag("compound", fields)], "compound")))
        with patch("harness.diff.anvil.region_folder", return_value="."), \
                patch("harness.diff.anvil.read_chunks", return_value={(-1, 0): chunk}):
            self.assertEqual(item_locations("world"), {(-1, 65, 8): [dict(item="minecraft:redstone", count=1, pos=point)]})
            with patch.dict(chunk.value, Position=Tag("int_array", [0, 0])), self.assertRaises(ValueError):
                item_locations("world")
            with patch.dict(fields["Item"].value, count=Tag("byte", 1)), self.assertRaises(ValueError):
                item_locations("world")
            with patch.dict(fields, Pos=Tag("list", [], "double")), self.assertRaises(ValueError):
                item_locations("world")
