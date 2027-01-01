"""Comparison of two saved worlds (reference and candidate) by NBT, never by raw region bytes.
Standard library only.

Every chunk (any status), every key and every palette entry is compared exactly, because vanilla
writes them the same in each run (prove_rules.py). Only these normalisations exist (canon.RULES):
  world_volatile    ignore only long values of chunk LastUpdate and InhabitedTime
  world_level       ignore only long values of level.dat Data.LastPlayed and Data.Time
Differences are grouped per field, with up to 3 examples.
"""

import collections
import json
import os

from harness.diff import anvil, worldfiles
from harness.diff.canon import on
from harness.diff.records import cell, diff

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
FULL = "minecraft:full"


def _status(chunk: dict) -> str:
    return chunk.get("status", chunk.get("Status", ""))


def canonical_chunk(chunk: dict) -> dict:
    """A flat {field: value} form of a chunk; values are comparable with ==."""
    out = {}
    for key, value in chunk.items():
        if key in worldfiles.CHUNK_VOLATILE and on("world_volatile"):
            continue
        if key == "sections":
            # The section list itself: every Y in file order, so a changed, missing or repeated section
            # shows even when the sections have no other field.
            if not isinstance(value, list) or any(not isinstance(s, dict) or type(s.get("Y")) is not int for s in value):
                raise anvil.AnvilError("expected a section list with integer Y coordinates")
            heights = [section["Y"] for section in value]
            if len(set(heights)) != len(heights):
                raise anvil.AnvilError("duplicate section Y")
            out["sections/Y"] = heights
            for section in value:
                y = section.get("Y")
                for skey, svalue in section.items():
                    if skey == "Y":
                        continue
                    if skey == "block_states":
                        out[f"block_encoding/{y}"] = svalue
                        states = anvil.unpack_palette(svalue, 4096, 4)
                        if len(svalue["palette"]) == 1:
                            out[f"blocks/{y}"] = [full_state(states[0])] * len(states)
                        else:
                            names = {id(entry): full_state(entry) for entry in svalue["palette"]}
                            out[f"blocks/{y}"] = [names[id(state)] for state in states]
                    elif skey == "biomes":
                        out[f"biome_encoding/{y}"] = svalue
                        out[f"biomes/{y}"] = anvil.unpack_palette(svalue, anvil.biome_entries(svalue), 1)
                    elif skey in ("SkyLight", "BlockLight"):
                        out[f"light/{y}/{skey}"] = svalue
                    else:
                        out[f"sections/{y}/{skey}"] = svalue
        elif key in CHUNK_LISTS:
            if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
                raise anvil.AnvilError(f"expected {key} to be a list of compounds")
            if key == "block_ticks" and on("random_place_delay"):
                value = [dict(v, t="<random>") if v.get("i") in RANDOM_DELAY_BLOCKS else v for v in value]
            items = [json.dumps(v, sort_keys=True) for v in value]
            out[key] = sorted(items) if on("unordered_chunk_lists") else items
        elif key == "Heightmaps":
            if not isinstance(value, dict):
                raise anvil.AnvilError("expected Heightmaps to be a compound")
            for name, data in value.items():
                out[f"Heightmaps/{name}"] = data
        else:
            out[key] = value
    return out


CHUNK_LISTS = ("block_entities", "block_ticks", "fluid_ticks")
# FireBlock.onPlace schedules its tick 30 + Level.random.nextInt(10) ticks later; Level.random is unseeded.
RANDOM_DELAY_BLOCKS = frozenset({"minecraft:fire"})


def _random_delays(flat: dict) -> dict:
    out = dict(flat)
    for path, value in flat.items():
        if (len(path) == 3 and path[0] == "block_ticks" and path[2] == "i"
                and value in {f'string:"{name}"' for name in RANDOM_DELAY_BLOCKS}
                and str(flat.get(path[:2] + ("t",), "")).startswith("int:")):
            out[path[:2] + ("t",)] = "int:<random>"
    return out


def tag_types(tag) -> dict:
    """path -> typed value ('type:value', or ('list of <type>', length) for a list) at each exact path of a
    chunk. With rule unordered_chunk_lists the entries of the block entity and tick lists are first put in
    the order of their typed content, as the value comparison does."""
    flat = worldfiles.flatten_chunk(tag)
    if on("random_place_delay"):
        flat = _random_delays(flat)
    if on("unordered_chunk_lists"):
        for name in CHUNK_LISTS:
            flat = worldfiles.sorted_list(flat, (name,))
    out = {}
    for path, value in flat.items():
        if path and path[-1] == worldfiles.ELEMENT:
            out[path] = ("list of " + value, flat.get(path[:-1] + (worldfiles.LENGTH,), 0))
        elif path and path[-1] == worldfiles.KEYS:
            out[path] = "keys:" + json.dumps(value)
        elif isinstance(value, str) and ":" in value:
            out[path] = value
    return out


def _validate_arrays(chunk):
    heights = chunk.value.get("Heightmaps")
    if heights and heights.type == "compound":
        for name, data in heights.value.items():
            if data.type != "long_array":
                raise anvil.AnvilError(f"expected a long array at Heightmaps/{name}, got {data.type}")
    sections = chunk.value.get("sections")
    if sections and sections.type == "list" and sections.element == "compound":
        for index, section in enumerate(sections.value):
            for name in ("SkyLight", "BlockLight"):
                data = section.value.get(name)
                if data and data.type != "byte_array":
                    raise anvil.AnvilError(f"expected a byte array at sections/{index}/{name}, got {data.type}")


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


def compare_types(scenario: str, typed, keys: set, *, counts=None) -> list:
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
        paths = a.keys() | b.keys()
        if counts is not None:
            counts.world += len(paths)
        for path in sorted(paths, key=repr):
            if a.get(path) != b.get(path):
                place = worldfiles.json_path(path)
                general = "/".join("*" if isinstance(c, int) else c if isinstance(c, str) else c[0] for c in path)
                grouped[general].append((key, f"chunk {key[0]},{key[1]} {json.dumps(place)}: {a.get(path)} vs {b.get(path)}"[:300],
                                         cell([key[0], key[1], place], a.get(path), b.get(path), show=True)))
    return [diff(scenario, "world", "chunk typed value", field=place, count=len(items), examples=[e for _, e, _ in items[:3]],
                 chunks=[list(k) for k, _, _ in items], cells=[c for _, _, c in items])
            for place, items in sorted(grouped.items())]


def _block_example(field: str, a, b, chunk: tuple) -> str:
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
    if field.startswith("blocks/") and isinstance(a, list) and isinstance(b, list):
        y0 = int(field.split("/")[1]) * 16
        return [cell([chunk[0] * 16 + (i & 15), y0 + (i >> 8), chunk[1] * 16 + ((i >> 4) & 15)], x, y, show=True)
                for i, (x, y) in enumerate(zip(a, b)) if x != y]
    return [cell([chunk[0], chunk[1], field], a, b)]


def compare_worlds(scenario: str, reference: str, candidate: str, dimension: str = "minecraft:overworld", *, counts=None) -> list:
    files, diffs = worldfiles.scan_worlds(scenario, reference, candidate)
    if diffs:
        return diffs
    typed = []
    for lane, world, (names, _) in zip(("java-ref", "coagulate"), (reference, candidate), files):
        try:
            typed.append(anvil.read_chunks(world, dimension, typed=True, files=names))
        except (anvil.AnvilError, OSError) as error:
            return [worldfiles.read_failure(scenario, lane, world, error)]
    grouped = collections.defaultdict(list)
    invalid = set()
    for lane, chunks in zip(("java-ref", "coagulate"), typed):
        for key, chunk in chunks.items():
            try:
                _validate_arrays(chunk)
            except anvil.AnvilError as error:
                invalid.add(key)
                grouped[("chunk", "decode")].append((key, f"{lane} {key}: {error}", []))
    ref_chunks, cand_chunks = ({key: anvil.plain_value(tag) for key, tag in lane.items()} for lane in typed)
    if not cand_chunks and not os.path.isdir(anvil.region_folder(candidate, dimension)):
        diffs.append(diff(scenario, "world", "region folder", field="missing",
                          detail=f"coagulate has no {os.path.relpath(anvil.region_folder(candidate, dimension), candidate)}"))
    if on("world_chunk_set"):
        full = {k for k, c in ref_chunks.items() if _status(c) == FULL} | {k for k, c in cand_chunks.items() if _status(c) == FULL}
    else:
        full = set(ref_chunks) | set(cand_chunks)
    if dimension == "minecraft:overworld":
        if counts is not None:
            counts.world += 1
        diffs += _compare_bottom_padding(scenario, typed, (ref_chunks, cand_chunks))
    full -= invalid
    typed_diffs = compare_types(scenario, typed, full, counts=counts)
    del typed
    for key in sorted(full):
        if key not in ref_chunks or key not in cand_chunks:
            if counts is not None:
                counts.world += 1
            grouped[("chunks", "missing in " + ("coagulate" if key not in cand_chunks else "java-ref"))].append(
                (key, f"{key[0]},{key[1]}", [cell(list(key), key in ref_chunks, key in cand_chunks)]))
            continue
        decoded = []
        for lane, chunks in (("java-ref", ref_chunks), ("coagulate", cand_chunks)):
            try:
                decoded.append(canonical_chunk(chunks[key]))
            except anvil.AnvilError as error:
                grouped[("chunk", "decode")].append((key, f"{lane} {key}: {error}", []))
        if len(decoded) != 2:
            continue
        a, b = decoded
        fields = a.keys() | b.keys()
        if counts is not None:
            counts.world += len(fields)
        for field_name in sorted(fields):
            if a.get(field_name) != b.get(field_name):
                grouped_fields = ("blocks/", "block_encoding/", "biomes/", "biome_encoding/", "sections/", "light/")
                general = field_name.split("/")[0] if field_name.startswith(grouped_fields) else field_name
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
    diffs += compare_level(scenario, reference, candidate, counts=counts)
    diffs += worldfiles.compare_world_files(scenario, reference, candidate, files=files, counts=counts)
    return diffs


def compare_level(scenario: str, reference: str, candidate: str, *, counts=None) -> list:
    levels = []
    for server, folder in (("java-ref", reference), ("coagulate", candidate)):
        try:
            levels.append(worldfiles.read_file(folder, "level.dat"))
        except (OSError, ValueError) as error:
            field = "missing" if isinstance(error, FileNotFoundError) else "read"
            return [diff(scenario, "world", "level.dat", field=field, server=server, detail=str(error))]
    a, b = levels
    diffs = []
    keys = a.keys() | b.keys()
    if counts is not None:
        counts.world += len(keys)
    for key in sorted(keys, key=json.dumps):
        if a.get(key) != b.get(key):
            diffs.append(diff(scenario, "world", "level.dat", field=json.dumps(key),
                              java=str(a.get(key))[:200], coagulate=str(b.get(key))[:200],
                              cells=[cell("", a.get(key), b.get(key))]))
    return diffs
