"""Unit tests for region_nbt.py: NBT round trips and region chunk read and write."""
import os
import struct
import tempfile
import unittest
import zlib

import region_nbt as n


def sample():
    return n.Tag(n.COMPOUND, [
        ("byte", n.Tag(n.BYTE, -5)),
        ("short", n.Tag(n.SHORT, 1234)),
        ("int", n.Tag(n.INT, -2147483648)),
        ("long", n.Tag(n.LONG, 9223372036854775807)),
        ("float", n.Tag(n.FLOAT, 0.5)),
        ("double", n.Tag(n.DOUBLE, -1.25)),
        ("bytes", n.Tag(n.BYTE_ARRAY, [1, -1, 0])),
        ("text", n.Tag(n.STRING, "abc \u00e9\u20ac\x00 \U0001f600")),
        ("list", n.Tag(n.LIST, n.ListValue(n.INT, [n.Tag(n.INT, 1), n.Tag(n.INT, 2)]))),
        ("empty_list", n.Tag(n.LIST, n.ListValue(n.END, []))),
        ("nested", n.Tag(n.COMPOUND, [("inner", n.Tag(n.STRING, "x"))])),
        ("ints", n.Tag(n.INT_ARRAY, [7, -8])),
        ("longs", n.Tag(n.LONG_ARRAY, [1 << 40, -(1 << 40)])),
    ])


class NbtTests(unittest.TestCase):
    def test_round_trip_keeps_values_and_bytes(self):
        data = n.write_named("root", sample())
        name, tag = n.read_named(data)
        self.assertEqual(name, "root")
        self.assertEqual(tag, sample())
        self.assertEqual(n.write_named(name, tag), data)

    def test_modified_utf8_null_and_supplementary(self):
        self.assertEqual(n.encode_mutf8("\x00"), b"\xc0\x80")
        self.assertEqual(len(n.encode_mutf8("\U0001f600")), 6)
        self.assertEqual(n.decode_mutf8(n.encode_mutf8("a\x00\U0001f600")), "a\x00\U0001f600")

    def test_lone_surrogates_round_trip(self):
        for data in (b"\xed\xa0\x80", b"\xed\xb0\x80", b"a\xed\xa0\x80b"):
            self.assertEqual(n.encode_mutf8(n.decode_mutf8(data)), data)

    def test_surrogate_pair_as_two_three_byte_sequences(self):
        data = b"\xed\xa0\xbd\xed\xb8\x80"
        self.assertEqual(n.decode_mutf8(data), "\U0001f600")
        self.assertEqual(n.encode_mutf8(n.decode_mutf8(data)), data)

    def test_invalid_modified_utf8_is_refused(self):
        for data in (b"\xc2\x41", b"\xe1\x80\x41", b"\xe1\x41\x80", b"\xc2", b"\xe1\x80", b"\xf0\x9f\x98\x80", b"\x80", b"\xff"):
            with self.assertRaises(n.NbtError, msg=repr(data)):
                n.decode_mutf8(data)

    def test_truncated_and_trailing_data_fail(self):
        data = n.write_named("", sample())
        with self.assertRaises(n.NbtError):
            n.read_named(data[:-3])
        with self.assertRaises(n.NbtError):
            n.read_named(data + b"\x00")

    def test_get_and_put(self):
        tag = sample()
        self.assertEqual(n.get(tag, "int").value, -2147483648)
        n.put(tag, "int", n.Tag(n.INT, 3))
        n.put(tag, "new", n.Tag(n.BYTE, 1))
        self.assertEqual(n.get(tag, "int").value, 3)
        self.assertEqual(tag.value[-1][0], "new")
        self.assertIsNone(n.get(tag, "missing"))


class SnbtTests(unittest.TestCase):
    def test_snbt_of_structures(self):
        tag = n.Tag(n.COMPOUND, [("starts", n.Tag(n.COMPOUND, [])), ("References", n.Tag(n.COMPOUND, [("minecraft:village_plains", n.Tag(n.LONG_ARRAY, [5]))]))])
        self.assertEqual(n.to_snbt(tag), "{starts:{},References:{minecraft:village_plains:[L;5L]}}")


class RegionTests(unittest.TestCase):
    def make_region(self, path, cx, cz, tag):
        payload = zlib.compress(n.write_named("", tag))
        blob = struct.pack(">IB", len(payload) + 1, 2) + payload
        sectors = (len(blob) + 4095) // 4096
        header = bytearray(8192)
        i = 4 * ((cx & 31) + (cz & 31) * 32)
        header[i:i + 4] = struct.pack(">I", (2 << 8) | sectors)
        with open(path, "wb") as f:
            f.write(header + blob + b"\x00" * (sectors * 4096 - len(blob)))

    def test_read_edit_write_read(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, n.region_file_name(10, 55))
            self.assertEqual(n.region_file_name(10, 55), "r.0.1.mca")
            self.make_region(path, 10, 55, sample())
            name, tag = n.read_chunk(path, 10, 55)
            self.assertEqual(tag, sample())
            self.assertIsNone(n.read_chunk(path, 11, 55))
            n.put(tag, "text", n.Tag(n.STRING, "changed"))
            n.write_chunk(path, 10, 55, name, tag)
            self.assertEqual(n.get(n.read_chunk(path, 10, 55)[1], "text").value, "changed")

    def test_growing_chunk_moves_to_the_end(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "r.0.0.mca")
            self.make_region(path, 0, 0, sample())
            name, tag = n.read_chunk(path, 0, 0)
            n.put(tag, "big", n.Tag(n.BYTE_ARRAY, [b - 128 for b in os.urandom(20000)]))
            n.write_chunk(path, 0, 0, name, tag)
            self.assertEqual(len(n.get(n.read_chunk(path, 0, 0)[1], "big").value), 20000)


if __name__ == "__main__":
    unittest.main()