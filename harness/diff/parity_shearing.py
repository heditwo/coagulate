"""Shear one mooshroom and count its individual item entities before any merge tick."""

import struct

from harness.diff import anvil, parity_map, parity_summon_save, plan
from harness.joinkit.wire import Tag
from harness.suite import inventory
from harness.suite.client_blocks import verify_client_blocks

TABLE = "minecraft:shearing/mooshroom"
UUID = (1, 2, 3, 4)


def supported(probe):
    return (probe["registry"] == "loot_table" and probe["variant"] == "roll"
            and probe["details"]["context"] == "minecraft:shearing"
            and probe["entry"] in (TABLE + "/brown", TABLE + "/red")
            and probe["details"]["random_sequence"] == probe["entry"])


def scenario(probes):
    if len(probes) != 1 or not supported(probes[0]):
        raise ValueError("expected one mooshroom shearing table")
    parity_map.check_inputs(probes)
    probe, = probes
    x, y, z = probe["pos"]
    color = probe["entry"].split("/")[-1]
    seed = probe["details"]["loot_seed"]
    target = f'{{Type:"{color}",NoAI:1b,UUID:[I;{",".join(map(str, UUID))}]}}'
    item = f'{{Item:{{id:"minecraft:{color}_mushroom",count:1}}}}'
    feet = (x + 0.5, y, z + 2.5)
    destination = ", ".join(f"{coord:.6f}" for coord in feet)
    steps = [{"rcon": f"forceload add {x} {z}"}, {"wait_ticks": 40},
             {"rcon": "tick freeze", "expect": "The game is frozen"}, {"join": "Probe"},
             {"rcon": "gamemode creative Probe", "expect": "Set Probe's game mode to Creative Mode"},
             {"rcon": f"fill {x-1} {y-1} {z-1} {x+1} {y-1} {z+3} minecraft:stone",
              "expect": "Successfully filled 15 block(s)"},
             {"rcon": "tp Probe " + " ".join(map(str, feet)), "expect": f"Teleported Probe to {destination}", "settle": 2},
             {"client_block": ["Probe", x, y - 1, z], "expect": "minecraft:stone"},
             {"rcon": f"summon minecraft:mooshroom {x} {y} {z} {target}", "expect": "Summoned new Mooshroom"},
             {"rcon": f"execute if entity @e[type=minecraft:mooshroom,nbt={target}]", "expect": "Test passed. Count: 1"},
             {"hold": ["Probe", "minecraft:shears", 0], "expect": "held"},
             {"rcon": "time query gametime"},
             {"rcon": "execute if entity @e[type=minecraft:item]", "expect": "Test failed"}]
    # Nested tables use the parent loot context and its random source.
    for table in (probe["entry"], TABLE):
        steps.append({"rcon": f"random reset {table} {seed} false false", "expect": f"Reset random sequence {table}"})
    steps.extend([{"interact": ["Probe", "minecraft:mooshroom"], "expect": "done"},
                  {"rcon": "execute if entity @e[type=minecraft:mooshroom]", "expect": "Test failed"},
                  {"rcon": "execute if entity @e[type=minecraft:cow]", "expect": "Test passed. Count: 1"},
                  {"rcon": "execute if entity @e[type=minecraft:item]", "expect": "Test passed. Count: 5"}])
    index = len(plan.PRELUDE) + len(steps)
    steps.extend([{"rcon": f"execute if entity @e[type=minecraft:item,nbt={item}]", "expect": "Test passed. Count: 5"},
                  {"rcon": "time query gametime"}, {"leave": "Probe", "expect": "left"},
                  {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    return {"name": "mooshroom-loot", "profile": "flat-online", "steps": steps}, {index: (probe, 0, "drops")}


def observations(case, owners, result):
    steps = result["steps"]
    bot = result["bots"]["Probe"]
    if (result.get("error") or result.get("errors") or result["scenario"] != case["name"]
            or set(result["bots"]) != {"Probe"} or bot["errors"] != [] or bot["disconnect_reason"] is not None
            or plan.check(case, steps)):
        raise ValueError("invalid shearing lane")
    plan.require_flat_prelude(case, steps)
    plan.require_probe_setup(steps)
    clocks = []
    for step in steps:
        if step.get("error") or step.get("errors") or "expect" in step and step.get("output") != step["expect"]:
            raise ValueError(f"failed shearing step {step['step']}")
        if step["phase"] != "prelude" and step["input"] == "time query gametime":
            clocks.append(plan.game_time(step.get("output")))
    if len(clocks) != 2 or clocks[0] is None or clocks[0] != clocks[1]:
        raise ValueError("shearing outside frozen window")
    plan.require_frozen_barriers(steps, clocks[0])
    (index, (probe, tick, _)), = owners.items()
    return {(probe["id"], "live", tick): steps[index]["output"]}


def verify_drops(probe, records):
    x, _, z = probe["pos"]
    color = probe["entry"].split("/")[-1]
    expected = Tag("compound", {"id": Tag("string", f"minecraft:{color}_mushroom"), "count": Tag("int", 1)})
    seen = set()
    drops = cows = 0
    for coord, root, record in records:
        kind = record["id"].value
        if kind == "minecraft:mooshroom":
            raise ValueError("mooshroom remains after shearing")
        if kind not in ("minecraft:item", "minecraft:cow"):
            continue
        uuid = record["UUID"]
        if (not root or coord != (x >> 4, z >> 4) or uuid.type != "int_array"
                or len(uuid.value) != 4 or tuple(uuid.value) in seen):
            raise ValueError("invalid shearing entity identity")
        seen.add(tuple(uuid.value))
        if kind == "minecraft:cow":
            cows += 1
        else:
            if record.get("Item") != expected:
                raise ValueError("wrong saved mushroom stack")
            drops += 1
    if (drops, cows) != (5, 1):
        raise ValueError("wrong saved shearing counts")


def verify_lane(folder, probe, result):
    path = folder / "traces/Probe.jsonl"
    steps = result["steps"]
    joined = next(i for i, step in enumerate(steps) if step["kind"] == "join")
    verify_client_blocks(path, result["server"], steps, "Probe", joined)
    if inventory.missing_actions(path, steps, "Probe", target_uuid=struct.pack(">4i", *UUID)):
        raise ValueError("missing shears or wrong mooshroom interaction")
    chunks = anvil.read_chunks(folder / "world", kind="entities", typed=True)
    verify_drops(probe, parity_summon_save.saved_entities(chunks))
