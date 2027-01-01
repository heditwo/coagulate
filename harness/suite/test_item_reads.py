import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import anvil, parity_item_save, parity_items, parity_lab
from .item_reads import replay


class ItemReads(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "0000"
        self.row = dict(id="item/stone/entity", variant="entity", registry="item", entry="minecraft:stone",
                        pos=[-1, 65, 512], details={"ticks": list(parity_items.TICKS)}, **{"class": "BlockItem"})
        self.image = "sha256:" + "a" * 64
        self.case = {"name": "item-entity"}
        self.enterContext(patch("harness.suite.cycle_reads.plan",
                                return_value=([("items/entity", 0, [self.row])], [], 0)))
        self.enterContext(patch.object(parity_items, "scenario", return_value=(self.case, {})))
        self.cells = dict(target="minecraft:stone", above="minecraft:air")
        self.reads = {(self.row["id"], "live", t): self.cells.copy() for t in parity_items.TICKS}
        self.observe = self.enterContext(patch.object(parity_items, "observations", return_value=self.reads))
        self.packets = self.enterContext(patch.object(parity_items, "verify_packets"))
        self.inventory = self.enterContext(patch.object(parity_item_save, "verify_inventory"))
        self.target = self.enterContext(patch.object(parity_item_save, "verify_target"))
        self.region = self.enterContext(patch.object(anvil, "read_region", return_value={}))
        self.state = self.enterContext(patch.object(parity_lab, "saved_state",
                                                    side_effect=lambda _, p: self.cells["target" if p[1] == 65 else "above"]))
        self.write("cases/item-entity.json", self.case)
        self.write("item-entity/scenario.json", self.case)
        for lane in ("java-ref", "coagulate"):
            self.write(f"item-entity/{lane}/result.json", dict(server=lane, scenario="item-entity"))
            self.write(f"item-entity/{lane}/saved-blocks.json", {self.row["id"]: self.cells})

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def run_case(self, shared=False, direct=None):
        differences = [direct] if direct else [dict(kind="world")] if shared else []
        rows = [self.row | dict(status="fail" if differences else "pass", diffs=len(differences))]
        self.write("parity.json", rows)
        self.write("batch.json", dict(candidate_image_id=self.image, parity=rows, missing_reads=[],
                                      unassigned=[0] if shared else [],
                                      differences=differences))
        return replay(self.root, "digest", self.image)

    def test_both_lanes_check_packets_inventory_entity_and_signed_region(self):
        result = self.run_case(True)
        self.assertEqual((result["classification"], result["paired_reads"], result["changed_ticks"]),
                         ("shared", 4, []))
        for check in (self.packets, self.inventory, self.target, self.region):
            self.assertEqual(check.call_count, 2)
        self.assertEqual(self.region.call_args.args[0].name, "r.-1.1.mca")
        self.assertEqual([c.args[1] for c in self.state.call_args_list], [[-1, 65, 512], [-1, 66, 512]] * 2)

    def test_wrong_lane_missing_tick_or_disagreement_cannot_pass(self):
        for shared in (False, True):
            for tick in parity_items.TICKS:
                changed = self.reads.copy()
                key = self.row["id"], "live", tick
                changed[key] = self.cells | {"inventory": "different"}
                for candidate in (changed, {k: v for k, v in changed.items() if k != key}):
                    self.observe.side_effect = [self.reads, candidate]
                    with self.assertRaises(ValueError):
                        self.run_case(shared)
        self.observe.side_effect = None
        self.write("item-entity/coagulate/result.json", dict(server="java-ref", scenario="item-entity"))
        with self.assertRaisesRegex(ValueError, "wrong item lane"):
            self.run_case()

    def test_saved_reports_cannot_replace_region_or_entity_evidence(self):
        self.target.side_effect = lambda path, row, lane, reads, diffs: diffs.append({"server": lane})
        with self.assertRaisesRegex(ValueError, "saved entity"):
            self.run_case()
        self.target.side_effect = None
        self.write("item-entity/coagulate/saved-blocks.json", {self.row["id"]: self.cells | {"above": "wrong"}})
        with self.assertRaisesRegex(ValueError, "region"):
            self.run_case()
        self.reads[self.row["id"], "live", 20]["above"] = "wrong"
        with self.assertRaisesRegex(ValueError, "saved above"):
            self.run_case()

    def test_direct_difference_requires_both_values_at_the_changed_tick(self):
        key = self.row["id"], "live", 4
        changed = self.reads | {key: self.cells | {"above": "minecraft:dirt"}}
        for diff in ({"kind": "read", "java-ref": self.cells, "coagulate": changed[key]},
                     {"kind": "observation", "field": "output", "observation": "above",
                      "java": "minecraft:air", "coagulate": "minecraft:dirt"}):
            direct = dict(diff, probe_id=self.row["id"], tick=4, phase="live")
            self.observe.side_effect = [self.reads, changed]
            self.assertEqual(self.run_case(direct=direct)["changed_ticks"], [4])
            for edit in ({"tick": 1}, {"coagulate": "wrong"}):
                self.observe.side_effect = [self.reads, changed]
                with self.assertRaises(ValueError):
                    self.run_case(direct=direct | edit)
