"""Replay negative placement assertions without changing their missing status."""

import argparse
import json
import math
from pathlib import Path
import zlib

from harness.diff import anvil, compare_runs, parity_lab
from harness.joinkit.wire import DecodeError, Tag
from .batch_reads import read_batch
from .cycle_outcomes import classify
from .cycle_reads import check_scenario, scheduled_batch
from .placement_reads import check_lane, saved_cells, selected_states
from .records import read_json, same_input
from .vehicles import saved_entities


def item_locations(world):
    try:
        Path(anvil.region_folder(world, kind="entities")).stat()
    except FileNotFoundError:
        return None
    chunks = anvil.read_chunks(world, kind="entities", typed=True)
    locations = {}
    for coord, root, entity in saved_entities(chunks):
        if entity["id"].type != "string":
            raise ValueError("Invalid saved entity ID")
        if not root or entity["id"] != Tag("string", "minecraft:item"):
            continue
        pos = entity["Pos"]
        if (pos.type != "list" or pos.element != "double" or len(pos.value) != 3
                or any(v.type != "double" or not math.isfinite(v.value) for v in pos.value)):
            raise ValueError("Invalid item position")
        cell = tuple(math.floor(v.value) for v in pos.value)
        if coord != (cell[0] >> 4, cell[2] >> 4) or chunks[coord].value.get("Position") != Tag("int_array", list(coord)):
            raise ValueError("Wrong item chunk")
        stack = entity["Item"]
        if (stack.type != "compound" or stack.value["id"].type != "string"
                or stack.value["count"].type != "int" or stack.value["count"].value < 1):
            raise ValueError("Invalid saved item")
        locations.setdefault(cell, []).append(dict(item=stack.value["id"].value, count=stack.value["count"].value,
                                                   pos=anvil.plain_value(pos)))
    return locations


def check_differences(rows, owners, results, lanes, differences):
    expected = [d | {"probe_id": owners[d["step"]]} for d in compare_runs.compare_steps("placement", results)
                if d["kind"] == "expect"]
    recorded = [d for d in differences if d["kind"] == "expect"]
    if not same_input(recorded, expected):
        raise ValueError("Placement expectations disagree with the raw replies")
    saved = []
    for lane, data in lanes.items():
        for row in rows:
            key = row["id"]
            actual = data["cells"][key]
            state = row["details"]["state"]
            if actual != state:
                saved.append(dict(kind="world", key="saved block", server=lane, probe_id=key,
                                  pos=row["pos"], tick=0, expected=state, actual=actual))
    recorded = [d for d in differences if d.get("key") == "saved block"]
    if not same_input(recorded, saved):
        raise ValueError("Placement differences disagree with the saved cells")


def replay(folder, digest, image):
    rows = scheduled_batch(folder, digest, {"blocks/placement"})
    if not same_input(rows, selected_states([r["details"]["state_id"] for r in rows])):
        raise ValueError("Wrong sampled placement inputs")
    case, owners = parity_lab.placement(rows)
    check_scenario(folder, case)
    batch = read_batch(folder, rows, image, require_image=True)
    classes = classify(batch)
    if any(d["kind"] == "run" for d in batch["differences"]):
        raise ValueError("Cannot isolate placement failures after a run error")
    lanes = {}
    missing = {}
    results = {}
    for lane in ("java-ref", "coagulate"):
        path = folder / "placement" / lane
        result = read_json((path / "result.json").read_text())
        results[lane] = result
        failed = set()
        clock = check_lane(rows, lane, result, failed=failed)
        reads = parity_lab.observations(case, owners, result)
        if failed != {r["id"] for r in rows if (r["id"], "live", 0) not in reads}:
            raise ValueError(f"{lane}: wrong negative placement reads")
        missing[lane] = [[key, "live", 0] for key in sorted(failed)]
        cells = saved_cells(path, rows)
        items = item_locations(path / "world")
        lanes[lane] = dict(clock=clock, cells=cells, items=items, failed=failed)
    check_differences(rows, owners, results, lanes, batch["differences"])
    ids = set().union(*(data["failed"] for data in lanes.values()))
    if (not ids or ids != {key for key, status in classes.items() if status == "missing"}
            or not same_input(batch["missing_reads"], [[key, "live", 0] for key in sorted(ids)])):
        raise ValueError("Wrong missing placement probes")
    if "missing_reads_by_server" in batch and not same_input(batch["missing_reads_by_server"], missing):
        raise ValueError("Wrong missing placement lanes")
    output = []
    for row in rows:
        key = row["id"]
        if key not in ids:
            continue
        pos = row["pos"]
        entry = dict(id=key, pos=pos, expected=row["details"]["state"], status="missing")
        for lane, data in lanes.items():
            entry[lane] = dict(clock=data["clock"], failed=key in data["failed"], saved=data["cells"][key],
                               items=None if data["items"] is None else data["items"].get(tuple(pos), []))
        output.append(entry)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--selection-sha256", required=True)
    parser.add_argument("--candidate-image", required=True)
    args = parser.parse_args()
    try:
        report = replay(args.folder, args.selection_sha256, args.candidate_image)
    except (OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError, IndexError,
            EOFError, DecodeError, anvil.AnvilError, zlib.error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
