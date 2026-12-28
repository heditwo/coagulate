"""Check generated command syntax with vanilla's function compiler."""

import argparse
import hashlib
import json
from pathlib import Path
import re

from . import data_map, parity_map


def functions(rows):
    for row in rows:
        command = row["details"]["command"]
        if (not command or command.strip() != command or command.splitlines() != [command]
                or command.startswith(("#", "/", "$")) or command.endswith("\\")):
            raise ValueError(f"Invalid command probe: {row['id']}")
        key = hashlib.sha256((row["id"] + "\n" + command).encode()).hexdigest()
        yield key, row, f"{command}\n/stop_here_{key}\n"


def write_pack(folder, rows):
    directory = folder / "data/check/function"
    folder.mkdir()
    directory.mkdir(parents=True)
    metadata = data_map.pack_metadata("Check command syntax", data_map.pack_format())
    (folder / "pack.mcmeta").write_text(json.dumps(metadata))
    for key, _, text in functions(rows):
        with (directory / f"{key}.mcfunction").open("x") as file:
            file.write(text)


def check_log(log, rows):
    expected = {key: row for key, row, _ in functions(rows)}
    if not expected or len(expected) != len(rows):
        raise ValueError("Empty or duplicate command probes")
    parts = re.split(r"Failed to load function check:(\S+)", log)
    failures = []
    for key, message in zip(parts[1::2], parts[2::2], strict=True):
        if key not in expected:
            raise ValueError(f"Unexpected or duplicate function: {key}")
        row = expected.pop(key)
        first = "Whilst parsing command on line 1:" in message
        second = f"Unknown or invalid command '/stop_here_{key}' on line 2" in message
        if first == second:
            raise ValueError(f"Missing or conflicting parser result for {row['id']}")
        rejected = ("Incorrect argument for command at position 9: gamerule <--[HERE]"
                    if row["entry"] == "gamerule" else
                    "Unknown or incomplete command. See below for error at position 0: <--[HERE]")
        if second != row["details"]["available"] or (first and f"line 1: {rejected}" not in message):
            failures.append(row["id"] + ": " + row["details"]["command"])
    if expected:
        raise ValueError(f"Missing {len(expected)} command parser results")
    if failures:
        raise ValueError("Unexpected command parser results:\n" + "\n".join(failures))
    return len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--pack", type=Path)
    action.add_argument("--log", type=Path)
    args = parser.parse_args()
    rows = list(parity_map.probes("commands"))
    if args.pack:
        write_pack(args.pack, rows)
    else:
        print(f"{check_log(args.log.read_text(), rows)} command syntax checks passed")


if __name__ == "__main__":
    main()
