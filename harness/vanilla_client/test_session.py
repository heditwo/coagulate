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


class MovementTest(unittest.TestCase):
    def setUp(self):
        self.client = session.Session.__new__(session.Session)
        self.client.args = types.SimpleNamespace(username="smoke")
        self.client.step = mock.Mock()
        self.client.xdo = mock.Mock()
        self.client.screenshot = mock.Mock()
        self.enterContext(mock.patch.object(session.time, "sleep"))

    def test_vectors_need_finite_typed_values_for_this_player(self):
        prefix = "smoke has the following entity data: "
        self.client.rcon_command = mock.Mock(return_value=prefix + "[0.5d, 240.0d, 5.0d]")
        self.assertEqual(self.client.position(), [0.5, 240, 5])
        for bad in ("[1d, 240d, 1E999d]", "[0d, 240d, 2f]", "[0d, 240d, 3d] trailing", "0d, 240d, 3d"):
            self.client.rcon_command.return_value = prefix + bad
            self.assertIsNone(self.client.position())
        self.client.rcon_command.return_value = "Alice has the following entity data: [0.5d, 240.0d, 2.0d]"
        self.assertIsNone(self.client.position())
        for bad in ("[0f, 91f]", "[1E999f, 0f]", "[0d, 30d]"):
            self.client.rcon_command.return_value = prefix + bad
            self.assertIsNone(self.client.rotation())

    def test_camera_reset_requires_the_exact_position_and_rotation(self):
        for pos, rot, valid in (([0.5, 240, 0.5], [0, 30], True), ([0.5, 239, 0.5], [0, 30], False),
                                ([0.5, 240, 0.5], [4, 30], False), (None, None, False)):
            self.client.report = {"errors": []}
            self.client.rcon_command = mock.Mock(return_value=session.teleport_reply("smoke"))
            self.client.position = mock.Mock(return_value=pos)
            self.client.rotation = mock.Mock(return_value=rot)
            self.client.fixed_view("walk")
            self.assertEqual(not self.client.report["errors"], valid)

    def test_forward_motion_is_south_from_the_platform_origin(self):
        for after in ([0.5, 240, 4.8], [0.5, 240, -4], [4.5, 240, 0.5], [0.5, 239, 5], [0.5, 240, 100], None):
            self.client.position = mock.Mock(side_effect=[[0.5, 240, 0.5], after])
            self.client.smoke_walk()
            self.assertEqual(self.client.step.call_args.args[1], after == [0.5, 240, 4.8])

    def test_look_requires_a_right_turn_and_downward_pitch(self):
        for after in ([22.5, 39], [360, 32], [-20, 39], [22.5, 25], [22.5, 30], None):
            self.client.rotation = mock.Mock(side_effect=[[0, 30], after])
            self.client.smoke_look()
            self.assertEqual(self.client.step.call_args.args[1], after == [22.5, 39])

    def test_inventory_needs_all_four_rows_of_bevelled_slots(self):
        image = mock.Mock(size=(854, 480))
        image.getpixel.side_effect = lambda pos: (55,) * 3 if pos[0] % 36 == 12 else (255,) * 3
        self.assertTrue(session.inventory_grid(image))
        image.getpixel.side_effect = None
        image.getpixel.return_value = (55,) * 3
        self.assertFalse(session.inventory_grid(image))


class BreakAndPlaceTest(unittest.TestCase):
    GOOD = {"tp ": "Teleported smoke to 0.500000, 240.000000, 0.500000",
            "give ": "Gave 4 [Dirt] to smoke",
            "data get ": 'smoke has the following entity data: {count: 4, id: "minecraft:dirt"}',
            "execute if block 0 239 1 minecraft:grass_block": "Test passed",
            "execute if block 0 239 1 minecraft:air": "Test passed",
            "execute if block 0 239 1 minecraft:dirt": "Test passed"}

    def test_invalid_grants_or_inventory_reads_fail(self):
        for key in ("tp ", "give ", "data get ", "execute if block 0 239 1 minecraft:grass_block"):
            for reply in ("", "<rcon error: closed>", "Test passed. Count: 0"):
                self.assertEqual(run_break_and_place(self.GOOD | {key: reply}), {"break_block": False, "place_block": False})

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
