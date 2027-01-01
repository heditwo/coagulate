"""Check placement inputs and frozen block reads. This check gives no saved-world or parity credit."""

import argparse
from itertools import islice
from pathlib import Path

from harness.diff import anvil, plan
from .parity_map import BLOCK_VARIANTS, TIMED_BLOCK_VARIANTS, probes
from .batch_reads import check_roster
from .block_pads import compact_batch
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


def check_scheduled_batch(folder, rows, schedule):
    if not isinstance(schedule, list) or not folder.name.isascii() or not folder.name.isdecimal():
        raise ValueError("Invalid compact schedule or batch number")
    number = int(folder.name)
    if folder.name != f"{number:04d}" or number >= len(schedule):
        raise ValueError("Invalid compact batch number")
    queue = "blocks/" + rows[0]["variant"]
    ids = [row["id"] for row in rows]
    indices = []
    order = []
    for i, batch in enumerate(schedule):
        if not isinstance(batch, dict) or not isinstance(batch.get("probes"), list):
            raise ValueError("Invalid scheduled batch")
        if i == number:
            if not same_input(batch, dict(queue=queue, index=batch.get("index"), probes=ids)):
                raise ValueError("Wrong scheduled compact batch")
        elif any(probe in ids for probe in batch["probes"]):
            raise ValueError("Repeated scheduled compact probe")
        if batch.get("queue") == queue:
            index = batch.get("index")
            if type(index) is not int:
                raise ValueError("Invalid scheduled queue index")
            indices.append(index)
            order.append((-len(batch["probes"]), index))
    # After the first wave, larger batches can run before smaller ones.
    if sorted(indices) != list(range(len(indices))) or indices[0] != 0 or order[1:] != sorted(order[1:]):
        raise ValueError("Invalid scheduled queue indices")


def compact_rows(folder, rows):
    placed = compact_batch(rows)
    selection = folder.parent / "selection.json"
    layout = folder.parent / f"{folder.name}-layout.json"
    schedule = folder.parent / "schedule.json"
    if not any(path.exists() for path in (selection, layout, schedule, folder.parent / "candidate.json")):
        return placed
    if not selection.is_file() or not layout.is_file():
        raise ValueError("Missing compact selection or layout")
    expected = [{"id": row["id"], "pos": row["pos"]} for row in placed]
    if not same_input(read_json(layout.read_text()), expected):
        raise ValueError("Wrong compact batch layout")
    if schedule.exists():
        check_scheduled_batch(folder, rows, read_json(schedule.read_text()))
    selected = read_json(selection.read_text())["probes"]
    by_id = {row["id"]: row for row in selected}
    if len(by_id) != len(selected):
        raise ValueError("Repeated sample ID")
    for row in rows:
        if not same_input(by_id.get(row["id"]), row | {"group": "blocks"}):
            raise ValueError(f"Wrong sampled block: {row['id']}")
    return placed


def saved_cells(folder, rows):
    from harness.diff.parity_lab import saved_state

    recorded = read_json((folder / "saved-blocks.json").read_text())
    ids = {row["id"] for row in rows}
    if len(ids) != len(rows) or not isinstance(recorded, dict) or recorded.keys() != ids:
        raise ValueError(f"{folder.name}: saved block report differs from the probe roster")
    try:
        chunks = anvil.read_chunks(folder / "world")
        for row in rows:
            actual = saved_state(chunks, row["pos"])
            key = row["id"]
            if actual is None or actual != recorded[key]:
                raise ValueError(f"{folder.name}: {key} at {row['pos']}: report says {recorded[key]}, saved {actual}")
        return recorded
    except (anvil.AnvilError, AttributeError, TypeError) as error:
        raise ValueError(f"{folder.name}: invalid saved block data: {error}") from error


def check_saved_cells(folder, rows, failed=()):
    cells = saved_cells(folder, rows)
    for row in rows:
        key = row["id"]
        expected = row["details"]["state"]
        if key not in failed and cells[key] != expected:
            raise ValueError(f"{folder.name}: {key} at {row['pos']}: expected {expected}, saved {cells[key]}")


def check_batch(folder, rows, image, *, compact=False, saved_cells=False):
    if saved_cells and rows[0]["variant"] not in ("placement", "debug"):
        raise ValueError("Saved cell checks require placement or debug probes")
    if compact:
        rows = compact_rows(folder, rows)
    check_roster(folder, rows, image)
    variant = rows[0]["variant"]
    for lane in ("java-ref", "coagulate"):
        result = read_json((folder / variant / lane / "result.json").read_text())
        if variant in TIMED_BLOCK_VARIANTS:
            check_update_lane(rows, lane, result, folder / variant / lane / "traces/Probe.jsonl", compact=compact)
        else:
            failed = set()
            check_lane(rows, lane, result, variant, failed=failed)
            if saved_cells:
                check_saved_cells(folder / variant / lane, rows, failed)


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
        output = record.get("output")
        if (probe is not None and failed is not None and variant == "placement"
                and output == "Test failed" and "expect" not in record):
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
        take("tick freeze", "The game is frozen")
        frozen = take(clock, None)
    else:
        take(plan.CLEAR_WEATHER, plan.CLEAR_REPLY)
        take(plan.FREEZE_TIME, plan.frozen_reply(plan.FREEZE_TIME), kind="freeze_at")
        frozen = take(clock, f"The game time is {plan.FREEZE_TIME} tick(s)")
    if variant == "placement":
        for row in rows:
            pos = " ".join(map(str, row["pos"]))
            # Vanilla refuses air and void_air over the air of the pad (archive 20261230T023900Z 0101).
            unchanged = row["entry"] in ("minecraft:air", "minecraft:void_air")
            reply = "Could not set the block" if unchanged else "Changed the block at " + pos.replace(" ", ", ")
            take(f"setblock {pos} {row['details']['state']}", reply)
    for row in rows:
        pos = " ".join(map(str, row["pos"]))
        take(f"execute if block {pos} {row['details']['state']}", "Test passed", probe=row.get("id"))
    take(clock, frozen)
    wait = next(records, None)
    expected = {"step": index, "phase": "steps", "kind": "sleep", "input": 3, "output": None}
    if (not isinstance(wait, dict) or wait.get("error") or wait.get("errors") or "expect" in wait
            or "output" not in wait
            or not same_input({k: wait.get(k) for k in expected}, expected)):
        raise ValueError(f"{lane} step {index}: expected the light wait before the save")
    index += 1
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
    parser.add_argument("--saved-cells", action="store_true", help="Check placement or debug cells in both saved worlds")
    args = parser.parse_args()
    if (args.size is None) != (args.batch is None):
        parser.error("Use --size with --batch only")
    try:
        rows = (selected_states(args.state_ids, args.variant) if args.state_ids
                else placement_batch(args.batch, args.size, args.variant))
        check_batch(args.folder, rows, args.candidate_image, compact=args.compact, saved_cells=args.saved_cells)
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        parser.error(str(error))
    count = sum(len(row["details"]["ticks"]) for row in rows)
    cells = " and saved cells" if args.saved_cells else ""
    print(f"Verified {count} frozen {args.variant} reads{cells} per lane. Full worlds and parity remain unchecked.")


if __name__ == "__main__":
    main()
