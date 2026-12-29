import json
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.diff.plan import BARRIER_PING
from harness.joinkit import decoders, wire
from .client_blocks import replay_chunk, verify_client_blocks
from .trace import complete_trace


def packet(name, payload):
    number = decoders.CLIENTBOUND["play"].index(name)
    raw = wire.encode_varint(number) + payload
    return dict(type="frame", dir="s2c", state="play", name=name, id=number, hex=raw.hex(), len=len(raw))


def marker(index):
    text = f"harness-barrier-{BARRIER_PING + index}".encode()
    return packet("system_chat", b"\x08" + len(text).to_bytes(2, "big") + text + b"\x00")


class ClientBlocks(unittest.TestCase):
    def test_repeated_chunks_copy_sections_and_validate_every_changed_payload(self):
        world = decoders.World()
        world.keep_blocks = True
        world.registries["minecraft:dimension_type"] = [("minecraft:overworld", {"min_y": 0, "height": 16})]
        cache = {}
        body = b"\x00\x08" + bytes(8) + bytes(7)

        def load(x, payload=body):
            reader = wire.Reader(struct.pack(">ii", x, -1) + payload)
            replay_chunk(reader, world, cache)
            reader.end("chunk")

        with patch.object(decoders, "blocks_report", return_value={"count": 2, "air": {0}}), patch.object(
                decoders, "level_chunk_with_light", wraps=decoders.level_chunk_with_light) as decode:
            load(0)
            world.set_block(0, 0, -16, 1)
            load(1)
            self.assertEqual(world.block_at(16, 0, -16), 0)
            world.set_block(16, 0, -16, 1)
            load(2)
            self.assertEqual(world.block_at(32, 0, -16), 0)
            self.assertEqual(world.block_at(0, 0, -16), 1)
            self.assertEqual(decode.call_count, 1)
            self.assertEqual(world.chunks_received, 3)
            for invalid in (body[:-1], body + b"\x00", body[:7] + b"\x02" + body[8:]):
                with self.assertRaises(wire.DecodeError):
                    load(3, invalid)
            self.assertEqual(len(cache), 1)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "Probe.jsonl"
        self.records = [dict(kind="join", input="Probe"),
                        dict(kind="client_block", input=["Probe", 0, 0, 0], output="minecraft:stone"),
                        dict(kind="leave", input="Probe")]
        self.update = packet("block_update", bytes(8) + b"\x01")

    def replay(self, frames, authenticated=True, *, protocol=779, suffix="", end=None):
        world = decoders.World()
        world.registries["minecraft:dimension_type"] = [("minecraft:overworld", {"min_y": 0, "height": 16})]
        world.chunks.add((0, 0))
        world.sections[0, 0, 0] = [0] * 4096
        rows = [dict(type="header", server="java-ref", protocol=protocol),
                *(frame | {"seq": i} for i, frame in enumerate(frames)),
                dict(type="end", frames=len(frames), errors=[], encryption={"authenticated": authenticated})]
        rows[-1].update(end or {})
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows) + suffix)
        with patch.object(decoders, "World", return_value=world), patch.object(
                decoders, "blocks_report", return_value={"count": 2, "names": {0: "minecraft:air", 1: "minecraft:stone"}}):
            verify_client_blocks(self.path, "java-ref", self.records, "Probe", 0)

    def test_only_updates_before_the_read_count(self):
        self.replay([self.update, marker(0), marker(1)])
        for frames in ([marker(0), self.update, marker(1)], [self.update, marker(1)],
                       [self.update | {"name": "system_chat"}, marker(0), marker(1)],
                       [packet("block_update", bytes(8) + b"\x01\x00"), marker(0), marker(1)]):
            with self.assertRaises(ValueError):
                self.replay(frames)

    def test_contradictory_updates_cannot_hide_behind_invalid_packet_metadata(self):
        air = packet("block_update", bytes(9))
        for first, second, value in ((self.update, air, "minecraft:stone"), (air, self.update, "minecraft:air")):
            self.records[1]["output"] = value
            self.replay([first, marker(0), marker(1)])
            with self.assertRaisesRegex(ValueError, "client block differs"):
                self.replay([first, second, marker(0), marker(1)])
            for change in ({"dir": "unknown"}, {"dir": None}, {"dir": "c2s"}, {"state": "bogus"},
                           {"state": None}, {"state": "login"}, {"name": "login"}, {"id": 0}):
                with self.subTest(value=value, change=change):
                    with self.assertRaisesRegex(ValueError, "Invalid packet identity"):
                        self.replay([first, second | change, marker(0), marker(1)])
                    self.assertFalse(complete_trace(self.path, authenticated=True))

    def test_protocol_and_packet_ids_require_integers(self):
        frames = [self.update, marker(0), marker(1)]
        with self.subTest(field="protocol"), self.assertRaises(ValueError):
            self.replay(frames, protocol=779.0)
        with self.subTest(field="id"), self.assertRaises(ValueError):
            self.replay([self.update | {"id": float(self.update["id"])}, *frames[1:]])

    def test_all_frames_and_the_authenticated_end_are_required_after_the_last_read(self):
        frames = [self.update, marker(0), marker(1)]
        for extra in (marker(2), marker(1), packet("pong_response", bytes(8)),
                      self.update | {"len": 0}, self.update | {"error": "bad"}):
            with self.assertRaises(ValueError):
                self.replay([*frames, extra])
        for end in ({"frames": 3.0}, {"frames": 2}, {"errors": ["failed"]}, {"type": "other"}):
            with self.assertRaises(ValueError):
                self.replay(frames, end=end)
        with self.assertRaises(ValueError):
            self.replay(frames, suffix="{}\n")
        with self.assertRaises(ValueError):
            self.replay(frames[:-1])

    def test_trace_and_read_must_match(self):
        frames = [self.update, marker(0), marker(1)]
        with self.assertRaises(ValueError):
            self.replay(frames, False)
        for change in ({"output": "minecraft:air"}, {"input": ["Probe", 1, 0, 0]}, {"input": ["Other", 0, 0, 0]}):
            with patch.dict(self.records[1], change), self.assertRaises(ValueError):
                self.replay(frames)
