"""Check completed cycle batches and estimate the earliest slot below 10% missing."""

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from harness.diff import parity_schedule
from harness.suite.batch_reads import read_batch
from harness.suite.cycle_outcomes import classify
from harness.suite.difference_ranking import DifferenceRanking
from harness.suite.block_pads import compact_batch
from harness.suite.parity_map import TIMED_BLOCK_VARIANTS
from harness.suite.records import read_json, same_input


def require(path, expected):
    if not same_input(read_json(path.read_text()), expected):
        raise ValueError(f"Unexpected cycle record: {path}")


def plan(root, digest):
    raw = (root / "selection.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Wrong selection SHA-256")
    selection = read_json(raw)
    rows = selection["probes"]
    unsupported = {}
    queues = parity_schedule.queues(deepcopy(rows), selection["seed"], unsupported=unsupported, compact=True)
    ordered = parity_schedule.checked_schedule(rows, queues, unsupported)
    require(root / "unsupported.json", unsupported)
    require(root / "planned.json", {q: len(parts) for q, parts in queues.items()})
    schedule = [dict(queue=q, index=i, probes=[row["id"] for row in batch]) for q, i, batch in ordered]
    require(root / "schedule.json", schedule)
    return ordered, schedule, len(unsupported)


def scheduled_batch(folder, digest, queues):
    ordered, _, _ = plan(folder.parent, digest)
    slot = int(folder.name)
    if (not 0 <= slot < len(ordered) or folder.name != f"{slot:04d}"
            or ordered[slot][0] not in queues or (folder.parent / f"{slot:04d}-error.json").exists()):
        raise ValueError("Invalid scheduled slot")
    return ordered[slot][2]


def check_scenario(folder, scenario):
    name = scenario["name"]
    for path in (folder / "cases" / (name + ".json"), folder / name / "scenario.json"):
        require(path, scenario)


def check_slot(root, slot, rows, expected, ranking=None):
    folder = root / f"{slot:04d}"
    error = root / f"{slot:04d}-error.json"
    if error.exists():
        record = read_json(error.read_text())
        if not same_input({key: record[key] for key in expected}, expected):
            raise ValueError(f"Wrong failed batch: {slot}")
        return Counter(batch_error=len(rows))
    if rows[0]["registry"] == "block" and rows[0]["variant"] in TIMED_BLOCK_VARIANTS:
        rows = compact_batch(rows)
        require(root / f"{slot:04d}-layout.json", [dict(id=r["id"], pos=r["pos"]) for r in rows])
    batch = read_batch(folder, rows, None, require_image=True)
    classes = classify(batch)
    if ranking is not None:
        ranking.add(slot, batch, classes)
    return Counter(classes.values())


def audit(root, digest, through, *, top=0):
    if top < 0:
        raise ValueError("Negative ranking limit")
    ranking = DifferenceRanking() if top else None
    ordered, schedule, unsupported = plan(root, digest)
    if not 0 <= through < len(ordered):
        raise ValueError("Last completed slot outside schedule")
    counts = Counter()
    for slot, (_, _, rows) in enumerate(ordered[:through + 1]):
        counts.update(check_slot(root, slot, rows, schedule[slot], ranking))
    pending = [len(rows) for _, _, rows in ordered[through + 1:]]
    missing = dict(unsupported=unsupported, batch_error=counts["batch_error"],
                   incomplete_evidence=counts["missing"], unstarted=sum(pending))
    failures = dict(direct=counts["direct"], shared=counts["shared"])
    total = counts["pass"] + sum(failures.values()) + sum(missing.values())
    remaining = sum(missing.values())
    earliest = through
    for size in pending:
        if remaining * 10 < total:
            break
        remaining -= size
        earliest += 1
    report = dict(through=through, total=total, passed=counts["pass"], failed=sum(failures.values()),
                  failed_by_cause=failures, missing=sum(missing.values()), missing_by_reason=missing,
                  earliest_below_ten_percent=earliest if remaining * 10 < total else None)
    if ranking is not None:
        report["ranking"] = ranking.top(top)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("selection_sha256")
    parser.add_argument("--through", type=int, required=True)
    parser.add_argument("--top", type=int, default=0, help="Rank packet fields and saved file paths")
    args = parser.parse_args()
    try:
        result = audit(args.root, args.selection_sha256, args.through, top=args.top)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
