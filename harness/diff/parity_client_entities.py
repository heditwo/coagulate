"""Observe an authenticated player or the fishing bobber cast by that player."""

import struct
from uuid import UUID

from harness.diff import anvil, canon, compare_runs, plan, snbt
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
            match = compare_runs.GAME_TIME.fullmatch(output) if isinstance(output, str) else None
            if not match:
                raise ValueError("missing client entity clock")
            if origin is None:
                origin = int(match[1])
            if int(match[1]) != origin + tick:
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
            x, y, z = probe["pos"]
            if [float(v[:-1]) for v in data["Pos"]] != [x + 0.5, y, z + 0.5]:
                raise ValueError("wrong player or position")
        if identity is not None and data["UUID"] != identity:
            raise ValueError("client entity UUID changed")
        identity = data["UUID"]
        reads[probe["id"], "live", tick] = output
    return reads


def login_identity(path):
    profile = login = None
    with path.open() as stream:
        for frame in map(read_json, stream):
            if frame.get("dir") != "s2c":
                continue
            key = frame["state"], frame["name"]
            if key not in (("login", "login_finished"), ("play", "login")):
                continue
            packet, reader = wire.split_id(bytes.fromhex(frame["hex"]))
            if packet != frame["id"] or decoders.clientbound_names().get((key[0], packet)) != key[1]:
                raise ValueError("wrong login packet ID")
            value = decoders.DECODERS[key](reader, decoders.World())
            reader.end(key[1])
            if key[0] == "login":
                if profile or value["name"] != "Probe":
                    raise ValueError("unexpected player profile")
                profile = value["uuid"]
            else:
                if not profile or login or not value["online_mode"]:
                    raise ValueError("invalid online login")
                login = value
    if not login:
        raise ValueError("missing login")
    return profile, login["entity_id"]


def check_player(profile, data, saved):
    if UUID(bytes=struct.pack(">4i", *map(int, data["UUID"][1]))) != profile:
        raise ValueError("player UUID differs from login")
    for field in ("UUID", "Pos", "Tags", "Dimension"):
        if field not in saved or field not in data or component_value(saved[field]) != component_value(data[field]):
            raise ValueError(f"saved player differs at {field}")


def check_hook(trace, steps, player_id, data):
    cast = next(i for i, step in enumerate(steps) if step["kind"] == "use_item")
    kind = inventory.registry_entries("minecraft:entity_type")["minecraft:fishing_bobber"]["protocol_id"]
    expected = UUID(bytes=struct.pack(">4i", *map(int, data["UUID"][1])))
    found = False
    for index, frame in step_frames(trace, steps, "s2c", {"add_entity"}, authenticated=True):
        packet, reader = wire.split_id(bytes.fromhex(frame["hex"]))
        if packet != decoders.CLIENTBOUND["play"].index("add_entity") or packet != frame["id"]:
            raise ValueError("wrong spawn packet ID")
        entity, identity, entity_type = reader.varint(), reader.uuid(), reader.varint()
        if entity_type != kind:
            if identity == expected:
                raise ValueError("wrong hook type")
            continue
        reader.take(24)
        decoders.lp_vec3(reader)
        reader.take(3)
        owner = reader.varint()
        reader.end("add_entity")
        if found or index != cast or entity == player_id or identity != expected or owner != player_id:
            raise ValueError("wrong fishing hook spawn")
        found = True
    if not found:
        raise ValueError("missing fishing hook spawn")


def verify_lane(folder, result, probe, reads):
    trace = folder / "traces/Probe.jsonl"
    steps = result["steps"]
    joined = next(i for i, step in enumerate(steps) if step["kind"] == "join")
    try:
        verify_client_blocks(trace, result["server"], steps, "Probe", joined)
        profile, player_id = login_identity(trace)
        final = reads[probe["id"], "live", TICKS[-1]]
        data = snbt.parse(final.partition(canon.ENTITY_DATA)[2])
        if probe["variant"] == "player":
            path = folder / "world/players/data" / f"{profile}.dat"
            check_player(profile, data, anvil.read_nbt_file(path, typed=True).value)
        else:
            if inventory.missing_actions(trace, steps, "Probe"):
                raise ValueError("invalid rod packets")
            check_hook(trace, steps, player_id, data)
    except wire.DecodeError as error:
        raise ValueError("invalid client entity packet") from error
