"""Show both raw RCON replies for a scheduled execute or redirect probe."""

import argparse
import json
from pathlib import Path
import zlib

from harness.diff import anvil, parity_commands, parity_map
from harness.joinkit.wire import DecodeError
from .batch_reads import check_roster
from .cycle_reads import check_scenario, scheduled_batch
from .records import read_json, same_input


def check_command(folder, digest, image):
    row, = scheduled_batch(folder, digest, {"commands/execute", "commands/redirect"})
    case, owners = parity_commands.scenario([row])
    check_scenario(folder, case)
    index, = owners
    outcome, = check_roster(folder, [row], image, require_image=True)
    command = row["details"]["command"]
    replies = {}
    observations = {}
    for lane in ("java-ref", "coagulate"):
        path = folder / case["name"] / lane
        result = read_json((path / "result.json").read_text())
        step = result["steps"][index]
        if (result["server"] != lane or step["kind"] != "rcon" or step["input"] != command
                or not same_input(step["step"], index)):
            raise ValueError(f"{lane}: wrong command record")
        try:
            observations[lane] = parity_commands.observations(case, owners, result)
        except ValueError as error:
            if (lane != "java-ref" or str(error) != "vanilla rejected the generated command"
                    or outcome["status"] != "missing" or step.get("output") != ""):
                raise
            batch = read_json((folder / "batch.json").read_text())
            if not same_input(batch["missing_reads"], [[row["id"], "live", 0]]):
                raise ValueError("Empty reference reply without a missing read") from error
        parity_commands.verify_lane(path, result)
        replies[lane] = step["output"]
    if outcome["status"] == "pass":
        batch = read_json((folder / "batch.json").read_text())
        replay = parity_map.batch_report([row], observations, [])
        fields = ("parity", "missing_reads", "differences")
        optional = ("missing_reads_by_server", "unassigned")
        if (not same_input(replay["parity"], [outcome])
                or any(not same_input(batch[key], replay[key]) for key in fields)
                or any(key in batch and not same_input(batch[key], replay[key]) for key in optional)):
            raise ValueError("Stored command pass disagrees with the evidence")
    return dict(id=row["id"], status=outcome["status"], step=index, command=command, replies=replies)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--selection-sha256", required=True)
    parser.add_argument("--candidate-image", required=True)
    args = parser.parse_args()
    try:
        report = check_command(args.folder, args.selection_sha256, args.candidate_image)
    except (OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError, IndexError,
            EOFError, DecodeError, anvil.AnvilError, zlib.error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return int(report["status"] == "missing")


if __name__ == "__main__":
    raise SystemExit(main())
