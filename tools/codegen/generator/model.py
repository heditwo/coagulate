"""The data model: data generator reports, vanilla captures and extractor output."""

import json
import os

from .commands import argument_properties, commands_body
from .common import check, list_json, load_json, NONE16, NONE32, short_name, sort_key
from .nbt import read_nbt, TAG_COMPOUND, write_payload
from .trace import parse_commands, parse_registry_body
from .wire import varint, wire_string


# Order of the Registry Data packets that a vanilla 26.4 server sends (research/19, section 4).
SYNCED_REGISTRIES = [
    "worldgen/biome", "chat_type", "trim_pattern", "trim_material", "wolf_variant",
    "wolf_sound_variant", "pig_variant", "pig_sound_variant", "frog_variant", "cat_variant",
    "cat_sound_variant", "cow_variant", "cow_sound_variant", "chicken_variant",
    "chicken_sound_variant", "zombie_nautilus_variant", "painting_variant",
    "sulfur_cube_archetype", "dimension_type", "damage_type", "banner_pattern", "enchantment",
    "jukebox_song", "instrument", "test_environment", "test_instance", "dialog", "world_clock",
    "timeline", "decorated_pot_pattern", "block_transformer", "worldgen/block_state_provider",
    "block_sound_set", "dispense_behavior",
]


# Entries and tags that the vanilla client needs before it accepts Finish Configuration (research/19).
REQUIRED_ENTRIES = {
    "dimension_type": ["overworld"],
    "worldgen/biome": ["plains"],
    "damage_type": ["cactus", "campfire", "cramming", "dragon_breath", "drown", "dry_out",
                    "ender_pearl", "fall", "fly_into_wall", "freeze", "generic", "generic_kill",
                    "hot_floor", "in_fire", "in_wall", "lava", "lightning_bolt", "magic", "on_fire",
                    "out_of_world", "outside_border", "spear", "stalagmite", "starve",
                    "sweet_berry_bush", "wither"],
    "jukebox_song": ["11", "13", "5", "blocks", "bounce", "cat", "chirp", "creator",
                     "creator_music_box", "far", "lava_chicken", "mall", "mellohi", "otherside",
                     "pigstep", "precipice", "relic", "stal", "strad", "tears", "wait", "ward"],
    "trim_material": ["amethyst", "copper", "diamond", "emerald", "gold", "iron", "lapis",
                      "netherite", "quartz", "redstone", "resin"],
    "instrument": ["ponder_goat_horn"],
    "chicken_variant": ["cold", "temperate", "warm"],
    # research/19 lists these as tags, but the data pack has them as entries and no block_transformer tags.
    "block_transformer": ["axe", "hoe", "shovel"],
}
REQUIRED_TAGS = {
    "banner_pattern": ["pattern_item/" + n for n in ["bordure_indented", "creeper", "field_masoned",
                                                     "flow", "flower", "globe", "guster", "mojang",
                                                     "piglin", "skull"]],
    "damage_type": ["bypasses_shield", "is_explosion", "is_fire"],
}


# The report leaves out redirects to the root node (MC-184512). Vanilla has `/execute run` -> root.
MISSING_ROOT_REDIRECTS = [("execute", "run"), ("return", "run")]


# Nodes that need a feature flag the server does not enable (minecraft:minecart_improvements).
FEATURE_GATED_NODES = {("gamerule", "max_minecart_speed"), ("gamerule", "minecraft:max_minecart_speed")}


# Commands that only the integrated (single-player) server registers. The report has them; a
# dedicated server does not send them.
INTEGRATED_ONLY_COMMANDS = {"publish", "unpublish"}


PACKET_STATES = ["handshake", "status", "login", "configuration", "play"]
PACKET_DIRECTIONS = ["clientbound", "serverbound"]
PERMISSION_LEVELS = {"moderators": 1, "gamemasters": 2, "admins": 3, "owners": 4}


def load_version(jar):
    import zipfile
    with zipfile.ZipFile(jar) as z:
        return json.loads(z.read("version.json"))


# ---------------------------------------------------------------- model

class Model:
    pass


def read_trace_commands(path):
    """Child names in wire order for each node path, from the Commands packet in a capture."""
    body = None
    with open(path) as f:
        for line in f:
            p = json.loads(line)
            if p.get("state") == "play" and p.get("name") == "minecraft:commands":
                body = bytes.fromhex(p["body"])
    check(body is not None, "no Commands packet in " + path)
    return body


def trace_child_order(m, path):
    """Child names by node path, in the order of the Commands packet in a capture."""
    nodes, root = parse_commands(m, read_trace_commands(path))
    names = {}
    queue = [(root, ())]
    seen = set()
    while queue:
        i, p = queue.pop(0)
        if i in seen:
            continue
        seen.add(i)
        names[p] = [nodes[c]["name"] for c in nodes[i]["children"]]
        queue.extend((c, p + (nodes[c]["name"],)) for c in nodes[i]["children"])
    return names


def apply_child_order(m, names, source):
    """Sorts the children of each node by the order in names (node path -> child names). Nodes and
    children that names does not list (feature-gated ones) keep the report order after the others."""
    for n in m.nodes:
        order = names.get(n["path"])
        if order is None:
            continue
        rank = {name: k for k, name in enumerate(order)}
        n["children"].sort(key=lambda c: (rank.get(m.nodes[c]["name"], len(rank)), m.nodes[c]["name"]))
    m.commands_order_source = source


# Command nodes whose child order changes from one vanilla run to the next. gamerule: GameRuleCommand
# registers the rules in GameRules.visitGameRuleTypes order, a Reference2ObjectOpenHashMap keyed by
# identity. Proof: the level-4 captures of five vanilla runs (traces/codegen, traces/java-ref)
# give five different orders. The generator uses the game rule registry order, one order that
# vanilla can send, so that pkg/vanilla does not change between extractor runs.
RUN_ORDERED_NODES = [("gamerule",)]


def fixed_run_order(m):
    rules = []
    for name in m.by_name["minecraft:game_rule"]["entries"]:
        rules += [short_name(name), name]
    return {("gamerule",): rules}


def check_commands_capture(m, path, level):
    """A present Commands capture must equal the generated body at its permission level. For the
    RUN_ORDERED_NODES only, the comparison takes the capture's own order."""
    captured = trace_child_order(m, path)
    source = m.commands_order_source
    apply_child_order(m, {p: captured[p] for p in RUN_ORDERED_NODES if p in captured}, source)
    body = commands_body(m, level)
    apply_child_order(m, fixed_run_order(m), source)
    check(body == read_trace_commands(path), "%s: the generated level %d Commands body differs from the capture" % (path, level))
    m.commands_order_source = source + ", equal to %s apart from the gamerule order" % os.path.basename(path)


def default_registry_trace(cache):
    path = os.path.join(cache, "traces", "codegen", "join-empty-level4.jsonl")
    return path if os.path.isfile(path) else None


def check_registry_capture(path, captured, matches, total):
    """A capture that gives the NBT key order must hold every synced entry with full NBT, and the
    generated NBT must equal it. A present capture with no such packets is an error, not a fallback."""
    check(captured > 0, "%s has no Registry Data packets with NBT" % path)
    check(matches == total, "%s: %d of %d registry entries equal to the capture" % (path, matches, total))


def read_trace_registry_nbt(path):
    """Entry NBT bytes by (registry, entry) from full-NBT Registry Data packets in a capture."""
    out = {}
    with open(path) as f:
        for line in f:
            p = json.loads(line)
            if p.get("state") == "configuration" and p.get("name") == "minecraft:registry_data":
                name, entries = parse_registry_body(bytes.fromhex(p["body"]))
                for entry, nbt in entries:
                    if nbt is not None:
                        out[(name, entry)] = nbt
    return out


def default_commands_trace(cache):
    path = os.path.join(cache, "traces", "codegen", "join-core-level4.jsonl")
    return path if os.path.isfile(path) else None


# Registry Data maps that vanilla fills by identity hash, so their key order changes from one run to
# the next (environment attributes of biomes and dimension types, timeline tracks).
RUN_ORDERED_MAPS = {"worldgen/biome": "attributes", "dimension_type": "attributes", "timeline": "tracks"}


def load_registry_nbt(extract_dir):
    """Registry Data entry NBT as vanilla encodes it (extractor registry_nbt.json): (registry, entry) -> bytes."""
    out = {}
    for registry, entries in load_json(os.path.join(extract_dir, "registry_nbt.json")).items():
        for name, hex_body in entries:
            out[(registry, name)] = bytes.fromhex(hex_body)
    return out


def encode_tag(tag):
    blob = bytearray([tag[0]])
    write_payload(blob, tag)
    return bytes(blob)


def sort_run_ordered_map(tag, registry):
    key = RUN_ORDERED_MAPS.get(registry)
    if key is None or tag[0] != TAG_COMPOUND:
        return tag
    return (TAG_COMPOUND, [(k, (TAG_COMPOUND, sorted(v[1])) if k == key and v[0] == TAG_COMPOUND else v) for k, v in tag[1]])


def with_map_order(tag, like, registry):
    """tag with the keys of its run-dependent map (RUN_ORDERED_MAPS) in the order of the same map in
    like. Vanilla fills these maps by identity hash, so their order changes from run to run."""
    key = RUN_ORDERED_MAPS.get(registry)
    if key is None or tag[0] != TAG_COMPOUND or like[0] != TAG_COMPOUND:
        return tag
    mine, theirs = dict(tag[1]), dict(like[1])
    if key not in mine or key not in theirs or mine[key][0] != TAG_COMPOUND:
        return tag
    inner = dict(mine[key][1])
    order = [k for k, _ in theirs[key][1]]
    if sorted(inner) != sorted(order):
        return tag
    return (TAG_COMPOUND, [(k, (TAG_COMPOUND, [(o, inner[o]) for o in order]) if k == key else v) for k, v in tag[1]])


def build_model(gen_dir, version, vanilla_nbt, registry_trace=None):
    m = Model()
    m.version = version
    reports = os.path.join(gen_dir, "reports")
    data = os.path.join(gen_dir, "data", "minecraft")

    # Packets.
    packets = load_json(os.path.join(reports, "packets.json"))
    check(set(packets) == set(PACKET_STATES), "unexpected packet states: %s" % sorted(packets))
    m.packets = []
    for state in PACKET_STATES:
        for direction in PACKET_DIRECTIONS:
            group = packets[state].get(direction, {})
            by_id = sorted((v["protocol_id"], k) for k, v in group.items())
            check([i for i, _ in by_id] == list(range(len(by_id))),
                  "packet ids are not dense: %s %s" % (state, direction))
            m.packets.append((state, direction, [k for _, k in by_id]))

    # Static registries.
    registries = load_json(os.path.join(reports, "registries.json"))
    static = sorted(registries.items(), key=lambda kv: kv[1]["protocol_id"])
    check([v["protocol_id"] for _, v in static] == list(range(len(static))),
          "registry protocol ids are not dense")
    m.registries = []
    for name, reg in static:
        entries = sorted(reg["entries"].items(), key=lambda kv: kv[1]["protocol_id"])
        check([e["protocol_id"] for _, e in entries] == list(range(len(entries))),
              "entry ids are not dense in " + name)
        names = [k for k, _ in entries]
        default = names.index(reg["default"]) if "default" in reg else None
        m.registries.append({"name": name, "path": short_name(name), "static": True,
                             "protocol_id": reg["protocol_id"], "entries": names,
                             "default": default})
    m.static_count = len(m.registries)

    # Synchronised data-driven registries. Entry ids follow the sorted identifier order.
    m.synced = []
    m.dimensions = []
    trace_nbt = read_trace_registry_nbt(registry_trace) if registry_trace else {}
    m.registry_order_source = "extractor (RegistrySynchronization.packRegistries)"
    if registry_trace:
        m.registry_order_source += ", checked against %s" % os.path.basename(registry_trace)
    m.registry_nbt_matches = 0
    for path in SYNCED_REGISTRIES:
        check(("minecraft:" + path) not in registries, path + " is also a static registry")
        files = list_json(os.path.join(data, path))
        check(files, "no data for synced registry " + path)
        files.sort(key=lambda f: sort_key(f[0]))
        entries, nbt = [], []
        check(sorted(n for r, n in vanilla_nbt if r == "minecraft:" + path) == sorted("minecraft:" + rel for rel, _ in files),
              "the vanilla network NBT of %s has other entries than the data pack" % path)
        for rel, full in files:
            if path == "dimension_type":
                m.dimensions.append(load_json(full))
            entry_key = ("minecraft:" + path, "minecraft:" + rel)
            raw = vanilla_nbt[entry_key]
            tag = read_nbt(raw)
            check(encode_tag(tag) == raw, "the NBT writer does not reproduce the vanilla bytes of %s %s" % entry_key)
            # Vanilla's own encoding, with the run-dependent map in sorted key order (one order that
            # vanilla can send), so that the output does not depend on the extractor run.
            tag = sort_run_ordered_map(tag, path)
            blob = encode_tag(tag)
            captured = trace_nbt.get(entry_key)
            if captured is not None and encode_tag(with_map_order(read_nbt(captured), tag, path)) == blob:
                m.registry_nbt_matches += 1
            entries.append("minecraft:" + rel)
            nbt.append(blob)
        for req in REQUIRED_ENTRIES.get(path, []):
            check("minecraft:" + req in entries, "required entry missing: %s %s" % (path, req))
        reg = {"name": "minecraft:" + path, "path": path, "static": False, "protocol_id": None,
               "entries": entries, "default": None, "nbt": nbt}
        m.registries.append(reg)
        m.synced.append(reg)
    if registry_trace:
        total = sum(len(r["entries"]) for r in m.synced)
        check_registry_capture(registry_trace, len(trace_nbt), m.registry_nbt_matches, total)
        m.registry_order_source += " (%d of %d entries equal apart from the attribute and track map order)" % (
            m.registry_nbt_matches, total)
    m.by_name = {r["name"]: r for r in m.registries}
    for r in m.registries:
        r["index"] = m.registries.index(r)
        r["ids"] = {e: i for i, e in enumerate(r["entries"])}

    # Blocks.
    blocks = load_json(os.path.join(reports, "blocks.json"))
    block_reg = m.by_name["minecraft:block"]
    check(sorted(blocks) == sorted(block_reg["entries"]), "blocks.json and the block registry differ")
    m.prop_defs, prop_index = [], {}
    m.blocks = []
    next_state = 0
    for name in block_reg["entries"]:
        b = blocks[name]
        # States enumerate properties sorted by name (the last one changes fastest), not in report order.
        props = sorted(b.get("properties", {}).items(), key=lambda kv: sort_key(kv[0]))
        defs = []
        for pname, values in props:
            key = (pname, tuple(values))
            if key not in prop_index:
                prop_index[key] = len(m.prop_defs)
                m.prop_defs.append(key)
            defs.append(prop_index[key])
        counts = [len(v) for _, v in props]
        total = 1
        for c in counts:
            total *= c
        states = b["states"]
        check(len(states) == total, "state count mismatch for " + name)
        first = states[0]["id"]
        check(first == next_state, "state ids are not in registry order at " + name)
        default = None
        for state in states:
            offset = state["id"] - first
            rest = offset
            for (pname, values), c in reversed(list(zip(props, counts))):
                check(state.get("properties", {}).get(pname) == values[rest % c],
                      "state %d does not follow the property order" % state["id"])
                rest //= c
            if state.get("default"):
                check(default is None, "two default states in " + name)
                default = state["id"]
        check(sorted(s["id"] for s in states) == list(range(first, first + total)),
              "state ids of %s are not contiguous" % name)
        check(default is not None, "no default state in " + name)
        m.blocks.append({"name": name, "first": first, "count": total, "default": default,
                         "props": defs})
        next_state += total
    m.state_count = next_state

    # Tags: static registries and synced registries that have tags.
    tags_root = os.path.join(data, "tags")
    m.tag_registries = []
    candidates = [r for r in m.registries]
    for reg in candidates:
        root = os.path.join(tags_root, reg["path"])
        if not os.path.isdir(root):
            continue
        raw = {}
        for rel, full in list_json(root):
            if any(os.path.join(tags_root, other["path"]) != root and
                   full.startswith(os.path.join(tags_root, other["path"]) + os.sep)
                   for other in candidates if len(other["path"]) > len(reg["path"])):
                continue
            raw["minecraft:" + rel] = load_json(full)
        resolved = {}

        def resolve(tag, stack=()):
            if tag in resolved:
                return resolved[tag]
            check(tag not in stack, "tag cycle at " + tag)
            out, seen = [], set()
            for item in raw[tag]["values"]:
                ident, required = (item, True) if isinstance(item, str) else (item["id"], item.get("required", True))
                if ident.startswith("#"):
                    sub = ident[1:]
                    if sub not in raw:
                        check(not required, "missing tag %s in %s" % (sub, tag))
                        continue
                    ids = resolve(sub, stack + (tag,))
                else:
                    if ident not in reg["ids"]:
                        check(not required, "missing entry %s in tag %s" % (ident, tag))
                        continue
                    ids = [reg["ids"][ident]]
                for i in ids:
                    if i not in seen:
                        seen.add(i)
                        out.append(i)
            resolved[tag] = out
            return out

        names = sorted(raw, key=sort_key)
        tags = [(n, resolve(n)) for n in names]
        if tags:
            m.tag_registries.append((reg, tags))
    for path, req in REQUIRED_TAGS.items():
        have = {n for reg, tags in m.tag_registries if reg["path"] == path for n, _ in tags}
        for t in req:
            check("minecraft:" + t in have, "required tag missing: %s %s" % (path, t))

    # Default components of each item.
    comp_root = os.path.join(reports, "minecraft", "components", "item")
    comp_types = m.by_name["minecraft:data_component_type"]["ids"]
    m.items = []
    for name in m.by_name["minecraft:item"]["entries"]:
        comps = load_json(os.path.join(comp_root, short_name(name) + ".json"))["components"]
        for c in comps:
            check(c in comp_types, "unknown data component " + c)
        m.items.append({"max_stack": comps.get("minecraft:max_stack_size", 1),
                        "max_damage": comps.get("minecraft:max_damage", 0),
                        "components": sorted(comp_types[c] for c in comps)})

    # Recipes and advancements, by identifier in sorted order.
    m.recipes = [("minecraft:" + rel, load_json(full))
                 for rel, full in sorted(list_json(os.path.join(data, "recipe")), key=lambda f: sort_key(f[0]))]
    m.recipe_groups = sorted({r["group"] for _, r in m.recipes if "group" in r}, key=sort_key)
    m.advancements = {"minecraft:" + rel: load_json(full) for rel, full in list_json(os.path.join(data, "advancement"))}
    m.item_tags = {}
    for reg, tags in m.tag_registries:
        if reg["name"] == "minecraft:item":
            m.item_tags = dict(tags)

    # Commands.
    commands = load_json(os.path.join(reports, "commands.json"))
    argtypes = m.by_name["minecraft:command_argument_type"]
    m.nodes = []
    pending = []

    def add(name, node, path):
        idx = len(m.nodes)
        kind = {"root": 0, "literal": 1, "argument": 2}[node["type"]]
        entry = {"kind": kind, "name": name, "path": path, "executable": bool(node.get("executable")),
                 "redirect": node.get("redirect"), "children": [], "parser": NONE16,
                 "properties": "", "permission": 0, "suggestion": "", "payload": b"",
                 "integrated_only": (len(path) == 1 and path[0] in INTEGRATED_ONLY_COMMANDS)
                                    or path in FEATURE_GATED_NODES}
        if path in [tuple(x) for x in MISSING_ROOT_REDIRECTS]:
            check(entry["redirect"] is None and not node.get("children"), "report now has the redirect for %r" % (path,))
            entry["redirect"] = []
        payload = bytearray()
        if kind != 0:
            payload += wire_string(name)
        if kind == 2:
            arg = dict(node["argument"])
            ptype = arg.pop("type")
            check(ptype in argtypes["ids"], "unknown argument type " + ptype)
            entry["parser"] = argtypes["ids"][ptype]
            if arg:
                entry["properties"] = json.dumps(arg, sort_keys=True, separators=(",", ":"))
            payload += varint(entry["parser"])
            payload += argument_properties(m, ptype, arg)
        perm = node.get("permissions")
        if perm and perm.get("type") != "minecraft:always_pass":
            check(perm.get("type") == "minecraft:require" and
                  perm.get("permission", {}).get("type") == "minecraft:command_level",
                  "unknown permission " + json.dumps(perm))
            level = perm["permission"]["level"]
            check(level in PERMISSION_LEVELS, "unknown permission level " + level)
            entry["permission"] = PERMISSION_LEVELS[level]
        if "custom_suggestion" in node:
            sug = dict(node["custom_suggestion"])
            entry["suggestion"] = json.dumps(sug, sort_keys=True, separators=(",", ":"))
            check(kind == 2, "suggestion on a node that is not an argument")
            stype = sug.pop("type")
            suggestion_types = m.by_name["minecraft:command_suggestion_type"]["ids"]
            check(stype in suggestion_types, "unknown suggestion type " + stype)
            payload += varint(suggestion_types[stype])
            if stype == "minecraft:literal":
                values = sug.pop("values")
                payload += varint(len(values)) + b"".join(wire_string(v) for v in values)
            check(not sug, "unknown suggestion fields %r" % sug)
        entry["payload"] = bytes(payload)
        m.nodes.append(entry)
        pending.append((idx, node))
        return idx

    add("", commands, ())
    by_path = {(): 0}
    cursor = 0
    while cursor < len(pending):
        idx, node = pending[cursor]
        cursor += 1
        for child_name, child in node.get("children", {}).items():
            path = m.nodes[idx]["path"] + (child_name,)
            cidx = add(child_name, child, path)
            by_path[path] = cidx
            m.nodes[idx]["children"].append(cidx)
    m.commands_order_source = "report"
    for n in m.nodes:
        if n["redirect"] is not None:
            target = tuple(n["redirect"])
            check(target in by_path, "redirect target not found: %r" % (target,))
            n["redirect"] = by_path[target]
        else:
            n["redirect"] = NONE32
    return m


def load_extract(m, extract_dir):
    order = {tuple(x["path"]): x["children"] for x in load_json(os.path.join(extract_dir, "commands_order.json"))}
    order.update(fixed_run_order(m))
    apply_child_order(m, order, "extractor (SuggestionBox of the dedicated server)")
    blocks = load_json(os.path.join(extract_dir, "blocks.json"))
    check(len(blocks["states"]) == m.state_count, "extracted state count differs from blocks.json")
    check([b["name"] for b in blocks["blocks"]] == m.by_name["minecraft:block"]["entries"],
          "extracted block order differs from the block registry")
    m.x_blocks = blocks
    m.x_items = load_json(os.path.join(extract_dir, "items.json"))
    check([x["name"] for x in m.x_items] == m.by_name["minecraft:item"]["entries"], "extracted item order differs")
    m.x_entities = load_json(os.path.join(extract_dir, "entities.json"))
    check([x["name"] for x in m.x_entities] == m.by_name["minecraft:entity_type"]["entries"],
          "extracted entity type order differs")
    for x in m.x_items:
        pairs = sorted(x["component_snbt"])
        check("{" + ",".join('"%s":%s' % (k, v) for k, v in pairs) + "}" == x["components_snbt"],
              "item %s: default components SNBT cannot be rebuilt from its parts" % x["name"])
    m.x_block_entity_nbt = load_json(os.path.join(extract_dir, "block_entity_nbt.json"))
    check([x["type"] for x in m.x_block_entity_nbt["types"]] == sorted(m.by_name["minecraft:block_entity_type"]["entries"]),
          "block_entity_nbt.json does not cover exactly the block entity types")
    check(all("error" not in x for x in m.x_block_entity_nbt["types"]), "block_entity_nbt.json has errors")
    m.x_entity_nbt = load_json(os.path.join(extract_dir, "entity_nbt.json"))
    for x in m.x_entity_nbt["entities"]:
        check(x["name"] in m.by_name["minecraft:entity_type"]["ids"], "entity_nbt.json: unknown type " + x["name"])
        check("error" not in x, "entity_nbt.json: %s: %s" % (x["name"], x.get("error")))
    m.x_attributes = load_json(os.path.join(extract_dir, "attributes.json"))
    check([x["name"] for x in m.x_attributes] == m.by_name["minecraft:attribute"]["entries"],
          "extracted attribute order differs")
    m.x_entity_details = load_json(os.path.join(extract_dir, "entity_details.json"))
    check([x["name"] for x in m.x_entity_details["types"]] == m.by_name["minecraft:entity_type"]["entries"],
          "extracted entity detail order differs")
    m.x_game_rules = load_json(os.path.join(extract_dir, "game_rules.json"))
    m.x_enums = load_json(os.path.join(extract_dir, "enums.json"))
    check([t["id"] for t in m.x_enums["heightmap_types"]] == list(range(len(m.x_enums["heightmap_types"]))),
          "heightmap type ids are not their ordinals")
    check([t["id"] for t in m.x_enums["path_types"]] == list(range(len(m.x_enums["path_types"]))),
          "path type ids are not their ordinals")
    check([t["name"] for t in m.x_enums["path_types"]] == m.x_blocks["path_types"], "path type lists differ")
    check([x["name"] for x in m.x_game_rules] == m.by_name["minecraft:game_rule"]["entries"], "extracted game rule order differs")
    m.x_cp = load_json(os.path.join(extract_dir, "components_particles.json"))
    check([x["name"] for x in m.x_cp["components"]] == m.by_name["minecraft:data_component_type"]["entries"],
          "extracted component order differs")
    check([x["name"] for x in m.x_cp["particles"]] == m.by_name["minecraft:particle_type"]["entries"],
          "extracted particle order differs")
    m.x_sound_sets = load_json(os.path.join(extract_dir, "sound_sets.json"))
    m.x_recipes = load_json(os.path.join(extract_dir, "recipes.json"))
    check([x["display"] for x in m.x_recipes] == list(range(len(m.x_recipes))), "recipe display ids are not dense")
    m.x_effects = load_json(os.path.join(extract_dir, "effects.json"))
    m.x_potions = load_json(os.path.join(extract_dir, "potions.json"))
    check([x["name"] for x in m.x_potions] == m.by_name["minecraft:potion"]["entries"], "potions.json and the potion registry differ")
    check([x["name"] for x in m.x_effects] == m.by_name["minecraft:mob_effect"]["entries"],
          "extracted effect order differs")
