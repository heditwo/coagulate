"""Build world and pack probes from the local vanilla definitions."""

import json
import re

from .records import read_json
from . import data_map, portals, scenario

GENERATORS = {"minecraft:noise": "NoiseBasedChunkGenerator", "minecraft:flat": "FlatLevelSource",
              "minecraft:debug": "DebugLevelSource"}
DIMENSIONS = {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}
PORTALS = {"the_nether": ("nether_portal", "NetherPortalBlock", [1, -58, 0]),
           "the_end": ("end_portal", "EndPortalBlock", [0, -59, 0])}


def dimensions(registries):
    types = dict(data_map.definitions("dimension_type"))
    if set(types) != {"minecraft:" + key for key in registries["dimension_type"]}:
        raise ValueError("Dimension type roster mismatch")
    if set(GENERATORS) != {"minecraft:" + key for key in registries["worldgen/chunk_generator"]}:
        raise ValueError("Chunk generator roster mismatch")
    for preset, definition in data_map.definitions("worldgen/world_preset"):
        worlds = definition["dimensions"]
        if set(worlds) != DIMENSIONS:
            raise ValueError(f"Incomplete world preset: {preset}")
        for name, world in worlds.items():
            kind = world["type"]
            generator = world["generator"]["type"]
            if kind not in types or generator not in GENERATORS:
                raise ValueError(f"Unknown dimension or generator: {preset}/{name}")
            spec = types[kind]
            yield preset, name, GENERATORS[generator], {
                "dimension_type": kind, "generator": generator, "min_y": spec["min_y"],
                "height": spec["height"], "coordinate_scale": spec["coordinate_scale"]}


def portal_cases(blocks):
    if sorted(portals.DESTINATIONS.values()) != sorted(PORTALS):
        raise ValueError("Incomplete portal destinations")
    cases = {f"{area}--{name}": case for area, name, case in scenario.authored("fast") if area == "dimensions"}
    for key, destination in portals.DESTINATIONS.items():
        block, owner, pos = PORTALS[destination]
        if block not in blocks or key not in cases:
            raise ValueError(f"Missing portal fixture: {key}")
        case = cases[key]
        plan = scenario.compile_case(*key.split("--"), case)
        readings = {i for i, step in enumerate(plan["steps"]) if step["note"][1] in case["observe"]}
        if len(portals.transfer_steps(plan, readings)) != case["ticks"] + 1:
            raise ValueError(f"Incomplete portal observations: {key}")
        yield block, owner, pos, key, destination, case["ticks"]


def packs():
    source = (data_map.SOURCE / "world/flag/FeatureFlags.java").read_text()
    flags = re.findall(r'builder\.createVanilla\("(\w+)"\)', source)
    root = data_map.DATA / "datapacks"
    folders = {path.name for path in root.iterdir() if path.is_dir()}
    if (not folders or "vanilla" in folders or "vanilla" not in flags or len(flags) != len(set(flags))
            or set(flags) != folders | {"vanilla"}):
        raise ValueError("Built-in pack roster differs from feature flags")
    yield "vanilla", ["vanilla"]
    for name in sorted(folders):
        metadata = read_json((root / name / "pack.mcmeta").read_text())
        if metadata["features"]["enabled"] != ["minecraft:" + name]:
            raise ValueError(f"Incorrect feature flag for {name}")
        yield name, ["vanilla", name]


def registry_pack(version):
    """A pack whose world-start registry entries sort before the vanilla ones, so that every network id shifts."""
    def asset(path):
        return {"angry": f"demo:entity/wolf/{path}_angry", "tame": f"demo:entity/wolf/{path}_tame",
                "wild": f"demo:entity/wolf/{path}"}

    data = {
        "wolf_variant/aaa": {"assets": asset("aaa"), "baby_assets": asset("aaa_baby"),
                             "spawn_conditions": [{"priority": 0}]},
        "enchantment/zap": {
            "anvil_cost": 2, "description": {"text": "Zap"},
            "effects": {"minecraft:item_damage": [{
                "effect": {"type": "minecraft:remove_binomial", "chance": {
                    "type": "minecraft:fraction",
                    "denominator": {"type": "minecraft:linear", "base": 2.0, "per_level_above_first": 1.0},
                    "numerator": {"type": "minecraft:linear", "base": 1.0, "per_level_above_first": 1.0}}}}]},
            "max_cost": {"base": 55, "per_level_above_first": 8}, "max_level": 3,
            "min_cost": {"base": 5, "per_level_above_first": 8}, "slots": ["any"],
            "supported_items": "#minecraft:enchantable/durability", "weight": 5},
        "trim_pattern/zap": {"asset_id": "demo:zap", "decal": False, "description": {"text": "Zap"}},
        "trim_material/zap": {"description": {"color": "#9A5CC6", "text": "Zap"}, "palette_id": "demo:trim/zap"}}
    files = {f"registries/data/demo/{name}.json": json.dumps(value, sort_keys=True) for name, value in data.items()}
    files["registries/data/minecraft/loot_table/blocks/dirt.json"] = json.dumps({
        "type": "minecraft:block", "random_sequence": "minecraft:blocks/dirt",
        "pools": [{"rolls": 1.0, "bonus_rolls": 0.0, "entries": [{"type": "minecraft:item", "name": "minecraft:diamond"}]}]},
        sort_keys=True)
    files["registries/pack.mcmeta"] = json.dumps(data_map.pack_metadata("registries", version), sort_keys=True)
    return files


def directory_packs():
    version = data_map.pack_format()
    future = [version[0] + 1, 0]
    function = "data/suite/function/source.mcfunction"

    def files(name, fmt):
        return {f"{name}/pack.mcmeta": json.dumps(data_map.pack_metadata(name, fmt), sort_keys=True),
                f"{name}/{function}": f'data modify storage suite:probe source set value "{name}"\n'}

    for name, fmt in (("current", version), ("future", future)):
        yield name, "FolderRepositorySource", {
            "files": files(name, fmt), "enabled": ["vanilla"], "discovered": [f"file/{name}"]}
    yield "broken", "FolderRepositorySource", {
        "files": {"broken/pack.mcmeta": '{"pack":'}, "enabled": ["vanilla"], "discovered": [],
        "log": "Failed to read pack file/broken metadata"}
    for first, last in (("alpha", "beta"), ("beta", "alpha")):
        yield last, "PackRepository", {
            "files": files(first, version) | files(last, version),
            "enabled": ["vanilla", f"file/{first}", f"file/{last}"],
            "discovered": ["file/alpha", "file/beta"],
            "commands": ["data remove storage suite:probe source", "function suite:source",
                         "data get storage suite:probe source"],
            "source": last}
    yield "registries", "PackRepository", {
        "files": registry_pack(version), "enabled": ["vanilla", "file/registries"],
        "discovered": ["file/registries"],
        "registries": {"wolf_variant": "demo:aaa", "enchantment": "demo:zap"}}
