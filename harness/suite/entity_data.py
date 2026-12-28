import math
import re

from harness.diff import snbt


def finite_double(value):
    return finite_scalar(value, "d")


def finite_scalar(value, suffix):
    if not isinstance(value, str) or not value.lower().endswith(suffix):
        return False
    try:
        number = float(value[:-1])
    except ValueError:
        return False
    return math.isfinite(number) and (suffix != "f" or abs(number) <= 3.4028235e38)


def valid_vector(vector):
    return isinstance(vector, list) and len(vector) == 3 and all(map(finite_double, vector))


def entity_vector(output, expected_name=None):
    name, found, payload = output.partition(" has the following entity data: ")
    if not found or not name or (expected_name is not None and name != expected_name):
        return False
    return valid_vector(snbt.parse(payload))


def living_value(path, output):
    name, found, payload = output.partition(" has the following entity data: ")
    if not name or not found:
        return False
    if path == "HurtTime":
        return bool(re.fullmatch(r"(?:0|[1-9][0-9]{0,4})s", payload)) and int(payload[:-1]) <= 32767
    if path == "Health" and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?f", payload):
        return finite_scalar(payload, "f")
    return False


def pig_attack_reading(tick, field, output):
    name, found, payload = output.partition(" has the following entity data: ")
    if name != "Pig" or not found:
        return False
    if field == "health":
        return payload == ("10.0f" if tick < 6 else "9.0f")
    if field == "hurt_time":
        return payload == f"{max(0, 15 - tick) if tick >= 6 else 0}s"
    if field == "motion":
        return payload == ("[0.0d, 0.0d, 0.0d]" if tick < 6 else "[0.0d, 0.0d, -0.4000000059604645d]")
    return field == "position" and payload == "[5.5d, 65.0d, 5.5d]"


def tagged_entity_data(tag, output):
    name, found, payload = output.partition(" has the following entity data: ")
    if not name.strip() or not found:
        return False
    data = snbt.parse(payload)
    if not isinstance(data, dict) or not isinstance(data.get("Tags"), list) or f'"{tag}"' not in data["Tags"]:
        return False
    for key in ("Pos", "Motion"):
        vector = data.get(key)
        if not valid_vector(vector):
            return False
    rotation = data.get("Rotation")
    if not isinstance(rotation, list) or len(rotation) != 2 or not all(finite_scalar(x, "f") for x in rotation):
        return False
    uuid = data.get("UUID")
    if (not isinstance(uuid, tuple) or uuid[0] != "I" or len(uuid[1]) != 4
            or not all(re.fullmatch(r"-?\d{1,10}", x) and -(1 << 31) <= int(x) < 1 << 31 for x in uuid[1])):
        return False
    return True


def structure_data(command, output):
    path = command.rsplit(" ", 1)[-1]
    name, found, payload = output.partition(" has the following entity data: ")
    if not name.strip() or not found:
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
