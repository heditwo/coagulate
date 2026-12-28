"""Write the generated parity map as JSON Lines."""

import argparse
import json
import math

from . import block_entity_map, command_map, data_map, gametest_map, matrix, recipe_map, world_map

SEED = 123456789
TIMED_BLOCK_VARIANTS = ("update", "water", "gravity", "random_tick")
BLOCK_VARIANTS = ("debug", "placement", *TIMED_BLOCK_VARIANTS)
ENTITY_VARIANTS = ("summon", "player", "fishing_bobber")
ITEM_VARIANTS = ("air", "block", "entity")
GROUPS = {"blocks": BLOCK_VARIANTS, "entities": ENTITY_VARIANTS,
          "block_entities": block_entity_map.VARIANTS, "items": ITEM_VARIANTS, "recipes": recipe_map.VARIANTS,
          "loot": ("roll",), "advancements": ("criterion", "trigger", "impossible"),
          "commands": command_map.VARIANTS, "dimensions": ("generate", "reload"),
          "portals": ("transfer",), "packs": ("load", "reload", "restart"),
          "gametests": gametest_map.ROTATIONS}


def pad(index, width, spacing):
    x, z = divmod(index, width)
    return [spacing * x + spacing // 2, 65, spacing * z + spacing // 2]


def probe(registry, key, entry, owner, variant, pos, ticks, **details):
    return {"id": f"{registry}/{key}/{variant}", "registry": registry, "entry": entry,
            "class": owner, "variant": variant, "pos": pos,
            "details": {"seed": SEED, "ticks": ticks, "client": variant in ("player", "fishing_bobber"), **details}}


def block_probes(blocks, variants):
    data, report = matrix.block_inputs(blocks)
    names = ["minecraft:" + name for name in blocks]
    if [b["name"] for b in data["blocks"]] != names or any(not b["class"] for b in data["blocks"]):
        raise ValueError("Block class extract does not match registry order")
    count = len(data["states"])
    width = math.isqrt(count - 1) + 1
    height = (count + width - 1) // width
    for block in data["blocks"]:
        entry = block["name"]
        for state in report[entry]["states"]:
            index = state["id"]
            spec = matrix.state_spec(entry, state)
            for variant in variants:
                if variant == "debug":
                    x, z = divmod(index, width)
                    if z >= height:
                        raise ValueError(f"State {index} has no debug cell")
                    pos = [2 * x + 1, 70, 2 * z + 1]
                else:
                    pos = pad(index, width, 16)
                timed = variant in TIMED_BLOCK_VARIANTS
                ticks = [0, 1, 4, 20] if timed else [0]
                yield probe("block", index, entry, block["class"], variant, pos, ticks,
                            state=spec, state_id=index, client=timed)


def summon_nbt(name, tag):
    return '{Tags:["' + tag + '"]' + matrix.entity_payload(name) + '}'


def check_entity_labels(labels):
    keys, = matrix.generated_tables("lang_data.blood", "KEY")
    source = (matrix.HARNESS.parent / "pkg/vanilla/lang_data.blood").read_text()
    header = f"const TEXT: [str; {len(keys)}] = [\n"
    if source.count(header) != 1 or len(keys) != len(set(keys)):
        raise ValueError("Invalid generated language table")
    lines = source.split(header)[1].split("\n]", 1)[0].splitlines()
    translations = dict(zip(keys, lines, strict=True))

    def translation(key):
        line = translations.get(key, "")
        if not line.endswith(","):
            raise ValueError(f"Missing language entry: {key}")
        return json.loads(line[:-1])

    for name, label in labels.items():
        if name == "minecraft:falling_block":
            expected = translation("entity.minecraft.falling_block_type").replace("%s", translation("block.minecraft.sand"))
        elif name == "minecraft:item":
            expected = translation("block.minecraft.air")
        else:
            expected = translation("entity." + name.replace(":", "."))
        if label != expected:
            raise ValueError(f"Wrong summon capture label: {name}")


def check_summons(data):
    captures = matrix.extract_json("entity_nbt.json")["entities"]
    by_name = {row["name"]: row for row in captures}
    if len(captures) != len(by_name) or set(by_name) != {e["name"] for e in data if e["can_summon"]}:
        raise ValueError("Incomplete summon capture")
    rows = []
    for entity in data:
        if not entity["can_summon"]:
            rows.append({})
            continue
        row = by_name[entity["name"]]
        label, _, text = row["text"].partition(" has the following entity data: ")
        if not label or not text or not isinstance(row.get("varying"), list):
            raise ValueError("Invalid summon capture")
        rows.append({"text": text, "varying": row["varying"]})
    check_entity_labels({name: row["text"].partition(" has the following entity data: ")[0]
                         for name, row in by_name.items()})
    starts, = matrix.generated_tables("extracted_data.blood", "SUMMON_VARYING_START")
    source = (matrix.HARNESS.parent / "pkg/vanilla/extracted_data.blood").read_text()
    matrix.check_captures("SUMMON_NBT", "SUMMON_VARYING", rows, source, starts)


def entity_probes(entities, variants):
    classes, owners = matrix.generated_tables("entity_data.blood", "CLASS", "TYPE_CLASS")
    data = matrix.extract_json("entities.json")
    if ([e["name"] for e in data] != ["minecraft:" + name for name in entities]
            or len(entities) != len(owners) or not entities or len(set(entities)) != len(entities)):
        raise ValueError("Entity extract does not match registry order")
    check_summons(data)
    width = math.isqrt(len(entities) - 1) + 1
    for index, (name, entity, owner) in enumerate(zip(entities, data, owners, strict=True)):
        if (type(owner) is not int or not 0 <= owner < len(classes) or not classes[owner]
                or entity["can_summon"] is not (name not in ("player", "fishing_bobber"))):
            raise ValueError(f"Invalid entity mapping for {name}")
        variant = "summon" if entity["can_summon"] else name
        if variant in variants:
            tag = f"parity_{index}"
            nbt = summon_nbt(name, tag) if variant == "summon" else None
            yield probe("entity_type", name, entity["name"], classes[owner], variant, pad(index, width, 32),
                        [0, 1, 4, 20], tag=tag, nbt=nbt)


def block_entity_probes(registries, variants):
    width = math.isqrt(len(registries["block_entity_type"]) - 1) + 1
    for index, name, owner, block, variant, nbt in block_entity_map.placements(registries):
        if variant in variants:
            ticks = [0, 1] if variant == "moving_piston" else [0, 1, 4, 20]
            yield probe("block_entity_type", name, "minecraft:" + name, owner, variant, pad(index, width, 16),
                        ticks, block=block, nbt=nbt, restart=True)


def item_probes(registries, variants):
    items = registries["item"]
    data = matrix.extract_json("items.json")
    if (not items or len(set(items)) != len(items) or [row["name"] for row in data] != ["minecraft:" + n for n in items]
            or "stone" not in registries["block"] or "pig" not in registries["entity_type"]):
        raise ValueError("Item extract or targets do not match the registry")
    width = math.isqrt(len(items) - 1) + 1
    for index, (name, row) in enumerate(zip(items, data, strict=True)):
        if not isinstance(row.get("class"), str) or not row["class"]:
            raise ValueError(f"Missing item class for {name}")
        pos = pad(index, width, 16)
        x, y, z = pos
        actions = {"air": {"use_item": "Probe"}, "block": {"use_on": ["Probe", x, y, z]},
                   "entity": {"interact": ["Probe", "minecraft:pig"]}}
        for variant in variants:
            yield probe("item", name, row["name"], row["class"], variant, pos, [0, 1, 4, 20],
                        client=True, player="Probe", feet=[x + 0.5, y, z + 2.5], slot=0,
                        hand=None if name == "air" else row["name"], action=actions[variant],
                        target={"air": None, "block": "minecraft:stone", "entity": "minecraft:pig"}[variant])


def recipe_probes(registries, variants):
    for index, (entry, owner, station, recipe, grid, ids) in enumerate(recipe_map.recipes(registries)):
        if station in variants:
            duration = recipe.get("cookingtime", 1)
            ticks = [0, 1, 400, 401] if station == "brewing_stand" else [0, duration]
            fuel = {"brewing_stand": "blaze_powder", "furnace": "coal", "blast_furnace": "coal",
                    "smoker": "coal"}.get(station)
            yield probe("recipe", entry.removeprefix("minecraft:"), entry, owner, station,
                        pad(index, 48, 16), ticks, serializer=recipe["type"], grid=grid,
                        fuel="minecraft:" + fuel if fuel else None, display_ids=ids)


def loot_probes():
    for index, (entry, context, sequence) in enumerate(data_map.loot_tables()):
        yield probe("loot_table", entry.removeprefix("minecraft:"), entry, "LootTable", "roll",
                    pad(index, 32, 16), [0], context=context, random_sequence=sequence, loot_seed=SEED)


def advancement_probes(types, variants):
    for index, (name, owner, case) in enumerate(data_map.trigger_cases(types)):
        variant = "impossible" if name == "impossible" else "criterion" if case else "trigger"
        if variant in variants:
            key = name if not case else f"{name}/{case['advancement']}/{case['criterion']}"
            extra = {}
            ticks = [0, 1]
            if variant == "trigger":
                extra = {"pack": data_map.trigger_pack(name), "isolated": True}
                case = {"advancement": "suite:" + name, "criterion": "probe", "conditions": {}}
                if name == "voluntary_exile":
                    ticks = [0, 1, 599, 600, 601, 602]
                    extra["preset"] = "minecraft:normal"
                elif name == "used_ender_eye":
                    extra["preset"] = "minecraft:normal"
            yield probe("trigger_type", key, "minecraft:" + name, owner, variant, pad(index, 64, 16),
                        ticks, criterion=case, award=variant != "impossible", **extra)


def command_probes(registries, variants):
    for index, mode, name, owner, details in command_map.paths(registries):
        variant = mode if details["available"] else "unavailable"
        if variant in variants:
            yield probe("command", f"{name}/{index}/{mode}", name, owner, variant, [8, 65, 8], [0], **details)


def gametest_probes(registries, variants):
    for name, instance, ticks in gametest_map.instances(registries):
        for rotation in variants:
            turns = gametest_map.ROTATIONS.index(rotation)
            yield probe("test_instance", name, name, "FunctionGameTestInstance", rotation, [4, 65, 7], ticks,
                        isolated=True, preset="minecraft:flat", instance=instance,
                        setup=["setblock 4 64 4 minecraft:stone",
                               f"execute positioned 4 65 4 run test run {name} 1 false {turns}"],
                        observe="data get block 4 65 7")


def world_probes(group, registries, variants):
    if group == "dimensions":
        for preset, entry, owner, properties in world_map.dimensions(registries):
            for variant in variants:
                yield probe("dimension", f"{preset}/{entry}", entry, owner, variant, [8, 65, 8], [0],
                            preset=preset, isolated=True, restart=variant == "reload", **properties)
    elif group == "portals":
        for block, owner, pos, case, destination, ticks in world_map.portal_cases(registries["block"]):
            yield probe("block", block, "minecraft:" + block, owner, "transfer", pos, list(range(ticks + 1)),
                        source="minecraft:overworld", destination="minecraft:" + destination,
                        case=case, isolated=True, preset="minecraft:flat")
    else:
        for name, enabled in world_map.packs():
            for variant in variants:
                yield probe("data_pack", name, name, "ServerPacksSource", variant, [8, 65, 8], [0],
                            enabled=enabled, isolated=True, restart=variant == "restart")
        for name, owner, details in world_map.directory_packs():
            for variant in variants:
                yield probe("data_pack", "file/" + name, "file/" + name, owner, variant, [8, 65, 8], [0],
                            isolated=True, restart=variant == "restart", **details)


def probes(group, variant=None):
    variants = GROUPS[group]
    if variant is not None and variant not in variants:
        raise ValueError(f"Invalid {group} variant: {variant}")
    selected = (variant,) if variant else variants
    registries = matrix.registries()
    if group in ("dimensions", "portals", "packs"):
        yield from world_probes(group, registries, selected)
    elif group == "block_entities":
        yield from block_entity_probes(registries, selected)
    elif group == "items":
        yield from item_probes(registries, selected)
    elif group == "recipes":
        yield from recipe_probes(registries, selected)
    elif group == "loot":
        yield from loot_probes()
    elif group == "advancements":
        yield from advancement_probes(registries["trigger_type"], selected)
    elif group == "commands":
        yield from command_probes(registries, selected)
    elif group == "gametests":
        yield from gametest_probes(registries, selected)
    elif group == "blocks":
        yield from block_probes(registries["block"], selected)
    else:
        yield from entity_probes(registries["entity_type"], selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=GROUPS)
    parser.add_argument("--variant")
    args = parser.parse_args()
    count = 0
    try:
        for row in probes(args.group, args.variant):
            print(json.dumps(row, separators=(",", ":"), allow_nan=False))
            count += 1
    except ValueError as error:
        parser.error(str(error))
    if not count:
        parser.error("Empty parity map")


if __name__ == "__main__":
    main()
