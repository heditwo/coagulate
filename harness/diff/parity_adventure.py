"""Exercise adventure criteria whose names contain a colon."""

import json

from harness.diff import anvil, parity_map, parity_trim, plan
from harness.suite.client_blocks import verify_client_blocks

LOCATION = "minecraft:location"
VISIT = "minecraft:adventure/adventuring_time"
ROOT = "minecraft:adventure/root"
PASS = "Test passed"
# A false condition after the "as" fork prints nothing (vanilla run a695c597 0000, steps 17 and 18).
FAIL = ""


def supported(probe):
    if parity_trim.pattern(probe):
        return True
    if probe["entry"] != LOCATION or probe["variant"] != "criterion":
        return False
    case = probe["details"]["criterion"]
    biome = case["criterion"]
    return (case["advancement"] == VISIT and biome != "minecraft:plains"
            and case["conditions"] == {"player": {"type": "minecraft:entity_properties", "entity": "this",
               "predicate": {"minecraft:location": {"biomes": biome}}}})


def check_command(case, positive):
    # The advancement selector uses Brigadier's unquoted string reader. It stops at a colon.
    criteria = {case["advancement"]: {case["criterion"]: positive}}
    predicate = {"type": "minecraft:entity_properties", "entity": "this",
                 "predicate": {"minecraft:type_specific/player": {"advancements": criteria}}}
    return "execute as Probe if predicate " + json.dumps(predicate, separators=(",", ":"))


def scenario(probes):
    if len(probes) != 1 or not supported(probes[0]):
        raise ValueError("expected one adventure criterion")
    parity_map.check_inputs(probes)
    probe, = probes
    case = probe["details"]["criterion"]
    x, y, z = probe["pos"]
    pos = f"{x} {y} {z}"
    biome = case["criterion"]
    steps = [{"rcon": f"forceload add {x} {z}"}, *plan.freeze_steps(), {"join": "Probe"},
             {"rcon": f"setblock {x} {y-1} {z} minecraft:stone", "expect": f"Changed the block at {x}, {y-1}, {z}"},
             {"rcon": f"tp Probe {x}.5 {y} {z}.5", "settle": 2,
              "expect": f"Teleported Probe to {x + 0.5:.6f}, {y:.6f}, {z + 0.5:.6f}"},
             {"client_block": ["Probe", x, y - 1, z], "expect": "minecraft:stone"},
             {"rcon": f"summon minecraft:pig {x + 3} {y} {z} {{NoAI:1b,UUID:[I;1,2,3,4]}}", "expect": "Summoned new Pig"},
             {"rcon": "damage @e[type=minecraft:pig,limit=1] 100 minecraft:player_attack by Probe",
              "expect": "Applied 100.0 damage to Pig"},
             {"rcon": f"execute if entity @a[name=Probe,advancements={{{ROOT}=true}}]", "expect": "Test passed. Count: 1"}]
    trim = parity_trim.pattern(probe)
    if trim:
        steps.extend(parity_trim.setup(probe))
    owners = {}
    for tick in (0, 1):
        if tick and trim:
            steps.extend(parity_trim.actions())
            steps.extend([{"rcon": "tick step 1", "expect": "Stepping 1 tick(s)"}, {"wait_ticks": 5}])
        elif tick:
            steps.extend([{"rcon": f"fillbiome {pos} {pos} {biome}",
                           "expect": f"1 biome entry/entries set between {x}, {y}, {z} and {x}, {y}, {z}"},
                          {"wait_ticks": 30}, {"rcon": "tick step 1", "expect": "Stepping 1 tick(s)"}, {"wait_ticks": 5}])
        steps.extend([{"rcon": "time query gametime"},
                      {"rcon": "execute at Probe if biome ~ ~ ~ " + (biome if tick and not trim else "minecraft:plains"), "expect": PASS},
                      {"rcon": check_command(case, False), "expect": FAIL if tick else PASS}])
        owners[len(plan.PRELUDE) + len(steps)] = (probe, tick, "criterion")
        steps.extend([{"rcon": check_command(case, True), "expect": PASS if tick else FAIL},
                      {"rcon": "time query gametime"}])
    steps.extend([{"leave": "Probe", "expect": "left"},
                  {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    return {"name": "adventure-criterion", "profile": "flat-online", "steps": steps}, owners


def verify_action(folder, result, probe, joined):
    steps = result["steps"]
    verify_client_blocks(folder / "traces/Probe.jsonl", result["server"], steps, "Probe", joined)
    if parity_trim.pattern(probe):
        return parity_trim.verify(folder, steps, probe)
    x, y, z = probe["pos"]
    chunks = anvil.read_chunks(folder / "world")
    chunk = chunks[x >> 4, z >> 4]
    if chunk.get("status") != "minecraft:full" or (chunk["xPos"], chunk["zPos"]) != (x >> 4, z >> 4):
        raise ValueError("missing adventure chunk")
    section, = [s for s in chunk["sections"] if s["Y"] == y >> 4]
    values = anvil.unpack_palette(section["biomes"], 4096, 1)
    index = (y & 15) * 256 + (z & 15) * 16 + (x & 15)
    if values[index] != probe["details"]["criterion"]["criterion"]:
        raise ValueError("wrong saved adventure biome")
    start, = [i for i, s in enumerate(steps) if s["kind"] == "rcon" and s["input"].startswith("fillbiome ")]
    return range(start, start + 2)
