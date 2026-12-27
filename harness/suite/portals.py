"""Check the tagged entity's presence on both sides of a portal."""

import re

from .entity_data import entity_vector


DESTINATIONS = {"dimensions--entity-end-portal": "the_end", "dimensions--entity-nether-portal": "the_nether"}
SELECTOR = "type=minecraft:pig,tag=dim_pig,distance=0.."
PRESENT = "Test passed. Count: 1"
ABSENT = "Test failed"


def transfer_steps(scenario, observations):
    destination = DESTINATIONS.get(scenario["name"])
    if not destination:
        return []
    by_tick = {}
    for index in sorted(observations):
        step = scenario["steps"][index]
        by_tick.setdefault(step["note"][0], {})[step.get("rcon")] = index
    if len(by_tick) < 2 or list(by_tick) != list(range(len(by_tick))):
        raise ValueError("Missing portal ticks")
    source = f"execute in minecraft:overworld if entity @e[{SELECTOR}]"
    prefix = f"execute in minecraft:{destination}"
    target = f"{prefix} if entity @e[{SELECTOR}]"
    entity = f"{prefix} run data get entity @e[{SELECTOR},limit=1]"
    queries = [source, target, f"{entity} Pos"]
    if destination == "the_nether":
        queries.append(f"{entity} PortalCooldown")
    else:
        queries.extend(f"{prefix} if blocks {box} all" for box in (
            "98 48 -2 102 48 2 98 100 -2", "98 49 -2 102 51 2 98 101 -2", "98 48 -2 102 48 2 98 110 -2"))
    return [[row[query] for query in queries] for row in by_tick.values()]


def transfer_failure(steps, records, offset, checked):
    arrived = False
    for tick, indices in enumerate(steps):
        source, target, position, *extra = indices
        if not checked.issuperset(indices):
            return next(i for i in indices if i not in checked)
        origin, destination, output, *values = (records[offset + i]["output"] for i in indices)
        if (origin, destination) == (PRESENT, ABSENT):
            if arrived or tick == len(steps) - 1:
                return source
            if output != "No entity was found":
                return position
        elif (origin, destination) == (ABSENT, PRESENT):
            if tick == 0:
                return source
            if not entity_vector(output, "Pig"):
                return position
            arrived = True
        else:
            return target
        if len(extra) == 1:
            if arrived:
                if not re.fullmatch(r"Pig has the following entity data: (?:0|[1-9][0-9]*)", values[0]):
                    return extra[0]
            elif values[0] != "No entity was found":
                return extra[0]
        else:
            expected = ("Test passed. Count: 25", "Test passed. Count: 75", ABSENT)
            for index, actual, required in zip(extra, values, expected, strict=True):
                if actual != required:
                    return index
    return None
