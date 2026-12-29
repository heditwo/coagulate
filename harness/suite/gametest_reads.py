"""Replay one scheduled GameTest rotation against both live and saved evidence."""

import argparse
from pathlib import Path

from harness.diff import anvil, parity_gametests
from .batch_reads import check_roster
from .records import read_json, same_input


def check_batch(folder, rotation, image):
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
    check_roster(folder, rows, image)
    scenario = folder / case["name"]
    for path in (folder / "cases" / (case["name"] + ".json"), scenario / "scenario.json"):
        if not same_input(read_json(path.read_text()), case):
            raise ValueError(f"Wrong GameTest scenario: {path}")
    for lane in ("java-ref", "coagulate"):
        path = scenario / lane
        result = read_json((path / "result.json").read_text())
        if result["server"] != lane:
            raise ValueError(f"Wrong GameTest lane: {lane}")
        reads = parity_gametests.observations(case, owners, result)
        parity_gametests.verify_save(path, row, reads)
    return len(owners)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("rotation", choices=parity_gametests.VARIANTS)
    parser.add_argument("--candidate-image", required=True)
    args = parser.parse_args()
    try:
        count = check_batch(args.folder, args.rotation, args.candidate_image)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, anvil.AnvilError) as error:
        parser.error(str(error))
    print(f"Verified {count} frozen reads and the saved instance per lane. Full worlds and parity remain unchecked.")


if __name__ == "__main__":
    main()
