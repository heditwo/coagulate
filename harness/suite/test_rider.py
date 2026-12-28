import json
import struct
import unittest
from unittest.mock import Mock, mock_open, patch

from harness.joinkit import decoders, wire
from . import rider


def packet(step, name, data):
    ident = decoders.CLIENTBOUND["play"].index(name)
    return step, {"name": name, "id": ident, "hex": (wire.encode_varint(ident) + data).hex()}


class RiderEvidence(unittest.TestCase):
    def setUp(self):
        self.records = [{"kind": "rcon", "input": rider.RIDE, "output": "Alice started riding Pig"}]
        self.records.extend({"kind": "rcon", "input": command, "output": reply}
                            for command, reply, _ in rider.effect_commands(False))
        for effect in ("", ',active_effects:[{id:"minecraft:speed",duration:85,show_icon:1b}]',
                       ',active_effects:[{id:"minecraft:speed",duration:85,amplifier:1b,show_icon:0b,show_particles:0b}]', ""):
            self.records.append({"kind": "rcon", "input": rider.PIG_QUERY,
                                 "output": 'Pig has the following entity data: {UUID:[I;40,50,60,70],Tags:["mount"]'
                                           + effect + "}"})
        self.records.extend({"kind": "rcon", "input": "data get entity Bob Pos",
                             "output": "Bob has the following entity data: [7.5d, 65.0d, 7.5d]"} for _ in range(4))
        self.records.extend({"kind": "rcon", "input": rider.RIDING, "output": "Test passed. Count: 1"}
                            for _ in range(4))
        dimension = wire.encode_string("minecraft:overworld")
        login = b"\x00\x01" + dimension + bytes(7) + dimension + bytes(8)
        self.login = packet(0, "login", struct.pack(">i", 1) + login)
        self.bob = packet(0, "login", struct.pack(">i", 2) + login)
        self.alice = packet(0, "add_entity", b"\x01" + wire.offline_uuid("Alice").bytes + bytes(30))
        self.pig = packet(0, "add_entity", b"\x03" + rider.MOUNT + b"\x67" + struct.pack(">ddd", 5.5, 65, 5.5) + bytes(5))
        self.mount = packet(0, "set_passengers", b"\x03\x01\x01")
        self.effects = [packet(1, "update_mob_effect", bytes.fromhex("0300006406")),
                        packet(2, "update_mob_effect", bytes.fromhex("0300016400")),
                        packet(3, "remove_mob_effect", bytes.fromhex("0300"))]

    def check(self, frames, player="Alice", **options):
        with patch.object(rider, "step_frames", return_value=frames), \
                patch.object(rider, "registry_entries", return_value={
                    "minecraft:pig": {"protocol_id": 103}, "minecraft:player": {"protocol_id": 0},
                    "minecraft:speed": {"protocol_id": 0}}):
            return rider.rider_failure(None, self.records, player, 0, **options)

    def test_pig_identity_and_live_speed_flags(self):
        self.assertTrue(rider.valid_effect_reads(self.records))
        for index, old, new in ((4, "40,50", "40,51"), (5, "85", "0"), (5, "speed", "slowness"),
                                (6, "show_icon:0b", "show_icon:1b"), (6, "amplifier:1b", "amplifier:1")):
            record = self.records[index]
            with patch.dict(record, output=record["output"].replace(old, new)):
                self.assertFalse(rider.valid_effect_reads(self.records))
        self.records[7] = self.records[6]
        self.assertFalse(rider.valid_effect_reads(self.records))

    def test_only_the_rider_gets_the_effects(self):
        observer = [self.bob, self.alice, self.pig, self.mount]
        self.assertIsNone(self.check(observer, "Bob"))
        self.assertIsNotNone(self.check(observer + self.effects, "Bob"))
        self.assertIsNotNone(self.check(observer[:-1], "Bob"))
        frames = [self.login, self.pig, self.mount, self.mount] + self.effects
        self.assertIsNone(self.check(frames))
        for i in (0, 1, 4, 5, 6):
            self.assertIsNotNone(self.check(frames[:i] + frames[i + 1:]))
        self.assertIsNotNone(self.check(frames + self.effects[-1:]))
        for entity in (1, 3):
            removed = packet(1, "remove_entities", bytes([1, entity]))
            self.assertIsNotNone(self.check(frames[:4] + [removed] + self.effects))
        self.records[-1]["output"] = "Test failed"
        self.assertIsNotNone(self.check(frames))

    def test_flat_spawn_and_raised_pad_are_distinct(self):
        flat = packet(0, "add_entity", b"\x03" + rider.MOUNT + b"\x67" + struct.pack(">ddd", 5.5, -59, 5.5) + bytes(5))
        frames = [self.login, flat, self.mount] + self.effects
        self.assertIsNotNone(self.check(frames, spawn_y=-59.0))
        for row in self.records[8:12]:
            row["output"] = "Bob has the following entity data: [0.5d, -59.0d, 0.5d]"
        self.assertIsNone(self.check(frames, spawn_y=-59.0))
        self.assertIsNotNone(self.check(frames))
        frames[1] = self.pig
        self.assertIsNotNone(self.check(frames, spawn_y=-59.0))

    def test_infinite_effects_require_negative_one_in_both_nbt_and_packets(self):
        for row in self.records[1:3]:
            row["input"] = row["input"].replace(" speed 5 ", " speed infinite ")
        for row in self.records[5:7]:
            row["output"] = row["output"].replace("duration:85", "duration:-1")
        frames = [self.login, self.pig, self.mount]
        updates = [packet(1, "update_mob_effect", bytes.fromhex("030000ffffffff0f06")),
                   packet(2, "update_mob_effect", bytes.fromhex("030001ffffffff0f00")), self.effects[2]]
        self.assertIsNone(self.check(frames + updates, infinite=True))
        self.assertIsNotNone(self.check(frames + self.effects, infinite=True))
        self.assertFalse(rider.valid_effect_reads(self.records))
        self.records[5]["output"] = self.records[5]["output"].replace("duration:-1", "duration:85")
        self.assertIsNotNone(self.check(frames + updates, infinite=True))

    def test_login_and_spawns_must_be_complete_for_both_players(self):
        for player, frames in (("Alice", [self.login, self.pig, self.mount] + self.effects),
                               ("Bob", [self.bob, self.alice, self.pig, self.mount])):
            self.assertIsNone(self.check(frames, player))
            for _, frame in frames:
                if frame["name"] not in ("login", "add_entity"):
                    continue
                raw = bytes.fromhex(frame["hex"])
                prefix = 5 if frame["name"] == "login" else len(raw) - 5
                for bad in (raw[:prefix], raw[:-1], raw + b"\x00"):
                    with patch.dict(frame, hex=bad.hex(), len=len(bad)):
                        self.assertIsNotNone(self.check(frames, player))

    def test_renaming_an_observer_effect_cannot_hide_it_from_the_filter(self):
        _, update = self.effects[0]
        disguised = dict(update, type="frame", dir="s2c", state="play", name="system_chat")
        contents = "\n".join(map(json.dumps, [{"type": "header"}, disguised, {"type": "end"}]))
        path = Mock(open=mock_open(read_data=contents))
        with self.assertRaisesRegex(ValueError, "Wrong clientbound packet identity"):
            list(rider.step_frames(path, [], "s2c", rider.PACKETS, verify_clientbound=True))

    def test_wrong_mount_actor_step_flags_or_duration_fails(self):
        start = [self.login, self.pig, self.mount]
        for data in ("0300026406", "0300006306", "030000640e", "030000640600", "0400006406", "0301006406", "03"):
            with self.subTest(data=data):
                update = packet(1, "update_mob_effect", bytes.fromhex(data))
                self.assertIsNotNone(self.check(start + [update] + self.effects[1:]))
        self.assertIsNotNone(self.check(start + [(2, self.effects[0][1])] + self.effects[1:]))
        other = packet(0, "set_passengers", b"\x03\x01\x02")
        self.assertIsNotNone(self.check(start[:2] + [other] + self.effects))
