"""Survival interactions with a single tagged animal on the frozen flat pad."""

from functools import cache
import struct

from harness.diff import canon, snbt
from .saved import component_value
from .vehicles import captured_labels

TARGET = struct.pack(">4i", 71, 72, 73, 74)
CASES = {
    "bucket-axolotl": ("axolotl", "water_bucket", "Variant:3,Age:-100", ()),
    "bucket-tropical-fish": ("tropical_fish", "water_bucket", "Variant:117899265,Health:2.5f", ()),
    "dye-sheep": ("sheep", "red_dye", "Color:0b", ("Color",)),
    "feed-baby-cow": ("cow", "wheat", "Age:-24000", ("Age",)),
    "feed-cow": ("cow", "wheat", "", ("InLove",)),
    "milk-cow": ("cow", "bucket", "", ()),
    "shear-mooshroom": ("mooshroom", "shears", 'Type:"brown"', ()),
    "shear-sheep": ("sheep", "shears", "Color:14b", ("Sheared",)),
    "shear-snow-golem": ("snow_golem", "shears", "", ("Pumpkin",)),
    "tempt-feed-horse": ("horse", "golden_carrot", "Age:-24000", ("Age", "Temper")),
}
NAMES = {"entities--animal-" + key for key in CASES}
DROPS = {"sheep": ("red_wool", 2), "mooshroom": ("brown_mushroom", 5), "snow_golem": ("carved_pumpkin", 1)}


@cache
def labels():
    return captured_labels({"minecraft:" + kind for kind, *_ in CASES.values()})


def valid_inventory(name, tick, inventory):
    kind, item, *_ = CASES[name.removeprefix("entities--animal-")]
    if tick and item not in ("water_bucket", "bucket", "shears"):
        return inventory == {}
    if inventory is None or inventory.keys() != {0}:
        return False
    held, count, components = inventory[0]
    expected = {"bucket": "milk_bucket", "water_bucket": kind + "_bucket"}.get(item, item) if tick else item
    if held.value != "minecraft:" + expected or count.value != 1:
        return False
    data = components.value if components else {}
    if not tick or item == "bucket":
        return not data
    if item == "shears":
        return components == component_value({"minecraft:damage": "1"})
    entity = {"Silent": "1b", "NoAI": "1b"}
    if kind == "axolotl":
        entity.update(Health="14.0f", Age="-100", AgeLocked="0b")
        traits = {"minecraft:axolotl/variant": '"cyan"'}
    else:
        entity.update(Health="2.5f")
        traits = {"minecraft:tropical_fish/pattern": '"flopper"', "minecraft:tropical_fish/base_color": '"gray"',
                  "minecraft:tropical_fish/pattern_color": '"gray"'}
    return components == component_value({"minecraft:bucket_entity_data": entity, **traits})


def valid_read(name, field, tick, output):
    kind, item, _, fields = CASES[name.removeprefix("entities--animal-")]
    if not isinstance(output, str):
        return False
    if field == "target":
        present = not tick or (item != "water_bucket" and kind != "mooshroom")
        return output == ("Test passed. Count: 1" if present else "Test failed")
    if field in ("cows", "items"):
        if not tick:
            return output == "Test failed"
        if field == "cows":
            return output == "Test passed. Count: 1"
        return output == f"Test passed. Count: {DROPS[kind][1]}"
    if field in ("cow", "loot") and not tick:
        return output == "No entity was found"
    label, sep, payload = output.partition(canon.ENTITY_DATA)
    if not label.strip() or not sep:
        return False
    if field == "loot":
        try:
            stack = snbt.parse(payload)
        except ValueError:
            return False
        drop, _ = DROPS[kind]
        return label == drop.replace("_", " ").title() and stack == {"id": f'"minecraft:{drop}"', "count": "1"}
    if field == "cow":
        return label == labels()["minecraft:cow"] and payload == "1b"
    if label != labels()["minecraft:" + kind] or field not in [key.lower() for key in fields]:
        return False
    if field == "age":
        after_feeding = -21600 if kind == "cow" else -22800
        return payload == str(after_feeding + tick if tick else -24000)
    before, after = {"sheared": ("0b", "1b"), "pumpkin": ("1b", "0b"), "color": ("0b", "14b"),
                     "inlove": ("0", str(600 - tick)), "temper": ("0", "5")}[field]
    return payload == (after if tick else before)


def cases():
    for name, (kind, item, extra, fields) in CASES.items():
        target = "minecraft:" + kind
        setup = [{"join": "Probe"}, "fill 2 64 2 8 64 9 stone", "gamemode creative Probe",
                 {"rcon": "tp Probe 5.5 65 7.5 180 0", "settle": 2}]
        if item == "water_bucket":
            setup.append("fill 4 65 4 6 66 6 water")
        data = 'NoAI:1b,Silent:1b,UUID:[I;71,72,73,74],Tags:["target"]'
        if extra:
            data += "," + extra
        setup.extend([f"summon {target} 5.5 65 5.5 {{{data}}}", f"execute if entity @e[type={target},tag=target]",
                      {"hold": ["Probe", "minecraft:" + item, 0]}, {"check_hand": True}, "gamemode survival Probe"])
        observe = {"inventory": "data get entity Probe Inventory", "target": f"execute if entity @e[type={target}]"}
        for field in fields:
            observe[field.lower()] = "data get entity @e[tag=target,limit=1] " + field
        if item == "shears":
            observe.update(items="execute if entity @e[type=item]", loot="data get entity @e[type=item,limit=1] Item")
        if kind == "mooshroom":
            observe.update(cows="execute if entity @e[type=minecraft:cow]", cow="data get entity @e[type=minecraft:cow,limit=1] NoAI")
        yield "entities", "animal-" + name, {
            "setup": setup, "at": {"1": [{"interact": ["Probe", target]}]}, "ticks": 3,
            "require_change": ["inventory", *(field.lower() for field in fields)], "observe": observe,
        }
