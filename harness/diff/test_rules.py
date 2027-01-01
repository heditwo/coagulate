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
import datetime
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


def chunk(x: int, z: int, block: int = 0, heightmaps: list | None = None, palette_first: int | None = None,
          fluid_count: int = 0) -> dict:
    """A chunk whose section 0 is filled with block (0 = air). palette_first writes section 0 with a
    4-bit palette [palette_first, block] instead of a single value: the same blocks, other bytes."""
    sections = b""
    for index in range(24):
        state = block if index == 0 else 0
        sections += struct.pack(">hh", 4096 if state else 0, fluid_count if index == 0 else 0)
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


# Released from hold by the self run 20261231T194857Z; their tests start with the rule off.
RELEASED = {"advancement_file_times", "entity_uuids", "light_update_order", "player_tick_counters", "random_place_delay",
            "saved_attribute_order", "unordered_stat_types", "weather_timers", "world_clock_ticks",
            "saved_recipe_book_order", "unordered_chunk_tickets"}


def start_released_off(test):
    canon.DISABLED.update(RELEASED)
    test.addCleanup(canon.DISABLED.difference_update, RELEASED)


def turn_on(test, rule):
    canon.DISABLED.discard(rule)
    canon.PROOF_ENABLED.add(rule)
    test.addCleanup(canon.PROOF_ENABLED.discard, rule)


class RuleTest(unittest.TestCase):
    """One test per rule: assertSame for the ignored-field pair, assertDiffer for the kept-field pair."""

    def setUp(self):
        start_released_off(self)

    def enable_held(self, rule: str) -> None:
        """Self-tests of a held rule run with the rule on, as prove_rules does."""
        turn_on(self, rule)

    def test_held_rules_are_not_applied(self):
        for rule in canon.HELD:
            self.assertFalse(canon.on(rule), rule)

    def test_entity_uuids(self):
        # The cases are in test_entity_uuids.py.
        self.enable_held("entity_uuids")
        state = {}
        reply = "Pig has the following entity data: {UUID: [I; %s]}"
        a = [compare_runs.normalize_output({"kind": "rcon", "input": "data get entity @e[limit=1]",
                                            "output": reply % u}, state) for u in ("1, 2, 3, 4", "5, 6, 7, 8")]
        self.assertEqual(a, [reply.replace("[I; %s]", '"<u1>"'), reply.replace("[I; %s]", '"<u2>"')])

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

    def test_give_keeps_each_stack_in_order(self):
        def events(names):
            return canon.Canonical([canon.Event(0, "s2c", "play", name, payload, i)
                                    for i, (name, payload) in enumerate(names)])

        def stack(slot):
            return [("bundle_delimiter", {}), ("add_entity", slot), ("set_entity_data", slot),
                    ("bundle_delimiter", {}), ("sound", {}), ("container_set_slot", slot)]

        first, second = stack(36), stack(37)
        tail = [("update_advancements", {}), ("set_entity_data", 36), ("set_entity_data", 37)]
        original = first + second + tail
        early = first[:-1] + second[:4] + first[-1:] + second[4:] + tail
        swapped = original.copy()
        swapped[5], swapped[11] = swapped[11], swapped[5]
        for command in ("give Probe stone 65", "/minecraft:give Probe stone 65"):
            steps = [{"kind": "rcon", "input": command}]
            ref = events(original)
            self.same(compare_runs.compare_traces("give", "Probe", ref, events(original), steps))
            for changed in (early, swapped, original[:-2] + original[-2:][::-1]):
                differences = compare_runs.compare_traces("give", "Probe", ref, events(changed), steps)
                self.assertEqual([d["kind"] for d in differences], ["order"])
        self.same(compare_runs.compare_traces("other", "Probe", events(original), events(early),
                                              [{"kind": "rcon", "input": "list"}]))

    def test_order_reports_source_sequences_after_filtering(self):
        def trace(start, names):
            return canon.Canonical([canon.Event(0, "s2c", "play", name, value, start + i)
                                    for i, (name, value) in enumerate(names)])

        steps = [{"kind": "rcon", "input": "give Probe stone 65"}]
        slot, sound = ("container_set_slot", 1), ("sound", 0)
        other = ("container_set_slot", 2)
        for a, b, offset in (([slot, sound], [sound, slot], 0),
                             ([slot, sound, slot], [slot, slot, sound], 1),
                             ([slot, other], [other, slot], 0)):
            left = trace(73, [("set_time", 0), *a])
            right = trace(91, [*b, ("set_time", 0)])
            diff, = compare_runs.compare_traces("give", "Probe", left, right, steps)
            self.assertEqual((diff["java_seq"], diff["coagulate_seq"]), (74 + offset, 91 + offset))

    def test_partial_give_mask_reports_first_sequence_of_each_subset(self):
        def trace(start, values):
            return canon.Canonical([canon.Event(0, "s2c", "play", "container_set_slot", value, start + 3 * i)
                                    for i, value in enumerate(values)])

        ref = trace(73, [0, 1, 2, 3])
        steps = [{"kind": "rcon", "input": "give Probe stone 65"}]
        candidate = compare_runs.compare_traces("give", "Probe", ref, trace(91, [1, 0, 3, 2]), steps)
        for extra, start in (([1, 0, 2, 3], 0), ([0, 1, 3, 2], 2)):
            vanilla = compare_runs.compare_traces("give", "Probe", ref, trace(201, extra), steps)
            kept, masked = compare_runs.mask_vanilla_unstable(candidate, vanilla)
            for rows, index in ((kept, 2 - start), (masked, start)):
                diff, = rows
                self.assertEqual([c[0] for c in diff["cells"]], [index, index + 1])
                self.assertEqual(diff["order_sequences"], [[i, 73 + i * 3, 91 + i * 3] for i in (index, index + 1)])
                self.assertEqual((diff["first_seq"], diff["java_seq"], diff["coagulate_seq"]),
                                 (73 + index * 3, 73 + index * 3, 91 + index * 3))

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
        with mock.patch.object(canon, "DISABLED", {"latency_value"}):
            ca_strict = canon.canonicalize(a, PLAYERS, starts)
            self.assertNotEqual(compare_runs.compare_traces("selftest", "Alice", ca_strict, canon.canonicalize(c, PLAYERS, starts), []), [])
        # A Player Info Update with other actions keeps its step.
        d, e = number(base + [player_info(alice, 0, 0)]), number(base + [player_info(alice, 0, 0)])
        d[-1]["t"], e[-1]["t"] = 0.1, 5.0
        self.assertNotEqual(compare_runs.compare_traces("selftest", "Alice", canon.canonicalize(d, PLAYERS, starts),
                                                        canon.canonicalize(e, PLAYERS, starts), []), [])

    def test_latency_value(self):
        alice, bob = offline_uuid("Alice"), offline_uuid("Bob")

        def latency(player, value: int) -> dict:
            return frame("play", "s2c", "player_info_update", bytes([0x10]) + encode_varint(1) + player.bytes
                         + encode_varint(value))
        base = session()
        self.same(trace_diffs(base + [latency(alice, 1)], base + [latency(alice, 24)]))
        self.differ(trace_diffs(base + [latency(alice, 1)], base + [latency(bob, 1)]))
        self.differ(trace_diffs(base + [player_info(alice, 0, 3)], base + [player_info(alice, 0, 250)]))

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
        with mock.patch.object(canon, "DISABLED", {"chunk_order"}):
            swapped = trace_diffs(base + [chunk(0, 0), chunk(1, 0)], base + [chunk(1, 0), chunk(0, 0)])
            self.assertTrue(any(d["field"] == "chunk order" for d in swapped))

    def test_repeated_chunk_reports_each_changed_part_once(self):
        base = session() + [center(0, 0)]
        reference = base + [chunk(0, 0), chunk(0, 0), chunk(0, 0)]
        candidate = base + [chunk(0, 0, block=1), chunk(0, 0, heightmaps=[(1, 7)]), chunk(0, 0, block=2)]
        diffs = trace_diffs(reference, candidate)
        self.assertEqual([(d["field"], d["coords"]) for d in diffs],
                         [("bytes:heightmaps", [[0, 0]]), ("bytes:sections", [[0, 0]])])

    def test_section_examples_separate_counts_values_and_encoding(self):
        base = session() + [center(0, 0)]
        a = chunk(0, 0, block=1, palette_first=5, fluid_count=1)
        b = chunk(0, 0, block=1)
        diff, = trace_diffs(base + [a, b], base + [b, chunk(0, 0)])
        self.assertEqual(diff["field"], "bytes:sections")
        first, second = diff["sections"]
        self.assertEqual(first["section_y"], -4)
        self.assertEqual(first["blocks"], "encoding")
        self.assertEqual(first["fluid_count"], {"java": 1, "coagulate": 0})
        self.assertNotIn("block_count", first)
        self.assertNotIn("biomes", first)
        self.assertEqual(second["blocks"], "values")
        self.assertEqual(second["block_count"], {"java": 4096, "coagulate": 0})
        self.assertLess(first["java_seq"], second["java_seq"])
        self.assertLess(first["coagulate_seq"], second["coagulate_seq"])
        repeated, = trace_diffs(base + [a] * 6, base + [b] * 6)
        self.assertEqual(len(repeated["sections"]), 5)

    def test_partial_packet_mask_keeps_only_matching_chunk_examples(self):
        base = session() + [center(0, 0)]
        reference = base + [chunk(0, 0), chunk(1, 0)]
        vanilla = trace_diffs(reference, base + [chunk(0, 0, block=1), chunk(1, 0)])
        candidate = trace_diffs(reference, base + [chunk(0, 0, block=1), chunk(1, 0, block=2)])
        kept, masked = compare_runs.mask_vanilla_unstable(candidate, vanilla)
        for rows, x in ((kept, 1), (masked, 0)):
            diff, = rows
            self.assertEqual(diff["count"], 1)
            self.assertEqual(diff["coords"], [[x, 0]])
            self.assertEqual(diff["examples"], [f"{x},0"])
            self.assertEqual([s["chunk"] for s in diff["sections"]], [[x, 0]])
        self.assertEqual(candidate[0]["coords"], [[0, 0], [1, 0]])

    def test_light_mask_examples_preserve_byte_differences(self):
        base = session() + [center(0, 0)]
        empty = bytes([0, 0, 1, 1, 0, 0, 0])
        array = bytes([1, 1, 0, 0, 0, 1]) + encode_varint(2048) + bytes(2048) + b"\x00"

        def packet(data):
            row = chunk(0, 0)
            row["hex"] = row["hex"][:-12] + data.hex()
            return row

        diff, = trace_diffs(base + [packet(empty)], base + [packet(array)])
        self.assertEqual(diff["field"], "bytes:light")
        example, = diff["light_masks"]
        self.assertEqual((example["chunk"], example["section_y"], example["light"]), ([0, 0], -5, "sky"))
        self.assertEqual((example["java"], example["coagulate"]), ("empty", "array"))
        other = array[:-2] + b"\x01\x00"
        changed, = trace_diffs(base + [packet(array)], base + [packet(other)])
        self.assertEqual(changed["field"], "bytes:light")
        self.assertNotIn("light_masks", changed)

        def update(data):
            return frame("play", "s2c", "light_update", bytes(2) + data)

        block = bytes([0, 0, 0, 1, 6, 0, 0])
        repeated, = trace_diffs(base + [update(empty), update(block)], base + [update(empty), update(bytes(6))])
        self.assertEqual([(d["section_y"], d["light"], d["java"], d["coagulate"]) for d in repeated["light_masks"]],
                         [(-4, "block", "empty", "absent"), (-3, "block", "empty", "absent")])

    def test_chunk_broadcast_units(self):
        def update(x, value):
            body = encode_varint(x) + encode_varint(0) + b"\x00\x01\x01"
            body += b"\x00\x00\x00\x01" + encode_varint(2048) + bytes([value]) * 2048
            return frame("play", "s2c", "light_update", body)

        def block(x, state):
            position = ((x * 16) & 0x3FFFFFF) << 38 | 64
            return frame("play", "s2c", "block_update", struct.pack(">q", position) + encode_varint(state))

        base = session() + [center(0, 0), chunk(0, 0)]
        a, b, placed = update(0, 1), update(1, 2), block(0, 1)
        self.same(trace_diffs(base + [a, placed, b], base + [placed, b, a]))
        self.same(trace_diffs(base + [a, b, placed], base + [placed, a, b]))
        # The packets and their contents stay: another chunk, another state or a missing packet differ.
        self.differ(trace_diffs(base + [a, placed, b], base + [placed, update(2, 2), a]))
        self.differ(trace_diffs(base + [a, placed, b], base + [block(0, 2), b, a]))
        self.differ(trace_diffs(base + [a, placed, b], base + [placed, a]))
        # A dropped frame (keep-alive) does not split the run (reviewer #7666).
        alive = frame("play", "s2c", "keep_alive", struct.pack(">q", 7))
        self.same(trace_diffs(base + [a, alive, placed, b], base + [placed, b, a]))
        # A packet of another kind between them still splits the run.
        self.differ(trace_diffs(base + [a, placed, center(1, 0), b], base + [b, placed, center(1, 0), a]))

    def test_light_update_order(self):
        self.enterContext(mock.patch.object(canon, "DISABLED", canon.DISABLED | {"chunk_broadcast_units"}))

        def update(x, value):
            body = encode_varint(x) + encode_varint(0) + b"\x00\x01\x01"
            body += b"\x00\x00\x00\x01" + encode_varint(2048) + bytes([value]) * 2048
            return frame("play", "s2c", "light_update", body)

        base = session() + [center(0, 0)]
        first, second, changed = update(0, 1), update(1, 2), update(0, 3)
        self.same(trace_diffs(base + [first, second], base + [first, second]))
        swapped = trace_diffs(base + [first, second], base + [second, first])
        self.assertEqual([d["field"] for d in swapped], ["chunk order"])
        repeated = trace_diffs(base + [first, changed], base + [changed, first])
        self.assertEqual([d["field"] for d in repeated], ["bytes:bytes"])

        def check_boundaries():
            boundary = center(1, 0)
            for left, right in (([boundary, first, second], [second, first, boundary]),
                                ([boundary, first, second], [first, second, boundary]),
                                ([first, second, boundary], [first, boundary, second])):
                mismatches = trace_diffs(base + left, base + right)
                self.assertTrue(any(d["field"] == "chunk order" for d in mismatches))

        check_boundaries()
        self.enable_held("light_update_order")
        check_boundaries()
        self.same(trace_diffs(base + [first, second], base + [second, first]))
        self.differ(trace_diffs(base + [first, second], base + [second, changed]))
        self.differ(trace_diffs(base + [first, second], base + [second]))
        self.differ(trace_diffs(base + [first, second], base + [second, first, update(0, 1)]))
        self.differ(trace_diffs(base + [first, changed], base + [changed, first]))
        self.differ(trace_diffs(base + [first, center(1, 0), second], base + [second, center(1, 0), first]))
        self.differ(trace_diffs(base + [first, second, changed], base + [second, first, changed]))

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

    def test_play_tag_reload(self):
        def reload_tags(ids):
            return dict(tags(["minecraft:a"], {"minecraft:a": ids}), state="play")

        self.same(trace_diffs([reload_tags([1, 2])], [reload_tags([2, 1])]))
        self.differ(trace_diffs([reload_tags([1, 2])], [reload_tags([1, 3])]))
        malformed = frame("play", "s2c", "update_tags", b"\x01")
        result = canon.canonicalize(number([malformed]), PLAYERS)
        self.assertIn("play/update_tags: decode error", result.problems[0])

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
            planned = {"rcon": command} if command else {"join": "Alice"}
            with open(os.path.join(folder, "scenario.json"), "w") as handle:
                json.dump(dict({"prelude": [], "steps": [planned]}, **(definition or {})), handle)
            for lane, pitches in zip(("java-ref", "coagulate"), lanes):
                os.makedirs(os.path.join(folder, lane, "traces"))
                step = {"step": 0, "phase": "steps", "kind": "rcon" if command else "join",
                        "input": command or "Alice", "start": 0.0, "output": "ok"}
                with open(os.path.join(folder, lane, "result.json"), "w") as handle:
                    json.dump({"scenario": name, "server": "java-ref", "steps": [step],
                               "bots": {"Alice": {"errors": []}}}, handle)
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
            # A lane that is not exactly the plan gives no evidence either.
            run(root, "offplan", ([(pickup, 1.2)], [(pickup, 0.9)]))
            path = os.path.join(root, "offplan", "coagulate", "result.json")
            with open(path) as handle:
                off = json.load(handle)
            off["steps"][0]["input"] = "Bob"
            with open(path, "w") as handle:
                json.dump(off, handle)
            missing = []
            self.assertEqual(prove_rules.random_pitch_sounds([os.path.join(root)], missing) - {pickup}, set())
            self.assertTrue(any("offplan" in m and "not the plan" in m for m in missing), missing)
            off["steps"][0]["input"] = "Alice"
            off["server"] = "coagulate"
            with open(path, "w") as handle:
                json.dump(off, handle)
            missing = []
            self.assertEqual(prove_rules.random_pitch_sounds([root], missing), set())
            self.assertTrue(any("invalid vanilla result" in m for m in missing))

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

    def test_client_chat_signature(self):
        def sent(timestamp: int, salt: int, signature: int, checksum: int, text: str = "hi") -> dict:
            body = encode_string(text) + struct.pack(">qq", timestamp, salt) + b"\x01" + bytes([signature]) * 256
            body += encode_varint(0) + b"\x00\x00\x00" + bytes([checksum])
            return frame("play", "c2s", "chat", body)

        def echo(timestamp: int, salt: int, signature: int, text: str = "hi") -> dict:
            body = encode_varint(0) + uuidlib.UUID(int=0).bytes + encode_varint(0) + b"\x01" + bytes([signature]) * 256
            body += encode_string(text) + struct.pack(">qq", timestamp, salt) + encode_varint(0) + b"\x00"
            body += encode_varint(0) + encode_varint(1) + b"\x00" + b"\x00"
            return frame("play", "s2c", "player_chat", body)

        def diffs(a, b):
            ca = canon.canonicalize(number(session() + a), PLAYERS, real_client=True)
            cb = canon.canonicalize(number(session() + b), PLAYERS, real_client=True)
            return compare_runs.compare_traces("selftest", "Alice", ca, cb, [])

        self.same(diffs([sent(1, 2, 3, 4), echo(1, 2, 3)], [sent(9, 8, 7, 6), echo(9, 8, 7)]))
        # The echo must carry the client's own values.
        self.differ(diffs([sent(1, 2, 3, 4), echo(1, 2, 3)], [sent(9, 8, 7, 6), echo(9, 5, 7)]))
        self.differ(diffs([sent(1, 2, 3, 4, "a"), echo(1, 2, 3, "a")], [sent(9, 8, 7, 6, "b"), echo(9, 8, 7, "b")]))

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
        self.enable_held("respawn_head_yaw")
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
        self.enable_held("unordered_game_rule_values")
        def values(pairs: list) -> dict:
            body = encode_varint(len(pairs)) + b"".join(encode_string(k) + encode_string(v) for k, v in pairs)
            return frame("play", "s2c", "game_rule_values", body)
        base = session()
        a = [("minecraft:mob_drops", "true"), ("minecraft:tnt_explodes", "true")]
        self.same(trace_diffs(base + [values(a)], base + [values(a[::-1])]))
        self.differ(trace_diffs(base + [values(a)], base + [values([a[0], ("minecraft:tnt_explodes", "false")])]))
        twice = [("minecraft:mob_drops", "true"), ("minecraft:mob_drops", "false")]
        self.differ(trace_diffs(base + [values(twice)], base + [values(twice[::-1])]))

    def test_unordered_item_enchantments(self):
        sort = canon._sorted_enchantments
        stack = (1, 1, ("minecraft:damage", 3), ("minecraft:enchantments", ((40, 1), (8, 2))))
        swapped = (1, 1, ("minecraft:damage", 3), ("minecraft:enchantments", ((8, 2), (40, 1))))
        packet = {"window": 1, "slots": [stack, None], "carried": None}
        self.assertEqual(sort(packet), {"window": 1, "slots": [sort(swapped), None], "carried": None})
        self.assertEqual(sort(("minecraft:stored_enchantments", ((40, 1), (8, 2)))),
                         ("minecraft:stored_enchantments", ((8, 2), (40, 1))))
        self.assertNotEqual(sort(stack), sort((1, 1, ("minecraft:damage", 3), ("minecraft:enchantments", ((8, 3), (40, 1))))))
        self.assertEqual(sort(("minecraft:custom_name", ((40, 1), (8, 2)))), ("minecraft:custom_name", ((40, 1), (8, 2))))

    def test_unordered_rcon_attributes(self):
        self.enable_held("unordered_rcon_attributes")
        cat = "Cat has the following entity data: "
        speed = '{id: "minecraft:movement_speed", base: 0.30000001192092896d}'
        follow = ('{id: "minecraft:follow_range", modifiers: [{amount: -0.03d, id: "minecraft:random_spawn_bonus", '
                  'operation: "add_multiplied_base"}, {amount: 1.0d, id: "minecraft:b", operation: "add_value"}], base: 16.0d}')
        follow_swapped = ('{id: "minecraft:follow_range", modifiers: [{amount: 1.0d, id: "minecraft:b", operation: '
                          '"add_value"}, {amount: -0.03d, id: "minecraft:random_spawn_bonus", operation: "add_multiplied_base"}], '
                          'base: 16.0d}')
        toughness = '{id: "minecraft:armor_toughness", base: 0.0d}'
        command = "data get entity @e[type=minecraft:cat,limit=1] attributes"

        def listed(*items):
            return cat + "[" + ", ".join(items) + "]"
        self.same(step_diffs([(command, listed(speed, follow, toughness))],
                             [(command, listed(toughness, follow, speed))]))
        for chain in ("execute as Alice run ", "execute as Alice run execute at @s run "):
            self.same(step_diffs([(chain + command, listed(speed, toughness))], [(chain + command, listed(toughness, speed))]))
        whole = "data get entity @e[type=minecraft:cat,limit=1]"
        self.same(step_diffs([(whole, cat + "{Health: 10.0f, attributes: [" + speed + ", " + toughness + "]}")],
                             [(whole, cat + "{Health: 10.0f, attributes: [" + toughness + ", " + speed + "]}")]))
        # Modifier order has no vanilla evidence: it stays strict.
        self.differ(step_diffs([(command, listed(follow))], [(command, listed(follow_swapped))]))
        # Values, multiplicity, element text, the separator and other keys and paths are compared exactly.
        self.differ(step_diffs([(command, listed(speed, toughness))], [(command, listed(toughness, speed.replace("0.3", "0.4")))]))
        self.differ(step_diffs([(command, listed(speed, speed, toughness))], [(command, listed(toughness, speed, speed))]))
        self.differ(step_diffs([(command, listed(speed, toughness))], [(command, cat + "[" + toughness + "," + speed + "]")]))
        self.differ(step_diffs([(command, listed(speed, toughness))], [(command, listed(speed))]))
        self.differ(step_diffs([(whole, cat + "{Health: 10.0f, attributes: []}")], [(whole, cat + "{attributes: [], Health: 10.0f}")]))
        other = "data get entity @e[type=minecraft:cat,limit=1] Pos"
        self.differ(step_diffs([(other, cat + "[1.0d, 2.0d]")], [(other, cat + "[2.0d, 1.0d]")]))
        # Only real data commands, and only lists of valid attribute compounds (reviewer #192).
        numbers = ("Alice has the following entity data: [2, 1]", "Alice has the following entity data: [1, 2]")
        for text in ("data get entity @s attributes", "say run data get entity @s attributes",
                     "tellraw @a run data get entity @s attributes", "execute as @s run say run data get entity @s attributes"):
            self.differ(step_diffs([(text, numbers[0])], [(text, numbers[1])]))
        for a, b in (('{id: "minecraft:a"}', '{id: "minecraft:b", extra: 1b}'), ('{base: 1.0d}', '{id: "minecraft:b"}'),
                     ('{id: "minecraft:a", base: 1.0d}', '{id: "minecraft:a", base: 2.0d}'), ('{id: 3}', '{id: "minecraft:b"}'),
                     ('{id: "minecraft:a", base: "oops"}', '{id: "minecraft:b"}'),
                     ('{id: "minecraft:a", modifiers: [1, 2]}', '{id: "minecraft:b"}'),
                     ('{id: "minecraft:a", modifiers: [{id: "minecraft:m", amount: 1.0d, operation: "x"}]}', '{id: "minecraft:b"}'),
                     ('{id: "minecraft:a", base: 1.0f}', '{id: "minecraft:b"}')):
            self.differ(step_diffs([(command, listed(a, b))], [(command, listed(b, a))]))
        canon.PROOF_ENABLED.discard("unordered_rcon_attributes")
        self.differ(step_diffs([(command, listed(speed, toughness))], [(command, listed(toughness, speed))]))

    def test_unordered_rcon_attributes_survives_bad_text(self):
        self.enable_held("unordered_rcon_attributes")
        command = "data get entity Alice attributes"
        for data in ('[{id: "a]", base: 1.0d}, {id: "b"}]', "[{]", "[", '["unterminated]', "[}]", "{attributes: [[}]"):
            text = "Alice has the following entity data: " + data
            self.assertIsInstance(canon.rcon_entity_data(command, text), str)
            self.assertIsInstance(canon.rcon_entity_data("data get entity Alice", text), str)

    def test_step_boundary_shift(self):
        self.enable_held("step_boundary_shift")
        epoch = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
        starts = [epoch + 10 * i for i in range(5)]

        def steps(times=(5, 5, 5, 5, 5), commands=("tick freeze", "data get entity Alice Pos", "data get entity Alice Inventory",
                                                   "data get entity Alice Pos", "list")):
            return [{"step": i, "kind": "rcon", "input": c, "start": starts[i], "end_game_time": f"The game time is {t} tick(s)"}
                    for i, (c, t) in enumerate(zip(commands, times))]
        move = frame("play", "s2c", "move_entity_pos", encode_varint(2) + struct.pack(">hhh?", 3, 2, 0, False))

        def diffs(at_a, at_b, steps_a=None, steps_b=None, packet=move, packet_b=None):
            a = canon.canonicalize(number(session() + [dict(packet, t=at_a)]), PLAYERS, starts)
            b = canon.canonicalize(number(session() + [dict(packet_b or packet, t=at_b)]), PLAYERS, starts)
            return compare_runs.compare_traces("selftest", "Alice", a, b, steps_a or steps(), None, steps_b or steps())
        # Testsuite #800: the same packet just before the boundary after step 2 in one lane, after it in the other.
        self.same(diffs(29.9, 30.1))
        self.same(diffs(30.1, 29.9))
        # Kept: two steps away, a changed payload, a game tick in one lane, a step that is not read-only, other packets.
        self.differ(diffs(29.9, 40.1))
        self.differ(diffs(29.9, 30.1, packet_b=frame("play", "s2c", "move_entity_pos", encode_varint(2) + struct.pack(">hhh?", 3, 3, 0, False))))
        self.differ(diffs(29.9, 30.1, steps_b=steps(times=(5, 5, 5, 6, 6))))
        self.differ(diffs(29.9, 30.1, steps_a=steps(commands=("tick freeze", "data get entity Alice Pos", "setblock 1 -60 1 stone",
                                                              "data get entity Alice Pos", "list"))))
        # Reviewer #933: execute chains can change the world, so their boundaries are not quiet.
        for chain in ("execute if entity @a run setblock 0 64 0 stone", "execute unless entity @e[type=pig] run summon pig"):
            self.differ(diffs(29.9, 30.1, steps_a=steps(commands=("tick freeze", "data get entity Alice Pos", chain,
                                                                  "data get entity Alice Pos", "list"))))
        # Reviewer #935: equal malformed clocks are not a quiet boundary.
        for bad in ("", "Unknown or incomplete command, see below for error", "The time is 5"):
            self.differ(diffs(29.9, 30.1, steps_a=steps(times=(bad, bad, bad, bad, bad))))
        chat = frame("play", "s2c", "game_event", bytes([3]) + struct.pack(">f", 0.0))
        self.differ(diffs(29.9, 30.1, packet=chat))
        canon.PROOF_ENABLED.discard("step_boundary_shift")
        self.differ(diffs(29.9, 30.1))

    def test_real_client_cadence(self):

        def move(name, *values):
            layout = {"move_player_pos": ">dddB", "move_player_pos_rot": ">dddffB", "move_player_rot": ">ffB",
                      "move_player_status_only": ">B"}[name]
            return frame("play", "c2s", name, struct.pack(layout, *values))
        tick = frame("play", "c2s", "client_tick_end", b"")
        base = session()

        def diffs(a, b, real=True):
            ca = canon.canonicalize(number(base + a), PLAYERS, real_client=real)
            cb = canon.canonicalize(number(base + b), PLAYERS, real_client=real)
            return compare_runs.compare_traces("selftest", "Alice", ca, cb, [])
        here = move("move_player_pos_rot", 0.5, -60.0, 0.5, 0.0, 30.0, 1)
        there = move("move_player_pos", 1.5, -60.0, 0.5, 1)
        # Repeats of the same state and Client Tick End counts follow the client's frames.
        self.same(diffs([here, tick, tick, here, tick, there], [tick, here, tick, there, there, move("move_player_status_only", 1)]))
        # Every change is kept: position, rotation, flags, and the order of changes.
        self.differ(diffs([here, there], [here, move("move_player_pos", 1.5, -60.0, 0.75, 1)]))
        self.differ(diffs([here], [here, move("move_player_rot", 10.0, 30.0, 1)]))
        self.differ(diffs([here], [here, move("move_player_status_only", 0)]))
        self.differ(diffs([here, there], [there, here]))
        self.differ(diffs([here, frame("play", "c2s", "swing", b"\x00")], [here]))
        # Bot traces are unchanged.
        self.differ(diffs([here, here], [here], real=False))
        self.differ(diffs([tick, here], [here], real=False))
        # A Client Tick End with a payload is kept; movement fields compare by exact bytes (+0.0 is not -0.0).
        self.differ(diffs([frame("play", "c2s", "client_tick_end", b"X")], []))
        zero = move("move_player_pos", 0.0, -60.0, 0.5, 1)
        self.differ(diffs([zero, move("move_player_pos", -0.0, -60.0, 0.5, 1)], [zero]))
        # A short packet is a trace problem, not a state.
        self.differ(diffs([frame("play", "c2s", "move_player_pos", b"\x00" * 5)], []))
        with mock.patch.object(canon, "DISABLED", {"real_client_cadence"}):
            self.differ(diffs([here, here], [here]))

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

    def test_game_time_range_before_normalization(self):
        from harness.diff import plan

        for value in (-(1 << 63), -1, 0, 1, (1 << 63) - 1):
            self.assertEqual(plan.game_time(f"The game time is {value} tick(s)"), value)
        for value in ("-9223372036854775809", "9223372036854775808", "0" * 5000, "-0", "001", "+1", "１９"):
            reply = f"The game time is {value} tick(s)"
            state = {}
            step = {"kind": "rcon", "input": "time query gametime", "output": reply}
            self.assertEqual(compare_runs.normalize_output(step, state), reply)
            self.assertEqual(state, {})
            both = [("time query gametime", reply)]
            failures = step_diffs(both, both)
            self.assertEqual([d["server"] for d in failures if d["kind"] == "run"], ["java-ref", "coagulate"])

    def test_game_time_base(self):
        q = "time query gametime"
        self.same(step_diffs([(q, "The game time is 40 tick(s)"), (q, "The game time is 50 tick(s)")],
                             [(q, "The game time is 900 tick(s)"), (q, "The game time is 910 tick(s)")]))
        self.differ(step_diffs([(q, "The game time is 40 tick(s)"), (q, "The game time is 50 tick(s)")],
                               [(q, "The game time is 900 tick(s)"), (q, "The game time is 911 tick(s)")]))


# World files -----------------------------------------------------------------------------------

def nbt_payload(value) -> tuple[int, bytes]:
    if isinstance(value, bytes):
        return 7, struct.pack(">i", len(value)) + value
    if isinstance(value, tuple) and value[0] == "byte":
        return 1, struct.pack(">b", value[1])
    if isinstance(value, tuple) and value[0] == "long":
        return 4, struct.pack(">q", value[1])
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
    return {"DataVersion": 5141, "xPos": x, "zPos": z, "yPos": -4, "status": status,
            "LastUpdate": ("long", last_update), "InhabitedTime": ("long", last_update),
            "sections": sections, "block_entities": [], "Heightmaps": {}}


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
    LEVEL = {"spawn": {"pos": [0, -59, 0]}, "LastPlayed": ("long", 1), "Time": ("long", 5)}

    def setUp(self):
        start_released_off(self)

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

    def test_single_state_keeps_saved_encoding_and_validates_packed_indices(self):
        from harness.diff import anvil

        state = {"id": "test:block", "properties": {"b": "2", "a": "1"}}
        container = {"palette": [state]}
        chunk = {"sections": [{"Y": -1, "block_states": container}]}
        for words in (None, [0] * 256):
            if words is not None:
                container["data"] = words
            decoded = worlddiff.canonical_chunk(chunk)
            self.assertEqual(decoded["blocks/-1"], ["test:block[a=1,b=2]"] * 4096)
            self.assertEqual(decoded["block_encoding/-1"], container)
        container["data"][-1] = 1 << 60
        with self.assertRaisesRegex(anvil.AnvilError, "palette index"):
            worlddiff.canonical_chunk(chunk)

    def test_masked_block_does_not_hide_unseen_encoding(self):
        palette = ["minecraft:stone", "minecraft:dirt"]
        for y in (-4, 0, 15):
            def chunk(names, indices):
                return {(0, 0): chunk_nbt(0, 0, [section(y, names, indices)])}

            indices = [1] + [0] * 4095
            reference = chunk(palette, indices)
            for offset in (1, 15, 16, 255, 256, 4095):
                with self.subTest(y=y, offset=offset):
                    changed = indices.copy()
                    changed[offset] = 1
                    second = chunk(palette, changed)
                    reordered = chunk(palette[::-1], [1 - index for index in changed])
                    vanilla = self.compare(reference, second)
                    kept, masked = compare_runs.mask_vanilla_unstable(self.compare(reference, reordered), vanilla)
                    self.assertIn("blocks", {d["field"] for d in masked})
                    fields = {d["field"] for d in kept}
                    self.assertTrue({"block_encoding", "sections/*/block_states/palette/*",
                                     "sections/*/block_states/data"} <= fields)
                    self.assertNotIn("blocks", fields)

    def test_biome_encoding_and_decoded_values_are_independent(self):
        def chunk(palette, words, extra=1):
            biomes = {"palette": palette, "data": ("longs", words), "extra": extra}
            return {(0, 0): chunk_nbt(0, 0, [{"Y": 0, "biomes": biomes}])}

        palette = ["minecraft:plains", "minecraft:desert"]
        words = [0, -1] * 32
        original = chunk(palette, words)
        self.assertEqual(self.compare(original, original), [])
        for other, field in ((chunk(palette[::-1], [~v for v in words]), "sections/*/biomes/palette/*"),
                             (chunk(palette, words, 2), "sections/*/biomes/extra")):
            for a, b in ((original, other), (other, original)):
                fields = {d["field"] for d in self.compare(a, b)}
                self.assertIn("biome_encoding", fields)
                self.assertIn(field, fields)
                self.assertNotIn("biomes", fields)
        changed = chunk(palette, [1, *words[1:]])
        fields = {d["field"] for d in self.compare(original, changed)}
        self.assertTrue({"biomes", "biome_encoding", "sections/*/biomes/data"} <= fields)

    def test_world_tag_types(self):
        """A number of another width (Byte for Int) is a difference even when the value is the same, also in a
        block entity list whose order is free in the value comparison."""
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        self.assertEqual(self.compare({(0, 0): dict(same, isLightOn=True)}, {(0, 0): dict(same, isLightOn=True)}), [])
        diffs = self.compare({(0, 0): dict(same, isLightOn=1)}, {(0, 0): dict(same, isLightOn=True)})
        self.assertEqual([(d["key"], d["field"]) for d in diffs], [("chunk typed value", "isLightOn")])
        chest = {"id": "minecraft:chest", "x": 1, "y": -60, "z": 1, "keepPacked": False}
        sign = {"id": "minecraft:sign", "x": 2, "y": -60, "z": 1, "keepPacked": False}
        swapped = dict(chest, keepPacked=0)
        diffs = self.compare({(0, 0): dict(same, block_entities=[chest, sign])}, {(0, 0): dict(same, block_entities=[sign, swapped])})
        # The tag type check ignores the order (the order itself is rule unordered_chunk_lists).
        self.assertIn(("chunk typed value", "block_entities/*/keepPacked"), [(d["key"], d["field"]) for d in diffs])

    def test_world_tag_key_order(self):
        """Vanilla writes each compound in its HashMap order: a block entity with the same keys in another
        order is a difference (reviewer #7437)."""
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        chest = {"id": "minecraft:chest", "x": 1, "y": -60, "z": 1, "keepPacked": False}
        moved = {"x": 1, "y": -60, "z": 1, "keepPacked": False, "id": "minecraft:chest"}
        self.assertEqual(self.compare({(0, 0): dict(same, block_entities=[chest])}, {(0, 0): dict(same, block_entities=[chest])}), [])
        diffs = self.compare({(0, 0): dict(same, block_entities=[chest])}, {(0, 0): dict(same, block_entities=[moved])})
        self.assertEqual([(d["key"], d["field"]) for d in diffs], [("chunk typed value", "block_entities/*/keys")])

    def test_world_tag_types_per_entry(self):
        """Reviewer #333: mixed widths in several entries are compared entry by entry, with multiplicity."""
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        chests = lambda *packed: [{"id": "minecraft:chest", "x": i, "y": -60, "z": 1, "keepPacked": p} for i, p in enumerate(packed)]
        for a, b in (((False, 0), (0, False)), ((False, False, 0), (False, 0, 0))):
            diffs = self.compare({(0, 0): dict(same, block_entities=chests(*a))}, {(0, 0): dict(same, block_entities=chests(*b))})
            self.assertIn("block_entities/*/keepPacked", [d["field"] for d in diffs if d["key"] == "chunk typed value"], (a, b))
        canon.PROOF_ENABLED.add("unordered_chunk_lists")
        self.addCleanup(canon.PROOF_ENABLED.discard, "unordered_chunk_lists")
        diffs = self.compare({(0, 0): dict(same, block_entities=chests(False, 0))}, {(0, 0): dict(same, block_entities=chests(0, False))})
        self.assertNotEqual(diffs, [])

    def test_chunk_mask_keeps_literal_slashes_distinct_from_nested_tags(self):
        chunk = chunk_nbt(0, 0, [self.STONE_GRASS]) | {"a/b": 1, "a": {"b": 1}}
        reference = {(0, 0): chunk}
        vanilla = self.compare(reference, {(0, 0): chunk | {"a/b": True}})
        candidate = self.compare(reference, {(0, 0): chunk | {"a": {"b": True}}})
        kept, masked = compare_runs.mask_vanilla_unstable(candidate, vanilla)
        self.assertEqual(masked, [])
        self.assertEqual(kept[0]["cells"][0][0], [0, 0, ["a", "b"]])
        self.assertEqual(vanilla[0]["cells"][0][0], [0, 0, ["a/b"]])
        self.assertEqual(compare_runs.mask_vanilla_unstable(vanilla, vanilla)[0], [])

    def test_world_tag_types_empty_lists(self):
        """The element tag of a list is compared also when a list is empty (an empty list is written with
        End or with an element type, and vanilla's choice is compared like any other tag)."""
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        tick = {"i": "minecraft:lava", "p": 0, "t": 0, "x": 1, "y": -60, "z": 1}
        diffs = self.compare({(0, 0): dict(same, fluid_ticks=[])}, {(0, 0): dict(same, fluid_ticks=[tick])})
        self.assertEqual({d["key"] for d in diffs}, {"chunk", "chunk typed value"})
        self.assertIn("fluid_ticks/element", [d["field"] for d in diffs])
        # Reviewer #454: two empty lists that differ only in their element tag (End against Compound).
        import zlib
        def region_world(folder, element):
            region = os.path.join(folder, "dimensions", "minecraft", "overworld", "region")
            os.makedirs(region)
            body = named_nbt({k: v for k, v in same.items() if k != "fluid_ticks"})[:-1] \
                + b"\x09" + struct.pack(">H", 11) + b"fluid_ticks" + bytes([element]) + struct.pack(">i", 0) + b"\x00"
            payload = zlib.compress(body)
            data = struct.pack(">iB", len(payload) + 1, 2) + payload
            data += b"\x00" * (-len(data) % 4096)
            header = bytearray(8192)
            header[0:4] = struct.pack(">I", (2 << 8) | (len(data) // 4096))
            with open(os.path.join(region, "r.0.0.mca"), "wb") as handle:
                handle.write(bytes(header) + data)
            with open(os.path.join(folder, "level.dat"), "wb") as handle:
                handle.write(gzip.compress(named_nbt({"Data": self.LEVEL})))
        with tempfile.TemporaryDirectory() as root:
            end, compound = os.path.join(root, "end"), os.path.join(root, "compound")
            region_world(end, 0)
            region_world(compound, 10)
            diffs = worlddiff.compare_worlds("selftest", end, compound)
        self.assertEqual([(d["key"], d["field"]) for d in diffs], [("chunk typed value", "fluid_ticks/element")])

    def test_empty_list_tag_survives_value_mask(self):
        """Reviewer #458: a full Compound list in java-ref, an empty End list in another vanilla run and an
        empty Int list in Coagulate: the element tag difference stays after masking; an empty End list in
        Coagulate is fully masked."""
        import zlib
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        tick = {"i": "minecraft:lava", "p": 0, "t": 0, "x": 1, "y": -60, "z": 1}
        def world(folder, element=None):
            if element is None:
                write_world(folder, {(0, 0): dict(same, fluid_ticks=[tick])}, self.LEVEL)
                return
            write_world(folder, {}, self.LEVEL)
            body = named_nbt({k: v for k, v in same.items() if k != "fluid_ticks"})[:-1] \
                + b"\x09" + struct.pack(">H", 11) + b"fluid_ticks" + bytes([element]) + struct.pack(">i", 0) + b"\x00"
            payload = zlib.compress(body)
            data = struct.pack(">iB", len(payload) + 1, 2) + payload
            data += b"\x00" * (-len(data) % 4096)
            header = bytearray(8192)
            header[0:4] = struct.pack(">I", (2 << 8) | (len(data) // 4096))
            with open(os.path.join(folder, "dimensions", "minecraft", "overworld", "region", "r.0.0.mca"), "wb") as handle:
                handle.write(bytes(header) + data)
        with tempfile.TemporaryDirectory() as root:
            folders = {name: os.path.join(root, name) for name in ("ref", "vanilla2", "int", "end", "compound")}
            world(folders["ref"])
            world(folders["vanilla2"], 0)
            world(folders["int"], 3)
            world(folders["end"], 0)
            world(folders["compound"], 10)
            vanilla = worlddiff.compare_worlds("selftest", folders["ref"], folders["vanilla2"])
            for d in vanilla:
                d["lane"] = "java-ref-2"
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["int"]), vanilla)
            self.assertEqual([d["key"] for d in kept], ["chunk typed value"])
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["end"]), vanilla)
            self.assertEqual(kept, [])
            # Reviewer #468: an empty Compound list was written by no lane (java-ref: full Compound, the
            # other run: empty End), so it stays.
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["compound"]), vanilla)
            self.assertEqual([d["key"] for d in kept], ["chunk typed value"])

    def test_new_field_type_survives_value_mask(self):
        """Reviewer #482: java-ref has no fluid tick, the other vanilla run has one with p as Int 1, and
        Coagulate has the same tick with p as Byte 1. The typed value of the new field stays; an Int 1
        candidate is fully masked."""
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        tick = {"i": "minecraft:lava", "p": 1, "t": 0, "x": 1, "y": -60, "z": 1}
        with tempfile.TemporaryDirectory() as root:
            folders = {}
            for name, ticks in (("ref", []), ("vanilla2", [tick]), ("byte", [dict(tick, p=True)]), ("int", [dict(tick)])):
                folders[name] = os.path.join(root, name)
                write_world(folders[name], {(0, 0): dict(same, fluid_ticks=ticks)}, self.LEVEL)
            vanilla = worlddiff.compare_worlds("selftest", folders["ref"], folders["vanilla2"])
            for d in vanilla:
                d["lane"] = "java-ref-2"
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["byte"]), vanilla)
            self.assertEqual([(d["key"], d["field"]) for d in kept], [("chunk typed value", "fluid_ticks/*/p")])
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["int"]), vanilla)
            self.assertEqual(kept, [])

    def test_world_tag_type_survives_value_mask(self):
        """Reviewer #452: Byte 0 in java-ref, Byte 1 in another vanilla run and Int 1 in Coagulate. The value
        cell is masked by the vanilla run; the tag type difference stays. A Byte 1 in Coagulate is masked."""
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        with tempfile.TemporaryDirectory() as root:
            folders = {}
            for name, value in (("ref", False), ("vanilla2", True), ("int", 1), ("byte", True)):
                folders[name] = os.path.join(root, name)
                write_world(folders[name], {(0, 0): dict(same, isLightOn=value)}, self.LEVEL)
            vanilla = worlddiff.compare_worlds("selftest", folders["ref"], folders["vanilla2"])
            for d in vanilla:
                d["lane"] = "java-ref-2"
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["int"]), vanilla)
            self.assertEqual([d["key"] for d in kept], ["chunk typed value"])
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["byte"]), vanilla)
            self.assertEqual(kept, [])
            # Reviewer #468: Byte 0 in java-ref, Int 1 in the other run, Byte 1 in Coagulate: type and value come
            # from different runs, so nothing masks it.
            write_world(os.path.join(root, "int2"), {(0, 0): dict(same, isLightOn=1)}, self.LEVEL)
            vanilla = worlddiff.compare_worlds("selftest", folders["ref"], os.path.join(root, "int2"))
            for d in vanilla:
                d["lane"] = "java-ref-2"
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["byte"]), vanilla)
            self.assertEqual([d["key"] for d in kept], ["chunk typed value"])
            kept, _ = compare_runs.mask_vanilla_unstable(worlddiff.compare_worlds("selftest", folders["ref"], folders["int"]), vanilla)
            self.assertEqual(kept, [])

    def test_bottom_sky_padding(self):
        padding = {"Y": ("byte", -5), "SkyLight": bytes(2048)}
        bottom = dict(self.STONE_GRASS, Y=("byte", -4), SkyLight=bytes(128) + bytes([255]) * 1920)

        def world(*chunks):
            upper = [{"Y": ("byte", y)} for y in range(-3, 20)]
            return {(x, 0): dict(chunk_nbt(x, 0, list(rows) + upper), isLightOn=True)
                    for x, rows in enumerate(chunks)}

        plain = [bottom]
        padded = [padding, bottom]
        left = world(padded, plain)
        right = world(plain, padded)

        def check_three_lanes():
            vanilla = self.compare(left, right)
            for count, candidate in ((0, world(plain, plain)), (2, world(padded, padded))):
                kept, _ = compare_runs.mask_vanilla_unstable(self.compare(left, candidate), vanilla)
                totals = [(d["java"], d["coagulate"]) for d in kept if d["key"] == "bottom sky padding"]
                self.assertEqual(totals, [(1, count)])
            return vanilla

        self.assertTrue(check_three_lanes())
        canon.PROOF_ENABLED.add("bottom_sky_padding")
        self.addCleanup(canon.PROOF_ENABLED.discard, "bottom_sky_padding")
        self.assertEqual(check_three_lanes(), [])
        self.assertEqual(self.compare(right, left), [])
        for other in (world(plain, plain), world(padded, padded)):
            self.assertTrue(self.compare(left, other))
            self.assertTrue(self.compare(other, left))
        one = world(padded, plain, plain)
        two = world(plain, padded, padded)
        self.assertTrue(self.compare(one, two))
        self.assertTrue(self.compare(two, one))
        for bad in (dict(padding, SkyLight=bytes(2047) + b"\x01"), dict(padding, Y=("byte", -6)),
                    dict(padding, Y=-5), dict(padding, SkyLight=bytes(2047)),
                    dict(padding, BlockLight=bytes(2048)), dict(padding, SkyLight=[0] * 2048)):
            self.assertTrue(self.compare(left, world(plain, [bad, bottom])))
        for sky in (bytes(127) + b"\x10" + bytes(1920), bytes(2047)):
            bad = dict(bottom, SkyLight=sky)
            self.assertTrue(self.compare(world(padded, [bad]), world(plain, [padding, bad])))
        self.assertTrue(self.compare(left, world(plain, [padding, padding, bottom])))
        self.assertTrue(self.compare(left, world(plain, [padding, dict(bottom, extra=1)])))

    def test_invalid_arrays_cannot_supply_mask_evidence(self):
        for field in ("SkyLight", "BlockLight", "Heightmaps"):
            def world(first, valid):
                chunk = chunk_nbt(0, 0, [{"Y": 0}])
                if field == "Heightmaps":
                    data = [first] + [0] * 36
                    chunk[field]["WORLD_SURFACE"] = ("longs", data) if valid else data
                else:
                    data = [first] + [0] * 2047
                    chunk["sections"][0][field] = bytes(data) if valid else data
                return {(0, 0): chunk}

            with self.subTest(field=field):
                a, b = world(0, True), world(1, True)
                c, d = world(0, False), world(1, False)
                observed = self.compare(a, b)
                self.assertTrue(observed)
                self.assertEqual(compare_runs.mask_vanilla_unstable(observed, observed)[0], [])
                for ref, other, changed, candidate in ((a, b, c, d), (d, c, b, a), (c, c, c, c)):
                    evidence = self.compare(ref, other) + self.compare(ref, changed)
                    kept, _ = compare_runs.mask_vanilla_unstable(self.compare(ref, candidate), evidence)
                    self.assertIn("decode", [row["field"] for row in kept])

    def test_malformed_sections_cannot_agree(self):
        for sections in ([1], [{}], [{"Y": 0}, {"Y": 0}], [{"Y": 1, "biomes": 2}],
                         [section(1, [1], None)], [section(1, [{"id": "a", "properties": 1}], None)],
                         [section(1, [{"id": "a", "properties": {"facing": 1}}], None)],
                         [{"Y": 1, "block_states": {"palette": "a"}}],
                         [{"Y": 1, "block_states": {"palette": ["a"], "data": ("longs", [])}}],
                         [section(1, ["a", "b"], None)], [section(1, ["a", "b"], [2] * 4096)]):
            with self.subTest(sections=str(sections)[:80]):
                bad = {(0, 0): chunk_nbt(0, 0, sections)}
                diff, = self.compare(bad, bad)
                self.assertEqual(diff["field"], "decode")
                self.assertEqual([s.split()[0] for s in diff["examples"]], ["java-ref", "coagulate"])

    def test_world_section_list(self):
        """Reviewer #333: section Y values, missing and repeated sections are compared."""
        same = chunk_nbt(0, 0, [])
        for a, b in (([{"Y": 1}], [{"Y": 2}]), ([{"Y": 1}, {"Y": 1}], [{"Y": 1}]), ([{"Y": 1}, {"Y": 2}], [{"Y": 2}, {"Y": 1}])):
            self.assertNotEqual(self.compare({(0, 0): dict(same, sections=a)}, {(0, 0): dict(same, sections=b)}), [], (a, b))
        self.assertEqual(self.compare({(0, 0): dict(same, sections=[{"Y": 1}])}, {(0, 0): dict(same, sections=[{"Y": 1}])}), [])

    def test_invalid_chunk_collections_identify_each_lane(self):
        chunk = chunk_nbt(0, 0, [])
        good = {(0, 0): chunk}
        for field, invalid in (("Heightmaps", [3, []]), ("block_entities", [{}, [1]]),
                               ("block_ticks", [1, ["bad"]]), ("fluid_ticks", ["abc", [1]])):
            for value in invalid:
                bad = {(0, 0): dict(chunk, **{field: value})}
                for a, b, lanes in ((good, bad, ["coagulate"]), (bad, good, ["java-ref"]),
                                    (bad, bad, ["java-ref", "coagulate"])):
                    with self.subTest(field=field, value=value, lanes=lanes):
                        diffs = self.compare(a, b)
                        decode, = [d for d in diffs if d["field"] == "decode"]
                        self.assertEqual(decode["chunks"], [[0, 0]])
                        self.assertEqual([s.split()[0] for s in decode["examples"]], lanes)
                        self.assertTrue(all(field in s for s in decode["examples"]))
                        self.assertIn(decode, compare_runs.mask_vanilla_unstable(diffs, diffs)[0])

    def test_unordered_chunk_lists(self):
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        chest = {"id": "minecraft:chest", "x": 1, "y": -60, "z": 1, "keepPacked": False}
        sign = {"id": "minecraft:sign", "x": 2, "y": -60, "z": 1, "keepPacked": False}
        order = lambda a, b: self.compare({(0, 0): dict(same, block_entities=a)}, {(0, 0): dict(same, block_entities=b)})
        self.assertNotEqual(order([chest, sign], [sign, chest]), [])
        canon.PROOF_ENABLED.add("unordered_chunk_lists")
        self.addCleanup(canon.PROOF_ENABLED.discard, "unordered_chunk_lists")
        self.assertEqual(order([chest, sign], [sign, chest]), [])
        self.assertNotEqual(order([chest, sign], [sign, dict(chest, x=3)]), [])
        self.assertNotEqual(order([chest, sign, sign], [sign, chest, chest]), [])

    def test_random_place_delay(self):
        same = chunk_nbt(0, 0, [self.STONE_GRASS])
        fire = {"i": "minecraft:fire", "x": 1, "y": -60, "z": 1, "t": 31, "p": 0}
        wire = {"i": "minecraft:redstone_wire", "x": 2, "y": -60, "z": 1, "t": 2, "p": 0}
        ticks = lambda a, b: self.compare({(0, 0): dict(same, block_ticks=a)}, {(0, 0): dict(same, block_ticks=b)})
        self.assertNotEqual(ticks([fire], [dict(fire, t=38)]), [])
        turn_on(self, "random_place_delay")
        self.assertEqual(ticks([fire, wire], [dict(fire, t=38), wire]), [])
        for other in (dict(fire, x=2), dict(fire, p=1), dict(fire, i="minecraft:soul_fire")):
            self.assertNotEqual(ticks([fire], [other]), [])
        self.assertNotEqual(ticks([wire], [dict(wire, t=3)]), [])
        self.assertNotEqual(ticks([fire], []), [])

    def block_difference(self, diffs):
        self.assertCountEqual([d["field"] for d in diffs], ["blocks", "block_encoding", "sections/*/block_states/data"])
        return next(d for d in diffs if d["field"] == "blocks")

    def test_world_single_block(self):
        """Negative control: one changed block at one position is found, with its position and both states."""
        changed = [0] * 4000 + [1] * 96
        changed[0x123] = 1
        diffs = self.compare({(0, 0): chunk_nbt(0, 0, [self.STONE_GRASS])},
                             {(0, 0): chunk_nbt(0, 0, [section(-4, ["minecraft:stone", "minecraft:grass_block[snowy=false]"], changed)])})
        blocks = self.block_difference(diffs)
        self.assertEqual(blocks["chunks"], [[0, 0]])
        self.assertIn("3,-63,2: minecraft:stone vs minecraft:grass_block", blocks["examples"][0])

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
        self.assertEqual(kept, [])
        self.assertEqual(self.block_difference(masked)["evidence"], [{"place": [10, -64, 0], "values": ["minecraft:stone", "minecraft:dirt"],
                                                  "vanilla_lane": "java-ref-2"}])
        kept, _ = compare_runs.mask_vanilla_unstable(bad, vanilla)
        blocks = self.block_difference(kept)
        self.assertEqual(blocks["cells"][0][0], [4, -64, 1])
        self.assertEqual(blocks["masked_cells"], 1)
        kept, _ = compare_runs.mask_vanilla_unstable(odd, vanilla)
        blocks = self.block_difference(kept)
        self.assertEqual(blocks["third_values"], [{"place": [10, -64, 0], "chunk": [0, 0],
                                                     "coagulate": "minecraft:grass_block[snowy=false]",
                                                     "vanilla": ["minecraft:dirt", "minecraft:stone"]}])

    def test_partial_file_mask_rebuilds_count_and_examples(self):
        """Reviewer #5929: demo.json changes a,b,c,d; vanilla masks a,b,c. Both subsets list only their own
        fields, and the count counts fields."""
        base = b'{"a": 0, "b": 0, "c": 0, "d": 0}'
        vanilla = b'{"a": 1, "b": 1, "c": 1, "d": 0}'
        candidate = b'{"a": 1, "b": 1, "c": 1, "d": 1}'
        diffs = self.files({"demo.json": base}, {"demo.json": candidate})
        evidence = self.files({"demo.json": base}, {"demo.json": vanilla})
        self.assertEqual(compare_runs.mask_vanilla_unstable(diffs, [])[0], diffs)
        diff, = diffs
        self.assertEqual((diff["count"], diff["examples"]),
                         (4, ['["a"]: 0 vs 1', '["b"]: 0 vs 1', '["c"]: 0 vs 1']))
        kept, masked = compare_runs.mask_vanilla_unstable(diffs, evidence)
        for rows, fields, examples in ((kept, ["d"], ['["d"]: 0 vs 1']),
                                       (masked, ["a", "b", "c"], ['["a"]: 0 vs 1', '["b"]: 0 vs 1', '["c"]: 0 vs 1'])):
            row, = rows
            self.assertEqual([cell[0][1] for cell in row["cells"]], [[field] for field in fields])
            self.assertEqual((row["count"], row["chunks"] if "chunks" in row else None, row["examples"]),
                             (len(fields), None, examples))
        self.assertEqual(diffs, [diff])

    def test_partial_block_mask_keeps_chunk_count_and_examples(self):
        """Reviewer #5929: four changed block positions in one chunk, the first masked. The subset counts
        chunks (1, not 3) and its example is the first kept block."""
        reference = [0] * 4096
        candidate = list(reference)
        vanilla = list(reference)
        for index in (0x123, 0x124, 0x125, 0x126):
            candidate[index] = 1
        vanilla[0x123] = 1
        diffs = self.worlds(reference, candidate)[0]
        evidence = self.worlds(reference, vanilla)[0]
        self.assertEqual(compare_runs.mask_vanilla_unstable(diffs, [])[0], diffs)
        diff, = [d for d in diffs if d["field"] == "blocks"]
        self.assertEqual((diff["count"], diff["chunks"]), (1, [[0, 0]]))
        kept, masked = compare_runs.mask_vanilla_unstable(diffs, evidence)
        for rows, places, example in (
                (kept, [[4, -63, 2], [5, -63, 2], [6, -63, 2]],
                 "4,-63,2: minecraft:stone vs minecraft:grass_block[snowy=false]"),
                (masked, [[3, -63, 2]],
                 "3,-63,2: minecraft:stone vs minecraft:grass_block[snowy=false]")):
            row, = [d for d in rows if d["field"] == "blocks"]
            self.assertEqual([cell[0] for cell in row["cells"]], places)
            self.assertEqual((row["count"], row["chunks"], row["examples"]), (1, [[0, 0]], [example]))
        self.assertEqual(diff["cells"][0][0], [3, -63, 2])

    def test_partial_world_file_count_counts_fields(self):
        base = b'{"outer": {"x": 0, "y": 0, "z": 0}}'
        vanilla = b'{"outer": {"x": 1, "y": 1, "z": 0}}'
        candidate = b'{"outer": {"x": 1, "y": 1, "z": 1}}'
        name = "data/example.json"
        diffs = self.files({name: base}, {name: candidate})
        evidence = self.files({name: base}, {name: vanilla})
        self.assertEqual(compare_runs.mask_vanilla_unstable(diffs, [])[0], diffs)
        kept, masked = compare_runs.mask_vanilla_unstable(diffs, evidence)
        row, = kept
        self.assertEqual([cell[0][1] for cell in row["cells"]], [["outer", "z"]])
        self.assertEqual((row["count"], row["examples"]), (1, ['["outer", "z"]: 0 vs 1']))
        row, = masked
        self.assertEqual(row["count"], 2)
        self.assertEqual(row["examples"], ['["outer", "x"]: 0 vs 1', '["outer", "y"]: 0 vs 1'])

    def test_unordered_stat_types(self):
        from harness.diff import worldfiles
        def stats(*types):
            return json.dumps({"stats": {name: values for name, values in types}, "DataVersion": 5141})
        mined = ("minecraft:mined", {"minecraft:dirt": 1, "minecraft:stone": 2})
        custom = ("minecraft:custom", {"minecraft:jump": 3})

        def compare(a, b):
            return self.files({"players/stats/u.json": a.encode()}, {"players/stats/u.json": b.encode()})
        self.assertNotEqual(compare(stats(mined, custom), stats(custom, mined)), [])
        turn_on(self, "unordered_stat_types")
        self.assertEqual(compare(stats(mined, custom), stats(custom, mined)), [])
        swapped = ("minecraft:mined", {"minecraft:stone": 2, "minecraft:dirt": 1})
        self.assertNotEqual(compare(stats(mined, custom), stats(custom, swapped)), [])
        self.assertNotEqual(compare(stats(mined, custom), stats(custom, ("minecraft:mined", {"minecraft:dirt": 1, "minecraft:stone": 3}))), [])
        self.assertNotEqual(compare(stats(mined, custom), stats(mined)), [])
        # Only stats files: the same order change in an advancements file stays a difference.
        a = json.dumps({"x": {"done": True}, "y": {"done": False}}).encode()
        b = json.dumps({"y": {"done": False}, "x": {"done": True}}).encode()
        self.assertNotEqual(self.files({"players/advancements/u.json": a}, {"players/advancements/u.json": b}), [])

    def held(self, rule: str) -> None:
        turn_on(self, rule)

    @staticmethod
    def tag(kind: int, name: str, payload: bytes) -> bytes:
        return bytes([kind]) + struct.pack(">H", len(name)) + name.encode() + payload

    def data_file(self, entries: bytes) -> bytes:
        return self.nbt_file(self.tag(10, "data", entries + b"\x00") + self.tag(3, "DataVersion", struct.pack(">i", 5141)))

    def test_saved_attribute_order(self):
        name = "players/data/u.dat"
        def attribute(attr_id, base):
            return self.tag(8, "id", struct.pack(">H", len(attr_id)) + attr_id.encode()) + self.tag(6, "base", struct.pack(">d", base)) + b"\x00"
        def player(*items, file=name):
            return {file: self.nbt_file(self.tag(9, "attributes", b"\x0a" + struct.pack(">i", len(items)) + b"".join(items)))}
        speed, reach = attribute("minecraft:movement_speed", 0.1), attribute("minecraft:block_interaction_range", 4.5)
        self.assertNotEqual(self.files(player(speed, reach), player(reach, speed)), [])
        self.held("saved_attribute_order")
        self.assertEqual(self.files(player(speed, reach), player(reach, speed)), [])
        self.assertEqual(self.files(player(speed, reach, file="players/data/u.dat_old"), player(reach, speed, file="players/data/u.dat_old")), [])
        self.assertNotEqual(self.files(player(speed, reach), player(reach, attribute("minecraft:movement_speed", 0.2))), [])
        self.assertNotEqual(self.files(player(speed, reach), player(reach, reach)), [])
        self.assertNotEqual(self.files(player(speed, reach), player(speed)), [])

    def test_held_player_rules_stay_narrow(self):
        """Reviewer #400: each held player rule touches only its own field and only well-formed data."""
        for rule in ("saved_attribute_order", "advancement_file_times", "player_tick_counters"):
            self.held(rule)
        ints = lambda *v: self.tag(9, "attributes", b"\x03" + struct.pack(">i", len(v)) + b"".join(struct.pack(">i", x) for x in v))
        storage = lambda *v: {"data/example/command_storage.dat": self.nbt_file(self.tag(10, "data", self.tag(10, "contents", ints(*v) + b"\x00") + b"\x00"))}
        self.assertNotEqual(self.files(storage(1, 2), storage(2, 1)), [])
        player_ints = lambda *v: {"players/data/u.dat": self.nbt_file(ints(*v))}
        self.assertNotEqual(self.files(player_ints(1, 2), player_ints(2, 1)), [])
        name = "players/advancements/u.json"
        other = lambda time: {name: ('{"other": {"x": "%s"}, "minecraft:a": {"done": true}}' % time).encode()}
        self.assertNotEqual(self.files(other("2026-12-27 18:10:59 +0000"), other("2026-12-27 18:12:31 +0000")), [])
        stats = lambda value: {"players/stats/u.json": ('{"stats": {"minecraft:custom": {"minecraft:play_time": %s}}}' % value).encode()}
        self.assertNotEqual(self.files(stats("218"), stats('"bad"')), [])
        self.assertNotEqual(self.files(stats("218"), stats("21.5")), [])
        tracker = lambda kind, payload: {"players/data/u.dat": self.nbt_file(self.tag(10, "warden_spawn_tracker",
                                                                                     self.tag(kind, "ticks_since_last_warning", payload) + b"\x00"))}
        self.assertNotEqual(self.files(tracker(3, struct.pack(">i", 0)), tracker(1, b"\x00")), [])

    def test_saved_attribute_order_needs_valid_entries(self):
        """Reviewer #403: a missing base or a modifiers list that is not modifier compounds stays strict."""
        self.held("saved_attribute_order")
        def string(name, text):
            return self.tag(8, name, struct.pack(">H", len(text)) + text.encode())
        def attribute(attr_id, base=None, modifiers=None):
            body = string("id", attr_id)
            if base is not None:
                body += self.tag(6, "base", struct.pack(">d", base))
            if modifiers is not None:
                body += modifiers
            return body + b"\x00"
        def player(*items):
            return {"players/data/u.dat": self.nbt_file(self.tag(9, "attributes", b"\x0a" + struct.pack(">i", len(items)) + b"".join(items)))}
        int_mods = self.tag(9, "modifiers", b"\x03" + struct.pack(">ii", 1, 5))
        good_mod = string("id", "minecraft:m") + self.tag(6, "amount", struct.pack(">d", 1.0)) + string("operation", "add_value") + b"\x00"
        float_mod = string("id", "minecraft:m") + self.tag(5, "amount", struct.pack(">f", 1.0)) + string("operation", "add_value") + b"\x00"
        good_mods = self.tag(9, "modifiers", b"\x0a" + struct.pack(">i", 1) + good_mod)
        float_mods = self.tag(9, "modifiers", b"\x0a" + struct.pack(">i", 1) + float_mod)
        for a, b in ((attribute("minecraft:a"), attribute("minecraft:b")),
                     (attribute("minecraft:a", 1.0, int_mods), attribute("minecraft:b", 2.0, int_mods)),
                     (attribute("minecraft:a", 1.0, float_mods), attribute("minecraft:b", 2.0))):
            self.assertNotEqual(self.files(player(a, b), player(b, a)), [])
        a, b = attribute("minecraft:a", 1.0, good_mods), attribute("minecraft:b", 2.0, self.tag(9, "modifiers", b"\x00" + struct.pack(">i", 0)))
        self.assertEqual(self.files(player(a, b), player(b, a)), [])

    def test_saved_attribute_order_in_entities(self):
        import zlib
        def attribute(attr_id, base):
            return self.tag(8, "id", struct.pack(">H", len(attr_id)) + attr_id.encode()) + self.tag(6, "base", struct.pack(">d", base)) + b"\x00"
        def region(*attributes, key="attributes"):
            entity = self.tag(9, key, b"\x0a" + struct.pack(">i", len(attributes)) + b"".join(attributes)) + b"\x00"
            body = b"\x0a\x00\x00" + self.tag(9, "Entities", b"\x0a" + struct.pack(">i", 1) + entity) + b"\x00"
            payload = zlib.compress(body)
            chunk = struct.pack(">i", len(payload) + 1) + b"\x02" + payload
            return {"dimensions/minecraft/overworld/entities/r.0.0.mca": struct.pack(">I", (2 << 8) | 1) + bytes(8188) + chunk + bytes(4096 - len(chunk))}
        a, b = attribute("minecraft:max_health", 10.0), attribute("minecraft:movement_speed", 0.25)
        self.assertNotEqual(self.files(region(a, b), region(b, a)), [])
        self.held("saved_attribute_order")
        self.assertEqual(self.files(region(a, b), region(b, a)), [])
        self.assertNotEqual(self.files(region(a, b, key="other"), region(b, a, key="other")), [])
        self.assertNotEqual(self.files(region(a, a), region(a, a, a)), [])

    def test_saved_recipe_book_order(self):
        def book(*names, file="players/data/u.dat", key="recipes"):
            items = b"".join(struct.pack(">H", len(n)) + n.encode() for n in names)
            inner = self.tag(9, key, b"\x08" + struct.pack(">i", len(names)) + items) + b"\x00"
            return {file: self.nbt_file(self.tag(10, "recipeBook", inner))}
        a, b = "minecraft:crafting_table", "minecraft:white_dye"
        self.assertNotEqual(self.files(book(a, b), book(b, a)), [])
        self.held("saved_recipe_book_order")
        self.assertEqual(self.files(book(a, b), book(b, a)), [])
        self.assertEqual(self.files(book(a, b, key="toBeDisplayed"), book(b, a, key="toBeDisplayed")), [])
        self.assertNotEqual(self.files(book(a, b), book(b, "minecraft:bone_block")), [])
        self.assertNotEqual(self.files(book(a, b, key="other"), book(b, a, key="other")), [])
        self.assertNotEqual(self.files(book(a, b, file="data/minecraft/x.dat"), book(b, a, file="data/minecraft/x.dat")), [])

    def test_advancement_file_times(self):
        name = "players/advancements/u.json"
        file = lambda criterion, time, done="true": {name: ('{"minecraft:a": {"criteria": {"%s": "%s"}, "done": %s}}' % (criterion, time, done)).encode()}
        a, b = file("x", "2026-12-27 18:10:59 +0000"), file("x", "2026-12-27 18:12:31 +0000")
        self.assertNotEqual(self.files(a, b), [])
        self.held("advancement_file_times")
        self.assertEqual(self.files(a, b), [])
        self.assertNotEqual(self.files(a, file("y", "2026-12-27 18:12:31 +0000")), [])
        self.assertNotEqual(self.files(a, file("x", "2026-12-27 18:12:31 +0000", "false")), [])
        self.assertNotEqual(self.files(a, file("x", "not a time")), [])
        self.assertEqual(self.files(a, file("x", "2024-02-29 23:59:59 -0330")), [])
        for invalid in ("2026-02-29 12:00:00 +0000", "2024-02-30 12:00:00 +0000",
                        "2026-12-27 24:00:00 +0000", "2026-12-27 18:10:60 +0000",
                        "2026-12-27 18:10:59 +0060", "2026-12-27 18:10:59 -2400"):
            with self.subTest(invalid=invalid):
                self.assertNotEqual(self.files(a, file("x", invalid)), [])

    def test_player_tick_counters(self):
        name = "players/stats/u.json"
        stats = lambda play, jump=3, extra="": {name: ('{"stats": {"minecraft:custom": {"minecraft:play_time": %d, "minecraft:jump": %d%s}}}' % (play, jump, extra)).encode()}
        self.assertNotEqual(self.files(stats(218), stats(217)), [])
        self.held("player_tick_counters")
        self.assertEqual(self.files(stats(218), stats(217)), [])
        self.assertNotEqual(self.files(stats(218), stats(217, jump=4)), [])
        self.assertNotEqual(self.files(stats(218, extra=', "minecraft:time_since_rest": 5'), stats(218)), [])
        tracker = lambda ticks, level=0: {"players/data/u.dat": self.nbt_file(self.tag(10, "warden_spawn_tracker",
            self.tag(3, "ticks_since_last_warning", struct.pack(">i", ticks)) + self.tag(3, "warning_level", struct.pack(">i", level)) + b"\x00"))}
        self.assertEqual(self.files(tracker(219), tracker(218)), [])
        self.assertNotEqual(self.files(tracker(219), tracker(219, level=1)), [])

    def test_weather_timers(self):
        name = "data/minecraft/weather.dat"
        def weather(rain, thunder, raining=0, clear=0):
            return {name: self.data_file(self.tag(3, "rain_time", struct.pack(">i", rain)) + self.tag(3, "thunder_time", struct.pack(">i", thunder))
                                         + self.tag(1, "raining", bytes([raining])) + self.tag(3, "clear_weather_time", struct.pack(">i", clear)))}
        self.assertNotEqual(self.files(weather(1, 2), weather(3, 4)), [])
        self.held("weather_timers")
        self.assertEqual(self.files(weather(1, 2), weather(3, 4)), [])
        self.assertNotEqual(self.files(weather(1, 2), weather(1, 2, raining=1)), [])
        self.assertNotEqual(self.files(weather(1, 2), weather(1, 2, clear=5)), [])

    def test_world_clock_ticks(self):
        name = "data/minecraft/world_clocks.dat"
        def clocks(ticks, paused=0):
            clock = self.tag(4, "total_ticks", struct.pack(">q", ticks)) + self.tag(1, "paused", bytes([paused])) + b"\x00"
            return {name: self.data_file(self.tag(10, "minecraft:overworld", clock))}
        self.assertNotEqual(self.files(clocks(128), clocks(69)), [])
        self.held("world_clock_ticks")
        self.assertEqual(self.files(clocks(128), clocks(69)), [])
        self.assertNotEqual(self.files(clocks(128), clocks(128, paused=1)), [])

    def test_level_dat_old(self):
        old = lambda y: {"level.dat_old": self.nbt_file(self.tag(10, "Data", self.tag(3, "y", struct.pack(">i", y)) + b"\x00"))}
        self.assertNotEqual(self.files(old(68), old(73)), [])
        self.held("level_dat_old")
        self.assertEqual(self.files(old(68), old(73)), [])
        self.assertNotEqual(self.files(old(68), {}), [])

    def test_unordered_chunk_tickets(self):
        name = "dimensions/minecraft/overworld/data/minecraft/chunk_tickets.dat"
        def ticket(x, z, level=31):
            return (self.tag(11, "chunk_pos", struct.pack(">iii", 2, x, z)) + self.tag(3, "level", struct.pack(">i", level))
                    + self.tag(8, "type", struct.pack(">H", 16) + b"minecraft:forced") + b"\x00")
        def tickets(*items):
            return {name: self.data_file(self.tag(9, "tickets", b"\x0a" + struct.pack(">i", len(items)) + b"".join(items)))}
        a, b, c = ticket(0, 0), ticket(3, -3), ticket(3, -3, level=32)
        self.assertNotEqual(self.files(tickets(a, b), tickets(b, a)), [])
        self.held("unordered_chunk_tickets")
        self.assertEqual(self.files(tickets(a, b), tickets(b, a)), [])
        self.assertNotEqual(self.files(tickets(a, b), tickets(c, a)), [])
        self.assertNotEqual(self.files(tickets(a, b, b), tickets(b, a, a)), [])
        self.assertNotEqual(self.files(tickets(a, b), tickets(a)), [])
        other = "data/minecraft/raids.dat"
        self.assertNotEqual(self.files({other: tickets(a, b)[name]}, {other: tickets(b, a)[name]}), [])

    def test_unordered_saved_game_rules(self):
        def game_rules(*rules, name="data/minecraft/game_rules.dat"):
            body = b"".join(b"\x03" + struct.pack(">H", len(k)) + k.encode() + struct.pack(">i", v) for k, v in rules)
            return {name: self.nbt_file(b"\x0a\x00\x04data" + body + b"\x00")}
        a, b = ("minecraft:a", 1), ("minecraft:b", 2)
        self.assertEqual(self.files(game_rules(a, b), game_rules(b, a)), [])
        self.assertNotEqual(self.files(game_rules(a, b), game_rules(a, ("minecraft:b", 3))), [])
        other = "data/minecraft/raids.dat"
        self.assertNotEqual(self.files(game_rules(a, b, name=other), game_rules(b, a, name=other)), [])
        with mock.patch.object(canon, "DISABLED", {"unordered_saved_game_rules"}):
            self.assertNotEqual(self.files(game_rules(a, b), game_rules(b, a)), [])

    @staticmethod
    def nbt_file(entries: bytes) -> bytes:
        import gzip
        return gzip.compress(b"\x0a\x00\x00" + entries + b"\x00")

    def files(self, files_a: dict, files_b: dict, folders_a=(), folders_b=()) -> list:
        from harness.diff import worldfiles
        with tempfile.TemporaryDirectory() as root:
            worlds = []
            for name, files, folders in (("a", files_a, folders_a), ("b", files_b, folders_b)):
                world = os.path.join(root, name)
                os.makedirs(world)
                for relative, data in files.items():
                    os.makedirs(os.path.dirname(os.path.join(world, relative)), exist_ok=True)
                    with open(os.path.join(world, relative), "wb") as handle:
                        handle.write(data)
                for folder in folders:
                    os.makedirs(os.path.join(world, folder), exist_ok=True)
                worlds.append(world)
            return worldfiles.compare_world_files("selftest", *worlds)

    def test_world_files_are_compared(self):
        """Every world file outside the overworld block regions and level.dat: data files by typed NBT,
        JSON with key order, other files by bytes, and the sets of files and folders."""
        def int_tag(name, value):
            return b"\x03" + struct.pack(">H", len(name)) + name.encode() + struct.pack(">i", value)

        def byte_tag(name, value):
            return b"\x01" + struct.pack(">H", len(name)) + name.encode() + bytes([value])
        board = {"data/minecraft/scoreboard.dat": self.nbt_file(int_tag("DataVersion", 5141) + int_tag("x", 2)),
                 "players/advancements/u.json": b'{"a": {"done": true}, "DataVersion": 5141}',
                 "icon.bin": b"\x01\x02"}
        self.assertEqual(self.files(board, dict(board), ["datapacks"], ["datapacks"]), [])
        # Compound order in NBT has no meaning.
        swapped = dict(board, **{"data/minecraft/scoreboard.dat": self.nbt_file(int_tag("x", 2) + int_tag("DataVersion", 5141))})
        # Vanilla writes a compound in its HashMap order, so the saved key order is compared too.
        order, = self.files(board, swapped)
        self.assertEqual(order["examples"], ["[[\"keys\"]]: ['DataVersion', 'x'] vs ['x', 'DataVersion']"])
        cases = [dict(board, **{"data/minecraft/scoreboard.dat": self.nbt_file(int_tag("DataVersion", 5141) + byte_tag("x", 2))}),
                 dict(board, **{"players/advancements/u.json": b'{"DataVersion": 5141, "a": {"done": true}}'}),
                 dict(board, **{"players/advancements/u.json": b'{"a": {"done": false}, "DataVersion": 5141}'}),
                 dict(board, **{"icon.bin": b"\x01\x03"}),
                 {k: v for k, v in board.items() if k != "icon.bin"},
                 dict(board, **{"data/minecraft/raids.dat": self.nbt_file(b"")}),
                 dict(board, **{"data/minecraft/scoreboard.dat": b"\x1f\x8bbroken"})]
        for case in cases:
            self.assertNotEqual(self.files(board, case), [])
        self.assertNotEqual(self.files(board, dict(board), ["datapacks"], []), [])
        diffs = self.files(board, cases[0])
        self.assertEqual(diffs[0]["cells"][0][0], ["data/minecraft/scoreboard.dat", ["x"]])
        # level.dat_old follows rule world_level; session.lock is not compared.
        old = lambda played: self.nbt_file(b"\x0a\x00\x04Data" + b"\x04\x00\x0aLastPlayed" + struct.pack(">q", played) + b"\x00")
        self.assertEqual(self.files({"level.dat_old": old(1), "session.lock": b"a"}, {"level.dat_old": old(2), "session.lock": b"b"}), [])

    def test_clock_mask_applies_only_to_block_region_long_values(self):
        def region(kind, fields):
            with tempfile.TemporaryDirectory() as root:
                write_world(root, {(0, 0): fields}, self.LEVEL)
                path = os.path.join(root, "dimensions/minecraft/overworld/region/r.0.0.mca")
                with open(path, "rb") as handle:
                    return {f"dimensions/minecraft/the_nether/{kind}/r.0.0.mca": handle.read()}

        for name in ("LastUpdate", "InhabitedTime"):
            first = {name: ("long", 1)}
            later = {name: ("long", 2)}
            self.assertEqual(self.files(region("region", first), region("region", later)), [])
            for wrong in ({}, {name: 1}, {name: "x"}, {name: {"nested": 1}}):
                self.assertTrue(self.files(region("region", first), region("region", wrong)))
            for kind in ("entities", "poi"):
                self.assertTrue(self.files(region(kind, first), region(kind, later)))

    def test_world_files_entity_regions(self):
        import zlib
        def region(value: int) -> bytes:
            body = b"\x0a\x00\x00" + b"\x03\x00\x01v" + struct.pack(">i", value) + b"\x00"
            payload = zlib.compress(body)
            chunk = struct.pack(">i", len(payload) + 1) + b"\x02" + payload
            return struct.pack(">I", (2 << 8) | 1) + bytes(4092) + bytes(4096) + chunk + bytes(4096 - len(chunk))
        name = "dimensions/minecraft/overworld/entities/r.0.0.mca"
        self.assertEqual(self.files({name: region(1)}, {name: region(1)}), [])
        diffs = self.files({name: region(1)}, {name: region(2)})
        self.assertEqual(diffs[0]["cells"][0][0], [name, [["chunk", 0, 0], "v"]])
        nether = "dimensions/minecraft/the_nether/region/r.0.0.mca"
        self.assertNotEqual(self.files({nether: region(1)}, {nether: region(2)}), [])
        # The overworld block regions belong to compare_worlds (chunk comparison), not to this module.
        overworld = "dimensions/minecraft/overworld/region/r.0.0.mca"
        self.assertEqual(self.files({overworld: region(1)}, {overworld: region(2)}), [])
        # Any other file in that folder is compared (reviewer #252), also an .mcc that no region refers to.
        for other in ("dimensions/minecraft/overworld/region/unrelated.bin", "dimensions/minecraft/overworld/region/c.0.0.mcc",
                      "dimensions/minecraft/overworld/entities/c.0.0.mcc"):
            self.assertNotEqual(self.files({overworld: region(1), other: b"A"}, {overworld: region(1), other: b"B"}), [], other)
            self.assertNotEqual(self.files({overworld: region(1), other: b"A"}, {overworld: region(1)}), [], other)

    def test_world_files_external_chunks(self):
        import zlib
        body = b"\x0a\x00\x00" + b"\x03\x00\x01v" + struct.pack(">i", 1) + b"\x00"
        def region_with_external() -> bytes:
            chunk = struct.pack(">i", 1) + b"\x82"
            return struct.pack(">I", (2 << 8) | 1) + bytes(4092) + bytes(4096) + chunk + bytes(4096 - len(chunk))
        external = lambda value: zlib.compress(body.replace(struct.pack(">i", 1), struct.pack(">i", value)))
        for folder, compared in (("region", False), ("entities", True)):
            region, mcc = f"dimensions/minecraft/overworld/{folder}/r.0.0.mca", f"dimensions/minecraft/overworld/{folder}/c.0.0.mcc"
            diffs = self.files({region: region_with_external(), mcc: external(1)}, {region: region_with_external(), mcc: external(2)})
            # The referenced .mcc is read through its region file: a difference shows as chunk content, not as bytes.
            self.assertEqual(bool(diffs), compared, folder)
            self.assertTrue(all(d["key"] != "file " + mcc for d in diffs), diffs)
        # A broken external chunk is a read difference, not a crash.
        region = "dimensions/minecraft/overworld/entities/r.0.0.mca"
        broken = {region: region_with_external(), "dimensions/minecraft/overworld/entities/c.0.0.mcc": b"broken"}
        self.assertEqual(self.files(broken, dict(broken))[0]["field"], "read java-ref")

    def test_external_chunk_ownership_is_per_lane_and_exact_path(self):
        header = struct.pack(">I", (2 << 8) | 1) + bytes(8188)
        data = named_nbt({"v": 1})
        external = header + struct.pack(">iB", 1, 0x83)
        inline = header + struct.pack(">iB", len(data) + 1, 3) + data
        for kind in ("entities", "region", "poi"):
            folder = f"dimensions/minecraft/overworld/{kind}"
            region, mcc = f"{folder}/r.0.0.mca", f"{folder}/c.0.0.mcc"
            used = {region: external, mcc: data}
            evidence = self.files(used, {region: inline, mcc: b"other"})
            for content in (b"orphan", data):
                stale = {region: inline, mcc: content}
                for a, b, side in ((used, stale, "coagulate"), (stale, used, "java-ref")):
                    diff, = self.files(a, b)
                    self.assertEqual((diff["key"], diff["field"]), ("file " + mcc, "orphan in " + side))
                    self.assertTrue(compare_runs.mask_vanilla_unstable([diff], evidence)[0])
            for alias in ("c.00.0.mcc", "c.0.-0.mcc", "c.1.0.mcc"):
                path = f"{folder}/{alias}"
                for left, right in ((b"a", b"b"), (b"b", b"a")):
                    diff, = self.files(used | {path: left}, used | {path: right})
                    self.assertEqual((diff["key"], diff["field"]), ("file " + path, "content"))

    def test_world_file_paths_are_unambiguous(self):
        """Reviewer #252: a key with a dot is not a nested path, in NBT and in JSON."""
        name = "data/example/command_storage.dat"
        inner = self.tag(10, "b", self.tag(3, "v", struct.pack(">i", 1)) + b"\x00")
        dotted = self.nbt_file(self.tag(10, "a.b", self.tag(3, "v", struct.pack(">i", 1)) + b"\x00"))
        nested = self.nbt_file(self.tag(10, "a", inner + b"\x00"))
        self.assertNotEqual(self.files({name: dotted}, {name: nested}), [])
        json_name = "players/advancements/u.json"
        self.assertNotEqual(self.files({json_name: b'{"a.b": 1, "a": {"b": 2}}'}, {json_name: b'{"a.b": 9, "a": {"b": 2}}'}), [])
        self.assertNotEqual(self.files({json_name: b'{"a": [1]}'}, {json_name: b'{"a": {"0": 1}}'}), [])
        self.assertNotEqual(self.files({json_name: b'{"a": 1, "a": 2}'}, {json_name: b'{"a": 2, "a": 1}'}), [])

    def test_masked_evidence_is_complete(self):
        """21 masked block cells: the report keeps all 21 evidence records, the last one included."""
        reference = [0] * 4000 + [1] * 96
        second = list(reference)
        for index in range(21):
            second[index * 7] = 2
        vanilla, good = self.worlds(reference, second, list(second))
        vanilla = [dict(d, lane="java-ref-3") for d in vanilla]
        kept, masked = compare_runs.mask_vanilla_unstable(good, vanilla)
        self.assertEqual(kept, [])
        entry = compare_runs._masked_entry(self.block_difference(masked))
        self.assertEqual((entry["cells"], len(entry["evidence"])), (21, 21))
        self.assertEqual(entry["evidence"][-1], {"place": [12, -64, 8], "values": ["minecraft:stone", "minecraft:dirt"],
                                                 "vanilla_lane": "java-ref-3"})
        many = dict(self.block_difference(good), cells=[[i, "a", "b"] for i in range(25)])
        self.assertEqual(len(compare_runs._brief(many)["cells"]), 25)

    def test_vanilla_unstable_three_runs(self):
        """With three vanilla runs, Coagulate may equal any of them where vanilla varies."""
        reference = [0] * 4000 + [1] * 96
        second, third = list(reference), list(reference)
        third[10] = 2                                   # only the third vanilla run differs here
        coagulate = list(third)
        vanilla2, vanilla3, good = self.worlds(reference, second, third, coagulate)
        kept, masked = compare_runs.mask_vanilla_unstable(good, vanilla2 + vanilla3)
        self.assertEqual(kept, [])
        self.block_difference(masked)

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

    def test_chunk_clocks_keep_presence_and_type(self):
        chunk = chunk_nbt(0, 0, [self.STONE_GRASS], last_update=222)
        for name in ("LastUpdate", "InhabitedTime"):
            for value in (None, 222, "x", {"nested": 222}):
                with self.subTest(name=name, value=value):
                    changed = chunk.copy()
                    if value is None:
                        del changed[name]
                    else:
                        changed[name] = value
                    diffs = self.compare({(0, 0): chunk}, {(0, 0): changed})
                    self.assertIn(name, [d["field"] for d in diffs if d["key"] == "chunk typed value"])

    def test_world_level(self):
        full = {(0, 0): chunk_nbt(0, 0, [self.STONE_GRASS])}
        later = dict(self.LEVEL, LastPlayed=("long", 777), Time=("long", 99))
        self.assertEqual(self.compare(full, full, self.LEVEL, later), [])
        self.assertNotEqual(self.compare(full, full, self.LEVEL, dict(self.LEVEL, spawn={"pos": [1, -59, 0]})), [])


class LaneFailureTest(unittest.TestCase):
    """Negative controls: failures that look the same in both lanes are still failures."""

    @staticmethod
    def fixture(definition: dict, results: dict) -> tuple:
        """No prelude in the plan, and step records with the phase that the runner writes."""
        definition = dict({"prelude": []}, **definition)
        results = {k: dict(v, scenario="s", server="coagulate" if k == "coagulate" else "java-ref",
                           steps=[dict({"phase": "steps"}, **s) for s in v.get("steps", [])])
                   for k, v in results.items()}
        return definition, results

    def scenario(self, root: str, definition: dict, results: dict, worlds: tuple = ()) -> list:
        definition, lanes = self.fixture(definition, {"java-ref": results, "coagulate": results})
        folder = os.path.join(root, "s")
        os.makedirs(folder)
        with open(os.path.join(folder, "scenario.json"), "w") as handle:
            json.dump(definition, handle)
        for lane in ("java-ref", "coagulate"):
            os.makedirs(os.path.join(folder, lane))
            with open(os.path.join(folder, lane, "result.json"), "w") as handle:
                json.dump(lanes[lane], handle)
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
                           "output": "The game time is 0 tick(s)", "start": 0.0},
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

    def test_extra_trailing_step_in_each_lane_fails(self):
        for lane in ("java-ref", "coagulate", "java-ref-2"):
            results = {"java-ref": self.listed("A"), "coagulate": self.listed("A"), "java-ref-2": self.listed("A")}
            results[lane]["steps"].append({"step": 1, "kind": "rcon", "input": "seed", "output": "x", "start": 0.0})
            with self.subTest(lane=lane), tempfile.TemporaryDirectory() as root:
                diffs = self.lanes(root, {"reference_runs": 2, "steps": [{"rcon": "list"}]}, results)
                keys = {d["key"] for d in diffs if d["kind"] == "run"}
                self.assertTrue(any(k.endswith(f"{lane}/plan") for k in keys), keys)

    def test_missing_prelude_step_fails(self):
        done = self.listed("A")
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"prelude": ["time query gametime"], "steps": [{"rcon": "list"}]},
                               {"java-ref": done, "coagulate": done})
        self.assertEqual(sorted({d["key"] for d in diffs}), ["coagulate/plan", "java-ref/plan"])

    def test_changed_expectation_fails(self):
        expected = self.listed("A")
        expected["steps"][0]["expect"] = "B"
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"steps": [{"rcon": "list", "expect": "A"}]},
                               {"java-ref": expected, "coagulate": expected})
        self.assertEqual(sorted(d["key"] for d in diffs if d["kind"] == "run"), ["coagulate/plan", "java-ref/plan"])

    def test_expectation_is_part_of_the_plan(self):
        with tempfile.TemporaryDirectory() as root:
            diffs = self.lanes(root, {"steps": [{"rcon": "list", "expect": "A"}]},
                               {"java-ref": self.listed("A"), "coagulate": self.listed("A")})
        self.assertEqual(sorted(d["key"] for d in diffs), ["coagulate/plan", "java-ref/plan"])

    def test_decode_failure_in_vanilla_lane_is_no_evidence(self):
        """The extra vanilla lane's trace has a frame that the proxy could not decode: a trace-check
        failure of that lane, and its data does not mask the A/B difference."""
        joined = {"steps": [{"step": 0, "kind": "join", "input": "Alice", "output": "A", "start": 0.0}],
                  "bots": {"Alice": {"errors": [], "disconnect_reason": None}}}
        lanes = {"java-ref": joined, "coagulate": dict(joined, steps=[dict(joined["steps"][0], output="B")]),
                 "java-ref-2": dict(joined, steps=[dict(joined["steps"][0], output="B")])}
        good = number(session())
        broken = number(session() + [{"type": "frame", "state": "play", "dir": "s2c", "name": "sound", "t": 0.0,
                                      "error": "bad frame", "raw": "00"}])
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "s")
            definition, results = self.fixture({"reference_runs": 2, "steps": [{"join": "Alice"}]}, lanes)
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

    def test_off_plan_traces_are_not_paired(self):
        """Both lanes ran join Bob instead of the planned join Alice: plan failures, and no trace pairing."""
        off = {"steps": [{"step": 0, "kind": "join", "input": "Bob", "output": {}, "start": 0.0}],
               "bots": {"Alice": {"errors": [], "disconnect_reason": None}}}
        definition, results = self.fixture({"steps": [{"join": "Alice"}]}, {"java-ref": off, "coagulate": off})
        with tempfile.TemporaryDirectory() as root:
            folder = os.path.join(root, "s")
            os.makedirs(folder)
            with open(os.path.join(folder, "scenario.json"), "w") as handle:
                json.dump(definition, handle)
            for lane, result in results.items():
                os.makedirs(os.path.join(folder, lane, "traces"))
                with open(os.path.join(folder, lane, "result.json"), "w") as handle:
                    json.dump(result, handle)
                with open(os.path.join(folder, lane, "traces", "Alice.jsonl"), "w") as handle:
                    handle.writelines(json.dumps(r) + "\n" for r in number(session()))
            with mock.patch.object(compare_runs, "compare_traces", wraps=compare_runs.compare_traces) as paired:
                diffs = compare_runs.compare_scenario(folder)["diffs"]
        self.assertEqual(paired.call_count, 0)
        self.assertEqual(sorted({d["key"] for d in diffs if d["kind"] == "run"}), ["coagulate/plan", "java-ref/plan"])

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


class BarrierStepTest(unittest.TestCase):
    """Testsuite #258: barrier Ping/Pong markers in the trace decide the step of a frame near a boundary,
    not the clocks."""

    @staticmethod
    def timed(record: dict, t: float) -> dict:
        return dict(record, t=t)

    def steps_of(self, records: list, step_count: int = 3) -> list:
        epoch = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
        starts = [epoch + 10 * i for i in range(step_count)]
        trace = canon.canonicalize(number(records), PLAYERS, starts)
        return [(e.name, e.step) for e in trace.events if e.name in ("game_event", "pong_response", "ping_request")]

    def test_markers_bound_the_step(self):
        from harness.diff import plan
        pong = lambda k: frame("play", "s2c", "pong_response", struct.pack(">q", plan.BARRIER_PING + k))
        ping = lambda k: frame("play", "c2s", "ping_request", struct.pack(">q", plan.BARRIER_PING + k))
        chat = lambda text: frame("play", "s2c", "game_event", bytes([ord(text) - 90]) + struct.pack(">f", 0.0))
        base = session()
        late = [self.timed(chat("a"), 10.000021), self.timed(ping(0), 9.5), self.timed(pong(0), 10.000030),
                self.timed(chat("b"), 9.9), self.timed(pong(1), 19.0), self.timed(chat("c"), 19.5)]
        got = self.steps_of(base + late)
        self.assertEqual([s for n, s in got if n == "game_event"], [0, 1, 2])
        # Without markers the clocks decide (the frame 21 microseconds into step 1 is in step 1).
        got = self.steps_of(base + [self.timed(chat("a"), 10.000021)])
        self.assertEqual([s for n, s in got if n == "game_event"], [1])
        # A Pong with a value outside the barrier range is not a marker.
        got = self.steps_of(base + [self.timed(chat("a"), 10.000021), self.timed(pong(7), 10.1)])
        self.assertEqual([s for n, s in got if n == "game_event"], [1])
        # c2s frames are bounded by the Ping Requests, not by the Pongs.
        move = frame("play", "c2s", "swing", b"\x00")
        records = [self.timed(move, 10.00001), self.timed(ping(0), 10.00002), self.timed(pong(0), 10.00003)]
        trace = canon.canonicalize(number(base + records), PLAYERS,
                                   [datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp() + 10 * i for i in range(3)])
        self.assertEqual([e.step for e in trace.events if e.name == "swing"], [0])


class ChatBarrierTest(unittest.TestCase):
    @staticmethod
    def chat_body(text: str, overlay: int = 0) -> bytes:
        raw = text.encode()
        return b"\x08" + struct.pack(">H", len(raw)) + raw + bytes([overlay])

    def steps(self, records):
        epoch = datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc).timestamp()
        trace = canon.canonicalize(number(session() + records), PLAYERS, [epoch + 10 * i for i in range(3)])
        return [e.step for e in trace.events if e.name == "game_event"], trace.problems

    def test_chat_marker_bounds_the_step(self):
        """Testsuite #800: the main thread's 'harness-barrier-<value>' message is the step boundary; a packet
        of the same tick stays on its side of it whatever the clocks say. The real-client driver's
        'suite-barrier-<value>' counts too."""
        from harness.diff import plan
        move = frame("play", "s2c", "game_event", bytes([3]) + struct.pack(">f", 0.0))
        marker = lambda text: frame("play", "s2c", "system_chat", self.chat_body(text))
        value = plan.BARRIER_PING
        self.assertEqual(self.steps([dict(move, t=10.5), dict(marker(f"harness-barrier-{value}"), t=10.6)])[0], [0])
        self.assertEqual(self.steps([dict(marker(f"harness-barrier-{value}"), t=9.0), dict(move, t=9.5)])[0], [1])
        self.assertEqual(self.steps([dict(move, t=10.5), dict(marker(f"suite-barrier-{value}"), t=10.6)])[0], [0])

    def test_only_exact_markers_count(self):
        """Reviewer #833: text around the marker, the action bar (overlay), a styled component or a trailing
        byte is not a marker."""
        from harness.diff import plan
        from harness.joinkit.wire import barrier_marker
        value = plan.BARRIER_PING
        exact = b"\x00" + self.chat_body(f"harness-barrier-{value}")
        self.assertEqual(barrier_marker(exact), ("harness", value))
        for body in (b"\x00" + self.chat_body(f"chat about harness-barrier-{value} later"),
                     b"\x00" + self.chat_body(f"harness-barrier-{value}", overlay=1),
                     b"\x00" + b"\x0a" + b"\x08\x00\x04text" + struct.pack(">H", 5) + b"other" + b"\x00\x00",
                     exact + b"\x00", exact[:-1], b"\x00" + self.chat_body("harness-barrier-"),
                     b"\x00" + self.chat_body(f"harness-barrier-0{value}"),
                     b"\x00" + self.chat_body("harness-barrier-" + "".join(chr(0xFF10 + int(d)) for d in str(value))),
                     b"\x00" + self.chat_body(f"harness-barrier-+{value}"), b"\x00" + self.chat_body(f"harness-barrier-{value} ")):
            self.assertIsNone(barrier_marker(body), body)
        move = frame("play", "s2c", "game_event", bytes([3]) + struct.pack(">f", 0.0))
        fake = frame("play", "s2c", "system_chat", self.chat_body(f"chat about harness-barrier-{value} later"))
        self.assertEqual(self.steps([dict(move, t=10.5), dict(fake, t=10.6)])[0], [1])

    def test_repeated_or_late_markers_are_a_problem(self):
        from harness.diff import plan
        marker = lambda step: frame("play", "s2c", "system_chat", self.chat_body(f"harness-barrier-{plan.BARRIER_PING + step}"))
        _, problems = self.steps([dict(marker(0), t=9.0), dict(marker(0), t=9.5)])
        self.assertTrue(any("barrier markers" in p for p in problems))
        _, problems = self.steps([dict(marker(1), t=9.0), dict(marker(0), t=9.5)])
        self.assertTrue(any("barrier markers" in p for p in problems))
        _, problems = self.steps([dict(marker(0), t=9.0), dict(marker(1), t=19.0)])
        self.assertFalse(any("barrier markers" in p for p in problems))

    def bot(self, deliver):
        from harness.joinkit.bot import Bot
        bot = Bot("localhost", 25565, "Probe")
        bot.alive = lambda: True
        sent = []

        class Rcon:
            def command(self, text):
                sent.append(text)
                for body in deliver(text):
                    bot.last_body = body
                    bot.on_play_system_chat(None)
                return ""
        bot.barrier_rcon = Rcon()
        return bot, sent

    def test_bot_sync_waits_for_its_marker(self):
        from harness.joinkit.bot import BotError
        exact = lambda text: [b"\x00" + self.chat_body(text.split('"')[1])]
        bot, sent = self.bot(exact)
        with mock.patch("time.monotonic_ns", side_effect=[120, 137]):
            self.assertEqual(bot.sync(7, 1.0), 17)
        self.assertEqual(sent, ['tellraw Probe "harness-barrier-7"'])
        bot.sync(8, 1.0)
        # Reviewer #833: a value that arrived before the wait was armed, surrounding text, the action bar
        # and a second copy do not count.
        bot, _ = self.bot(lambda text: [])
        bot.last_body = b"\x00" + self.chat_body("harness-barrier-9")
        bot.on_play_system_chat(None)
        with self.assertRaises(BotError):
            bot.sync(9, 0.3)
        for wrong in ("chat about harness-barrier-10 later",):
            bot, _ = self.bot(lambda text, wrong=wrong: [b"\x00" + self.chat_body(wrong)])
            with self.assertRaises(BotError):
                bot.sync(10, 0.3)
        bot, _ = self.bot(lambda text: [b"\x00" + self.chat_body(text.split('"')[1], overlay=1)])
        with self.assertRaises(BotError):
            bot.sync(11, 0.3)
        bot, _ = self.bot(lambda text: [b"\x00" + self.chat_body(text.split('"')[1])] * 2)
        with self.assertRaises(BotError):
            bot.sync(12, 1.0)


class ProofVerdictTest(unittest.TestCase):
    def test_clean_and_dirty_exits(self):
        from harness.diff import prove_rules
        self.assertTrue(prove_rules.verdict([], []))
        self.assertFalse(prove_rules.verdict([{"scenario": "s"}], []))
        self.assertFalse(prove_rules.verdict([], ["sound_pitch:minecraft:block.chest.open"]))

    def test_held_rules_do_not_decide_the_exit(self):
        """With a clean baseline every held rule removes nothing; that must not fail the proof."""
        from harness.diff import prove_rules
        self.assertEqual(prove_rules.held_evidence([], []), [])
        self.assertTrue(prove_rules.verdict([], []))

    def test_changed_mismatch_is_not_gone(self):
        from harness.diff import prove_rules
        before = {"run": "r", "scenario": "s", "kind": "packet", "key": "play/s2c/add_entity", "field": "rotation",
                  "player": "Alice", "step": "step 3", "where": ["rotation[2]: 78 vs -11"]}
        changed = dict(before, where=["rotation[2]: 80 vs -11"])
        self.assertEqual(prove_rules.held_evidence([before], [changed]), [])
        self.assertEqual(prove_rules.held_evidence([before], []), [before])


class ParityMapTest(unittest.TestCase):
    """The parity map runner (board #983/#987): manifest checks, batches and the per-probe report."""

    def manifest(self, lines: list) -> str:
        path = os.path.join(self.root, "manifest.jsonl")
        with open(path, "w") as handle:
            handle.write("".join(json.dumps(line) + "\n" for line in lines))
        return path

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = self.folder.name

    def tearDown(self):
        self.folder.cleanup()

    def probe(self, probe_id="block/1/placement", **over):
        base = {"id": probe_id, "registry": "block", "entry": "minecraft:stone", "class": "Block",
                "variant": "placement", "pos": [0, -60, 0],
                "details": {"seed": 123456789, "ticks": [0, 1], "client": False, "state": "minecraft:stone", "state_id": 1}}
        base.update(over)
        return base

    def test_manifest_checks(self):
        from harness.diff import parity_map
        common = {"seed": 123456789, "ticks": [0, 1, 4, 20], "client": False}
        furnace = self.probe("block_entity_type/furnace/save_reload", registry="block_entity_type",
                             entry="minecraft:furnace", variant="save_reload", pos=[8, 65, 8],
                             details=dict(common, block="minecraft:furnace", nbt=None, restart=True),
                             **{"class": "FurnaceBlockEntity"})
        item = self.probe("item/air/air", registry="item", entry="minecraft:air", variant="air",
                          pos=[8, 65, 8], **{"class": "AirItem"},
                          details=dict(common, player="Probe", feet=[8.5, 65, 10.5], slot=0,
                                       hand=None, action={"use_item": "Probe"}, target=None))
        valid = [self.probe(), furnace, item]
        self.assertEqual(parity_map.load_manifest(self.manifest(valid)), valid)
        for bad in (self.probe(registry="unknown_registry"), dict(self.probe(), pos=[0, 1]),
                    {k: v for k, v in self.probe().items() if k != "details"}):
            with self.assertRaises(parity_map.ManifestError):
                parity_map.load_manifest(self.manifest([bad]))
        with open(os.path.join(self.root, "cut.jsonl"), "w") as handle:
            handle.write('{"id": "x"')
        with self.assertRaises(parity_map.ManifestError):
            parity_map.load_manifest(os.path.join(self.root, "cut.jsonl"))
        with self.assertRaises(parity_map.ManifestError):
            parity_map.load_manifest(self.manifest([self.probe(), self.probe()]))

    def test_manifest_rejects_ambiguous_json(self):
        from harness.diff import parity_map
        for extra in ('"class":"Other",', '"extra":NaN,', '"extra":1e999,'):
            path = self.manifest([])
            with open(path, "w") as handle:
                handle.write("{" + extra + json.dumps(self.probe())[1:])
            with self.assertRaisesRegex(parity_map.ManifestError, "line 1"):
                parity_map.load_manifest(path)

    def test_selected_inputs_match_the_generated_roster(self):
        from harness.diff import parity_map
        a, b = self.probe(), self.probe("block/2/placement")
        with mock.patch("harness.suite.parity_map.probes", return_value=[a, b]):
            parity_map.check_inputs([b, a])
            parity_map.check_inputs([b])
            for change in ({"class": "Other"}, {"id": "block/3/placement"}, {"pos": [1, 65, 1]},
                           {"details": dict(b["details"], client=0)}, {"extra": True}):
                with self.assertRaises(parity_map.ManifestError):
                    parity_map.check_inputs([a, b | change])

    def test_batches_group_by_variant_and_size(self):
        from harness.diff import parity_map
        probes = [self.probe(), self.probe(probe_id="block/2/placement", pos=[1, -60, 1]),
                  self.probe(probe_id="block/1/water", variant="water"), self.probe(probe_id="block/3/placement", pos=[20, -60, 0])]
        groups = parity_map.batches(probes, per_batch=2)
        self.assertEqual(sorted(len(g) for g in groups), [1, 1, 2])
        self.assertEqual({g[0]["variant"] for g in groups}, {"placement", "water"})

    def test_placement_only_accepts_the_planned_read(self):
        from harness.diff import parity_lab, plan
        from harness.diff.parity_fixtures import flat_steps
        probe = self.probe()
        probe["details"]["ticks"] = [0]
        scenario, owners = parity_lab.placement([probe])
        steps = flat_steps(scenario)
        result = {"steps": steps}
        for index in (min(owners) - 1, max(owners) + 1):
            self.assertEqual(steps[index]["input"], "time query gametime")
            steps[index]["output"] = f"The game time is {plan.FREEZE_TIME} tick(s)"
        steps[min(owners)]["output"] = "Test passed"
        steps[max(owners)]["output"] = "Unknown command"
        self.assertEqual(parity_lab.observations(scenario, owners, result), {})
        for reply in ("Test failed", "Test passed"):
            steps[max(owners)]["output"] = reply
            self.assertEqual(parity_lab.observations(scenario, owners, result),
                             {(probe["id"], "live", 0): reply})
        for bad in (None, "The game time is 52 tick(s)", "invalid"):
            with mock.patch.dict(steps[max(owners) + 1], output=bad), self.assertRaises(ValueError):
                parity_lab.observations(scenario, owners, result)
        steps[max(owners)]["input"] = "execute if block 0 -60 0 minecraft:air"
        with self.assertRaises(ValueError):
            parity_lab.observations(scenario, owners, result)
        with self.assertRaises(ValueError):
            parity_lab.placement([probe, probe])

    def test_debug_reads_generated_cells_without_placement(self):
        from harness.diff import parity_lab, plan
        from harness.diff.parity_fixtures import flat_steps
        probe = self.probe("block/3/debug", variant="debug", pos=[3, 70, 1])
        probe["details"].update(state_id=3, ticks=[0])
        report = {"names": {i: "minecraft:stone" for i in range(5)}}
        with mock.patch("harness.joinkit.decoders.blocks_report", return_value=report):
            scenario, owners, observe = parity_lab.prepare([probe])
            for wrong in ([1, 70, 3], [3, 69, 1], [3, 70, 3]):
                with self.assertRaisesRegex(ValueError, "wrong debug cell"):
                    parity_lab.prepare([dict(probe, pos=wrong)])
        self.assertEqual(scenario["profile"], "debug-online")
        commands = [step.get("rcon", "") for step in scenario["steps"]]
        self.assertFalse(any(c.startswith("setblock") for c in commands))
        index, = owners
        steps = flat_steps(scenario)
        self.assertEqual(steps[index]["input"], "execute if block 3 70 1 minecraft:stone")
        for clock in (index - 1, index + 1):
            steps[clock]["output"] = f"The game time is {plan.FREEZE_TIME} tick(s)"
        steps[index]["output"] = "Test failed"
        self.assertEqual(observe(scenario, owners, {"steps": steps}), {})
        steps[index]["output"] = "Test passed"
        self.assertEqual(observe(scenario, owners, {"steps": steps}),
                         {(probe["id"], "live", 0): "Test passed"})

    def test_batch_requires_both_lanes_and_every_read(self):
        from harness.diff import parity_map
        probe = self.probe()
        first, second = parity_map.planned_reads(probe)
        reads = {first: 0, second: 1}
        for lanes in ({"java-ref": reads}, {"coagulate": reads},
                      {"java-ref": reads, "coagulate": {first: 0}},
                      {"java-ref": {first: None, second: 1}, "coagulate": {first: None, second: 1}}):
            with self.subTest(lanes=lanes):
                report = parity_map.batch_report([probe], lanes, [])
                self.assertEqual(report["parity"][0]["status"], "missing")
                self.assertTrue(report["missing_reads"])

    def test_result_preserves_the_executed_plan(self):
        from pathlib import Path
        from harness.diff import parity_map
        from harness.suite.parity_report import summarize

        probe = self.probe()
        probe["details"]["ticks"] = [0]
        reads = {(probe["id"], "live", 0): "Test passed"}
        lanes = {"java-ref": reads, "coagulate": reads.copy()}
        rows = parity_map.batch_report([probe], lanes, [])["parity"]
        original = json.loads(json.dumps(probe))
        probe["pos"][0] += 1
        probe["details"]["ticks"].append(1)
        probe["details"]["seed"] += 1
        probe["details"]["restart"] = True
        path = Path(self.root) / "parity.json"
        path.write_text(json.dumps(rows))
        self.assertEqual(json.loads(path.read_text()), [dict(original, status="pass", diffs=0)])
        self.assertEqual(summarize([original], [path])["total"]["passed"], 1)

    def test_placement_report_round_trip(self):
        from pathlib import Path
        from harness.diff import parity_lab, parity_map
        from harness.suite.parity_report import outcomes

        probe = self.probe()
        probe["details"]["ticks"] = [0]
        path = self.manifest([probe, self.probe("block/1/water", variant="water")])
        out = Path(self.root) / "run"
        out.mkdir()
        reads = {(probe["id"], "live", 0): "Test passed"}
        lanes = {"java-ref": reads, "coagulate": reads.copy()}
        with mock.patch.object(sys, "argv", ["parity_map", str(path), "--out", str(out)]), \
                mock.patch("harness.suite.parity_map.probes", return_value=[probe]), \
                mock.patch.object(parity_lab, "run", return_value=(lanes, [{"kind": "world"}], "sha256:" + "a"*64)) as run, \
                self.assertRaises(SystemExit) as exit_status:
            parity_map.main()
        self.assertEqual(exit_status.exception.code, 1)
        run.assert_called_once_with([probe], out)
        rows = outcomes([out / "parity.json"])
        self.assertEqual(list(rows), [probe["id"]])
        self.assertEqual(rows[probe["id"]]["status"], "fail")
        self.assertEqual(json.loads((out / "batch.json").read_text())["unassigned"], [0])
        self.assertEqual(json.loads((out / "batch.json").read_text())["candidate_image_id"], "sha256:" + "a"*64)

    def test_placement_requires_the_saved_target_on_each_lane(self):
        from pathlib import Path
        from harness.diff import parity_lab, parity_map
        probe = self.probe(pos=[18, -60, 3])
        probe["details"]["ticks"] = [0]
        indices = [0] * 4096
        indices[4 * 256 + 3 * 16 + 2] = 1
        good = section(-4, ["minecraft:air", "minecraft:stone"], indices)
        wrong = section(-4, ["minecraft:air"], None)
        reads = {(probe["id"], "live", 0): "Test passed"}
        lanes = {"java-ref": reads, "coagulate": reads.copy()}
        for sections, expected in (([good], "pass"), ([wrong], "fail"), ([], "missing"),
                                   ([good, good], "missing")):
            diffs = []
            for server in lanes:
                folder = Path(self.root) / server
                write_world(folder / "world", {(1, 0): chunk_nbt(1, 0, sections)}, {})
                parity_lab.verify_save(folder, [probe], server, diffs)
            report = parity_map.batch_report([probe], lanes, diffs)
            self.assertEqual(report["parity"][0]["status"], expected)
            self.assertEqual(len(diffs), 0 if expected == "pass" else 2)
            self.assertEqual(report["missing_reads"], [(probe["id"], "save", 0)] if expected == "missing" else [])

    def test_saved_target_resolves_defaults_without_changing_comparison(self):
        from harness.diff import parity_lab
        default = section(4, ["minecraft:oak_log"], None)
        explicit = section(4, [{"id": "minecraft:oak_log", "properties": {"axis": "y"}}], None)
        chunks = {(0, 0): chunk_nbt(0, 0, [default])}
        with mock.patch.object(worlddiff, "DEFAULTS", {"minecraft:oak_log": {"axis": "y"}}):
            self.assertEqual(parity_lab.saved_state(chunks, [8, 65, 8]), "minecraft:oak_log[axis=y]")
            self.assertNotEqual(worlddiff.canonical_chunk(chunks[(0, 0)]),
                                worlddiff.canonical_chunk(chunk_nbt(0, 0, [explicit])))
            self.assertIsNone(parity_lab.saved_state(chunks, [16, 65, 8]))

    def test_placement_image_uses_running_container(self):
        from harness.diff import parity_lab
        container = "b" * 64
        image = "sha256:" + "a" * 64
        with mock.patch.object(parity_lab.orchestrate, "compose") as compose, \
                mock.patch.object(parity_lab.subprocess, "check_output", return_value=image + "\n") as inspect:
            compose.return_value.stdout = (container + "\n").encode()
            self.assertEqual(parity_lab.candidate_image_id({}), image)
            inspect.assert_called_once_with(["docker", "container", "inspect", "--format", "{{.Image}}", container],
                                            text=True, env={}, timeout=15)
            inspect.return_value = "coagulate:local"
            with self.assertRaises(ValueError):
                parity_lab.candidate_image_id({})
            compose.return_value.stdout = b""
            with self.assertRaises(ValueError):
                parity_lab.candidate_image_id({})

    def test_failed_start_preserves_the_other_lane(self):
        from pathlib import Path
        from harness.diff import parity_lab, parity_map
        from harness.joinkit import decoders

        probe = self.probe("block/1/debug", variant="debug", pos=[1, 70, 3])
        probe["details"]["ticks"] = [0]
        lab = parity_lab.orchestrate
        out = Path(self.root) / "debug-run"

        def capture(args, path, env):
            args.current_services.update(lab.SERVERS)
            entry = {"scenario": "debug", "ok": True, "unknown": []}
            (out / "report.json").write_text(json.dumps({"ok": True, "self_test": False,
                                                         "stale_known": [], "scenarios": [entry]}))
            for server in lab.SERVERS:
                folder = out / "debug" / server
                folder.mkdir(parents=True)
                (folder / "result.json").write_text(json.dumps({"scenario": "debug", "server": server}))
            return 0

        def observe(scenario, owners, result):
            if result["server"] == "coagulate":
                raise ValueError("failed to start")
            return {(probe["id"], "live", 0): "Test passed"}

        with mock.patch.object(decoders, "blocks_report", return_value={"names": {0: "minecraft:air", 1: "minecraft:stone"}}), \
                mock.patch.object(lab, "lock_project", return_value=io.StringIO()), \
                mock.patch.object(lab, "compose"), mock.patch.object(lab, "run_locked", side_effect=capture), \
                mock.patch.object(parity_lab, "observations", side_effect=observe), \
                mock.patch.object(parity_lab, "capture_service") as capture_service, \
                mock.patch("harness.suite.placement_reads.check_lane") as check, \
                mock.patch.object(parity_lab, "verify_save") as save, \
                mock.patch.object(parity_lab, "candidate_image_id", side_effect=ValueError("no container")):
            lanes, diffs, image = parity_lab.run([probe], out)
        self.assertEqual([call.args[1] for call in capture_service.call_args_list], list(lab.SERVERS))
        self.assertIsNone(image)
        self.assertEqual(set(lanes), {"java-ref"})
        self.assertEqual(check.call_args.args[1], "java-ref")
        self.assertEqual(save.call_args.args[2], "java-ref")
        self.assertEqual([d["error"] for d in diffs], ["failed to start", "no container"])
        self.assertEqual(parity_map.batch_report([probe], lanes, diffs)["parity"][0]["status"], "missing")

    def test_placement_lab_failure_cleans_up_project(self):
        from pathlib import Path
        from harness.diff import parity_lab, parity_map
        from harness.joinkit import decoders

        probe = self.probe(pos=[8, 65, 24])
        probe["details"]["ticks"] = [0]
        lab = parity_lab.orchestrate
        with mock.patch.object(decoders, "blocks_report", return_value={"names": {0: "minecraft:air", 1: "minecraft:stone"}}), \
                mock.patch.object(lab, "lock_project", return_value=io.StringIO()), \
                mock.patch.object(lab, "compose") as compose, \
                mock.patch.object(parity_lab, "capture_service"), \
                mock.patch.object(lab, "run_locked", side_effect=RuntimeError("server failed")) as run:
            lanes, diffs, image = parity_lab.run([probe], Path(self.root) / "lab")
        self.assertIsNone(image)
        self.assertFalse(run.call_args.args[0].self)
        self.assertEqual(compose.call_args.args, ("--profile", "diff", "down", "-v"))
        self.assertEqual(compose.call_args.kwargs["env"]["COMPOSE_PROJECT_NAME"], "coagulate-parity")
        self.assertEqual(parity_map.batch_report([probe], lanes, diffs)["parity"][0]["status"], "missing")

    def test_batch_attributes_same_block_states_by_id_and_tick(self):
        from harness.diff import parity_map
        a = self.probe()
        b = self.probe("block/2/placement", pos=[1, -60, 0])
        for state, probe in enumerate((a, b), 1):
            probe["entry"] = "minecraft:oak_log"
            probe["details"].update(state_id=state, state=f"minecraft:oak_log[axis={'xy'[state - 1]}]")
        reads = {key: p["details"]["state"] for p in (a, b) for key in parity_map.planned_reads(p)}
        lanes = {"java-ref": reads, "coagulate": reads.copy()}

        def statuses(diffs):
            report = parity_map.batch_report([a, b], lanes, diffs)
            return [row["status"] for row in report["parity"]]

        self.assertEqual(statuses([]), ["pass", "pass"])
        self.assertEqual(statuses([{"kind": "run", "key": "java-ref/missing"}]), ["missing", "missing"])
        self.assertEqual(statuses([parity_map_diff(a["pos"])]), ["fail", "pass"])
        unknown = {"kind": "trace", "detail": "minecraft:oak_log placement"}
        self.assertEqual(statuses([unknown]), ["fail", "fail"])
        report = parity_map.batch_report([a, b], lanes, [unknown])
        self.assertEqual(report["unassigned"], [0])
        self.assertEqual([row["diffs"] for row in report["parity"]], [1, 1])
        lanes["coagulate"][(b["id"], "live", 1)] = a["details"]["state"]
        self.assertEqual(statuses([]), ["pass", "fail"])
        self.assertEqual(parity_map.batch_report([a, b], lanes, [])["differences"][0]["tick"], 1)

def parity_map_diff(place: list) -> dict:
    from harness.diff.records import cell
    return {"scenario": "s", "kind": "world", "key": "chunk", "field": "blocks", "cells": [cell(place, "a", "b")]}


class ProofWorkersTest(unittest.TestCase):
    def test_workers_get_the_rule_state(self):
        """diffs_for gives the same result with worker processes as in one process, and each job compares
        with the rule state of the call (DISABLED and PROOF_ENABLED)."""
        from harness.diff import prove_rules

        def fake(folder, *, self_test=False, skip_capture=False):
            if skip_capture and os.path.basename(folder) == "c":
                return {"capture_only": True}
            return {"negative_control": False, "diffs": [{"scenario": os.path.basename(folder), "kind": "k", "key": "x",
                                                          "field": ",".join(sorted(canon.DISABLED | canon.PROOF_ENABLED))}]}
        with tempfile.TemporaryDirectory() as run:
            for name in ("a", "b", "c"):
                os.makedirs(os.path.join(run, name))
                with open(os.path.join(run, name, "scenario.json"), "w") as handle:
                    json.dump({"capture_only": name == "c"}, handle)
            results = {}
            for jobs in ("1", "2"):
                with mock.patch.dict(os.environ, {"PROVE_JOBS": jobs}), mock.patch.object(prove_rules, "_POOL", None), \
                        mock.patch.object(prove_rules.compare_runs, "compare_scenario", fake):
                    canon.DISABLED.add("chunk_order")
                    try:
                        results[jobs] = prove_rules.diffs_for([run])
                        self.assertEqual(canon.DISABLED, {"chunk_order"})
                    finally:
                        canon.DISABLED.clear()
                        if prove_rules._POOL:
                            prove_rules._POOL.shutdown()
            self.assertEqual(results["1"], results["2"])
            self.assertEqual([(d["scenario"], d["field"]) for d in results["2"]], [("a", "chunk_order"), ("b", "chunk_order")])


class RunnerBarrierTest(unittest.TestCase):
    class FakeBot:
        def __init__(self, fail: bool = False):
            self.synced, self.fail = [], fail
            self.local_port, self.errors, self.disconnect_reason, self.undecoded = 1, [], None, set()

        def alive(self):
            return True

        def sync(self, value, timeout):
            if self.fail:
                from harness.joinkit.bot import BotError
                raise BotError("no Pong Response")
            self.synced.append(value)

        def close(self):
            pass

    def runner(self, command):
        from harness.diff import runner
        fake = runner.Runner.__new__(runner.Runner)
        fake.args = types.SimpleNamespace(server="java-ref")
        fake.rcon = types.SimpleNamespace(command=command, broken="")
        fake.bots, fake.records = {}, []
        return fake

    def test_view_distance_reaches_the_joining_client(self):
        from harness.diff import runner
        fake = self.runner(lambda _: "The game time is 1 tick(s)")
        fake.args.via, fake.args.port = "proxy", 25565
        scenario = {"name": "edge", "prelude": [], "steps": [{"join": "Alice", "settle": 0}]}
        with mock.patch.object(runner, "register_player"), mock.patch.object(runner, "Bot") as bot:
            for options, distance in (({}, 4), ({"view_distance": 10}, 10)):
                fake.run(scenario | options)
                self.assertEqual(bot.call_args.kwargs["view_distance"], distance)
            for bad in (True, 1, 33, "10"):
                with self.assertRaises(ValueError):
                    fake.run(scenario | {"view_distance": bad})

    def test_step_ends_after_rcon_and_pong(self):
        from harness.diff import runner
        sent = []
        fake = self.runner(lambda text: sent.append(text) or "The game time is 120 tick(s)")
        fake.bots = {"Alice": self.FakeBot()}
        self.assertEqual(fake.barrier(3), "The game time is 120 tick(s)")
        self.assertEqual((sent, fake.bots["Alice"].synced), (["time query gametime"], [runner.BARRIER_PING + 3]))

    def run_scenario(self, fake, bot) -> dict:
        from harness.diff import runner

        def do(kind, value):
            if kind == "join":
                fake.bots["Alice"] = bot
            return "done"
        fake.do = do
        with mock.patch.object(runner.time, "sleep", lambda seconds: None):
            return fake.run({"name": "s", "prelude": [], "steps": [{"join": "Alice"}, {"rcon": "list"}]})

    def test_step_timing_separates_command_settle_query_and_marker(self):
        from harness.diff import runner
        fake = self.runner(lambda _: "The game time is 7 tick(s)")
        fake.bots = {"Alice": self.FakeBot()}
        with mock.patch.object(runner.time, "sleep"), \
                mock.patch.object(runner.time, "monotonic_ns", side_effect=[1, 4, 14, 15, 20, 21, 28]):
            result = fake.run({"name": "timing", "prelude": [], "steps": [{"rcon": "list"}]})
        self.assertEqual(result["steps"][0]["timing_ns"],
                         {"action": 3, "settle": 10, "gametime": 5, "sync": {"Alice": 7}})

    def test_marker_reply_times_are_per_player(self):
        fake = self.runner(lambda _: "The game time is 7 tick(s)")
        fake.bots = {"Alice": self.FakeBot(), "Bob": self.FakeBot()}
        fake.bots["Alice"].sync = mock.Mock(return_value=8)
        fake.bots["Bob"].sync = mock.Mock(return_value=21)
        fake.barrier(2)
        self.assertEqual(fake.barrier_timing["tellraw"], {"Alice": 8, "Bob": 21})

    def test_barrier_timeout_fails_the_lane(self):
        def timeout(text):
            raise TimeoutError("timed out")
        result = self.run_scenario(self.runner(timeout), self.FakeBot())
        self.assertTrue(result["error"].startswith("barrier: TimeoutError"))
        self.assertEqual(len(result["steps"]), 1)
        self.assertIn("error", result["steps"][0])

    def test_missing_pong_fails_the_lane(self):
        result = self.run_scenario(self.runner(lambda text: "The game time is 7 tick(s)"), self.FakeBot(fail=True))
        self.assertTrue(result["error"].startswith("barrier: BotError"))
        self.assertIn("Alice", result["steps"][0]["timing_ns"]["sync"])

    def test_debug_lane_stops_when_the_command_channel_breaks(self):
        from harness.diff.rcon import Rcon
        fake = self.runner(None)
        fake.rcon = Rcon.__new__(Rcon)
        fake.rcon.next_id, fake.rcon.broken = 1, ""
        fake.rcon.sock = mock.Mock()
        fake.rcon.sock.recv.return_value = b""
        result = fake.run({"name": "debug", "prelude": [],
                           "steps": [{"rcon": "forceload add 307 223"}, {"save": True}]})
        step, = result["steps"]
        self.assertEqual(result["error"], "ConnectionError: RCON connection closed")
        self.assertEqual(step["error"], result["error"])
        self.assertEqual(step["input"], "forceload add 307 223")

    def test_recoverable_action_failure_keeps_later_observations(self):
        fake = self.runner(mock.Mock(side_effect=[ValueError("bad action"), "ok"]))
        result = fake.run({"name": "debug", "prelude": [],
                           "steps": [{"rcon": "list"}, {"rcon": "seed"}]})
        first, second = result["steps"]
        self.assertEqual(first["error"], "ValueError: bad action")
        self.assertEqual(second["output"], "ok")

    def test_save_timeout_survives_a_failed_clock_query(self):
        from harness.diff import runner
        command = mock.Mock(side_effect=[TimeoutError("save timed out"), ConnectionError("connection unusable")])
        fake = self.runner(command)
        fake.bots = {"Probe": self.FakeBot()}
        with mock.patch.object(runner.time, "monotonic_ns", side_effect=[1, 101, 102, 103, 108]):
            result = fake.run({"name": "gravity", "prelude": [],
                               "steps": [{"save": True, "settle": 0}, {"rcon": "list"}]})
        step, = result["steps"]
        self.assertEqual(command.call_args_list, [mock.call("save-all flush"), mock.call("time query gametime")])
        self.assertEqual(result["error"], "TimeoutError: save timed out; barrier: ConnectionError: connection unusable")
        self.assertEqual(step["error"], result["error"])
        self.assertIsNone(step["output"])
        self.assertNotIn("end_game_time", step)
        self.assertEqual(step["timing_ns"], {"action": 100, "settle": 1, "gametime": 5, "sync": {}})

    def test_invalid_game_time_reply_fails_the_lane(self):
        for reply in ("", "Unknown or incomplete command, see below for error", "The time is 120",
                      "An unexpected error occurred trying to execute that command", "The game time is x tick(s)",
                      "The game time is 120 tick(s) "):
            result = self.run_scenario(self.runner(lambda text, reply=reply: reply), self.FakeBot())
            self.assertTrue(result["error"].startswith("barrier: ConnectionError"), reply)
            self.assertEqual(len(result["steps"]), 1, reply)

    def test_valid_game_time_reply_is_recorded(self):
        result = self.run_scenario(self.runner(lambda text: "The game time is 120 tick(s)"), self.FakeBot())
        self.assertIsNone(result["error"])
        self.assertEqual([s["end_game_time"] for s in result["steps"]], ["The game time is 120 tick(s)"] * 2)


class SendStepTest(unittest.TestCase):
    """The 'send' step: any serverbound packet, field by field, with the packet id from the packets report."""

    def test_send_encodes_fields_and_placeholders(self):
        from harness.diff import runner
        with tempfile.TemporaryDirectory() as reports:
            with open(os.path.join(reports, "packets.json"), "w") as handle:
                json.dump({"play": {"serverbound": {"minecraft:entity_tag_query": {"protocol_id": 25}}}}, handle)
            with open(os.path.join(reports, "registries.json"), "w") as handle:
                json.dump({"minecraft:entity_type": {"entries": {"minecraft:horse": {"protocol_id": 60},
                                                                 "minecraft:pig": {"protocol_id": 61}}}}, handle)
            sent = []
            bot = types.SimpleNamespace(state="play", world=types.SimpleNamespace(login={"entity_id": 9}),
                                        nearest_entity=lambda type_id: 33 if type_id == 60 else None,
                                        send_raw=lambda packet_id, name, payload: sent.append((packet_id, name, payload)))
            fake = runner.Runner.__new__(runner.Runner)
            fake.bots = {"Alice": bot}
            with mock.patch.dict(os.environ, {"COAGULATE_REGISTRIES_JSON": os.path.join(reports, "registries.json")}), \
                    mock.patch.object(runner, "_PACKETS", None), mock.patch.object(runner, "_REGISTRIES", None):
                fields = [["varint", 7], ["varint", "$entity:minecraft:horse"], ["varint", "$self"], ["bool", True],
                          ["double", 1.5], ["string", "a"], ["position", [1, -60, 2]], ["hex", "ff"]]
                self.assertEqual(fake.do("send", ["Alice", "entity_tag_query", fields]), "sent")
                from harness.joinkit.bot import pack_position
                expected = b"\x07" + b"\x21" + b"\x09" + b"\x01" + struct.pack(">d", 1.5) + b"\x01a" + pack_position(1, -60, 2) + b"\xff"
                self.assertEqual(sent, [(25, "entity_tag_query", expected)])
                with self.assertRaises(ValueError):
                    fake.do("send", ["Alice", "entity_tag_query", [["varint", "$entity:minecraft:pig"]]])
                with self.assertRaises(ValueError):
                    fake.do("send", ["Alice", "entity_tag_query", [["vector", 1]]])
                with self.assertRaises(KeyError):
                    fake.do("send", ["Alice", "no_such_packet", []])


class RconTest(unittest.TestCase):
    class Socket:
        def __init__(self, replies):
            self.replies, self.sent = list(replies), []

        def sendall(self, data):
            self.sent.append(data)

        def recv(self, count):
            if not self.replies:
                raise TimeoutError("timed out")
            chunk = self.replies[0][:count]
            self.replies[0] = self.replies[0][count:]
            if not self.replies[0]:
                self.replies.pop(0)
            return chunk

    @staticmethod
    def reply(request_id: int, text: str, kind: int = 0) -> bytes:
        body = struct.pack("<ii", request_id, kind) + text.encode() + b"\x00\x00"
        return struct.pack("<i", len(body)) + body

    def rcon(self, replies):
        from harness.diff import rcon as runner
        rcon = runner.Rcon.__new__(runner.Rcon)
        rcon.next_id, rcon.broken = 5, ""
        rcon.sock = self.Socket(replies)
        return rcon

    def test_reply_to_another_request_breaks_the_connection(self):
        rcon = self.rcon([self.reply(4, "late seed reply")])
        with self.assertRaises(ConnectionError):
            rcon.command("list")
        sent = len(rcon.sock.sent)
        with self.assertRaises(ConnectionError):
            rcon.command("list")
        self.assertEqual(len(rcon.sock.sent), sent)

    def test_save_timeout_only_applies_to_flush_reply(self):
        from harness.diff import rcon as runner
        for success in (True, False):
            rcon = self.rcon([self.reply(5, "saved"), self.reply(6, "ok")] if success else [])
            changes = []
            rcon.sock.gettimeout = lambda: 15
            rcon.sock.settimeout = changes.append
            if success:
                self.assertEqual(rcon.command("save-all flush"), "saved")
                self.assertEqual(rcon.command("list"), "ok")
            else:
                with self.assertRaises(TimeoutError):
                    rcon.command("save-all flush")
                with self.assertRaises(ConnectionError):
                    rcon.command("list")
            self.assertEqual(changes, [runner.SAVE_REPLY_TIMEOUT, 15])

    def test_timeout_breaks_the_connection(self):
        rcon = self.rcon([])
        with self.assertRaises(TimeoutError):
            rcon.command("seed")
        rcon.sock.replies.append(self.reply(6, "late"))
        with self.assertRaises(ConnectionError):
            rcon.command("list")

    def test_send_timeout_breaks_the_connection(self):
        rcon = self.rcon([self.reply(5, "never read")])

        def timeout(data):
            rcon.sock.sent.append(data[:3])
            raise TimeoutError("timed out")
        rcon.sock.sendall = timeout
        with self.assertRaises(TimeoutError):
            rcon.command("seed")
        self.assertTrue(rcon.broken)
        sent = len(rcon.sock.sent)
        with self.assertRaises(ConnectionError):
            rcon.command("list")
        self.assertEqual(len(rcon.sock.sent), sent)

    def test_connect_waits_for_the_listener(self):
        from harness.diff import rcon as runner
        attempts = []

        def connect(address, timeout):
            attempts.append(address)
            if len(attempts) < 3:
                raise ConnectionRefusedError(111, "Connection refused")
            return self.Socket([self.reply(1, "", 2)])
        with mock.patch("socket.create_connection", connect), mock.patch.object(runner.time, "sleep", lambda s: None):
            rcon = runner.Rcon("java-ref", 25575, "secret")
        self.assertEqual(len(attempts), 3)
        self.assertFalse(rcon.broken)
        with mock.patch("socket.create_connection", lambda *a, **k: (_ for _ in ()).throw(ConnectionRefusedError(111, "x"))), \
                mock.patch.object(runner, "RCON_CONNECT_WAIT", 0), mock.patch.object(runner.time, "sleep", lambda s: None):
            with self.assertRaises(ConnectionRefusedError):
                runner.Rcon("java-ref", 25575, "secret")

    def test_matching_reply(self):
        self.assertEqual(self.rcon([self.reply(5, "There are 0 of a max of 20 players online")]).command("list"),
                         "There are 0 of a max of 20 players online")


class CollectTracesTest(unittest.TestCase):
    def test_trace_that_vanishes_is_skipped(self):
        """The proxy removes a frameless trace after the glob saw it: collect_traces goes on."""
        from harness.diff import orchestrate
        with tempfile.TemporaryDirectory() as out:
            folder = os.path.join(out, "proxy-traces", "java-ref")
            os.makedirs(folder)
            good = os.path.join(folder, "20261227T000001.000000Z-2.jsonl")
            with open(good, "w") as handle:
                for row in ({"type": "header", "peer": "1.2.3.4:5000", "server": "java-ref",
                             "protocol": 779, "version": "26.4.1", "format": 1,
                             "started": "2026-12-27T00:00:01+00:00"},
                            {"type": "frame", "seq": 0, "len": 1, "hex": "00"},
                            {"type": "end", "frames": 1, "errors": []}):
                    handle.write(json.dumps(row) + "\n")
            gone = os.path.join(folder, "20261227T000000.000000Z-1.jsonl")
            real_glob = orchestrate.glob.glob
            with mock.patch.object(orchestrate.glob, "glob", lambda pattern: [gone] + real_glob(pattern)), \
                    mock.patch.object(orchestrate, "TRACE_WAIT", 1):
                orchestrate.collect_traces(out, "java-ref", {"scenario": "s", "started": 0, "finished": 1800000000,
                                                            "bots": {"Alice": {"local_port": 5000}}},
                                           "java-ref", 0.0)
            self.assertTrue(os.path.isfile(os.path.join(out, "s", "java-ref", "traces", "Alice.jsonl")))


class WorldCopyTest(unittest.TestCase):
    """Testsuite #350: the world is copied only when two reads in a row are equal."""

    def archive(self, replies: list):
        from harness.diff import orchestrate
        calls = iter(replies)

        def compose(*args, **kwargs):
            code, data = next(calls)
            return types.SimpleNamespace(returncode=code, stdout=data, stderr=b"tar: file changed as we read it")
        with mock.patch.object(orchestrate, "compose", compose), mock.patch.object(orchestrate.time, "sleep", lambda s: None):
            return orchestrate.stable_world_archive("java-ref", {}, attempts=len(replies))

    def test_stable_copy(self):
        self.assertEqual(self.archive([(1, b""), (0, b"A"), (0, b"A")]), (b"A", None))
        self.assertEqual(self.archive([(0, b"A"), (0, b"B"), (0, b"B")]), (b"B", None))
        self.assertEqual(self.archive([(0, b"A"), (1, b""), (0, b"A"), (0, b"A")]), (b"A", None))

    def test_unstable_or_failing_copy_is_an_error(self):
        data, error = self.archive([(0, b"A"), (0, b"B"), (0, b"C")])
        self.assertIsNone(data)
        self.assertIn("kept changing", error)
        data, error = self.archive([(1, b""), (0, b"A"), (1, b"")])
        self.assertIsNone(data)
        self.assertIn("file changed", error)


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
            orchestrate.lane_failed(os.path.join(root, "join"), "coagulate", "coagulate", "runner failed (exit 1)")
            with open(os.path.join(lane, "result.json")) as handle:
                result = json.load(handle)
            self.assertEqual((result["error"], result["steps"]), ("runner failed (exit 1)", []))


class ProjectLockTest(unittest.TestCase):
    def test_second_caller_does_not_reset_the_lab(self):
        """A second orchestrate on the same Compose project stops before any compose command and makes no
        output folder; after the first releases the lock, a run can take it."""
        from harness.diff import orchestrate
        with tempfile.TemporaryDirectory() as root:
            calls = []
            args = types.SimpleNamespace(out=os.path.join(root, "second"), scenarios=[], servers="java-ref",
                                         self=True, lab_profile=None, verbose=False)
            with mock.patch.dict(os.environ, {"COAGULATE_LOCK_DIR": os.path.join(root, "locks")}), \
                    mock.patch.object(orchestrate, "project_name", lambda env: "coagulate-lab"), \
                    mock.patch.object(orchestrate, "compose", lambda *a, **k: calls.append(a)):
                first = orchestrate.lock_project("coagulate-lab")
                self.assertIsNotNone(first)
                self.assertEqual(orchestrate.run(args), 3)
                self.assertEqual(calls, [])
                self.assertFalse(os.path.exists(args.out))
                other = orchestrate.lock_project("other-project")
                self.assertIsNotNone(other)
                other.close()
                first.close()
                again = orchestrate.lock_project("coagulate-lab")
                self.assertIsNotNone(again)
                again.close()


class SelfCheckTest(unittest.TestCase):
    """harness/diff/self_check.sh with stub commands: the run status survives a good proof, a missing
    report fails, the proof gets exactly the retained run folders, and only owned run folders go."""

    SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "self_check.sh")
    OLD = ("20261201T000000Z", "20261202T000000Z", "20261203T000000Z")

    def check(self, orchestrate_status: int, write_report: bool, keep: str = "3", *, proof_status=0, interrupted=None) -> tuple:
        import subprocess
        with tempfile.TemporaryDirectory() as root:
            self_dir = os.path.join(root, "scratch", "harness", "runs", "self")
            for index, old in enumerate(self.OLD + ("notes",)):
                os.makedirs(os.path.join(self_dir, old))
                if old != interrupted:
                    with open(os.path.join(self_dir, old, "report.json"), "w") as report:
                        report.write("{}")
                os.utime(os.path.join(self_dir, old), (1000 + index, 1000 + index))
            orchestrate = os.path.join(root, "orchestrate.sh")
            with open(orchestrate, "w") as handle:
                handle.write(f"#!/bin/sh\ntouch {root}/orchestrate-ran\nwhile [ \"$1\" != --out ]; do shift; done\n"
                             + (("mkdir -p \"$2\"\necho '{}' > \"$2/report.json\"\n") if write_report else "")
                             + f"exit {orchestrate_status}\n")
            prove = os.path.join(root, "prove.sh")
            with open(prove, "w") as handle:
                handle.write(f"#!/bin/sh\necho \"$@\" > {root}/prove-args\nexit {proof_status}\n")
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
            listed = sorted(name for name in os.listdir(self_dir) if not name.startswith("."))
            return status, [os.path.basename(a) for a in args[2:]], listed, ran

    def test_concurrent_self_check_does_nothing(self):
        """While another self check holds the lock: exit 3, the orchestrator is not started and nothing is
        pruned, also with SELF_KEEP=1."""
        import fcntl
        import subprocess
        with tempfile.TemporaryDirectory() as root:
            self_dir = os.path.join(root, "scratch", "harness", "runs", "self")
            for old in self.OLD:
                os.makedirs(os.path.join(self_dir, old))
            orchestrate = os.path.join(root, "orchestrate.sh")
            with open(orchestrate, "w") as handle:
                handle.write(f"#!/bin/sh\ntouch {root}/orchestrate-ran\nexit 0\n")
            os.chmod(orchestrate, 0o755)
            with open(os.path.join(self_dir, ".self_check.lock"), "a") as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                env = dict(os.environ, COAGULATE_CACHE=root, SELF_CHECK_ORCHESTRATE=orchestrate,
                           SELF_CHECK_PROVE="true", SELF_KEEP="1")
                env.pop("COAGULATE_RUNS", None)
                status = subprocess.run(["bash", self.SCRIPT], env=env, capture_output=True).returncode
            self.assertEqual(status, 3)
            self.assertFalse(os.path.exists(os.path.join(root, "orchestrate-ran")))
            self.assertEqual(sorted(n for n in os.listdir(self_dir) if not n.startswith(".")), list(self.OLD))

    def stub_run(self, root: str, orchestrate_body: str, before=None) -> tuple:
        """self_check.sh with a fixed date (so the run path is known before the run) and stub commands."""
        import subprocess
        self_dir = os.path.join(root, "scratch", "harness", "runs", "self")
        for old in self.OLD:
            os.makedirs(os.path.join(self_dir, old))
        bin_dir = os.path.join(root, "bin")
        os.makedirs(bin_dir)
        stubs = {"date": "#!/bin/sh\necho 20261227T120000Z\n",
                 "orchestrate.sh": f"#!/bin/sh\ntouch {root}/orchestrate-ran\n" + orchestrate_body,
                 "prove.sh": f"#!/bin/sh\ntouch {root}/prove-ran\nexit 0\n"}
        for name, body in stubs.items():
            with open(os.path.join(bin_dir, name), "w") as handle:
                handle.write(body)
            os.chmod(os.path.join(bin_dir, name), 0o755)
        if before:
            before(os.path.join(self_dir, "20261227T120000Z"))
        env = dict(os.environ, COAGULATE_CACHE=root, SELF_KEEP="1", PATH=bin_dir + os.pathsep + os.environ["PATH"],
                   SELF_CHECK_ORCHESTRATE=os.path.join(bin_dir, "orchestrate.sh"),
                   SELF_CHECK_PROVE=os.path.join(bin_dir, "prove.sh"))
        env.pop("COAGULATE_RUNS", None)
        status = subprocess.run(["bash", self.SCRIPT], env=env, capture_output=True).returncode
        listed = sorted(n for n in os.listdir(self_dir) if not n.startswith("."))
        return (status, os.path.exists(os.path.join(root, "orchestrate-ran")),
                os.path.exists(os.path.join(root, "prove-ran")), listed)

    def test_busy_compose_project_stops_before_the_report_check(self):
        """orchestrate exits 3 (project busy) while a report.json for the same time exists: exit 3, no proof,
        nothing pruned."""
        def stale(path):
            os.makedirs(path)
            with open(os.path.join(path, "report.json"), "w") as handle:
                handle.write("{}")
        with tempfile.TemporaryDirectory() as root:
            status, _, proved, listed = self.stub_run(root, "exit 3\n")
            self.assertEqual((status, proved), (3, False))
            self.assertEqual(listed, list(self.OLD))
        with tempfile.TemporaryDirectory() as root:
            status, ran, proved, listed = self.stub_run(root, "exit 3\n", before=stale)
            self.assertEqual((status, ran, proved), (2, False, False))
            self.assertEqual(listed, sorted(self.OLD + ("20261227T120000Z",)))

    def test_existing_run_path_is_refused(self):
        with tempfile.TemporaryDirectory() as root:
            status, ran, proved, listed = self.stub_run(
                root, "while [ \"$1\" != --out ]; do shift; done\nmkdir -p \"$2\"\necho '{}' > \"$2/report.json\"\n",
                before=os.makedirs)
            self.assertEqual((status, ran, proved), (2, False, False))
            self.assertEqual(listed, sorted(self.OLD + ("20261227T120000Z",)))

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

    def test_interrupted_run_survives_retention_without_displacing_evidence(self):
        oldest, completed, interrupted = self.OLD
        for proof in (0, 7):
            with self.subTest(proof=proof):
                status, proved, kept, _ = self.check(0, True, keep="2", proof_status=proof, interrupted=interrupted)
                self.assertEqual(status, proof)
                self.assertEqual(proved[1:], [completed])
                self.assertIn(interrupted, kept)
                self.assertEqual(oldest in kept, proof != 0)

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

    @staticmethod
    def named(name: str, kind: int, payload: bytes) -> bytes:
        return bytes([kind]) + struct.pack(">H", len(name)) + name.encode() + payload

    def item_nbt(self) -> bytes:
        named = self.named
        components = (named("minecraft:damage", 3, struct.pack(">i", 5))
                      + named("minecraft:repair_cost", 1, b"\x02")
                      + named("custom", 2, struct.pack(">h", 7))
                      + named("ticks", 4, struct.pack(">q", 9))
                      + named("ratio", 5, struct.pack(">f", 0.5))
                      + named("bytes", 7, struct.pack(">i", 2) + b"\x01\xff")
                      + named("ints", 11, struct.pack(">iii", 2, 1, 3))
                      + named("longs", 12, struct.pack(">iq", 1, 4))
                      + named("lore", 9, b"\x08" + struct.pack(">i", 2) + b"\x00\x01b\x00\x01a")
                      + named("empty", 9, b"\x03" + struct.pack(">i", 0))
                      + named("mixed", 9, b"\x0a" + struct.pack(">i", 1) + named("", 3, struct.pack(">i", 1)) + b"\x00")
                      + b"\x00")
        return named("", 10, named("components", 10, components) + b"\x00")

    def test_typed_read_keeps_tag_types(self):
        from harness.diff import anvil
        from harness.joinkit.wire import Tag
        root = anvil.read_named_nbt(self.item_nbt(), typed=True)
        c = root.value["components"].value
        self.assertEqual(root.type, "compound")
        self.assertEqual(c["minecraft:damage"], Tag("int", 5))
        self.assertEqual(c["minecraft:repair_cost"], Tag("byte", 2))
        self.assertEqual((c["custom"], c["ticks"], c["ratio"]), (Tag("short", 7), Tag("long", 9), Tag("float", 0.5)))
        self.assertEqual((c["bytes"], c["ints"], c["longs"]),
                         (Tag("byte_array", [1, -1]), Tag("int_array", [1, 3]), Tag("long_array", [4])))
        self.assertEqual(c["lore"], Tag("list", [Tag("string", "b"), Tag("string", "a")], "string"))
        self.assertEqual(c["empty"], Tag("list", [], "int"))
        self.assertEqual(c["mixed"], Tag("list", [Tag("compound", {"": Tag("int", 1)})], "compound"))
        self.assertNotEqual(Tag("int", 2), Tag("byte", 2))
        self.assertNotEqual(c["ints"], Tag("list", [Tag("int", 1), Tag("int", 3)], "int"))

    def test_default_read_is_unchanged(self):
        from harness.diff import anvil
        c = anvil.read_named_nbt(self.item_nbt())["components"]
        self.assertEqual((c["minecraft:repair_cost"], c["ints"], c["mixed"], c["lore"]), (2, [1, 3], [1], ["b", "a"]))

    def test_typed_read_chunks(self):
        from harness.diff import anvil
        import zlib
        with tempfile.TemporaryDirectory() as world:
            folder = anvil.region_folder(world)
            os.makedirs(folder)
            payload = zlib.compress(self.item_nbt())
            chunk = struct.pack(">i", len(payload) + 1) + b"\x02" + payload
            header = struct.pack(">I", (2 << 8) | 1) + bytes(4092) + bytes(4096)
            with open(os.path.join(folder, "r.0.0.mca"), "wb") as handle:
                handle.write(header + chunk + bytes(4096 - len(chunk)))
            typed = anvil.read_chunks(world, typed=True)
            plain = anvil.read_chunks(world)
        self.assertEqual(typed[(0, 0)].value["components"].value["minecraft:repair_cost"].type, "byte")
        self.assertEqual(plain[(0, 0)]["components"]["minecraft:repair_cost"], 2)

    def test_typed_read_rejects_bad_input(self):
        from harness.diff import anvil
        from harness.joinkit.wire import DecodeError
        for data in (self.named("", 10, b"\x09\x00\x01l\x0d" + struct.pack(">i", 1)),
                     self.named("", 10, b"\x09\x00\x01l\x00" + struct.pack(">i", 2)),
                     self.named("", 10, b"\x0b\x00\x01a" + struct.pack(">i", 1 << 30)),
                     self.named("", 10, b"\x03\x00\x01i\x00")):
            with self.assertRaises((DecodeError, anvil.AnvilError)):
                anvil.read_named_nbt(data, typed=True)

    def test_typed_read_random_bytes_never_crash(self):
        from harness.diff import anvil
        from harness.joinkit.wire import DecodeError
        import random
        generator = random.Random(94)
        base = self.item_nbt()
        for _ in range(3000):
            data = bytearray(base)
            for _ in range(generator.randint(1, 6)):
                data[generator.randrange(len(data))] = generator.randrange(256)
            try:
                anvil.read_named_nbt(bytes(data[:generator.randint(1, len(data))]), typed=True)
            except (DecodeError, anvil.AnvilError):
                pass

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
