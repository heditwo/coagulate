"""Summarize paired chat barrier timings from archived scenario directories.

Run python3 -m harness.diff.barrier_times <scenario-folder> ... .
The remainder includes client processing and scheduling. It is not a network latency measurement.
"""

import argparse
import json
from pathlib import Path
from statistics import median

from harness.diff.compare_runs import CANDIDATE, REFERENCE, read_result
from harness.suite.records import same_input


def timings(step):
    timing = step.get("timing_ns")
    if not isinstance(timing, dict) or step.get("error"):
        raise ValueError("Missing timing or failed step")
    sync = timing.get("sync", {})
    commands = timing.get("tellraw", {})
    if not isinstance(sync, dict) or not isinstance(commands, dict) or sync.keys() != commands.keys():
        raise ValueError("Expected a command duration for each chat barrier")
    result = {}
    for player, total in sync.items():
        command = commands[player]
        if type(total) is not int or type(command) is not int or not 0 <= command <= total:
            raise ValueError(f"Invalid barrier duration for {player}")
        result[player] = (total, command, total - command)
    return result


def distribution(values):
    ordered = sorted(values)
    return {"median_ns": median(ordered), "p95_ns": ordered[(95 * len(ordered) - 1) // 100]}


def summarize(folders):
    samples = {REFERENCE: [], CANDIDATE: []}
    seen = set()
    for folder in folders:
        folder = folder.resolve()
        if folder in seen:
            raise ValueError(f"Repeated scenario directory: {folder}")
        seen.add(folder)
        runs = [read_result(folder / lane / "result.json", folder.name, lane) for lane in samples]
        if any(run.get("error") or any(bot["errors"] for bot in run["bots"].values()) for run in runs):
            raise ValueError(f"Failed run in {folder}")
        before = len(samples[REFERENCE])
        joined = set()
        for index, (left, right) in enumerate(zip(*(run["steps"] for run in runs), strict=True)):
            if not same_input(left["step"], index):
                raise ValueError(f"Unexpected step number in {folder} at index {index}")
            if any(not same_input(left[field], right[field]) for field in ("step", "phase", "kind", "input")):
                raise ValueError(f"Different steps in {folder}")
            a, b = timings(left), timings(right)
            if a.keys() != b.keys():
                raise ValueError(f"Different barrier players in {folder} at step {left['step']}")
            if left["kind"] == "join":
                joined.add(left["input"])
            elif left["kind"] == "leave":
                joined.discard(left["input"])
            for player in a:
                if player not in joined:
                    raise ValueError(f"Barrier for inactive player {player} in {folder} at step {index}")
                for run in runs:
                    if player not in run["bots"]:
                        raise ValueError(f"Missing bot record for {player} on {run['server']} in {folder} at step {index}")
                samples[REFERENCE].append(a[player])
                samples[CANDIDATE].append(b[player])
        if len(samples[REFERENCE]) == before:
            raise ValueError(f"No paired chat barriers in {folder}")
    if not seen:
        raise ValueError("No scenario directories")
    report = {"scenarios": len(seen), "pairs": len(samples[REFERENCE])}
    for lane, rows in samples.items():
        report[lane] = dict(zip(("sync", "tellraw", "remainder"), map(distribution, zip(*rows)), strict=True))
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", type=Path, nargs="+")
    try:
        print(json.dumps(summarize(parser.parse_args().folders), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
