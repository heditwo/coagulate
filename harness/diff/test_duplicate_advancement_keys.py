"""Check that advancement progress packets preserve unique keys at both levels."""

import struct
import unittest

from harness.joinkit import extra, wire


def decode(*progress):
    payload = bytearray([1, 0, 0])
    payload.extend(wire.encode_varint(len(progress)))
    for name, criteria in progress:
        payload.extend(wire.encode_string(name))
        payload.extend(wire.encode_varint(len(criteria)))
        for key, millis in criteria:
            payload.extend(wire.encode_string(key))
            payload.append(millis is not None)
            if millis is not None:
                payload.extend(struct.pack(">q", millis))
    payload.append(1)
    reader = wire.Reader(bytes(payload))
    packet = extra.update_advancements(reader)
    reader.end("update_advancements")
    return packet


class DuplicateAdvancementKeysTest(unittest.TestCase):
    def test_duplicate_advancement(self):
        for second in (123, 456, None):
            with self.subTest(second=second), self.assertRaisesRegex(wire.DecodeError, "duplicate advancement"):
                decode(("test:first", [("found", 123)]), ("test:other", []),
                       ("test:first", [("found", second)]))

    def test_duplicate_criterion(self):
        for first, second in ((None, None), (123, 123), (123, None), (None, 123), (123, 456)):
            with self.subTest(first=first, second=second), self.assertRaisesRegex(wire.DecodeError, "duplicate criterion"):
                decode(("test:first", [("found", first), ("other", None), ("found", second)]))

    def test_criterion_names_are_local_to_each_advancement(self):
        packet = decode(("test:first", [("found", 123), ("other", None)]),
                        ("test:second", [("found", None)]), ("test:empty", []))
        self.assertEqual(packet, {
            "reset": True, "added": [], "removed": [], "show": True,
            "progress": {"test:first": {"found": 123, "other": None},
                         "test:second": {"found": None}, "test:empty": {}},
        })
