"""Recipe Book and advancement bodies for a new player."""

from .common import blood_bytes, check, header, int_array, MAX_BYTE_CONST, sort_key, str_array
from .nbt import hash_map_order
from .wire import varint, wire_string


# ---------------------------------------------------------------- recipes and advancements

PROPERTY_SET_SOURCES = {
    "minecraft:furnace_input": [("minecraft:smelting", "ingredient")],
    "minecraft:blast_furnace_input": [("minecraft:blasting", "ingredient")],
    "minecraft:smoker_input": [("minecraft:smoking", "ingredient")],
    "minecraft:campfire_input": [("minecraft:campfire_cooking", "ingredient")],
    "minecraft:smithing_template": [("minecraft:smithing_transform", "template"), ("minecraft:smithing_trim", "template")],
    "minecraft:smithing_base": [("minecraft:smithing_transform", "base"), ("minecraft:smithing_trim", "base")],
    "minecraft:smithing_addition": [("minecraft:smithing_transform", "addition"), ("minecraft:smithing_trim", "addition")],
    "minecraft:brewing_input": [("minecraft:brewing", "input")],
    "minecraft:brewing_reagent": [("minecraft:brewing", "reagent")],
}
SLOT_ITEM_STACK = 5
RECIPE_FLAG_NOTIFICATION, RECIPE_FLAG_HIGHLIGHT = 0x01, 0x02


def ingredient_items(m, ing):
    items = m.by_name["minecraft:item"]["ids"]
    tags = m.item_tags
    out = []
    for part in (ing if isinstance(ing, list) else [ing]):
        if isinstance(part, dict):
            part = part["item"]
        if part.startswith("#"):
            check(part[1:] in tags, "unknown item tag " + part)
            out.extend(tags[part[1:]])
        else:
            check(part in items, "unknown item " + part)
            out.append(items[part])
    return out


def wire_holder_set(m, ing):
    """An ingredient on the wire: 0 + tag, or count + 1 then item ids."""
    if isinstance(ing, str) and ing.startswith("#"):
        return varint(0) + wire_string(ing[1:])
    ids = ingredient_items(m, ing)
    return varint(len(ids) + 1) + b"".join(varint(i) for i in ids)


def wire_result_display(m, result):
    check(not result.get("components"), "result components are not supported yet")
    return (varint(SLOT_ITEM_STACK) + varint(m.by_name["minecraft:item"]["ids"][result["id"]])
            + varint(result.get("count", 1)) + varint(0) + varint(0))


def update_recipes_body(m):
    sets = {name: set() for name in PROPERTY_SET_SOURCES}
    for name, sources in PROPERTY_SET_SOURCES.items():
        for rtype, field in sources:
            for _, r in m.recipes:
                if r["type"] == rtype and field in r:
                    sets[name].update(ingredient_items(m, r[field]))
    out = bytearray(varint(len(sets)))
    for name in sorted(sets, key=sort_key):
        ids = sorted(sets[name])
        out += wire_string(name) + varint(len(ids)) + b"".join(varint(i) for i in ids)
    stone = [r for _, r in m.recipes if r["type"] == "minecraft:stonecutting"]
    out += varint(len(stone))
    for r in stone:
        out += wire_holder_set(m, r["ingredient"]) + wire_result_display(m, r["result"])
    return bytes(out), {k: sorted(v) for k, v in sets.items()}


def recipe_display_ids(m):
    """Recipe -> its display ids, from vanilla RecipeManager.unpackRecipeInfo (extract.sh)."""
    out = {}
    for x in m.x_recipes:
        out.setdefault(x["recipe"], []).append(x["display"])
    return out


def advancement_bodies(m):
    """Update Advancements and Recipe Book Add bodies for a new player on the first tick."""
    adv = m.advancements
    done = []
    for aid, a in sorted(adv.items(), key=lambda kv: sort_key(kv[0])):
        crit = a.get("criteria", {})
        req = a.get("requirements", [[k] for k in crit])
        if req and all(any(crit[c]["trigger"] == "minecraft:tick" for c in g) for g in req):
            done.append(aid)
    sent = []
    for aid in done:
        cur = aid
        while cur is not None and cur not in sent:
            sent.append(cur)
            cur = adv[cur].get("parent")
    body = bytearray(b"\x01" + varint(len(sent)))
    for aid in sent:
        a = adv[aid]
        check("display" not in a, "advancement displays are not supported yet: " + aid)
        crit = a.get("criteria", {})
        req = a.get("requirements", [[k] for k in crit])
        body += wire_string(aid)
        body += (b"\x01" + wire_string(a["parent"])) if a.get("parent") else b"\x00"
        body += b"\x00" + varint(len(req))
        for g in req:
            body += varint(len(g)) + b"".join(wire_string(c) for c in g)
        body += b"\x01" if a.get("sends_telemetry_event") else b"\x00"
        # Vanilla 26.4.1 writes 8 more zero bytes here for an advancement without a display.
        body += bytes(8)
    body += varint(0) + varint(len(sent))
    times = []
    for aid in sent:
        crit = adv[aid].get("criteria", {})
        body += wire_string(aid) + varint(len(crit))
        for name in hash_map_order(list(crit)):
            body += wire_string(name)
            if aid in done and crit[name]["trigger"] == "minecraft:tick":
                body += b"\x01"
                times.append(len(body))
                body += b"\x00" * 8
            else:
                body += b"\x00"
    body += b"\x01"
    recipes = [r for aid in done for r in adv[aid].get("rewards", {}).get("recipes", [])]
    display_ids = recipe_display_ids(m)
    entries = [(rid, d) for rid in recipes for d in display_ids.get(rid, [])]
    book = bytearray(varint(len(entries)))
    for rid, d in entries:
        r = dict(m.recipes)[rid]
        book += bytes.fromhex(m.x_recipes[d]["entry"])
        flags = RECIPE_FLAG_HIGHLIGHT | (RECIPE_FLAG_NOTIFICATION if r.get("show_notification", True) else 0)
        book.append(flags)
    book += b"\x00"
    return bytes(body), times, bytes(book)


def emit_recipes(m, src):
    recipes, _ = update_recipes_body(m)
    adv, times, book = advancement_bodies(m)
    out = [header(src), "namespace vanilla.recipe\n\n"]
    for name, blob in (("UPDATE_RECIPES", recipes), ("ADVANCEMENTS", adv), ("RECIPE_BOOK_ADD", book)):
        check(len(blob) <= MAX_BYTE_CONST, name + " too large")
        out.append("const %s: [u8; %d] = %s\n" % (name, len(blob), blood_bytes(blob)))
    out.append(int_array("ADVANCEMENT_TIME_AT", "u32", times))
    out.append("pub const RECIPE_COUNT: u32 = %d\n" % len(m.recipes))
    display_ids = recipe_display_ids(m)
    names = [rid for rid, _ in m.recipes]
    index = {rid: i for i, rid in enumerate(names)}
    out.append("pub const DISPLAY_COUNT: u32 = %d\n" % len(m.x_recipes))
    out.append(str_array("RECIPE_NAME", names, 3))
    rstart, rdisp = [0], []
    for rid in names:
        rdisp.extend(display_ids.get(rid, []))
        rstart.append(len(rdisp))
    out.append(int_array("RECIPE_DISPLAY_START", "u16", rstart))
    out.append(int_array("RECIPE_DISPLAY", "u16", rdisp))
    out.append(int_array("DISPLAY_RECIPE", "u16", [index[x["recipe"]] for x in m.x_recipes]))
    estart, blob = [0], bytearray()
    for x in m.x_recipes:
        blob += bytes.fromhex(x["entry"])
        estart.append(len(blob))
    check(len(blob) <= MAX_BYTE_CONST, "recipe display entries too large")
    out.append(int_array("ENTRY_START", "u32", estart, 16))
    out.append("const ENTRY: [u8; %d] = %s\n" % (len(blob), blood_bytes(blob)))
    return "".join(out)
