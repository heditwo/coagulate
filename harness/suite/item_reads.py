"""Verify paired item reads and saved state without modifying the archive."""

import argparse
import json
from pathlib import Path
import struct
import zlib

from harness.diff import anvil, parity_item_save, parity_items, parity_lab
from harness.joinkit.wire import DecodeError
from .batch_reads import read_batch
from .cycle_outcomes import classify
from .cycle_reads import check_scenario, scheduled_batch
from .records import read_json, same_input


def check_save(folder, row, final):
    x, y, z = row["pos"]
    region = Path(anvil.region_folder(folder / "world")) / f"r.{x >> 9}.{z >> 9}.mca"
    chunks = anvil.read_region(region)
    cells = {name: parity_lab.saved_state(chunks, [x, height, z])
             for name, height in (("target", y), ("above", y + 1))}
    if not same_input(read_json((folder / "saved-blocks.json").read_text()), {row["id"]: cells}):
        raise ValueError(f"{folder.name}: saved item block report disagrees with the region")
    for name, state in cells.items():
        if state is None or state != final[name]:
            raise ValueError(f"{folder.name}: saved {name} disagrees with the final item read")


def replay(folder, digest, image):
    queues = {"items/" + variant for variant in parity_items.VARIANTS}
    row, = scheduled_batch(folder, digest, queues)
    case, owners = parity_items.scenario([row])
    check_scenario(folder, case)
    batch = read_batch(folder, [row], image, require_image=True)
    key = row["id"]
    classification = classify(batch)[key]
    if classification == "missing":
        raise ValueError("Incomplete item evidence")
    ticks = parity_items.TICKS
    lanes = {}
    for lane in ("java-ref", "coagulate"):
        path = folder / case["name"] / lane
        result = read_json((path / "result.json").read_text())
        if result["server"] != lane or result["scenario"] != case["name"]:
            raise ValueError(f"{lane}: wrong item lane or scenario")
        reads = parity_items.observations(case, owners, result)
        if set(reads) != {(key, "live", t) for t in ticks}:
            raise ValueError(f"{lane}: incomplete item reads")
        parity_items.verify_packets(path, result, reads[key, "live", 0])
        parity_item_save.verify_inventory(path, row, reads)
        if row["variant"] == "entity":
            differences = []
            parity_item_save.verify_target(path, row, lane, reads, differences)
            if differences:
                raise ValueError(f"{lane}: saved entity disagrees with the final item read")
        check_save(path, row, reads[key, "live", ticks[-1]])
        lanes[lane] = reads
    changed = [t for t in ticks if not same_input(lanes["java-ref"][key, "live", t],
                                                 lanes["coagulate"][key, "live", t])]
    compared = set()
    for diff in batch["differences"]:
        if diff.get("probe_id") != key or diff.get("phase") != "live":
            continue
        if diff["kind"] == "read":
            tick = diff["tick"]
            for lane in lanes:
                if not same_input(diff[lane], lanes[lane][key, "live", tick]):
                    raise ValueError(f"{lane}: wrong recorded item read")
            compared.add(tick)
        elif diff["kind"] == "observation" and diff.get("field") == "output":
            tick = diff["tick"]
            field = diff["observation"]
            for lane, label in (("java-ref", "java"), ("coagulate", "coagulate")):
                if not same_input(diff[label], lanes[lane][key, "live", tick][field]):
                    raise ValueError(f"{lane}: wrong recorded item observation")
            compared.add(tick)
    if set(changed) != compared:
        raise ValueError("Recorded item differences disagree with the changed ticks")
    return dict(id=key, classification=classification, paired_reads=len(ticks), changed_ticks=changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--selection-sha256", required=True)
    parser.add_argument("--candidate-image", required=True)
    args = parser.parse_args()
    try:
        report = replay(args.folder, args.selection_sha256, args.candidate_image)
    except (OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError, IndexError,
            EOFError, DecodeError, anvil.AnvilError, struct.error, zlib.error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
