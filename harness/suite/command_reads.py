"""Show both raw RCON replies for a scheduled execute or redirect probe."""

import argparse
import json
from pathlib import Path
import zlib

from harness.diff import anvil, compare_runs, parity_commands, parity_map
from harness.joinkit.wire import DecodeError
from .batch_reads import read_batch
from .cycle_reads import check_scenario, scheduled_batch
from .records import read_json, same_input


def check_command(folder, digest, image):
    row, = scheduled_batch(folder, digest, {"commands/execute", "commands/redirect"})
    case, owners = parity_commands.scenario([row])
    check_scenario(folder, case)
    index, = owners
    batch = read_batch(folder, [row], image, require_image=True)
    outcome, = batch["parity"]
    results = {}
    command = row["details"]["command"]
    replies = {}
    observations = {}
    for lane in ("java-ref", "coagulate"):
        path = folder / case["name"] / lane
        result = read_json((path / "result.json").read_text())
        results[lane] = result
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
            if not same_input(batch["missing_reads"], [[row["id"], "live", 0]]):
                raise ValueError("Empty reference reply without a missing read") from error
        parity_commands.verify_lane(path, result)
        replies[lane] = step["output"]
    check_comparison(batch, row, case, owners, results, observations)
    return dict(id=row["id"], status=outcome["status"], step=index, command=command, replies=replies)


def check_comparison(batch, row, case, owners, results, observations):
    index, = owners
    differences = batch["differences"]
    if not isinstance(differences, list) or not all(isinstance(d, dict) for d in differences):
        raise ValueError("Invalid command differences")
    observed = [d for d in differences if d.get("kind") == "observation"]
    expected = [compare_runs._brief(d) for d in compare_runs.compare_steps(case["name"], results)
                if d["kind"] == "observation"]
    for diff in expected:
        if diff["key"].startswith(f"step {index} "):
            diff.update(probe_id=row["id"], phase="live", tick=0, observation=owners[index][2])
    inputs = [d for d in differences if d.get("kind") != "read"
              and not (d.get("kind") == "run" and d.get("error") == "missing lane")]
    replay = parity_map.batch_report([row], observations, inputs)
    replay["missing_reads"] = list(map(list, replay["missing_reads"]))
    for lane, keys in replay.get("missing_reads_by_server", {}).items():
        replay["missing_reads_by_server"][lane] = list(map(list, keys))
    fields = ("parity", "missing_reads", "differences")
    optional = ("missing_reads_by_server", "unassigned")
    if (not same_input(observed, expected)
            or any(not same_input(batch[key], replay[key]) for key in fields)
            or any(key in batch and not same_input(batch[key], replay[key]) for key in optional)):
        raise ValueError(f"Stored command {batch['parity'][0]['status']} disagrees with the evidence")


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
