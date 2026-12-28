"""Bind authenticated Probe logins to the profile used by the mock session service."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID

from harness.diff.parity_client_entities import login_identity
from harness.diff.test_rules import login_packet
from harness.joinkit import decoders, wire
from harness.joinkit.client import SB

PROFILE = wire.offline_uuid("Probe")


def frame(direction, state, name, body):
    packet = SB[state, name] if direction == "c2s" else decoders.CLIENTBOUND[state].index(name)
    raw = wire.encode_varint(packet) + body
    return {"type": "frame", "dir": direction, "state": state, "name": name, "id": packet,
            "hex": raw.hex(), "len": len(raw)}


def hello(name="Probe", profile=PROFILE):
    return frame("c2s", "login", "hello", wire.encode_string(name) + profile.bytes)


def finished(name="Probe", profile=PROFILE):
    body = profile.bytes + wire.encode_string(name) + bytes(17) + b"\x02"
    return frame("s2c", "login", "login_finished", body)


def play(online=True):
    body = bytes.fromhex(login_packet()["hex"])[1:]
    return frame("s2c", "play", "login", body[:-2] + bytes([online, 0]))


class LoginIdentityTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "Probe.jsonl"
        self.frames = [hello(), finished(), play()]

    def identity(self, frames, authenticated=True):
        records = [{"type": "header"}, *(dict(f, seq=i) for i, f in enumerate(frames)),
                   {"type": "end", "frames": len(frames), "errors": [],
                    "encryption": {"authenticated": authenticated}}]
        self.path.write_text("\n".join(map(json.dumps, records)))
        return login_identity(self.path)

    def test_authenticated_login(self):
        self.assertEqual(self.identity(self.frames), (PROFILE, 7))
        with self.assertRaises(ValueError):
            self.identity(self.frames, authenticated=False)
        with self.assertRaises(ValueError):
            self.identity([hello(), finished(), play(False)])

    def test_name_and_uuid_must_match_probe_even_if_both_packets_agree(self):
        for change in ({"name": "Other"}, {"profile": UUID(int=1)}):
            for first, second in ((hello(**change), finished()), (hello(), finished(**change)),
                                  (hello(**change), finished(**change))):
                with self.subTest(first=first, second=second), self.assertRaises(ValueError):
                    self.identity([first, second, play()])

    def test_missing_duplicate_or_out_of_order(self):
        for i, packet in enumerate(self.frames):
            for replacement in ([], [packet, packet]):
                with self.subTest(index=i, copies=len(replacement)), self.assertRaises(ValueError):
                    self.identity(self.frames[:i] + replacement + self.frames[i + 1:])
        for frames in ([finished(), hello(), play()], [hello(), play(), finished()]):
            with self.subTest(frames=frames), self.assertRaises(ValueError):
                self.identity(frames)

    def test_packet_identity_and_trailing_bytes(self):
        for i, packet in enumerate(self.frames):
            for change in ({"dir": "s2c" if i == 0 else "c2s"}, {"id": packet["id"] + 1},
                           {"hex": packet["hex"] + "00", "len": packet["len"] + 1}):
                with self.subTest(index=i, change=change), self.assertRaises((ValueError, wire.DecodeError)):
                    self.identity(self.frames[:i] + [packet | change] + self.frames[i + 1:])
        with self.assertRaises(ValueError):
            self.identity([hello() | {"name": "key"}, *self.frames])
