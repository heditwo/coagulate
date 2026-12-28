"""Entity, sound set and other tables from the extractor output."""

from .common import (blood_bytes, check, const_name, fit_type, float_array, header, int_array, MAX_BYTE_CONST, NONE16,
                     sort_key, str_array)
from .wire import read_varint_at


def emit_entity_details(m, src):
    d = m.x_entity_details
    types = d["types"]
    out = [header(src), "namespace vanilla.entity\n\n"]
    classes = sorted({t["class"] for t in types} | {a["owner"] for t in types for a in t["data"]}, key=sort_key)
    out.append(str_array("CLASS", classes, 4))
    out.append(int_array("TYPE_CLASS", "u16", [classes.index(t["class"]) for t in types], 24))
    names = sorted({n for t in types for n in t["class_chain"] + t["interfaces"]}, key=sort_key)
    chain_start, chain, iface_start, ifaces = [0], [], [0], []
    for t in types:
        check(t["class_chain"][0] == t["class"] and t["class_chain"][-1] == "Entity", "class chain of " + t["name"])
        chain.extend(names.index(n) for n in t["class_chain"])
        chain_start.append(len(chain))
        ifaces.extend(names.index(n) for n in t["interfaces"])
        iface_start.append(len(ifaces))
    out.append(str_array("TYPE_NAME", names, 4))
    out.append(int_array("CLASS_CHAIN_START", "u16", chain_start, 16))
    out.append(int_array("CLASS_CHAIN", "u16", chain))
    out.append(int_array("INTERFACE_START", "u16", iface_start, 16))
    out.append(int_array("INTERFACE", "u16", ifaces))
    starts, fields, owners, sers = [0], [], [], []
    for t in types:
        data = sorted(t["data"], key=lambda a: a["id"])
        check([a["id"] for a in data] == list(range(len(data))), "entity data ids not dense for " + t["name"])
        for a in data:
            fields.append(a["field"])
            owners.append(classes.index(a["owner"]))
            sers.append(a["serializer"])
        starts.append(len(fields))
    out.append(int_array("DATA_START", "u32", starts, 16))
    out.append(str_array("DATA_FIELD", fields, 3))
    out.append(int_array("DATA_OWNER", "u16", owners))
    out.append(int_array("DATA_SERIALIZER", "u8", sers, 40))
    dstart, blob, rnd = [0], bytearray(), []
    for t in types:
        data = sorted(t["data"], key=lambda a: a["id"])
        check("-1" not in t["defaults"], "no entity data defaults for " + t["name"])
        for a in data:
            dv = t["defaults"][str(a["id"])]
            check(dv["wire"] is not None, "no wire value for %s %d" % (t["name"], a["id"]))
            raw = bytes.fromhex(dv["wire"])
            check(raw[0] == a["id"], "entity data default has a wrong id")
            ser, pos = read_varint_at(raw, 1)
            check(ser == a["serializer"], "entity data default has a wrong serializer")
            blob += raw[pos:]
            dstart.append(len(blob))
            rnd.append(1 if dv["random"] else 0)
    check(len(blob) <= MAX_BYTE_CONST, "entity data defaults too large")
    out.append(int_array("DEFAULT_START", "u32", dstart, 16))
    out.append("const DEFAULT_VALUE: [u8; %d] = %s\n" % (len(blob), blood_bytes(blob)))
    out.append(int_array("DEFAULT_RANDOM", "u8", rnd, 40))
    out.append(str_array("SERIALIZER_NAME", d["serializers"], 4))
    attr_ids = m.by_name["minecraft:attribute"]["ids"]
    astart, aid, abase = [0], [], []
    for t in types:
        for name, base in t.get("attributes", []):
            aid.append(attr_ids[name])
            abase.append(base)
        astart.append(len(aid))
    out.append(int_array("ATTR_START", "u32", astart, 16))
    out.append(int_array("ATTR_ID", "u8", aid, 40))
    out.append(float_array("ATTR_BASE", "f64", abase, 6))
    out.append(int_array("HAS_ATTRIBUTES", "u8", [1 if "attributes" in t else 0 for t in types], 40))
    places = sorted({t["spawn_placement"] for t in types}, key=sort_key)
    heights = sorted({t["spawn_heightmap"] for t in types}, key=sort_key)
    out.append(str_array("PLACEMENT_NAME", places, 4))
    out.append(str_array("HEIGHTMAP_NAME", heights, 4))
    out.append(int_array("SPAWN_PLACEMENT", "u8", [places.index(t["spawn_placement"]) for t in types], 40))
    out.append(int_array("SPAWN_HEIGHTMAP", "u8", [heights.index(t["spawn_heightmap"]) for t in types], 40))
    out.append("\nnamespace vanilla.entity.serializer\n\n// Entity data serializer ids (the type id of a Set Entity Data value), for match arms.\n\n")
    seen = set()
    for i, name in enumerate(d["serializers"]):
        c = const_name(name)
        check(c not in seen, "serializer name clash: " + name)
        seen.add(c)
        out.append("pub const %s: u32 = %d\n" % (c, i))
    return "".join(out)


def emit_sound_sets(m, src):
    sets = m.x_sound_sets
    check([x["name"] for x in sets] == m.by_name["minecraft:block_sound_set"]["entries"], "sound set order differs")
    events = m.by_name["minecraft:sound_event"]["ids"]
    kinds, values, directs, ranges = [], [], [], []
    for x in sets:
        for k in ("break", "step", "place", "hit", "fall"):
            v = x[k]
            if v is None:
                kinds.append(0)
                values.append(0)
            elif "key" in v:
                check(v["key"] in events, "unknown sound event " + v["key"])
                kinds.append(1)
                values.append(events[v["key"]])
            else:
                kinds.append(2)
                values.append(len(directs))
                directs.append(v["direct"])
                ranges.append(v["range"])
    out = [header(src), "namespace vanilla.block\n\n"]
    out.append(float_array("SOUND_SET_VOLUME", "f32", [x["volume"] for x in sets]))
    out.append(float_array("SOUND_SET_PITCH", "f32", [x["pitch"] for x in sets]))
    out.append(int_array("SOUND_KIND", "u8", kinds, 40))
    out.append(int_array("SOUND_VALUE", "u32", values, 20))
    out.append(str_array("SOUND_DIRECT", directs, 3))
    out.append(float_array("SOUND_DIRECT_RANGE", "f32", [r if r is not None else -1.0 for r in ranges]))
    return "".join(out)


# The order of vanilla.memory.SavedCodec (templates/extracted.blood).
MEMORY_CODECS = ["unit", "bool", "int", "long", "uuid", "block_pos", "global_pos", "global_pos_list", "global_pos_set"]


def emit_extracted_misc(m, src):
    out = [header(src), "namespace vanilla.item\n\n"]
    items = m.by_name["minecraft:item"]["ids"]
    blocks = m.by_name["minecraft:block"]["ids"]
    classes = sorted({x["class"] for x in m.x_items}, key=sort_key)
    out.append(int_array("ITEM_BLOCK", "u16", [blocks[x["block"]] if "block" in x else NONE16 for x in m.x_items]))
    out.append(int_array("ITEM_CLASS", "u8", [classes.index(x["class"]) for x in m.x_items], 40))
    out.append(str_array("CLASS_NAME", classes, 4))
    out.append(int_array("REMAINDER", "u16", [items[x["crafting_remainder"]] if "crafting_remainder" in x else NONE16 for x in m.x_items]))
    out.append(int_array("REMAINDER_COUNT", "u8", [x.get("crafting_remainder_count", 0) for x in m.x_items], 40))
    comp_ids = m.by_name["minecraft:data_component_type"]["ids"]
    snbt_start, snbt_type, snbt_value, snbt_text, snbt_index = [0], [], [], [], {}
    for x in m.x_items:
        for k, v in sorted(x["component_snbt"]):
            if v not in snbt_index:
                snbt_index[v] = len(snbt_text)
                snbt_text.append(v)
            snbt_type.append(comp_ids[k])
            snbt_value.append(snbt_index[v])
        snbt_start.append(len(snbt_type))
    out.append(int_array("SNBT_START", "u32", snbt_start, 16))
    out.append(int_array("SNBT_TYPE", "u16", snbt_type))
    out.append(int_array("SNBT_VALUE", fit_type(snbt_value), snbt_value))
    out.append(str_array("SNBT_TEXT", snbt_text, 1))
    e = m.x_entities
    summoned = {x["name"]: x for x in m.x_entity_nbt["entities"]}
    prefix = " has the following entity data: "
    summon_text, vary_start, vary = [], [0], []
    for x in e:
        cap = summoned.get(x["name"])
        summon_text.append(cap["text"][cap["text"].index(prefix) + len(prefix):] if cap else "")
        vary.extend(cap["varying"] if cap else [])
        vary_start.append(len(vary))
    check(len(summoned) == sum(1 for x in e if x["can_summon"]) and all(summoned.get(x["name"]) for x in e if x["can_summon"]),
          "entity_nbt.json does not cover exactly the summonable entity types")
    cats = sorted({x["category"] for x in e}, key=sort_key)
    out.append("\nnamespace vanilla.entity\n\n")
    out.append(float_array("WIDTH", "f32", [x["width"] for x in e]))
    out.append(float_array("HEIGHT", "f32", [x["height"] for x in e]))
    out.append(float_array("EYE_HEIGHT", "f32", [x["eye_height"] for x in e]))
    out.append(int_array("TRACKING_RANGE", "u8", [x["tracking_range"] for x in e], 40))
    out.append(float_array("SPAWN_DIMENSIONS_SCALE", "f32", [x["spawn_dimensions_scale"] for x in e]))
    kinds = ["passenger", "vehicle", "name_tag", "warden_chest"]
    astart, apoints = [0], []
    for x in e:
        check(sorted(x["attachments"]) == sorted(kinds), "unknown attachment kinds for " + x["name"])
        for k in kinds:
            pts = x["attachments"][k]
            apoints.append(len(pts))
            for pt in pts:
                pass
        astart.append(len(apoints))
    counts, coords = [], []
    for x in e:
        for k in kinds:
            pts = x["attachments"][k]
            counts.append(len(pts))
            for pt in pts:
                coords.extend(pt)
    cstart = [0]
    for c in counts:
        cstart.append(cstart[-1] + c)
    out.append(int_array("ATTACH_START", "u32", cstart, 16))
    out.append(float_array("ATTACH_POINT", "f64", coords, 6))
    out.append(int_array("UPDATE_INTERVAL", "u32", [x["update_interval"] for x in e], 40))
    out.append(int_array("CATEGORY", "u8", [cats.index(x["category"]) for x in e], 40))
    out.append(str_array("CATEGORY_NAME", cats, 4))
    eflags = ["fixed", "fire_immune", "can_summon", "can_serialize", "can_spawn_far_from_player", "allowed_in_peaceful",
              "track_deltas", "has_update_interval"]
    out.append(int_array("FLAGS", "u8", [sum(1 << i for i, f in enumerate(eflags) if x[f]) for x in e], 40))
    out.append(str_array("LOOT_TABLE", [x["loot_table"] or "" for x in e], 3))
    out.append(str_array("SUMMON_NBT", summon_text, 1))
    out.append(int_array("SUMMON_VARYING_START", "u32", vary_start, 16))
    out.append(str_array("SUMMON_VARYING", vary, 3))
    a = m.x_attributes
    out.append("\nnamespace vanilla.attribute\n\n")
    out.append(float_array("DEFAULT", "f64", [x["default"] for x in a], 6))
    out.append(float_array("MIN", "f64", [x.get("min", 0.0) for x in a], 6))
    out.append(float_array("MAX", "f64", [x.get("max", 0.0) for x in a], 6))
    out.append(int_array("RANGED", "u8", [1 if "min" in x else 0 for x in a], 40))
    out.append(int_array("SYNCABLE", "u8", [1 if x["syncable"] else 0 for x in a], 40))
    sentiments = ["positive", "neutral", "negative"]
    out.append(int_array("SENTIMENT", "u8", [sentiments.index(x["sentiment"]) for x in a], 40))
    effect_ids = m.by_name["minecraft:mob_effect"]["ids"]
    pstart, peff, pdur, pamp, pflags = [0], [], [], [], []
    for p in m.x_potions:
        for e in p["effects"]:
            peff.append(effect_ids[e["effect"]])
            pdur.append(e["duration"])
            pamp.append(e["amplifier"])
            pflags.append((1 if e["ambient"] else 0) | (2 if e["visible"] else 0) | (4 if e["show_icon"] else 0))
        pstart.append(len(peff))
    out.append("\nnamespace vanilla.potion\n\n")
    out.append(str_array("BASE_NAME", [p["base_name"] for p in m.x_potions], 4))
    out.append(int_array("EFFECT_START", "u16", pstart, 24))
    out.append(int_array("EFFECT", "u16", peff, 24))
    out.append(int_array("DURATION", "i32", pdur, 16))
    out.append(int_array("AMPLIFIER", "i32", pamp, 24))
    out.append(int_array("FLAGS", "u8", pflags, 40))
    ef = m.x_effects
    out.append("\nnamespace vanilla.effect\n\n")
    ecats = sorted({x["category"] for x in ef}, key=sort_key)
    out.append(int_array("CATEGORY", "u8", [ecats.index(x["category"]) for x in ef], 40))
    out.append(str_array("CATEGORY_NAME", ecats, 4))
    out.append(int_array("COLOR", "u32", [x["color"] & 0xFFFFFFFF for x in ef], 12))
    out.append(int_array("BENEFICIAL", "u8", [1 if x["beneficial"] else 0 for x in ef], 40))
    out.append(int_array("INSTANTANEOUS", "u8", [1 if x["instantaneous"] else 0 for x in ef], 40))
    eclasses = sorted({x["class"] for x in ef}, key=sort_key)
    out.append(str_array("EFFECT_CLASS_NAME", eclasses, 4))
    out.append(int_array("EFFECT_CLASS", "u8", [eclasses.index(x["class"]) for x in ef], 40))
    attr_ids = m.by_name["minecraft:attribute"]["ids"]
    mstart, mattr, mid, mamount, mop = [0], [], [], [], []
    ops = ["add_value", "add_multiplied_base", "add_multiplied_total"]
    for x in ef:
        base = [mm for mm in x["modifiers"] if mm["amplifier"] == 0]
        nxt = [mm for mm in x["modifiers"] if mm["amplifier"] == 1]
        for a, b2 in zip(base, nxt):
            check(a["attribute"] == b2["attribute"] and b2["amount"] == a["amount"] * 2,
                  "effect modifier is not amount * (amplifier + 1): " + x["name"])
            mattr.append(attr_ids[a["attribute"]])
            mid.append(a["id"])
            mamount.append(a["amount"])
            mop.append(ops.index(a["operation"]))
        mstart.append(len(mattr))
    out.append(int_array("MOD_START", "u32", mstart, 16))
    out.append(int_array("MOD_ATTRIBUTE", "u8", mattr, 40))
    out.append(str_array("MOD_ID", mid, 3))
    out.append(float_array("MOD_AMOUNT", "f64", mamount, 6))
    out.append(int_array("MOD_OPERATION", "u8", mop, 40))
    comps = m.x_cp["components"]
    out.append("\nnamespace vanilla.component\n\n")
    out.append(int_array("FLAGS", "u8", [(1 if x["transient"] else 0) | (2 if x["ignore_swap_animation"] else 0)
                                         | (4 if x["nbt_fallback"] else 0) for x in comps], 40))
    parts = m.x_cp["particles"]
    opts = sorted({x["options"] for x in parts if x["options"]}, key=sort_key)
    out.append("\nnamespace vanilla.particle\n\n")
    out.append(str_array("OPTIONS_NAME", opts, 4))
    out.append(int_array("OPTIONS", "u8", [opts.index(x["options"]) + 1 if x["options"] else 0 for x in parts], 40))
    out.append(int_array("OVERRIDE_LIMITER", "u8", [1 if x["override_limiter"] else 0 for x in parts], 40))
    gr = m.x_game_rules
    out.append("\nnamespace vanilla.game_rule\n\n")
    kinds = sorted({x["type"] for x in gr}, key=sort_key)
    cats = sorted({x["category"].split("id=")[-1].rstrip("]") for x in gr}, key=sort_key)
    out.append(str_array("DEFAULT", [x["default"] for x in gr], 6))
    out.append(int_array("KIND", "u8", [kinds.index(x["type"]) for x in gr], 40))
    out.append(str_array("KIND_NAME", kinds, 4))
    out.append(int_array("CATEGORY", "u8", [cats.index(x["category"].split("id=")[-1].rstrip("]")) for x in gr], 40))
    out.append(str_array("CATEGORY_NAME", cats, 4))
    out.append(int_array("ENABLED", "u8", [1 if x["vanilla_enabled"] else 0 for x in gr], 40))
    out.append(int_array("HAS_MIN", "u8", [1 if "min" in x else 0 for x in gr], 40))
    out.append(int_array("MIN", "i32", [x.get("min", 0) for x in gr], 20))
    out.append(int_array("HAS_MAX", "u8", [1 if "max" in x else 0 for x in gr], 40))
    out.append(int_array("MAX", "i32", [x.get("max", 0) for x in gr], 20))
    en = m.x_enums
    check(en["path_computation_types"] == ["LAND", "WATER", "AIR"], "PathComputationType changed: update vanilla.block.is_pathfindable")
    mc = en["mob_categories"]
    out.append("\nnamespace vanilla.entity\n\n")
    out.append(str_array("MOB_CATEGORY_NAME", [x["name"] for x in mc], 4))
    out.append(int_array("MOB_CATEGORY_MAX", "i32", [x["max_per_chunk"] for x in mc]))
    out.append(int_array("MOB_CATEGORY_FRIENDLY", "u8", [1 if x["friendly"] else 0 for x in mc]))
    out.append(int_array("MOB_CATEGORY_PERSISTENT", "u8", [1 if x["persistent"] else 0 for x in mc]))
    out.append(int_array("MOB_CATEGORY_DESPAWN", "u32", [x["despawn_distance"] for x in mc]))
    out.append(int_array("MOB_CATEGORY_NO_DESPAWN", "u32", [x["no_despawn_distance"] for x in mc]))
    hm = en["heightmap_types"]
    out.append("\nnamespace vanilla.heightmap\n\n")
    out.append(str_array("TYPE_NAME", [x["name"] for x in hm], 3))
    out.append(int_array("SEND_TO_CLIENT", "u8", [1 if x["send_to_client"] else 0 for x in hm]))
    out.append(int_array("KEEP_AFTER_WORLDGEN", "u8", [1 if x["keep_after_worldgen"] else 0 for x in hm]))
    mm = m.by_name["minecraft:memory_module_type"]
    codecs = en["memory_codecs"]
    check(len(codecs) == len(mm["entries"]), "memory codecs do not cover the memory_module_type registry")
    check(any(codecs), "no saved memory types")
    out.append("\nnamespace vanilla.memory\n\n")
    out.append(int_array("SAVED_CODEC", "u8", [MEMORY_CODECS.index(k) + 1 if k else 0 for k in codecs], 40))
    ge = m.by_name["minecraft:game_event"]
    check(len(en["vibration_frequencies"]) == len(ge["entries"]), "vibration frequencies do not cover the game_event registry")
    check(len(en["resonance_events"]) == 15, "VibrationSystem.RESONANCE_EVENTS is not 15 events")
    out.append("\nnamespace vanilla.game_event\n\n")
    out.append(int_array("VIBRATION_FREQUENCY", "u8", en["vibration_frequencies"], 40))
    out.append(int_array("RESONANCE_EVENT", "u32", [ge["ids"][n] for n in en["resonance_events"]]))
    out.append("\nnamespace vanilla.sound\n\n")
    out.append(str_array("SOURCE_NAME", en["sound_sources"], 6))
    be = {x["type"]: x for x in m.x_block_entity_nbt["types"]}
    blocks = m.by_name["minecraft:block"]["ids"]
    be_text, be_block, be_vstart, be_vary = [], [], [0], []
    for name in m.by_name["minecraft:block_entity_type"]["entries"]:
        x = be[name]
        be_text.append(x.get("text", ""))
        be_block.append(blocks[x["block"]])
        be_vary.extend(x.get("varying", []))
        be_vstart.append(len(be_vary))
    out.append("\nnamespace vanilla.block_entity\n\n")
    out.append(str_array("DEFAULT_NBT", be_text, 1))
    out.append(int_array("DEFAULT_NBT_BLOCK", "u16", be_block))
    out.append(int_array("DEFAULT_NBT_VARYING_START", "u32", be_vstart, 16))
    out.append(str_array("DEFAULT_NBT_VARYING", be_vary, 3))
    one_text, one_vstart, one_vary = [], [0], []
    for name in m.by_name["minecraft:block_entity_type"]["entries"]:
        x = be[name]
        one_text.append(x.get("one_tick_text", ""))
        one_vary.extend(x.get("one_tick_varying", []))
        one_vstart.append(len(one_vary))
    out.append(str_array("ONE_TICK_NBT", one_text, 1))
    out.append(int_array("ONE_TICK_NBT_VARYING_START", "u32", one_vstart, 16))
    out.append(str_array("ONE_TICK_NBT_VARYING", one_vary, 3))
    pt = en["path_types"]
    out.append("\nnamespace vanilla.path\n\n")
    out.append(str_array("TYPE_NAME", [x["name"] for x in pt], 4))
    out.append(float_array("TYPE_MALUS", "f32", [x["malus"] for x in pt]))
    return "".join(out)
