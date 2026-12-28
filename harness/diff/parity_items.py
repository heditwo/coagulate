"""Run one item action in a fresh world and verify the player inventory and target."""

import struct

from harness.diff import plan, snbt
from harness.suite import inventory, results
from harness.suite.client_blocks import verify_client_blocks
from harness.suite.entity_data import tagged_entity_data
from harness.suite.parity_map import probes as manifest_probes
from harness.suite.records import same_input

VARIANTS = ("air", "block", "entity")
TICKS = (0, 1, 4, 20)
PIG = "@e[type=minecraft:pig,tag=item_target]"
PIG_UUID = (1, 2, 3, 4)


def scenario(probes):
    if len(probes) != 1:
        raise ValueError("item actions require one isolated pad")
    probe, = probes
    variant = probe["variant"]
    if variant not in VARIANTS or probe["details"].get("client") is not True:
        raise ValueError("item actions require a client")
    expected = next((row for row in manifest_probes("items", variant) if row["id"] == probe["id"]), None)
    if not same_input(probe, expected):
        raise ValueError("item probe does not match the generated manifest")
    details = probe["details"]
    x, y, z = probe["pos"]
    feet = " ".join(map(str, details["feet"]))
    destination = ", ".join(f"{coord:.6f}" for coord in details["feet"])
    steps = [{"rcon": f"forceload add {x} {z}"}, {"wait_ticks": 40},
             {"rcon": "tick freeze", "expect": "The game is frozen"}, {"join": "Probe"},
             {"rcon": "gamemode creative Probe", "expect": "Set Probe's game mode to Creative Mode"},
             {"rcon": f"fill {x-2} {y-1} {z-2} {x+2} {y-1} {z+4} minecraft:stone"},
             {"rcon": f"tp Probe {feet}", "expect": f"Teleported Probe to {destination}", "settle": 2},
             {"client_block": ["Probe", x, y - 1, z + 2], "expect": "minecraft:stone"}]
    if variant == "block":
        steps.append({"rcon": f"setblock {x} {y} {z} minecraft:stone", "expect": f"Changed the block at {x}, {y}, {z}"})
    elif variant == "entity":
        uuid = ",".join(map(str, PIG_UUID))
        steps.append({"rcon": f'summon minecraft:pig {x} {y} {z} {{Tags:["item_target"],NoAI:1b,UUID:[I;{uuid}]}}',
                      "expect": "Summoned new Pig"})
    hand = details["hand"]
    steps.append({"hold": ["Probe", hand, 0], "expect": "held"} if hand
                 else {"slot": ["Probe", 0], "expect": "selected"})
    owners = {}
    previous = 0
    for tick in TICKS:
        if tick == 1:
            steps.append(dict(details["action"], expect="done" if variant == "entity" else "used"))
        if tick:
            delta = tick - previous
            steps.extend([{"rcon": f"tick step {delta}", "expect": f"Stepping {delta} tick(s)"},
                          {"wait_ticks": delta + 4}])
        steps.append({"rcon": "time query gametime"})
        fields = {"inventory": {"rcon": "data get entity Probe Inventory"},
                  "target": {"client_block": ["Probe", x, y, z]},
                  "above": {"client_block": ["Probe", x, y + 1, z]}}
        if variant == "entity":
            steps.append({"rcon": f"execute if entity {PIG}", "expect": "Test passed. Count: 1"})
            fields["pig"] = {"rcon": "data get entity @e[type=minecraft:pig,tag=item_target,limit=1]"}
        for field, action in fields.items():
            owners[len(plan.PRELUDE) + len(steps)] = (probe, tick, field)
            steps.append(action)
        steps.append({"rcon": "time query gametime"})
        previous = tick
    steps.extend([{"leave": "Probe"}, {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    return {"name": "item-" + variant, "profile": "flat-online", "steps": steps}, owners


def observations(scenario, owners, result):
    steps = result["steps"]
    bot = result.get("bots", {}).get("Probe")
    if (result.get("error") or result.get("errors") or set(result.get("bots", {})) != {"Probe"}
            or not bot or bot.get("errors") != [] or bot.get("disconnect_reason") is not None
            or plan.check(scenario, steps)):
        raise ValueError("failed or incomplete item lane")
    plan.require_flat_prelude(scenario, steps)
    plan.require_probe_setup(steps)
    origin = None
    clocks = iter(t for t in TICKS for _ in range(2))
    hand = next(s for s in scenario["steps"] if "hold" in s or "slot" in s)
    reads = {}
    for index, row in enumerate(steps):
        output = row.get("output")
        if row.get("error") or row.get("errors") or ("expect" in row and output != row["expect"]):
            raise ValueError(f"failed item step {index}")
        if row["phase"] == "prelude":
            continue
        if row["kind"] == "rcon" and row["input"].startswith("fill ") and output != "Successfully filled 35 block(s)":
            raise ValueError("invalid item platform")
        if row["input"] == "time query gametime":
            tick = next(clocks)
            clock = plan.game_time(output)
            if clock is None:
                raise ValueError("missing item clock")
            if origin is None:
                origin = clock
            if clock != origin + tick:
                raise ValueError("wrong item clock")
        if index not in owners:
            continue
        probe, expected_tick, field = owners[index]
        if tick != expected_tick or row.get("end_game_time") != f"The game time is {origin + tick} tick(s)":
            raise ValueError("item read outside frozen window")
        if field == "inventory":
            if results.player_inventory("Probe", output) is None or (tick == 0 and not results.hand_matches(hand, output)):
                raise ValueError("invalid inventory or initial hand")
        elif field == "pig":
            if not isinstance(output, str) or not output.startswith("Pig ") or not tagged_entity_data("item_target", output):
                raise ValueError("missing pig data")
            data = snbt.parse(output.split(" has the following entity data: ", 1)[1])
            x, y, z = probe["pos"]
            if tick == 0 and [float(v[:-1]) for v in data["Pos"]] != [x + 0.5, y, z + 0.5]:
                raise ValueError("wrong pig position")
            if tuple(map(int, data["UUID"][1])) != PIG_UUID:
                raise ValueError("wrong summoned pig identity")
        else:
            initial = "minecraft:stone" if field == "target" and probe["variant"] == "block" else "minecraft:air"
            if not isinstance(output, str) or output not in results.block_states() or (tick == 0 and output != initial):
                raise ValueError("invalid client block observation")
        reads.setdefault((probe["id"], "live", tick), {})[field] = output
    plan.require_frozen_barriers(steps, origin)
    return reads


def verify_packets(folder, result, initial):
    trace = folder / "traces/Probe.jsonl"
    steps = result["steps"]
    joined = next(i for i, step in enumerate(steps) if step["kind"] == "join")
    verify_client_blocks(trace, result["server"], steps, "Probe", joined)
    if any(step["kind"] == "interact" for step in steps):
        pig = initial["pig"].split(" has the following entity data: ", 1)[1]
        target_uuid = struct.pack(">4i", *map(int, snbt.parse(pig)["UUID"][1]))
        missing = inventory.missing_actions(trace, steps, "Probe", target_uuid=target_uuid)
    else:
        missing = inventory.missing_actions(trace, steps, "Probe")
    if missing:
        raise ValueError(f"invalid item action packets at steps {missing}")
