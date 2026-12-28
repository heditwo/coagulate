"""Container state of chest boats and chest rafts across a save and reload."""

from functools import cache
import zlib

from harness.diff import anvil, canon, snbt
from harness.joinkit.wire import DecodeError, Tag
from .entity_data import tagged_entity_data
from .saved import RELEASE_ARENA, component_value

NAME = "chest-vehicles"
CARGO = ('Items:[{Slot:0b,id:"minecraft:apple",count:3,components:{"minecraft:custom_data":{probe:1b}}},'
         '{Slot:26b,id:"minecraft:stone",count:2,components:{"minecraft:custom_data":{probe:[I;2,3]}}}]')
LOOT = 'LootTable:"minecraft:chests/simple_dungeon"'
FIELDS = ("Items", "LootTable", "LootTableSeed")


def vehicles():
    for family, plain, chest, z in (("boat", "acacia_boat", "acacia_chest_boat", 4),
                                     ("raft", "bamboo_raft", "bamboo_chest_raft", 9)):
        for i, (kind, payload) in enumerate((("plain", ""), ("empty", "Items:[]"), ("cargo", CARGO),
                                             ("loot", LOOT), ("seeded", LOOT + ",LootTableSeed:73L"))):
            tag = f"{family}_{kind}"
            entity = "minecraft:" + (plain if not i else chest)
            data = f'Tags:["{tag}"],UUID:[I;40,50,{z},{i}],NoGravity:1b'
            if payload:
                data += "," + payload
            yield tag, entity, f"summon {entity} {2 + i * 3}.5 65 {z}.5 {{{data}}}", snbt.parse("{" + data + "}")


def case():
    rows = list(vehicles())
    queries = {tag: f"data get entity @e[tag={tag},limit=1]" for tag, *_ in rows}
    return {"setup": [row[2] for row in rows], "ticks": 1, "observe": queries,
            "saved_containers": list(queries), "finish": [RELEASE_ARENA, {"save": True}]}


def inventory(data):
    return {key: component_value(data[key]) for key in FIELDS if key in data}


def captured_labels(entries):
    from .matrix import extract_json

    labels = {}
    for capture in extract_json("entity_nbt.json")["entities"]:
        name = capture["name"]
        if name not in entries:
            continue
        label, separator, _ = capture["text"].partition(canon.ENTITY_DATA)
        if name in labels or not separator or not label.strip():
            raise ValueError(f"Invalid vehicle label: {name}")
        labels[name] = label
    if labels.keys() != set(entries):
        raise ValueError("Missing vehicle label")
    return labels


@cache
def restart_labels():
    return captured_labels({entity for _, entity, _, _ in vehicles()})


def reading(tag, row):
    output = row["output"]
    if row["input"] != f"data get entity @e[tag={tag},limit=1]" or not tagged_entity_data(tag, output):
        raise ValueError(f"Missing vehicle {tag}")
    _, entity, command, expected = next(row for row in vehicles() if row[0] == tag)
    label, _, body = output.partition(canon.ENTITY_DATA)
    if label != restart_labels()[entity]:
        raise ValueError(f"Wrong vehicle label: {tag}")
    data = snbt.parse(body)
    x, _, z = command.split()[2:5]
    if (data["UUID"] != expected["UUID"] or data["Tags"] != expected["Tags"]
            or data["Pos"] != [x + "d", "65.0d", z + "d"] or inventory(data) != inventory(expected)):
        raise ValueError(f"Wrong vehicle identity or inventory: {tag}")
    return data


def saved_entities(chunks):
    for key, chunk in chunks.items():
        pending = [(chunk.value["Entities"], True)]
        while pending:
            entities, root = pending.pop()
            if entities.type != "list" or any(item.type != "compound" for item in entities.value):
                raise ValueError("Invalid entity list")
            for item in entities.value:
                yield key, root, item.value
                if "Passengers" in item.value:
                    pending.append((item.value["Passengers"], False))


def saved_problem(folder, rows):
    try:
        chunks = anvil.read_chunks(folder, kind="entities", typed=True)
    except (OSError, EOFError, ValueError, DecodeError, anvil.AnvilError, zlib.error):
        return "missing_entity_region"
    if set(rows) != set(case()["observe"]):
        return "vehicle_roster"
    if (0, 0) not in chunks or chunks[0, 0].value.get("Position") != Tag("int_array", [0, 0]):
        return "vehicle_chunk"
    entities = list(saved_entities(chunks))
    for tag, entity, _, expected in vehicles():
        live = reading(tag, rows[tag])
        uuid = component_value(expected["UUID"])
        found = [item for item in entities if item[2].get("UUID") == uuid]
        if len(found) != 1 or found[0][:2] != ((0, 0), True):
            return "saved_vehicle." + tag
        data = found[0][2]
        if component_value(data) != component_value(live | {"id": f'"{entity}"'}):
            return "saved_vehicle." + tag
    return None
