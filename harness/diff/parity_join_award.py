"""Verify the crafting table recipe and advancement awarded when Probe joins."""

from harness.diff import parity_recipe_unlocks as unlocks
from harness.joinkit import extra, recipes, wire
from harness.suite import inventory
from harness.suite.trace import step_frames

NAME = "minecraft:recipes/decorations/crafting_table"
CRITERION = "unlock_right_away"
ROOT = "minecraft:recipes/root"


def crafting_table():
    display, = unlocks.displays()[unlocks.FIRST]
    item = inventory.items()[unlocks.FIRST]["protocol_id"]
    planks = ("tag", "minecraft:planks")
    recipe = ("crafting_shaped", 2, 2, (("tag", planks),) * 4, ("item_stack", (item, 1, ())), ("item", item))
    return {"id": display, "display": recipe, "group": -1, "category": 3,
            "requirements": (planks,) * 4, "flags": 2}


def _decode(frame, decoder):
    _, reader = wire.split_id(bytes.fromhex(frame["hex"]))
    packet = decoder(reader)
    reader.end(frame["name"])
    return packet


def verify_packets(trace, steps, joined):
    names = {"recipe_book_add", "recipe_book_remove", "recipe_book_settings", "update_advancements"}
    frames = iter(step_frames(trace, steps, "s2c", names, authenticated=True, verify_clientbound=True))
    try:
        index, frame = next(frames)
        if (index != joined or frame["name"] != "recipe_book_settings"
                or _decode(frame, recipes.recipe_book_settings) != [(False, False)] * 4):
            raise ValueError("unexpected initial recipe book settings")
        for replace, expected in ((True, []), (False, [crafting_table()])):
            index, frame = next(frames)
            if index != joined or frame["name"] != "recipe_book_add":
                raise ValueError("missing recipe book update at join")
            book = _decode(frame, recipes.recipe_book_add)
            if book["replace"] != replace or book["entries"] != expected:
                raise ValueError("wrong recipe book contents at join")
        index, frame = next(frames)
        if index != joined or frame["name"] != "update_advancements":
            raise ValueError("missing advancement update at join")
        packet = _decode(frame, extra.update_advancements)
        progress = packet["progress"].get(NAME, {})
        millis = progress.get(CRITERION)
        common = {"display": None, "telemetry": False, "x": 0.0, "y": 0.0}
        definitions = [common | {"id": NAME, "parent": ROOT, "requirements": [["has_the_recipe", CRITERION]]},
                       common | {"id": ROOT, "parent": None, "requirements": [["impossible"]]}]
        if (not packet["reset"] or not packet["show"] or packet["removed"] or millis is None
                or packet["added"] != definitions or packet["progress"].get(ROOT) != {"impossible": None}
                or progress != {CRITERION: millis, "has_the_recipe": None}):
            raise ValueError("invalid crafting table award at join")
        for index, frame in frames:
            if frame["name"] != "update_advancements":
                raise ValueError(f"unexpected recipe book change at step {index}")
            packet = _decode(frame, extra.update_advancements)
            if (packet["reset"] or packet["removed"] or packet["progress"].get(NAME, progress) != progress
                    or packet["progress"].get(ROOT, {"impossible": None}) != {"impossible": None}
                    or any(entry["id"] in (NAME, ROOT) for entry in packet["added"])):
                raise ValueError(f"crafting table advancement changed at step {index}")
        return millis
    except (StopIteration, wire.DecodeError) as error:
        raise ValueError("incomplete or invalid join award packets") from error
