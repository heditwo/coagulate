"""Check fishing hook identity from the cast through the last frozen read."""

import io
import json
import math
from pathlib import Path
import struct
import unittest
from unittest.mock import patch
from uuid import UUID

from harness.diff import parity_client_entities as client
from harness.joinkit.wire import encode_varint

POSITION = (400.5, 66.62000000476837, 208.8)


def frame(step, name, payload):
    packet = client.decoders.CLIENTBOUND["play"].index(name)
    return {"type": "frame", "dir": "s2c", "state": "play", "id": packet, "name": name,
            "t": step + 0.5, "hex": (encode_varint(packet) + payload).hex()}


def spawn(step=1, entity=8, identity=42, kind=162, position=POSITION):
    payload = encode_varint(entity) + UUID(int=identity).bytes + encode_varint(kind)
    return frame(step, "add_entity", payload + struct.pack(">3d", *position) + bytes(4) + encode_varint(7))


class HookLifetimeTest(unittest.TestCase):
    def check(self, *frames, authenticated=True):
        query = "data get entity @e[type=minecraft:fishing_bobber,tag=parity_162,limit=1]"
        steps = [{"kind": "hold"}, {"kind": "use_item"}, {"kind": "rcon", "input": query},
                 {"kind": "rcon", "input": "tick step 20"}, {"kind": "rcon", "input": query},
                 {"kind": "leave"}]
        for index, step in enumerate(steps):
            step["start"] = index
        records = [{"type": "header", "started": "1970-01-01T00:00:00+00:00"}, *frames,
                   {"type": "end", "encryption": {"authenticated": authenticated}}]
        stream = io.StringIO("\n".join(map(json.dumps, records)))
        data = client.snbt.parse("{UUID:[I;0,0,0,42],Pos:[400.5d,66.62000000476837d,208.8d]}")
        registry = {"minecraft:fishing_bobber": {"protocol_id": 162}}
        with patch.object(client.inventory, "registry_entries", return_value=registry), \
                patch.object(Path, "open", return_value=stream):
            client.check_hook(Path("Probe.jsonl"), steps, 7, data)

    def test_unrelated_entities_and_removal_after_last_read(self):
        self.check(spawn(), spawn(2, entity=9, identity=43, kind=1),
                   frame(3, "remove_entities", bytes([1, 9])), frame(5, "remove_entities", bytes([1, 8])))

    def test_hook_must_survive_last_read(self):
        for step in (1, 3, 4):
            with self.subTest(step=step), self.assertRaisesRegex(ValueError, "removed"):
                self.check(spawn(), frame(step, "remove_entities", bytes([3, 9, 8, 10])))
        with self.assertRaisesRegex(ValueError, "replaced"):
            self.check(spawn(), spawn(3, identity=43, kind=1))
        with self.assertRaisesRegex(ValueError, "respawn"):
            self.check(spawn(), frame(3, "respawn", b""))

    def test_spawn_matches_each_double_exactly(self):
        for axis in range(3):
            position = list(POSITION)
            position[axis] = math.nextafter(position[axis], math.inf)
            with self.subTest(axis=axis), self.assertRaisesRegex(ValueError, "position"):
                self.check(spawn(position=position))

    def test_trace_authentication_and_hidden_removal(self):
        with self.assertRaises(ValueError):
            self.check(spawn(), authenticated=False)
        removal = frame(3, "remove_entities", bytes([1, 8]))
        with self.assertRaisesRegex(ValueError, "clientbound packet identity"):
            self.check(spawn(), removal | {"name": "entity_event"})
