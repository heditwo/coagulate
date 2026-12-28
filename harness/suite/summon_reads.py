"""Verify frozen summon reads. This gives no saved-world or parity credit."""

import argparse
from itertools import islice
from pathlib import Path

from harness.diff import canon, parity_summon, plan
from .vehicles import captured_labels
from .batch_reads import check_roster
from .entity_data import tagged_entity_data
from .parity_map import probes
from .records import read_json, same_input
from .results import TIME


def summon_batch(index, size):
    if index < 0 or not 1 <= size <= 256:
        raise ValueError("Invalid batch number or size")
    rows = list(islice(probes("entities", "summon"), index * size, (index + 1) * size))
    if not rows:
        raise ValueError("No such summon batch")
    return rows


def vehicle_labels(rows):
    vehicles = {row["entry"]: row["id"] for row in rows if row["class"] in ("Boat", "ChestBoat", "Raft", "ChestRaft")}
    if not vehicles:
        return {}
    return {vehicles[name]: label for name, label in captured_labels(vehicles).items()}


def check_lane(rows, lane, result):
    if (result.get("server") != lane or result.get("scenario") != "summon"
            or result.get("error") or result.get("bots") != {}):
        raise ValueError(f"Invalid summon lane: {lane}")
    scenario, owners = parity_summon.summon(rows)
    labels = vehicle_labels(rows)
    expected = plan.expected(scenario)
    records = result["steps"]
    if not isinstance(records, list) or len(records) != len(expected):
        raise ValueError(f"Incomplete summon lane: {lane}")
    for wanted, record in zip(expected, records):
        if (not isinstance(record, dict) or record.get("error") or record.get("errors")
                or not same_input({k: record.get(k) for k in wanted}, wanted)
                or "output" not in record):
            raise ValueError(f"{lane} step {wanted['step']}: invalid record")
        command, output = wanted["input"], record["output"]
        if wanted["kind"] == "wait_ticks":
            valid = output is None
        elif "expect" in wanted:
            valid = output == wanted["expect"]
        elif command == "time query gametime":
            valid = isinstance(output, str) and TIME.fullmatch(output)
        elif command.startswith("gamerule "):
            _, rule, value = command.split()
            valid = output == f"Game rule {rule} is now set to {value}"
        elif command.startswith("forceload add "):
            x, z = map(int, command.split()[2:])
            valid = output == f"Marked chunk [{x // 16}, {z // 16}] in minecraft:overworld to be force loaded"
        elif command.startswith("tick step "):
            valid = output == f"Stepping {command.split()[-1]} tick(s)"
        elif command.startswith("summon "):
            label = labels.get(owners[wanted["step"]])
            prefix = "Summoned new "
            valid = (output == prefix + label if label else
                     isinstance(output, str) and output.startswith(prefix) and output[len(prefix):].strip())
        else:
            valid = command.startswith("data get entity ") and isinstance(output, str)
        if not valid:
            raise ValueError(f"{lane} step {wanted['step']}: invalid reply")
    reads = parity_summon.observations(scenario, owners, result)
    for row in rows:
        for tick in parity_summon.TICKS:
            output = reads.get((row["id"], "live", tick))
            if not output or not tagged_entity_data(row["details"]["tag"], output):
                raise ValueError(f"{lane} {row['id']}: invalid entity data at tick {tick}")
            if row["id"] in labels and output.partition(canon.ENTITY_DATA)[0] != labels[row["id"]]:
                raise ValueError(f"{lane} {row['id']}: wrong vehicle label at tick {tick}")
    return len(reads)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--batch", type=int, required=True)
    parser.add_argument("--size", type=int, required=True)
    parser.add_argument("--candidate-image")
    args = parser.parse_args()
    try:
        rows = summon_batch(args.batch, args.size)
        check_roster(args.folder, rows, args.candidate_image)
        for lane in ("java-ref", "coagulate"):
            result = read_json((args.folder / "summon" / lane / "result.json").read_text())
            count = check_lane(rows, lane, result)
            print(f"{lane}: verified {count} frozen summon reads.")
    except (OSError, KeyError, TypeError, ValueError, OverflowError) as error:
        parser.error(str(error))
    print("Saved worlds and parity remain unchecked.")


if __name__ == "__main__":
    main()
