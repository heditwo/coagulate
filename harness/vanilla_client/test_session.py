"""Tests for the step checks of the real-client session (harness.vanilla_client.session), with a
mocked RCON and no client."""

import types
import unittest
from unittest import mock

from harness.vanilla_client import session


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
