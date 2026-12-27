"""Decoders for the recipe packets of protocol 779 (update_recipes, recipe_book_add, recipe_book_remove,
recipe_book_settings). Item stacks with data components are not supported; such a packet raises
DecodeError, and the comparison then falls back to the raw bytes.
"""

from harness.joinkit.wire import DecodeError, Reader, Unsupported


def holder_set(r: Reader):
    count = r.count(1 << 16) - 1
    if count == -1:
        return ("tag", r.identifier())
    return ("ids", [r.varint() for _ in range(count)])


def item_template(r: Reader) -> tuple:
    item, count = r.varint(), r.varint()
    added, removed = r.count(256), r.count(256)
    if added:
        raise Unsupported("item stack with data components (not supported by the harness)")
    return item, count, tuple(r.varint() for _ in range(removed))


def slot_display(r: Reader, depth: int = 0):
    if depth > 16:
        raise DecodeError("slot display is nested too deep")
    kind = r.varint()
    if kind == 0:
        return ("empty",)
    if kind == 1:
        return ("any_fuel",)
    if kind == 2:
        return ("with_any_potion", slot_display(r, depth + 1))
    if kind == 3:
        return ("only_with_component", slot_display(r, depth + 1), r.varint())
    if kind == 4:
        return ("item", r.varint())
    if kind == 5:
        return ("item_stack", item_template(r))
    if kind == 6:
        return ("tag", holder_set(r))
    if kind == 7:
        return ("dyed", slot_display(r, depth + 1), slot_display(r, depth + 1))
    if kind == 8:
        base, material = slot_display(r, depth + 1), slot_display(r, depth + 1)
        pattern = r.varint()
        if pattern == 0:
            raise Unsupported("inline trim pattern (not supported by the harness)")
        return ("smithing_trim", base, material, pattern - 1)
    if kind == 9:
        return ("with_remainder", slot_display(r, depth + 1), slot_display(r, depth + 1))
    if kind == 10:
        return ("composite", tuple(slot_display(r, depth + 1) for _ in range(r.count(4096))))
    raise DecodeError(f"bad slot display type {kind}")


def recipe_display(r: Reader):
    kind = r.varint()
    if kind == 0:
        return ("crafting_shapeless", tuple(slot_display(r) for _ in range(r.count(4096))), slot_display(r), slot_display(r))
    if kind == 1:
        width, height = r.varint(), r.varint()
        ingredients = tuple(slot_display(r) for _ in range(r.count(4096)))
        if len(ingredients) != width * height:
            raise DecodeError(f"shaped recipe {width}x{height} has {len(ingredients)} ingredients")
        return ("crafting_shaped", width, height, ingredients, slot_display(r), slot_display(r))
    if kind == 2:
        return ("furnace", slot_display(r), slot_display(r), slot_display(r), slot_display(r), r.varint(), r.float())
    if kind == 3:
        return ("stonecutter", slot_display(r), slot_display(r), slot_display(r))
    if kind == 4:
        return ("smithing", slot_display(r), slot_display(r), slot_display(r), slot_display(r), slot_display(r))
    raise DecodeError(f"bad recipe display type {kind}")


def update_recipes(r: Reader, w=None) -> dict:
    property_sets = {}
    for _ in range(r.count(1024)):
        key = r.identifier()
        property_sets[key] = [r.varint() for _ in range(r.count(1 << 16))]
    stonecutter = [(holder_set(r), slot_display(r)) for _ in range(r.count(1 << 16))]
    return {"property_sets": property_sets, "stonecutter": stonecutter}


def recipe_book_add(r: Reader, w=None) -> dict:
    entries = []
    for _ in range(r.count(1 << 16)):
        display_id = r.varint()
        display = recipe_display(r)
        group = r.varint() - 1
        category = r.varint()
        requirements = r.optional(lambda: tuple(holder_set(r) for _ in range(r.count(4096))))
        flags = r.byte()
        entries.append({"id": display_id, "display": display, "group": group, "category": category,
                        "requirements": requirements, "flags": flags})
    return {"entries": entries, "replace": r.bool()}


def recipe_book_remove(r: Reader, w=None) -> list:
    return [r.varint() for _ in range(r.count(1 << 16))]


def recipe_book_settings(r: Reader, w=None) -> list:
    return [(r.bool(), r.bool()) for _ in range(4)]
