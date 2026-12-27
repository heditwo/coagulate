"""Decoder for the clientbound commands packet of protocol 779 (26.4.1).

The layouts come from ClientboundCommandsPacket and the SerializableArgument and
SerializableCustomSuggestion stream codecs in the vanilla 26.4.1 source.
"""

import json
import os

from harness.joinkit.wire import DecodeError, Reader, Unsupported

_REPORT: dict | None = None
_REGISTRY_IDS: dict[str, dict[int, str]] = {}

_TYPE_NAMES = {0: "root", 1: "literal", 2: "argument"}

_NO_PROPERTIES = {
    "minecraft:angle", "minecraft:block_pos", "minecraft:block_predicate", "minecraft:block_state",
    "minecraft:bool", "minecraft:column_pos", "minecraft:component", "minecraft:dialog",
    "minecraft:dimension", "minecraft:entity_anchor", "minecraft:feature", "minecraft:float_range",
    "minecraft:function", "minecraft:game_profile", "minecraft:gamemode", "minecraft:greedy_string",
    "minecraft:heightmap", "minecraft:hex_color", "minecraft:int_range", "minecraft:item_predicate",
    "minecraft:item_slot", "minecraft:item_slots", "minecraft:item_stack", "minecraft:message",
    "minecraft:nbt_compound_tag", "minecraft:nbt_path", "minecraft:nbt_tag", "minecraft:objective",
    "minecraft:objective_criteria", "minecraft:operation", "minecraft:particle",
    "minecraft:quoted_string", "minecraft:resource_location", "minecraft:rotation",
    "minecraft:scoreboard_slot", "minecraft:style", "minecraft:swing_animation", "minecraft:swizzle",
    "minecraft:team", "minecraft:team_color", "minecraft:template_mirror",
    "minecraft:template_rotation", "minecraft:uuid", "minecraft:word",
}

_CONTEXT_PARSERS = {
    "minecraft:context_float_provider", "minecraft:context_int_provider", "minecraft:loot_modifier",
    "minecraft:loot_predicate", "minecraft:loot_table", "minecraft:slot_source",
}

_BOUNDS_PARSERS = {
    "minecraft:double": "double", "minecraft:float": "float", "minecraft:integer": "int",
    "minecraft:long": "long", "minecraft:time": "int",
}

_SCALAR_BOOL_PARSERS = {
    "minecraft:score_holder": "multiple", "minecraft:vec2": "center_correct",
    "minecraft:vec3": "center_correct",
}

_REGISTRY_PARSERS = {
    "minecraft:resource", "minecraft:resource_or_tag", "minecraft:resource_selector",
}

_SINGLETON_SUGGESTIONS = {
    "minecraft:ask_server", "minecraft:available_sounds", "minecraft:summonable_entities",
    "minecraft:post_effects",
}


def _report() -> dict:
    global _REPORT
    if _REPORT is None:
        for path in (os.environ.get("COAGULATE_REGISTRIES_JSON", ""), "/reports/registries.json",
                     os.path.expanduser("~/.cache/coagulate/datagen/26.4.1/generated/reports/registries.json")):
            if path and os.path.isfile(path):
                with open(path) as handle:
                    _REPORT = json.load(handle)
                return _REPORT
        raise Unsupported("vanilla registries report is missing (command argument types cannot be decoded)")
    return _REPORT


def _registry_ids(name: str) -> dict[int, str]:
    if name not in _REGISTRY_IDS:
        entries = _report().get(name, {}).get("entries")
        if not entries:
            raise Unsupported(f"registry {name} is missing from the vanilla registries report")
        _REGISTRY_IDS[name] = {int(entry["protocol_id"]): key for key, entry in entries.items()}
    return _REGISTRY_IDS[name]


def _registry_name(ids: dict[int, str], kind: str, value: int) -> str:
    name = ids.get(value)
    if name is None:
        raise DecodeError(f"unknown {kind} id {value}")
    return name


def _bounds(r: Reader, kind: str) -> dict:
    flags = r.ubyte()
    read = {"double": r.double, "float": r.float, "int": r.int, "long": r.long}[kind]
    minimum = read() if flags & 1 else None
    maximum = read() if flags & 2 else None
    return {"flags": flags, "min": minimum, "max": maximum}


def _argument_properties(r: Reader, parser: str) -> dict:
    if parser in _NO_PROPERTIES:
        return {}
    if parser in _BOUNDS_PARSERS:
        return _bounds(r, _BOUNDS_PARSERS[parser])
    if parser in _SCALAR_BOOL_PARSERS:
        return {_SCALAR_BOOL_PARSERS[parser]: r.bool()}
    if parser == "minecraft:entity":
        flags = r.ubyte()
        return {"flags": flags, "single_result": bool(flags & 1), "players_only": bool(flags & 2)}
    if parser in _REGISTRY_PARSERS:
        return {"registry": r.identifier()}
    if parser in _CONTEXT_PARSERS:
        ids = _registry_ids("minecraft:context_key_set")
        return {"context": _registry_name(ids, "context key set", r.varint())}
    if parser == "minecraft:pattern":
        pattern = r.string()
        error_message = r.optional(r.nbt)
        return {"pattern": pattern, "error_message": error_message}
    raise Unsupported(f"command argument parser {parser} is not supported by the harness")


def _suggestion(r: Reader) -> dict:
    ids = _registry_ids("minecraft:command_suggestion_type")
    kind = _registry_name(ids, "command suggestion type", r.varint())
    if kind in _SINGLETON_SUGGESTIONS:
        return {"type": kind, "properties": {}}
    if kind == "minecraft:literal":
        values = [r.string() for _ in range(r.count(1 << 16))]
        return {"type": kind, "properties": {"values": values}}
    raise Unsupported(f"command suggestion type {kind} is not supported by the harness")


def decode(r: Reader) -> dict:
    """Reads one commands packet body (after the packet id). The caller calls r.end()."""
    argument_ids = _registry_ids("minecraft:command_argument_type")
    nodes = []
    for _ in range(r.count(1 << 16)):
        flags = r.ubyte()
        kind = flags & 3
        if kind not in _TYPE_NAMES:
            raise DecodeError(f"bad command node type {kind}")
        children = [r.varint() for _ in range(r.count(1 << 16))]
        redirect = r.varint() if flags & 8 else None
        name = None
        parser = None
        properties = None
        suggestions = None
        if kind == 1:
            name = r.string()
        elif kind == 2:
            name = r.string()
            parser = _registry_name(argument_ids, "command argument type", r.varint())
            properties = _argument_properties(r, parser)
            if flags & 16:
                suggestions = _suggestion(r)
        nodes.append({"flags": flags, "children": children, "redirect": redirect, "name": name,
                      "parser": parser, "properties": properties, "suggestions": suggestions})
    root = r.varint()
    size = len(nodes)
    if not 0 <= root < size:
        raise DecodeError(f"root index {root} is outside the command tree ({size} nodes)")
    for index, node in enumerate(nodes):
        if any(not 0 <= child < size for child in node["children"]):
            raise DecodeError(f"node {index} has a child index outside the command tree")
        if node["redirect"] is not None and not 0 <= node["redirect"] < size:
            raise DecodeError(f"node {index} has a redirect index outside the command tree")
    return {"nodes": nodes, "root": root}


def _paths(nodes: list, root: int) -> dict[int, list]:
    """Path of names from the root for each node that is reachable through children."""
    paths = {}
    active = set()

    def walk(index: int, prefix: list) -> None:
        if index in active:
            raise DecodeError(f"command tree has a child cycle at node {index}")
        node = nodes[index]
        path = prefix if (node["flags"] & 3) == 0 else prefix + [node["name"]]
        paths.setdefault(index, path)
        active.add(index)
        for child in node["children"]:
            walk(child, path)
        active.remove(index)

    walk(root, [])
    return paths


def _canonical_node(index: int, nodes: list, paths: dict[int, list], unordered: bool,
                    active: set) -> dict:
    if index in active:
        raise DecodeError(f"command tree has a child cycle at node {index}")
    node = nodes[index]
    flags = node["flags"]
    kind = _TYPE_NAMES[flags & 3]
    redirect = None
    if node["redirect"] is not None:
        target = node["redirect"]
        if target not in paths:
            raise DecodeError(f"redirect target {target} is not reachable from the root")
        redirect = list(paths[target])
    out = {
        "type": kind,
        "name": node["name"],
        "executable": bool(flags & 4),
    }
    if flags & 32:
        out["restricted"] = True
    out.update({
        "parser": node["parser"],
        "properties": node["properties"],
        "suggestions": node["suggestions"],
        "redirect": redirect,
        "children": [],
    })
    active.add(index)
    children = [_canonical_node(child, nodes, paths, unordered, active) for child in node["children"]]
    active.remove(index)
    if unordered:
        children.sort(key=lambda child: (child["type"], child["name"] or ""))
    out["children"] = children
    return out


def canonical_tree(packet: dict, unordered: bool) -> object:
    """Nested JSON-serialisable tree whose children and redirects do not use node indices."""
    nodes = packet["nodes"]
    root = packet["root"]
    paths = _paths(nodes, root)
    return _canonical_node(root, nodes, paths, unordered, set())
