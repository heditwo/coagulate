"""Package file, version, packet ids, registries and entry id constants."""

import datetime

from .common import blood_str, check, const_name, header, int_array, NONE32, short_name, sort_key, str_array


# ---------------------------------------------------------------- emit

def emit_package():
    return ('Package {\n    name: "vanilla"\n    version: "0.1.0"\n    caps: []\n'
            '    test_caps: [.Env, .Fs]\n'
            '    test_deps: [Dep { name: "nbt" }]\n}\n')


def emit_version(m, src):
    v = m.version
    pv = v["pack_version"]
    return header(src) + """namespace vanilla

pub const VERSION_NAME: str = %s
pub const PROTOCOL_VERSION: i32 = %d
pub const DATA_VERSION: i32 = %d
pub const DATA_PACK_FORMAT_MAJOR: u32 = %d
pub const DATA_PACK_FORMAT_MINOR: u32 = %d
pub const RESOURCE_PACK_FORMAT_MAJOR: u32 = %d
pub const RESOURCE_PACK_FORMAT_MINOR: u32 = %d
pub const VERSION_ID: str = %s
pub const SERIES_ID: str = %s
pub const STABLE: bool = %s
pub const BUILD_TIME_EPOCH_SECONDS: i64 = %d
""" % (blood_str(v["name"]), v["protocol_version"], v["world_version"], pv["data_major"],
       pv["data_minor"], pv["resource_major"], pv["resource_minor"], blood_str(v["id"]), blood_str(v["series_id"]),
       "true" if v["stable"] else "false", int(datetime.datetime.fromisoformat(v["build_time"]).timestamp()))


def emit_packets(m, src):
    out = [header(src), "namespace vanilla.packet\n\n"]
    names, starts, sorted_idx = [], [0], []
    for _, _, group in m.packets:
        base = len(names)
        names.extend(group)
        order = sorted(range(len(group)), key=lambda i: sort_key(group[i]))
        sorted_idx.extend(order)
        starts.append(base + len(group))
    out.append(str_array("PACKET_NAME", names))
    out.append(int_array("PACKET_START", "u32", starts))
    out.append(int_array("PACKET_SORTED", "u16", sorted_idx))
    for state, direction, group in m.packets:
        if not group:
            continue
        out.append("\nnamespace vanilla.packet.%s.%s\n\n" % (state, direction))
        seen = set()
        for i, n in enumerate(group):
            c = const_name(short_name(n))
            check(c not in seen, "packet name clash " + c)
            seen.add(c)
            out.append("pub const %s: u32 = %d\n" % (c, i))
    return "".join(out)


def emit_registries(m, src):
    out = [header(src), "namespace vanilla\n\n"]
    out.append("const REGISTRY_COUNT: u32 = %d\n" % len(m.registries))
    out.append("const STATIC_REGISTRY_COUNT: u32 = %d\n" % m.static_count)
    out.append(str_array("REG_NAME", [r["name"] for r in m.registries]))
    out.append(int_array("REG_DEFAULT", "u32",
                         [NONE32 if r["default"] is None else r["default"] for r in m.registries]))
    starts, names, sorted_idx = [0], [], []
    for r in m.registries:
        names.extend(r["entries"])
        sorted_idx.extend(sorted(range(len(r["entries"])), key=lambda i: sort_key(r["entries"][i])))
        starts.append(len(names))
    check(max(len(r["entries"]) for r in m.registries) < 65536, "registry too large for u16 index")
    out.append(int_array("REG_START", "u32", starts))
    out.append(int_array("REG_SORTED", "u16",
                         sorted(range(len(m.registries)), key=lambda i: sort_key(m.registries[i]["name"]))))
    out.append(str_array("ENTRY_NAME", names))
    out.append(int_array("ENTRY_SORTED", "u16", sorted_idx))
    out.append("\n")
    seen = set()
    for r in m.registries:
        c = const_name(r["path"])
        check(c not in seen, "registry name clash " + c)
        seen.add(c)
        out.append("pub const Registry.%s: Registry = Registry { index: %d }\n" % (c, r["index"]))
    return "".join(out)


def emit_ids(m, src):
    out = [header(src)]
    for r in m.registries:
        out.append("\nnamespace vanilla.id.%s\n\n" % r["path"].replace("/", "_"))
        seen = {}
        for i, e in enumerate(r["entries"]):
            c = const_name(short_name(e))
            check(c not in seen, "entry name clash in %s: %s and %s" % (r["name"], e, seen.get(c)))
            seen[c] = e
            out.append("pub const %s: u32 = %d\n" % (c, i))
    return "".join(out)
