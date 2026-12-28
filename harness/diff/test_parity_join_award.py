"""Packet evidence for the crafting table award at join."""

import struct
import unittest
from unittest.mock import patch

from harness.diff import parity_join_award as join, parity_recipe_unlocks as unlocks
from harness.joinkit.decoders import CLIENTBOUND
from harness.joinkit.wire import encode_string, encode_varint

ADVANCEMENT = "minecraft:recipes/decorations/crafting_table"
MILLIS = 1798456974554
JOINED = 1


def frame(name, payload):
    packet = encode_varint(CLIENTBOUND["play"].index(name)) + payload
    return JOINED, {"name": name, "hex": packet.hex()}


def book(ids=(130,), *, flags=2, replace=False, item=17):
    planks = b"\x00" + encode_string("minecraft:planks")
    shaped = bytes([1, 2, 2, 4]) + (b"\x06" + planks) * 4 + bytes([5, item, 1, 0, 0, 4, item])
    entry = shaped + bytes([0, 3, 1, 4]) + planks * 4 + bytes([flags])
    entries = b"".join(encode_varint(i) + entry for i in ids)
    return frame("recipe_book_add", encode_varint(len(ids)) + entries + bytes([replace]))


def update(*, reset=True, name=ADVANCEMENT, definitions=True, show=True, **changes):
    progress = {"unlock_right_away": MILLIS, "has_the_recipe": None} | changes
    entries = [(key, value) for key, value in progress.items() if value is not ...]
    root = encode_string("minecraft:recipes/root")
    impossible = encode_string("impossible")
    added = (encode_string(ADVANCEMENT) + b"\x01" + root + bytes([0, 1, 2]) + encode_string("has_the_recipe")
             + encode_string("unlock_right_away") + bytes(9) + root + bytes([0, 0, 1, 1]) + impossible + bytes(9))
    payload = bytes([reset]) + (b"\x02" + added if definitions else b"\x00")
    payload += bytes([0, 2]) + encode_string(name) + encode_varint(len(entries))
    for key, value in entries:
        payload += encode_string(key) + bytes([value is not None])
        if value is not None:
            payload += struct.pack(">q", value)
    return frame("update_advancements", payload + root + b"\x01" + impossible + bytes([0, show]))


class JoinAwardTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(unlocks, "displays", return_value={"minecraft:crafting_table": [130]}))
        self.enterContext(patch.object(join.inventory, "items", return_value={unlocks.FIRST: {"protocol_id": 17}}))
        self.settings = frame("recipe_book_settings", bytes(8))
        self.empty = book((), replace=True)
        self.sequence = [self.empty, book(), update()]

    def verify(self, frames, settings=True):
        steps = [{"kind": "wait_ticks"}, {"kind": "join", "input": "Probe"}, {"kind": "wait_ticks"}]
        with patch.object(join, "step_frames", return_value=iter(([self.settings] if settings else []) + frames)):
            return join.verify_packets(None, steps, JOINED)

    def test_join_timestamp(self):
        self.assertEqual(self.verify(self.sequence), MILLIS)
        with self.assertRaises(ValueError):
            self.verify(self.sequence, settings=False)

    def test_missing_late_or_duplicate_packet(self):
        for i, (_, packet) in enumerate(self.sequence):
            for replacement in ([], [(JOINED + 1, packet)], [self.sequence[i]] * 2):
                with self.subTest(index=i, replacement=replacement), self.assertRaises(ValueError):
                    self.verify(self.sequence[:i] + replacement + self.sequence[i + 1:])

    def test_order_and_recipe_flags(self):
        for first, second, third in (
                (book(), self.empty, update()), (self.empty, update(), book()), (self.empty, book(item=18), update()),
                (book(()), book(), update()), (book(replace=True), book(), update()),
                (self.empty, book(replace=True), update()), (self.empty, book(flags=3), update()),
                (self.empty, book((131,)), update()), (self.empty, book((130, 131)), update())):
            with self.subTest(first=first, second=second), self.assertRaises(ValueError):
                self.verify([first, second, third])

    def test_invalid_advancement_progress(self):
        for packet in (update(definitions=False), update(show=False), update(reset=False),
                       update(name="test:other"), update(unlock_right_away=None),
                       update(unlock_right_away=...), update(has_the_recipe=...), update(has_the_recipe=MILLIS)):
            with self.subTest(packet=packet), self.assertRaises(ValueError):
                self.verify([self.empty, book(), packet])
