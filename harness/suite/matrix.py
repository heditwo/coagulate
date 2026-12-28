"""Generate one case at a time. All registry data stays outside Git."""

import ast
from functools import cache
import itertools
import re
import subprocess
import sys

from .records import read_json
from .scenario import CACHE, HARNESS
from .entity_inputs import scenarios as entity_scenarios
from .gametest import exhaustive_cases, rotation_cases
from .trees import tree_cases

EXTRACT_ROOT = CACHE / "extract/26.4.1/by-source"
EXTRACT_PINS = {
    "f91a28714d4791ac": "e77f80aea4b2998d65e08e12c07ca945dcac209b4b5e3a9aad9f769e3c7fc429",
    "d97eb048ecdad011": "a11fc55451bd392d3daec1d607dc291806ba9e6da7d0fcdf91096f4a37f4153a",
}


@cache
def extractor_pin():
    code = """from gen import source_digest, source_files
files = source_files('extractor')
print(source_digest(files)[:16])
print(source_digest([path for path in files if not path.endswith('.py')]))
"""
    output = subprocess.check_output([sys.executable, "-c", code], text=True,
                                     cwd=HARNESS.parent / "tools/codegen")
    directory, source = output.splitlines()
    if EXTRACT_PINS.get(directory) != source:
        raise ValueError(f"Unverified extractor sources: {directory} {source}")
    return EXTRACT_ROOT / directory, source


SUFFOCATING = 1 << 6

ENVIRONMENTS = ("water", "lava", "powder_snow", "cobweb", "bubble_column", "ice",
                "soul_sand", "honey_block", "slime_block", "ladder", "scaffolding",
                "oak_boat", "minecart", "piston", "water_stream")
TARGET = "@e[tag=sample,limit=1]"
PLAYER = [{"join": "Probe"}, "gamemode creative Probe", "tp Probe 5.5 65 7.5"]
STATE = {"state": {"client_block": ["Probe", 5, 64, 5]}}


def check_string_table(source, key, values, width):
    from tools.codegen.generator.common import str_array

    if source.count(f"const {key}:") != 1 or str_array(key, values, width) not in source:
        raise ValueError(f"Wrong generated string table: {key}")


def check_captures(text_key, fields_key, rows, source, starts):
    offsets = [0]
    changing = []
    for row in rows:
        keys = row.get("varying", [])
        if not isinstance(keys, list) or any(not isinstance(k, str) or not k for k in keys):
            raise ValueError("Invalid varying NBT fields")
        changing.extend(keys)
        offsets.append(len(changing))
    if offsets != starts or any(type(offset) is not int for offset in starts):
        raise ValueError("Wrong varying field offsets")
    check_string_table(source, text_key, [row.get("text", "") for row in rows], 1)
    check_string_table(source, fields_key, changing, 3)


def generated_tables(filename, *keys):
    data = (HARNESS.parent / "pkg/vanilla" / filename).read_text()
    for key in keys:
        match = re.search(rf"const {key}: .*? = (\[.*?\n\])", data, re.S)
        if not match:
            raise ValueError(f"Missing {key}. Run tools/codegen/gen.py.")
        yield ast.literal_eval(match[1])


def registries():
    names, starts, entries = generated_tables("registry_data.blood", "REG_NAME", "REG_START", "ENTRY_NAME")
    return {key.removeprefix("minecraft:"): [v.removeprefix("minecraft:") for v in entries[a:b]]
            for key, a, b in zip(names, starts, starts[1:])}


def entity_payload(kind):
    return {"item": ',Item:{id:"minecraft:apple",count:3}',
            "falling_block": ',BlockState:"minecraft:sand"'}.get(kind, "")


def actor(kind, action):
    motion = {"drop": "0.0d,-0.5d,0.0d", "slide": "0.4d,0.0d,0.0d",
              "idle": "0.0d,0.0d,0.0d"}[action]
    extra = entity_payload(kind)
    y = 67 if action == "drop" else 65
    return (f'summon {kind} 5.5 {y} 5.5 '
            f'{{Tags:["sample"],UUID:[I;1,2,3,4],Motion:[{motion}]{extra}}}')


def interaction(kind, medium, action):
    setup = ["difficulty normal", "fill 1 64 1 14 64 14 stone"]
    contact = f"5 65 5 {medium}"
    after = []
    if medium in ("oak_boat", "minecart"):
        setup.append(f'summon {medium} 5.5 65 5.5 {{Tags:["vehicle"],UUID:[I;5,6,7,8]}}')
        setup.append(f"execute if entity @e[type={medium},tag=vehicle]")
        contact = None
        after.append(f"ride {TARGET} mount @e[tag=vehicle,limit=1]")
    elif medium.startswith("effect-"):
        contact = None
        after.append(f"effect give {TARGET} {medium[7:]} 10 1")
    elif medium == "bubble_column":
        contact = "5 65 5 bubble_column[drag=false]"
        setup += ["setblock 5 64 5 soul_sand", "fill 5 65 5 5 68 5 bubble_column[drag=false]"]
    elif medium == "ladder":
        contact = "5 65 5 ladder[facing=south]"
        setup += ["fill 5 65 4 5 68 4 stone", "fill 5 65 5 5 68 5 ladder[facing=south]"]
    elif medium == "piston":
        contact = "4 65 5 piston[facing=east,extended=false]"
        setup.append("setblock 4 65 5 piston[facing=east]")
    elif medium == "water_stream":
        contact = "5 65 5 water[level=0]"
        setup += ["fill 4 65 4 14 65 6 stone", "fill 5 65 5 14 65 5 air", "setblock 5 65 5 water"]
    elif medium in ("ice", "soul_sand", "honey_block", "slime_block"):
        contact = f"5 64 5 {medium}"
        setup.append(f"fill 1 64 1 14 64 14 {medium}")
    else:
        setup.append(f"fill 4 65 4 8 66 6 {medium}")
    if contact:
        setup.append(f"execute if block {contact}")
    setup += [actor(kind, action), *after]
    at = {"1": ["setblock 3 65 5 redstone_block"]} if medium == "piston" else {}
    return {"setup": setup, "at": at, "ticks": 16 if medium == "water_stream" else 6,
            "observe": {"entity": f"data get entity {TARGET}"}}


def target_setup(block, *, strict=False):
    placement = f"setblock 5 64 5 {block}" + (" strict" if strict else "")
    return [*PLAYER, "setblock 5 63 5 stone", placement, f"execute if block 5 64 5 {block}"]


def neighbour(block, pos, *, strict=False):
    return {"setup": target_setup(block, strict=strict),
            "at": {"1": [f"setblock {pos} redstone_block"], "4": [f"setblock {pos} air"]},
            "ticks": 7, "observe": STATE}


def use(item, target):
    hand = {"slot": ["Probe", 0]} if item == "air" else {"hold": ["Probe", f"minecraft:{item}", 0]}
    return {"setup": [*target_setup(target), hand, {"check_hand": True}],
            "at": {"1": [{"use_on": ["Probe", 5, 64, 5]}]}, "ticks": 2,
            "observe": {**STATE, "above": {"client_block": ["Probe", 5, 65, 5]},
                        "inventory": "data get entity Probe Inventory"}}


def pathing(mob, block, *, raw=False):
    terrain = [f"fill 8 65 3 8 66 8 {block}"]
    observe = {"mob": f"data get entity {TARGET}"}
    if raw:
        strip = [f"8 65 {z} {block}" for z in range(3, 9)]
        if "_door[" in block:
            upper = block.replace("half=lower", "half=upper")
            strip.extend(f"8 66 {z} {upper}" for z in range(3, 9))
        observe["terrain"] = f"execute if block 8 65 5 {block}"
        terrain = [f"setblock {target} strict" for target in strip]
        terrain.extend(f"execute if block {target}" for target in strip)
    else:
        terrain.append(f"execute if block 8 65 5 {block}")
    return {"setup": ["difficulty normal", "fill 1 64 1 14 64 14 stone",
                      "fill 1 69 1 14 69 14 stone", *terrain,
                      'summon villager 12 65 5 {NoAI:1b,Tags:["target"],UUID:[I;5,6,7,8]}',
                      "execute if entity @e[type=villager,tag=target]", actor(mob, "idle")],
            "ticks": 60, "observe": observe}


def state_spec(name, state):
    props = ",".join(f"{k}={v}" for k, v in sorted(state.get("properties", {}).items()))
    return name + (f"[{props}]" if props else "")


def representatives(extract, report):
    examples = {}
    collisions = {}
    paths = {}
    types = extract.get("path_types")
    if not types:
        raise ValueError("Missing path_types. Refresh the tag-bound block extract.")
    for name, block in sorted(report.items()):
        for state in block["states"]:
            fields = extract["states"][state["id"]]
            spec = state_spec(name, state)
            path = fields.get("path_type_raw")
            if path not in types:
                raise ValueError(f"Invalid path_type_raw for state {state['id']}")
            properties = state.get("properties", {})
            rank = (name not in ("minecraft:air", "minecraft:water", "minecraft:stone"),
                    not state.get("default"), properties.get("half") == "upper",
                    properties.get("powered") == "true", spec)
            if path not in paths or rank < paths[path][0]:
                paths[path] = rank, spec
            collisions.setdefault(fields["collision"], spec)
            for key in ("collision", "support", "outline", "interaction", "occlusion"):
                examples.setdefault(fields[key], (spec, "6 64 5"))
            for shape, pos in zip(fields["face_occlusion"], FACES, strict=True):
                examples.setdefault(shape, (spec, pos))
    if not paths:
        raise ValueError("No block states in the block report")
    if set(examples) != set(range(len(extract["shapes"]))):
        raise ValueError("The shape table and the block state report disagree")
    return collisions, examples, {key: paths[key][1] for key in types if key in paths}


FACES = ("5 63 5", "5 65 5", "5 64 4", "5 64 6", "4 64 5", "6 64 5")


def extract_json(name):
    folder, source = extractor_pin()
    stamp = folder / "stamp-extract.sha256"
    if not stamp.is_file() or stamp.read_text().strip() != source:
        raise ValueError(f"Missing or mismatched extractor stamp: {stamp}")
    data = read_json((folder / name).read_text())
    if not data:
        raise ValueError(f"No records in {folder / name}")
    return data


def check_block_masks(states, props):
    movement, heightmaps = generated_tables("block_property_data.blood", "P_PATHFINDABLE", "P_HEIGHTMAP_OPAQUE")
    for index, (state, prop) in enumerate(zip(states, props, strict=True)):
        for key, table, width in (("pathfindable", movement, 3), ("heightmap_opaque", heightmaps, 6)):
            bits = state[key]
            if (len(bits) != width or any(type(bit) is not bool for bit in bits)
                    or table[prop] != sum(1 << i for i, bit in enumerate(bits) if bit)):
                raise ValueError(f"Stale {key} mask for state {index}. Run python3 tools/codegen/gen.py.")


def check_block_tables(states):
    props, flags, paths, names = generated_tables(
        "block_property_data.blood", "STATE_PROPS", "P_FLAGS", "P_PATH_TYPE", "PATH_TYPE_NAME")
    if not states or len(props) != len(states):
        raise ValueError("Block state count differs from the extract. Run python3 tools/codegen/gen.py.")
    for index, (state, prop) in enumerate(zip(states, props, strict=True)):
        if (bool(flags[prop] & SUFFOCATING) != state["suffocating"]
                or names[paths[prop]] != state["path_type_raw"]):
            raise ValueError(f"Stale block properties for state {index}. Run python3 tools/codegen/gen.py.")
    return props


def check_state_report(report, blocks, count):
    first, defaults, starts, properties, names, offsets, values = generated_tables(
        "block_data.blood", "FIRST_STATE", "DEFAULT_OFFSET", "PROP_START", "BLOCK_PROP",
        "PROP_NAME", "PROP_VALUE_START", "PROP_VALUE")
    if (set(report) != set(blocks) or len(report) != len(blocks) or len(first) != len(blocks) + 1
            or first[0] != 0 or first[-1] != count):
        raise ValueError("Block report and generated registry disagree")
    for index, name in enumerate(blocks):
        states = report[name]["states"]
        if len(states) != first[index + 1] - first[index] or not 0 <= defaults[index] < len(states):
            raise ValueError(f"Wrong state count or default for {name}")
        keys = properties[starts[index]:starts[index + 1]]
        labels = [names[key] for key in keys]
        combinations = itertools.product(*(values[offsets[key]:offsets[key + 1]] for key in keys))
        for offset, (state, combination) in enumerate(zip(states, combinations, strict=True)):
            if (type(state.get("id")) is not int or state["id"] != first[index] + offset
                    or state.get("default", False) is not (offset == defaults[index])
                    or state.get("properties", {}) != dict(zip(labels, combination, strict=True))):
                raise ValueError(f"Wrong block state for {name} at offset {offset}")


def block_inputs(blocks):
    report = CACHE / "datagen/26.4.1/generated/reports/blocks.json"
    data = extract_json("blocks.json")
    props = check_block_tables(data["states"])
    check_block_masks(data["states"], props)
    states = read_json(report.read_text())
    check_state_report(states, ["minecraft:" + name for name in blocks], len(data["states"]))
    return data, states


def block_examples(blocks):
    return representatives(*block_inputs(blocks))


def generated(tier, area=None):
    if tier != "fast" and area in (None, "commands"):
        yield from rotation_cases()
        if tier == "exhaustive":
            yield from exhaustive_cases()
    if tier != "fast" and area in (None, "worldgen"):
        yield from tree_cases(tier)
    if area not in (None, "entities", "blocks", "gameplay"):
        return
    if tier == "fast":
        if area in (None, "entities"):
            yield "entities", "item-water-slide", interaction("item", "water", "slide")
        return
    regs = registries()
    data = extract_json("entities.json")
    summon = {e["name"].split(":")[1] for e in data if e["can_summon"]}
    entities = [e for e in regs["entity_type"] if e in summon]
    blocks = regs["block"]
    if area in (None, "entities") or (area == "blocks" and tier == "exhaustive"):
        collisions, examples, paths = block_examples(blocks)
    if not entities or summon != set(entities):
        raise ValueError("Check the entity registry and extractor version")
    if tier == "nightly":
        entities = ("pig", "item", "zombie", "armor_stand")
        blocks = ("redstone_lamp", "piston", "oak_door", "hopper", "oak_stairs")
    if area in (None, "entities"):
        yield from entity_scenarios()
        media = (*ENVIRONMENTS, *("effect-" + e for e in regs["mob_effect"]))
        actions = ("slide", "idle", "drop")
        if tier == "nightly":
            media, actions = (*ENVIRONMENTS, "effect-speed", "effect-levitation"), ("slide",)
        for kind, medium, action in itertools.product(entities, media, actions):
            yield "entities", f"{kind}-{medium}-{action}", interaction(kind, medium, action)
        for mob, block in itertools.product(("zombie", "husk"), blocks):
            yield "entities", f"path-{mob}-{block}", pathing(mob, block)
        for mob, (path, block) in itertools.product(("zombie", "husk"), paths.items()):
            yield "entities", f"path-type-{mob}-{path.lower()}", pathing(mob, block, raw=True)
        if tier == "exhaustive":
            for shape, block in collisions.items():
                for mob in ("zombie", "husk"):
                    yield "entities", f"shape-{mob}-{shape}", pathing(mob, block)
    if area in (None, "blocks"):
        if tier == "exhaustive":
            for shape, (state, pos) in examples.items():
                yield "blocks", f"shape-update-{shape}", neighbour(state, pos, strict=True)
        for block, pos in itertools.product(blocks, FACES[-1:] if tier == "nightly" else FACES):
            yield "blocks", f"update-{block}-{pos.replace(' ', '-')}", neighbour(block, pos)
    if area in (None, "gameplay"):
        items = ("stone", "water_bucket", "flint_and_steel") if tier == "nightly" else regs["item"]
        for item, target in itertools.product(items, blocks):
            yield "gameplay", f"use-{item}-on-{target}", use(item, target)
