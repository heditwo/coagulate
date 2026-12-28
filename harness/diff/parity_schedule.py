"""Plan fresh-world parity batches across the generated map."""

from collections import defaultdict
from itertools import zip_longest
from random import Random

from harness.diff import parity_advancements, parity_recipe_unlocks


def partition(group, probe):
    variant = probe["variant"]
    if group == "advancements":
        trigger = probe["entry"]
        if trigger == "minecraft:inventory_changed":
            return "inventory", parity_advancements.required_items(probe)
        if trigger == parity_recipe_unlocks.TRIGGER:
            if probe["details"]["criterion"]["conditions"]["recipes"] != parity_recipe_unlocks.FIRST:
                return "recipe_unlock", ()
        if variant == "impossible":
            return variant, ()
        if hasattr(parity_advancements, "join_criterion") and parity_advancements.join_criterion(probe):
            return "join_unlock", ()
        return None
    if group in ("blocks", "entities", "block_entities", "items", "gametests"):
        return variant, ()
    return None


def block_batches(rows, variant):
    limit = 96 if variant == "debug" else 8
    # Keep nearby chunk tickets together. Leave at least one unused pad between active changes.
    def region(row):
        x, _, z = row["pos"]
        return x >> 8, z >> 8, x >> 6, z >> 6, x, z

    batch = []
    for row in sorted(rows, key=region):
        x, _, z = row["pos"]
        adjacent = variant != "debug" and any(
            max(abs(x - other["pos"][0]), abs(z - other["pos"][2])) < 32 for other in batch)
        if len(batch) == limit or adjacent:
            yield batch
            batch = []
        batch.append(row)
    if batch:
        yield batch


def queues(plan, seed=0):
    by_input = defaultdict(list)
    for row in plan:
        group = row["group"]
        key = partition(group, row)
        if key is None:
            continue
        variant, inputs = key
        probe = row.copy()
        del probe["group"]
        by_input[group, variant, inputs].append(probe)
    result = defaultdict(list)
    random = Random(seed)
    for (group, variant, _), rows in by_input.items():
        if group == "blocks" and variant != "random_tick":
            parts = list(block_batches(rows, variant))
            random.shuffle(parts)
            result[f"{group}/{variant}"].extend(parts)
            continue
        size = 256
        if group in ("items", "gametests") or variant == "random_tick":
            size = 1
        elif variant == "recipe_unlock":
            size = 16
        elif variant == "summon":
            size = 32
        for start in range(0, len(rows), size):
            result[f"{group}/{variant}"].append(rows[start:start + size])
    return result


def schedule(batches):
    keys = sorted(batches)
    for wave in zip_longest(*(enumerate(batches[key]) for key in keys)):
        for key, part in zip(keys, wave, strict=True):
            if part is not None:
                index, rows = part
                yield key, index, rows
