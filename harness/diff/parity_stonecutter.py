"""Match a stonecutter button to the recipes sent for the input item."""

from collections import defaultdict
from functools import cache

from harness.joinkit import recipes, wire
from harness.suite import data_map, inventory, matrix, recipe_map, trace
from harness.suite.records import read_json


@cache
def choices():
    definitions = dict(data_map.definitions("recipe"))
    groups = defaultdict(list)
    for key, _ in recipe_map.recipe_displays():
        recipe = definitions[key]
        if recipe["type"] != "minecraft:stonecutting":
            continue
        source = recipe["ingredient"]
        result = recipe["result"]
        item = inventory.items()[result["id"]]["protocol_id"]
        groups[source].append((key, ("item_stack", (item, result.get("count", 1), ()))))
    return dict(groups)


def button(probe):
    (stack,), = probe["details"]["grid"]
    return [key for key, _ in choices()[stack["id"]]].index(probe["entry"])


def verify_choices(reader, source):
    entries = recipes.update_recipes(reader)["stonecutter"]
    reader.end("update_recipes")
    item = inventory.items()[source]["protocol_id"]
    if any(kind != "ids" for (kind, _), _ in entries):
        raise ValueError("unresolved stonecutter input")
    visible = [result for (_, ids), result in entries if item in ids]
    if visible != [result for _, result in choices()[source]]:
        raise ValueError("wrong stonecutter choices")


@cache
def button_packet_id():
    packets = read_json((matrix.CACHE / "datagen/26.4.1/generated/reports/packets.json").read_text())
    return packets["play"]["serverbound"]["minecraft:container_button_click"]["protocol_id"]


def verify_selection(path, steps, probe):
    (stack,), = probe["details"]["grid"]
    select, = [i for i, row in enumerate(steps) if row["kind"] == "send"]
    updates = list(trace.step_frames(path, steps, "s2c", {"update_recipes"}, authenticated=True, verify_clientbound=True))
    if len(updates) != 1 or updates[0][0] >= select:
        raise ValueError("missing stonecutter recipe list")
    _, reader = wire.split_id(bytes.fromhex(updates[0][1]["hex"]))
    verify_choices(reader, stack["id"])
    expected = b"".join(map(wire.encode_varint, (button_packet_id(), 1, button(probe))))
    clicks = [(i, bytes.fromhex(frame["hex"])) for i, frame in
              trace.step_frames(path, steps, "c2s", {"container_button_click"}, authenticated=True)]
    if clicks != [(select, expected)]:
        raise ValueError("wrong stonecutter selection")
