#!/usr/bin/env python3
"""Self-tests of the differential harness. Run: python3 -m harness.diff.test_rules

For every normalisation rule there are two trace pairs: one that differs only in a field that the
rule ignores (the comparison must find no difference) and one that differs in a field that the rule
keeps (the comparison must find a difference). Negative controls check that the comparison also
fails for a stale block, a missing chunk, a wrong expectation and an unknown difference.
The traces are synthetic, so the tests need no lab and no vanilla files.
"""

import gzip
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import uuid as uuidlib
import zlib

from harness.diff import canon
from harness.diff import compare_runs
from harness.diff import worlddiff
from harness.joinkit.wire import encode_string, encode_varint, offline_uuid

PLAYERS = ["Alice", "Bob"]


# Packet builders -------------------------------------------------------------------------------

def frame(state: str, direction: str, name: str, body: bytes = b"") -> dict:
    return {"type": "frame", "state": state, "dir": direction, "name": name, "t": 0.0,
            "hex": (b"\x00" + body).hex()}


def number(records: list) -> list:
    for seq, record in enumerate(records):
        record["seq"] = seq
    return [{"type": "header", "started": "2026-01-01T00:00:00+00:00"}] + records


def registry(name: str, entries: list) -> dict:
    body = encode_string(name) + encode_varint(len(entries))
    for entry in entries:
        body += encode_string(entry) + b"\x00"
    return frame("configuration", "s2c", "registry_data", body)


def login_packet(entity_id: int = 7) -> dict:
    body = struct.pack(">i?", entity_id, False) + encode_varint(1) + encode_string("minecraft:overworld")
    body += encode_varint(20) + encode_varint(4) + encode_varint(4) + b"\x00\x01\x00"
    body += encode_varint(0) + encode_string("minecraft:overworld") + encode_varint(0) + encode_varint(0)
    body += b"\x01\x00" + encode_varint(0) + encode_varint(-63) + b"\x00\x00"
    return frame("play", "s2c", "login", body)


def session(entity_id: int = 7) -> list:
    return [
        registry("minecraft:dimension_type", ["minecraft:overworld"]),
        registry("minecraft:worldgen/biome", ["minecraft:plains"]),
        registry("minecraft:world_clock", ["minecraft:overworld", "minecraft:the_end"]),
        login_packet(entity_id),
    ]


def login_finished(name: str, session_id: bytes) -> dict:
    body = offline_uuid(name).bytes + encode_string(name) + encode_varint(0) + session_id + b"\x02"
    return frame("login", "s2c", "login_finished", body)


def keep_alive(direction: str, value: int, state: str = "play") -> dict:
    return frame(state, direction, "keep_alive", struct.pack(">q", value))


def ping(value: int) -> dict:
    return frame("play", "s2c", "ping", struct.pack(">i", value))


def pong(value: int) -> dict:
    return frame("play", "c2s", "pong", struct.pack(">i", value))


def player_position(teleport: int, x: float) -> dict:
    body = encode_varint(teleport) + struct.pack(">dddddd", x, -59.0, 0.5, 0, 0, 0) + struct.pack(">ffi", 0, 0, 0)
    return frame("play", "s2c", "player_position", body)


def accept_teleport(teleport: int, x: float) -> dict:
    return frame("play", "c2s", "accept_teleportation", encode_varint(teleport) + struct.pack(">dddff", x, -59.0, 0.5, 0, 0))


def add_entity(entity_id: int, kind: int, entity_uuid: uuidlib.UUID) -> dict:
    body = encode_varint(entity_id) + entity_uuid.bytes + encode_varint(kind) + struct.pack(">ddd", 1.0, -59.0, 2.0)
    body += b"\x00" + b"\x00\x00\x00" + encode_varint(0)
    return frame("play", "s2c", "add_entity", body)


def rotate_head(entity_id: int, angle: int) -> dict:
    return frame("play", "s2c", "rotate_head", encode_varint(entity_id) + struct.pack(">b", angle))


def player_info(player_uuid: uuidlib.UUID, game_mode: int, latency: int) -> dict:
    body = bytes([0x04 | 0x10]) + encode_varint(1) + player_uuid.bytes + encode_varint(game_mode) + encode_varint(latency)
    return frame("play", "s2c", "player_info_update", body)


def set_time(game_time: int, ticks: int, rate: float) -> dict:
    body = struct.pack(">q", game_time) + encode_varint(1) + encode_varint(0) + encode_varint(ticks)
    body += struct.pack(">ff", 0.0, rate)
    return frame("play", "s2c", "set_time", body)


def center(x: int, z: int) -> dict:
    return frame("play", "s2c", "set_chunk_cache_center", encode_varint(x) + encode_varint(z))


def chunk(x: int, z: int, block: int = 0, heightmaps: list | None = None, palette_first: int | None = None) -> dict:
    """A chunk whose section 0 is filled with block (0 = air). palette_first writes section 0 with a
    4-bit palette [palette_first, block] instead of a single value: the same blocks, other bytes."""
    sections = b""
    for index in range(24):
        state = block if index == 0 else 0
        sections += struct.pack(">hh", 4096 if state else 0, 0)
        if index == 0 and palette_first is not None:
            sections += b"\x04" + encode_varint(2) + encode_varint(palette_first) + encode_varint(block)
            sections += (0x1111111111111111).to_bytes(8, "big") * 256
        else:
            sections += b"\x00" + encode_varint(state)
        sections += b"\x00" + encode_varint(0)
    maps = b""
    for kind, value in heightmaps or []:
        maps += encode_varint(kind) + encode_varint(37) + struct.pack(">q", value) * 37
    body = struct.pack(">ii", x, z) + encode_varint(len(heightmaps or [])) + maps
    body += encode_varint(len(sections)) + sections + encode_varint(0)
    body += encode_varint(0) * 4 + encode_varint(0) + encode_varint(0)
    return frame("play", "s2c", "level_chunk_with_light", body)


def batch_start() -> dict:
    return frame("play", "s2c", "chunk_batch_start")


def batch_end(count: int) -> dict:
    return frame("play", "s2c", "chunk_batch_finished", encode_varint(count))


def block_update(x: int, y: int, z: int, state: int) -> dict:
    packed = ((x & 0x3FFFFFF) << 38) | ((z & 0x3FFFFFF) << 12) | (y & 0xFFF)
    return frame("play", "s2c", "block_update", struct.pack(">Q", packed) + encode_varint(state))


def section_update(changes: list) -> dict:
    body = struct.pack(">q", 0) + encode_varint(len(changes))
    for (x, y, z), state in changes:
        body += encode_varint((state << 12) | (x << 8) | (z << 4) | y)
    return frame("play", "s2c", "section_blocks_update", body)


def login_dims(order: list) -> dict:
    record = login_packet()
    body = bytes.fromhex(record["hex"])[1:]
    old = encode_varint(1) + encode_string("minecraft:overworld")
    new = encode_varint(len(order)) + b"".join(encode_string(d) for d in order)
    index = body.index(old)
    return frame("play", "s2c", "login", body[:index] + new + body[index + len(old):])


def advancements(date: int | None) -> dict:
    body = b"\x00" + encode_varint(0) + encode_varint(0) + encode_varint(1) + encode_string("minecraft:recipes/root")
    body += encode_varint(1) + encode_string("has_the_recipe")
    body += (b"\x01" + struct.pack(">q", date)) if date is not None else b"\x00"
    return frame("play", "s2c", "update_advancements", body + b"\x01")


def sound(seed: int, pitch: float, volume: float = 0.15, name: str = "minecraft:entity.item.pickup") -> dict:
    holder = encode_varint(0) + encode_string(name) + b"\x00"
    body = holder + encode_varint(7) + struct.pack(">iiiffq", 28, -472, 4, volume, pitch, seed)
    return frame("play", "s2c", "sound", body)


def attributes(entity_id: int, items: list) -> dict:
    body = encode_varint(entity_id) + encode_varint(len(items))
    for attribute, base in items:
        body += encode_varint(attribute) + struct.pack(">d", base) + encode_varint(0)
    return frame("play", "s2c", "update_attributes", body)


def advancement_list(ids: list) -> dict:
    body = b"\x00" + encode_varint(len(ids))
    for name in ids:
        body += encode_string(name) + b"\x00" + b"\x00" + encode_varint(0) + b"\x00" + struct.pack(">ff", 0, 0)
    return frame("play", "s2c", "update_advancements", body + encode_varint(0) + encode_varint(0) + b"\x00")


def item_drop(x: float, velocity: bytes, kind: int = 74) -> dict:
    body = encode_varint(30) + uuidlib.UUID(int=9).bytes + encode_varint(kind) + struct.pack(">ddd", x, -59.3, 2.7)
    body += velocity + b"\x00\x00\x00" + encode_varint(0)
    return frame("play", "s2c", "add_entity", body)


def set_held(slot: int) -> dict:
    return frame("play", "s2c", "set_held_slot", encode_varint(slot))


def difficulty(value: int) -> dict:
    return frame("play", "s2c", "change_difficulty", bytes([value, 0]))


def tags(order: list, ids: dict) -> dict:
    body = encode_varint(1) + encode_string("minecraft:block") + encode_varint(len(order))
    for name in order:
        body += encode_string(name) + encode_varint(len(ids[name])) + b"".join(encode_varint(i) for i in ids[name])
    return frame("configuration", "s2c", "update_tags", body)


def recipes(order: list, sets: dict) -> dict:
    body = encode_varint(len(order))
    for name in order:
        body += encode_string(name) + encode_varint(len(sets[name])) + b"".join(encode_varint(i) for i in sets[name])
    body += encode_varint(0)
    return frame("play", "s2c", "update_recipes", body)


# Helpers ---------------------------------------------------------------------------------------

def trace_diffs(a: list, b: list) -> list:
    ca = canon.canonicalize(number(a), PLAYERS)
    cb = canon.canonicalize(number(b), PLAYERS)
    return compare_runs.compare_traces("selftest", "Alice", ca, cb, [])


def step_diffs(outputs_a: list, outputs_b: list) -> list:
    def result(outputs):
        return {"steps": [{"kind": "rcon", "input": command, "output": output} for command, output in outputs], "bots": {}}
    return compare_runs.compare_steps("selftest", {"java-ref": result(outputs_a), "coagulate": result(outputs_b)})


class RuleTest(unittest.TestCase):
    """One test per rule: assertSame for the ignored-field pair, assertDiffer for the kept-field pair."""

    def same(self, diffs):
        self.assertEqual(diffs, [], json.dumps(diffs, default=str)[:800])

    def differ(self, diffs):
        self.assertNotEqual(diffs, [])

    def test_rule_list_is_covered(self):
        tested = {name[len("test_"):] for cls in (RuleTest, WorldRuleTest) for name in dir(cls) if name.startswith("test_")}
        self.assertEqual(set(canon.RULES) - tested, set())

    def test_removed_rules_compare_strictly(self):
        """Rules removed because vanilla repeats these fields (prove_rules.py): they are compared exactly."""
        base = session()
        u = uuidlib.UUID(int=5)
        self.differ(trace_diffs(base + [player_position(1, 0.5), accept_teleport(1, 0.5)],
                                base + [player_position(77, 0.5), accept_teleport(77, 0.5)]))
        self.differ(trace_diffs(session(7) + [add_entity(10, 68, u)], session(3) + [add_entity(42, 68, u)]))
        self.differ(trace_diffs(base + [ping(1), pong(1)], base + [ping(500), pong(500)]))
        self.differ(trace_diffs(base + [center(0, 0), chunk(0, 0, block=1)], base + [center(0, 0), chunk(0, 0, block=1, palette_first=5)]))
        alice = offline_uuid("Alice")
        self.differ(trace_diffs(base + [player_info(alice, 0, 3)], base + [player_info(alice, 0, 250)]))
        self.differ(step_diffs([("forceload query", "2 force loaded chunks were found in minecraft:overworld at: [0, 0], [1, 0]")],
                               [("forceload query", "2 force loaded chunks were found in minecraft:overworld at: [1, 0], [0, 0]")]))
        self.differ(step_diffs([("data get block 1 -60 0", "x has the following block data: {a: 1, b: 2}")],
                               [("data get block 1 -60 0", "x has the following block data: {b: 2, a: 1}")]))

    def test_step_order(self):
        base = session()
        self.same(trace_diffs(base + [set_held(1), difficulty(2)], base + [set_held(1), difficulty(2)]))
        self.same(trace_diffs(base + [set_held(1), difficulty(2), set_held(1)], base + [set_held(1), set_held(1), difficulty(2)]))
        self.differ(trace_diffs(base + [set_held(1), difficulty(2)], base + [difficulty(2), set_held(1)]))

    def test_keep_alive_id(self):
        base = session()
        self.same(trace_diffs(base + [keep_alive("s2c", 11), keep_alive("c2s", 11)],
                              base + [keep_alive("s2c", 99), keep_alive("c2s", 99)]))
        self.differ(trace_diffs(base + [keep_alive("s2c", 11), keep_alive("c2s", 11)],
                                base + [keep_alive("s2c", 99), keep_alive("c2s", 98)]))

    def test_uuid(self):
        base = session()
        self.same(trace_diffs(base + [add_entity(10, 68, uuidlib.uuid4())], base + [add_entity(10, 68, uuidlib.uuid4())]))
        self.differ(trace_diffs(base + [player_info(offline_uuid("Alice"), 0, 0)],
                                base + [player_info(offline_uuid("Bob"), 0, 0)]))

    def test_session_id(self):
        self.same(trace_diffs([login_finished("Alice", bytes(16))], [login_finished("Alice", b"\x01" * 16)]))
        self.differ(trace_diffs([login_finished("Alice", bytes(16))], [login_finished("Bob", bytes(16))]))

    def test_timestamps(self):
        base = session()
        self.same(trace_diffs(base + [set_time(100, 100, 1.0)], base + [set_time(5000, 5000, 1.0), set_time(5020, 5020, 1.0)]))
        self.differ(trace_diffs(base + [set_time(100, 100, 1.0)], base + [set_time(100, 100, 0.0)]))

    def test_unordered_login_dimensions(self):
        reg = session()[:3]
        self.same(trace_diffs(reg + [login_dims(["minecraft:overworld", "minecraft:the_end"])],
                              reg + [login_dims(["minecraft:the_end", "minecraft:overworld"])]))
        self.differ(trace_diffs(reg + [login_dims(["minecraft:overworld", "minecraft:the_end"])],
                                reg + [login_dims(["minecraft:overworld", "minecraft:the_nether"])]))

    def test_periodic_set_time_ignores_windows(self):
        base = session()
        a = number(base + [set_time(1, 1, 1.0)])
        b = number(base + [set_time(1, 1, 1.0)])
        a[-1]["t"], b[-1]["t"] = 0.1, 5.0
        ca = canon.canonicalize(a, PLAYERS, [0.0, 1767225600.0 + 1.0])
        cb = canon.canonicalize(b, PLAYERS, [0.0, 1767225600.0 + 1.0])
        self.assertEqual(compare_runs.compare_traces("selftest", "Alice", ca, cb, []), [])

    def test_chunk_order(self):
        base = session() + [center(0, 0)]
        self.same(trace_diffs(base + [chunk(0, 0), chunk(1, 0), chunk(0, 1)], base + [chunk(0, 0), chunk(0, 1), chunk(1, 0)]))
        self.same(trace_diffs(base + [chunk(0, 0), chunk(2, 2)], base + [chunk(2, 2), chunk(0, 0)]))
        self.differ(trace_diffs(base + [chunk(0, 0), chunk(1, 0)], base + [chunk(0, 0), chunk(2, 0)]))
        self.differ(trace_diffs(base + [chunk(0, 0, block=1)], base + [chunk(0, 0, block=2)]))

    def test_unordered_heightmaps(self):
        base = session() + [center(0, 0)]
        self.same(trace_diffs(base + [chunk(0, 0, heightmaps=[(1, 7), (4, 8)])], base + [chunk(0, 0, heightmaps=[(4, 8), (1, 7)])]))
        self.differ(trace_diffs(base + [chunk(0, 0, heightmaps=[(1, 7), (4, 8)])], base + [chunk(0, 0, heightmaps=[(1, 7), (4, 9)])]))

    def test_chunk_batching(self):
        base = session() + [center(0, 0)]
        self.same(trace_diffs(base + [batch_start(), chunk(0, 0), chunk(1, 0), batch_end(2)],
                              base + [batch_start(), chunk(0, 0), batch_end(1), batch_start(), chunk(1, 0), batch_end(1)]))
        self.differ(trace_diffs(base + [batch_start(), chunk(0, 0), chunk(1, 0), batch_end(2)],
                                base + [batch_start(), chunk(0, 0), batch_end(1)]))

    def test_unordered_tags(self):
        ids = {"minecraft:a": [3, 1, 2], "minecraft:b": [5]}
        shuffled = {"minecraft:a": [1, 2, 3], "minecraft:b": [5]}
        changed = {"minecraft:a": [1, 2, 4], "minecraft:b": [5]}
        reg = [registry("minecraft:dimension_type", ["minecraft:overworld"])]
        self.same(trace_diffs(reg + [tags(["minecraft:a", "minecraft:b"], ids)], reg + [tags(["minecraft:b", "minecraft:a"], shuffled)]))
        self.differ(trace_diffs(reg + [tags(["minecraft:a", "minecraft:b"], ids)], reg + [tags(["minecraft:a", "minecraft:b"], changed)]))

    def test_unordered_recipes(self):
        sets = {"minecraft:furnace_input": [9, 4], "minecraft:smoker_input": [2]}
        base = session()
        self.same(trace_diffs(base + [recipes(["minecraft:furnace_input", "minecraft:smoker_input"], sets)],
                              base + [recipes(["minecraft:smoker_input", "minecraft:furnace_input"],
                                              {"minecraft:furnace_input": [4, 9], "minecraft:smoker_input": [2]})]))
        self.differ(trace_diffs(base + [recipes(["minecraft:furnace_input"], {"minecraft:furnace_input": [9, 4]})],
                                base + [recipes(["minecraft:furnace_input"], {"minecraft:furnace_input": [9, 5]})]))

    def test_advancement_time(self):
        base = session()
        self.same(trace_diffs(base + [advancements(1798321300621)], base + [advancements(1798325555555)]))
        self.differ(trace_diffs(base + [advancements(1798321300621)], base + [advancements(None)]))

    def test_sound_seed(self):
        base = session()
        fixed = "minecraft:block.stone.place"
        self.same(trace_diffs(base + [sound(1, 0.8, name=fixed)], base + [sound(-98765, 0.8, name=fixed)]))
        self.differ(trace_diffs(base + [sound(1, 0.8, name=fixed)], base + [sound(1, 0.8, volume=0.5, name=fixed)]))

    def test_sound_pitch(self):
        """Only sounds proven random in vanilla lose the pitch; a fixed pitch that changes is a difference
        (for example the explicit pitch 1 of the playsound in coverage-world-fx.json)."""
        base = session()
        self.same(trace_diffs(base + [sound(1, 1.0)], base + [sound(1, 0.8)]))
        fixed = "minecraft:block.stone.place"
        self.differ(trace_diffs(base + [sound(1, 0.8, name=fixed)], base + [sound(1, 1.0, name=fixed)]))
        playsound = "minecraft:entity.experience_orb.pickup"
        self.differ(trace_diffs(base + [sound(1, 1.0, name=playsound)], base + [sound(1, 0.5, name=playsound)]))

    def test_sound_pitch_from_playsound(self):
        """A pitch that a playsound command sets is kept, also for a sound in RANDOM_PITCH_SOUNDS."""
        base = number(session() + [sound(1, 1.0)])
        other = number(session() + [sound(1, 0.5)])
        command = ["playsound minecraft:entity.item.pickup master Alice 0 -59 0 1 1"]
        pitched = [canon.canonicalize(r, PLAYERS, [0.0], command).events[-1].payload for r in (base, other)]
        self.assertNotEqual(pitched[0], pitched[1])
        self.assertIn("pitch", pitched[0])
        plain = [canon.canonicalize(r, PLAYERS, [0.0], [None]).events[-1].payload for r in (base, other)]
        self.assertEqual(plain[0], plain[1])
        self.assertEqual(canon.command_sounds(["execute as Alice run playsound block.note_block.harp master @s"]),
                         {0: {"minecraft:block.note_block.harp"}})

    def test_random_pitch_proof(self):
        """prove_rules.random_pitch_sounds: matched occurrences only. Count-only evidence ([1.0] against
        [1.0, 1.0]), negative controls, capture-only scenarios and playsound pitches prove nothing."""
        from harness.diff import prove_rules
        pickup, stone = "minecraft:entity.item.pickup", "minecraft:block.stone.place"

        def run(root: str, name: str, lanes: tuple, definition: dict | None = None, command=None) -> None:
            folder = os.path.join(root, name)
            os.makedirs(folder)
            with open(os.path.join(folder, "scenario.json"), "w") as handle:
                json.dump(definition or {}, handle)
            for lane, pitches in zip(("java-ref", "coagulate"), lanes):
                os.makedirs(os.path.join(folder, lane, "traces"))
                step = {"kind": "rcon" if command else "join", "input": command or "Alice", "start": 0.0}
                with open(os.path.join(folder, lane, "result.json"), "w") as handle:
                    json.dump({"steps": [step], "bots": {"Alice": {}}}, handle)
                records = number(session() + [sound(seed, pitch, name=sound_name) for seed, (sound_name, pitch)
                                              in enumerate(pitches)])
                with open(os.path.join(folder, lane, "traces", "Alice.jsonl"), "w") as handle:
                    handle.writelines(json.dumps(r) + "\n" for r in records)

        with tempfile.TemporaryDirectory() as root:
            run(root, "count-only", ([(stone, 1.0)], [(stone, 1.0), (stone, 1.0)]))
            run(root, "control", ([(stone, 1.0)], [(stone, 0.8)]), {"negative_control": True})
            run(root, "capture", ([(stone, 1.0)], [(stone, 0.8)]), {"capture_only": True})
            run(root, "playsound", ([(stone, 1.0)], [(stone, 0.8)]),
                command="playsound minecraft:block.stone.place master Alice 0 -59 0 1 1")
            self.assertEqual(prove_rules.random_pitch_sounds([root]), set())
            run(root, "random", ([(pickup, 1.2), (stone, 1.0)], [(pickup, 0.9), (stone, 1.0)]))
            self.assertEqual(prove_rules.random_pitch_sounds([root]), {pickup})
            os.rename(os.path.join(root, "random", "coagulate"), os.path.join(root, "random", "old-lane-name"))
            missing = []
            prove_rules.random_pitch_sounds([root], missing)
            self.assertEqual([os.path.relpath(m, root) for m in missing], ["random/coagulate/result.json"])

    def test_login_key(self):
        def key(salt: bytes, public: bytes, server: str = "server", auth: bool = True) -> dict:
            body = salt + encode_string(server) + encode_varint(len(public)) + public + (b"\x01" if auth else b"\x00")
            return frame("login", "s2c", "key", body)
        spki = bytes.fromhex("302a300506032b656e032100")
        self.same(trace_diffs([key(bytes(8), spki + bytes(32))], [key(bytes(8), spki + b"\x09" * 32)]))
        self.same(trace_diffs([key(bytes(8), spki + bytes(32))], [key(b"\x07" * 8, spki + bytes(32))]))
        self.differ(trace_diffs([key(bytes(8), spki + bytes(32))], [key(bytes(8), spki + bytes(32), auth=False)]))
        self.differ(trace_diffs([key(bytes(8), spki + bytes(32))], [key(bytes(8), spki + bytes(32), server="other")]))

    def test_client_key(self):
        self.same(trace_diffs([frame("login", "c2s", "key", bytes(48))], [frame("login", "c2s", "key", b"\x05" * 48)]))
        self.differ(trace_diffs([frame("login", "c2s", "key", bytes(48))], [frame("login", "c2s", "key", bytes(40))]))

    def test_chat_session(self):
        def update(seed: int, key_length: int = 294) -> dict:
            body = bytes([seed]) * 24 + encode_varint(key_length) + bytes([seed]) * key_length + encode_varint(256) \
                + bytes([seed]) * 256
            return frame("play", "c2s", "chat_session_update", body)
        base = session()
        self.same(trace_diffs(base + [update(1)], base + [update(2)]))
        self.differ(trace_diffs(base + [update(1)], base + [update(1, key_length=162)]))

    def test_unordered_attributes(self):
        base = session()
        self.same(trace_diffs(base + [attributes(7, [(8, 4.5), (13, 3.0)])], base + [attributes(7, [(13, 3.0), (8, 4.5)])]))
        self.differ(trace_diffs(base + [attributes(7, [(8, 4.5), (13, 3.0)])], base + [attributes(7, [(8, 4.5), (13, 3.5)])]))

    def test_unordered_advancements(self):
        base = session()
        self.same(trace_diffs(base + [advancement_list(["minecraft:a", "minecraft:b"])],
                              base + [advancement_list(["minecraft:b", "minecraft:a"])]))
        self.differ(trace_diffs(base + [advancement_list(["minecraft:a", "minecraft:b"])],
                                base + [advancement_list(["minecraft:a", "minecraft:c"])]))

    def test_entity_spawn_jitter(self):
        base = session()
        fast = b"\x93\x40\x03\x71\x27\xc8"
        slow = b"\x93\x40\x04\xcf\x5b\x84"
        self.same(trace_diffs(base + [item_drop(2.31, fast)], base + [item_drop(2.77, slow)]))
        self.differ(trace_diffs(base + [item_drop(2.31, fast)], base + [item_drop(3.31, fast)]))
        self.differ(trace_diffs(base + [item_drop(2.31, fast, kind=68)], base + [item_drop(2.31, slow, kind=68)]))

    def test_item_entity_motion(self):
        base = session()
        drop = item_drop(2.3, b"\x00")
        motion_a = frame("play", "s2c", "set_entity_motion", encode_varint(30) + b"\x93\x40\x03\x71\x27\xc8")
        motion_b = frame("play", "s2c", "set_entity_motion", encode_varint(30) + b"\x93\x40\x04\xcf\x5b\x84")
        self.same(trace_diffs(base + [drop, motion_a, motion_a], base + [drop, motion_b]))
        mob = item_drop(2.3, b"\x00", kind=68)
        self.differ(trace_diffs(base + [mob, motion_a], base + [mob, motion_b]))

    def test_rcon_timing(self):
        a = "The game is frozenTarget tick rate: 20.0 per second.\nAverage time per tick: 1.7ms (Target: 50.0ms)Percentiles: P50: 0.0ms"
        b = "The game is frozenTarget tick rate: 20.0 per second.\nAverage time per tick: 0.3ms (Target: 50.0ms)Percentiles: P50: 0.3ms"
        c = "The game is running normallyTarget tick rate: 20.0 per second.\nAverage time per tick: 0.3ms (Target: 50.0ms)Percentiles: P50: 0.3ms"
        self.same(step_diffs([("tick query", a)], [("tick query", b)]))
        self.differ(step_diffs([("tick query", a)], [("tick query", c)]))

    def test_game_time_base(self):
        q = "time query gametime"
        self.same(step_diffs([(q, "The game time is 40 tick(s)"), (q, "The game time is 50 tick(s)")],
                             [(q, "The game time is 900 tick(s)"), (q, "The game time is 910 tick(s)")]))
        self.differ(step_diffs([(q, "The game time is 40 tick(s)"), (q, "The game time is 50 tick(s)")],
                               [(q, "The game time is 900 tick(s)"), (q, "The game time is 911 tick(s)")]))


# World files -----------------------------------------------------------------------------------

def nbt_payload(value) -> tuple[int, bytes]:
    if isinstance(value, bool):
        return 1, struct.pack(">b", value)
    if isinstance(value, int):
        return 3, struct.pack(">i", value)
    if isinstance(value, float):
        return 6, struct.pack(">d", value)
    if isinstance(value, str):
        raw = value.encode()
        return 8, struct.pack(">H", len(raw)) + raw
    if isinstance(value, tuple) and value[0] == "longs":
        return 12, struct.pack(">i", len(value[1])) + b"".join(struct.pack(">q", v) for v in value[1])
    if isinstance(value, list):
        if not value:
            return 9, b"\x00" + struct.pack(">i", 0)
        kinds = [nbt_payload(v) for v in value]
        if len({k for k, _ in kinds}) > 1:
            kinds = [nbt_payload(v if isinstance(v, dict) else {"": v}) for v in value]
        return 9, bytes([kinds[0][0]]) + struct.pack(">i", len(value)) + b"".join(p for _, p in kinds)
    if isinstance(value, dict):
        out = b""
        for key, inner in value.items():
            kind, payload = nbt_payload(inner)
            raw = key.encode()
            out += bytes([kind]) + struct.pack(">H", len(raw)) + raw + payload
        return 10, out + b"\x00"
    raise TypeError(type(value))


def named_nbt(value: dict) -> bytes:
    return b"\x0a\x00\x00" + nbt_payload(value)[1]


def section(y: int, palette: list, indices: list | None) -> dict:
    states = {"palette": palette}
    if indices is not None:
        per_long, longs = 16, []
        for start in range(0, 4096, per_long):
            value = 0
            for i, index in enumerate(indices[start:start + per_long]):
                value |= index << (4 * i)
            longs.append(value - (1 << 64) if value >= 1 << 63 else value)
        states["data"] = ("longs", longs)
    return {"Y": y, "block_states": states, "biomes": {"palette": ["minecraft:plains"]}}


def chunk_nbt(x: int, z: int, sections: list, status: str = "minecraft:full", last_update: int = 0) -> dict:
    return {"DataVersion": 5141, "xPos": x, "zPos": z, "yPos": -4, "status": status, "LastUpdate": last_update,
            "InhabitedTime": last_update, "sections": sections, "block_entities": [], "Heightmaps": {}}


def write_world(folder: str, chunks: dict, level: dict) -> None:
    region = os.path.join(folder, "dimensions", "minecraft", "overworld", "region")
    os.makedirs(region, exist_ok=True)
    header, body = bytearray(8192), bytearray()
    for (x, z), value in chunks.items():
        payload = zlib.compress(named_nbt(value))
        data = struct.pack(">iB", len(payload) + 1, 2) + payload
        data += b"\x00" * (-len(data) % 4096)
        offset = 2 + len(body) // 4096
        index = (x & 31) + (z & 31) * 32
        header[index * 4:index * 4 + 4] = struct.pack(">I", (offset << 8) | (len(data) // 4096))
        body += data
    with open(os.path.join(region, "r.0.0.mca"), "wb") as handle:
        handle.write(bytes(header) + bytes(body))
    with open(os.path.join(folder, "level.dat"), "wb") as handle:
        handle.write(gzip.compress(named_nbt({"Data": level})))


class WorldRuleTest(unittest.TestCase):
    STONE_GRASS = section(-4, ["minecraft:stone", "minecraft:grass_block[snowy=false]"], [0] * 4000 + [1] * 96)
    GRASS_STONE = section(-4, ["minecraft:grass_block[snowy=false]", "minecraft:stone"], [1] * 4000 + [0] * 96)
    LEVEL = {"spawn": {"pos": [0, -59, 0]}, "LastPlayed": 1, "Time": 5}

    def compare(self, chunks_a: dict, chunks_b: dict, level_a=None, level_b=None) -> list:
        with tempfile.TemporaryDirectory() as root:
            a, b = os.path.join(root, "a"), os.path.join(root, "b")
            write_world(a, chunks_a, level_a or self.LEVEL)
            write_world(b, chunks_b, level_b or self.LEVEL)
            return worlddiff.compare_worlds("selftest", a, b)

    def test_world_strict_palette_and_chunk_set(self):
        """Palette order, default-state spelling and the non-full chunks are compared (vanilla repeats them)."""
        self.assertNotEqual(self.compare({(0, 0): chunk_nbt(0, 0, [self.STONE_GRASS])},
                                         {(0, 0): chunk_nbt(0, 0, [self.GRASS_STONE])}), [])
        partial = chunk_nbt(1, 0, [self.STONE_GRASS], status="minecraft:features")
        full = chunk_nbt(0, 0, [self.STONE_GRASS])
        self.assertNotEqual(self.compare({(0, 0): full, (1, 0): partial}, {(0, 0): full}), [])

    def test_world_single_block(self):
        """Negative control: one changed block at one position is found, with its position and both states."""
        changed = [0] * 4000 + [1] * 96
        changed[0x123] = 1
        diffs = self.compare({(0, 0): chunk_nbt(0, 0, [self.STONE_GRASS])},
                             {(0, 0): chunk_nbt(0, 0, [section(-4, ["minecraft:stone", "minecraft:grass_block[snowy=false]"], changed)])})
        self.assertEqual(len(diffs), 1, diffs)
        self.assertEqual(diffs[0]["chunks"], [[0, 0]])
        self.assertIn("3,-63,2: minecraft:stone vs minecraft:grass_block", diffs[0]["examples"][0])

    def worlds(self, *block_lists) -> list:
        """Writes one world per block list (section -4 of chunk 0,0) and returns their folders' diffs:
        [(java-ref vs each other world)]."""
        palette = ["minecraft:stone", "minecraft:grass_block[snowy=false]", "minecraft:dirt"]
        with tempfile.TemporaryDirectory() as root:
            folders = []
            for index, blocks in enumerate(block_lists):
                folder = os.path.join(root, str(index))
                write_world(folder, {(0, 0): chunk_nbt(0, 0, [section(-4, palette, blocks)])}, self.LEVEL)
                folders.append(folder)
            return [worlddiff.compare_worlds("selftest", folders[0], other) for other in folders[1:]]

    def test_vanilla_unstable(self):
        """A block that varies in vanilla is masked only at its position and only with a value that vanilla
        made; a changed stable block in the same chunk and section stays a failure (negative control)."""
        reference = [0] * 4000 + [1] * 96
        second = list(reference)
        second[10] = 2                                  # varies between the two vanilla runs
        same_as_second = list(second)
        stable_changed = list(second)
        stable_changed[20] = 2                          # stable in vanilla: must fail
        third_value = list(reference)
        third_value[10] = 1                             # varying position, value vanilla never made
        vanilla, good, bad, odd = self.worlds(reference, second, same_as_second, stable_changed, third_value)
        kept, masked = compare_runs.mask_vanilla_unstable(good, vanilla)
        self.assertEqual((kept, len(masked)), ([], 1))
        kept, _ = compare_runs.mask_vanilla_unstable(bad, vanilla)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["cells"][0][0], [4, -64, 1])
        self.assertEqual(kept[0]["masked_cells"], 1)
        kept, _ = compare_runs.mask_vanilla_unstable(odd, vanilla)
        self.assertEqual(len(kept), 1)

    def test_vanilla_unstable_keeps_failures(self):
        problem = {"scenario": "s", "kind": "trace-check", "key": "coagulate/A", "field": "", "detail": "decode error",
                   "cells": [["", "a", "b"]]}
        error = {"scenario": "s", "kind": "observation", "key": "step 1", "field": "error", "cells": [["", "a", "b"]]}
        kept, masked = compare_runs.mask_vanilla_unstable([problem, error], [problem, error])
        self.assertEqual((len(kept), masked), (2, []))

    def test_world_volatile(self):
        self.assertEqual(self.compare({(0, 0): chunk_nbt(0, 0, [self.STONE_GRASS], last_update=1)},
                                      {(0, 0): chunk_nbt(0, 0, [self.STONE_GRASS], last_update=999)}), [])
        self.assertNotEqual(self.compare({(0, 0): chunk_nbt(0, 0, [self.STONE_GRASS])},
                                         {(0, 0): dict(chunk_nbt(0, 0, [self.STONE_GRASS]), yPos=-5)}), [])

    def test_world_level(self):
        full = {(0, 0): chunk_nbt(0, 0, [self.STONE_GRASS])}
        self.assertEqual(self.compare(full, full, self.LEVEL, dict(self.LEVEL, LastPlayed=777, Time=99)), [])
        self.assertNotEqual(self.compare(full, full, self.LEVEL, dict(self.LEVEL, spawn={"pos": [1, -59, 0]})), [])


class LaneFailureTest(unittest.TestCase):
    """Negative controls: failures that look the same in both lanes are still failures."""

    def scenario(self, root: str, definition: dict, results: dict, worlds: tuple = ()) -> list:
        folder = os.path.join(root, "s")
        os.makedirs(folder)
        with open(os.path.join(folder, "scenario.json"), "w") as handle:
            json.dump(definition, handle)
        for lane in ("java-ref", "coagulate"):
            os.makedirs(os.path.join(folder, lane))
            with open(os.path.join(folder, lane, "result.json"), "w") as handle:
                json.dump(results, handle)
        for lane in worlds:
            os.makedirs(os.path.join(folder, lane, "world"))
        return compare_runs.compare_scenario(folder)["diffs"]

    def test_save_needs_both_worlds(self):
        steps = {"steps": [{"step": 0, "kind": "save", "input": True, "output": "saved", "start": 0.0}], "bots": {}}
        with tempfile.TemporaryDirectory() as root:
            diffs = self.scenario(root, {"steps": [{"save": True}]}, steps)
        self.assertEqual(sorted(d["key"] for d in diffs), ["coagulate/world", "java-ref/world"])
        with tempfile.TemporaryDirectory() as root:
            diffs = self.scenario(root, {"steps": [{"save": True}]}, steps, worlds=("java-ref",))
        self.assertEqual([d["key"] for d in diffs], ["coagulate/world"])

    def test_same_runner_error_in_both_lanes(self):
        with tempfile.TemporaryDirectory() as root:
            diffs = self.scenario(root, {"steps": [{"rcon": "list"}]}, {"steps": [], "error": "runner failed", "bots": {}})
        self.assertEqual(sorted(d["key"] for d in diffs),
                         ["coagulate/error", "coagulate/incomplete", "java-ref/error", "java-ref/incomplete"])

    def test_incomplete_plan_in_both_lanes(self):
        done = {"steps": [{"step": 0, "phase": "prelude", "kind": "rcon", "input": "time query gametime",
                           "output": "x", "start": 0.0},
                          {"step": 1, "kind": "rcon", "input": "list", "output": "y", "start": 0.0}], "bots": {}}
        with tempfile.TemporaryDirectory() as root:
            diffs = self.scenario(root, {"steps": [{"rcon": "list"}, {"rcon": "seed"}]}, done)
        self.assertEqual(sorted(d["key"] for d in diffs), ["coagulate/incomplete", "java-ref/incomplete"])
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(self.scenario(root, {"steps": [{"rcon": "list"}]}, done), [])

    def test_missing_traces_in_both_lanes(self):
        joined = {"steps": [{"step": 0, "kind": "join", "input": "Alice", "output": {}, "start": 0.0}],
                  "bots": {"Alice": {"errors": [], "disconnect_reason": None}}}
        with tempfile.TemporaryDirectory() as root:
            diffs = self.scenario(root, {"steps": [{"join": "Alice"}]}, joined)
        self.assertEqual([(d["kind"], d["key"]) for d in diffs], [("run", "traces/Alice")])

    def test_missing_results_in_both_lanes(self):
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "s")
            os.makedirs(folder)
            with open(os.path.join(folder, "scenario.json"), "w") as handle:
                json.dump({"steps": [{"rcon": "list"}]}, handle)
            diffs = compare_runs.compare_scenario(folder)["diffs"]
        self.assertEqual([d["kind"] for d in diffs], ["run"])

    def test_lane_failures_are_never_masked(self):
        failure = {"scenario": "s", "kind": "run", "key": "coagulate/incomplete", "field": "", "cells": [["", "a", "b"]]}
        kept, masked = compare_runs.mask_vanilla_unstable([failure], [failure])
        self.assertEqual((kept, masked), ([failure], []))


class SelfCheckTest(unittest.TestCase):
    """harness/diff/self_check.sh with stub commands: the run status survives a good proof, a missing
    report fails, and the proof gets exactly the retained run folders."""

    SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "self_check.sh")

    def check(self, orchestrate_status: int, write_report: bool) -> tuple:
        import subprocess
        with tempfile.TemporaryDirectory() as root:
            self_dir = os.path.join(root, "diff", "self")
            for index, old in enumerate(("old1", "old2", "old3")):
                os.makedirs(os.path.join(self_dir, old))
                os.utime(os.path.join(self_dir, old), (1000 + index, 1000 + index))
            orchestrate = os.path.join(root, "orchestrate.sh")
            with open(orchestrate, "w") as handle:
                handle.write("#!/bin/sh\nwhile [ \"$1\" != --out ]; do shift; done\nmkdir -p \"$2\"\n"
                             + ("echo '{}' > \"$2/report.json\"\n" if write_report else "")
                             + f"exit {orchestrate_status}\n")
            prove = os.path.join(root, "prove.sh")
            with open(prove, "w") as handle:
                handle.write(f"#!/bin/sh\necho \"$@\" > {root}/prove-args\nexit 0\n")
            os.chmod(orchestrate, 0o755)
            os.chmod(prove, 0o755)
            env = dict(os.environ, COAGULATE_CACHE=root, SELF_CHECK_ORCHESTRATE=orchestrate, SELF_CHECK_PROVE=prove)
            status = subprocess.run(["bash", self.SCRIPT], env=env, capture_output=True).returncode
            with open(os.path.join(root, "prove-args")) as handle:
                args = handle.read().split()
            return status, [os.path.basename(a) for a in args[2:]], sorted(os.listdir(self_dir))

    def test_failed_run_keeps_its_status(self):
        status, proved, kept = self.check(7, True)
        self.assertEqual(status, 7)
        self.assertEqual(proved[1:], ["old3", "old2"])
        self.assertEqual(kept, sorted(proved))

    def test_missing_report_fails(self):
        self.assertNotEqual(self.check(0, False)[0], 0)

    def test_good_run_passes(self):
        self.assertEqual(self.check(0, True)[0], 0)


class AnvilReaderTest(unittest.TestCase):
    def test_lz4_block(self):
        from harness.diff import anvil
        self.assertEqual(anvil.lz4_block(b"\x32abc\x03\x00", 9), b"abcabcabc")
        with self.assertRaises(anvil.AnvilError):
            anvil.lz4_block(b"\x32abc\x09\x00", 9)

    def test_lz4_java_stream(self):
        from harness.diff import anvil
        payload = b"chunk nbt bytes" * 10
        checksum = anvil.xxh32(payload, 0x9747B28C) & 0x0FFFFFFF
        block = b"LZ4Block" + bytes([0x10]) + struct.pack("<iii", len(payload), len(payload), checksum) + payload
        end = b"LZ4Block" + bytes([0x10]) + struct.pack("<iii", 0, 0, 0)
        self.assertEqual(anvil.decompress(4, block + end), payload)
        broken = block[:-1] + b"X" + end
        with self.assertRaises(anvil.AnvilError):
            anvil.decompress(4, broken)

    def test_xxh32_vectors(self):
        from harness.diff import anvil
        self.assertEqual(anvil.xxh32(b"", 0), 0x02CC5D05)
        self.assertEqual(anvil.xxh32(b"abc", 0), 0x32D153FF)
        self.assertEqual(anvil.xxh32(b"Nobody inspects the spammish repetition", 0), 0xE2293B2F)


class NegativeControlTest(unittest.TestCase):
    def test_stale_block_is_detected(self):
        base = session() + [center(0, 0), chunk(0, 0)]
        diffs = trace_diffs(base + [block_update(1, -60, 1, 1)], base)
        self.assertTrue(any(d["key"] == "play/s2c/block_update" for d in diffs))

    def test_missing_chunk_is_detected(self):
        base = session() + [center(0, 0)]
        self.assertNotEqual(trace_diffs(base + [chunk(0, 0), chunk(1, 1)], base + [chunk(0, 0)]), [])

    def test_wrong_expectation_is_detected(self):
        steps = [{"kind": "rcon", "input": "x", "output": "Test passed", "expect": "Test failed"}]
        result = {"steps": steps, "bots": {}}
        diffs = compare_runs.compare_steps("selftest", {"java-ref": result, "coagulate": result})
        self.assertEqual({d["server"] for d in diffs if d["kind"] == "expect"}, {"java-ref", "coagulate"})

    def test_unknown_difference_fails_and_known_passes(self):
        diffs = [{"scenario": "s", "kind": "packet", "key": "play/s2c/x", "field": "count"}]
        known = [{"id": "KD-T", "scenario": "s", "kind": "packet", "key": "play/s2c/x", "field": "*",
                  "first": "-", "cause": "-", "owner": "-"}]
        _, unknown, stale = compare_runs.classify([dict(d) for d in diffs], [], {"s"})
        self.assertEqual(len(unknown), 1)
        _, unknown, stale = compare_runs.classify([dict(d) for d in diffs], known, {"s"})
        self.assertEqual((unknown, stale), ([], []))
        _, unknown, stale = compare_runs.classify([], known, {"s"})
        self.assertEqual([e["id"] for e in stale], ["KD-T"])

    def test_known_differences_file_is_valid(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "known-differences.json")
        entries = compare_runs.load_known(path)
        ids = [e["id"] for e in entries]
        self.assertEqual(len(ids), len(set(ids)))


def main() -> None:
    stream = io.StringIO()
    result = unittest.TextTestRunner(stream=stream, verbosity=1).run(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__]))
    if not result.wasSuccessful():
        print(stream.getvalue())
    print(f"{'PASS' if result.wasSuccessful() else 'FAIL'} harness self-tests: {result.testsRun} tests, "
          f"{len(canon.RULES)} normalisation rules, {len(result.failures) + len(result.errors)} failed")
    sys.exit(0 if result.wasSuccessful() else 1)


if __name__ == "__main__":
    main()
