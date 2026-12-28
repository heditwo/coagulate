"""Count runner outcomes against a freshly generated parity map."""

import argparse
import collections
import json
from pathlib import Path

from .class_ledger import resolve_classes
from .records import read_json, same_input
from .parity_map import GROUPS, probes

def outcomes(paths):
    by_id = {}
    for path in paths:
        rows = read_json(path.read_text())
        if not isinstance(rows, list):
            raise ValueError(f"Expected a parity.json array in {path}")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str) or not row["id"]:
                raise ValueError(f"Missing probe ID in {path}")
            key = row["id"]
            if key in by_id:
                raise ValueError(f"Duplicate probe: {key}")
            status, diffs = row.get("status"), row.get("diffs")
            if (status not in ("pass", "fail", "missing") or type(diffs) is not int or diffs < 0
                    or status == "pass" and diffs or status == "fail" and not diffs):
                raise ValueError(f"Inconsistent result for {key}")
            by_id[key] = row
    return by_id


def totals(counts):
    return {"status": "fail" if counts["fail"] or counts["missing"] else "pass",
            "planned": counts.total(), "passed": counts["pass"], "failed": counts["fail"],
            "missing": counts["missing"]}


def all_probes():
    for group in GROUPS:
        count = 0
        for row in probes(group):
            count += 1
            yield row | {"group": group}
        if not count:
            raise ValueError(f"Empty parity group: {group}")


def summarize(plan, paths, *, combined=False, ledger=None):
    results = outcomes(paths)
    seen = set()
    counts = collections.Counter()
    fields = ("entry", "class", "variant", "registry", "group") if combined else ("entry", "class", "variant")
    groups = {field: collections.defaultdict(collections.Counter) for field in fields}
    for probe in plan:
        key = probe["id"]
        if key in seen:
            raise ValueError(f"Repeated planned probe: {key}")
        seen.add(key)
        row = results.pop(key, None)
        if row is not None:
            executed = {k: v for k, v in row.items() if k not in ("status", "diffs")}
            planned = {k: v for k, v in probe.items() if not combined or k != "group"}
            if not same_input(executed, planned):
                raise ValueError(f"Wrong probe identity or inputs: {key}")
        status = "missing" if row is None else row["status"]
        counts[status] += 1
        for field, group in groups.items():
            label = probe[field]
            if combined and field == "entry":
                label = probe["registry"] + "/" + label
            if combined and field == "variant":
                label = probe["group"] + "/" + label
            group[label][status] += 1
    if not seen:
        raise ValueError("Empty parity map")
    if results:
        raise ValueError(f"Unplanned probe: {next(iter(results))}")
    summary = {"total": totals(counts), **{
        ("groups" if field == "group" else field): {name: totals(counter) for name, counter in sorted(group.items())}
        for field, group in groups.items()}}
    if ledger is not None:
        owners = collections.defaultdict(collections.Counter)
        declarations = collections.defaultdict(collections.Counter)
        for label, info in resolve_classes(ledger, summary["class"]).items():
            summary["class"][label].update(info)
            owners[info["owner"]].update(groups["class"][label])
            declarations[info["declaration"]].update(groups["class"][label])
        summary["owners"] = {key: totals(value) for key, value in sorted(owners.items())}
        summary["declarations"] = {key: totals(value) for key, value in sorted(declarations.items())}
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices=(*GROUPS, "all"))
    parser.add_argument("--variant")
    parser.add_argument("--ledger", type=Path, help="Read class owners and port status from this SQLite ledger")
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args()
    combined = args.group == "all"
    if combined and args.variant:
        parser.error("Select a single group to filter by variant")
    try:
        plan = all_probes() if combined else probes(args.group, args.variant)
        summary = summarize(plan, args.reports, combined=combined, ledger=args.ledger)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(json.dumps({"group": args.group, "selection": args.variant, **summary}, indent=2))
    return 0 if summary["total"]["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
