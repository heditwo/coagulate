"""Parsers for vanilla packet bodies in captures: Registry Data and Commands."""

import struct

from .commands import CONTEXT_ARGUMENTS, RANGE_ARGUMENTS, REGISTRY_ARGUMENTS
from .wire import read_varint_at, varint, wire_string


def parse_registry_body(body):
    """Split a Registry Data body into (registry, [(entry, nbt or None)])."""
    def string(pos):
        n, pos = read_varint_at(body, pos)
        return body[pos:pos + n].decode(), pos + n
    name, pos = string(0)
    count, pos = read_varint_at(body, pos)
    entries = []
    for _ in range(count):
        entry, pos = string(pos)
        has = body[pos]
        pos += 1
        nbt = None
        if has:
            start = pos
            pos = skip_nbt(body, pos)
            nbt = body[start:pos]
        entries.append((entry, nbt))
    assert pos == len(body), "trailing bytes in " + name
    return name, entries


def skip_nbt(data, pos):
    def payload(t, pos):
        if t == 1:
            return pos + 1
        if t == 2:
            return pos + 2
        if t in (3, 5):
            return pos + 4
        if t in (4, 6):
            return pos + 8
        if t in (7, 11, 12):
            n = struct.unpack(">i", data[pos:pos + 4])[0]
            return pos + 4 + n * {7: 1, 11: 4, 12: 8}[t]
        if t == 8:
            return pos + 2 + struct.unpack(">H", data[pos:pos + 2])[0]
        if t == 9:
            e = data[pos]
            n = struct.unpack(">i", data[pos + 1:pos + 5])[0]
            pos += 5
            for _ in range(n):
                pos = payload(e, pos)
            return pos
        if t == 10:
            while True:
                k = data[pos]
                pos += 1
                if k == 0:
                    return pos
                pos = payload(k, payload(8, pos))
        raise ValueError("bad tag %d" % t)

    return payload(data[pos], pos + 1)


def parse_commands(m, body):
    """Decode a Commands body into a list of node dicts and the root index."""
    types = m.by_name["minecraft:command_argument_type"]["entries"]
    suggestion_types = m.by_name["minecraft:command_suggestion_type"]["entries"]
    pos = 0

    def vi():
        nonlocal pos
        v, pos = read_varint_at(body, pos)
        return v

    def st():
        n = vi()
        nonlocal pos
        s = body[pos:pos + n].decode()
        pos += n
        return s

    def take(n):
        nonlocal pos
        b = body[pos:pos + n]
        pos += n
        return b

    nodes = []
    for _ in range(vi()):
        flags = take(1)[0]
        n = {"flags": flags, "children": [vi() for _ in range(vi())]}
        if flags & 8:
            n["redirect"] = vi()
        kind = flags & 3
        if kind in (1, 2):
            n["name"] = st()
        if kind == 2:
            ptype = types[vi()]
            n["parser"] = ptype
            props = bytearray()
            if ptype in RANGE_ARGUMENTS:
                f = take(1)[0]
                size = struct.calcsize(RANGE_ARGUMENTS[ptype])
                props = bytes([f]) + take(size * ((f & 1) + ((f >> 1) & 1)))
            elif ptype in ("minecraft:entity", "minecraft:score_holder", "minecraft:vec2", "minecraft:vec3"):
                props = take(1)
            elif ptype in CONTEXT_ARGUMENTS:
                props = varint(vi())
            elif ptype in REGISTRY_ARGUMENTS:
                props = wire_string(st())
            n["properties"] = bytes(props).hex()
        if flags & 0x10:
            s = suggestion_types[vi()]
            n["suggestion"] = s
            if s == "minecraft:literal":
                n["values"] = [st() for _ in range(vi())]
        nodes.append(n)
    root = vi()
    assert pos == len(body), "trailing bytes in commands"
    return nodes, root
