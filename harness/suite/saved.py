"""Check saved container positions and stacks against the last live queries."""

from dataclasses import dataclass
from datetime import datetime
import re
import struct
import zlib

from harness.diff import anvil, plan, snbt
from harness.joinkit.wire import DecodeError, Tag
from .records import read_json

BLOCK_QUERY = re.compile(r"data get block (-?\d+) (-?\d+) (-?\d+)")
SET_BLOCK = re.compile(r"setblock (-?\d+ -?\d+ -?\d+) [a-z0-9_:]+(?:\[[^\]]*\])?(\{.*\})?(?: (?:replace|destroy|keep|strict))?")
PLACED_STACK = re.compile(
    r"item replace block (-?\d+ -?\d+ -?\d+) container\.(\d+) with (?:minecraft:)?([a-z0-9_]+)"
    r"(?:\[minecraft:custom_data=(\{.*\})\])? (\d+)")
RELEASE_ARENA = "forceload remove -16 -16 15 15"
RELEASE_REPLY = "Unmarked 4 chunks in minecraft:overworld from [-1, -1] to [0, 0] for force loading"
RESTORE_REPLY = "Marked 4 chunks in minecraft:overworld from [-1, -1] to [0, 0] to be force loaded"


def saved_container(chunks, position):
    x, y, z = position
    root = chunks[x // 16, z // 16]
    if root.type != "compound":
        raise ValueError("Invalid chunk root")
    chunk = root.value
    if (chunk["xPos"], chunk["zPos"]) != (Tag("int", x // 16), Tag("int", z // 16)):
        raise ValueError("Wrong chunk coordinates")
    entities = chunk["block_entities"]
    if entities.type != "list" or entities.element != "compound":
        raise ValueError("Invalid block entity list")
    found = None
    for block in entities.value:
        if block.type != "compound" or any(block.value[key].type != "int" for key in "xyz"):
            raise ValueError("Invalid block entity coordinates")
        if tuple(block.value[key].value for key in "xyz") == position:
            if found is not None:
                raise ValueError("Duplicate saved block entity")
            found = block.value
    if found is None:
        raise ValueError("Missing saved block entity")
    return found


def block_data(row):
    position = tuple(map(int, BLOCK_QUERY.fullmatch(row["input"]).groups()))
    prefix = ", ".join(map(str, position)) + " has the following block data: "
    if not row["output"].startswith(prefix):
        raise ValueError("Missing block data")
    live = snbt.parse(row["output"][len(prefix):])
    if tuple(live.get(key) for key in "xyz") != tuple(map(str, position)):
        raise ValueError("Wrong block coordinates")
    return live


def component_value(value):
    if isinstance(value, Tag):
        if value.type == "compound":
            return component_value(value.value)
        if value.type == "list":
            return Tag("list", [component_value(item) for item in value.value], value.element)
        if value.type in ("float", "double"):
            return Tag(value.type, struct.pack(">f" if value.type == "float" else ">d", value.value))
        return value
    if isinstance(value, dict):
        return Tag("compound", {key: component_value(child) for key, child in value.items()})
    if isinstance(value, list):
        items = [component_value(child) for child in value]
        kinds = {item.type for item in items}
        if len(kinds) > 1:
            items = [item if item.type == "compound" else Tag("compound", {"": item}) for item in items]
        return Tag("list", items, items[0].type if items else "end")
    if isinstance(value, tuple):
        kind, values = value
        array = {"B": "byte_array", "I": "int_array", "L": "long_array"}[kind]
        return Tag(array, [int(v.rstrip("bBlL")) for v in values])
    if value.startswith('"'):
        return Tag("string", read_json(value))
    if value in ("true", "false"):
        return Tag("byte", int(value == "true"))
    suffix = value[-1].lower()
    if suffix in "bslfd":
        value = value[:-1]
    else:
        suffix = "d" if any(c in value for c in ".Ee") else "i"
    if suffix in "fd":
        return component_value(Tag("float" if suffix == "f" else "double", float(value)))
    return Tag({"b": "byte", "s": "short", "i": "int", "l": "long"}[suffix], int(value))


def stacks(items):
    if not isinstance(items, list):
        raise ValueError("Expected an inventory list")
    slots = {}
    for stack in items:
        item = component_value(stack).value
        if (not isinstance(item, dict) or item.keys() - {"Slot", "count", "id", "components"}
                or item["Slot"].type != "byte" or item["count"].type != "int" or item["id"].type != "string"):
            raise ValueError("Invalid inventory stack")
        slot = item["Slot"].value
        if slot in slots:
            raise ValueError("Duplicate inventory slot")
        components = item.get("components")
        if components is not None and components.type != "compound":
            raise ValueError("Invalid component map")
        slots[slot] = (item["id"], item["count"], components)
    return slots


@dataclass
class InitialInventory:
    slots: dict
    complete: bool

    def matches(self, contents):
        if self.complete:
            return self.slots == contents
        return all(contents.get(slot) == stack for slot, stack in self.slots.items())


def initial_stacks(steps):
    placed = {}
    for step in steps:
        if step["note"][1] != "setup":
            continue
        command = step.get("rcon", "")
        if block := SET_BLOCK.fullmatch(command):
            query = "data get block " + block[1]
            placed.pop(query, None)
            if block[2] and "Items" in block[2]:
                data = snbt.parse(block[2])
                if "Items" in data:
                    placed[query] = InitialInventory(stacks(data["Items"]), complete=True)
            continue
        match = PLACED_STACK.fullmatch(command)
        if not match:
            continue
        position, slot, item, custom, count = match.groups()
        components = component_value({"minecraft:custom_data": snbt.parse(custom)}) if custom else None
        inventory = placed.setdefault("data get block " + position, InitialInventory({}, complete=False))
        inventory.slots[int(slot)] = (
            Tag("string", "minecraft:" + item), Tag("int", int(count)), components)
    return placed


def matches(chunks, row):
    live = block_data(row)
    saved = saved_container(chunks, tuple(int(live[key]) for key in "xyz"))
    if component_value(live["id"]) != saved["id"]:
        return False
    return stacks(live["Items"]) == stacks(saved["Items"].value)


def world_problem(folder, containers):
    try:
        if not anvil.read_nbt_file(folder / "level.dat").get("Data"):
            return "missing_world"
        chunks = anvil.read_chunks(folder, typed=True)
        if not chunks:
            return "missing_world"
    except (OSError, EOFError, ValueError, DecodeError, anvil.AnvilError, zlib.error):
        return "missing_world"
    for field, row in containers.items():
        try:
            if row is not None and matches(chunks, row):
                continue
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            pass
        return "saved_container." + field
    return None


RELOAD_REPLIES = (
    ("The game is frozen",),
    ("No chunks were marked for force loading", RESTORE_REPLY),
)


def reload_plan(scenario):
    fields = scenario["saved_containers"]
    queries = {step["note"][1]: step["rcon"] for step in scenario["steps"] if step["note"][1] in fields}
    return {"name": scenario["name"] + "--reload", "prelude": [],
            "steps": [{"rcon": "tick freeze"}, {"rcon": "forceload add -16 -16 15 15", "settle": 1},
                      *({"rcon": queries[field]} for field in fields)]}


def reloaded(folder, scenario, server):
    restart = read_json((folder / "restart.json").read_text())
    before, after = restart["before"], restart["after"]
    if (not before["container"] or before["container"] != after["container"]
            or datetime.fromisoformat(before["started"]) >= datetime.fromisoformat(after["started"])):
        raise ValueError("No restart of the original container")
    probe = reload_plan(scenario)
    result = read_json((folder / "reload/result.json").read_text())
    rows = result["steps"]
    if (result["scenario"] != probe["name"] or result["server"] != server or result.get("error")
            or result.get("errors") or result.get("bots") or plan.check(probe, rows)
            or any(row.get("error") or row.get("errors") or not row.get("output") for row in rows)):
        raise ValueError("Invalid reload result")
    setup = rows[:len(RELOAD_REPLIES)]
    if scenario["steps"][-2].get("rcon") == RELEASE_ARENA and setup[1]["output"] != RESTORE_REPLY:
        raise ValueError("Reload did not restore all four arena chunks")
    for row, allowed in zip(setup, RELOAD_REPLIES, strict=True):
        if row["output"] not in allowed:
            raise ValueError(f"{folder.name} reload {row['input']}: {row['output']!r}")
    readings = dict(zip(scenario["saved_containers"], rows[len(setup):], strict=True))
    return tuple(row["output"] for row in setup), readings
