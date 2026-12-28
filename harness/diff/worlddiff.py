"""Comparison of two saved worlds (reference and candidate) by NBT, never by raw region bytes.
Standard library only.

Every chunk (any status), every key and every palette entry is compared exactly, because vanilla
writes them the same in each run (prove_rules.py). Only these normalisations exist (canon.RULES):
  world_volatile    chunk LastUpdate and InhabitedTime (run time) are left out
  world_level       level.dat LastPlayed (wall clock) and Time (game time at save) are left out
Differences are grouped per field, with up to 3 examples.
"""

import collections
import json
import os

from harness.diff import anvil
from harness.diff.canon import on
from harness.diff.records import cell, diff

CHUNK_VOLATILE = {"LastUpdate", "InhabitedTime"}
DEFAULTS: dict | None = None   # block name -> default properties; loaded from the blocks report


def defaults() -> dict:
    global DEFAULTS
    if DEFAULTS is None:
        from harness.joinkit import decoders
        DEFAULTS = decoders.blocks_report().get("defaults", {})
    return DEFAULTS


def full_state(entry, *, resolve_defaults=False) -> str:
    """Resolve defaults for a manifest query. The world comparison keeps the saved spelling."""
    if isinstance(entry, str):
        name, props = entry, {}
    else:
        name = entry.get("id", entry.get("Name", "?"))
        props = dict(entry.get("properties", entry.get("Properties", {})))
    if resolve_defaults or on("world_default_properties"):
        for key, value in defaults().get(name, {}).items():
            props.setdefault(key, value)
    return name + ("[" + ",".join(f"{k}={v}" for k, v in sorted(props.items())) + "]" if props else "")
# LastPlayed is wall-clock time; Time is the game time at save, which depends on start-up time.
LEVEL_VOLATILE = {"LastPlayed", "Time"}
FULL = "minecraft:full"


def _status(chunk: dict) -> str:
    return chunk.get("status", chunk.get("Status", ""))


def canonical_chunk(chunk: dict) -> dict:
    """A flat {field: value} form of a chunk; values are comparable with ==."""
    out = {}
    for key, value in chunk.items():
        if key in CHUNK_VOLATILE and on("world_volatile"):
            continue
        if key == "sections":
            # The section list itself: every Y in file order, so a changed, missing or repeated section
            # shows even when the sections have no other field.
            out["sections/Y"] = [section.get("Y") if isinstance(section, dict) else section for section in value]
            for section in value:
                y = section.get("Y")
                for skey, svalue in section.items():
                    if skey == "Y":
                        continue
                    if skey == "block_states" and not on("world_blocks"):
                        out[f"blocks/{y}"] = svalue
                    elif skey == "block_states":
                        states = anvil.unpack_palette(svalue, 4096, 4)
                        out[f"blocks/{y}"] = [full_state(s) for s in states]
                    elif skey == "biomes":
                        out[f"biomes/{y}"] = anvil.unpack_palette(svalue, anvil.biome_entries(svalue), 1)
                    elif skey in ("SkyLight", "BlockLight"):
                        out[f"light/{y}/{skey}"] = svalue
                    else:
                        out[f"sections/{y}/{skey}"] = svalue
        elif key in ("block_entities", "block_ticks", "fluid_ticks"):
            items = [json.dumps(v, sort_keys=True) for v in value]
            out[key] = sorted(items) if on("unordered_chunk_lists") else items
        elif key == "Heightmaps":
            for name, data in value.items():
                out[f"Heightmaps/{name}"] = data
        else:
            out[key] = value
    return out


CHUNK_LISTS = ("block_entities", "block_ticks", "fluid_ticks")


def tag_types(tag) -> dict:
    """path -> typed value ('type:value', or ('list of <type>', length) for a list) at each exact path of a
    chunk. With rule unordered_chunk_lists the entries of the block entity and tick lists are first put in
    the order of their typed content, as the value comparison does."""
    from harness.diff import worldfiles
    flat = worldfiles.flatten_tag(tag)
    if on("unordered_chunk_lists"):
        for name in CHUNK_LISTS:
            flat = worldfiles.sorted_list(flat, (name,))
    out = {}
    for path, value in flat.items():
        if path and path[0] in CHUNK_VOLATILE and on("world_volatile"):
            continue
        if path and path[-1] == worldfiles.ELEMENT:
            out[path] = ("list of " + value, flat.get(path[:-1] + (worldfiles.LENGTH,), 0))
        elif isinstance(value, str) and ":" in value:
            # Block states, biomes, light and heightmaps are compared per position by canonical_chunk (and
            # masked per position); here only their tag types count, or one changed block would make the
            # whole section array a cell that no vanilla run can mask.
            out[path] = value.split(":", 1)[0] if _per_position(path) else value
    return out


def _per_position(path: tuple) -> bool:
    if path[:1] == ("Heightmaps",):
        return True
    return len(path) >= 3 and path[0] == "sections" and path[2] in ("block_states", "biomes", "SkyLight", "BlockLight")


def _bottom_padding(chunk):
    from harness.joinkit.wire import Tag

    fields = chunk.value
    sections = fields.get("sections")
    if (fields.get("status") != Tag("string", FULL) or fields.get("yPos") != Tag("int", -4)
            or fields.get("isLightOn") != Tag("byte", 1) or not sections
            or sections.type != "list" or sections.element != "compound" or not sections.value):
        return None
    rows = sections.value
    padded = rows[0].value.get("Y") == Tag("byte", -5)
    if padded:
        if rows[0].value.keys() != {"Y", "SkyLight"}:
            return None
        sky = rows[0].value["SkyLight"]
        if sky.type != "byte_array" or len(sky.value) != 2048 or any(sky.value):
            return None
        rows = rows[1:]
    if len(rows) != 24 or any(row.value.get("Y") != Tag("byte", y) for y, row in enumerate(rows, -4)):
        return None
    sky = rows[0].value.get("SkyLight")
    # The lowest 16 by 16 slice uses 128 bytes, two light values per byte.
    if not sky or sky.type != "byte_array" or len(sky.value) != 2048 or any(sky.value[:128]):
        return None
    return padded


def _compare_bottom_padding(scenario, typed, plain):
    flags = [{key: _bottom_padding(chunk) for key, chunk in chunks.items()} for chunks in typed]
    left, right = [{key for key, padded in side.items() if padded} for side in flags]
    # Per-chunk masks can combine locations from different vanilla runs into an unseen total.
    if len(left) != len(right):
        return [diff(scenario, "world", "bottom sky padding", field="count",
                     java=len(left), coagulate=len(right),
                     cells=[cell("minecraft:overworld", len(left), len(right), show=True)])]
    if not on("bottom_sky_padding"):
        return []
    moves = (left - right, right - left)
    if any(flags[1 - side].get(key) is not False for side, keys in enumerate(moves) for key in keys):
        return []
    for side, keys in enumerate(moves):
        for key in keys:
            typed[side][key].value["sections"].value.pop(0)
            plain[side][key]["sections"].pop(0)
    return []


def compare_types(scenario: str, typed, keys: set) -> list:
    """The typed value of every exact path where the two chunks differ in type or value. The value
    comparison (canonical_chunk) reads numbers without their width; these cells keep type and value
    together, so a vanilla run can mask a place only with the exact typed value that it wrote (reviewer
    #452, #468: a type from one vanilla run and a value from another never mask together)."""
    grouped = collections.defaultdict(list)
    for key in sorted(keys):
        if key not in typed[0] or key not in typed[1]:
            continue
        a, b = tag_types(typed[0][key]), tag_types(typed[1][key])
        # A path that only one side has counts too, with None for the other side: a new field must carry its
        # own typed value into the mask evidence.
        for path in sorted(set(a) | set(b), key=repr):
            if a.get(path) != b.get(path):
                place = "/".join(str(c) if not isinstance(c, tuple) else c[0] for c in path)
                general = "/".join("*" if isinstance(c, int) else c if isinstance(c, str) else c[0] for c in path)
                grouped[general].append((key, f"chunk {key[0]},{key[1]} {place}: {a.get(path)} vs {b.get(path)}"[:300],
                                         cell([key[0], key[1], place], a.get(path), b.get(path), show=True)))
    return [diff(scenario, "world", "chunk typed value", field=place, count=len(items), examples=[e for _, e, _ in items[:3]],
                 chunks=[list(k) for k, _, _ in items], cells=[c for _, _, c in items])
            for place, items in sorted(grouped.items())]


def _block_example(field: str, a, b, chunk: tuple) -> str:
    if field.startswith("blocks/") and isinstance(a, dict) and isinstance(b, dict):
        try:
            a, b = ([full_state(s) for s in anvil.unpack_palette(v, 4096, 4)] for v in (a, b))
        except anvil.AnvilError:
            pass
        if a == b:
            return f"chunk {chunk[0]},{chunk[1]} section {field.split('/')[1]}: same blocks, different palette or packing"
    if field.startswith("blocks/") and isinstance(a, list) and isinstance(b, list):
        y0 = int(field.split("/")[1]) * 16
        for index, (sa, sb) in enumerate(zip(a, b)):
            if sa != sb:
                x, z, y = chunk[0] * 16 + (index & 15), chunk[1] * 16 + ((index >> 4) & 15), y0 + (index >> 8)
                return f"{x},{y},{z}: {sa} vs {sb}"
    text_a, text_b = json.dumps(a, default=str), json.dumps(b, default=str)
    return f"chunk {chunk[0]},{chunk[1]}: {text_a[:150]} vs {text_b[:150]}"


def _cells(field: str, a, b, chunk: tuple) -> list:
    """Exact places of one chunk field difference: each changed block position for block states, else the
    field of the chunk."""
    if field.startswith("blocks/") and isinstance(a, dict) and isinstance(b, dict):
        try:
            sa, sb = ([full_state(s) for s in anvil.unpack_palette(v, 4096, 4)] for v in (a, b))
        except anvil.AnvilError:
            sa = sb = None
        if sa is not None and sa != sb:
            y0 = int(field.split("/")[1]) * 16
            return [cell([chunk[0] * 16 + (i & 15), y0 + (i >> 8), chunk[1] * 16 + ((i >> 4) & 15)], x, y, show=True)
                    for i, (x, y) in enumerate(zip(sa, sb)) if x != y]
    return [cell([chunk[0], chunk[1], field], a, b)]


def compare_worlds(scenario: str, reference: str, candidate: str, dimension: str = "minecraft:overworld") -> list:
    diffs = []
    try:
        ref_chunks = anvil.read_chunks(reference, dimension)
    except anvil.AnvilError as error:
        return [diff(scenario, "world", "read", field="java-ref", detail=str(error))]
    try:
        cand_chunks = anvil.read_chunks(candidate, dimension)
    except anvil.AnvilError as error:
        return [diff(scenario, "world", "read", field="coagulate", detail=str(error))]
    if not cand_chunks and not os.path.isdir(anvil.region_folder(candidate, dimension)):
        diffs.append(diff(scenario, "world", "region folder", field="missing",
                          detail=f"coagulate has no {os.path.relpath(anvil.region_folder(candidate, dimension), candidate)}"))
    if on("world_chunk_set"):
        full = {k for k, c in ref_chunks.items() if _status(c) == FULL} | {k for k, c in cand_chunks.items() if _status(c) == FULL}
    else:
        full = set(ref_chunks) | set(cand_chunks)
    try:
        typed = [anvil.read_chunks(w, dimension, typed=True) for w in (reference, candidate)]
    except anvil.AnvilError as error:
        return [diff(scenario, "world", "read typed chunks", detail=str(error))]
    if dimension == "minecraft:overworld":
        diffs += _compare_bottom_padding(scenario, typed, (ref_chunks, cand_chunks))
    typed_diffs = compare_types(scenario, typed, full)
    del typed
    grouped = collections.defaultdict(list)
    for key in sorted(full):
        if key not in ref_chunks or key not in cand_chunks:
            grouped[("chunks", "missing in " + ("coagulate" if key not in cand_chunks else "java-ref"))].append(
                (key, f"{key[0]},{key[1]}", [cell(list(key), key in ref_chunks, key in cand_chunks)]))
            continue
        try:
            a, b = canonical_chunk(ref_chunks[key]), canonical_chunk(cand_chunks[key])
        except anvil.AnvilError as error:
            grouped[("chunk", "decode")].append((key, f"{key}: {error}", []))
            continue
        for field_name in sorted(set(a) | set(b)):
            if a.get(field_name) != b.get(field_name):
                general = field_name.split("/")[0] if field_name.startswith(("blocks/", "biomes/", "sections/", "light/")) else field_name
                if field_name not in a or field_name not in b:
                    general += " (only in " + ("java-ref" if field_name in a else "coagulate") + ")"
                grouped[("chunk", general)].append((key, _block_example(field_name, a.get(field_name), b.get(field_name), key),
                                                    _cells(field_name, a.get(field_name), b.get(field_name), key)))
    for (what, field_name), items in sorted(grouped.items()):
        chunks = sorted({tuple(k) for k, _, _ in items})
        diffs.append(diff(scenario, "world", what, field=field_name, count=len(chunks),
                          examples=[e for _, e, _ in items[:3]], chunks=[list(c) for c in chunks],
                          cells=[c for _, _, cells in items for c in cells]))
    diffs += typed_diffs
    diffs += compare_level(scenario, reference, candidate)
    from harness.diff import worldfiles
    diffs += worldfiles.compare_world_files(scenario, reference, candidate)
    return diffs


def _flatten(value, prefix: str = "") -> dict:
    out = {}
    if isinstance(value, dict):
        for key, inner in value.items():
            out.update(_flatten(inner, f"{prefix}{key}." if isinstance(inner, dict) else f"{prefix}{key}"))
            if isinstance(inner, dict) and not inner:
                out[f"{prefix}{key}"] = {}
    else:
        out[prefix.rstrip(".")] = value
    return out


def compare_level(scenario: str, reference: str, candidate: str) -> list:
    paths = [os.path.join(w, "level.dat") for w in (reference, candidate)]
    if not os.path.isfile(paths[1]):
        return [diff(scenario, "world", "level.dat", field="missing", detail="coagulate wrote no level.dat")]
    try:
        a, b = (anvil.read_nbt_file(p).get("Data", {}) for p in paths)
    except (anvil.AnvilError, OSError, ValueError) as error:
        return [diff(scenario, "world", "level.dat", field="read", detail=str(error))]
    volatile = LEVEL_VOLATILE if on("world_level") else set()
    fa = {k: v for k, v in _flatten(a).items() if k.split(".")[0] not in volatile}
    fb = {k: v for k, v in _flatten(b).items() if k.split(".")[0] not in volatile}
    diffs = []
    for key in sorted(set(fa) | set(fb)):
        if fa.get(key) != fb.get(key):
            diffs.append(diff(scenario, "world", "level.dat", field=key,
                              java=json.dumps(fa.get(key), default=str)[:200],
                              coagulate=json.dumps(fb.get(key), default=str)[:200], cells=[cell("", fa.get(key), fb.get(key))]))
    return diffs
