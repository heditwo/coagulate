"""Replay one scheduled GameTest rotation against both live and saved evidence."""

import argparse
from pathlib import Path
import zlib

from harness.diff import anvil, parity_gametests
from harness.joinkit.wire import DecodeError, Tag
from .batch_reads import read_batch
from .cycle_outcomes import classify
from .cycle_reads import scheduled_batch
from .records import read_json, same_input


def replay(folder, rotation, image, digest):
    rows = list(parity_gametests.manifest_probes("gametests", rotation))
    case, owners = parity_gametests.scenario(rows)
    row, = rows
    key = row["id"]
    selection = read_json((folder.parent / "selection.json").read_text())["probes"]
    if not same_input([p for p in selection if p["id"] == key], [row | {"group": "gametests"}]):
        raise ValueError("Wrong sampled GameTest")
    schedule = read_json((folder.parent / "schedule.json").read_text())
    queue = "gametests/" + rotation
    slots = [(f"{i:04d}", entry) for i, entry in enumerate(schedule)
             if entry["queue"] == queue or key in entry["probes"]]
    expected = {"queue": queue, "index": 0, "probes": [key]}
    if len(slots) != 1 or slots[0][0] != folder.name or not same_input(slots[0][1], expected):
        raise ValueError("Wrong scheduled GameTest")
    if digest is not None and not same_input(scheduled_batch(folder, digest, {queue}), rows):
        raise ValueError("Wrong regenerated GameTest")
    batch = read_batch(folder, rows, image, require_image=True)
    classification = classify(batch)[key]
    scenario = folder / case["name"]
    for path in (folder / "cases" / (case["name"] + ".json"), scenario / "scenario.json"):
        if not same_input(read_json(path.read_text()), case):
            raise ValueError(f"Wrong GameTest scenario: {path}")
    lanes = {}
    for lane in ("java-ref", "coagulate"):
        path = scenario / lane
        result = read_json((path / "result.json").read_text())
        if result["server"] != lane:
            raise ValueError(f"Wrong GameTest lane: {lane}")
        reads = parity_gametests.observations(case, owners, result)
        lanes[lane] = reads
        parity_gametests.verify_save(path, row, reads)
        tickets = path / "world/dimensions/minecraft/overworld/data/minecraft/chunk_tickets.dat"
        if anvil.read_nbt_file(tickets, typed=True) != Tag("compound", {
                "DataVersion": Tag("int", 5141), "data": Tag("compound", {})}):
            raise ValueError(f"{lane}: expected empty saved GameTest chunk tickets")
    if classification == "pass" and not same_input(lanes["java-ref"], lanes["coagulate"]):
        raise ValueError("Stored GameTest pass disagrees with the instance reads")
    return len(owners), classification


def check_batch(folder, rotation, image):
    return replay(folder, rotation, image, None)[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("rotation", choices=parity_gametests.VARIANTS)
    parser.add_argument("--candidate-image", required=True)
    parser.add_argument("--selection-sha256")
    args = parser.parse_args()
    try:
        count, classification = replay(args.folder, args.rotation, args.candidate_image, args.selection_sha256)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError, IndexError,
            EOFError, DecodeError, anvil.AnvilError, zlib.error) as error:
        parser.error(str(error))
    print(f"Verified {count} frozen reads and the saved instance and empty chunk tickets per lane.")
    print(f"Recorded classification: {classification}. Full worlds remain unchecked.")


if __name__ == "__main__":
    main()
