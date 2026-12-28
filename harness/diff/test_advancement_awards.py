"""Packet evidence for advancement criterion awards."""

import struct
import unittest
from unittest.mock import patch

from harness.diff import parity_advancements as advancements
from harness.joinkit import wire
from harness.joinkit.decoders import CLIENTBOUND

NAME = "test:probe"
PACKET_ID = wire.encode_varint(CLIENTBOUND["play"].index("update_advancements"))


def update(millis=None, *, reset=False, remove=False):
    header = PACKET_ID + bytes([reset, 0, remove])
    if remove:
        return header + wire.encode_string(NAME) + bytes([0, 0])
    criterion = wire.encode_string("found") + bytes([millis is not None])
    if millis is not None:
        criterion += struct.pack(">q", millis)
    return header + b"\x01" + wire.encode_string(NAME) + b"\x01" + criterion + b"\x00"


class AdvancementAwardsTest(unittest.TestCase):
    def awards(self, *packets):
        steps = [{"kind": "join", "input": "Probe"}, {"kind": "rcon", "input": "give Probe test:item"},
                 {"kind": "wait_ticks", "input": 1}]
        frames = ((i, {"name": "update_advancements", "hex": packet.hex()}) for i, packet in enumerate(packets))
        with (patch.object(advancements, "complete_trace", return_value=True),
              patch.object(advancements, "barrier_failure", return_value=None),
              patch.object(advancements, "login_identity", return_value=("profile", "Probe")),
              patch.object(advancements, "step_frames", return_value=frames)):
            return advancements.awards(None, steps, joined=0, grant=1)

    def test_repeat_preserves_first_award_step(self):
        result = self.awards(update(reset=True), update(1234), update(1234))
        self.assertEqual(result, ("profile", {(NAME, "found"): (1, 1234)}))

    def test_changed_or_revoked_award(self):
        with self.assertRaisesRegex(ValueError, "award time changed"):
            self.awards(update(), update(1234), update(1235))
        with self.assertRaisesRegex(ValueError, "revoked"):
            self.awards(update(), update(1234), update())

    def test_reset_or_removal_at_grant(self):
        for packet in (update(reset=True), update(remove=True)):
            with self.subTest(packet=packet), self.assertRaisesRegex(ValueError, "advancements reset"):
                self.awards(update(), packet)

    def test_incomplete_or_trailing_data(self):
        packet = update(1234)
        with self.assertRaises(wire.DecodeError):
            self.awards(update(), packet[:-2])
        with self.assertRaisesRegex(wire.DecodeError, "trailing bytes"):
            self.awards(update(), packet + b"\x00")
