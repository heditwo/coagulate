"""Comparison of every saved-world file that worlddiff's chunk and level.dat comparison does not cover:
data files (NBT, with their tag types), player files (NBT and JSON, with JSON key order), the entities and
poi region folders and the block regions of every dimension other than the overworld, empty folders and any
other file (by bytes). Both servers must write the same set of files. Standard library only.
"""

import gzip
import json
import os
import re

from harness.diff import anvil
from harness.diff.canon import on
from harness.diff.records import cell, diff
from harness.joinkit.wire import DecodeError, Tag

SKIPPED = {"session.lock", "level.dat"}
LEVEL_VOLATILE = {("Data", "LastPlayed"), ("Data", "Time")}
CHUNK_VOLATILE = {"LastUpdate", "InhabitedTime"}
WEATHER_TIMERS = {("data", "rain_time"), ("data", "thunder_time")}
CHUNK_TICKETS = re.compile(r"^dimensions/[^/]+/[^/]+/data/minecraft/chunk_tickets\.dat$")
STATS_FILE = re.compile(r"^players/stats/[^/]+\.json$")
REGION_FILE = re.compile(r"^dimensions/[^/]+/[^/]+/(region|entities|poi)/r\.-?\d+\.-?\d+\.mca$")
EXTERNAL_CHUNK = re.compile(r"^(dimensions/[^/]+/[^/]+/(?:region|entities|poi))/c\.(-?\d+)\.(-?\d+)\.mcc$")
OVERWORLD_REGION = "dimensions/minecraft/overworld/region/"

# Paths are tuples of components: a str is a compound or object key, an int a list index, and a tuple a
# property or a grouping (("element",), ("length",), ("keys",), ("bytes",), ("chunk", x, z), and (key,
# position) for a repeated JSON key). So a key that contains "." or "[" can never look like a nested path.
ELEMENT, LENGTH, KEYS = ("element",), ("length",), ("keys",)


def listing(world: str) -> tuple[set, set]:
    files, folders = set(), set()
    for root, dirs, names in os.walk(world):
        relative = os.path.relpath(root, world)
        for name in dirs:
            folders.add(os.path.normpath(os.path.join(relative, name)))
        for name in names:
            files.add(os.path.normpath(os.path.join(relative, name)))
    return files, folders


def flatten_tag(tag: Tag, path: tuple = ()) -> dict:
    """path -> 'type:value' for every leaf of a typed NBT tag. Compound entries are keyed by name (their
    order in the file has no meaning); list elements keep their index and the list its element type."""
    if tag.type == "compound":
        out = {} if tag.value else {path: "compound:{}"}
        for key, inner in tag.value.items():
            out.update(flatten_tag(inner, path + (key,)))
        return out
    if tag.type == "list":
        out = {path + (ELEMENT,): tag.element, path + (LENGTH,): len(tag.value)}
        for index, inner in enumerate(tag.value):
            out.update(flatten_tag(inner, path + (index,)))
        return out
    return {path: f"{tag.type}:{json.dumps(tag.value)}"}


class JsonObject(list):
    """A JSON object as its (key, value) pairs in file order (duplicate keys kept)."""


def flatten_json(value, path: tuple = (), stats: bool = False) -> dict:
    """path -> value for every JSON leaf, plus the key order of every object (vanilla writes its JSON files
    in a fixed order). With rule unordered_stat_types, the type keys of a stats file are compared as a
    sorted list."""
    if isinstance(value, JsonObject):
        keys = [k for k, _ in value]
        if stats and path == ("stats",) and on("unordered_stat_types"):
            keys = sorted(keys)
        out = {path + (KEYS,): keys}
        for position, (key, inner) in enumerate(value):
            # A repeated key is kept apart by its position, so it cannot hide or replace another value.
            name = key if keys.count(key) == 1 else (key, position)
            out.update(flatten_json(inner, path + (name,), stats))
        return out
    if isinstance(value, list):
        out = {path + (LENGTH,): len(value)}
        for index, inner in enumerate(value):
            out.update(flatten_json(inner, path + (index,), stats))
        return out
    return {path: json.dumps(value)}


def covered_external_chunks(world: str, files: set) -> set:
    """The c.X.Z.mcc files that a region file refers to (external chunks): the chunk readers read them.
    Any other .mcc file is compared by its bytes."""
    covered = set()
    for name in files:
        match = EXTERNAL_CHUNK.match(name)
        if not match:
            continue
        cx, cz = int(match.group(2)), int(match.group(3))
        region = f"{match.group(1)}/r.{cx >> 5}.{cz >> 5}.mca"
        if region in files and (cx, cz) in anvil.external_chunks(os.path.join(world, region)):
            covered.add(name)
    return covered


def read_file(world: str, relative: str) -> dict:
    """The flattened content of one world file. Raises ValueError when the file cannot be read."""
    path = os.path.join(world, relative)
    with open(path, "rb") as handle:
        data = handle.read()
    if relative.endswith((".dat", ".dat_old")):
        try:
            if data[:2] == b"\x1f\x8b":
                data = gzip.decompress(data)
            flat = flatten_tag(anvil.read_named_nbt(data, typed=True))
        except (OSError, EOFError, DecodeError, anvil.AnvilError) as error:
            raise ValueError(f"{relative}: {error}") from None
        return normalise_data(relative, flat)
    if relative.endswith(".json"):
        try:
            value = json.loads(data.decode("utf-8"), object_pairs_hook=JsonObject)
        except (UnicodeDecodeError, ValueError) as error:
            raise ValueError(f"{relative}: {error}") from None
        return flatten_json(value, stats=bool(STATS_FILE.match(relative)))
    if REGION_FILE.match(relative):
        try:
            chunks = anvil.read_region(path, typed=True)
        except (anvil.AnvilError, OSError) as error:
            raise ValueError(f"{relative}: {error}") from None
        flat = {}
        for (cx, cz), tag in sorted(chunks.items()):
            for key, value in flatten_tag(tag).items():
                if key and key[0] in CHUNK_VOLATILE and on("world_volatile"):
                    continue
                flat[(("chunk", cx, cz),) + key] = value
        return flat
    return {(("bytes",),): data.hex()}


def sorted_list(flat: dict, prefix: tuple) -> dict:
    """The elements of the list at prefix as a multiset: elements are re-numbered in the order of their
    exact flattened content, so only the order changes."""
    elements: dict = {}
    rest = {}
    for key, value in flat.items():
        if len(key) > len(prefix) and key[:len(prefix)] == prefix and isinstance(key[len(prefix)], int):
            elements.setdefault(key[len(prefix)], []).append((key[len(prefix) + 1:], value))
        else:
            rest[key] = value
    ordered = sorted(json.dumps(sorted(items, key=json.dumps)) for items in elements.values())
    for index, text in enumerate(ordered):
        for suffix, value in json.loads(text):
            rest[prefix + (index,) + tuple(tuple(c) if isinstance(c, list) else c for c in suffix)] = value
    return rest


def normalise_data(relative: str, flat: dict) -> dict:
    """The rules for saved data files (canon.RULES)."""
    if relative == "level.dat_old" and on("level_dat_old"):
        return {}
    if relative == "level.dat_old" and on("world_level"):
        flat = {k: v for k, v in flat.items() if k not in LEVEL_VOLATILE}
    if relative == "data/minecraft/weather.dat" and on("weather_timers"):
        flat = {k: v for k, v in flat.items() if k not in WEATHER_TIMERS}
    if relative == "data/minecraft/world_clocks.dat" and on("world_clock_ticks"):
        flat = {k: v for k, v in flat.items() if not (len(k) == 3 and k[0] == "data" and k[2] == "total_ticks")}
    if CHUNK_TICKETS.match(relative) and on("unordered_chunk_tickets"):
        flat = sorted_list(flat, ("data", "tickets"))
    return flat


def _jsonable(path: tuple) -> list:
    return [list(c) if isinstance(c, tuple) else c for c in path]


def compare_world_files(scenario: str, reference: str, candidate: str) -> list:
    files = [listing(reference), listing(candidate)]
    # The overworld block regions (and the external chunks they refer to) belong to worlddiff's chunk
    # comparison; only files that its reader really reads are left out here.
    owned = [{n for n in f if n.startswith(OVERWORLD_REGION) and REGION_FILE.match(n)} for f, _ in files]
    covered = [covered_external_chunks(w, f) for w, (f, _) in zip((reference, candidate), files)]
    skipped = [SKIPPED | owned[i] | {n for n in covered[i] if n.startswith(OVERWORLD_REGION)} for i in (0, 1)]
    readers = [covered[i] - skipped[i] for i in (0, 1)]
    diffs = []
    for kind, index in (("file", 0), ("folder", 1)):
        a, b = files[0][index], files[1][index]
        for name in sorted(a ^ b):
            if kind == "file" and (name in skipped[0] or name in skipped[1]):
                continue
            side = "coagulate" if name in a else "java-ref"
            diffs.append(diff(scenario, "world", f"{kind} {name}", field=f"missing in {side}",
                              cells=[cell([name], name in a, name in b)]))
    for name in sorted(files[0][0] & files[1][0]):
        if name in skipped[0] or name in skipped[1] or name in readers[0] or name in readers[1]:
            continue
        try:
            a = read_file(reference, name)
        except ValueError as error:
            diffs.append(diff(scenario, "world", f"file {name}", field="read java-ref", detail=str(error)))
            continue
        try:
            b = read_file(candidate, name)
        except ValueError as error:
            diffs.append(diff(scenario, "world", f"file {name}", field="read coagulate", detail=str(error)))
            continue
        changed = sorted((key for key in set(a) | set(b) if a.get(key) != b.get(key)), key=lambda k: json.dumps(_jsonable(k)))
        if changed:
            diffs.append(diff(scenario, "world", f"file {name}", field="content", count=len(changed),
                              examples=[f"{json.dumps(_jsonable(k))}: {str(a.get(k))[:80]} vs {str(b.get(k))[:80]}"
                                        for k in changed[:3]],
                              cells=[cell([name, _jsonable(k)], a.get(k), b.get(k), show=True) for k in changed]))
    return diffs
