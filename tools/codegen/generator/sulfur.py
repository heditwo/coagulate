"""The sulfur_cube_archetype registry (SulfurCubeArchetype records from the data pack) as typed tables."""

import json
import os

from .common import blood_str, check, float_array, header, int_array, load_json, str_array
from .data_pack import resolve_all_tags

OPERATIONS = ["add_value", "add_multiplied_base", "add_multiplied_total"]


def _holder_set(value, item_tags, items):
    if isinstance(value, str) and value.startswith("#"):
        names = item_tags[value[1:]]
    elif isinstance(value, str):
        names = [value]
    else:
        names = list(value)
    return [items[n] for n in names]


def emit_sulfur_cube_archetypes(gen_dir, m, src):
    reg = m.by_name["minecraft:sulfur_cube_archetype"]
    data = os.path.join(gen_dir, "data", "minecraft", "sulfur_cube_archetype")
    item_tags = resolve_all_tags(gen_dir, m)["item"]
    items = m.by_name["minecraft:item"]["ids"]
    attributes = m.by_name["minecraft:attribute"]["ids"]
    sounds = m.by_name["minecraft:sound_event"]["ids"]
    damage_types = m.by_name["minecraft:damage_type"]["ids"]
    holder, item_start, item_ids = [], [0], []
    mod_start, mod_attr, mod_id, mod_amount, mod_op = [0], [], [], [], []
    buoyant, explosion, contact, knockback, sound, effects = [], [], [], [], [], []
    for name in reg["entries"]:
        a = load_json(os.path.join(data, name.split(":", 1)[1] + ".json"))
        holder.append(a["items"] if isinstance(a["items"], str) else json.dumps(a["items"], separators=(",", ":")))
        item_ids.extend(_holder_set(a["items"], item_tags, items))
        item_start.append(len(item_ids))
        for e in a["attribute_modifiers"]:
            check(e["operation"] in OPERATIONS, "unknown attribute modifier operation " + e["operation"])
            mod_attr.append(attributes[e["attribute"]])
            mod_id.append(e["id"])
            mod_amount.append(e["amount"])
            mod_op.append(OPERATIONS.index(e["operation"]))
        mod_start.append(len(mod_attr))
        buoyant.append(1 if a.get("buoyant", False) else 0)
        x = a.get("explosion")
        explosion.append((1, x["power"], 1 if x["causes_fire"] else 0, x["fuse"]) if x else (0, 0, 0, 0))
        c = a.get("contact_damage")
        if c:
            amount = c["amount"]
            contact.append((1, damage_types[c["damage_type"]], 1 if c["attribute_to_source"] else 0,
                            json.dumps(amount, separators=(",", ":"))))
        else:
            contact.append((0, 0, 0, ""))
        k = a["knockback_modifiers"]
        knockback.append((k["horizontal_power"], k["vertical_power"]))
        s = a["sound_settings"]
        sound.append((sounds[s["hit_sound"]] + 1 if "hit_sound" in s else 0,
                      sounds[s["push_sound"]] + 1 if "push_sound" in s else 0,
                      s["push_sound_impulse_threshold"], s["push_sound_cooldown"]))
        effects.append(json.dumps(a.get("location_based_effects", []), separators=(",", ":"), ensure_ascii=False))
    check(reg["entries"], "no sulfur cube archetypes")
    out = [header(src), "namespace vanilla.sulfur_cube_archetype\n\n"]
    out.append("pub const COUNT: u32 = %d\n" % len(reg["entries"]))
    out.append(str_array("ITEMS_HOLDER_SET", holder, 2))
    out.append(int_array("ITEM_START", "u32", item_start, 16))
    out.append(int_array("ITEM", "u32", item_ids, 16))
    out.append(int_array("MODIFIER_START", "u32", mod_start, 16))
    out.append(int_array("MODIFIER_ATTRIBUTE", "u32", mod_attr, 16))
    out.append(str_array("MODIFIER_ID", mod_id, 2))
    out.append(float_array("MODIFIER_AMOUNT", "f64", mod_amount))
    out.append(int_array("MODIFIER_OPERATION", "u8", mod_op, 40))
    out.append(int_array("BUOYANT", "u8", buoyant, 40))
    out.append(int_array("HAS_EXPLOSION", "u8", [x[0] for x in explosion], 40))
    out.append(int_array("EXPLOSION_POWER", "i32", [x[1] for x in explosion]))
    out.append(int_array("EXPLOSION_FIRE", "u8", [x[2] for x in explosion], 40))
    out.append(int_array("EXPLOSION_FUSE", "i32", [x[3] for x in explosion]))
    out.append(int_array("HAS_CONTACT_DAMAGE", "u8", [x[0] for x in contact], 40))
    out.append(int_array("CONTACT_DAMAGE_TYPE", "u32", [x[1] for x in contact]))
    out.append(int_array("CONTACT_DAMAGE_TO_SOURCE", "u8", [x[2] for x in contact], 40))
    out.append(str_array("CONTACT_DAMAGE_AMOUNT", [x[3] for x in contact], 2))
    out.append(float_array("KNOCKBACK_HORIZONTAL", "f32", [x[0] for x in knockback]))
    out.append(float_array("KNOCKBACK_VERTICAL", "f32", [x[1] for x in knockback]))
    out.append(int_array("HIT_SOUND", "u32", [x[0] for x in sound]))
    out.append(int_array("PUSH_SOUND", "u32", [x[1] for x in sound]))
    out.append(float_array("PUSH_SOUND_THRESHOLD", "f32", [x[2] for x in sound]))
    out.append(float_array("PUSH_SOUND_COOLDOWN", "f32", [x[3] for x in sound]))
    out.append(str_array("LOCATION_BASED_EFFECTS", effects, 1))
    return "".join(out)
