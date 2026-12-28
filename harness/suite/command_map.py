"""Generate command paths and candidate arguments for isolated lab worlds."""

import json
import re

from .records import read_json
from . import data_map, matrix

VARIANTS = ("execute", "redirect", "unavailable")
NO_REDIRECT = (1 << 32) - 1
SAMPLES = {
    "angle": "0", "block_pos": "8 65 8", "block_predicate": "minecraft:stone", "block_state": "minecraft:stone",
    "bool": "true", "column_pos": "8 8", "component": '"probe"',
    "context_float_provider": '{type:"minecraft:constant",value:1.0f}',
    "context_int_provider": '{type:"minecraft:constant",value:1}',
    "dialog": "minecraft:custom_options", "dimension": "minecraft:overworld",
    "entity": "Probe", "entity_anchor": "feet", "feature": "minecraft:oak", "float_range": "1..2",
    "function": "suite:probe", "game_profile": "Probe", "gamemode": "survival", "greedy_string": "probe",
    "heightmap": "world_surface", "hex_color": "112233", "int_range": "1..2",
    "item_predicate": "minecraft:stone", "item_slot": "hotbar.0", "item_stack": "minecraft:stone",
    "loot_modifier": "[]", "loot_predicate": '{type:"minecraft:random_chance",chance:1.0f}',
    "loot_table": "minecraft:chests/simple_dungeon", "message": "probe", "nbt_compound_tag": "{probe:1}",
    "nbt_path": "probe", "nbt_tag": "1", "objective": "probe", "objective_criteria": "dummy", "operation": "=",
    "particle": "minecraft:flame", "quoted_string": '"probe"', "resource_location": "suite:probe",
    "rotation": "0 0", "score_holder": "Probe", "scoreboard_slot": "sidebar", "slot_source": "hotbar.0",
    "style": '{color:"red"}', "swing_animation": "whack", "swizzle": "xz", "team": "probe",
    "team_color": "red", "template_mirror": "none", "template_rotation": "none",
    "uuid": "00000000-0000-4000-8000-000000000001", "vec2": "8 8", "vec3": "8 65 8", "word": "probe",
}


def argument_value(parser, properties, resources):
    if parser in ("integer", "double", "float", "time", "long"):
        return str(min(properties.get("max", float("inf")), max(1, properties.get("min", 1))))
    if parser in ("resource", "resource_selector", "resource_or_tag"):
        return resources[properties["registry"]]
    if parser not in SAMPLES:
        raise ValueError(f"No command argument for {parser}")
    return SAMPLES[parser]


def command_classes(roots):
    source = data_map.SOURCE
    files = {p.stem: p for folder in ("server/commands", "gametest/framework")
             for p in (source / folder).rglob("*.java")}
    registered = re.findall(r"(\w+)\.register\(dispatcher", (source / "commands/Commands.java").read_text())
    classes = {}
    for owner in registered:
        text = files[owner].read_text()
        names = re.findall(r'\.register\(\s*(?:Commands\.)?literal\(\s*"([\w-]+)"', text)
        for name in names:
            if name in roots:
                classes[name] = owner
        implicit = re.sub("Commands?$", "", owner).lower()
        if implicit in roots and f'literal("{implicit}")' in text:
            classes[implicit] = owner
    if set(classes) != set(roots):
        raise ValueError(f"Unmapped command classes: {sorted(set(roots) - classes.keys())}")
    return classes


def resources(registries):
    kinds, starts, entries = matrix.generated_tables("data_pack_data.blood", "KIND", "KIND_START", "ID")
    result = {"minecraft:" + key: entries[starts[i]] for i, key in enumerate(kinds) if starts[i] < starts[i + 1]}
    result.update({"minecraft:" + key: "minecraft:" + values[0] for key, values in registries.items() if values})
    return result


def check_redirect(path, node, target, roots):
    redirect = node.get("redirect")
    if path in (("execute", "run"), ("return", "run")) and redirect is None:
        redirect = []
    if redirect is None:
        expected = NO_REDIRECT
    elif redirect == []:
        expected = 0
    elif isinstance(redirect, list) and len(redirect) == 1 and redirect[0] in roots:
        expected = roots[redirect[0]]
    else:
        raise ValueError(f"Invalid command redirect at {path}")
    if target != expected:
        raise ValueError(f"Wrong command redirect at {path}")


def permission(node):
    if node["type"] == "root" and "permissions" not in node:
        return 0
    rule = node.get("permissions")
    if rule == {"type": "minecraft:always_pass"}:
        return 0
    for level, name in enumerate(("moderators", "gamemasters", "admins", "owners"), 1):
        if rule == {"type": "minecraft:require", "permission": {"type": "minecraft:command_level", "level": name}}:
            return level
    raise ValueError(f"Invalid command permission: {rule}")


def check_metadata(nodes, levels, source):
    properties, suggestions = [], []
    for index, node in enumerate(nodes):
        if permission(node) != levels[index]:
            raise ValueError(f"Wrong command permission at {index}")
        arg = {k: v for k, v in node.get("argument", {}).items() if k != "type"}
        properties.append(json.dumps(arg, sort_keys=True, separators=(",", ":")) if arg else "")
        suggestion = node.get("custom_suggestion")
        suggestions.append(json.dumps(suggestion, sort_keys=True, separators=(",", ":")) if suggestion else "")
    for key, values in (("NODE_PROPERTIES", properties), ("NODE_SUGGESTION", suggestions)):
        matrix.check_string_table(source, key, values, 4)


def paths(registries):
    kinds, names, executable, redirects, starts, children, parsers, gated = matrix.generated_tables(
        "command_data.blood", "NODE_KIND", "NODE_NAME", "NODE_EXECUTABLE", "NODE_REDIRECT",
        "NODE_CHILD_START", "NODE_CHILD", "NODE_PARSER", "NODE_NOT_SENT")
    report = matrix.CACHE / "datagen/26.4.1/generated/reports/commands.json"
    root = read_json(report.read_text())
    levels, = matrix.generated_tables("command_data.blood", "NODE_PERMISSION")
    if (not names or any(len(table) != len(names) for table in (kinds, executable, redirects, parsers, gated, levels))
            or len(starts) != len(names) + 1 or starts[0] != 0 or starts[-1] != len(children)
            or starts != sorted(starts) or any(not 0 < child < len(names) for child in children)):
        raise ValueError("Invalid generated command table dimensions")
    owners = command_classes(root["children"])
    roots = {names[i]: i for i in children[starts[0]:starts[1]]}
    keys = resources(registries)
    nodes = [None] * len(names)

    def walk(index, node, path, tokens, hidden):
        if nodes[index] is not None or node["type"] != ("root", "literal", "argument")[kinds[index]]:
            raise ValueError(f"Invalid command node: {index}")
        nodes[index] = node
        hidden = hidden or bool(gated[index])
        if index:
            value = names[index]
            if kinds[index] == 2:
                spec = node["argument"]
                parser = registries["command_argument_type"][parsers[index]]
                if spec["type"] != "minecraft:" + parser:
                    raise ValueError(f"Wrong parser at {index}")
                value = argument_value(parser, spec, keys)
            path = (*path, names[index])
            tokens = (*tokens, value)
        if bool(executable[index]) != node.get("executable", False):
            raise ValueError(f"Wrong executable flag at {index}")
        check_redirect(path, node, redirects[index], roots)
        endings = []
        if executable[index]:
            endings.append(("execute", ()))
        if redirects[index] != NO_REDIRECT:
            target = names[redirects[index]]
            suffix = {"": ("list",), "execute": ("run", "list"), "msg": ("Probe", "probe"),
                      "teammsg": ("probe",), "teleport": ("Probe", "8 65 8"), "experience": ("query", "Probe", "points")}
            endings.append(("redirect", suffix[target]))
        for mode, suffix in endings:
            yield index, mode, path[0], owners[path[0]], {
                "command": " ".join(tokens + suffix), "path": list(path), "node": index,
                "isolated": True, "available": not hidden}
        descendants = children[starts[index]:starts[index + 1]]
        branches = node.get("children", {})
        if sorted(names[i] for i in descendants) != sorted(branches):
            raise ValueError(f"Wrong children at {index}")
        for child in descendants:
            yield from walk(child, branches[names[child]], path, tokens, hidden)

    rows = list(walk(0, root, (), (), False))
    if None in nodes:
        raise ValueError("Disconnected command nodes")
    check_metadata(nodes, levels, (matrix.HARNESS.parent / "pkg/vanilla/command_data.blood").read_text())
    yield from rows
