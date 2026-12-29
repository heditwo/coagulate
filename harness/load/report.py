"""Check each requested load stage before reporting a successful run."""

import json
import math
from pathlib import Path
import sys


def positive_seconds(text):
    seconds = float(text)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Expected a finite, positive duration")
    return seconds


def stage_counts(text):
    counts = [int(value) for value in text.split(",")]
    if counts[0] <= 0 or counts != sorted(counts):
        raise ValueError("Expected positive, nondecreasing bot counts")
    return counts


def validate(data, server, counts):
    if data["server"] != server:
        raise ValueError(f"Expected a report for {server}")
    if data["errors"] != []:
        raise ValueError(f"Load errors: {data['errors']}")
    stages = data["stages"]
    if not isinstance(stages, list) or len(stages) != len(counts):
        raise ValueError(f"Expected stages {counts}")
    previous_late = 0
    previous_moves = 0
    for index, (stage, count) in enumerate(zip(stages, counts), 1):
        if type(stage["bots"]) is not int or stage["bots"] != count:
            raise ValueError(f"Expected {count} bots")
        samples = stage["samples"]
        if not isinstance(samples, list) or not samples:
            raise ValueError(f"No samples for {count} bots")
        measured = False
        for sample in samples:
            late = sample.get("late_ticks") if isinstance(sample, dict) else None
            if type(late) is not int or late < 0:
                raise ValueError(f"Invalid late_ticks in stage {index}")
            if late < previous_late:
                raise ValueError(f"late_ticks decreased in stage {index}")
            previous_late = late
            moves = sample.get("moves")
            if type(moves) is not int or moves < 0:
                raise ValueError(f"Invalid moves in stage {index}")
            if moves < previous_moves:
                raise ValueError(f"moves decreased in stage {index}")
            if late > moves:
                raise ValueError(f"late_ticks exceeded moves in stage {index}")
            previous_moves = moves
            for field in ("bots", "alive"):
                if type(sample[field]) is not int or sample[field] != count:
                    raise ValueError(f"Expected {count} active bots, got {field}={sample[field]}")
            tick = sample["tick"]
            if tick is None:
                continue
            if not isinstance(tick, dict) or any(
                    type(value) not in (int, float) or value < 0 or not math.isfinite(value)
                    for value in (tick.get("mean_ms"), tick.get("p99_ms"))):
                raise ValueError(f"Invalid tick measurement in stage {index}")
            measured = True
        if not measured:
            raise ValueError(f"No usable tick measurements in stage {index} ({count} bots)")
    joins = data["joins"]
    if not isinstance(joins, list) or len(joins) != counts[-1]:
        raise ValueError(f"Expected {counts[-1]} successful joins")
    names = [join["bot"] for join in joins]
    if not all(isinstance(name, str) and name for name in names) or len(set(names)) != len(names):
        raise ValueError("Expected distinct bot names in the join report")


def summarize(out, servers, counts, *, require_exit=False):
    # Only the host has the suite modules. The swarm container shares validate().
    from harness.suite.records import read_json

    summary = {}
    failed = False
    for server in servers:
        errors = []
        path = out / f"{server}.exit"
        if require_exit or path.exists():
            try:
                code = read_json(path.read_text())
                if type(code) is not int or not 0 <= code <= 255:
                    raise ValueError("Invalid runner exit code")
                if code:
                    errors.append(f"Load runner exited with code {code}")
            except (OSError, ValueError) as error:
                errors.append(str(error))
        try:
            data = read_json((out / f"{server}.json").read_text())
            validate(data, server, counts)
            summary[server] = [
                {"bots": stage["bots"],
                 "mean_ms": [s["tick"]["mean_ms"] for s in stage["samples"] if s["tick"]],
                 "p99_ms": [s["tick"]["p99_ms"] for s in stage["samples"] if s["tick"]],
                 "alive": [s["alive"] for s in stage["samples"]],
                 "moves": stage["samples"][-1]["moves"],
                 "late_ticks": stage["samples"][-1]["late_ticks"]}
                for stage in data["stages"]]
        except (OSError, ValueError, TypeError, KeyError, OverflowError) as error:
            errors.append(str(error))
        summary[server + "_errors"] = errors
        for error in errors:
            failed = True
            print(f"{server}: {error}", file=sys.stderr)
    text = json.dumps(summary, indent=1, allow_nan=False)
    (out / "summary.json").write_text(text + "\n")
    print(text)
    return int(failed)


if __name__ == "__main__":
    sys.exit(summarize(Path(sys.argv[1]), sys.argv[3:], stage_counts(sys.argv[2]), require_exit=True))
