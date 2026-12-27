"""Frozen bone-meal inputs and saved block-state comparisons."""

import hashlib
import json
import math

from harness.diff import anvil

NIGHTLY = ("oak", "oak-flower", "birch", "spruce", "spruce-mega", "jungle-mega",
           "dark_oak", "mangrove", "azalea", "oak-ceiling")
OFFSETS = {"spruce-mega-west": (-1, 0), "spruce-mega-north": (0, -1)}
VARIANTS = (*NIGHTLY, *OFFSETS)


def planting_positions(variant):
    if variant not in OFFSETS and not variant.endswith("-mega") and variant != "dark_oak":
        return [(0, 0)]
    x, z = OFFSETS.get(variant, (0, 0))
    return [(x + dx, z + dz) for dx in range(2) for dz in range(2)]


def tree_case(variant):
    species = variant.split("-")[0]
    plant = species + "_sapling[stage=1]"
    setup = [{"join": "Probe"}, "gamemode creative Probe", "fill -10 60 -10 10 62 10 dirt",
             "fill -10 63 -10 10 63 10 grass_block", {"rcon": "tp Probe 0.5 64 -2.5", "settle": 2}]
    if variant == "oak-flower":
        setup.append("setblock 2 64 0 dandelion")
    if variant == "oak-ceiling":
        setup.append("fill -4 66 -4 4 66 4 stone")
    if variant == "mangrove":
        setup.append("fill -4 64 -4 4 64 4 water")
        plant = "mangrove_propagule[stage=1,waterlogged=true]"
    if variant == "azalea":
        plant = "azalea"
    for x, z in planting_positions(variant):
        setup.append(f"setblock {x} 64 {z} {plant}")
    setup.append({"hold": ["Probe", "minecraft:bone_meal", 0]})
    return {"setup": setup, "ticks": 1, "tree": variant,
            "at": {"1": [{"use_on": ["Probe", 0, 64, 0]} for _ in range(12)]},
            "observe": {"plant": f"execute if block 0 64 0 {plant}",
                        "base": {"client_block": ["Probe", 0, 64, 0]}},
            "finish": ["save-off", {"save": True}]}


def tree_cases(tier="nightly"):
    for variant in VARIANTS if tier == "exhaustive" else NIGHTLY:
        yield "worldgen", "bone-meal-" + variant, tree_case(variant)


def setup_reply(command):
    parts = command.split()
    if parts[0] == "fill":
        size = math.prod(abs(int(a) - int(b)) + 1 for a, b in zip(parts[1:4], parts[4:7]))
        return f"Successfully filled {size} block(s)"
    if parts[0] == "setblock":
        return "Changed the block at " + ", ".join(parts[1:4])
    return {"gamemode creative Probe": "Set Probe's game mode to Creative Mode",
            "tp Probe 0.5 64 -2.5": "Teleported Probe to 0.500000, 64.000000, -2.500000"}[command]


def tree_box(chunks):
    sections = {}
    for cx in (-1, 0):
        for cz in (-1, 0):
            chunk = chunks[cx, cz]
            if (chunk["xPos"], chunk["zPos"], chunk["status"]) != (cx, cz, "minecraft:full"):
                raise ValueError(f"Invalid tree chunk at {cx},{cz}")
            for sy in (3, 4, 5):
                section, = (s for s in chunk["sections"] if s["Y"] == sy)
                try:
                    sections[cx, sy, cz] = anvil.unpack_palette(section["block_states"], 4096, 4)
                except anvil.AnvilError as error:
                    raise ValueError(f"Invalid tree section {cx},{sy},{cz}: {error}") from error
    return {(x, y, z): sections[x // 16, y // 16, z // 16][(y % 16) * 256 + (z % 16) * 16 + x % 16]
            for y in range(63, 93) for z in range(-8, 9) for x in range(-8, 9)}


def block_id(state):
    return state if isinstance(state, str) else state["id"]


def check_tree(box, variant):
    ids = {block_id(state) for state in box.values()}
    if variant == "oak-flower" and box[2, 64, 0] != "minecraft:dandelion":
        raise ValueError("Missing flower beside the oak")
    if variant == "oak-ceiling":
        if (box[0, 64, 0] != {"id": "minecraft:oak_sapling", "properties": {"stage": "1"}}
                or "minecraft:oak_log" in ids
                or any(box[x, 66, z] != "minecraft:stone" for x in range(-4, 5) for z in range(-4, 5))):
            raise ValueError("Expected the sapling to remain under the ceiling")
    else:
        species = variant.split("-")[0]
        trunk = "oak" if species == "azalea" else species
        if f"minecraft:{trunk}_log" not in ids or f"minecraft:{species}_leaves" not in ids:
            raise ValueError(f"Missing trunk or leaves for {variant}")
        if variant != "mangrove" and any(block_id(box[x, 64, z]) != f"minecraft:{trunk}_log"
                                         for x, z in planting_positions(variant)):
            raise ValueError(f"Missing trunk at the planting position for {variant}")


def compare_trees(reference, candidate):
    if len(reference) != 17 * 30 * 17 or reference.keys() != candidate.keys():
        raise ValueError("Incomplete tree comparison")
    differences = [pos for pos, state in reference.items() if candidate[pos] != state]
    encoded = json.dumps(sorted(reference.items()), separators=(",", ":"), sort_keys=True).encode()
    summary = {"compared": len(reference), "equal": len(reference) - len(differences),
               "reference_sha256": hashlib.sha256(encoded).hexdigest()}
    if differences:
        pos = differences[0]
        summary.update(position=list(pos), reference=reference[pos], candidate=candidate[pos])
    return summary
