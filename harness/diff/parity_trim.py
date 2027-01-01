"""Check the smithing action, the synchronized trim holders and the resulting armor."""

import re

from harness.diff import parity_crafting, parity_item_save
from harness.joinkit import decoders, wire
from harness.suite import inventory, results
from harness.suite.records import read_json

ARMOR = "minecraft:iron_helmet"
MATERIAL = "minecraft:gold"
TRIM = "minecraft:adventure/trim_with_any_armor_pattern"


def pattern(probe):
    if probe["entry"] != "minecraft:recipe_crafted" or probe["variant"] != "criterion":
        return None
    case = probe["details"]["criterion"]
    recipe = case["conditions"].get("recipes")
    if (case["advancement"] != TRIM or not isinstance(recipe, str)
            or case["criterion"] != "armor_trimmed_" + recipe or case["conditions"] != {"recipes": recipe}):
        return None
    match = re.fullmatch(r"(minecraft:[a-z_]+)_armor_trim_smithing_template_smithing_trim", recipe)
    return match and match[1]


def ingredients(probe):
    return (pattern(probe) + "_armor_trim_smithing_template", ARMOR, "minecraft:gold_ingot")


def setup(probe):
    x, y, z = probe["pos"]
    station = "minecraft:smithing_table"
    steps = [{"rcon": f"setblock {x} {y} {z+2} {station}", "expect": f"Changed the block at {x}, {y}, {z+2}"},
             {"client_block": ["Probe", x, y, z+2], "expect": station},
             {"use_on": ["Probe", x, y, z+2], "expect": "used"}]
    for slot, item in enumerate(ingredients(probe)):
        steps.append({"rcon": f"item replace entity Probe hotbar.{slot} with {item} 1"})
    return steps


def actions():
    return [{"click": ["Probe", 1, slot, slot % 3, 2], "expect": "clicked"} for slot in range(4)] + [
        {"close": ["Probe", 1], "expect": "closed"}, {"rcon": "data get entity Probe Inventory"}]


def trim_ids(path, probe):
    world = decoders.World()
    with path.open() as stream:
        for frame in map(read_json, stream):
            if frame.get("state") == "play":
                break
            if (frame.get("state"), frame.get("dir"), frame.get("name")) == ("configuration", "s2c", "registry_data"):
                _, reader = wire.split_id(bytes.fromhex(frame["hex"]))
                decoders.registry_data(reader, world)
                reader.end("registry_data")

    def holder(kind, name):
        entries = world.registries["minecraft:trim_" + kind]
        return [key for key, _ in entries].index(name)

    return holder("material", MATERIAL), holder("pattern", pattern(probe))


def verify(folder, steps, probe):
    path = folder / "traces/Probe.jsonl"
    if inventory.missing_actions(path, steps, "Probe"):
        raise ValueError("missing smithing action")
    slots = parity_crafting.menu_slots(path, steps, "minecraft:smithing", 40)
    inputs = [(inventory.items()[item]["protocol_id"], 1) for item in ingredients(probe)]
    output = (*inputs[1], ("minecraft:trim", *trim_ids(path, probe)))
    if slots != inputs + [output] + [None] * 36:
        raise ValueError("wrong smithing grid or trim preview")
    reply, = [s["output"] for s in steps if s["input"] == "data get entity Probe Inventory"]
    trim = wire.Tag("compound", {"material": wire.Tag("string", MATERIAL), "pattern": wire.Tag("string", pattern(probe))})
    expected = {0: (wire.Tag("string", ARMOR), wire.Tag("int", 1), wire.Tag("compound", {"minecraft:trim": trim}))}
    if results.player_inventory("Probe", reply) != expected:
        raise ValueError("wrong smithing result")
    parity_item_save.verify_inventory(folder, probe, {(probe["id"], "live", 1): {"inventory": reply}})
    take = max(i for i, s in enumerate(steps) if s["kind"] == "click")
    return range(take, take + 1)
