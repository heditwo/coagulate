"""The vanilla feature packs of the jar (data/minecraft/datapacks/<id>/) with their files as text."""

from .common import blood_bytes, check, header, int_array, MAX_BYTE_CONST, sort_key, str_array
from .data_pack import jar_files


def emit_feature_packs(jar, src):
    packs = {}
    for name, blob in jar_files(jar, "data/minecraft/datapacks/"):
        pack, _, rest = name.partition("/")
        packs.setdefault(pack, []).append((rest, blob))
    ids = sorted(packs, key=sort_key)
    check(ids, "no feature packs in the jar")
    stream = bytearray()
    meta_start, meta_end, file_start, paths, start, end = [], [], [0], [], [], []
    for p in ids:
        files = dict(packs[p])
        check("pack.mcmeta" in files, "feature pack without pack.mcmeta: " + p)
        meta_start.append(len(stream))
        stream += files["pack.mcmeta"]
        meta_end.append(len(stream))
        for rest, blob in sorted(packs[p], key=lambda f: sort_key(f[0])):
            if not rest.startswith("data/"):
                continue
            paths.append(rest[len("data/"):])
            start.append(len(stream))
            stream += blob
            end.append(len(stream))
        file_start.append(len(paths))
    chunks = [bytes(stream[i:i + MAX_BYTE_CONST]) for i in range(0, len(stream), MAX_BYTE_CONST)]
    out = [header(src), "namespace vanilla.feature_pack\n\n"]
    out.append(str_array("PACK", ids, 4))
    out.append(int_array("META_START", "u32", meta_start, 16))
    out.append(int_array("META_END", "u32", meta_end, 16))
    out.append(int_array("FILE_START", "u32", file_start, 16))
    out.append(str_array("PATH", paths, 2))
    out.append(int_array("START", "u32", start, 16))
    out.append(int_array("END", "u32", end, 16))
    out.append("const CHUNK_SIZE: u64 = %d\n" % MAX_BYTE_CONST)
    for i, c in enumerate(chunks):
        out.append("const TEXT_%d: [u8; %d] = %s\n" % (i, len(c), blood_bytes(c)))
    out.append("\nfn push_chunk(mut out: std.bytes.Bytes, chunk: u64, from: u64, to: u64) {\n    match chunk {\n")
    for i in range(len(chunks)):
        out.append("        %d => out.push_bytes(TEXT_%d[from..to]),\n" % (i, i))
    out.append("        _ => {}\n    }\n}\n")
    return "".join(out)
