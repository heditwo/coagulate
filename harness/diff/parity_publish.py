"""Validate a parity sample against the generated map before publication."""

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import fcntl
import hashlib
import json
import math
import os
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
    at = datetime.fromisoformat(latest["at"])
    if (at.tzinfo is None or at > datetime.now(timezone.utc) + timedelta(minutes=5)
            or not 0 <= latest["seed"] < 2**53):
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
    if rows != sample:
        raise ValueError("Sample differs from the generated probe roster")
    for field in (*COUNTS, "groups", "ci_method", "sample_sha256"):
        if not same_input(latest.get(field), expected[field]):
            raise ValueError(f"Wrong sample {field}")
    for field in ("estimate_pct", "ci95_pct"):
        value = latest.get(field)
        if (type(value) not in (int, float) or not 0 <= value <= 100
                or not math.isclose(value, expected[field], rel_tol=0, abs_tol=1e-8)):
            raise ValueError(f"Invalid sample {field}")


def validate_execution(latest, binary):
    if latest.get("candidate_sha256") != hashlib.sha256(binary.read_bytes()).hexdigest():
        raise ValueError("Sample candidate differs from the pinned local build")
    if not isinstance(latest.get("started_at"), str):
        raise ValueError("Invalid sample start time")
    started = datetime.fromisoformat(latest["started_at"])
    verified, unsupported = latest.get("verified_rows"), latest.get("unsupported")
    if (started.tzinfo is None or started > datetime.fromisoformat(latest["at"])
            or type(verified) is not int or type(unsupported) is not int
            or not 0 <= unsupported <= latest["missing"]
            or not latest["sampled"] - latest["missing"] <= verified <= latest["sampled"] - unsupported):
        raise ValueError("Invalid sample execution metadata")
    reasons = latest.get("missing_by_reason")
    if (not isinstance(reasons, dict)
            or reasons.keys() != {"unsupported", "batch_error", "unstarted", "incomplete_evidence"}
            or any(type(count) is not int or count < 0 for count in reasons.values())
            or sum(reasons.values()) != latest["missing"]
            or reasons["unsupported"] != unsupported
            or reasons["incomplete_evidence"] != verified - (latest["sampled"] - latest["missing"])
            or not parity_sample.valid_stop(latest.get("stop_reason"), reasons["unstarted"])):
        raise ValueError("Invalid missing probe counts")


def publish(run, commit):
    latest = read_json((run / "latest.json").read_text())
    if not isinstance(latest, dict) or latest.get("cycle_id") != run.resolve().name:
        raise ValueError("Report does not belong to this cycle")
    sample = read_json((run / "sample.json").read_text())
    validate(latest, sample, commit)
    validate_execution(latest, run / "source/harness/coagulate/bin/coagulate")
    ledger = Path.home() / ".local/share/coagulate/ledger.sqlite"
    classes = class_ledger.resolve_classes(ledger, {row["class"] for row in sample})
    failures = defaultdict(list)
    for row in sample:
        if row["status"] != "pass":
            failures[classes[row["class"]]["owner"]].append(row["id"])

    folder = Path.home() / ".cache/coagulate/parity"
    folder.mkdir(parents=True, exist_ok=True)
    files = {"failures.json": dict(failures), "sample.json": sample, "latest.json": latest}
    with (folder / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        current = folder / "current"
        published = current.resolve(strict=True) if current.is_symlink() else folder
        previous = published / "latest.json"
        if published != folder and not previous.is_file():
            raise ValueError("Missing current report")
        if previous.exists():
            old = read_json(previous.read_text())
            old_time = datetime.fromisoformat(old["at"])
            new_time = datetime.fromisoformat(latest["at"])
            if old_time > new_time:
                raise ValueError("A newer report is already published")
            if old_time == new_time:
                if not same_input(old, latest):
                    raise ValueError("A conflicting report at the same time is already published")
                if published != folder and all((published / name).is_file()
                                               and same_input(read_json((published / name).read_text()), data)
                                               for name, data in files.items()):
                    with TemporaryDirectory(dir=folder) as directory:
                        link_reports(folder, Path(directory), files)
                    return
        publish_generation(folder, files)


def link_reports(folder, pending, files):
    for name in files:
        path = folder / name
        target = Path("current") / name
        if not path.is_symlink() or path.readlink() != target:
            link = pending / name
            link.symlink_to(target)
            link.replace(path)


def restore_staged(staged, destination, identity):
    try:
        current = destination.lstat()
    except FileNotFoundError:
        return
    if os.path.samestat(identity, current) and not staged.exists():
        destination.rename(staged)


def move_staged(staged, destination):
    identity = staged.lstat()
    try:
        staged.rename(destination)
    except OSError:
        # A filesystem can report failure after it has completed the rename.
        restore_staged(staged, destination, identity)
        raise
    return identity


def migrate_legacy(folder, pending, files):
    staged = pending / "legacy"
    staged.mkdir(mode=0o700)
    for name in files:
        source = folder / name
        if source.is_file():
            (staged / name).write_bytes(source.read_bytes())
    backup = folder / f"legacy-{pending.name}"
    identity = move_staged(staged, backup)
    current = folder / "current"
    try:
        current.symlink_to(backup.name)
    except OSError:
        if not current.is_symlink() or current.readlink() != Path(backup.name):
            restore_staged(staged, backup, identity)
        raise


def publish_generation(folder, files):
    """Readers of multiple files must resolve current once before opening them."""
    current = folder / "current"
    with TemporaryDirectory(dir=folder) as directory:
        pending = Path(directory)
        generation = pending / "report"
        generation.mkdir()
        for name, data in files.items():
            (generation / name).write_text(json.dumps(data, indent=2, allow_nan=False) + "\n")
        if not current.is_symlink() and (folder / "latest.json").exists():
            migrate_legacy(folder, pending, files)
        destination = folder / f"report-{pending.name}"
        link = pending / "current"
        link.symlink_to(destination.name)
        existing = [name for name in files if (current / name).is_file()]
        if existing:
            link_reports(folder, pending, existing)
        identity = move_staged(generation, destination)
        try:
            link.replace(current)
        except OSError:
            # Only a switch that did not take effect leaves the staged link in place.
            if link.is_symlink():
                restore_staged(generation, destination, identity)
            raise
        if len(existing) != len(files):
            link_reports(folder, pending, [name for name in files if name not in existing])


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
