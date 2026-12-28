"""Decoders for play packets that the differential harness needs: advancements, sounds, waypoints.
Advancement icons are decoded with the data components that vanilla's advancements use; any other
component raises Unsupported, and the comparison falls back to the raw bytes.
"""

import json
import os

from harness.joinkit.wire import DecodeError, Reader, Unsupported


_COMPONENT_TYPES: list = []


def _component_types() -> list:
    """data_component_type registry names in id order, from the vanilla registries report."""
    if not _COMPONENT_TYPES:
        for path in (os.environ.get("COAGULATE_REGISTRIES_JSON", ""), "/reports/registries.json",
                     os.path.expanduser("~/.cache/coagulate/datagen/26.4.1/generated/reports/registries.json")):
            if path and os.path.isfile(path):
                with open(path) as handle:
                    entries = json.load(handle)["minecraft:data_component_type"]["entries"]
                _COMPONENT_TYPES.extend(n for n, _ in sorted(entries.items(), key=lambda e: e[1]["protocol_id"]))
                break
    return _COMPONENT_TYPES


def _holder_or_inline(r: Reader, inline):
    holder = r.varint()
    return holder - 1 if holder else inline()


def _component(r: Reader, name: str):
    """The network form of the data components that vanilla advancement icons use."""
    if name == "minecraft:item_name" or name == "minecraft:custom_name":
        return r.nbt()
    if name in ("minecraft:rarity", "minecraft:damage", "minecraft:max_damage", "minecraft:max_stack_size"):
        return r.varint()
    if name == "minecraft:tooltip_display":
        return {"split_lines": r.bool(), "hide": r.bool(), "hidden": [r.varint() for _ in range(r.count(1024))]}
    if name == "minecraft:banner_patterns":
        return [[_holder_or_inline(r, lambda: [r.identifier(), r.string()]), r.varint()] for _ in range(r.count(1024))]
    if name == "minecraft:pot_decorations":
        return [r.optional(lambda: item_template(r)) for _ in range(4)]
    raise Unsupported(f"data component {name} (not supported by the harness)")


def item_template(r: Reader) -> dict:
    """ItemStackTemplate: item id, count and component patch."""
    item, count = r.varint(), r.varint()
    added, removed = r.count(256), r.count(256)
    names = _component_types()
    components = {}
    for _ in range(added):
        kind = r.varint()
        if not 0 <= kind < len(names):
            raise Unsupported(f"data component type {kind} (no registries report)")
        components[names[kind]] = _component(r, names[kind])
    return {"item": item, "count": count, "components": components,
            "removed": [r.varint() for _ in range(removed)]}


def _display(r: Reader) -> dict:
    title, description = r.nbt(), r.nbt()
    icon, frame, flags = item_template(r), r.varint(), r.int()
    background = r.identifier() if flags & 1 else None
    return {"title": title, "description": description, "icon": icon, "frame": frame, "flags": flags,
            "background": background}


def update_advancements(r: Reader, w=None) -> dict:
    reset = r.bool()
    added = []
    for _ in range(r.count(1 << 16)):
        identifier = r.identifier()
        parent = r.optional(r.identifier)
        display = r.optional(lambda: _display(r))
        requirements = [[r.string() for _ in range(r.count(4096))] for _ in range(r.count(4096))]
        telemetry = r.bool()
        added.append({"id": identifier, "parent": parent, "display": display, "requirements": requirements,
                      "telemetry": telemetry, "x": r.float(), "y": r.float()})
    removed = [r.identifier() for _ in range(r.count(1 << 16))]
    progress = {}
    for _ in range(r.count(1 << 16)):
        identifier = r.identifier()
        if identifier in progress:
            raise DecodeError(f"duplicate advancement progress: {identifier}")
        criteria = {}
        for _ in range(r.count(4096)):
            criterion = r.string()
            if criterion in criteria:
                raise DecodeError(f"duplicate criterion progress: {identifier}/{criterion}")
            criteria[criterion] = r.optional(r.long)
        progress[identifier] = criteria
    return {"reset": reset, "added": added, "removed": removed, "progress": progress, "show": r.bool()}


def _sound_holder(r: Reader):
    sound = r.varint()
    if sound:
        return sound - 1
    return {"id": r.identifier(), "range": r.optional(r.float)}


def sound(r: Reader, w=None) -> dict:
    return {"sound": _sound_holder(r), "source": r.varint(), "x": r.int(), "y": r.int(), "z": r.int(),
            "volume": r.float(), "pitch": r.float(), "seed": r.long()}


def sound_entity(r: Reader, w=None) -> dict:
    return {"sound": _sound_holder(r), "source": r.varint(), "entity": r.varint(), "volume": r.float(),
            "pitch": r.float(), "seed": r.long()}


def waypoint(r: Reader, w=None) -> dict:
    operation = r.varint()
    identifier = r.uuid() if r.bool() else r.string()
    return {"operation": operation, "id": identifier, "rest": r.take(r.remaining()).hex()}
