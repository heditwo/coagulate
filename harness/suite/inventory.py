"""Match inventory and block interactions to packets sent during their steps."""

from functools import cache
import json
import struct

from harness.joinkit.client import SB
from harness.joinkit.wire import DecodeError, Reader
from .scenario import CACHE
from .trace import step_frames


@cache
def items():
    path = CACHE / "datagen/26.4.1/generated/reports/registries.json"
    return json.loads(path.read_text())["minecraft:item"]["entries"]


def expected_actions(kind, args):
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
        packets.append(("use_item_on", tuple(args[-3:])))
    return packets


def action(frame):
    name = frame["name"]
    reader = Reader(bytes.fromhex(frame["hex"]))
    if reader.varint() != SB["play", name]:
        raise DecodeError("Wrong packet ID")
    if name == "set_carried_item":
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
    elif name == "use_item_on":
        hand, value, face = reader.varint(), reader.position(), reader.varint()
        if hand or face != 1 or reader.take(14) != struct.pack(">fff??", 0.5, 1.0, 0.5, False, False):
            raise DecodeError("Wrong block hit")
        if reader.varint() <= 0:
            raise DecodeError("Missing interaction sequence")
    elif name == "player_action":
        value = reader.varint()
        reader.take(9)
        reader.varint()
    else:
        value = reader.varint()
    reader.end(name)
    return name, value


def missing_actions(path, records, player):
    expected = {}
    for index, row in enumerate(records):
        if row["kind"] not in ("drop", "close", "slot", "hold", "place", "use_on") or row["input"][0] != player:
            continue
        expected[index] = expected_actions(row["kind"], row["input"][1:])
    if not expected:
        return []
    found = {index: [] for index in expected}
    names = {name for packets in expected.values() for name, _ in packets}
    for index, frame in step_frames(path, records, "c2s", names):
        if index in expected and any(frame["name"] == name for name, _ in expected[index]):
            try:
                found[index].append(action(frame))
            except (DecodeError, ValueError, KeyError):
                return [index]
    return [index for index, packets in expected.items() if found[index] != packets]
