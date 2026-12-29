import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff import parity_commands
from harness.diff.parity_fixtures import flat_steps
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
        self.steps = flat_steps(self.case)
        for step in self.steps:
            clock = "The game time is 50 tick(s)"
            if step["input"] == "time query gametime":
                step["output"] = clock
            if step["kind"] == "join":
                step["output"] = {"spawned": True, "whitelist": "Added Probe to the whitelist"}
            step["end_game_time"] = clock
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

    def replay(self, status="missing", missing=True, **metadata):
        outcomes = [dict(self.row, status=status, diffs=0 if status == "pass" else 1)]
        self.write("parity.json", outcomes)
        self.write("batch.json", dict(candidate_image_id=self.image, parity=outcomes, differences=[],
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

    def test_pass_uses_frozen_clock_offsets_but_returns_raw_replies(self):
        self.row["details"]["command"] = "time query gametime"
        self.case, _ = parity_commands.scenario([self.row])
        self.write("cases/command-redirect.json", self.case)
        self.write("command-redirect/scenario.json", self.case)
        self.steps[self.index]["input"] = "time query gametime"
        replies = {"java-ref": "The game time is 50 tick(s)", "coagulate": "The game time is 75 tick(s)"}
        for lane, clock in replies.items():
            for step in self.steps:
                step["end_game_time"] = clock
                if step["input"] == "time query gametime":
                    step["output"] = clock
            self.record(lane, clock)
        self.assertEqual(self.replay("pass", False)["replies"], replies)

    def test_empty_reference_stays_missing_and_requires_both_traces(self):
        report = self.replay()
        self.assertEqual(report["status"], "missing")
        self.assertEqual(report["replies"], {"java-ref": "", "coagulate": ""})
        self.assertEqual(self.trace.call_count, 2)
        self.trace.side_effect = ValueError("invalid command barriers")
        with self.assertRaisesRegex(ValueError, "barriers"):
            self.replay()

    def test_empty_reference_requires_recorded_missing_read(self):
        with self.assertRaisesRegex(ValueError, "missing read"):
            self.replay(missing=False)
        with self.assertRaisesRegex(ValueError, "vanilla rejected"):
            self.replay(status="fail")
        self.record("java-ref", "Unknown command")
        with self.assertRaisesRegex(ValueError, "vanilla rejected"):
            self.replay()

    def test_raw_replies_preserve_whitespace_and_reject_changed_input_or_clock(self):
        self.record("java-ref", "  first\nsecond ")
        self.record("coagulate", "different")
        report = self.replay(status="fail", missing=False)
        self.assertEqual(report["replies"], {"java-ref": "  first\nsecond ", "coagulate": "different"})
        for change in ({"input": "list"}, {"end_game_time": "The game time is 51 tick(s)"}):
            with patch.dict(self.steps[self.index], change), self.assertRaises(ValueError):
                self.record("coagulate", "different")
                self.replay(status="fail", missing=False)
