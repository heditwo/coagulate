"""Check placement inputs and frozen block reads. This check gives no saved-world or parity credit."""

import argparse
from itertools import islice
from pathlib import Path

from harness.diff import plan
from .parity_map import BLOCK_VARIANTS, TIMED_BLOCK_VARIANTS, probes
from .batch_reads import check_roster
from .records import read_json, same_input
from .update_reads import check_update_lane


def placement_batch(index, size, variant="placement"):
    if index < 0 or not 1 <= size <= 256:
        raise ValueError("Invalid batch number or size")
    rows = list(islice(probes("blocks", variant), index * size, (index + 1) * size))
    if not rows:
        raise ValueError("No such placement batch")
    return rows


def selected_states(ids, variant="placement"):
    if not 1 <= len(ids) <= 256 or len(set(ids)) != len(ids) or any(type(i) is not int or i < 0 for i in ids):
        raise ValueError("Expected 1 to 256 distinct state IDs")
    wanted = set(ids)
    selected = {}
    for row in probes("blocks", variant):
        state = row["details"]["state_id"]
        if state in wanted:
            selected[state] = row
            if len(selected) == len(ids):
                return [selected[i] for i in ids]
    raise ValueError("Unknown state ID")


def check_batch(folder, rows, image, *, compact=False):
    if compact:
        from .block_pads import compact_batch
        rows = compact_batch(rows)
    check_roster(folder, rows, image)
    variant = rows[0]["variant"]
    for lane in ("java-ref", "coagulate"):
        result = read_json((folder / variant / lane / "result.json").read_text())
        if variant in TIMED_BLOCK_VARIANTS:
            check_update_lane(rows, lane, result, folder / variant / lane / "traces/Probe.jsonl", compact=compact)
        else:
            check_lane(rows, lane, result, variant)


def check_lane(rows, lane, result, variant="placement", *, failed=None):
    """Collect negative placement assertions only after the entire lane validates."""
    if (variant not in ("placement", "debug") or result.get("server") != lane or result.get("scenario") != variant
            or result.get("error") or result.get("errors") or result.get("bots") != {}):
        raise ValueError(f"Invalid placement lane: {lane}")
    records = iter(result["steps"])
    negatives = set()

    index = 0

    def take(command, reply, *, phase="steps", kind="rcon", probe=None):
        nonlocal index
        record = next(records, None)
        expected = {"step": index, "phase": phase, "kind": kind, "input": command}
        if (not isinstance(record, dict) or record.get("error") or record.get("errors")
                or not same_input({k: record.get(k) for k in expected}, expected)):
            raise ValueError(f"{lane} step {index}: expected {command}")
        if kind == "wait_ticks":
            if "output" not in record or record["output"] is not None or "expect" in record:
                raise ValueError(f"{lane} step {index}: invalid wait")
            index += 1
            return
        output = record.get("output")
        if (probe is not None and failed is not None and variant == "placement"
                and output == "Test failed" and record.get("expect") == "Test passed"):
            if not isinstance(probe, str) or not probe:
                raise ValueError(f"{lane} step {index}: invalid probe ID")
            negatives.add(probe)
            index += 1
            return output
        if (not isinstance(output, str) or ("expect" in record and record["expect"] != output)
                or (reply is None and plan.game_time(output) is None) or (reply is not None and output != reply)):
            raise ValueError(f"{lane} step {index}: invalid reply to {command}")
        index += 1
        return output

    clock = "time query gametime"
    take(clock, None, phase="prelude")
    for command in plan.PRELUDE[1:]:
        _, key, value = command.split()
        state = "already" if variant == "debug" and key == "advance_weather" else "now"
        take(command, f"Game rule {key} is {state} set to {value}", phase="prelude")
    forced = set()
    for row in rows:
        x, _, z = row["pos"]
        chunk = x // 16, z // 16
        if chunk in forced:
            continue
        forced.add(chunk)
        take(f"forceload add {x} {z}", f"Marked chunk [{x // 16}, {z // 16}] in minecraft:overworld to be force loaded")
    if variant == "debug":
        take(40, None, kind="wait_ticks")
    take("tick freeze", "The game is frozen")
    frozen = take(clock, None)
    if variant == "placement":
        for row in rows:
            pos = " ".join(map(str, row["pos"]))
            reply = "Could not set the block" if row["entry"] == "minecraft:air" else "Changed the block at " + pos.replace(" ", ", ")
            take(f"setblock {pos} {row['details']['state']}", reply)
    for row in rows:
        pos = " ".join(map(str, row["pos"]))
        take(f"execute if block {pos} {row['details']['state']}", "Test passed", probe=row.get("id"))
    take(clock, frozen)
    take(True, "Saving the game (this may take a moment!)Saved the game", kind="save")
    if list(records):
        raise ValueError(f"Unexpected steps in {lane}")
    if failed is not None:
        failed.update(negatives)
    return frozen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--variant", choices=BLOCK_VARIANTS, default="placement")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--batch", type=int)
    selection.add_argument("--state-ids", type=int, nargs="+")
    parser.add_argument("--size", type=int)
    parser.add_argument("--candidate-image")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    if (args.size is None) != (args.batch is None):
        parser.error("Use --size with --batch only")
    try:
        rows = (selected_states(args.state_ids, args.variant) if args.state_ids
                else placement_batch(args.batch, args.size, args.variant))
        check_batch(args.folder, rows, args.candidate_image, compact=args.compact)
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        parser.error(str(error))
    count = sum(len(row["details"]["ticks"]) for row in rows)
    print(f"Verified {count} frozen {args.variant} reads per lane. Saved worlds and parity remain unchecked.")


if __name__ == "__main__":
    main()
