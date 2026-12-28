"""Check the input, start, last brewing tick and completed potion at each stand."""

from functools import cache
import json

from harness.diff import parity_block_entities as entities, parity_map, plan, snbt
from harness.suite import data_map, saved

TIMERS = {0: 0, 1: 400, 400: 1, 401: 0}


@cache
def outputs():
    return {key: recipe["output"] for key, recipe in data_map.definitions("recipe")
            if recipe["type"] == "minecraft:brewing"}


def items(probe, tick):
    details = probe["details"]
    (potion, reagent), = details["grid"]
    if tick == 401:
        slots = {0: outputs()[probe["entry"]]}
        if reagent["id"] == "minecraft:dragon_breath":
            slots[3] = {"id": "minecraft:glass_bottle"}
    else:
        slots = {0: potion, 3: reagent}
        if tick == 0:
            slots[4] = {"id": details["fuel"]}
    return [snbt.parse(json.dumps({"count": 1, **item})) | {"Slot": f"{slot}b"} for slot, item in slots.items()]


def scenario(probes):
    if (not probes or len({tuple(p["pos"]) for p in probes}) != len(probes)
            or any(p["registry"] != "recipe" or p["variant"] != "brewing_stand"
                   or p["details"]["ticks"] != list(TIMERS) for p in probes)):
        raise ValueError("expected distinct brewing stands")
    parity_map.check_inputs(probes)
    steps = [{"rcon": f"forceload add {x} {z}"} for x, _, z in (p["pos"] for p in probes)]
    steps.extend([{"wait_ticks": 40}, {"rcon": "tick freeze", "expect": "The game is frozen"},
                  {"rcon": "time query gametime"}])
    for probe in probes:
        x, y, z = probe["pos"]
        nbt = snbt.canonical({"Items": items(probe, 0)})
        steps.append({"rcon": f"setblock {x} {y} {z} minecraft:brewing_stand{nbt} strict",
                      "expect": f"Changed the block at {x}, {y}, {z}"})
    return entities.timed_queries("brewing", probes, steps, TIMERS, plan.PRELUDE)


def read_stand(step, probe, phase, tick):
    if not isinstance(step.get("output"), str):
        raise ValueError("missing brewing stand")
    data = saved.block_data(step)
    if (data.get("id") != '"minecraft:brewing_stand"' or data.get("BrewTime") != str(TIMERS[tick])
            or data.get("Fuel") != ("19" if tick else "0")):
        raise ValueError("wrong brewing stand, timer or fuel")
    if saved.stacks(data["Items"]) != saved.stacks(items(probe, tick)):
        raise ValueError("wrong brewing inputs or output")
    return snbt.canonical(data)


def observations(case, owners, result, *, diffs=None):
    return entities.timed_observations(case, owners, result, TIMERS, read_stand, diffs=diffs)
