"""Comparison of every saved-world file that worlddiff's chunk and level.dat comparison does not cover:
data files (NBT, with their tag types), player files (NBT and JSON, with JSON key order), the entities and
poi region folders and the block regions of every dimension other than the overworld, empty folders and any
other file (by bytes). Both servers must write the same set of files. Standard library only.
"""

from datetime import datetime
import gzip
import json
import os
import re
import stat
import zlib

from harness.diff import anvil
from harness.diff.canon import on
from harness.diff.records import cell, diff
from harness.joinkit.wire import DecodeError, Tag
from harness.suite.records import finite_number

SKIPPED = {"session.lock", "level.dat"}
LEVEL_VOLATILE = {("Data", "LastPlayed"), ("Data", "Time")}
CHUNK_VOLATILE = {"LastUpdate", "InhabitedTime"}
WEATHER_TIMERS = {("data", "rain_time"), ("data", "thunder_time")}
ADVANCEMENTS_FILE = re.compile(r"^players/advancements/[^/]+\.json$")
ADVANCEMENT_TIME = re.compile(r'^"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4}"$')
PLAYER_FILE = re.compile(r"^players/data/[^/]+\.dat(_old)?$")
PLAYER_WARNING_TICKS = ("warden_spawn_tracker", "ticks_since_last_warning")
RECIPE_BOOK_SETS = (("recipeBook", "recipes"), ("recipeBook", "toBeDisplayed"))
STAT_TICK_COUNTERS = {"minecraft:play_time", "minecraft:total_world_time", "minecraft:time_since_death",
                      "minecraft:time_since_rest"}
CHUNK_TICKETS = re.compile(r"^dimensions/[^/]+/[^/]+/data/minecraft/chunk_tickets\.dat$")
STATS_FILE = re.compile(r"^players/stats/[^/]+\.json$")
REGION_FOLDER = re.compile(r"dimensions/[^/]+/[^/]+/(region|entities|poi)")
EXTERNAL_CHUNK = re.compile(r"^(dimensions/[^/]+/[^/]+/(?:region|entities|poi))/c\.(-?\d+)\.(-?\d+)\.mcc$")
OVERWORLD_REGION = "dimensions/minecraft/overworld/region/"

# Paths are tuples of components: a str is a compound or object key, an int a list index, and a tuple a
# property or a grouping (("element",), ("length",), ("keys",), ("bytes",), ("chunk", x, z), and (key,
# position) for a repeated JSON key). So a key that contains "." or "[" can never look like a nested path.
ELEMENT, LENGTH, KEYS = ("element",), ("length",), ("keys",)


def listing(world: str) -> tuple[set, set]:
    files, folders = set(), set()
    pending = [""]
    while pending:
        relative = pending.pop()
        root = os.path.join(world, relative) if relative else world
        try:
            if not stat.S_ISDIR(os.lstat(root).st_mode):
                raise ValueError(f"{relative or '.'}: expected a directory without links")
            with os.scandir(root) as entries:
                for entry in entries:
                    name = os.path.join(relative, entry.name)
                    mode = entry.stat(follow_symlinks=False).st_mode
                    if stat.S_ISDIR(mode):
                        folders.add(name)
                        pending.append(name)
                    elif stat.S_ISREG(mode):
                        files.add(name)
                    else:
                        raise ValueError(f"{name}: link or special file in saved world")
        except OSError as error:
            path = os.path.relpath(error.filename or root, world)
            raise ValueError(f"{path}: {type(error).__name__}: {error.strerror or error}") from None
    return files, folders


def read_failure(scenario, lane, world, error):
    detail = str(error).replace(os.path.join(world, ""), "")
    return diff(scenario, "world", "read", field=lane, detail=detail)


def scan_worlds(scenario, reference, candidate):
    files, errors = [], []
    for lane, world in (("java-ref", reference), ("coagulate", candidate)):
        try:
            files.append(listing(world))
        except ValueError as error:
            errors.append(read_failure(scenario, lane, world, error))
    return files, errors


def flatten_tag(tag: Tag, path: tuple = ()) -> dict:
    """path -> 'type:value' for every leaf of a typed NBT tag, plus the key order of every compound
    (vanilla writes a CompoundTag's HashMap order, so the saved bytes follow it); list elements keep their
    index and the list its element type."""
    if tag.type == "compound":
        out = {path + (KEYS,): list(tag.value)} if tag.value else {path: "compound:{}"}
        for key, inner in tag.value.items():
            out.update(flatten_tag(inner, path + (key,)))
        return out
    if tag.type == "list":
        out = {path + (ELEMENT,): tag.element, path + (LENGTH,): len(tag.value)}
        for index, inner in enumerate(tag.value):
            out.update(flatten_tag(inner, path + (index,)))
        return out
    return {path: f"{tag.type}:{json.dumps(tag.value)}"}


def flatten_chunk(tag: Tag) -> dict:
    flat = flatten_tag(tag)
    if on("world_volatile"):
        for name in CHUNK_VOLATILE:
            if flat.get((name,), "").startswith("long:"):
                flat[(name,)] = "long:<time>"
    return flat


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
        match = EXTERNAL_CHUNK.fullmatch(name)
        if not match:
            continue
        cx, cz = int(match.group(2)), int(match.group(3))
        if name != f"{match.group(1)}/c.{cx}.{cz}.mcc":
            continue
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
            root = anvil.read_named_nbt(data, typed=True)
            if relative == "level.dat" and ("Data" not in root.value or root.value["Data"].type != "compound"):
                raise ValueError("level.dat: missing Data compound")
            flat = flatten_tag(root)
        except (OSError, EOFError, zlib.error, DecodeError, anvil.AnvilError) as error:
            raise ValueError(f"{relative}: {error}") from None
        return normalise_data(relative, flat)
    if relative.endswith(".json"):
        try:
            value = json.loads(data.decode("utf-8"), object_pairs_hook=JsonObject,
                               parse_float=finite_number, parse_constant=finite_number)
            return normalise_json(relative, flatten_json(value, stats=bool(STATS_FILE.match(relative))))
        except (ValueError, RecursionError) as error:
            raise ValueError(f"{relative}: {error}") from None
    folder, _, name = relative.rpartition("/")
    region = REGION_FOLDER.fullmatch(folder)
    if region and anvil.region_coordinates(name) is not None:
        try:
            chunks = anvil.read_region(path, typed=True)
        except (anvil.AnvilError, OSError) as error:
            raise ValueError(f"{relative}: {error}") from None
        flatten = flatten_chunk if region[1] == "region" else flatten_tag
        flat = {}
        for (cx, cz), tag in sorted(chunks.items()):
            for key, value in flatten(tag).items():
                flat[(("chunk", cx, cz),) + key] = value
        if region[1] != "entities":
            return flat
        if on("entity_uuids"):
            flat = aliased_entity_uuids(flat)
        return sorted_attribute_lists(flat, entities=True) if on("saved_attribute_order") else flat
    return {(("bytes",),): data.hex()}


def aliased_entity_uuids(flat: dict) -> dict:
    """Rule entity_uuids: the UUID of each saved entity (also a passenger) as <uN> by first appearance."""
    seen: dict = {}
    out = {}
    for key, value in flat.items():
        if (len(key) >= 4 and key[1] == "Entities" and isinstance(key[2], int) and key[-1] == "UUID"
                and all(p == "Passengers" or isinstance(p, int) for p in key[3:-1])
                and isinstance(value, str) and value.startswith("int_array:[") and value.count(",") == 3):
            value = "int_array:" + seen.setdefault(value, f"<u{len(seen) + 1}>")
        out[key] = value
    return out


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


def _attribute_prefixes(flat: dict, entities: bool) -> set:
    """The paths of the 'attributes' lists of a player file (at its root) or of the saved entities of an
    entities region (an entity compound in Entities, also as a passenger)."""
    out = set()
    for key in flat:
        for i, part in enumerate(key):
            if part != "attributes" or i + 1 >= len(key) or not isinstance(key[i + 1], int):
                continue
            prefix = key[:i + 1]
            if not entities and prefix == ("attributes",):
                out.add(prefix)
            elif entities and len(prefix) >= 4 and prefix[1] == "Entities" and isinstance(prefix[2], int) \
                    and all(p == "Passengers" or isinstance(p, int) for p in prefix[3:-1]):
                out.add(prefix)
    return out


MODIFIER_FIELDS = {"id": "string:", "amount": "double:", "operation": "string:"}


def _attribute_list_valid(flat: dict, prefix: tuple) -> bool:
    """Every element is an attribute compound: a string id, a double base, optionally a list of modifier
    compounds (string id, double amount, string operation), nothing else; the ids are distinct."""
    if flat.get(prefix + (ELEMENT,)) != "compound":
        return False
    count = flat.get(prefix + (LENGTH,), 0)
    seen = set()
    for key, value in flat.items():
        if key[:len(prefix)] != prefix or len(key) <= len(prefix) + 1 or not isinstance(key[len(prefix)], int):
            continue
        rest = key[len(prefix) + 1:]
        if rest == (KEYS,) or (len(rest) == 3 and rest[0] == "modifiers" and isinstance(rest[1], int)
                               and rest[2] == KEYS):
            continue
        if rest in (("id",), ("base",)):
            if not str(value).startswith("string:" if rest == ("id",) else "double:"):
                return False
        elif rest[0] == "modifiers":
            if rest[1:] == (ELEMENT,):
                if value not in ("compound", "end"):
                    return False
            elif rest[1:] == (LENGTH,):
                pass
            elif len(rest) == 3 and isinstance(rest[1], int) and rest[2] in MODIFIER_FIELDS:
                if not str(value).startswith(MODIFIER_FIELDS[rest[2]]):
                    return False
                seen.add((key[len(prefix)], rest[1], rest[2]))
            else:
                return False
        else:
            return False
    for index in range(count):
        if prefix + (index, "id") not in flat or prefix + (index, "base") not in flat:
            return False
        for modifier in range(flat.get(prefix + (index, "modifiers", LENGTH), 0)):
            if any((index, modifier, name) not in seen for name in MODIFIER_FIELDS):
                return False
    ids = [flat[prefix + (i, "id")] for i in range(count)]
    return len(set(ids)) == len(ids)


def sorted_attribute_lists(flat: dict, entities: bool = False) -> dict:
    """Rule saved_attribute_order: the attribute lists of players and saved entities as multisets, when they
    hold only valid attribute compounds with distinct ids."""
    for prefix in sorted(_attribute_prefixes(flat, entities), key=len, reverse=True):
        if _attribute_list_valid(flat, prefix):
            flat = sorted_list(flat, prefix)
    return flat


def valid_criterion_time(value):
    if not isinstance(value, str) or not value.isascii() or not ADVANCEMENT_TIME.fullmatch(value):
        return False
    try:
        datetime.strptime(value[1:-1], "%Y-%m-%d %H:%M:%S %z")
    except ValueError:
        return False
    return True


def normalise_json(relative: str, flat: dict) -> dict:
    """The rules for saved JSON files (canon.RULES)."""
    if ADVANCEMENTS_FILE.match(relative) and on("advancement_file_times"):
        # Only <advancement>.criteria.<criterion> holds a criterion time.
        flat = {k: "<time>" if len(k) == 3 and k[1] == "criteria" and isinstance(k[0], str) and isinstance(k[2], str)
                and valid_criterion_time(v) else v for k, v in flat.items()}
    if STATS_FILE.match(relative) and on("player_tick_counters"):
        flat = {k: v for k, v in flat.items()
                if not (len(k) == 3 and k[:2] == ("stats", "minecraft:custom") and k[2] in STAT_TICK_COUNTERS
                        and isinstance(v, str) and re.fullmatch(r"\d+", v))}
    return flat


def normalise_data(relative: str, flat: dict) -> dict:
    """The rules for saved data files (canon.RULES)."""
    if relative == "data/minecraft/game_rules.dat" and on("unordered_saved_game_rules"):
        keys = flat.get(("data", KEYS))
        if isinstance(keys, list):
            flat = flat | {("data", KEYS): sorted(keys)}
    if PLAYER_FILE.match(relative) and on("saved_attribute_order"):
        flat = sorted_attribute_lists(flat)
    if PLAYER_FILE.match(relative) and on("player_tick_counters"):
        flat = {k: v for k, v in flat.items() if not (k == PLAYER_WARNING_TICKS and str(v).startswith("int:"))}
    if PLAYER_FILE.match(relative) and on("saved_recipe_book_order"):
        for prefix in RECIPE_BOOK_SETS:
            flat = sorted_list(flat, prefix)
    if relative == "level.dat_old" and on("level_dat_old"):
        return {}
    if relative in ("level.dat", "level.dat_old") and on("world_level"):
        flat = {k: "long:<time>" if k in LEVEL_VOLATILE and v.startswith("long:") else v
                for k, v in flat.items()}
    if relative == "data/minecraft/weather.dat" and on("weather_timers"):
        flat = {k: v for k, v in flat.items() if k not in WEATHER_TIMERS}
    if relative == "data/minecraft/world_clocks.dat" and on("world_clock_ticks"):
        flat = {k: v for k, v in flat.items() if not (len(k) == 3 and k[0] == "data" and k[2] == "total_ticks")}
    if CHUNK_TICKETS.match(relative) and on("unordered_chunk_tickets"):
        flat = sorted_list(flat, ("data", "tickets"))
    return flat


def json_path(path: tuple) -> list:
    return [list(c) if isinstance(c, tuple) else c for c in path]


def compare_world_files(scenario: str, reference: str, candidate: str, *, files=None, counts=None) -> list:
    if files is None:
        files, errors = scan_worlds(scenario, reference, candidate)
        if errors:
            return errors
    # The overworld block regions (and the external chunks they refer to) belong to worlddiff's chunk
    # comparison; only files that its reader really reads are left out here.
    owned = [{n for n in f if n.startswith(OVERWORLD_REGION)
              and anvil.region_coordinates(n[len(OVERWORLD_REGION):]) is not None} for f, _ in files]
    covered = []
    for lane, world, (names, _) in zip(("java-ref", "coagulate"), (reference, candidate), files):
        try:
            covered.append(covered_external_chunks(world, names))
        except (anvil.AnvilError, OSError) as error:
            return [read_failure(scenario, lane, world, error)]
    skipped = [SKIPPED | owned[i] | {n for n in covered[i] if n.startswith(OVERWORLD_REGION)} for i in (0, 1)]
    diffs = []
    for kind, index in (("file", 0), ("folder", 1)):
        a, b = files[0][index], files[1][index]
        for name in sorted(a ^ b):
            if kind == "file" and (name in skipped[0] or name in skipped[1]):
                continue
            if counts is not None:
                counts.world += 1
            side = "coagulate" if name in a else "java-ref"
            diffs.append(diff(scenario, "world", f"{kind} {name}", field=f"missing in {side}",
                              cells=[cell([name], name in a, name in b)]))
    for name in sorted(files[0][0] & files[1][0]):
        if name in covered[0] or name in covered[1]:
            if (name in covered[0]) != (name in covered[1]):
                side = "coagulate" if name in covered[0] else "java-ref"
                try:
                    values = ["external chunk" if name in owned_files else read_file(world, name)[(("bytes",),)]
                              for world, owned_files in zip((reference, candidate), covered)]
                except (OSError, ValueError) as error:
                    diffs.append(diff(scenario, "world", f"file {name}", field=f"read {side}", detail=str(error)))
                    continue
                if counts is not None:
                    counts.world += 1
                diffs.append(diff(scenario, "world", f"file {name}", field=f"orphan in {side}",
                                  cells=[cell([name], *values)]))
            continue
        if name in skipped[0] or name in skipped[1]:
            continue
        try:
            a = read_file(reference, name)
        except (OSError, ValueError) as error:
            diffs.append(diff(scenario, "world", f"file {name}", field="read java-ref", detail=str(error)))
            continue
        try:
            b = read_file(candidate, name)
        except (OSError, ValueError) as error:
            diffs.append(diff(scenario, "world", f"file {name}", field="read coagulate", detail=str(error)))
            continue
        keys = a.keys() | b.keys()
        if counts is not None:
            counts.world += len(keys)
        changed = sorted((key for key in keys if a.get(key) != b.get(key)), key=lambda k: json.dumps(json_path(k)))
        if changed:
            diffs.append(diff(scenario, "world", f"file {name}", field="content", count=len(changed),
                              examples=[f"{json.dumps(json_path(k))}: {str(a.get(k))[:80]} vs {str(b.get(k))[:80]}"
                                        for k in changed[:3]],
                              cells=[cell([name, json_path(k)], a.get(k), b.get(k), show=True) for k in changed]))
    return diffs
