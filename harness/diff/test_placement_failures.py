"""A negative placement assertion affects only its target. Invalid evidence fails the lane."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from harness.diff import parity_lab, parity_map
from harness.diff.parity_fixtures import placement_steps
from harness.diff.records import cell
from harness.suite.parity_map import probe


class BatchComparisonTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "report.json"
        self.entry = {"scenario": "placement", "ok": True, "unknown": []}
        self.report = {"ok": True, "self_test": False, "stale_known": [], "scenarios": [self.entry]}

    def read(self, code=0):
        self.path.write_text(json.dumps(self.report))
        return parity_lab.comparison_differences(self.path, "placement", code)

    def test_one_complete_report_for_the_selected_scenario(self):
        self.assertEqual(self.read(), [])
        for changes in ({"ok": 1}, {"ok": False}, {"errors": ["stopped"]}, {"stale_known": ["old"]},
                        {"scenarios": []}, {"scenarios": [self.entry, self.entry]}, {"scenarios": [None]}):
            with self.subTest(changes=changes), patch.dict(self.report, changes), self.assertRaises(ValueError):
                self.read()
        for changes in ({"ok": False}, {"scenario": "debug"}, {"masked_in_vanilla": ["world"]},
                        {"capture_only": True}, {"negative_control": True}, {"known": 1}, {"unknown": [{}]}):
            with self.subTest(changes=changes), patch.dict(self.entry, changes), self.assertRaises(ValueError):
                self.read()
        for code in (1, False, -1, 2):
            with self.subTest(code=code), self.assertRaises(ValueError):
                self.read(code)

    def test_candidate_batch_requires_explicit_comparison_mode(self):
        for value in (True, None, 0, "false"):
            with self.subTest(value=value), patch.dict(self.report, self_test=value), self.assertRaises(ValueError):
                self.read()
        del self.report["self_test"]
        with self.assertRaises(ValueError):
            self.read()

    def test_differences_need_identity_before_assignment(self):
        diff = {"scenario": "placement", "kind": "world", "key": "saved block"}
        self.entry.update(ok=False, unknown=[diff])
        self.report["ok"] = False
        self.assertEqual(self.read(1), [diff])
        for change in ({"scenario": "debug"}, {"probe_id": "wrong"}, {"kind": 1}, {"key": None}):
            with self.subTest(change=change), patch.dict(diff, change), self.assertRaises(ValueError):
                self.read(1)
        self.path.write_text('{"ok":false,' + json.dumps(self.report)[1:])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            parity_lab.comparison_differences(self.path, "placement", 1)


class PlacementFailuresTest(unittest.TestCase):
    def setUp(self):
        self.probes = [
            probe("block", i, state.split("[")[0], "blocks", "placement", [8 + 16 * i, 65, 8], [0],
                  state_id=i, state=state)
            for i, state in enumerate(("minecraft:stone", "minecraft:fire[age=5]", "minecraft:dirt"))
        ]
        self.case, self.owners = parity_lab.placement(self.probes)
        self.middle = self.probes[1]["id"]
        self.setblock, self.target = [i for i, owner in self.owners.items() if owner == self.middle]
        self.last = max(self.owners)

    def lane(self, server, negative=False):
        steps = placement_steps(self.case)
        if negative:
            self.assertNotIn("expect", steps[self.target])
            steps[self.target]["output"] = "Test failed"
        return {"scenario": "placement", "server": server, "bots": {}, "steps": steps}

    def verify(self, result, diffs):
        reads = parity_lab.observations(self.case, self.owners, result)
        with patch.object(parity_lab, "verify_save"):
            parity_lab.verify_block_lane(Path("."), self.probes, result, result["server"], diffs, reads)
        return reads

    def report(self, negative_lanes, *differences):
        diffs = list(differences)
        lanes = {server: self.verify(self.lane(server, server in negative_lanes), diffs)
                 for server in ("java-ref", "coagulate")}
        return parity_map.batch_report(self.probes, lanes, diffs)

    def test_complete_placement(self):
        report = self.report(())
        self.assertEqual([row["status"] for row in report["parity"]], ["pass"] * 3)

    def test_shared_position_fails_every_owner_in_either_order(self):
        first, middle, last = self.probes
        first["pos"] = last["pos"]
        difference = {"kind": "world", "cells": [cell(first["pos"], "old", "new", show=True)]}
        reads = {(p["id"], "live", 0): "Test passed" for p in self.probes}
        lanes = {"java-ref": reads, "coagulate": reads}
        for probes in ([first, middle, last], [last, middle, first]):
            report = parity_map.batch_report(probes, lanes, [difference])
            self.assertEqual([r["status"] for r in report["parity"]], ["fail", "pass", "fail"])
            conflict = parity_map.batch_report(probes, lanes, [difference | {"probe_id": middle["id"]}])
            self.assertEqual(conflict["unassigned"], [0])
            self.assertEqual([r["status"] for r in conflict["parity"]], ["fail"] * 3)

    def test_invalid_attribution_cannot_pass(self):
        for change in ({"probe_id": []}, {"tick": False}, {"tick": []}, {"phase": "reload"}, {"tick": 1},
                       {"cells": None}, {"cells": [[]]}, {"cells": [{}]}, {"cells": [[self.probes[0]["pos"]]]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.report((), {"kind": "world", "probe_id": self.middle} | change)

    def test_boolean_and_float_ticks_and_nonfinite_results_are_invalid(self):
        for tick, value in ((False, "ok"), (0.0, "ok"), (0, {"value": float("nan")}), (0, float("inf"))):
            lane = {(self.middle, "live", tick): value}
            with self.subTest(tick=tick, value=value), self.assertRaises(ValueError):
                parity_map.batch_report(self.probes, {"java-ref": lane, "coagulate": lane}, [])

    def test_a_state_that_does_not_stay_is_an_observation(self):
        self.assertEqual([row["status"] for row in self.report(("java-ref", "coagulate"))["parity"]], ["pass"] * 3)
        for servers in (("java-ref",), ("coagulate",)):
            with self.subTest(servers=servers):
                report = self.report(servers)
                self.assertEqual(report["missing_reads"], [])
                self.assertEqual([row["status"] for row in report["parity"]], ["pass", "fail", "pass"])

    def test_only_negative_reads_allow_another_saved_state(self):
        result = self.lane("java-ref", negative=True)
        reads = parity_lab.observations(self.case, self.owners, result)
        folder = Path(self.enterContext(TemporaryDirectory()))
        diffs = []
        with (patch.object(parity_lab.anvil, "read_chunks", return_value={}),
              patch.object(parity_lab, "saved_state", side_effect=["minecraft:stone", "minecraft:air", "minecraft:air"])):
            parity_lab.verify_block_lane(folder, self.probes, result, "java-ref", diffs, reads)
        self.assertEqual([d["probe_id"] for d in diffs], [self.probes[-1]["id"]])
        self.assertEqual(json.loads((folder / "saved-blocks.json").read_text())[self.middle], "minecraft:air")

    def test_missing_saves_keep_lane_identity_without_guessing(self):
        absent = {"kind": "world", "key": "saved block", "probe_id": self.middle, "actual": None}
        report = self.report((), absent, absent | {"server": "java-ref"}, absent | {"server": "java-ref"})
        saved = (self.middle, "save", 0)
        self.assertEqual(report["missing_reads"], [saved])
        self.assertEqual(report["missing_reads_by_server"], {"java-ref": [saved], "coagulate": [], "unknown": [saved]})

    def test_unassigned_world_difference_still_fails_neighbors(self):
        world = {"kind": "world", "key": "chunk", "field": "block_ticks"}
        report = self.report(("java-ref", "coagulate"), world)
        self.assertIn(world, [report["differences"][i] for i in report["unassigned"]])
        self.assertEqual([row["status"] for row in report["parity"]], ["fail", "fail", "fail"])

    def test_invalid_lane_despite_negative_target(self):
        for index, output in ((self.last + 1, "The game time is 43 tick(s)"),
                              (self.setblock, "Could not set the block"),
                              (self.setblock, "Test failed"),
                              (self.last, "Test failed. Count: 0"),
                              (self.last, None)):
            with self.subTest(index=index, output=output):
                result = self.lane("coagulate", negative=True)
                result["steps"][index]["output"] = output
                with self.assertRaises(ValueError):
                    self.verify(result, [])

    def test_negative_requires_exact_reply_and_expectation(self):
        for change in ({"output": "Test failed "}, {"output": "Unknown command"}, {"output": False},
                       {"expect": "Test failed"}, {"expect": "Test passed"}, {"input": "execute if block 0 0 0 air"}):
            with self.subTest(change=change):
                result = self.lane("java-ref", negative=True)
                result["steps"][self.target].update(change)
                with self.assertRaises(ValueError):
                    self.verify(result, [])
