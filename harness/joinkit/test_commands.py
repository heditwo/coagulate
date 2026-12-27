"""Tests for the clientbound commands packet decoder. Run: python3 -m unittest harness.joinkit.test_commands"""

import glob
import json
import os
import random
import struct
import unittest

from harness.joinkit import commands
from harness.joinkit.wire import DecodeError, Reader, encode_string, encode_varint

TRACE_DIR = os.path.join(os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate")), "traces", "java-ref")


def vanilla_traces() -> list[str]:
    return sorted(path for path in glob.glob(os.path.join(TRACE_DIR, "*.jsonl")) if not os.path.islink(path))


def command_frames():
    for path in vanilla_traces():
        with open(path) as handle:
            for line in handle:
                record = json.loads(line)
                if record.get("type") == "frame" and record.get("dir") == "s2c" and record.get("name") == "commands":
                    yield path, record, bytes.fromhex(record["hex"])


def decode_body(body: bytes) -> dict:
    r = Reader(body)
    packet = commands.decode(r)
    r.end("commands")
    return packet


def encode_packet(entries: list, root: int = 0) -> bytes:
    out = bytearray(encode_varint(len(entries)))
    for flags, children, redirect, tail in entries:
        out.append(flags)
        out += encode_varint(len(children))
        for child in children:
            out += encode_varint(child)
        if flags & 8:
            out += encode_varint(redirect)
        out += tail
    out += encode_varint(root)
    return bytes(out)


def synthetic_entries(root_children: list) -> list:
    integer = encode_string("count") + encode_varint(24) + bytes([3]) + struct.pack(">ii", 1, 10)
    return [
        (0, root_children, None, b""),
        (5, [], None, encode_string("b")),
        (1, [], None, encode_string("a")),
        (6, [], None, integer),
    ]


class CommandsTest(unittest.TestCase):
    def test_synthetic_round_trip_and_canonical_order(self):
        first = decode_body(encode_packet(synthetic_entries([1, 2, 3])))
        second = decode_body(encode_packet(synthetic_entries([3, 1, 2])))
        self.assertEqual(first["root"], 0)
        self.assertEqual([node["flags"] for node in first["nodes"]], [0, 5, 1, 6])
        self.assertEqual(first["nodes"][0]["children"], [1, 2, 3])
        self.assertEqual([first["nodes"][i]["name"] for i in (1, 2, 3)], ["b", "a", "count"])
        argument = first["nodes"][3]
        self.assertEqual(argument["parser"], "minecraft:integer")
        self.assertEqual(argument["properties"]["min"], 1)
        self.assertEqual(argument["properties"]["max"], 10)
        self.assertIsNone(argument["suggestions"])

        unordered_first = commands.canonical_tree(first, unordered=True)
        unordered_second = commands.canonical_tree(second, unordered=True)
        self.assertEqual(unordered_first, unordered_second)
        self.assertEqual([child["name"] for child in unordered_first["children"]], ["count", "a", "b"])
        self.assertNotEqual(commands.canonical_tree(first, unordered=False),
                            commands.canonical_tree(second, unordered=False))
        json.dumps(unordered_first)

    def test_redirect_to_ancestor_uses_path_without_recursion(self):
        entries = [
            (0, [1], None, b""),
            (9, [2], 0, encode_string("foo")),
            (1, [], None, encode_string("bar")),
        ]
        tree = commands.canonical_tree(decode_body(encode_packet(entries)), unordered=False)
        self.assertEqual(tree["children"][0]["redirect"], [])
        self.assertEqual(tree["children"][0]["children"][0]["name"], "bar")

    def test_golden_vanilla_traces(self):
        if not os.path.isdir(TRACE_DIR):
            self.skipTest(f"no vanilla trace folder {TRACE_DIR}")
        errors = []
        frames = 0
        gamerule_trees = 0
        for path, record, raw in command_frames():
            frames += 1
            seq = record.get("seq")
            try:
                r = Reader(raw)
                r.varint()
                packet = commands.decode(r)
                r.end("commands")
                tree = commands.canonical_tree(packet, unordered=False)
                if any(child["type"] == "literal" and child["name"] == "gamerule" for child in tree["children"]):
                    gamerule_trees += 1
            except Exception as error:
                errors.append((os.path.basename(path), seq, repr(error)))
        self.assertEqual(errors, [])
        self.assertGreater(frames, 0, f"{TRACE_DIR} has no commands frames")
        self.assertGreater(gamerule_trees, 0, "no commands tree has the literal gamerule under the root")

    def test_random_truncations_and_byte_flips(self):
        if not os.path.isdir(TRACE_DIR):
            self.skipTest(f"no vanilla trace folder {TRACE_DIR}")
        chosen = None
        for _, _, raw in command_frames():
            if b"gamerule" in raw:
                chosen = raw
                break
        if chosen is None:
            for _, _, raw in command_frames():
                chosen = raw
                break
        self.assertIsNotNone(chosen, f"{TRACE_DIR} has no commands frames")
        rng = random.Random(20261227)

        def check(data: bytes) -> None:
            try:
                r = Reader(data)
                r.varint()
                commands.decode(r)
                r.end("commands")
            except DecodeError:
                pass

        for _ in range(2000):
            check(chosen[:rng.randrange(len(chosen) + 1)])
        for _ in range(2000):
            data = bytearray(chosen)
            data[rng.randrange(len(data))] ^= rng.randrange(1, 256)
            check(bytes(data))


if __name__ == "__main__":
    unittest.main()
