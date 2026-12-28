"""Match recipe unlock actions to their generated recipe display IDs."""

from functools import cache
import re

from harness.joinkit import wire
from harness.joinkit.decoders import CLIENTBOUND
from harness.diff.parity_player_save import player_data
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


@cache
def display_entries():
    from harness.suite.recipe_book import display_entries as generated_entries

    return generated_entries()


def grant_packet(ids, *, replace=False):
    entries = display_entries()
    return (wire.encode_varint(CLIENTBOUND["play"].index("recipe_book_add")) + wire.encode_varint(len(ids))
            + b"".join(entries[i] for i in ids) + bytes([replace]))


def verify_displays(trace, steps, grants):
    expected = {index: grant_packet(displays()[recipe]) for recipe, index in grants.items()}
    first_grant = min(expected)
    join = next(i for i, step in enumerate(steps) if step["kind"] == "join")
    initial = [grant_packet(displays()[FIRST]), grant_packet([], replace=True)]
    received = set()
    for index, frame in step_frames(trace, steps, "s2c", {"recipe_book_add", "recipe_book_remove"},
                                    authenticated=True, verify_clientbound=True):
        if frame["name"] != "recipe_book_add":
            raise ValueError(f"unexpected recipe book change at step {index}")
        raw = bytes.fromhex(frame["hex"])
        if index < first_grant:
            if index != join or not initial or raw != initial.pop():
                raise ValueError(f"unexpected recipe display before grant at step {index}")
        elif index in received or raw != expected.get(index):
            raise ValueError(f"wrong recipe grant packet at step {index}")
        else:
            received.add(index)
    if initial or received != expected.keys():
        raise ValueError("missing recipe book updates")


def verify_saved_book(folder, profile, grants):
    book = player_data(folder, profile).get("recipeBook")
    if book is None or book.type != "compound":
        raise ValueError("missing saved recipe book")
    expected = {FIRST, *grants}
    for key in ("recipes", "toBeDisplayed"):
        values = book.value.get(key)
        if (values is None or values.type != "list" or values.element != "string"
                or len(values.value) != len(expected) or {item.value for item in values.value} != expected):
            raise ValueError(f"wrong saved recipe book {key}")
