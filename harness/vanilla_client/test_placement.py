"""Synthetic protocol 779 smoke sessions, including both observed pickup orders."""

import io
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from harness.joinkit import decoders, wire
from harness.joinkit.bot import pack_position
from harness.joinkit.client import SB
from harness.vanilla_client.placement import verify_placement


def frame(name, payload=b"", direction="s2c", state="play"):
    number = SB[state, name] if direction == "c2s" else decoders.CLIENTBOUND[state].index(name)
    raw = wire.encode_varint(number) + payload
    return dict(type="frame", state=state, dir=direction, name=name, id=number, len=len(raw), hex=raw.hex())


def slot(version, count, index=36, item=67):
    return frame("container_set_slot", bytes([0, version, 0, index, count, item, 0, 0]))


def session():
    name = wire.encode_string("smoke")
    identity = wire.offline_uuid("smoke").bytes
    dimension = wire.encode_string("minecraft:overworld")
    login = struct.pack(">i", 7) + b"\0\1" + dimension + bytes([20, 4, 4, 0, 1, 0, 0])
    login += dimension + bytes([0, 0, 1, 0, 0, 63, 1, 1])
    target = pack_position(0, 239, 1)
    wall = pack_position(0, 239, 2)
    drop = bytes([9]) + bytes(16) + bytes([74]) + struct.pack(">ddd", .4, 239.2, 1.6) + bytes(5)
    return {
        "handshake": frame("intention", wire.encode_varint(779) + b"\1x\x63\xdd\2", "c2s", "handshake"),
        "hello": frame("hello", name + identity, "c2s", "login"),
        "challenge": frame("key", b"challenge", "s2c", "login"),
        "response": frame("key", b"response", "c2s", "login"),
        "profile": frame("login_finished", identity + name + bytes(18), state="login"),
        "login_ack": frame("login_acknowledged", direction="c2s", state="login"),
        "configured": frame("finish_configuration", state="configuration"),
        "ready": frame("finish_configuration", direction="c2s", state="configuration"),
        "login": frame("login", login),
        "held": frame("set_held_slot", b"\0"),
        "inventory": frame("container_set_content", bytes([0, 1, 46]) + bytes(47)),
        "give": slot(2, 4),
        "start": frame("player_action", b"\0" + target + b"\1\1", "c2s"),
        "start_ack": frame("block_changed_ack", b"\1"),
        "break": frame("player_action", b"\3" + target + b"\1\2", "c2s"),
        "air": frame("block_update", target + b"\0"),
        "spawn": frame("add_entity", drop),
        "metadata": frame("set_entity_data", bytes([9, 8, 7, 1, 67, 0, 0, 255])),
        "break_ack": frame("block_changed_ack", b"\2"),
        "use": frame("use_item_on", b"\0" + wall + b"\2" + struct.pack(">fff??", .5, .02, 0, False, False)
                     + b"\3", "c2s"),
        "placed": frame("block_update", target + b"\x0a"),
        "spent": slot(3, 3),
        "ack": frame("block_changed_ack", b"\3"),
        "take": frame("take_item_entity", bytes([9, 7, 1])),
        "return": slot(4, 4),
        "remove": frame("remove_entities", bytes([1, 9])),
    }


def verify(packets, name="smoke", *, steps=None, **end):
    records = [{"type": "header", "protocol": 779}]
    records.extend(f | {"seq": i} for i, f in enumerate(packets.values()))
    records.append(dict(type="end", frames=len(packets), errors=[], encryption={"authenticated": True}) | end)
    with patch.object(Path, "open", return_value=io.StringIO("\n".join(map(json.dumps, records)))):
        verify_placement(Path("smoke.jsonl"), name, steps=steps)


class PlacementTest(unittest.TestCase):
    def test_pickup_must_explain_the_reported_slot(self):
        frames = session()
        four = 'smoke has the following entity data: {count: 4, id: "minecraft:dirt"}'
        steps = [{"step": "break_block", "held_after_give": four}, {"step": "place_block", "held_after": four}]
        with patch("harness.vanilla_client.placement.verify_motion", side_effect=lambda stream, rows: stream):
            verify(frames, steps=steps)
            for key in ("take", "return", "remove"):
                del frames[key]
            with self.assertRaisesRegex(ValueError, "inventory differs"):
                verify(frames, steps=steps)
            steps[-1]["held_after"] = four.replace("4", "3")
            verify(frames, steps=steps)

    def test_malformed_stack_or_early_acknowledgement_fails(self):
        for key, bad in (("give", frame("container_set_slot", bytes([0, 2, 0, 36, 4, 67, 0, 4, 4, 67, 0, 0]))),
                         ("start_ack", frame("block_changed_ack", b"\3")),
                         ("break_ack", frame("block_changed_ack", b"\3"))):
            with self.subTest(key=key), self.assertRaises(ValueError):
                verify(session() | {key: bad})
        frames = session()
        frames["wall"] = frame("block_update", pack_position(0, 239, 2) + b"\0")
        for key in list(frames)[list(frames).index("use"):-1]:
            frames[key] = frames.pop(key)
        with self.assertRaisesRegex(ValueError, "clicked wall"):
            verify(frames)

    def test_pickup_and_no_pickup(self):
        frames = session()
        verify(frames)
        frames["return"] = frames.pop("return")
        verify(frames)
        for key in ("take", "return", "remove"):
            del frames[key]
        verify(frames)

    def test_missing_evidence(self):
        for key in ("challenge", "response", "profile", "login", "held", "inventory", "give", "start", "break",
                    "start_ack", "break_ack", "air", "spawn", "metadata",
                    "use", "placed", "spent", "ack", "take", "return", "remove"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                frames = session()
                del frames[key]
                verify(frames)

    def test_give_entity_cannot_substitute_for_break_drop(self):
        frames = session()
        frames["give_spawn"] = frames["spawn"]
        frames["remove_give"] = frames["remove"]
        for key in list(frames)[list(frames).index("start"):-2]:
            frames[key] = frames.pop(key)
        with self.assertRaisesRegex(ValueError, "Reused smoke entity"):
            verify(frames)

    def test_wrong_attribution(self):
        for key, replacement in [
            ("held", frame("set_held_slot", b"\1")),
            ("give", slot(2, 3)), ("give", slot(2, 4, item=68)),
            ("spent", slot(3, 3, index=37)), ("spent", slot(3, 4)),
            ("spent", slot(2, 3)),
            ("return", slot(4, 4, item=68)), ("return", slot(4, 4, index=37)),
            ("placed", frame("block_update", pack_position(0, 239, 2) + b"\x0a")),
            ("ack", frame("block_changed_ack", b"\2")),
            ("take", frame("take_item_entity", bytes([8, 7, 1]))),
            ("take", frame("take_item_entity", bytes([9, 6, 1]))),
            ("take", frame("take_item_entity", bytes([9, 7, 2]))),
            ("remove", frame("remove_entities", bytes([1, 8]))),
        ]:
            with self.subTest(key=key, replacement=replacement), self.assertRaises(ValueError):
                verify(session() | {key: replacement})

    def test_wrong_hit_or_drop(self):
        for key, offset, value in (("use", 1, 1), ("use", 8, 0x10), ("use", 10, 1), ("use", -2, 1),
                                   ("spawn", 18, 73), ("spawn", 19, 0x40), ("metadata", 5, 68)):
            with self.subTest(key=key, offset=offset), self.assertRaises(ValueError):
                frames = session()
                raw = bytearray.fromhex(frames[key]["hex"])
                raw[offset] = value
                frames[key]["hex"] = raw.hex()
                verify(frames)

    def test_order_and_competing_actions(self):
        for a, b in (("spent", "use"), ("return", "take"), ("remove", "take"), ("ack", "spent")):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                frames = session()
                frames[a], frames[b] = frames[b], frames[a]
                verify(frames)
        for extra in (session()["use"], session()["take"], session()["inventory"],
                      frame("set_carried_item", b"\0\1", "c2s"), frame("set_player_inventory", b"\0\0")):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                verify(session() | {"extra": extra})

    def test_trace_integrity(self):
        with self.assertRaises(ValueError):
            verify(session(), "other")
        for end in ({"encryption": {"authenticated": False}}, {"errors": ["broken"]}, {"frames": 0}):
            with self.assertRaises(ValueError):
                verify(session(), **end)
        for fields in ({"name": "entity_event"}, {"id": 1}, {"dir": "c2s"}, {"hex": "zz"},
                       {"hex": "800109070100", "len": 6}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                frames = session()
                frames["take"].update(fields)
                verify(frames)
