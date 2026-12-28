"""Select block entity save and reload probes from the registry and the lab capture."""

import re

from harness.diff import snbt
from . import matrix

VARIANTS = ("save_reload", "filled", "moving_piston")
SOURCE = matrix.CACHE / "decompiled/src/net/minecraft/world/level/block/entity/BlockEntityTypes.java"
SINGLE_ITEM = {"jukebox": ("RecordItem", "music_disc_13"), "lectern": ("Book", "writable_book"),
               "decorated_pot": ("item", "apple"), "brushable_block": ("item", "emerald")}


def class_names(source, types):
    pairs = re.findall(r"public static final BlockEntityType<(\w+)> (\w+) = register\(", source)
    classes = {field.lower(): owner for owner, field in pairs}
    if len(pairs) != len(types) or len(classes) != len(types) or set(classes) != set(types):
        raise ValueError("Block entity classes do not match the generated registry")
    return classes


def fill(name, capture, items, entities=()):
    if name == "beehive":
        if capture.get("bees") != [] or "bee" not in entities:
            raise ValueError("Expected an empty hive and a registered bee")
        return '{bees:[{entity_data:{id:"minecraft:bee"},ticks_in_hive:0,min_ticks_in_hive:600}]}'
    if name == "vault":
        if not isinstance(capture.get("server_data"), dict) or "emerald" not in items:
            raise ValueError("Expected vault server data and a registered emerald")
        return '{server_data:{items_to_eject:[{id:"minecraft:emerald",count:1}]}}'
    if name in SINGLE_ITEM:
        field, item = SINGLE_ITEM[name]
    elif name == "shulker_box" or capture.get("Items") == []:
        field = "Items"
        item = {"chiseled_bookshelf": "book", "brewing_stand": "potion", "campfire": "beef",
                "furnace": "iron_ore", "blast_furnace": "iron_ore", "smoker": "beef"}.get(name, "apple")
    else:
        return None
    if item not in items:
        raise ValueError(f"Missing fill item: {item}")
    stack = f'id:"minecraft:{item}",count:1'
    if field == "Items":
        return "{Items:[{Slot:0b," + stack + "}]}"
    return "{" + field + ":{" + stack + "}}"


def one_tick_capture(row):
    entry = row["type"]
    if entry not in ("minecraft:hopper", "minecraft:trial_spawner", "minecraft:vault"):
        if "one_tick_text" in row or "one_tick_varying" in row:
            raise ValueError(f"Unexpected one-tick capture for {entry}")
        return {}
    text = row.get("one_tick_text")
    if not isinstance(text, str) or not text or "one_tick_varying" not in row:
        raise ValueError(f"Incomplete one-tick capture for {entry}")
    data = snbt.parse(text)
    if not isinstance(data, dict) or data.get("id") != f'"{entry}"':
        raise ValueError(f"Wrong one-tick capture for {entry}")
    return {"text": text, "varying": row["one_tick_varying"]}


def placements(registries):
    types = registries["block_entity_type"]
    owners = class_names(SOURCE.read_text(), types)
    blocks = registries["block"]
    indices, starts, tick_starts = matrix.generated_tables(
        "extracted_data.blood", "DEFAULT_NBT_BLOCK", "DEFAULT_NBT_VARYING_START", "ONE_TICK_NBT_VARYING_START")
    captures = matrix.extract_json("block_entity_nbt.json")["types"]
    by_type = {row["type"]: row for row in captures}
    if len(captures) != len(types) or set(by_type) != {"minecraft:" + name for name in types}:
        raise ValueError("Incomplete block entity capture")
    source = (matrix.HARNESS.parent / "pkg/vanilla/extracted_data.blood").read_text()
    rows = [by_type["minecraft:" + name] for name in types]
    matrix.check_captures("DEFAULT_NBT", "DEFAULT_NBT_VARYING", rows, source, starts)
    matrix.check_captures("ONE_TICK_NBT", "ONE_TICK_NBT_VARYING",
                          [one_tick_capture(row) for row in rows], source, tick_starts)
    for index, (name, block_id) in enumerate(zip(types, indices, strict=True)):
        if type(block_id) is not int or not 0 <= block_id < len(blocks):
            raise ValueError(f"Invalid block ID for {name}")
        entry = "minecraft:" + name
        row = by_type.get(entry)
        block = "minecraft:" + blocks[block_id]
        if (not row or row.get("block") != block or "error" in row
                or row.get("no_block_entity", False) is not (name == "piston")
                or name != "piston" and not row.get("text")):
            raise ValueError(f"Invalid block entity capture for {entry}")
        if name == "piston":
            yield index, name, owners[name], block, "moving_piston", None
        else:
            data = snbt.parse(row["text"])
            if not isinstance(data, dict) or data.get("id") != f'"{entry}"' or "Items" in data and data["Items"] != []:
                raise ValueError(f"Invalid default data for {entry}")
            yield index, name, owners[name], block, "save_reload", None
            nbt = fill(name, data, registries["item"], registries.get("entity_type", ()))
            if nbt:
                yield index, name, owners[name], block, "filled", nbt
