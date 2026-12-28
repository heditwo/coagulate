#!/usr/bin/env python3
"""Captures the saved NBT of new block entities from a private vanilla server.

For each block entity type, it places the first block of that type (in block registry order) with
`setblock` and reads it back with `data get block`, SETS times on each of RUNS servers. The game is
frozen (`tick freeze`), so the recorded NBT is the block entity's state before any tick. For the
types in ONE_TICK it also records the state after one tick (`tick step 1`, checked by the game time). Paths whose
values differ between the placements or between the runs (for example random loot seeds) are
listed, as vanilla-against-vanilla proof for normalisation. The output is Mojang-derived and stays
in the cache.

Runs a JVM: run it on the x570 with `x570-run python3 tools/codegen/extractor/block_entity_nbt.py`.
"""
import argparse
import json
import os
import sys
import time

from lab import covered, differing, lab_server, parse

SETS = 5
RUNS = 2
# Block entities whose first tick changes their saved state (review #2502).
ONE_TICK = ("minecraft:hopper", "minecraft:trial_spawner", "minecraft:vault")
POSITION = (0, -60, 0)
PREFIX = "%d, %d, %d has the following block data: " % POSITION
# What vanilla answers when setblock leaves no block entity (moving_piston: only a moving piston has one).
NO_BLOCK_ENTITY = "The target block is not a block entity"
# The only type whose block gets no block entity from setblock; any other type without one fails.
NO_BLOCK_ENTITY_TYPES = ("minecraft:piston",)


def capture(version, blocks, one_tick_blocks):
    """Places each block SETS times on a new lab server. Returns, for each block, (first text, set
    of paths that differ between its placements, first tree) or (error, None, None)."""
    at = "%d %d %d" % POSITION
    result = {}
    with lab_server(version, "block-entity-nbt-") as rcon:
        rcon.command("tick freeze")
        frozen = game_time(rcon)
        for block in blocks:
            texts, error = [], None
            for _ in range(SETS):
                placed = rcon.command("setblock %s %s replace" % (at, block))
                reply = rcon.command("data get block %s" % at)
                rcon.command("setblock %s minecraft:air replace" % at)
                if not placed.startswith("Changed the block") or not (reply.startswith(PREFIX) or reply == NO_BLOCK_ENTITY):
                    error = placed + " | " + reply
                    break
                texts.append(reply)
            if error is None and all(t == NO_BLOCK_ENTITY for t in texts):
                result[block] = (NO_BLOCK_ENTITY, set(), None)
                continue
            if error is None and any(t == NO_BLOCK_ENTITY for t in texts):
                error = "a block entity only some of the times"
            if error is not None:
                result[block] = (error, None, None)
                continue
            trees = [parse(t[len(PREFIX):]) for t in texts]
            paths = set()
            for t in trees[1:]:
                differing(trees[0], t, "", paths)
            result[block] = (texts[0], paths, trees[0])
        if game_time(rcon) != frozen:
            sys.exit("the game time moved while the game was frozen")
        for block in blocks:
            if block not in one_tick_blocks:
                continue
            texts = []
            for _ in range(SETS):
                placed = rcon.command("setblock %s %s replace" % (at, block))
                before = game_time(rcon)
                rcon.command("tick step 1")
                for _ in range(300):
                    now = game_time(rcon)
                    if now != before:
                        break
                    time.sleep(0.05)
                if now != before + 1:
                    sys.exit("%s: tick step 1 moved the game time from %d to %d" % (block, before, now))
                reply = rcon.command("data get block %s" % at)
                rcon.command("setblock %s minecraft:air replace" % at)
                if not placed.startswith("Changed the block") or not reply.startswith(PREFIX):
                    sys.exit("%s after one tick: %s | %s" % (block, placed, reply))
                texts.append(reply)
            trees = [parse(t[len(PREFIX):]) for t in texts]
            paths = set()
            for t in trees[1:]:
                differing(trees[0], t, "", paths)
            result[("one_tick", block)] = (texts[0], paths, trees[0])
    return result


def game_time(rcon):
    reply = rcon.command("time query gametime")
    prefix, suffix = "The game time is ", " tick(s)"
    if not (reply.startswith(prefix) and reply.endswith(suffix)):
        sys.exit("time query gametime: " + reply)
    return int(reply[len(prefix):-len(suffix)])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="26.4.1")
    ap.add_argument("--extract-dir", help="folder with blocks.json; block_entity_nbt.json goes there too "
                    "(default: <cache>/extract/<version>)")
    args = ap.parse_args()
    cache = os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate"))
    out_dir = args.extract_dir or os.path.join(cache, "extract", args.version)
    first = {}
    for b in json.load(open(os.path.join(out_dir, "blocks.json")))["blocks"]:
        if b.get("block_entity_type"):
            first.setdefault(b["block_entity_type"], b["name"])
    one_tick_blocks = {first[t] for t in ONE_TICK}
    runs = [capture(args.version, list(first.values()), one_tick_blocks) for _ in range(RUNS)]
    out = assemble(first, runs, one_tick_blocks)
    errors = [e for e in out if "error" in e]
    if errors:
        sys.exit("block entity capture failed: %s" % errors[:3])
    dest = os.path.join(out_dir, "block_entity_nbt.json")
    with open(dest, "w") as f:
        json.dump({"position": list(POSITION), "level_type": "minecraft:flat", "seed": 123456789,
                   "sets_per_run": SETS, "runs": RUNS, "types": out}, f, indent=1, sort_keys=True)
    print("wrote %s (%d types)" % (dest, len(out)))


def assemble(first, runs, one_tick_blocks):
    """The entries of block_entity_nbt.json from the captures of every run; an entry with "error"
    when a capture failed, a type other than NO_BLOCK_ENTITY_TYPES has no block entity, or a
    ONE_TICK type misses its one-tick record in a run."""
    out = []
    for kind, block in sorted(first.items()):
        text, paths, tree = runs[0][block]
        entry = {"type": kind, "block": block}
        failed = [r[block][0] for r in runs if r[block][1] is None]
        if failed:
            entry["error"] = failed[0]
        elif any(r[block][0] == NO_BLOCK_ENTITY for r in runs):
            if kind not in NO_BLOCK_ENTITY_TYPES:
                entry["error"] = "no block entity after setblock"
            elif not all(r[block][0] == NO_BLOCK_ENTITY for r in runs):
                entry["error"] = "a block entity in only some runs"
            else:
                entry["no_block_entity"] = True
        elif block in one_tick_blocks and any(("one_tick", block) not in r for r in runs):
            entry["error"] = "no one-tick record"
        else:
            varying = set(paths)
            for r in runs[1:]:
                varying |= r[block][1]
                differing(tree, r[block][2], "", varying)
            entry["text"] = text[len(PREFIX):]
            entry["varying"] = sorted(v for v in varying if not covered(v, varying))
            if block in one_tick_blocks:
                ttext, tpaths, ttree = runs[0][("one_tick", block)]
                tvary = set(tpaths)
                for r in runs[1:]:
                    tvary |= r[("one_tick", block)][1]
                    differing(ttree, r[("one_tick", block)][2], "", tvary)
                entry["one_tick_text"] = ttext[len(PREFIX):]
                entry["one_tick_varying"] = sorted(v for v in tvary if not covered(v, tvary))
        out.append(entry)
    return out


if __name__ == "__main__":
    main()