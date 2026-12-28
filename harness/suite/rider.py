"""Check the mounted pig and effect recipients against the frozen vanilla run."""

import struct
from itertools import zip_longest

from harness.diff import snbt
from harness.joinkit import decoders, wire
from .inventory import entity_spawn, registry_entries
from .trace import step_frames

RIDE = "ride Alice mount @e[tag=mount,limit=1]"
RIDING = "execute as Alice on vehicle if entity @s[tag=mount]"
PIG_QUERY = "data get entity @e[tag=mount,limit=1]"
PACKETS = {"login", "respawn", "add_entity", "remove_entities", "set_passengers",
           "update_mob_effect", "remove_mob_effect"}
MOUNT = struct.pack(">4i", 40, 50, 60, 70)


def effect_commands(infinite):
    duration = wire.encode_varint(-1 if infinite else 100)
    give = "effect give @e[tag=mount,limit=1] speed " + ("infinite" if infinite else "5")
    yield give + " 0", "Applied 1 effect(s) to Pig", b"\x00" + duration + b"\x06"
    yield give + " 1 true", "Applied 1 effect(s) to Pig", b"\x01" + duration + b"\x00"
    yield "effect clear @e[tag=mount,limit=1] speed", "Removed 1 effect(s) from Pig", b""


def valid_effect_reads(records, *, infinite=False):
    reads = [row["output"] for row in records if row["input"] == PIG_QUERY]
    if len(reads) != 4:
        return False
    for tick, output in enumerate(reads):
        prefix = "Pig has the following entity data: "
        if not isinstance(output, str) or not output.startswith(prefix):
            return False
        pig = snbt.parse(output[len(prefix):])
        if (not isinstance(pig, dict) or pig.get("UUID") != ("I", ["40", "50", "60", "70"])
                or pig.get("Tags") != ['"mount"']):
            return False
        if tick in (0, 3):
            if "active_effects" in pig:
                return False
            continue
        effects = pig.get("active_effects")
        if not isinstance(effects, list) or len(effects) != 1 or not isinstance(effects[0], dict):
            return False
        effect = effects[0]
        duration = effect.get("duration")
        if infinite:
            if duration != "-1":
                return False
        elif not isinstance(duration, str) or not duration.isdecimal() or not 0 < int(duration) <= 100:
            return False
        expected = {"id": '"minecraft:speed"', "duration": duration, "show_icon": "1b"}
        if tick == 2:
            expected.update(amplifier="1b", show_icon="0b", show_particles="0b")
        if effect != expected:
            return False
    return True


def rider_failure(path, records, player, join, *, spawn_y=65.0, infinite=False):
    indices = {row["input"]: i for i, row in enumerate(records) if row["kind"] == "rcon"}
    mount = indices[RIDE]
    if records[mount]["output"] != "Alice started riding Pig" or not valid_effect_reads(records, infinite=infinite):
        return mount
    observer = "data get entity Bob Pos"
    position = "[0.5d, -59.0d, 0.5d]" if spawn_y == -59.0 else "[7.5d, 65.0d, 7.5d]"
    positions = [row["output"] for row in records if row["input"] == observer]
    if positions != ["Bob has the following entity data: " + position] * 4:
        return indices.get(observer, mount)
    riding = [row for row in records if row["input"] == RIDING]
    if len(riding) != 4 or any(row["output"] != "Test passed. Count: 1" for row in riding):
        return mount
    expected = []
    for command, reply, payload in effect_commands(infinite):
        index = indices[command]
        if records[index]["output"] != reply:
            return index
        if player == "Alice":
            expected.append((index, "update_mob_effect" if payload else "remove_mob_effect", payload))
    pig = rider = None
    world = decoders.World()
    received = []
    mounted = False
    speed = registry_entries("minecraft:mob_effect")["minecraft:speed"]["protocol_id"]
    pig_type = registry_entries("minecraft:entity_type")["minecraft:pig"]["protocol_id"]
    player_type = registry_entries("minecraft:entity_type")["minecraft:player"]["protocol_id"]
    try:
        for index, frame in step_frames(path, records, "s2c", PACKETS, verify_clientbound=True):
            name = frame["name"]
            raw = bytes.fromhex(frame["hex"])
            packet, reader = wire.split_id(raw)
            if packet != decoders.CLIENTBOUND["play"].index(name) or frame["id"] != packet:
                return index
            if name == "login":
                if world.login is not None:
                    return index
                login = decoders.login(reader, world)
                reader.end(name)
                if player == "Alice":
                    rider = login["entity_id"]
            elif name == "respawn":
                return index
            elif name == "remove_entities":
                removed = decoders.remove_entities(reader, world)
                reader.end(name)
                if index <= indices[RIDING] and (pig in removed or rider in removed):
                    return index
            elif name == "add_entity":
                if world.login is None:
                    return index
                entity, uuid = entity_spawn(raw, world)
                kind, position = world.entities[entity]
                if entity in (pig, rider, world.login["entity_id"]):
                    return index
                if uuid.bytes == MOUNT:
                    if kind != pig_type or pig is not None or position != (5.5, spawn_y, 5.5):
                        return index
                    pig = entity
                elif player == "Bob" and uuid == wire.offline_uuid("Alice"):
                    if kind != player_type or rider is not None:
                        return index
                    rider = entity
            elif name == "set_passengers":
                if reader.varint() != pig:
                    continue
                if index != mount or rider is None or rider == pig or reader.varint() != 1 or reader.varint() != rider:
                    return index
                reader.end(name)
                mounted = True
            else:
                if not mounted:
                    return mount
                if reader.varint() != pig or reader.varint() != speed:
                    return index
                received.append((index, name, reader.take(reader.remaining())))
    except wire.DecodeError:
        return join
    if not mounted:
        return mount
    for actual, wanted in zip_longest(received, expected):
        if actual is None:
            return wanted[0]
        if wanted is None:
            return actual[0]
        if actual != wanted:
            return min(actual[0], wanted[0])
    return None
