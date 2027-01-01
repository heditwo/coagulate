"""Verify frozen summon reads and optionally compare the saved entity vectors."""

import argparse
from itertools import islice
import math
from pathlib import Path
import zlib

from harness.diff import anvil, canon, parity_summon, plan, snbt
from harness.joinkit.wire import DecodeError, Tag
from .vehicles import captured_labels, saved_entities
from .batch_reads import check_roster
from .cycle_reads import check_scenario, scheduled_batch
from .entity_data import tagged_entity_data
from .parity_map import probes
from .records import read_json, same_input
from .saved import component_value


def summon_batch(index, size):
    if index < 0 or not 1 <= size <= 256:
        raise ValueError("Invalid batch number or size")
    rows = list(islice(probes("entities", "summon"), index * size, (index + 1) * size))
    if not rows:
        raise ValueError("No such summon batch")
    return rows


def scheduled_rows(folder, digest):
    rows = scheduled_batch(folder, digest, {"entities/summon"})
    manifest = {row["id"]: row for row in probes("entities", "summon")}
    if not same_input(rows, [manifest[row["id"]] for row in rows]):
        raise ValueError("Wrong sampled summon inputs")
    scenario, _ = parity_summon.summon(rows)
    check_scenario(folder, scenario)
    return rows


def vehicle_labels(rows):
    vehicles = {row["entry"]: row["id"] for row in rows if row["class"] in ("Boat", "ChestBoat", "Raft", "ChestRaft")}
    if not vehicles:
        return {}
    return {vehicles[name]: label for name, label in captured_labels(vehicles).items()}


def check_saved_vectors(world, rows, reads):
    chunks = anvil.read_chunks(world, kind="entities", typed=True)
    entities = list(saved_entities(chunks))
    for row in rows:
        key = row["id"]
        reply = reads[key, "live", parity_summon.TICKS[-1]]
        live = snbt.parse(reply.partition(canon.ENTITY_DATA)[2])
        uuid = component_value(live["UUID"])
        tag = Tag("string", row["details"]["tag"])
        matches = [(coord, root, e) for coord, root, e in entities
                   if e.get("UUID") == uuid or ("Tags" in e and tag in e["Tags"].value)]
        if len(matches) != 1:
            raise ValueError(f"{key}: expected one saved entity")
        coord, root, entity = matches[0]
        expected = tuple(math.floor(float(live["Pos"][i][:-1])) >> 4 for i in (0, 2))
        if (not root or coord != expected or chunks[coord].value.get("Position") != Tag("int_array", list(coord))
                or entity.get("id") != Tag("string", row["entry"])):
            raise ValueError(f"{key}: wrong saved entity or chunk")
        for field in ("UUID", "Tags", "Pos", "Motion", "Rotation"):
            if field not in entity or component_value(entity[field]) != component_value(live[field]):
                raise ValueError(f"{key}: saved {field} differs from the final live read")


def check_lane(rows, lane, result, *, world=None):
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
        elif wanted["kind"] == "freeze_at":
            valid = output == plan.frozen_reply(command)
        elif "expect" in wanted:
            valid = output == wanted["expect"]
        elif command == "time query gametime":
            valid = plan.game_time(output) is not None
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
    if world is not None:
        check_saved_vectors(world, rows, reads)
    return len(reads)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--batch", type=int)
    source.add_argument("--selection-sha256")
    parser.add_argument("--size", type=int)
    parser.add_argument("--saved-vectors", action="store_true")
    parser.add_argument("--candidate-image")
    args = parser.parse_args()
    try:
        if (args.batch is None) != (args.size is None):
            parser.error("Use --size with --batch only")
        rows = (scheduled_rows(args.folder, args.selection_sha256) if args.batch is None
                else summon_batch(args.batch, args.size))
        check_roster(args.folder, rows, args.candidate_image, require_image=args.batch is None)
        for lane in ("java-ref", "coagulate"):
            folder = args.folder / "summon" / lane
            result = read_json((folder / "result.json").read_text())
            count = check_lane(rows, lane, result, world=folder / "world" if args.saved_vectors else None)
            print(f"{lane}: verified {count} frozen summon reads.")
            if args.saved_vectors:
                print(f"{lane}: verified saved entity vectors. Count: {len(rows)}.")
    except (OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError, IndexError,
            EOFError, DecodeError, anvil.AnvilError, zlib.error) as error:
        parser.error(str(error))
    print("Full saved worlds and parity remain unchecked.")


if __name__ == "__main__":
    main()
