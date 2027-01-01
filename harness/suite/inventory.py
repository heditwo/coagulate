"""Match inventory, block and entity interactions to packets sent during their steps."""

from functools import cache
import math
import struct

from harness.joinkit import decoders
from harness.joinkit.client import SB
from harness.joinkit.wire import DecodeError, Reader
from .records import read_json
from .scenario import CACHE
from .trace import step_frames

MENU_SEND = {"container_button_click", "rename_item"}
ACTION_PACKETS = {"attack", "interact", "punch", "use_item", "use_item_on", "player_action",
                  "set_creative_mode_slot", "set_carried_item", "container_click", "container_close"} | MENU_SEND


@cache
def registry_entries(registry):
    path = CACHE / "datagen/26.4.1/generated/reports/registries.json"
    return read_json(path.read_text())[registry]["entries"]


def items():
    return registry_entries("minecraft:item")


def expected_actions(kind, args, sequence):
    if kind in ("interact", "attack"):
        target = registry_entries("minecraft:entity_type")[args[0]]["protocol_id"]
        return [(kind, target)] + ([("punch", None)] if kind == "attack" else [])
    if kind == "punch":
        return [("punch", None)]
    if kind == "use_item":
        return [("use_item", (0, sequence))]
    if kind == "send":
        return [(args[0], args[1])]
    if kind == "click":
        return [("container_click", tuple(args))]
    if kind == "dig":
        if len(args) not in (3, 4) or len(args) == 4 and args[3] not in range(4):
            raise ValueError("Invalid digging action")
        return [("player_action", (args[3] if len(args) == 4 else 0, tuple(args[:3]), sequence))]
    if kind in ("swap_hands", "release_use"):
        return [("player_action", 8 if kind == "swap_hands" else 6)]
    if kind == "drop":
        return [("player_action", {"all": 4, "item": 5}[args[0]])]
    if kind == "close":
        return [("container_close", args[0])]
    if kind == "slot":
        return [("set_carried_item", args[0])]
    packets = []
    if kind in ("hold", "place"):
        slot = args[1] if kind == "hold" else 0
        label = args[2] if kind == "hold" and len(args) > 2 else None
        item = items()[args[0]]["protocol_id"]
        packets.extend([("set_creative_mode_slot", (36 + slot, item, label)), ("set_carried_item", slot)])
    if kind in ("place", "use_on"):
        packets.append(("use_item_on", (tuple(args[-3:]), sequence)))
    return packets


def click_windows(path):
    world = decoders.World()
    windows = {}
    updates = {
        "open_screen": decoders.open_screen,
        "container_set_content": decoders.container_set_content,
        "container_set_slot": decoders.container_set_slot,
        "container_close": decoders.container_close,
    }
    with path.open() as stream:
        for frame in map(read_json, stream):
            if frame.get("state") != "play":
                continue
            name = frame["name"]
            if frame["dir"] == "s2c" and name in updates:
                reader = Reader(bytes.fromhex(frame["hex"]))
                if reader.varint() != decoders.CLIENTBOUND["play"].index(name):
                    raise DecodeError("Wrong menu packet ID")
                updates[name](reader, world)
                reader.end(name)
                if name == "open_screen":
                    world.containers.pop(world.open_window, None)
            elif frame["dir"] == "c2s" and name == "container_close":
                world.open_window = 0
            elif frame["dir"] == "c2s" and (name == "container_click" or name in MENU_SEND):
                window = world.open_window
                menu = world.containers.get(window)
                if menu and menu["slots"]:
                    windows[frame["seq"]] = window, menu["state"]
    return windows


def entity_spawn(raw, world):
    reader = Reader(raw)
    if reader.varint() != decoders.CLIENTBOUND["play"].index("add_entity"):
        raise DecodeError("Wrong spawn packet ID")
    entity = decoders.add_entity(reader, world)
    reader.end("add_entity")
    if not all(map(math.isfinite, world.entities[entity][1])):
        raise DecodeError("Invalid entity position")
    identity = Reader(raw)
    identity.varint()
    identity.varint()
    return entity, identity.uuid()


def interaction_targets(path, target_uuid=None):
    world = decoders.World()
    targets = {}
    identities = {}
    with path.open() as stream:
        for frame in map(read_json, stream):
            if frame.get("state") != "play":
                continue
            name = frame["name"]
            if frame["dir"] == "s2c" and name == "respawn":
                world.entities.clear()
                identities.clear()
                world.position = None
            elif frame["dir"] == "s2c" and name == "add_entity":
                entity, uuid = entity_spawn(bytes.fromhex(frame["hex"]), world)
                identities[entity] = uuid.bytes
            elif frame["dir"] == "s2c" and name == "remove_entities":
                reader = Reader(bytes.fromhex(frame["hex"]))
                if reader.varint() != decoders.CLIENTBOUND["play"].index(name):
                    raise DecodeError("Wrong entity packet ID")
                for entity in decoders.remove_entities(reader, world):
                    identities.pop(entity, None)
                reader.end(name)
            elif frame["dir"] == "c2s" and name in ("accept_teleportation", "move_player_pos_rot"):
                reader = Reader(bytes.fromhex(frame["hex"]))
                if reader.varint() != SB["play", name]:
                    raise DecodeError("Wrong player position packet ID")
                if name == "accept_teleportation":
                    reader.varint()
                world.position = [reader.double() for _ in range(3)]
                reader.take(8 if name == "accept_teleportation" else 9)
                reader.end(name)
                if not all(map(math.isfinite, world.position)):
                    raise DecodeError("Invalid player position")
            elif frame["dir"] == "c2s" and name in ("interact", "attack"):
                reader = Reader(bytes.fromhex(frame["hex"]))
                if reader.varint() != SB["play", name]:
                    raise DecodeError("Wrong interaction packet ID")
                target = reader.varint()
                if name == "interact" and reader.take(3) != bytes(3):
                    raise DecodeError("Invalid interaction hand or flags")
                if target not in world.entities or world.position is None:
                    raise DecodeError("Invalid entity interaction")
                if target_uuid is not None and [eid for eid, uuid in identities.items() if uuid == target_uuid] != [target]:
                    raise DecodeError("Wrong or ambiguous interaction UUID")
                reader.end(name)
                kind = world.entities[target][0]
                nearest = min((math.dist(world.position, pos), eid)
                              for eid, (entity_type, pos) in world.entities.items() if entity_type == kind)
                if nearest[1] != target:
                    raise DecodeError("Wrong interaction target")
                targets[frame["seq"]] = kind
    return targets


@cache
def menu_packet_id(name):
    path = CACHE / "datagen/26.4.1/generated/reports/packets.json"
    return read_json(path.read_text())["play"]["serverbound"]["minecraft:" + name]["protocol_id"]


def action(frame, windows=None):
    name = frame["name"]
    reader = Reader(bytes.fromhex(frame["hex"]))
    packet_id = menu_packet_id(name) if name in MENU_SEND else SB["play", name]
    if reader.varint() != packet_id:
        raise DecodeError("Wrong packet ID")
    if name == "container_click":
        window, state = reader.varint(), reader.varint()
        if not windows or windows.get(frame["seq"]) != (window, state):
            raise DecodeError("Click does not match the active menu state")
        value = window, reader.short(), reader.byte(), reader.varint()
        if reader.varint() != 0 or reader.ubyte() != 0:
            raise DecodeError("Unexpected joinkit slot or cursor prediction")
    elif name in MENU_SEND:
        window, _ = (windows or {}).get(frame["seq"], (0, 0))
        if not window:
            raise DecodeError("Expected an open menu")
        if name == "rename_item":
            value = [["string", reader.string()]]
        else:
            if reader.varint() != window:
                raise DecodeError("Wrong button menu")
            value = [["varint", window], ["varint", reader.varint()]]
    elif name == "set_carried_item":
        value = reader.short()
    elif name == "set_creative_mode_slot":
        slot, count, item = reader.short(), reader.varint(), reader.varint()
        added, removed = reader.varint(), reader.varint()
        if count != 1 or removed or added not in (0, 1):
            raise DecodeError("Wrong creative stack")
        label = None
        if added:
            if reader.varint() != 6:
                raise DecodeError("Expected a custom name")
            component = Reader(reader.bytes_prefixed())
            if component.ubyte() != 8:
                raise DecodeError("Expected a string name")
            label = component.take(component.ushort()).decode()
            component.end("custom name")
        value = slot, item, label
    elif name == "punch":
        value = None
    elif name == "use_item":
        value = reader.varint(), reader.varint()
        if not math.isfinite(reader.float()) or not math.isfinite(reader.float()):
            raise DecodeError("Invalid item use rotation")
    elif name == "use_item_on":
        hand, value, face = reader.varint(), reader.position(), reader.varint()
        if hand or face != 1 or reader.take(14) != struct.pack(">fff??", 0.5, 1.0, 0.5, False, False):
            raise DecodeError("Wrong block hit")
        value = value, reader.varint()
    elif name == "player_action":
        value = reader.varint()
        position, face, sequence = reader.position(), reader.ubyte(), reader.varint()
        if value in range(4):
            if face != 1 or sequence <= 0:
                raise DecodeError("Invalid digging face or sequence")
            value = value, position, sequence
        elif position != (0, 0, 0) or face or sequence:
            raise DecodeError("Unexpected block target for player action")
    else:
        value = reader.varint()
    reader.end(name)
    return name, value


def missing_actions(path, records, player, *, target_uuid=None):
    expected = {}
    sequence = 0
    for index, row in enumerate(records):
        kind = row["kind"]
        if kind in ("swap_hands", "release_use", "punch", "use_item"):
            name, args = row["input"], []
        elif (kind in ("click", "dig", "drop", "close", "slot", "hold", "place", "use_on", "interact", "attack")
              or kind == "send" and row["input"][1] in MENU_SEND):
            name, *args = row["input"]
        else:
            continue
        if name == player:
            if kind in ("dig", "use_item", "use_on", "place"):
                sequence += 1
            expected[index] = expected_actions(kind, args, sequence)
    found = {index: [] for index in expected}
    names = {name for packets in expected.values() for name, _ in packets}
    if names.intersection(("attack", "interact")):
        names.update(("attack", "interact"))
    try:
        windows = click_windows(path) if "container_click" in names or names & MENU_SEND else None
    except DecodeError:
        return [index for index in expected if records[index]["kind"] in ("click", "send")]
    try:
        targets = interaction_targets(path, target_uuid) if "interact" in names else {}
    except (DecodeError, ValueError, KeyError):
        return [index for index in expected if records[index]["kind"] in ("interact", "attack")]
    unexpected = set()
    for index, frame in step_frames(path, records, "c2s", ACTION_PACKETS):
        if index not in expected or not any(frame["name"] == name for name, _ in expected[index]):
            unexpected.add(index)
            continue
        if frame["name"] in ("interact", "attack"):
            found[index].append((frame["name"], targets[frame["seq"]]))
            continue
        try:
            packet = action(frame, windows)
            if frame["name"] == "container_click" and expected[index][0][1][0] == "open":
                window, *args = packet[1]
                if window <= 0:
                    raise DecodeError("Expected an open menu")
                packet = "container_click", ("open", *args)
            found[index].append(packet)
        except (DecodeError, ValueError, KeyError):
            return [index]
    return sorted(unexpected | {index for index, packets in expected.items() if found[index] != packets})
