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
import types
import unittest
from unittest import mock
import uuid as uuidlib
import zlib

from harness.diff import canon
from harness.diff import compare_runs
from harness.diff import worlddiff
from harness.joinkit.wire import encode_string, encode_varint, offline_uuid

PLAYERS = ["Alice", "Bob"]


# Packet builders -------------------------------------------------------------------------------

def encode_nbt_name(name: str) -> bytes:
    data = name.encode()
    return struct.pack(">H", len(data)) + data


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


def add_player(entity_id: int, player_uuid: uuidlib.UUID, head: int) -> dict:
    body = encode_varint(entity_id) + player_uuid.bytes + encode_varint(canon.player_entity_type())
    body += struct.pack(">ddd", 1.0, -59.0, 2.0) + b"\x00" + bytes([0, 0, head & 0xFF]) + encode_varint(0)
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


def placed_advancement(x: float, y: float, parent: str | None = "minecraft:story/root", icon_item: int = 1,
                       title: str = "Stone Age") -> dict:
    """Update Advancements with one advancement that has a display (icon without components)."""
    body = b"\x00" + encode_varint(1) + encode_string("minecraft:story/mine_stone")
    body += (b"\x01" + encode_string(parent)) if parent else b"\x00"
    text = title.encode()
    component = b"\x08" + struct.pack(">H", len(text)) + text          # NBT string tag
    body += b"\x01" + component + component + encode_varint(icon_item) + encode_varint(1) + b"\x00\x00"
    body += encode_varint(0) + struct.pack(">i", 2)                      # frame task, show toast
    body += encode_varint(1) + encode_varint(1) + encode_string("get_stone") + b"\x00"
    body += struct.pack(">ff", x, y)
    body += encode_varint(0) + encode_varint(0) + b"\x00"
    return frame("play", "s2c", "update_advancements", body)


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

    def test_latency_timing(self):
        """A latency-only Player Info Update counts for the whole trace, not for the step it arrived in."""
        alice = offline_uuid("Alice")

        def latency(value: int) -> dict:
            return frame("play", "s2c", "player_info_update", bytes([0x10]) + encode_varint(1) + alice.bytes
                         + encode_varint(value))
        base = session()
        a, b = number(base + [latency(0)]), number(base + [latency(0)])
        a[-1]["t"], b[-1]["t"] = 0.1, 5.0
        starts = [0.0, 1767225600.0 + 1.0]
        ca, cb = canon.canonicalize(a, PLAYERS, starts), canon.canonicalize(b, PLAYERS, starts)
        self.assertEqual(compare_runs.compare_traces("selftest", "Alice", ca, cb, []), [])
        c = number(base + [latency(3)])
        c[-1]["t"] = 5.0
        self.assertNotEqual(compare_runs.compare_traces("selftest", "Alice", ca, canon.canonicalize(c, PLAYERS, starts), []), [])
        # A Player Info Update with other actions keeps its step.
        d, e = number(base + [player_info(alice, 0, 0)]), number(base + [player_info(alice, 0, 0)])
        d[-1]["t"], e[-1]["t"] = 0.1, 5.0
        self.assertNotEqual(compare_runs.compare_traces("selftest", "Alice", canon.canonicalize(d, PLAYERS, starts),
                                                        canon.canonicalize(e, PLAYERS, starts), []), [])

    def test_unordered_gamerule_nodes(self):
        """Gamerule children in another order compare equal; another child order elsewhere, another node
        numbering or another tree differ."""
        from harness.joinkit import commands as commands_codec
        if not commands_codec._report():
            self.skipTest("needs the vanilla registries report in ~/.cache/coagulate")

        def literal(name: str, children: list) -> bytes:
            return b"\x01" + encode_varint(len(children)) + b"".join(encode_varint(c) for c in children) + encode_string(name)

        def packet(nodes: list) -> dict:
            body = encode_varint(len(nodes)) + b"".join(nodes) + encode_varint(0)
            return frame("play", "s2c", "commands", body)
        root = lambda children: b"\x00" + encode_varint(len(children)) + b"".join(encode_varint(c) for c in children)
        # BFS numbering: 0 root, 1 gamerule, 2 seed, 3 and 4 the game rules
        tree = lambda a, b: packet([root([1, 2]), literal("gamerule", [3, 4]), literal("seed", []), literal(a, []), literal(b, [])])
        base = session()
        self.same(trace_diffs(base + [tree("mob_drops", "tnt_explodes")], base + [tree("tnt_explodes", "mob_drops")]))
        swapped_root = packet([root([2, 1]), literal("gamerule", [3, 4]), literal("seed", []),
                               literal("mob_drops", []), literal("tnt_explodes", [])])
        self.differ(trace_diffs(base + [tree("mob_drops", "tnt_explodes")], base + [swapped_root]))
        self.differ(trace_diffs(base + [tree("mob_drops", "tnt_explodes")], base + [tree("mob_drops", "fire_tick")]))
        # Same tree, but the numbering is not breadth-first: a trace-check problem.
        renumbered = packet([root([2, 1]), literal("seed", []), literal("gamerule", [3, 4]),
                             literal("mob_drops", []), literal("tnt_explodes", [])])
        problems = canon.canonicalize(number(base + [renumbered]), PLAYERS).problems
        self.assertTrue(any("breadth-first" in p for p in problems), problems)
        # A shared child (a and b both point to node 3) is not the same graph as two copies of it.
        shared = packet([root([1, 2]), literal("a", [3]), literal("b", [3]), literal("c", [])])
        copies = packet([root([1, 2]), literal("a", [3]), literal("b", [4]), literal("c", []), literal("c", [])])
        self.differ(trace_diffs(base + [shared], base + [copies]))
        # Every flag bit counts, also on the root.
        flagged = packet([b"\x40" + encode_varint(2) + encode_varint(1) + encode_varint(2), literal("gamerule", [3, 4]),
                          literal("seed", []), literal("mob_drops", []), literal("tnt_explodes", [])])
        self.differ(trace_diffs(base + [tree("mob_drops", "tnt_explodes")], base + [flagged]))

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

    def test_advancement_layout(self):
        base = session()
        self.same(trace_diffs(base + [placed_advancement(1.0, 1.75)], base + [placed_advancement(1.0, 1.25)]))
        self.differ(trace_diffs(base + [placed_advancement(1.0, 1.75)], base + [placed_advancement(1.0, 1.75, icon_item=2)]))
        self.differ(trace_diffs(base + [placed_advancement(1.0, 1.75)], base + [placed_advancement(1.0, 1.75, title="X")]))
        self.differ(trace_diffs(base + [placed_advancement(1.0, 1.75)], base + [placed_advancement(1.0, 1.75, parent=None)]))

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

    def test_unsigned_chat_time(self):
        def chat(timestamp: int, salt: int = 0, signed: bool = False, content: str = "Hello Bob", sender: int = 0,
                 index: int = 0) -> dict:
            body = encode_varint(index) + uuidlib.UUID(int=sender).bytes + encode_varint(0)
            body += (b"\x01" + bytes(256)) if signed else b"\x00"
            body += encode_string(content) + struct.pack(">qq", timestamp, salt) + encode_varint(0) + b"\x00"
            body += encode_varint(0) + encode_varint(1) + b"\x00" + b"\x00"
            return frame("play", "s2c", "player_chat", body)
        base = session()
        self.same(trace_diffs(base + [chat(1798336251244), chat(1798336254550, content="x")],
                              base + [chat(1798336335176), chat(1798336338482, content="x")]))
        self.differ(trace_diffs(base + [chat(1798336251244, salt=1)], base + [chat(1798336251244, salt=2)]))
        self.differ(trace_diffs(base + [chat(5, signed=True)], base + [chat(6, signed=True)]))
        self.differ(trace_diffs(base + [chat(1798336251244, content="a")], base + [chat(1798336251244, content="b")]))
        # The same timestamp twice must stay the same token: t1, t1 against t1, t2 differs.
        self.differ(trace_diffs(base + [chat(7), chat(7, content="x")], base + [chat(7), chat(8, content="x")]))
        # Negative control: a body that the server did not make (salt 123) keeps its timestamp.
        self.differ(trace_diffs(base + [chat(1000, salt=123, sender=321)], base + [chat(2000, salt=123, sender=321)]))
        # Negative control: salt 0 and no signature, but last-seen messages are not empty: not vanilla's
        # server-made body, so the timestamp is kept.
        def seen_chat(timestamp: int) -> dict:
            body = encode_varint(0) + uuidlib.UUID(int=0).bytes + encode_varint(0) + b"\x00"
            body += encode_string("Hello Bob") + struct.pack(">qq", timestamp, 0) + encode_varint(1) + encode_varint(3)
            body += b"\x00" + encode_varint(0) + encode_varint(1) + b"\x00" + b"\x00"
            return frame("play", "s2c", "player_chat", body)
        self.differ(trace_diffs(base + [seen_chat(1000)], base + [seen_chat(2000)]))
        # The same recipient gets the same message twice at different times: not a consistency problem.
        twice = canon.canonicalize(number(base + [chat(1000, index=0), chat(2000, index=1)]), PLAYERS)
        self.assertEqual(canon.chat_time_problems({"Alice": twice}), [])
        bob_twice = canon.canonicalize(number(base + [chat(1000, index=0), chat(2500, index=1)]), PLAYERS)
        self.assertEqual(len(canon.chat_time_problems({"Alice": twice, "Bob": bob_twice})), 1)
        alice = canon.canonicalize(number(base + [chat(1798336251244)]), PLAYERS)
        bob = canon.canonicalize(number(base + [chat(1798336251244)]), PLAYERS)
        late = canon.canonicalize(number(base + [chat(1798336251245)]), PLAYERS)
        self.assertEqual(canon.chat_time_problems({"Alice": alice, "Bob": bob}), [])
        self.assertEqual(len(canon.chat_time_problems({"Alice": alice, "Bob": late})), 1)

    def test_tick_stats(self):
        if not canon._registry_names("minecraft:custom_stat"):
            self.skipTest("needs the vanilla registries report in ~/.cache/coagulate")
        def stats(play_time: int, walked: int) -> dict:
            body = encode_varint(2) + encode_varint(8) + encode_varint(1) + encode_varint(play_time)
            body += encode_varint(8) + encode_varint(6) + encode_varint(walked)
            return frame("play", "s2c", "award_stats", body)
        base = session()
        self.same(trace_diffs(base + [stats(100, 5)], base + [stats(99, 5)]))
        self.differ(trace_diffs(base + [stats(100, 5)], base + [stats(100, 6)]))

    def test_open_screen_uuid(self):
        """A villager's UUID in the screen title's hover event goes through the uuid rule."""
        def screen(uuid_ints: list) -> dict:
            title = b"\x0a" + b"\x0a" + encode_nbt_name("hover_event") + b"\x0b" + encode_nbt_name("uuid")
            title += struct.pack(">i", 4) + b"".join(struct.pack(">i", v) for v in uuid_ints) + b"\x00" + b"\x00"
            return frame("play", "s2c", "open_screen", encode_varint(1) + encode_varint(19) + title)
        base = session()

        def shown(ints: list) -> dict:
            return add_entity(9, 68, uuidlib.UUID(bytes=struct.pack(">iiii", *ints)))
        self.same(trace_diffs(base + [shown([1, 2, 3, 4]), screen([1, 2, 3, 4])],
                              base + [shown([5, 6, 7, 8]), screen([5, 6, 7, 8])]))
        # A UUID of no entity that the client was shown stays as it is.
        self.differ(trace_diffs(base + [screen([1, 2, 3, 4])], base + [screen([5, 6, 7, 8])]))

        def insertion(text: str) -> dict:
            data = text.encode()
            title = b"\x0a" + b"\x08" + encode_nbt_name("insertion") + struct.pack(">H", len(data)) + data + b"\x00"
            return frame("play", "s2c", "open_screen", encode_varint(1) + encode_varint(19) + title)
        u1, u2 = "c811c17b-7788-4313-b91a-08fa1ec7adbd", "5170b67a-e2ea-48eb-9dfc-593a06532c06"
        # Only the UUID of an entity that the client was shown is mapped.
        self.same(trace_diffs(base + [add_entity(9, 68, uuidlib.UUID(u1)), insertion(u1)],
                              base + [add_entity(9, 68, uuidlib.UUID(u2)), insertion(u2)]))
        self.differ(trace_diffs(base + [insertion(u1)], base + [insertion(u2)]))
        self.differ(trace_diffs(base + [insertion("hello")], base + [insertion("world")]))
        self.differ(trace_diffs(base + [shown([1, 2, 3, 4]), screen([1, 2, 3, 4]), screen([1, 2, 3, 4])],
                                base + [shown([5, 6, 7, 8]), screen([5, 6, 7, 8]), screen([9, 9, 9, 9])]))

    def test_respawn_head_yaw(self):
        if canon.player_entity_type() < 0:
            self.skipTest("needs the vanilla registries report in ~/.cache/coagulate")
        bob = offline_uuid("Bob")
        base = session()
        removed = frame("play", "s2c", "remove_entities", encode_varint(1) + encode_varint(2))
        # Respawn: the old entity id was removed and the player comes back with a new id.
        self.same(trace_diffs(base + [add_player(2, bob, 5), removed, add_player(3, bob, 78)],
                              base + [add_player(2, bob, 5), removed, add_player(3, bob, -11)]))
        # Tracking again (same id) or a new id without a removal is no respawn: the head yaw counts.
        self.differ(trace_diffs(base + [add_player(2, bob, 5), removed, add_player(2, bob, 78)],
                                base + [add_player(2, bob, 5), removed, add_player(2, bob, -11)]))
        self.differ(trace_diffs(base + [add_player(2, bob, 5), add_player(3, bob, 78)],
                                base + [add_player(2, bob, 5), add_player(3, bob, -11)]))
        # A removal that a later Add Entity of the same id cancelled is no evidence.
        stale = [add_player(2, bob, 5), removed, add_player(2, bob, 5)]
        self.differ(trace_diffs(base + stale + [add_player(3, bob, 78)], base + stale + [add_player(3, bob, -11)]))
        self.differ(trace_diffs(base + [add_player(2, bob, 5)], base + [add_player(2, bob, 6)]))

    def test_unordered_game_rule_values(self):
        def values(pairs: list) -> dict:
            body = encode_varint(len(pairs)) + b"".join(encode_string(k) + encode_string(v) for k, v in pairs)
            return frame("play", "s2c", "game_rule_values", body)
        base = session()
        a = [("minecraft:mob_drops", "true"), ("minecraft:tnt_explodes", "true")]
        self.same(trace_diffs(base + [values(a)], base + [values(a[::-1])]))
        self.differ(trace_diffs(base + [values(a)], base + [values([a[0], ("minecraft:tnt_explodes", "false")])]))
        twice = [("minecraft:mob_drops", "true"), ("minecraft:mob_drops", "false")]
        self.differ(trace_diffs(base + [values(twice)], base + [values(twice[::-1])]))

    def test_chat_session(self):
        def update(seed: int, key_length: int = 294) -> dict:
            body = bytes([seed]) * 24 + encode_varint(key_length) + bytes([seed]) * key_length + encode_varint(256) \
                + bytes([seed]) * 256
            return frame("play", "c2s", "chat_session_update", body)
        base = session()
        self.same(trace_diffs(base + [update(1)], base + [update(2)]))
        self.differ(trace_diffs(base + [update(1)], base + [update(1, key_length=162)]))

        def info(seed: int, key_length: int = 294, present: bool = True) -> dict:
            body = b"\x02" + encode_varint(1) + offline_uuid("Alice").bytes
            if present:
                body += b"\x01" + bytes([seed]) * 24 + encode_varint(key_length) + bytes([seed]) * key_length
                body += encode_varint(256) + bytes([seed]) * 256
            else:
                body += b"\x00"
            return frame("play", "s2c", "player_info_update", body)
        self.same(trace_diffs(base + [info(1)], base + [info(2)]))
        self.differ(trace_diffs(base + [info(1)], base + [info(1, key_length=162)]))
        self.differ(trace_diffs(base + [info(1)], base + [info(1, present=False)]))
        # Within one lane, Player Info must show the session that the client sent.
        alice_sent = canon.canonicalize(number(base + [update(1)]), PLAYERS)
        bob_same = canon.canonicalize(number(base + [info(1)]), PLAYERS)
        bob_other = canon.canonicalize(number(base + [info(2)]), PLAYERS)
        self.assertEqual(canon.chat_session_problems({"Alice": alice_sent, "Bob": bob_same}), [])
        self.assertEqual(len(canon.chat_session_problems({"Alice": alice_sent, "Bob": bob_other})), 1)
        self.assertEqual(len(canon.chat_session_problems({"Bob": bob_same})), 1)
        # A Chat Session Update with a trailing byte is a decode problem, not an equal packet.
        trailing = dict(update(1))
        trailing["hex"] += "00"
        self.differ(trace_diffs(base + [update(1)], base + [trailing]))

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
        self.assertEqual(masked[0]["evidence"], [{"place": [10, -64, 0], "values": ["minecraft:stone", "minecraft:dirt"],
                                                  "vanilla_lane": "java-ref-2"}])
        kept, _ = compare_runs.mask_vanilla_unstable(bad, vanilla)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["cells"][0][0], [4, -64, 1])
        self.assertEqual(kept[0]["masked_cells"], 1)
        kept, _ = compare_runs.mask_vanilla_unstable(odd, vanilla)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["third_values"], [{"place": [10, -64, 0], "chunk": [0, 0],
                                                     "coagulate": "minecraft:grass_block[snowy=false]",
                                                     "vanilla": ["minecraft:dirt", "minecraft:stone"]}])

    def test_vanilla_unstable_three_runs(self):
        """With three vanilla runs, Coagulate may equal any of them where vanilla varies."""
        reference = [0] * 4000 + [1] * 96
        second, third = list(reference), list(reference)
        third[10] = 2                                   # only the third vanilla run differs here
        coagulate = list(third)
        vanilla2, vanilla3, good = self.worlds(reference, second, third, coagulate)
        kept, masked = compare_runs.mask_vanilla_unstable(good, vanilla2 + vanilla3)
        self.assertEqual((kept, len(masked)), ([], 1))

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

    @staticmethod
    def fixture(definition: dict, results: dict) -> tuple:
        """No prelude in the plan, and step records with the phase that the runner writes."""
        definition = dict({"prelude": []}, **definition)
        results = {k: dict(v, steps=[dict({"phase": "steps"}, **s) for s in v.get("steps", [])]) for k, v in results.items()}
        return definition, results

    def scenario(self, root: str, definition: dict, results: dict, worlds: tuple = ()) -> list:
        definition, lanes = self.fixture(definition, {"java-ref": results, "coagulate": results})
        results = lanes["java-ref"]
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
                         ["coagulate/error", "coagulate/plan", "java-ref/error", "java-ref/plan"])

    def test_incomplete_plan_in_both_lanes(self):
        done = {"steps": [{"step": 0, "phase": "prelude", "kind": "rcon", "input": "time query gametime",
                           "output": "x", "start": 0.0},
                          {"step": 1, "kind": "rcon", "input": "list", "output": "y", "start": 0.0}], "bots": {}}
        with tempfile.TemporaryDirectory() as root:
            diffs = self.scenario(root, {"prelude": ["time query gametime"],
                                         "steps": [{"rcon": "list"}, {"rcon": "seed"}]}, done)
        self.assertEqual(sorted(d["key"] for d in diffs), ["coagulate/plan", "java-ref/plan"])
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(self.scenario(root, {"prelude": ["time query gametime"], "steps": [{"rcon": "list"}]},
                                           done), [])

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

    def lanes(self, root: str, definition: dict, results: dict) -> list:
        definition, results = self.fixture(definition, results)
        folder = os.path.join(root, "s")
        os.makedirs(folder)
        with open(os.path.join(folder, "scenario.json"), "w") as handle:
            json.dump(definition, handle)
        for lane, result in results.items():
            os.makedirs(os.path.join(folder, lane))
            with open(os.path.join(folder, lane, "result.json"), "w") as handle:
                json.dump(result, handle)
        return compare_runs.compare_scenario(folder)["diffs"]

    @staticmethod
    def listed(output: str, error: str | None = None) -> dict:
        result = {"steps": [{"step": 0, "kind": "rcon", "input": "list", "output": output, "start": 0.0}], "bots": {}}
        if error:
            result["error"] = error
        return result

    def test_failed_vanilla_lane_is_no_evidence(self):
        """java-ref A, coagulate B, java-ref-2 B but failed: the failure fails the scenario and B is not
        masked."""
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"reference_runs": 2, "steps": [{"rcon": "list"}]},
                               {"java-ref": self.listed("A"), "coagulate": self.listed("B"),
                                "java-ref-2": self.listed("B", error="runner failed")})
        self.assertIn(("run", "java-ref-2: java-ref-2/error"), [(d["kind"], d["key"]) for d in diffs])
        self.assertIn(("observation", "output"), [(d["kind"], d["field"]) for d in diffs])

    def test_undeclared_vanilla_lane_fails(self):
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"steps": [{"rcon": "list"}]},
                               {"java-ref": self.listed("A"), "coagulate": self.listed("B"), "java-ref-2": self.listed("B")})
        keys = [(d["kind"], d["key"]) for d in diffs]
        self.assertIn(("run", "java-ref-2: java-ref-2/undeclared"), keys)
        self.assertIn("output", [d["field"] for d in diffs])

    def test_missing_declared_vanilla_lanes_fail(self):
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"reference_runs": 3, "steps": [{"rcon": "list"}]},
                               {"java-ref": self.listed("A"), "coagulate": self.listed("A")})
        self.assertEqual(sorted(d["key"] for d in diffs),
                         ["java-ref-2: java-ref-2/missing", "java-ref-3: java-ref-3/missing"])

    def test_misaligned_vanilla_lane_is_no_evidence(self):
        """The extra lane ran another step (input, step number or kind): a run failure, no mask."""
        changes = ({"input": "seed"}, {"step": 99}, {"kind": "other"}, {"phase": "prelude"})
        for change in changes:
            extra = self.listed("B")
            extra["steps"][0].update(change)
            with self.subTest(change=change), tempfile.TemporaryDirectory() as root:
                diffs = self.lanes(root, {"reference_runs": 2, "steps": [{"rcon": "list"}]},
                                   {"java-ref": self.listed("A"), "coagulate": self.listed("B"), "java-ref-2": extra})
                kinds = [(d["kind"], d["field"]) for d in diffs]
                self.assertIn(("run", "misaligned"), kinds)
                self.assertIn(("observation", "output"), kinds)

    def test_misaligned_candidate_fails(self):
        moved = self.listed("A")
        moved["steps"][0]["input"] = "seed"
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"steps": [{"rcon": "list"}]}, {"java-ref": self.listed("A"), "coagulate": moved})
        self.assertEqual(sorted((d["kind"], d["key"]) for d in diffs), [("run", "coagulate/plan"), ("run", "step 0")])

    def test_extra_steps_in_vanilla_lane_fail(self):
        """The extra lane ran one step more than the plan: a run failure, no mask evidence."""
        extra = self.listed("B")
        extra["steps"].append({"step": 1, "kind": "rcon", "input": "seed", "output": "x", "start": 0.0})
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"reference_runs": 2, "steps": [{"rcon": "list"}]},
                               {"java-ref": self.listed("A"), "coagulate": self.listed("B"), "java-ref-2": extra})
        self.assertIn(("run", "java-ref-2: java-ref-2/plan"), [(d["kind"], d["key"]) for d in diffs])
        self.assertIn(("observation", "output"), [(d["kind"], d["field"]) for d in diffs])

    def test_all_lanes_off_plan_fail(self):
        """All three lanes ran seed instead of the planned list: every lane fails the plan."""
        def seed(output: str) -> dict:
            result = self.listed(output)
            result["steps"][0]["input"] = "seed"
            return result
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"reference_runs": 2, "steps": [{"rcon": "list"}]},
                               {"java-ref": seed("A"), "coagulate": seed("B"), "java-ref-2": seed("B")})
        keys = {d["key"] for d in diffs if d["kind"] == "run"}
        self.assertTrue({"java-ref/plan", "coagulate/plan", "java-ref-2: java-ref-2/plan"} <= keys, keys)

    def test_expectation_is_part_of_the_plan(self):
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"steps": [{"rcon": "list", "expect": "A"}]},
                               {"java-ref": self.listed("A"), "coagulate": self.listed("A")})
        self.assertEqual(sorted(d["key"] for d in diffs), ["coagulate/plan", "java-ref/plan"])

    def test_decode_failure_in_vanilla_lane_is_no_evidence(self):
        """The extra vanilla lane's trace has a frame that the proxy could not decode: a trace-check
        failure of that lane, and its data does not mask the A/B difference."""
        joined = {"steps": [{"step": 0, "kind": "rcon", "input": "list", "output": "A", "start": 0.0}],
                  "bots": {"Alice": {"errors": [], "disconnect_reason": None}}}
        lanes = {"java-ref": joined, "coagulate": dict(joined, steps=[dict(joined["steps"][0], output="B")]),
                 "java-ref-2": dict(joined, steps=[dict(joined["steps"][0], output="B")])}
        good = number(session())
        broken = number(session() + [{"type": "frame", "state": "play", "dir": "s2c", "name": "sound", "t": 0.0,
                                      "error": "bad frame", "raw": "00"}])
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "s")
            definition, results = self.fixture({"reference_runs": 2, "steps": [{"rcon": "list"}]}, lanes)
            os.makedirs(folder)
            with open(os.path.join(folder, "scenario.json"), "w") as handle:
                json.dump(definition, handle)
            for lane, result in results.items():
                os.makedirs(os.path.join(folder, lane, "traces"))
                with open(os.path.join(folder, lane, "result.json"), "w") as handle:
                    json.dump(result, handle)
                with open(os.path.join(folder, lane, "traces", "Alice.jsonl"), "w") as handle:
                    handle.writelines(json.dumps(r) + "\n" for r in (broken if lane == "java-ref-2" else good))
            diffs = compare_runs.compare_scenario(folder)["diffs"]
        kinds = [(d["kind"], d["key"]) for d in diffs]
        self.assertIn(("trace-check", "java-ref-2: java-ref-2/Alice"), kinds)
        self.assertIn(("observation", "output"), [(d["kind"], d["field"]) for d in diffs])

    def test_good_vanilla_lane_masks(self):
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"reference_runs": 2, "steps": [{"rcon": "list"}]},
                               {"java-ref": self.listed("A"), "coagulate": self.listed("B"), "java-ref-2": self.listed("B")})
        self.assertEqual(diffs, [])

    def test_lane_failures_are_never_masked(self):
        failure = {"scenario": "s", "kind": "run", "key": "coagulate/incomplete", "field": "", "cells": [["", "a", "b"]]}
        kept, masked = compare_runs.mask_vanilla_unstable([failure], [failure])
        self.assertEqual((kept, masked), ([failure], []))


class EmptyDataTest(unittest.TestCase):
    """Captured data that is there but holds no records must fail, never pass."""

    def run_module(self, *args) -> int:
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return subprocess.run([sys.executable, "-m", *args], cwd=root, capture_output=True).returncode

    def test_compare_runs_empty_run_fails(self):
        with tempfile.TemporaryDirectory() as run:
            self.assertNotEqual(self.run_module("harness.diff.compare_runs", run, "--known", os.devnull), 0)

    def test_prove_rules_empty_run_fails(self):
        with tempfile.TemporaryDirectory() as run:
            self.assertNotEqual(self.run_module("harness.diff.prove_rules", run), 0)


class OutputFolderTest(unittest.TestCase):
    def test_reused_output_folder_is_refused(self):
        from harness.diff import orchestrate
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(orchestrate.output_folder_problem(os.path.join(root, "new")))
            self.assertIsNone(orchestrate.output_folder_problem(root))
            os.makedirs(os.path.join(root, "join", "coagulate"))
            self.assertIsNotNone(orchestrate.output_folder_problem(root))

    def test_failed_runner_overwrites_the_lane_result(self):
        from harness.diff import orchestrate
        with tempfile.TemporaryDirectory() as root:
            lane = os.path.join(root, "join", "coagulate")
            os.makedirs(lane)
            with open(os.path.join(lane, "result.json"), "w") as handle:
                json.dump({"steps": [{"step": 0}], "bots": {}}, handle)
            failed = types.SimpleNamespace(stdout=b"log")
            with mock.patch.object(orchestrate, "compose", lambda *a, **k: failed):
                orchestrate.lane_failed(os.path.join(root, "join"), "coagulate", "coagulate", "runner failed (exit 1)", {})
            with open(os.path.join(lane, "result.json")) as handle:
                result = json.load(handle)
            self.assertEqual((result["error"], result["steps"]), ("runner failed (exit 1)", []))


class SelfCheckTest(unittest.TestCase):
    """harness/diff/self_check.sh with stub commands: the run status survives a good proof, a missing
    report fails, the proof gets exactly the retained run folders, and only owned run folders go."""

    SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "self_check.sh")
    OLD = ("20261201T000000Z", "20261202T000000Z", "20261203T000000Z")

    def check(self, orchestrate_status: int, write_report: bool, keep: str = "3") -> tuple:
        import subprocess
        with tempfile.TemporaryDirectory() as root:
            self_dir = os.path.join(root, "scratch", "harness", "runs", "self")
            for index, old in enumerate(self.OLD + ("notes",)):
                os.makedirs(os.path.join(self_dir, old))
                os.utime(os.path.join(self_dir, old), (1000 + index, 1000 + index))
            orchestrate = os.path.join(root, "orchestrate.sh")
            with open(orchestrate, "w") as handle:
                handle.write(f"#!/bin/sh\ntouch {root}/orchestrate-ran\nwhile [ \"$1\" != --out ]; do shift; done\n"
                             + (("mkdir -p \"$2\"\necho '{}' > \"$2/report.json\"\n") if write_report else "")
                             + f"exit {orchestrate_status}\n")
            prove = os.path.join(root, "prove.sh")
            with open(prove, "w") as handle:
                handle.write(f"#!/bin/sh\necho \"$@\" > {root}/prove-args\nexit 0\n")
            os.chmod(orchestrate, 0o755)
            os.chmod(prove, 0o755)
            env = dict(os.environ, COAGULATE_CACHE=root, SELF_CHECK_ORCHESTRATE=orchestrate, SELF_CHECK_PROVE=prove,
                       SELF_KEEP=keep)
            env.pop("COAGULATE_RUNS", None)
            status = subprocess.run(["bash", self.SCRIPT], env=env, capture_output=True).returncode
            args = []
            if os.path.isfile(os.path.join(root, "prove-args")):
                with open(os.path.join(root, "prove-args")) as handle:
                    args = handle.read().split()
            ran = os.path.isfile(os.path.join(root, "orchestrate-ran"))
            return status, [os.path.basename(a) for a in args[2:]], sorted(os.listdir(self_dir)), ran

    def test_failed_run_keeps_its_status(self):
        status, proved, kept, _ = self.check(7, True)
        self.assertEqual(status, 7)
        self.assertEqual(proved[1:], ["20261203T000000Z", "20261202T000000Z"])
        # A failed run prunes nothing.
        self.assertTrue(set(proved) <= set(kept) and set(self.OLD) <= set(kept))

    def test_missing_report_fails(self):
        self.assertNotEqual(self.check(0, False)[0], 0)

    def test_good_run_passes(self):
        self.assertEqual(self.check(0, True)[0], 0)

    def test_failed_run_without_report_keeps_the_capture(self):
        """The orchestrator fails before it makes a folder: no pruning, the previous capture stays."""
        status, _, kept, ran = self.check(1, False, keep="1")
        self.assertTrue(ran)
        self.assertNotEqual(status, 0)
        self.assertEqual(sorted(kept), sorted(self.OLD + ("notes",)))

    def test_failed_run_with_report_keeps_the_capture(self):
        status, _, kept, _ = self.check(1, True, keep="1")
        self.assertEqual(status, 1)
        self.assertTrue(set(self.OLD) <= set(kept))

    def test_only_owned_runs_are_removed(self):
        status, proved, kept, _ = self.check(0, True, keep="1")
        self.assertEqual(status, 0)
        self.assertEqual(len(proved), 1)
        self.assertIn("notes", kept)
        self.assertEqual([k for k in kept if k != "notes"], proved)

    def test_keep_must_be_a_positive_integer(self):
        for keep in ("0", "-1", "x", "1.5", "1000", "18446744073709551616"):
            with self.subTest(keep=keep):
                status, _, kept, ran = self.check(0, True, keep=keep)
                self.assertEqual(status, 2)
                self.assertFalse(ran)
                self.assertEqual(sorted(kept), sorted(self.OLD + ("notes",)))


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
