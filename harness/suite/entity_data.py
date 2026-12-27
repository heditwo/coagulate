import math
import re

from harness.diff import snbt


def finite_double(value):
    return isinstance(value, str) and value.endswith(("d", "D")) and math.isfinite(float(value[:-1]))


def valid_vector(vector):
    return isinstance(vector, list) and len(vector) == 3 and all(map(finite_double, vector))


def entity_vector(output, expected_name=None):
    name, found, payload = output.partition(" has the following entity data: ")
    if not found or not name or (expected_name is not None and name != expected_name):
        return False
    return valid_vector(snbt.parse(payload))


def tagged_entity_data(tag, output):
    _, found, payload = output.partition(" has the following entity data: ")
    if not found:
        return False
    data = snbt.parse(payload)
    if not isinstance(data, dict) or not isinstance(data.get("Tags"), list) or f'"{tag}"' not in data["Tags"]:
        return False
    for key in ("Pos", "Motion"):
        vector = data.get(key)
        if not valid_vector(vector):
            return False
    return True


def structure_data(command, output):
    path = command.rsplit(" ", 1)[-1]
    _, found, payload = output.partition(" has the following entity data: ")
    if not found:
        return False
    value = snbt.parse(payload)
    if path == "LeftHanded":
        return value in ("0b", "1b")
    if path in ("variant", "sound_variant"):
        return isinstance(value, str) and re.fullmatch(r'"minecraft:[a-z0-9_./-]+"', value) is not None
    if path != "attributes" or not isinstance(value, list):
        return False
    ranges = [entry for entry in value if isinstance(entry, dict) and entry.get("id") == '"minecraft:follow_range"']
    if len(ranges) != 1 or not isinstance(ranges[0].get("modifiers"), list):
        return False
    bonuses = [mod for mod in ranges[0]["modifiers"]
               if isinstance(mod, dict) and mod.get("id") == '"minecraft:random_spawn_bonus"']
    if len(bonuses) != 1:
        return False
    return finite_double(bonuses[0].get("amount"))
