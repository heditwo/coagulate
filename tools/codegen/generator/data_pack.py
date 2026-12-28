"""Data pack files, resolved tags and structure templates."""

import json
import os

from .common import blood_bytes, check, fit_type, header, int_array, list_json, load_json, MAX_BYTE_CONST, sort_key, str_array


def resolve_all_tags(gen_dir, m):
    """Every tag folder of the data pack, resolved to entry id strings (nested tags flattened)."""
    data = os.path.join(gen_dir, "data", "minecraft")
    known = {r["path"]: set(r["entries"]) for r in m.registries}
    for rel, full in list_json(data):
        parts = rel.split("/")
        if parts[0] in ("tags", "datapacks"):
            continue
        depth = 2 if parts[0] == "worldgen" and len(parts) > 2 else 1
        known.setdefault("/".join(parts[:depth]), set()).add("minecraft:" + "/".join(parts[depth:]))
    tags_root = os.path.join(data, "tags")
    raw = {}
    for rel, full in list_json(tags_root):
        parts = rel.split("/")
        depth = 2 if parts[0] == "worldgen" and len(parts) > 2 else 1
        kind = "/".join(parts[:depth])
        raw.setdefault(kind, {})["minecraft:" + "/".join(parts[depth:])] = load_json(full)
    result = {}
    for kind, tags in raw.items():
        entries = known.get(kind)
        done = {}

        def resolve(tag, stack=()):
            if tag in done:
                return done[tag]
            check(tag not in stack, "tag cycle at %s %s" % (kind, tag))
            out, seen = [], set()
            for item in tags[tag]["values"]:
                ident, required = (item, True) if isinstance(item, str) else (item["id"], item.get("required", True))
                if ident.startswith("#"):
                    if ident[1:] not in tags:
                        check(not required, "missing tag %s in %s %s" % (ident, kind, tag))
                        continue
                    values = resolve(ident[1:], stack + (tag,))
                else:
                    if entries is not None and ident not in entries:
                        check(not required, "missing entry %s in %s %s" % (ident, kind, tag))
                        continue
                    values = [ident]
                for v in values:
                    if v not in seen:
                        seen.add(v)
                        out.append(v)
            done[tag] = out
            return out

        result[kind] = {t: resolve(t) for t in sorted(tags, key=sort_key)}
    return result


def emit_tag_tables(tags):
    kinds = sorted(tags, key=sort_key)
    strings = sorted({v for k in kinds for vals in tags[k].values() for v in vals}, key=sort_key)
    index = {v: i for i, v in enumerate(strings)}
    kind_start, names, value_start, values = [], [], [0], []
    for k in kinds:
        kind_start.append(len(names))
        for t, vals in tags[k].items():
            names.append(t)
            values.extend(index[v] for v in vals)
            value_start.append(len(values))
    kind_start.append(len(names))
    out = [str_array("TAG_KIND", kinds, 4), int_array("TAG_KIND_START", "u32", kind_start, 16),
           str_array("TAG_NAME", names, 3), int_array("TAG_VALUE_START", "u32", value_start, 16),
           str_array("TAG_STRING", strings, 3), int_array("TAG_VALUE", fit_type(values), values)]
    return "".join(out)


def emit_data_pack(gen_dir, src, m=None):
    """All vanilla data pack files (and the biome parameter reports) as minified JSON."""
    data = os.path.join(gen_dir, "data", "minecraft")
    entries = []
    for rel, full in list_json(data):
        parts = rel.split("/")
        if parts[0] == "datapacks":
            continue
        depth = 2 if parts[0] in ("worldgen", "tags") and len(parts) > 2 else 1
        kind = "/".join(parts[:depth])
        entries.append((kind, "minecraft:" + "/".join(parts[depth:]), full))
    reports = os.path.join(gen_dir, "reports", "biome_parameters", "minecraft")
    for rel, full in list_json(reports):
        entries.append(("biome_parameters", "minecraft:" + rel, full))
    components = os.path.join(gen_dir, "reports", "minecraft", "components", "item")
    for rel, full in list_json(components):
        entries.append(("item_components", "minecraft:" + rel, (full, "components")))
    entries.sort(key=lambda e: (sort_key(e[0]), sort_key(e[1])))
    kinds = sorted({e[0] for e in entries}, key=sort_key)
    kind_start, ids, start, end = [], [], [], []
    stream = bytearray()
    for k in kinds:
        kind_start.append(len(ids))
        for kind, ident, full in entries:
            if kind != k:
                continue
            value = load_json(full[0])[full[1]] if isinstance(full, tuple) else load_json(full)
            text = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            ids.append(ident)
            start.append(len(stream))
            stream += text
            end.append(len(stream))
    kind_start.append(len(ids))
    chunks = [bytes(stream[i:i + MAX_BYTE_CONST]) for i in range(0, len(stream), MAX_BYTE_CONST)]
    out = [header(src), "namespace vanilla.data\n\n"]
    out.append(str_array("KIND", kinds, 4))
    out.append(int_array("KIND_START", "u32", kind_start, 16))
    out.append(str_array("ID", ids, 3))
    out.append("const CHUNK_SIZE: u64 = %d\n" % MAX_BYTE_CONST)
    out.append(int_array("START", "u32", start, 16))
    out.append(int_array("END", "u32", end, 16))
    for i, c in enumerate(chunks):
        out.append("const TEXT_%d: [u8; %d] = %s\n" % (i, len(c), blood_bytes(c)))
    if m is not None:
        out.append(emit_tag_tables(resolve_all_tags(gen_dir, m)))
    out.append("\nfn push_chunk(mut out: std.bytes.Bytes, chunk: u64, from: u64, to: u64) {\n    match chunk {\n")
    for i in range(len(chunks)):
        out.append("        %d => out.push_bytes(TEXT_%d[from..to]),\n" % (i, i))
    out.append("        _ => {}\n    }\n}\n")
    return "".join(out)


def jar_files(jar, prefix):
    """The files under prefix in the server jar's inner jar (META-INF/versions/...), as
    (name after the prefix, bytes), in sorted order."""
    import io
    import zipfile
    with zipfile.ZipFile(jar) as z:
        inner = [n for n in z.namelist() if n.startswith("META-INF/versions/") and n.endswith(".jar")]
        check(len(inner) == 1, "the server jar has no single inner jar")
        with zipfile.ZipFile(io.BytesIO(z.read(inner[0]))) as zi:
            names = sorted((n for n in zi.namelist() if n.startswith(prefix) and not n.endswith("/")), key=sort_key)
            return [(n[len(prefix):], zi.read(n)) for n in names]


def emit_structure_templates(jar, src):
    """The structure template files (gzip-compressed NBT) from the vanilla data pack in the jar."""
    files = [("minecraft:" + n[:-4], b) for n, b in jar_files(jar, "data/minecraft/structure/") if n.endswith(".nbt")]
    stream, start, end = bytearray(), [], []
    for _, blob in files:
        start.append(len(stream))
        stream += blob
        end.append(len(stream))
    chunks = [bytes(stream[i:i + MAX_BYTE_CONST]) for i in range(0, len(stream), MAX_BYTE_CONST)]
    out = [header(src), "namespace vanilla.structure_template\n\n"]
    out.append("pub const COUNT: u32 = %d\n" % len(files))
    out.append(str_array("ID", [i for i, _ in files], 3))
    out.append("const CHUNK_SIZE: u64 = %d\n" % MAX_BYTE_CONST)
    out.append(int_array("START", "u32", start, 16))
    out.append(int_array("END", "u32", end, 16))
    for i, c in enumerate(chunks):
        out.append("const BLOB_%d: [u8; %d] = %s\n" % (i, len(c), blood_bytes(c)))
    out.append("\nfn push_chunk(mut out: std.bytes.Bytes, chunk: u64, from: u64, to: u64) {\n    match chunk {\n")
    for i in range(len(chunks)):
        out.append("        %d => out.push_bytes(BLOB_%d[from..to]),\n" % (i, i))
    out.append("        _ => {}\n    }\n}\n")
    return "".join(out)
