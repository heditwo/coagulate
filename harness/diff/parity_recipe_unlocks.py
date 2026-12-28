"""Match recipe unlock actions to their generated recipe display IDs."""

from functools import cache
import re

from harness.joinkit import recipes, wire
from harness.suite.recipe_map import recipe_displays
from harness.suite.trace import step_frames

TRIGGER = "minecraft:recipe_unlocked"
FIRST = "minecraft:crafting_table"


@cache
def displays():
    return dict(recipe_displays())


def recipe_id(probe):
    details = probe["details"]
    criterion = details["criterion"]
    conditions = criterion["conditions"]
    recipe = conditions.get("recipes")
    if (probe["entry"] != TRIGGER or probe["variant"] != "criterion"
            or details["award"] is not True or details["ticks"] != [0, 1]
            or criterion["criterion"] != "has_the_recipe" or set(conditions) != {"recipes"}
            or not isinstance(recipe, str) or not re.fullmatch(r"minecraft:[a-z0-9_]+", recipe)
            or not displays().get(recipe)):
        raise ValueError("invalid recipe criterion")
    if recipe == FIRST:
        raise ValueError("crafting table is already unlocked at join")
    return recipe


def grant_steps(probes):
    names = [recipe_id(probe) for probe in probes]
    if len(set(names)) != len(names):
        raise ValueError("duplicate recipe grant")
    return [{"rcon": f"recipe give Probe {recipe}", "expect": f"Unlocked {len(displays()[recipe])} recipe(s) for Probe"}
            for recipe in names]


def verify_displays(trace, steps, grants):
    expected = {index: displays()[recipe] for recipe, index in grants.items()}
    first_grant = min(expected)
    targets = {display for ids in expected.values() for display in ids}
    received = {}
    for index, frame in step_frames(trace, steps, "s2c", {"recipe_book_add", "recipe_book_remove"},
                                    authenticated=True, verify_clientbound=True):
        early = index < first_grant
        if early and frame["name"] == "recipe_book_remove":
            continue
        if not early and (frame["name"] != "recipe_book_add" or index not in expected or index in received):
            raise ValueError(f"unexpected recipe book change at step {index}")
        _, reader = wire.split_id(bytes.fromhex(frame["hex"]))
        packet = recipes.recipe_book_add(reader)
        reader.end("recipe_book_add")
        ids = [entry["id"] for entry in packet["entries"]]
        if early:
            if targets.intersection(ids):
                raise ValueError(f"recipe display before grant at step {index}")
            continue
        if packet["replace"]:
            raise ValueError(f"recipe book replaced at step {index}")
        received[index] = ids
    if received != expected:
        raise ValueError("recipe displays do not match the grants")
