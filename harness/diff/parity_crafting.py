"""Craft one recipe with hotbar swaps in a fresh survival inventory."""

from functools import cache
import re

from harness.diff import parity_item_save, parity_items, parity_map, parity_stonecutter, plan
from harness.joinkit import decoders, wire
from harness.suite import data_map, inventory, results, trace

SHIELD = "minecraft:crafting_special_shielddecoration"
SERIALIZERS = {"crafting_table": {"minecraft:crafting_shaped", "minecraft:crafting_shapeless", SHIELD},
               "stonecutter": {"minecraft:stonecutting"}}


@cache
def outputs():
    return {key: recipe["result"] for key, recipe in data_map.definitions("recipe")
            if any(recipe["type"] in kinds for kinds in SERIALIZERS.values())}


def supported(probe):
    if (probe["registry"] != "recipe"
            or probe["details"]["serializer"] not in SERIALIZERS.get(probe["variant"], ())):
        return False
    if probe["details"]["serializer"] == SHIELD:
        return probe["details"]["grid"] == [[{"id": "minecraft:shield"}, {"id": "minecraft:white_banner"}]]
    result = outputs()[probe["entry"]]
    return (result.keys() <= {"id", "count"} and all(stack is None or stack.keys() == {"id"}
            for row in probe["details"]["grid"] for stack in row))


def ingredients(probe):
    if probe["variant"] == "stonecutter":
        return [(0, probe["details"]["grid"][0][0]["id"])]
    return [(1 + y * 3 + x, item["id"]) for y, row in enumerate(probe["details"]["grid"])
            for x, item in enumerate(row) if item is not None]


def scenario(probes):
    if len(probes) != 1 or not supported(probes[0]):
        raise ValueError("expected one plain crafting recipe")
    parity_map.check_inputs(probes)
    probe, = probes
    cutting = probe["variant"] == "stonecutter"
    station = "minecraft:stonecutter[facing=north]" if cutting else "minecraft:crafting_table"
    x, y, z = probe["pos"]
    feet = (x + 0.5, y, z + 2.5)
    destination = ", ".join(f"{coord:.6f}" for coord in feet)
    steps = [{"rcon": f"forceload add {x} {z}"}, *plan.freeze_steps(), {"join": "Probe"},
             {"rcon": f"setblock {x} {y-1} {z+2} minecraft:stone", "expect": f"Changed the block at {x}, {y-1}, {z+2}"},
             {"rcon": f"setblock {x} {y} {z} {station}", "expect": f"Changed the block at {x}, {y}, {z}"},
             {"rcon": "tp Probe " + " ".join(map(str, feet)), "expect": f"Teleported Probe to {destination}", "settle": 2},
             {"client_block": ["Probe", x, y, z], "expect": station},
             {"use_on": ["Probe", x, y, z], "expect": "used"}]
    grid = ingredients(probe)
    for hotbar, (_, item) in enumerate(grid):
        steps.append({"rcon": f"item replace entity Probe hotbar.{hotbar} with {item} 1"})
    owners = {}
    for tick in (0, 1):
        if tick:
            for hotbar, (slot, _) in enumerate(grid):
                steps.append({"click": ["Probe", 1, slot, hotbar, 2], "expect": "clicked"})
            if cutting:
                fields = [["varint", 1], ["varint", parity_stonecutter.button(probe)]]
                steps.append({"send": ["Probe", "container_button_click", fields], "expect": "sent"})
            steps.extend([{"click": ["Probe", 1, 1 if cutting else 0, 0, 2], "expect": "clicked"},
                          {"close": ["Probe", 1], "expect": "closed"},
                          {"rcon": "tick step 1", "expect": "Stepping 1 tick(s)"}, {"wait_ticks": 5}])
        steps.append({"rcon": "time query gametime"})
        owners[len(plan.PRELUDE) + len(steps)] = (probe, tick, "inventory")
        steps.extend([{"rcon": "data get entity Probe Inventory"}, {"rcon": "time query gametime"}])
    steps.extend([{"leave": "Probe", "expect": "left"},
                  {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    return {"name": "crafting", "profile": "flat-online", "steps": steps}, owners


def expected_inventory(probe, tick):
    if tick:
        output = outputs()[probe["entry"]]
        items = [(output["id"], output.get("count", 1))]
    else:
        items = [(item, 1) for _, item in ingredients(probe)]
    components = None
    if tick and probe["details"]["serializer"] == SHIELD:
        components = wire.Tag("compound", {"minecraft:base_color": wire.Tag("string", "white")})
    return {i: (wire.Tag("string", name), wire.Tag("int", count), components) for i, (name, count) in enumerate(items)}


def observations(case, owners, result):
    steps = result["steps"]
    bot = result["bots"]["Probe"]
    if (result.get("error") or result.get("errors") or result["scenario"] != case["name"]
            or set(result["bots"]) != {"Probe"} or bot["errors"] != [] or bot["disconnect_reason"] is not None
            or plan.check(case, steps)):
        raise ValueError("invalid crafting lane")
    plan.require_flat_prelude(case, steps)
    plan.require_probe_setup(steps)
    for step in steps:
        output = step.get("output")
        if step.get("error") or step.get("errors") or "expect" in step and output != step["expect"]:
            raise ValueError(f"failed crafting step {step['step']}")
        if step["kind"] == "rcon" and step["input"].startswith("item replace ") and (
                not isinstance(output, str) or not re.fullmatch(r"Replaced 1 slot\(s\) on Probe with \[.+\]", output)):
            raise ValueError("failed crafting ingredient setup")
    base = plan.game_time(steps[min(owners) - 1].get("output"))
    if base is None:
        raise ValueError("missing crafting clock")
    plan.require_frozen_barriers(steps, base)
    reads = {}
    for i, (probe, tick, field) in owners.items():
        if any(plan.game_time(steps[j].get("output")) != base + tick for j in (i - 1, i + 1)):
            raise ValueError("crafting read outside frozen window")
        output = steps[i].get("output")
        if results.player_inventory("Probe", output) != expected_inventory(probe, tick):
            raise ValueError(f"wrong crafting inventory at tick {tick}")
        reads[probe["id"], "live", tick] = {field: output}
    return reads


def menu_slots(path, steps, kind, size):
    opened = next(i for i, step in enumerate(steps) if step["kind"] == "use_on")
    take = max(i for i, step in enumerate(steps) if step["kind"] == "click")
    world = decoders.World()
    names = {"open_screen", "container_set_content", "container_set_slot", "container_close", "set_cursor_item"}
    for index, frame in trace.step_frames(path, steps, "s2c", names, authenticated=True, verify_clientbound=True):
        if index >= take:
            break
        name = frame["name"]
        _, reader = wire.split_id(bytes.fromhex(frame["hex"]))
        data = getattr(decoders, name)(reader, world)
        reader.end(name)
        if name == "open_screen":
            menu = inventory.registry_entries("minecraft:menu")[kind]["protocol_id"]
            if index != opened or data["window"] != 1 or data["menu"] != menu:
                raise ValueError("wrong crafting menu")
    slots = world.containers.get(1, {}).get("slots", [])
    if world.open_window != 1 or len(slots) != size or world.carried is not None:
        raise ValueError("missing crafting grid or unexpected cursor item")
    return slots


def verify_menu(path, steps, probe):
    cutting = probe["variant"] == "stonecutter"
    if cutting:
        parity_stonecutter.verify_selection(path, steps, probe)
    kind = "minecraft:stonecutter" if cutting else "minecraft:crafting"
    slots = menu_slots(path, steps, kind, 38 if cutting else 46)
    output = outputs()[probe["entry"]]
    expected = [None] * len(slots)
    expected[1 if cutting else 0] = (inventory.items()[output["id"]]["protocol_id"], output.get("count", 1))
    if probe["details"]["serializer"] == SHIELD:
        expected[0] += (("minecraft:base_color", 0),)
    for slot, item in ingredients(probe):
        expected[slot] = (inventory.items()[item]["protocol_id"], 1)
    if slots != expected:
        raise ValueError("wrong crafting grid or preview")


def verify_lane(folder, probe, result, reads):
    parity_items.verify_packets(folder, result, reads[probe["id"], "live", 0])
    verify_menu(folder / "traces/Probe.jsonl", result["steps"], probe)
    parity_item_save.verify_inventory(folder, probe, reads)
