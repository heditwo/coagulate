"""The Commands packet: Brigadier argument properties and the command tree body."""

import struct

from .common import blood_bytes, check, fit_type, header, int_array, MAX_BYTE_CONST, NONE32, str_array
from .wire import fnv1a, varint, wire_string


# Argument types whose properties are one minecraft:context_key_set entry id.
CONTEXT_ARGUMENTS = {"minecraft:context_float_provider", "minecraft:context_int_provider",
                     "minecraft:loot_modifier", "minecraft:loot_predicate", "minecraft:loot_table",
                     "minecraft:slot_source"}
RANGE_ARGUMENTS = {"minecraft:float": ">f", "minecraft:double": ">d", "minecraft:integer": ">i",
                   "minecraft:long": ">q", "minecraft:time": ">i"}
REGISTRY_ARGUMENTS = {"minecraft:resource", "minecraft:resource_or_tag", "minecraft:resource_selector"}


def argument_properties(m, ptype, arg):
    """Property bytes of one argument node, as the 26.4 Commands packet writes them."""
    arg = dict(arg)
    out = bytearray()
    if ptype in RANGE_ARGUMENTS:
        fmt = RANGE_ARGUMENTS[ptype]
        flags = (1 if "min" in arg else 0) | (2 if "max" in arg else 0)
        out.append(flags)
        for key in ("min", "max"):
            if key in arg:
                out += struct.pack(fmt, arg.pop(key))
    elif ptype == "minecraft:entity":
        out.append((1 if arg.pop("single_result") else 0) | (2 if arg.pop("players_only") else 0))
    elif ptype == "minecraft:score_holder":
        out.append(1 if arg.pop("multiple") else 0)
    elif ptype in ("minecraft:vec2", "minecraft:vec3"):
        out.append(1 if arg.pop("auto_center") else 0)
    elif ptype in CONTEXT_ARGUMENTS:
        out += varint(m.by_name["minecraft:context_key_set"]["ids"][arg.pop("context")])
    elif ptype in REGISTRY_ARGUMENTS:
        out += wire_string(arg.pop("registry"))
    check(not arg, "unknown properties for %s: %r" % (ptype, arg))
    return bytes(out)


def commands_body(m, level):
    """Reference encoder for the Commands packet body (Python twin of vanilla.command.push_commands)."""
    nodes = m.nodes
    visible = [False] * len(nodes)
    visible[0] = True
    for i, n in enumerate(nodes):
        if visible[i]:
            for c in n["children"]:
                visible[c] = nodes[c]["permission"] <= level and not nodes[c]["integrated_only"]
    order, index, queue = [], {}, [0]
    while queue:
        i = queue.pop(0)
        if i in index:
            continue
        index[i] = len(order)
        order.append(i)
        queue.extend(c for c in nodes[i]["children"] if visible[c])
        if nodes[i]["redirect"] != NONE32 and visible[nodes[i]["redirect"]]:
            queue.append(nodes[i]["redirect"])
    out = bytearray(varint(len(order)))
    for i in order:
        n = nodes[i]
        children = [c for c in n["children"] if visible[c]]
        has_redirect = n["redirect"] != NONE32 and visible[n["redirect"]]
        flags = n["kind"] | (4 if n["executable"] else 0) | (8 if has_redirect else 0)
        flags |= (0x10 if n["suggestion"] else 0) | (0x20 if n["permission"] > 0 else 0)
        out.append(flags)
        out += varint(len(children)) + b"".join(varint(index[c]) for c in children)
        if has_redirect:
            out += varint(index[n["redirect"]])
        out += n["payload"]
    out += varint(index[0])
    return bytes(out)


def emit_commands(m, src):
    out = [header(src), "namespace vanilla.command\n\n"]
    n = m.nodes
    out.append("pub const NODE_COUNT: u32 = %d\n" % len(n))
    out.append(int_array("NODE_KIND", "u8", [x["kind"] for x in n], 40))
    out.append(str_array("NODE_NAME", [x["name"] for x in n], 8))
    out.append(int_array("NODE_EXECUTABLE", "u8", [1 if x["executable"] else 0 for x in n], 40))
    out.append(int_array("NODE_REDIRECT", "u32", [x["redirect"] for x in n], 12))
    starts, children = [0], []
    for x in n:
        children.extend(x["children"])
        starts.append(len(children))
    out.append(int_array("NODE_CHILD_START", "u32", starts, 16))
    out.append(int_array("NODE_CHILD", fit_type(children), children))
    out.append(int_array("NODE_PARSER", "u16", [x["parser"] for x in n], 24))
    out.append(str_array("NODE_PROPERTIES", [x["properties"] for x in n], 4))
    out.append(int_array("NODE_PERMISSION", "u8", [x["permission"] for x in n], 40))
    out.append(int_array("NODE_NOT_SENT", "u8", [1 if x["integrated_only"] else 0 for x in n], 40))
    out.append(str_array("NODE_SUGGESTION", [x["suggestion"] for x in n], 4))
    starts, blob = [0], bytearray()
    for x in n:
        blob += x["payload"]
        starts.append(len(blob))
    check(len(blob) <= MAX_BYTE_CONST, "command payload too large for one constant")
    out.append(int_array("NODE_PAYLOAD_START", "u32", starts, 16))
    out.append("const NODE_PAYLOAD: [u8; %d] = %s\n" % (len(blob), blood_bytes(blob)))
    bodies = [commands_body(m, level) for level in range(5)]
    out.append(int_array("REFERENCE_BODY_LEN", "u32", [len(b) for b in bodies]))
    out.append("const REFERENCE_BODY_FNV: [u64; 5] = [%s]\n" % ", ".join(str(fnv1a(b)) for b in bodies))
    return "".join(out)
