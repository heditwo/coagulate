import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import compare_runs, parity_commands, parity_map, plan
from harness.diff.parity_fixtures import command_steps
from .command_reads import check_command


class CommandReads(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "0000"
        self.image = "sha256:" + "a" * 64
        self.row = {"registry": "command", "id": "command/execute/1/redirect/redirect", "entry": "execute",
                    "variant": "redirect", "class": "ExecuteCommand", "pos": [8, 65, 8],
                    "details": {"command": "execute if data block 8 65 8 probe run list",
                                "ticks": [0], "isolated": True, "available": True}}
        self.enterContext(patch("harness.suite.parity_map.probes", return_value=[self.row]))
        self.enterContext(patch("harness.suite.cycle_reads.plan",
                                return_value=([("commands/redirect", 0, [self.row])], [], 0)))
        self.trace = self.enterContext(patch.object(parity_commands, "verify_lane"))
        self.case, owners = parity_commands.scenario([self.row])
        self.index, = owners
        self.write("cases/command-redirect.json", self.case)
        self.write("command-redirect/scenario.json", self.case)
        self.steps = command_steps(self.case)
        self.record("java-ref", "")
        self.record("coagulate", "")

    def write(self, name, value):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))

    def record(self, lane, reply):
        self.steps[self.index]["output"] = reply
        self.write(f"command-redirect/{lane}/result.json", dict(
            server=lane, scenario=self.case["name"], steps=self.steps,
            bots={"Probe": {"errors": [], "disconnect_reason": None}}))

    def replay(self, status="missing", missing=True, differences=None, **metadata):
        if status == "missing" and differences is None:
            differences = [{"kind": "run", "server": "java-ref", "error": "missing lane"}]
        outcomes = [dict(self.row, status=status, diffs=1 if status == "fail" else 0)]
        self.write("parity.json", outcomes)
        self.write("batch.json", dict(candidate_image_id=self.image, parity=outcomes, differences=differences or [],
                                      missing_reads=[[self.row["id"], "live", 0]] if missing else [], **metadata))
        return check_command(self.folder, "digest", self.image)

    def test_stored_pass_requires_complete_equal_normalized_observations(self):
        for lane in ("java-ref", "coagulate"):
            self.record("java-ref", "first")
            self.record("coagulate", "first")
            self.assertEqual(self.replay("pass", False)["status"], "pass")
            with self.assertRaisesRegex(ValueError, "Stored command pass"):
                self.replay("pass", True)
            for reply in ("second", "different", "FIRST"):
                self.record(lane, reply)
                with self.subTest(lane=lane, reply=reply), self.assertRaisesRegex(ValueError, "Stored command pass"):
                    self.replay("pass", False)

    def test_pass_rejects_contradictory_optional_fields_and_preserves_older_records(self):
        for lane in ("java-ref", "coagulate"):
            self.record(lane, "first")
        empty = {"java-ref": [], "coagulate": []}
        for servers in ({}, {"missing_reads_by_server": empty}):
            for indices in ({}, {"unassigned": []}):
                self.assertEqual(self.replay("pass", False, **servers, **indices)["status"], "pass")
        for value in ([0], None, False, {}):
            with self.subTest(indices=value), self.assertRaisesRegex(ValueError, "Stored command pass"):
                self.replay("pass", False, unassigned=value)
        read = [[self.row["id"], "live", 0]]
        for value in (None, [], {}, {"java-ref": []}, empty | {"other": []},
                      empty | {"java-ref": read}, empty | {"coagulate": read}):
            with self.subTest(servers=value), self.assertRaisesRegex(ValueError, "Stored command pass"):
                self.replay("pass", False, missing_reads_by_server=value)

    def test_frozen_command_requires_the_target_time_in_both_lanes(self):
        self.row["details"]["command"] = "time query gametime"
        self.case, owners = parity_commands.scenario([self.row])
        self.index, = owners
        self.write("cases/command-redirect.json", self.case)
        self.write("command-redirect/scenario.json", self.case)
        self.steps = command_steps(self.case)
        replies = {lane: f"The game time is {plan.FREEZE_TIME} tick(s)" for lane in ("java-ref", "coagulate")}
        for lane, clock in replies.items():
            self.record(lane, clock)
        self.assertEqual(self.replay("pass", False)["replies"], replies)
        shifted = f"The game time is {plan.FREEZE_TIME + 1} tick(s)"
        for step in self.steps:
            if "end_game_time" in step:
                step["end_game_time"] = shifted
            if step["phase"] == "steps" and step["input"] == "time query gametime":
                step["output"] = shifted
        self.record("coagulate", shifted)
        with self.assertRaisesRegex(ValueError, "wrong frozen clock origin"):
            self.replay("pass", False)

    def test_stone_placement_requires_exact_reply(self):
        place, = [step for step in self.steps if step["input"] == parity_commands.PLACE]
        self.assertEqual(place["expect"], "Changed the block at 8, 65, 8")
        place["output"] = "Could not set the block"
        self.record("java-ref", "")
        with self.assertRaisesRegex(ValueError, "failed command step"):
            self.replay()

    def test_empty_reference_stays_missing_and_requires_both_traces(self):
        report = self.replay()
        self.assertEqual(report["status"], "missing")
        self.assertEqual(report["replies"], {"java-ref": "", "coagulate": ""})
        self.assertEqual(self.trace.call_count, 2)
        self.trace.side_effect = ValueError("invalid command barriers")
        with self.assertRaisesRegex(ValueError, "barriers"):
            self.replay()

    def test_missing_read_belongs_to_the_rejected_reference_only(self):
        read = [[self.row["id"], "live", 0]]
        lanes = {"java-ref": read, "coagulate": []}
        self.replay(missing_reads_by_server=lanes)
        for invalid in ({"java-ref": [], "coagulate": read}, lanes | {"coagulate": read}, None):
            with self.subTest(lanes=invalid), self.assertRaises(ValueError):
                self.replay(missing_reads_by_server=invalid)
        with self.assertRaises(ValueError):
            self.replay(differences=[])
        self.record("java-ref", "same")
        self.record("coagulate", "same")
        with self.assertRaises(ValueError):
            self.replay()
        with self.assertRaises(ValueError):
            self.replay(missing=False)

    def test_pinned_report_before_per_server_missing_reads(self):
        report = parity_map.batch_report

        def older_report(*args):
            batch = report(*args)
            del batch["missing_reads_by_server"]
            return batch

        with patch.object(parity_map, "batch_report", older_report):
            self.assertEqual(self.replay()["status"], "missing")

    def test_empty_reference_requires_recorded_missing_read(self):
        with self.assertRaisesRegex(ValueError, "missing read"):
            self.replay(missing=False)
        with self.assertRaisesRegex(ValueError, "vanilla rejected"):
            self.replay(status="fail")
        self.record("java-ref", "Unknown command")
        with self.assertRaisesRegex(ValueError, "vanilla rejected"):
            self.replay()

    def reply_diff(self):
        results = {lane: json.loads((self.folder / f"command-redirect/{lane}/result.json").read_text())
                   for lane in ("java-ref", "coagulate")}
        diff, = compare_runs.compare_steps(self.case["name"], results)
        # Archived batches store the report form, which adds cell_count (#6032).
        return dict(compare_runs._brief(diff), probe_id=self.row["id"], phase="live", tick=0, observation="reply")

    def test_failure_requires_the_exact_step_difference_and_both_replies(self):
        self.record("java-ref", "one")
        self.record("coagulate", "two")
        diff = self.reply_diff()
        self.replay("fail", False, [diff], unassigned=[])
        for change in ({"java": "two"}, {"coagulate": "one"}, {"tick": False}, {"key": "step 1"},
                       {"cells": []}, {"observation": "other"}, {"probe_id": "wrong"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.replay("fail", False, [diff | change])
        with self.assertRaises(ValueError):
            self.replay("fail", False, [])
        self.record("coagulate", "one")
        with self.assertRaises(ValueError):
            self.replay("fail", False, [diff])

    def test_shared_world_failure_cannot_hide_a_changed_reply(self):
        world = [{"kind": "world", "key": "file data/minecraft/weather.dat"}]
        for lane in ("java-ref", "coagulate"):
            self.record(lane, "same")
        self.replay("fail", False, world, unassigned=[0])
        with self.assertRaises(ValueError):
            self.replay("fail", False, world, unassigned=[])
        self.record("java-ref", "changed")
        with self.assertRaises(ValueError):
            self.replay("fail", False, world, unassigned=[0])

    def test_raw_replies_preserve_whitespace_and_reject_changed_input_or_clock(self):
        self.record("java-ref", "  first\nsecond ")
        self.record("coagulate", "different")
        report = self.replay("fail", False, [self.reply_diff()])
        self.assertEqual(report["replies"], {"java-ref": "  first\nsecond ", "coagulate": "different"})
        for change in ({"input": "list"}, {"end_game_time": "The game time is 51 tick(s)"}):
            with patch.dict(self.steps[self.index], change), self.assertRaises(ValueError):
                self.record("coagulate", "different")
                self.replay(status="fail", missing=False)
