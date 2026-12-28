"""Require forward input, release, the final grounded position and a later camera turn."""

import struct
import unittest
from unittest.mock import patch

from harness.joinkit.wire import Reader
from harness.vanilla_client.motion import verify_motion


class MotionTest(unittest.TestCase):
    def setUp(self):
        self.steps = [{"step": "walk_forward", "before": [0.5, 240, 0.5], "after": [0.5, 240, 5.25]},
                      {"step": "look_around", "before": [0, 30], "after": [22.500002, 39]}]
        self.events = [("player_input", b"\x01"), ("player_input", b"\0"),
                       ("move_player_pos", struct.pack(">dddB", 0.5, 240, 5.25, 1)),
                       ("move_player_rot", struct.pack(">ffB", 22.500002, 39, 1)),
                       ("player_action", b"")]

    def verify(self, events):
        stream = ((name, Reader(body)) for name, body in [self.noon, *events])
        return [name for name, _ in verify_motion(stream, self.steps)]

    def test_motion_order_and_landing(self):
        self.assertEqual(self.verify(self.events), ["player_action"])
        for i in range(4):
            with self.subTest(i=i), self.assertRaises(ValueError):
                self.verify(self.events[:i] + self.events[i+1:])
            changed = self.events.copy()
            changed[i], changed[i+1] = changed[i+1], changed[i]
            with self.subTest(swap=i), self.assertRaises(ValueError):
                self.verify(changed)
        for i in (2, 3):
            changed = self.events.copy()
            packet, body = changed[i]
            changed[i] = packet, body[:-1] + b"\0"
            with self.assertRaises(ValueError):
                self.verify(changed)

    noon = ("set_time", bytes.fromhex("00000000000001260100f02e0000000000000000"))

    def test_empty_clock_update_preserves_noon_but_dawn_fails(self):
        empty = ("set_time", bytes(9))
        stale = ("set_time", bytes.fromhex("000000000000017f0100ff020000000000000000"))
        self.verify([empty, *self.events])
        for events in ([stale, empty, *self.events], [*self.events, stale]):
            with self.assertRaisesRegex(ValueError, "clock"):
                self.verify(events)

    def test_malformed_or_unconfirmed_observations(self):
        for index, bad in ((0, [0.5, 240, 5.26]), (0, [0.5, 240, float("inf")]), (0, [1, 240, 5.25]),
                           (1, [22.5, 45]), (1, [360, 39]), (1, None), (1, [True, 39])):
            with self.subTest(value=bad), patch.dict(self.steps[index], after=bad), self.assertRaises(ValueError):
                self.verify(self.events)
