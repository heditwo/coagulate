"""Tests for the step checks of the real-client session (harness.vanilla_client.session), with a
mocked RCON and no client."""

import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest import mock

from harness.vanilla_client import session, summary


class SummaryTest(unittest.TestCase):
    def saved_profile(self, folder):
        profile = {"name": "smoke", "uuid": str(summary.offline_uuid("smoke"))}
        (folder / "whitelist.json").write_text(json.dumps([profile]))
        (folder / "usercache.json").write_text(json.dumps([profile | {"expiresOn": "2027-01-01 12:00:00 +0000"}]))
        (folder / "server.log").write_text("smoke joined the game")

    def test_save_errors_and_profile_contents(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.saved_profile(folder)
            (folder / "server.log").write_text("Cannot save files: Invalid argument\nCannot save player data: error")
            self.assertEqual(summary.persistence_errors(folder, "smoke"), ["2 server save errors"])
            for name in ("whitelist.json", "usercache.json"):
                self.saved_profile(folder)
                path = folder / name
                for text in (path.read_text().replace("smoke", "wrong"), "[]", "{"):
                    path.write_text(text)
                    self.assertIn(name, summary.persistence_errors(folder, "smoke")[0])

    def test_requires_all_lanes_and_comparisons(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            labels = ["java-ref", "java-ref-2"]
            for label in labels:
                (root / label).mkdir()
                self.saved_profile(root / label)
                (root / label / "report.json").write_text(json.dumps(
                    {"server": label, "username": "smoke", "ok": True, "steps": [], "errors": []}))
            self.assertTrue(summary.summarize(root, labels[:1], 0)["ok"])
            missing = summary.summarize(root, labels, 0)
            self.assertFalse(missing["ok"])
            self.assertEqual(len(missing["compare"]), 12)
            for name in missing["compare"]:
                (root / f"compare-{name}.json").write_text('{"similar": true}')
            self.assertTrue(summary.summarize(root, labels, 0)["ok"])
            self.assertFalse(summary.summarize(root, labels, 1)["ok"])
            (root / "java-ref-2" / "report.json").unlink()
            self.assertFalse(summary.summarize(root, labels, 0)["ok"])


def run_break_and_place(replies: dict) -> dict:
    """Runs smoke_break_and_place with RCON replies chosen by command prefix; returns {step: ok}."""
    fake = session.Session.__new__(session.Session)
    fake.args = types.SimpleNamespace(username="smoke", break_seconds=0)
    steps = {}
    fake.step = lambda name, ok, **details: steps.__setitem__(name, ok)
    fake.xdo = lambda *argv: ""
    fake.screenshot = lambda name: name
    fake.rcon_command = lambda text: next((v for k, v in replies.items() if text.startswith(k)), "")
    with mock.patch.object(session.time, "sleep", lambda seconds: None):
        fake.smoke_break_and_place()
    return steps


class BreakAndPlaceTest(unittest.TestCase):
    GOOD = {"execute if block 0 239 1 minecraft:grass_block": "Test passed",
            "execute if block 0 239 1 minecraft:air": "Test passed",
            "execute if block 0 239 1 minecraft:dirt": "Test passed"}

    def test_real_break_and_place(self):
        self.assertEqual(run_break_and_place(self.GOOD), {"break_block": True, "place_block": True})

    def test_records_selected_item_after_give_and_after_placement(self):
        fake = session.Session.__new__(session.Session)
        fake.args = types.SimpleNamespace(username="smoke", break_seconds=0)
        fake.xdo = mock.Mock()
        fake.screenshot = mock.Mock()
        fake.step = mock.Mock()
        fake.rcon_command = mock.Mock(side_effect=["teleported", "given", "four dirt", "Test passed", "Test passed",
                                                   "Test passed", "three dirt"])
        with mock.patch.object(session.time, "sleep"):
            fake.smoke_break_and_place()
        self.assertEqual(fake.step.call_args_list[0].kwargs["held_after_give"], "four dirt")
        self.assertEqual(fake.step.call_args_list[1].kwargs["held_after"], "three dirt")
        self.assertEqual(fake.rcon_command.call_args_list[2], mock.call("data get entity smoke SelectedItem"))
        self.assertEqual(fake.rcon_command.call_args_list[-1], mock.call("data get entity smoke SelectedItem"))

    def test_target_already_empty_is_no_break(self):
        replies = dict(self.GOOD, **{"execute if block 0 239 1 minecraft:grass_block": "Test failed"})
        self.assertEqual(run_break_and_place(replies), {"break_block": False, "place_block": False})

    def test_failed_reply_text_is_not_a_pass(self):
        replies = dict(self.GOOD, **{"execute if block 0 239 1 minecraft:air": "Test failed (not passed)"})
        self.assertFalse(run_break_and_place(replies)["break_block"])

    def test_no_place(self):
        replies = dict(self.GOOD, **{"execute if block 0 239 1 minecraft:dirt": "Test failed"})
        self.assertEqual(run_break_and_place(replies), {"break_block": True, "place_block": False})


if __name__ == "__main__":
    unittest.main()
