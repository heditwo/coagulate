"""Validate a parity sample against the generated map before publication."""

import argparse
from collections import defaultdict
from datetime import datetime
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from harness.diff import parity_sample
from harness.suite import class_ledger, parity_report
from harness.suite.records import read_json, same_input

COUNTS = ("population", "sampled", "passed", "failed", "missing")


def validate(latest, sample, commit):
    if (not isinstance(latest, dict) or latest.get("commit") != commit or not re.fullmatch("[0-9a-f]{7,40}", commit)
            or latest.get("method") != "sample" or type(latest.get("seed")) is not int
            or not isinstance(latest.get("at"), str)):
        raise ValueError("Invalid sample metadata or commit")
    if datetime.fromisoformat(latest["at"]).tzinfo is None or not 0 <= latest["seed"] < 2**53:
        raise ValueError("Invalid sample time or seed")
    if not isinstance(sample, list) or not sample:
        raise ValueError("Expected a nonempty sample")
    statuses = {}
    for row in sample:
        if (not isinstance(row, dict) or row.keys() != {"id", "group", "class", "status"}
                or not all(isinstance(v, str) and v.strip() for v in row.values())
                or row["status"] not in ("pass", "fail", "missing")):
            raise ValueError("Invalid sample row")
        key = row["id"]
        if key in statuses:
            raise ValueError(f"Duplicate sample ID: {key}")
        statuses[key] = row["status"]
    if all(status == "missing" for status in statuses.values()):
        raise ValueError("All sampled probes are missing")

    plan = ({key: row[key] for key in ("id", "group", "class")} for row in parity_report.all_probes())
    seed = latest["seed"]
    selected, populations = parity_sample.draw(plan, parity_sample.SAMPLE_SIZE, seed)
    expected, rows = parity_sample.report(commit, seed, populations, selected, statuses)
    if {row["id"]: row for row in rows} != {row["id"]: row for row in sample}:
        raise ValueError("Sample differs from the generated probe roster")
    for field in (*COUNTS, "groups"):
        if not same_input(latest.get(field), expected[field]):
            raise ValueError(f"Wrong sample {field}")
    for field in ("estimate_pct", "ci95_pct"):
        value = latest.get(field)
        if (type(value) not in (int, float) or not 0 <= value <= 100
                or not math.isclose(value, expected[field], rel_tol=0, abs_tol=1e-8)):
            raise ValueError(f"Invalid sample {field}")


def publish(run, commit):
    latest = read_json((run / "latest.json").read_text())
    sample = read_json((run / "sample.json").read_text())
    validate(latest, sample, commit)
    ledger = Path.home() / ".local/share/coagulate/ledger.sqlite"
    classes = class_ledger.resolve_classes(ledger, {row["class"] for row in sample})
    failures = defaultdict(list)
    for row in sample:
        if row["status"] != "pass":
            failures[classes[row["class"]]["owner"]].append(row["id"])

    folder = Path.home() / ".cache/coagulate/parity"
    folder.mkdir(parents=True, exist_ok=True)
    previous = folder / "latest.json"
    if previous.exists():
        old = read_json(previous.read_text())
        if datetime.fromisoformat(old["at"]) > datetime.fromisoformat(latest["at"]):
            raise ValueError("A newer report is already published")
    files = {"failures.json": failures, "sample.json": sample, "latest.json": latest}
    with TemporaryDirectory(dir=folder) as directory:
        pending = Path(directory)
        for name, data in files.items():
            (pending / name).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
        for name in files:
            (pending / name).replace(folder / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    try:
        publish(args.run, args.commit)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
