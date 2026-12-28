"""Vanilla Java enums and number constants (enums.json: java_enums, constants)."""

from .common import check, header, int_array, str_array

BLOOD_INT = {"byte": "i8", "short": "i16", "int": "i32"}


def _lookup(fn, array, arg, ty):
    return ("pub fn %s(%s: %s) -> Option<u32> {\n"
            "    for i in 0..%s.len() {\n"
            "        if %s[i] == %s { return .Some(i.to_u32()) }\n"
            "    }\n"
            "    .None\n"
            "}\n\n") % (fn, arg, ty, array, array, arg)


def _getter(fn, array, ty, doc):
    clone = ".clone()" if ty == "str" else ""
    return ("/// %s\npub fn %s(ordinal: u32) -> Option<%s> {\n"
            "    if ordinal.to_u64() >= %s.len() { return .None }\n"
            "    .Some(%s[ordinal.to_u64()]%s)\n"
            "}\n\n") % (doc, fn, ty, array, array, clone)


def emit_java_enum(e, enums_by_class):
    values = e["values"]
    names = [v["name"] for v in values]
    check(len(set(names)) == len(names), "duplicate enum constant in " + e["class"])
    check(not {"JAVA_NAME", "SERIALIZED_NAME", "ID", "INDEX", "SLOT_TYPE"} & set(names), "enum constant collides with a table in " + e["class"])
    out = ["\nnamespace vanilla.java.%s\n\n" % e["namespace"],
           "// %s: the ordinal of each constant.\n" % e["class"].replace("$", ".")]
    for i, n in enumerate(names):
        out.append("pub const %s: u32 = %d\n" % (n, i))
    out.append("\n")
    out.append(str_array("JAVA_NAME", names, 6))
    out.append("\npub fn count() -> u32 { %d }\n\n" % len(values))
    out.append(_getter("name", "JAVA_NAME", "str", "The Java constant name (Enum.name)."))
    out.append(_lookup("by_name", "JAVA_NAME", "name", "str"))
    if any("serialized" in v for v in values):
        check(all("serialized" in v for v in values), "partly serialized enum " + e["class"])
        out.append(str_array("SERIALIZED_NAME", [v["serialized"] for v in values], 6))
        out.append("\n")
        out.append(_getter("serialized_name", "SERIALIZED_NAME", "str", "StringRepresentable.getSerializedName, as saves and commands use it."))
        out.append(_lookup("by_serialized_name", "SERIALIZED_NAME", "name", "str"))
    if any("id" in v for v in values):
        out.append(int_array("ID", "i32", [v["id"] for v in values]))
        out.append("\n")
        out.append(_getter("id", "ID", "i32", "The enum's own int id (getId or id)."))
        out.append(_lookup("by_id", "ID", "id", "i32"))
    if any("index" in v for v in values):
        slot_type = enums_by_class["net.minecraft.world.entity.EquipmentSlot$Type"]
        type_names = [v["name"] for v in slot_type["values"]]
        out.append(int_array("INDEX", "i32", [v["index"] for v in values]))
        out.append(int_array("SLOT_TYPE", "u32", [type_names.index(v["type"]) for v in values]))
        out.append("\n")
        out.append(_getter("index", "INDEX", "i32", "EquipmentSlot.getIndex: the index inside the slot's type."))
        out.append(_getter("slot_type", "SLOT_TYPE", "u32", "EquipmentSlot.getType: an ordinal of vanilla.java.equipment_slot_type."))
    return "".join(out)


def emit_constants(c):
    out = ["\nnamespace vanilla.%s\n\n" % c["namespace"],
           "// The static final number fields of %s.\n\n" % c["class"].replace("$", ".")]
    check(c["fields"], "no constants found in " + c["class"])
    for f in c["fields"]:
        out.append("pub const %s: %s = %d\n" % (f["name"], BLOOD_INT[f["type"]], f["value"]))
    return "".join(out)


def emit_java(m, src):
    en = m.x_enums
    by_class = {e["class"]: e for e in en["java_enums"]}
    out = [header(src)]
    for e in en["java_enums"]:
        out.append(emit_java_enum(e, by_class))
    for c in en["constants"]:
        out.append(emit_constants(c))
    return "".join(out)
