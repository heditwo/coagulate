#!/usr/bin/env python3
"""Compares the packet sequence of two proxy traces (for example java-ref and coagulate).

It prints a count table per (state, direction, packet name) and a diff of the packet sequence,
where runs of the same packet are merged. Entity and time packets depend on mobs and timing, so
the sequence diff ignores them by default (see --ignore). Standard library only.

Exit status: 0 always, unless --strict is given and the sequences differ.
"""

import argparse
import difflib
import json
import os
import sys

NOISE = {
    "add_entity", "set_entity_data", "update_attributes", "move_entity_pos", "move_entity_pos_rot",
    "move_entity_rot", "rotate_head", "set_entity_motion", "entity_position_sync", "bundle_delimiter",
    "set_time", "keep_alive", "ping", "pong", "remove_entities", "entity_event", "sound", "sound_entity",
    "teleport_entity", "set_equipment", "take_item_entity", "animate",
}


def load(path: str) -> list[tuple[str, str, str]]:
    frames = []
    with open(path) as handle:
        for line in handle:
            record = json.loads(line)
            if record.get("type") == "frame":
                frames.append((record["state"], record["dir"], record.get("name", "decode_error")))
    return frames


def runs(frames: list, ignore: set) -> list[str]:
    out: list[list] = []
    for state, direction, name in frames:
        if name in ignore:
            continue
        key = f"{state:<13} {direction} {name}"
        if out and out[-1][0] == key:
            out[-1][1] += 1
        else:
            out.append([key, 1])
    return [f"{key} x{count}" if count > 1 else key for key, count in out]


def count_table(a: list, b: list, label_a: str, label_b: str) -> list[str]:
    counts: dict[tuple, list[int]] = {}
    for index, frames in enumerate((a, b)):
        for frame in frames:
            counts.setdefault(frame, [0, 0])[index] += 1
    order = {"handshake": 0, "status": 1, "login": 2, "configuration": 3, "play": 4}
    width = max([len(f"{s} {d} {n}") for s, d, n in counts] + [20])
    lines = [f"{'state direction packet':<{width}}  {label_a:>9}  {label_b:>9}"]
    for (state, direction, name), (ca, cb) in sorted(counts.items(), key=lambda kv: (order.get(kv[0][0], 9), kv[0][1], kv[0][2])):
        mark = "" if ca == cb else ("  <-- only " + label_a if cb == 0 else "  <-- only " + label_b if ca == 0 else "  <-- count")
        lines.append(f"{f'{state} {direction} {name}':<{width}}  {ca:>9}  {cb:>9}{mark}")
    return lines


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("reference", help="trace of the reference server")
    parser.add_argument("candidate", help="trace of the server under test")
    parser.add_argument("--labels", default="java-ref,coagulate")
    parser.add_argument("--ignore", default=",".join(sorted(NOISE)),
                        help="comma-separated packet names left out of the sequence diff ('' for none)")
    parser.add_argument("--strict", action="store_true", help="exit 1 if the filtered sequences differ")
    args = parser.parse_args()

    label_a, label_b = args.labels.split(",")
    a, b = load(args.reference), load(args.candidate)
    ignore = {name for name in args.ignore.split(",") if name}

    print(f"== Packet counts ({label_a}: {os.path.basename(args.reference)}, {label_b}: {os.path.basename(args.candidate)})")
    print("\n".join(count_table(a, b, label_a, label_b)))

    seq_a, seq_b = runs(a, ignore), runs(b, ignore)
    print(f"\n== Sequence diff (runs merged; ignored: {', '.join(sorted(ignore)) or 'none'})")
    diff = list(difflib.unified_diff(seq_a, seq_b, fromfile=label_a, tofile=label_b, n=3, lineterm=""))
    if diff:
        print("\n".join(diff))
    else:
        print("The filtered sequences are the same.")
    if args.strict and diff:
        sys.exit(1)


if __name__ == "__main__":
    main()
