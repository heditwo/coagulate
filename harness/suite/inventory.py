"""Match inventory and block interactions to packets sent during their steps."""

from functools import cache
import json
import math
import struct

from harness.joinkit import decoders
from harness.joinkit.client import SB
from harness.joinkit.wire import DecodeError, Reader
from .scenario import CACHE
from .trace import step_frames


@cache
def items():
    path = CACHE / "datagen/26.4.1/generated/reports/registries.json"
    return json.loads(path.read_text())["minecraft:item"]["entries"]


def expected_actions(kind, args, sequence):
    if kind == "punch":
        return [("punch", None)]
    if kind == "use_item":
        return [("use_item", (0, sequence))]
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
        for frame in map(json.loads, stream):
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
            elif frame["dir"] == "c2s" and name == "container_click":
                window = world.open_window
                menu = world.containers.get(window)
                if menu and menu["slots"]:
                    windows[frame["seq"]] = window, menu["state"]
    return windows


def action(frame, windows=None):
    name = frame["name"]
    reader = Reader(bytes.fromhex(frame["hex"]))
    if reader.varint() != SB["play", name]:
        raise DecodeError("Wrong packet ID")
    if name == "container_click":
        window, state = reader.varint(), reader.varint()
        if not windows or windows.get(frame["seq"]) != (window, state):
            raise DecodeError("Click does not match the active menu state")
        value = window, reader.short(), reader.byte(), reader.varint()
        if reader.varint() != 0 or reader.ubyte() != 0:
            raise DecodeError("Unexpected joinkit slot or cursor prediction")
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


def missing_actions(path, records, player):
    expected = {}
    sequence = 0
    for index, row in enumerate(records):
        kind = row["kind"]
        if kind in ("swap_hands", "release_use", "punch", "use_item"):
            name, args = row["input"], []
        elif kind in ("click", "dig", "drop", "close", "slot", "hold", "place", "use_on"):
            name, *args = row["input"]
        else:
            continue
        if name == player:
            if kind in ("dig", "use_item", "use_on", "place"):
                sequence += 1
            expected[index] = expected_actions(kind, args, sequence)
    if not expected:
        return []
    found = {index: [] for index in expected}
    names = {name for packets in expected.values() for name, _ in packets}
    try:
        windows = click_windows(path) if "container_click" in names else None
    except DecodeError:
        return [index for index in expected if records[index]["kind"] == "click"]
    for index, frame in step_frames(path, records, "c2s", names):
        if index in expected and any(frame["name"] == name for name, _ in expected[index]):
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
    return [index for index, packets in expected.items() if found[index] != packets]
