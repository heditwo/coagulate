"""Plan fresh-world parity batches across the generated map."""

from collections import defaultdict
from itertools import zip_longest
from random import Random

from harness.diff import parity_advancements, parity_map, parity_recipe_unlocks
from harness.suite.block_pads import CAPACITY
from harness.suite.parity_map import TIMED_BLOCK_VARIANTS
from harness.suite.records import same_input


def partition(group, probe):
    variant = probe["variant"]
    if group == "recipes" and variant in getattr(parity_map, "RECIPE_VARIANTS", ()):
        if variant in ("crafting_table", "stonecutter"):
            from harness.diff import parity_crafting
            return (variant, ()) if parity_crafting.supported(probe) else None
        return variant, ()
    if group == "loot" and variant in getattr(parity_map, "LOOT_VARIANTS", ()):
        from harness.diff import parity_loot, parity_shearing
        return (variant, ()) if parity_loot.supported(probe) or parity_shearing.supported(probe) else None
    if group == "dimensions" and variant in (*getattr(parity_map, "DIMENSION_VARIANTS", ()), "reload"):
        from harness.diff import parity_dimensions
        return (variant, ()) if parity_dimensions.supported(probe) else None
    if group == "commands" and variant in getattr(parity_map, "COMMAND_VARIANTS", ()):
        from harness.diff import parity_commands
        return (variant, ()) if parity_commands.supported(probe) else None
    if group == "portals" and variant == getattr(parity_map, "PORTAL_VARIANT", None):
        return variant, ()
    if group == "packs" and variant in getattr(parity_map, "PACK_VARIANTS", ()):
        from harness.diff.parity_packs import PROFILES
        return (variant, ()) if probe["entry"] in PROFILES else None
    if group == "advancements":
        trigger = probe["entry"]
        if hasattr(parity_advancements, "parity_adventure") and parity_advancements.parity_adventure.supported(probe):
            return "adventure", (probe["id"],)
        if hasattr(parity_advancements, "food_item") and parity_advancements.food_item(probe):
            return "consume", (probe["id"],)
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


def runnable(row):
    try:
        return partition(row["group"], row) is not None
    except (ValueError, KeyError, TypeError, AttributeError):
        if row["group"] != "advancements":
            raise
        return False


def spaced_batches(rows, limit):
    pending = {(row["pos"][0], row["pos"][2]): row for row in rows}
    if len(pending) != len(rows):
        raise ValueError("duplicate block pad")
    # A teleport covers 32 blocks. Closer pads cannot share a world.
    offsets = [(x, z) for x in range(-32, 33, 16) for z in range(-32, 33, 16) if max(abs(x), abs(z)) == 32]

    def available(x, z):
        return (x, z) in pending and all(max(abs(x - a), abs(z - b)) >= 32 for a, b in batch)

    while pending:
        batch = []
        for x, z in pending:
            if not available(x, z):
                continue
            batch.append((x, z))
            for dx, dz in offsets:
                if len(batch) == limit:
                    break
                if available(x + dx, z + dz):
                    batch.append((x + dx, z + dz))
            if len(batch) == limit:
                break
        yield [pending.pop(pos) for pos in batch]


def block_batches(rows, variant):
    limit = 96 if variant == "debug" else 8
    # Keep nearby chunk tickets together. Leave at least one unused pad between active changes.
    def region(row):
        x, _, z = row["pos"]
        return x >> 8, z >> 8, x >> 6, z >> 6, x, z

    ordered = sorted(rows, key=region)
    if variant == "debug":
        for start in range(0, len(ordered), limit):
            yield ordered[start:start + limit]
        return
    shared = []
    for row in ordered:
        # These blocks disappear on the unsupported placement pads and can leave ticks or drops.
        if variant == "placement" and row["entry"] in ("minecraft:fire", "minecraft:redstone_wire"):
            yield [row]
            continue
        shared.append(row)
    yield from spaced_batches(shared, limit)


def compact_batches(rows, variant):
    batch = []
    for row in rows:
        # In bb6c333b batch 0008 both lanes rejected the cleanup step for this input.
        if variant == "update" and row["details"]["state"] == "minecraft:piston[extended=true,facing=east]":
            yield [row]
            continue
        batch.append(row)
        if len(batch) == CAPACITY:
            yield batch
            batch = []
    if batch:
        yield batch


def queues(plan, seed=0, *, unsupported=None, compact=False):
    by_input = defaultdict(list)
    for row in plan:
        group = row["group"]
        try:
            key = partition(group, row)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            if group != "advancements":
                raise
            if unsupported is not None:
                unsupported[row["id"]] = f"{type(error).__name__}: {error}"
            continue
        if key is None:
            if unsupported is not None:
                unsupported[row["id"]] = f"no runner for {group}/{row['variant']}"
            continue
        variant, inputs = key
        probe = row.copy()
        del probe["group"]
        by_input[group, variant, inputs].append(probe)
    result = defaultdict(list)
    for (group, variant, _), rows in by_input.items():
        if compact and group == "blocks" and variant in TIMED_BLOCK_VARIANTS:
            result[f"{group}/{variant}"].extend(compact_batches(rows, variant))
            continue
        if group == "blocks" and variant != "random_tick":
            parts = list(block_batches(rows, variant))
            Random(f"{seed}:{group}/{variant}").shuffle(parts)
            result[f"{group}/{variant}"].extend(parts)
            continue
        size = 256
        if (group in ("items", "gametests", "portals", "packs", "commands", "dimensions", "loot")
                or variant in ("random_tick", "crafting_table", "stonecutter")):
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
    waves = zip_longest(*(enumerate(batches[key]) for key in keys))
    # Give every queue one attempt before prioritizing larger batches under the deadline.
    remaining = []
    for number, wave in enumerate(waves):
        for key, part in zip(keys, wave, strict=True):
            if part is None:
                continue
            index, rows = part
            if number == 0:
                yield key, index, rows
            else:
                remaining.append((key, index, rows))
    yield from sorted(remaining, key=lambda part: -len(part[2]))


def checked_schedule(selected, batches, unsupported):
    remaining = {row["id"]: row for row in selected}
    if len(remaining) != len(selected) or unsupported.keys() - remaining.keys():
        raise ValueError("Invalid selection or unsupported IDs")
    for key in unsupported:
        del remaining[key]
    ordered = list(schedule(batches))
    for queue, index, rows in ordered:
        if not rows:
            raise ValueError(f"Empty batch: {queue} {index}")
        group = queue.split("/", 1)[0]
        for row in rows:
            original = remaining.pop(row["id"], None)
            if original is None or "group" in row or not same_input({"group": group, **row}, original):
                raise ValueError(f"Repeated or changed scheduled probe: {row['id']}")
    if remaining:
        raise ValueError(f"Unscheduled probe: {next(iter(remaining))}")
    return ordered
