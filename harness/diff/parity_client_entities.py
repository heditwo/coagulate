"""Observe an authenticated player or the fishing bobber cast by that player."""

import struct
from uuid import UUID

from harness.diff import anvil, canon, plan, snbt
from harness.joinkit import decoders, wire
from harness.suite import inventory, results
from harness.suite.client_blocks import verify_client_blocks
from harness.suite.entity_data import tagged_entity_data
from harness.suite.parity_map import probes as manifest_probes
from harness.suite.records import read_json, same_input
from harness.suite.saved import component_value
from harness.suite.trace import step_frames

VARIANTS = ("player", "fishing_bobber")
LABELS = {"player": "Probe", "fishing_bobber": "Fishing Bobber"}
TICKS = (0, 1, 4, 20)
PLAYER_FIELDS = {"Dimension": '"minecraft:overworld"', "DataVersion": "5141", "Inventory": [],
                 "playerGameType": "1", "SelectedItemSlot": "0", "Health": "20.0f"}


def scenario(probes):
    if len(probes) != 1 or probes[0]["variant"] not in VARIANTS:
        raise ValueError("expected one client entity")
    probe, = probes
    variant = probe["variant"]
    if not same_input(probes, list(manifest_probes("entities", variant))):
        raise ValueError("client entity does not match the manifest")
    x, y, z = probe["pos"]
    tag = probe["details"]["tag"]
    target = f"type={probe['entry']}"
    steps = [{"rcon": f"forceload add {x} {z}"}, {"wait_ticks": 40},
             {"rcon": "tick freeze", "expect": "The game is frozen"}, {"join": "Probe"},
             {"rcon": "gamemode creative Probe", "expect": "Set Probe's game mode to Creative Mode"},
             {"rcon": f"setblock {x} {y-1} {z} minecraft:stone", "expect": f"Changed the block at {x}, {y-1}, {z}"},
             {"rcon": f"tp Probe {x}.5 {y} {z}.5 0 0", "settle": 2,
              "expect": f"Teleported Probe to {x + 0.5:.6f}, {y:.6f}, {z + 0.5:.6f}"},
             {"client_block": ["Probe", x, y-1, z], "expect": "minecraft:stone"}]
    if variant == "fishing_bobber":
        steps.extend([{"hold": ["Probe", "minecraft:fishing_rod", 0], "expect": "held"},
                      {"rcon": "data get entity Probe Inventory"}, {"use_item": "Probe", "expect": "used"}])
    steps.extend([{"rcon": f"execute if entity @e[{target}]", "expect": "Test passed. Count: 1"},
                  {"rcon": f"tag @e[{target}] add {tag}", "expect": f"Added tag '{tag}' to {LABELS[variant]}"}])
    owners = {}
    previous = 0
    for tick in TICKS:
        if tick:
            delta = tick - previous
            steps.extend([{"rcon": f"tick step {delta}", "expect": f"Stepping {delta} tick(s)"},
                          {"wait_ticks": delta + 4}])
        steps.extend([{"rcon": "time query gametime"},
                      {"rcon": f"execute if entity @e[{target},tag={tag}]", "expect": "Test passed. Count: 1"}])
        owners[len(plan.PRELUDE) + len(steps)] = (probe, tick, variant)
        steps.extend([{"rcon": f"data get entity @e[{target},tag={tag},limit=1]"}, {"rcon": "time query gametime"}])
        previous = tick
    steps.extend([{"leave": "Probe"}, {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    return {"name": variant, "profile": "flat-online", "steps": steps}, owners


def observations(scenario, owners, result):
    steps = result["steps"]
    if (result.get("error") or result.get("errors") or result.get("scenario") != scenario["name"]
            or set(result["bots"]) != {"Probe"} or result["bots"]["Probe"]["errors"] != []
            or result["bots"]["Probe"]["disconnect_reason"] is not None or plan.check(scenario, steps)):
        raise ValueError("invalid client entity lane")
    plan.require_flat_prelude(scenario, steps)
    plan.require_probe_setup(steps)
    clocks = iter(t for t in TICKS for _ in range(2))
    origin = identity = None
    reads = {}
    for i, step in enumerate(steps):
        output = step.get("output")
        if step.get("error") or step.get("errors") or ("expect" in step and output != step["expect"]):
            raise ValueError(f"failed client entity step {i}")
        if step["phase"] == "prelude":
            continue
        if step["input"] == "data get entity Probe Inventory":
            if not results.hand_matches({"hold": ["Probe", "minecraft:fishing_rod", 0]}, output):
                raise ValueError("missing fishing rod")
        if step["input"] == "time query gametime":
            tick = next(clocks)
            clock = plan.game_time(output)
            if clock is None:
                raise ValueError("missing client entity clock")
            if origin is None:
                origin = clock
            if clock != origin + tick:
                raise ValueError("wrong client entity clock")
        if i not in owners:
            continue
        probe, expected, variant = owners[i]
        if tick != expected or step.get("end_game_time") != f"The game time is {origin + tick} tick(s)":
            raise ValueError("client entity read outside frozen window")
        if not isinstance(output, str) or not tagged_entity_data(probe["details"]["tag"], output):
            raise ValueError("invalid client entity data")
        label, _, payload = output.partition(canon.ENTITY_DATA)
        data = snbt.parse(payload)
        if label != LABELS[variant]:
            raise ValueError("wrong client entity label")
        if variant == "player":
            for field, value in PLAYER_FIELDS.items():
                if data.get(field) != value:
                    raise ValueError(f"unexpected live player {field}")
            x, y, z = probe["pos"]
            if [float(v[:-1]) for v in data["Pos"]] != [x + 0.5, y, z + 0.5]:
                raise ValueError("wrong player or position")
        if identity is not None and data["UUID"] != identity:
            raise ValueError("client entity UUID changed")
        identity = data["UUID"]
        reads[probe["id"], "live", tick] = output
    plan.require_frozen_barriers(steps, origin)
    return reads


def login_identity(path):
    from harness.joinkit.client import SB
    from harness.suite.trace import complete_trace

    if not complete_trace(path, authenticated=True):
        raise ValueError("incomplete authenticated login trace")
    profile = wire.offline_uuid("Probe")
    sequence = (("c2s", "login", "hello"), ("s2c", "login", "login_finished"), ("s2c", "play", "login"))
    expected = iter(sequence)
    names = decoders.clientbound_names()
    login = None
    with path.open() as stream:
        for frame in map(read_json, stream):
            if frame.get("type") != "frame":
                continue
            direction, state, name = frame["dir"], frame["state"], frame["name"]
            if state != "login" and not (state == "play" and direction == "s2c"):
                continue
            packet, reader = wire.split_id(bytes.fromhex(frame["hex"]))
            if type(frame["id"]) is not int or packet != frame["id"]:
                raise ValueError("wrong login packet ID")
            if direction == "c2s":
                if SB.get((state, name)) != packet:
                    raise ValueError("wrong serverbound login packet")
            elif direction != "s2c" or names.get((state, packet)) != name:
                raise ValueError("wrong clientbound login packet")
            key = direction, state, name
            if key not in sequence:
                continue
            if next(expected, None) != key:
                raise ValueError("unexpected login packet order")
            if name == "hello":
                if reader.string(16) != "Probe" or reader.uuid() != profile:
                    raise ValueError("unexpected client hello")
            else:
                value = decoders.DECODERS[state, name](reader, decoders.World())
                if name == "login_finished":
                    if value["name"] != "Probe" or value["uuid"] != profile:
                        raise ValueError("unexpected player profile")
                else:
                    if not value["online_mode"]:
                        raise ValueError("invalid online login")
                    login = value
            reader.end(name)
    if login is None:
        raise ValueError("missing login")
    return profile, login["entity_id"]


def check_player(profile, data, saved):
    if UUID(bytes=struct.pack(">4i", *map(int, data["UUID"][1]))) != profile:
        raise ValueError("player UUID differs from login")
    for field in ("UUID", "Pos", "Tags", "Motion", "Rotation", *PLAYER_FIELDS):
        if field not in saved or field not in data or component_value(saved[field]) != component_value(data[field]):
            raise ValueError(f"saved player differs at {field}")


def check_hook(trace, steps, player_id, data):
    cast = next(i for i, step in enumerate(steps) if step["kind"] == "use_item")
    last_read = max(i for i, step in enumerate(steps) if step["kind"] == "rcon"
                    and step["input"].startswith("data get entity @e[type=minecraft:fishing_bobber,"))
    kind = inventory.registry_entries("minecraft:entity_type")["minecraft:fishing_bobber"]["protocol_id"]
    expected = UUID(bytes=struct.pack(">4i", *map(int, data["UUID"][1])))
    expected_position = struct.pack(">3d", *(float(v[:-1]) for v in data["Pos"]))
    hook = None
    names = {"add_entity", "remove_entities", "respawn"}
    for index, frame in step_frames(trace, steps, "s2c", names, authenticated=True, verify_clientbound=True):
        if index > last_read:
            continue
        name = frame["name"]
        packet, reader = wire.split_id(bytes.fromhex(frame["hex"]))
        if packet != decoders.CLIENTBOUND["play"].index(name) or packet != frame["id"]:
            raise ValueError("wrong fishing packet ID")
        if name == "respawn":
            if hook is not None:
                raise ValueError("respawn during fishing hook observations")
            continue
        if name == "remove_entities":
            removed = reader.array(reader.varint, 1 << 16)
            reader.end(name)
            if hook in removed:
                raise ValueError("fishing hook removed before final read")
            continue
        entity, identity, entity_type = reader.varint(), reader.uuid(), reader.varint()
        position = reader.take(24)
        decoders.lp_vec3(reader)
        reader.take(3)
        owner = reader.varint()
        reader.end("add_entity")
        if entity == hook:
            raise ValueError("fishing hook replaced before final read")
        if entity_type != kind:
            if identity == expected:
                raise ValueError("wrong hook type")
            continue
        if hook is not None or index != cast or entity == player_id or identity != expected or owner != player_id:
            raise ValueError("wrong fishing hook spawn")
        if position != expected_position:
            raise ValueError("wrong fishing hook spawn position")
        hook = entity
    if hook is None:
        raise ValueError("missing fishing hook spawn")


def verify_lane(folder, result, probe, reads):
    trace = folder / "traces/Probe.jsonl"
    steps = result["steps"]
    joined = next(i for i, step in enumerate(steps) if step["kind"] == "join")
    try:
        verify_client_blocks(trace, result["server"], steps, "Probe", joined)
        profile, player_id = login_identity(trace)
        tick = TICKS[-1] if probe["variant"] == "player" else 0
        reading = reads[probe["id"], "live", tick]
        data = snbt.parse(reading.partition(canon.ENTITY_DATA)[2])
        if probe["variant"] == "player":
            path = folder / "world/players/data" / f"{profile}.dat"
            check_player(profile, data, anvil.read_nbt_file(path, typed=True).value)
        else:
            if inventory.missing_actions(trace, steps, "Probe"):
                raise ValueError("invalid rod packets")
            check_hook(trace, steps, player_id, data)
    except wire.DecodeError as error:
        raise ValueError("invalid client entity packet") from error
