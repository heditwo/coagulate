#!/usr/bin/env python3
"""Compare generated Configuration and Commands bodies with captured vanilla bodies.

Reads traces written by capture.py (JSONL: state, direction, id, name, body hex). Exit status is
not zero when a body differs. Mojang-derived input stays in ~/.cache/coagulate/traces/.
"""

import argparse
import glob
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from generator import commands, model, recipes, wire  # noqa: E402
from generator.trace import parse_commands, parse_registry_body  # noqa: E402


def load(path):
    """Read a capture.py trace or a harness trace (harness/joinkit) into one record form."""
    out = []
    with open(path) as f:
        for line in f:
            rec = json.loads(line)
            if "type" not in rec:
                out.append(rec)
                continue
            if rec["type"] != "frame":
                continue
            data = bytes.fromhex(rec["hex"])
            pid, pos = wire.read_varint_at(data, 0)
            name = rec["name"] if ":" in rec["name"] else "minecraft:" + rec["name"]
            out.append({"state": rec["state"], "id": pid, "name": name, "body": data[pos:].hex(),
                        "direction": "clientbound" if rec["dir"] == "s2c" else "serverbound"})
    return out


def registry_body(reg, with_nbt):
    out = bytearray(wire.wire_string(reg["name"]) + wire.varint(len(reg["entries"])))
    for entry, nbt in zip(reg["entries"], reg["nbt"]):
        out += wire.wire_string(entry)
        out += (b"\x01" + nbt) if with_nbt else b"\x00"
    return bytes(out)


def tags_body(m):
    out = bytearray(wire.varint(len(m.tag_registries)))
    for reg, tags in m.tag_registries:
        out += wire.wire_string(reg["name"]) + wire.varint(len(tags))
        for name, ids in tags:
            out += wire.wire_string(name) + wire.varint(len(ids)) + b"".join(wire.varint(i) for i in ids)
    return bytes(out)


def parse_tags_body(body):
    pos = 0

    def vi():
        nonlocal pos
        v, pos = wire.read_varint_at(body, pos)
        return v

    def st():
        nonlocal pos
        n = vi()
        v = body[pos:pos + n].decode()
        pos += n
        return v

    out = {}
    for _ in range(vi()):
        reg = st()
        out[reg] = {}
        for _ in range(vi()):
            name = st()
            out[reg][name] = [vi() for _ in range(vi())]
    assert pos == len(body), "trailing bytes in update tags"
    return out


def compare_typed(data):
    return typed_nbt(data)


def typed_nbt(data):
    """Decode NBT keeping tag types, for readable differences."""
    import struct
    pos = [0]

    def take(n):
        b = data[pos[0]:pos[0] + n]
        pos[0] += n
        return b

    def mstr():
        n = struct.unpack(">H", take(2))[0]
        return take(n).decode("utf-8", "surrogatepass")

    def payload(t):
        fmt = {1: ">b", 2: ">h", 3: ">i", 4: ">q", 5: ">f", 6: ">d"}
        if t in fmt:
            size = struct.calcsize(fmt[t])
            return ("bsilfd"[t - 1], struct.unpack(fmt[t], take(size))[0])
        if t == 8:
            return mstr()
        if t == 9:
            e = take(1)[0]
            n = struct.unpack(">i", take(4))[0]
            return [payload(e) for _ in range(n)]
        if t == 10:
            d = []
            while True:
                k = take(1)[0]
                if k == 0:
                    return ("compound", d)
                key = mstr()
                d.append((key, payload(k)))
        if t in (7, 11, 12):
            n = struct.unpack(">i", take(4))[0]
            size = {7: 1, 11: 4, 12: 8}[t]
            return ("array%d" % t, take(n * size).hex())
        raise ValueError(t)

    t = take(1)[0]
    return payload(t)


def diff(a, b, path, out, limit=12):
    if len(out) >= limit:
        return
    if isinstance(a, tuple) and isinstance(b, tuple) and a[0] == "compound" and b[0] == "compound":
        ka = [k for k, _ in a[1]]
        kb = [k for k, _ in b[1]]
        if sorted(ka) == sorted(kb) and ka != kb:
            out.append("%s: key order ours %s vanilla %s" % (path, ka, kb))
        da, db = dict(a[1]), dict(b[1])
        for k in ka:
            if k not in db:
                out.append("%s.%s: only in ours" % (path, k))
        for k in kb:
            if k not in da:
                out.append("%s.%s: only in vanilla" % (path, k))
        for k in ka:
            if k in db:
                diff(da[k], db[k], path + "." + k, out, limit)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            out.append("%s: list length %d vs %d" % (path, len(a), len(b)))
            return
        for i, (x, y) in enumerate(zip(a, b)):
            diff(x, y, "%s[%d]" % (path, i), out, limit)
        return
    if a != b:
        out.append("%s: ours %r vanilla %r" % (path, a, b))


def unordered(v):
    if isinstance(v, tuple) and v[0] == "compound":
        return ("compound", sorted((k, unordered(x)) for k, x in v[1]))
    if isinstance(v, list):
        return [unordered(x) for x in v]
    return v


def compare_registries(m, packets, with_nbt, verbose):
    bad = 0
    order_only = []
    synced = {r["name"]: r for r in m.synced}
    order = []
    for p in packets:
        body = bytes.fromhex(p["body"])
        name, entries = parse_registry_body(body)
        order.append(name)
        reg = synced.get(name)
        if reg is None:
            print("  %s: not generated" % name)
            bad += 1
            continue
        ours = registry_body(reg, with_nbt)
        if ours == body:
            continue
        bad += 1
        names = [e for e, _ in entries]
        if names != reg["entries"]:
            print("  %s: entry names or order differ" % name)
            continue
        nbt_flags = [n is not None for _, n in entries]
        if not with_nbt and any(nbt_flags):
            print("  %s: vanilla sends NBT for %d of %d entries in the known-pack form"
                  % (name, sum(nbt_flags), len(entries)))
            continue
        if all(vnbt is None or unordered(compare_typed(vnbt)) == unordered(compare_typed(onbt))
               for (_, vnbt), onbt in zip(entries, reg["nbt"])):
            order_only.append(name)
            bad -= 1
            if not verbose:
                continue
        reasons = []
        for (entry, vnbt), onbt in zip(entries, reg["nbt"]):
            if vnbt is not None and vnbt != onbt:
                d = []
                diff(typed_nbt(onbt), typed_nbt(vnbt), entry, d)
                reasons.extend(d)
        print("  %s: %d vs %d bytes" % (name, len(ours), len(body)))
        for r in reasons[:30 if verbose else 6]:
            print("    " + r)
    if order_only:
        print("  same values, different compound key order (%d): %s" % (len(order_only), " ".join(n.split(":")[1] for n in order_only)))
    ours_order = [r["name"] for r in m.synced]
    if order != ours_order:
        print("  registry order differs: vanilla %s" % order)
        bad += 1
    return bad


def command_tree(nodes, root):
    """Canonical nested form: children by name, redirects as paths."""
    paths = {root: ()}
    queue = [root]
    while queue:
        i = queue.pop(0)
        for c in nodes[i]["children"]:
            if c not in paths:
                paths[c] = paths[i] + (nodes[c]["name"],)
                queue.append(c)

    def build(i):
        n = dict(nodes[i])
        n["children"] = [build(c) for c in n["children"]]
        if "redirect" in n:
            n["redirect"] = "/".join(paths[n["redirect"]])
        return n

    return build(root)


def tree_diff(a, b, path, out, ordered=True):
    if len(out) > 20:
        return
    for k in sorted(set(a) | set(b)):
        if k == "children":
            continue
        if a.get(k) != b.get(k):
            out.append("%s: %s ours %r vanilla %r" % ("/".join(path) or "<root>", k, a.get(k), b.get(k)))
    an = [c.get("name") for c in a["children"]]
    bn = [c.get("name") for c in b["children"]]
    if an != bn:
        if sorted(an) != sorted(bn):
            out.append("%s: children ours-only %s vanilla-only %s" % (
                "/".join(path) or "<root>", sorted(set(an) - set(bn)), sorted(set(bn) - set(an))))
        elif ordered:
            out.append("%s: child order differs" % ("/".join(path) or "<root>"))
    bm = {c.get("name"): c for c in b["children"]}
    for c in a["children"]:
        if c.get("name") in bm:
            tree_diff(c, bm[c.get("name")], path + (c.get("name"),), out, ordered)

def parse_update_recipes(body):
    pos = 0

    def vi():
        nonlocal pos
        v, pos = wire.read_varint_at(body, pos)
        return v

    def st():
        nonlocal pos
        n = vi()
        v = body[pos:pos + n].decode()
        pos += n
        return v

    sets = {}
    for _ in range(vi()):
        name = st()
        sets[name] = sorted(vi() for _ in range(vi()))
    rest = body[pos:]
    return sets, rest


def compare_recipe_packets(m, packets):
    bad = 0
    rec = [bytes.fromhex(p["body"]) for p in packets if p["name"] == "minecraft:update_recipes"]
    if rec:
        ours, _ = recipes.update_recipes_body(m)
        if ours == rec[0]:
            print("update recipes: identical")
        elif parse_update_recipes(ours) == parse_update_recipes(rec[0]):
            # Vanilla keeps the property sets in hash sets, so their order is not stable.
            print("update recipes: same item sets and stonecutter list; item set order differs")
        else:
            print("update recipes: DIFFERENT")
            bad += 1
    adv_body, times, book = recipes.advancement_bodies(m)
    books = [bytes.fromhex(p["body"]) for p in packets if p["name"] == "minecraft:recipe_book_add"]
    if books and books[0] != b"\x00\x01":
        print("recipe book and advancements: returning player (knows recipes at join); not compared")
        return bad
    if books:
        later = [b for b in books[1:] if len(b) > 2]
        if later:
            v = later[0]
            vid, vpos = wire.read_varint_at(v, 1)
            oid, opos = wire.read_varint_at(book, 1)
            if v == book:
                print("recipe book add on first tick: identical")
            elif v[vpos:-1] == book[opos:-1]:
                print("recipe book add on first tick: identical except display id (ours %d, vanilla %d) "
                      "and replace flag (ours %d, vanilla %d)" % (oid, vid, book[-1], v[-1]))
            else:
                print("recipe book add on first tick: DIFFERENT")
                bad += 1
    advs = [bytes.fromhex(p["body"]) for p in packets if p["name"] == "minecraft:update_advancements"]
    if advs:
        masked = bytearray(advs[0])
        for t in times:
            masked[t:t + 8] = bytes(8)
        if bytes(masked) == adv_body:
            print("update advancements on first tick: identical except completion times")
        else:
            print("update advancements: DIFFERENT")
            bad += 1
    return bad

def compare_commands(m, body, level):
    ours = commands.commands_body(m, level)
    if ours == body:
        print("commands level %d: identical (%d bytes)" % (level, len(body)))
        return 0
    print("commands level %d: ours %d bytes, vanilla %d bytes" % (level, len(ours), len(body)))
    out = []
    tree_diff(command_tree(*parse_commands(m, ours)), command_tree(*parse_commands(m, body)), (), out)
    for line in out:
        print("  " + line)
    # Vanilla fills /gamerule from a hash map, so its child order changes from run to run.
    if out and all(line == "gamerule: child order differs" for line in out):
        print("  only the /gamerule child order differs; vanilla changes it on each start")
        return 0
    return 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("traces", nargs="*", help="JSONL traces (default: ~/.cache/coagulate/traces/codegen/*.jsonl)")
    ap.add_argument("--version", default="26.4.1")
    ap.add_argument("--level", type=int, action="append", help="command level of each trace, in order")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    cache = os.path.expanduser("~/.cache/coagulate")
    traces = args.traces or (sorted(glob.glob(os.path.join(cache, "traces", "codegen", "*.jsonl")))
                             + sorted(glob.glob(os.path.join(cache, "traces", "java-ref", "2*.jsonl"))))
    if not traces:
        print("no traces; run tools/codegen/traces/capture.py first")
        return 0
    version = model.load_version(os.path.join(cache, "jars", args.version, "server.jar"))
    m = model.build_model(os.path.join(cache, "datagen", args.version, "generated"), version,
                        model.default_commands_trace(cache), model.default_registry_trace(cache))
    model.load_extract(m, os.path.join(cache, "extract", args.version))
    bad = 0
    for i, path in enumerate(traces):
        packets = load(path)
        print("== %s" % os.path.basename(path))
        cfg = [p for p in packets if p["state"] == "configuration" and p["direction"] == "clientbound"]
        sb = [p for p in packets if p["state"] == "configuration" and p["direction"] == "serverbound"
              and p["name"] == "minecraft:select_known_packs"]
        regs = [p for p in cfg if p["name"] == "minecraft:registry_data"]
        if regs:
            any_nbt = any(n is not None for p in regs for _, n in parse_registry_body(bytes.fromhex(p["body"]))[1])
            reply = sb[0]["body"] if sb else None
            print("known packs reply %s -> vanilla sends %s" % (reply, "full NBT" if any_nbt else "names only"))
            b = compare_registries(m, regs, any_nbt, args.verbose)
            print("registry data (%s): %s" % ("full" if any_nbt else "names", "no value differences" if not b else "%d differ" % b))
            bad += b
        for p in cfg:
            if p["name"] == "minecraft:update_tags":
                body = bytes.fromhex(p["body"])
                if body == tags_body(m):
                    print("update tags: identical")
                elif parse_tags_body(body) == parse_tags_body(tags_body(m)):
                    # Vanilla keeps registries and tags in hash maps keyed by identity, so their order
                    # changes on each server start. Entry order inside each tag is compared strictly.
                    print("update tags: same registries, tags and entry order; registry and tag order differ "
                          "(vanilla changes it on each start)")
                else:
                    print("update tags: DIFFERENT")
                    bad += 1
        if any(p["name"] == "minecraft:update_recipes" for p in packets):
            bad += compare_recipe_packets(m, [p for p in packets if p["direction"] == "clientbound"])
        for p in packets:
            if p["state"] == "play" and p["name"] == "minecraft:commands":
                body = bytes.fromhex(p["body"])
                if args.level:
                    level = args.level[i]
                else:
                    # Without --level, take the command level whose tree has the same size.
                    level = next((lv for lv in (0, 4, 3, 2, 1) if len(commands.commands_body(m, lv)) == len(body)), 0)
                bad += compare_commands(m, body, level)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())