"""Read vanilla data pack probe inputs in generated registry order."""

import ast
import json
import re

from .records import read_json
from . import matrix

DATA = matrix.CACHE / "datagen/26.4.1/generated/data/minecraft"
SOURCE = matrix.CACHE / "decompiled/src/net/minecraft"


def pack_bytes(source):
    result = bytearray()
    chunks = re.finditer(r'^const TEXT_(\d+): \[u8; (\d+)\] = (b".*")$', source, re.M)
    for index, match in enumerate(chunks):
        data = ast.literal_eval(match[3])
        if int(match[1]) != index or len(data) != int(match[2]):
            raise ValueError("Invalid generated data pack chunk")
        result.extend(data)
    return result


def generated_entries(kind):
    filename = "data_pack_data.blood"
    kinds, starts, ids, offsets, ends = matrix.generated_tables(filename, "KIND", "KIND_START", "ID", "START", "END")
    data = pack_bytes((matrix.HARNESS.parent / "pkg/vanilla" / filename).read_text())
    if (len(ids) != len(offsets) or len(ids) != len(ends) or not data or not ends
            or offsets != [0, *ends[:-1]] or ends[-1] != len(data)
            or any(a >= b for a, b in zip(offsets, ends))):
        raise ValueError("Invalid generated data pack offsets")
    index = kinds.index(kind)
    for i in range(starts[index], starts[index + 1]):
        yield ids[i], data[offsets[i]:ends[i]]


def definitions(kind):
    entries = list(generated_entries(kind))
    names = [name for name, _ in entries]
    directory = DATA / kind
    files = {"minecraft:" + path.relative_to(directory).with_suffix("").as_posix(): path
             for path in directory.rglob("*.json")}
    if not names or len(set(names)) != len(names) or set(names) != set(files):
        raise ValueError(f"Incomplete or stale {kind} data pack")
    for entry, expected in entries:
        value = read_json(files[entry].read_text())
        if not isinstance(value, dict) or not value:
            raise ValueError(f"Invalid {kind} definition: {entry}")
        if json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode() != expected:
            raise ValueError(f"Stale {kind} definition: {entry}")
        yield entry, value


def loot_tables():
    for entry, definition in definitions("loot_table"):
        context = definition.get("type")
        if not isinstance(context, str) or not context.startswith("minecraft:"):
            raise ValueError(f"Missing loot context: {entry}")
        yield entry, context, definition.get("random_sequence")


def pack_format():
    source = (matrix.HARNESS.parent / "pkg/vanilla/version_data.blood").read_text()
    version = dict(re.findall(r"^pub const DATA_PACK_FORMAT_(MAJOR|MINOR): u32 = (\d+)$", source, re.M))
    if version.keys() != {"MAJOR", "MINOR"}:
        raise ValueError("Missing data pack format")
    return [int(version["MAJOR"]), int(version["MINOR"])]


def pack_metadata(description, version):
    return {"pack": {"description": description, "min_format": version, "max_format": version}}


def trigger_pack(name):
    if not re.fullmatch(r"[a-z0-9_]+", name):
        raise ValueError("Invalid trigger name")
    return {
        "pack.mcmeta": pack_metadata("Suite trigger probe", pack_format()),
        f"data/suite/advancement/{name}.json": {"criteria": {"probe": {"trigger": "minecraft:" + name}}},
    }


def trigger_cases(types):
    source = (SOURCE / "advancements/triggers/CriteriaTriggers.java").read_text()
    pairs = re.findall(r'register\(\s*"(\w+)",\s*new (\w+)\(', source)
    classes = dict(pairs)
    if not types or len(pairs) != len(types) or len(classes) != len(types) or set(classes) != set(types):
        raise ValueError("Trigger classes do not match the registry")
    by_trigger = {"minecraft:" + name: [] for name in types}
    for entry, definition in definitions("advancement"):
        criteria = definition.get("criteria")
        if not isinstance(criteria, dict) or not criteria:
            raise ValueError(f"Missing criteria: {entry}")
        for name, criterion in sorted(criteria.items()):
            trigger = criterion["trigger"]
            if trigger not in by_trigger:
                raise ValueError(f"Unregistered trigger: {trigger}")
            by_trigger[trigger].append({"advancement": entry, "criterion": name,
                                        "conditions": criterion.get("conditions", {})})
    for name in types:
        cases = by_trigger["minecraft:" + name]
        if not cases:
            yield name, classes[name], None
        for case in cases:
            yield name, classes[name], case
