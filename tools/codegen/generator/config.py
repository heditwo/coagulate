"""Configuration phase bodies and flat world dimension data."""

from .common import blood_bytes, blood_str, check, fit_type, header, int_array, MAX_BYTE_CONST, str_array
from .wire import fnv1a, varint, wire_string


def registry_data_body(reg, with_nbt):
    """The Registry Data packet body of a synced registry, with or without entry NBT."""
    out = bytearray(wire_string(reg["name"]) + varint(len(reg["entries"])))
    for entry, nbt in zip(reg["entries"], reg["nbt"]):
        out += wire_string(entry)
        out += (b"\x01" + nbt) if with_nbt else b"\x00"
    return bytes(out)


def emit_config(m, src):
    out = [header(src), "namespace vanilla.config\n\n"]
    out.append("pub const KNOWN_PACK_NAMESPACE: str = \"minecraft\"\n")
    out.append("pub const KNOWN_PACK_ID: str = \"core\"\n")
    out.append("pub const KNOWN_PACK_VERSION: str = %s\n" % blood_str(m.version["name"]))
    out.append("pub const FEATURE_VANILLA: str = \"minecraft:vanilla\"\n")
    out.append("pub const SYNCED_REGISTRY_COUNT: u32 = %d\n" % len(m.synced))
    out.append("pub const TAG_REGISTRY_COUNT: u32 = %d\n" % len(m.tag_registries))
    out.append("const SYNCED_BASE: u32 = %d\n" % m.static_count)
    chunks, cur = [], bytearray()
    chunk_of, start, end = [], [], []
    for r in m.synced:
        for blob in r["nbt"]:
            check(len(blob) <= MAX_BYTE_CONST, "NBT entry larger than one chunk")
            if len(cur) + len(blob) > MAX_BYTE_CONST:
                chunks.append(bytes(cur))
                cur = bytearray()
            chunk_of.append(len(chunks))
            start.append(len(cur))
            cur += blob
            end.append(len(cur))
    chunks.append(bytes(cur))
    synced_starts = [0]
    for r in m.synced:
        synced_starts.append(synced_starts[-1] + len(r["entries"]))
    out.append(int_array("SYNCED_ENTRY_START", "u32", synced_starts))
    out.append(int_array("NBT_CHUNK", "u8", chunk_of))
    out.append(int_array("NBT_START", "u32", start, 16))
    out.append(int_array("NBT_END", "u32", end, 16))
    for i, c in enumerate(chunks):
        out.append("const NBT_%d: [u8; %d] = %s\n" % (i, len(c), blood_bytes(c)))
    out.append("\nfn push_nbt_chunk(mut out: std.bytes.Bytes, chunk: u8, from: u64, to: u64) {\n")
    out.append("    match chunk {\n")
    for i in range(len(chunks)):
        out.append("        %d => out.push_bytes(NBT_%d[from..to]),\n" % (i, i))
    out.append("        _ => {}\n    }\n}\n\n")
    tag_reg, tag_start, tag_names, entry_start, entries = [], [0], [], [0], []
    for reg, tags in m.tag_registries:
        tag_reg.append(reg["index"])
        for n, ids in tags:
            tag_names.append(n)
            entries.extend(ids)
            entry_start.append(len(entries))
        tag_start.append(len(tag_names))
    out.append(int_array("TAG_REGISTRY", "u32", tag_reg))
    out.append(int_array("TAG_START", "u32", tag_start))
    out.append(str_array("TAG_NAME", tag_names, 4))
    out.append(int_array("TAG_ENTRY_START", "u32", entry_start, 16))
    out.append(int_array("TAG_ENTRY", fit_type(entries), entries))
    bodies = [registry_data_body(r, with_nbt) for r in m.synced for with_nbt in (False, True)]
    out.append(int_array("REFERENCE_BODY_LEN", "u32", [len(b) for b in bodies], 8))
    out.append("const REFERENCE_BODY_FNV: [u64; %d] = [%s]\n" % (len(bodies), ", ".join(str(fnv1a(b)) for b in bodies)))
    return "".join(out), sum(len(c) for c in chunks)


def emit_dimensions(m, src):
    out = [header(src), "namespace vanilla.dimension\n\n"]
    biomes = len(m.by_name["minecraft:worldgen/biome"]["entries"])
    out.append("/// Bits for one entry of the global biome palette in chunk data.\n")
    out.append("pub const BIOME_BITS: u32 = %d\n" % (biomes - 1).bit_length())
    d = m.dimensions
    out.append("const DIMENSION_COUNT: u32 = %d\n" % len(d))
    out.append("const MIN_Y: [i32; %d] = [%s]\n" % (len(d), ", ".join(str(x["min_y"]) for x in d)))
    out.append(int_array("HEIGHT", "u32", [x["height"] for x in d]))
    out.append(int_array("LOGICAL_HEIGHT", "u32", [x["logical_height"] for x in d]))
    out.append(int_array("HAS_SKYLIGHT", "u8", [1 if x["has_skylight"] else 0 for x in d]))
    out.append(int_array("HAS_CEILING", "u8", [1 if x["has_ceiling"] else 0 for x in d]))
    return "".join(out)
