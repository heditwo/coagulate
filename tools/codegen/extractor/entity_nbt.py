#!/usr/bin/env python3
"""Captures the saved NBT of new entities from a private vanilla server.

For each summonable entity type, it runs `execute summon <type> run data get entity @s` through RCON,
so the entity is saved in the same command that makes it, before any tick. One command runs it as
each of SUMMONS tagged markers, so each type is summoned SUMMONS times, on RUNS servers. Paths
whose values differ between the summons or between the runs (UUID, random variants, the attribute
list order) are listed, as vanilla-against-vanilla proof for normalisation; a value that is random
only rarely can still be missed. The recorded sample of a type is a summon of its most common shape.
The output is Mojang-derived and stays in the cache.

Runs a JVM: run it on the x570 with `x570-run python3 tools/codegen/extractor/entity_nbt.py`.
"""
import argparse
import json
import os
import sys

from lab import covered, differing, lab_server, parse, wait_for

SUMMONS = 100
RUNS = 2
CONTEXT_TAG = "coagulate_ctx"
PREFIX = " has the following entity data: "


def capture(version, entities):
    """Summons each type SUMMONS times on a new lab server. Returns, for each type, (first text,
    set of paths that differ between its summons, first tree) or (error, None, None)."""
    result = {}
    with lab_server(version, "entity-nbt-") as rcon:
        for _ in range(SUMMONS):
            reply = rcon.command("summon minecraft:marker 0.5 -60 0.5 {Tags:[\"%s\"]}" % CONTEXT_TAG)
            if not reply.startswith("Summoned"):
                sys.exit("context marker: " + reply)
        wait_for(rcon, "execute if entity @e[type=minecraft:marker,tag=%s]" % CONTEXT_TAG, "Test passed. Count: %d" % SUMMONS)
        for name in entities:
            # The RCON source joins the messages of one command with no separator.
            reply = rcon.command("execute as @e[type=minecraft:marker,tag=%s] at @s run execute summon %s run data get entity @s"
                                 % (CONTEXT_TAG, name))
            rcon.command("kill @e[tag=!%s]" % CONTEXT_TAG)
            if PREFIX not in reply:
                result[name] = (reply, None, None)
                continue
            head = reply[:reply.index(PREFIX) + len(PREFIX)]
            texts = [head + t for t in reply.split(head)[1:]]
            if len(texts) != SUMMONS or reply.split(head)[0]:
                sys.exit("%s: %d summons in the reply, expected %d" % (name, len(texts), SUMMONS))
            trees = [parse(t[len(head):]) for t in texts]
            paths = set()
            for t in trees[1:]:
                differing(trees[0], t, "", paths)
            # The sample is a summon of the most common shape (its top-level keys, the first such
            # summon), so that a rare random outcome, such as the strider's jockey (1 in 30 in
            # Strider.finalizeSpawn), does not become the recorded default by chance.
            shapes = [tuple(sorted(t.keys())) if isinstance(t, dict) else () for t in trees]
            common = max(set(shapes), key=lambda s: (shapes.count(s), -shapes.index(s)))
            pick = shapes.index(common)
            result[name] = (texts[pick], paths, trees[pick])
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="26.4.1")
    ap.add_argument("--extract-dir", help="folder with entities.json; entity_nbt.json goes there too "
                    "(default: <cache>/extract/<version>)")
    args = ap.parse_args()
    cache = os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate"))
    out_dir = args.extract_dir or os.path.join(cache, "extract", args.version)
    entities = [e["name"] for e in json.load(open(os.path.join(out_dir, "entities.json")))
                if e.get("can_summon", True)]
    # Two servers: some orders (identity hash maps, such as the attribute list) change only between runs.
    runs = [capture(args.version, entities) for _ in range(RUNS)]
    out = []
    for name in entities:
        text, paths, tree = runs[0][name]
        entry = {"name": name}
        if paths is None or any(r[name][1] is None for r in runs[1:]):
            entry["error"] = text if paths is None else next(r[name][0] for r in runs[1:] if r[name][1] is None)
        else:
            varying = set(paths)
            for r in runs[1:]:
                varying |= r[name][1]
                differing(tree, r[name][2], "", varying)
            entry["text"] = text
            entry["varying"] = varying
            entry["tree"] = tree
        out.append(entry)
    # The attribute list comes from one identity hash map for all types. Identity hashes often repeat
    # between two new JVMs, so one capture does not always show the change. Proof: on 2026-12-26 two
    # vanilla runs gave a different attribute order for enderman, piglin and sulfur_cube.
    for e in out:
        if "tree" in e and len(e["tree"].get("attributes", [])) >= 2:
            e["varying"].add("attributes (order)")
    for e in out:
        if "tree" in e:
            del e["tree"]
            e["varying"] = sorted(v for v in e["varying"] if not covered(v, e["varying"]))
    dest = os.path.join(out_dir, "entity_nbt.json")
    with open(dest, "w") as f:
        json.dump({"position": [0.5, -60.0, 0.5], "level_type": "minecraft:flat", "seed": 123456789,
                   "summons_per_run": SUMMONS, "runs": RUNS, "entities": out}, f, indent=1, sort_keys=True)
    print("wrote %s (%d types)" % (dest, len(out)))


if __name__ == "__main__":
    main()