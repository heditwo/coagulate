"""Aggregate verified batch comparisons without changing probe credit."""

from collections import Counter, defaultdict
from fractions import Fraction
import math
from pathlib import Path

from harness.diff.cell_counts import KINDS
from harness.suite import class_ledger
from harness.suite.records import read_json


def batch_counts(folder):
    path = folder / "report.json"
    if not path.is_file():
        return None
    scenarios = read_json(path.read_text())["scenarios"]
    # Restarts compare the saved server directly, after the main comparison.
    for path in folder.glob("*--reload/comparison.json"):
        scenarios.append(read_json(path.read_text()))
    counts = Counter()
    for scenario in scenarios:
        for kind, row in scenario.get("cells", {}).items():
            compared, differing, masked = row["compared"], row["differing"], row.get("masked", 0)
            if (kind not in KINDS or type(compared) is not int or type(differing) is not int
                    or type(masked) is not int or masked < 0 or not 0 <= differing <= compared - masked):
                raise ValueError(f"Invalid {kind} cell counts in {folder}")
            # A cell where vanilla itself varies is neither a match nor a difference.
            compared -= masked
            counts[kind, "compared"] += compared
            counts[kind, "matching"] += compared - differing
    return counts if counts.total() else None


def score(compared, matching):
    return {"compared": compared, "matching": matching, "match_pct": 100 * (matching / compared) if compared else None}


def number(value):
    return int(value) if value.denominator == 1 else float(value)


def summarize(batches, ledger):
    labels = {label for classes, _ in batches for label in classes}
    classes = class_ledger.resolve_classes(ledger, labels) if labels else {}
    totals = Counter()
    areas = defaultdict(Counter)
    for roster, counts in batches:
        totals.update(counts)
        owners = Counter(classes[label]["owner"] for label in roster)
        for field in ("compared", "matching"):
            total = sum(counts[kind, field] for kind in KINDS)
            for owner, weight in owners.items():
                areas[owner][field] += Fraction(total * weight, len(roster))
    by_kind = {kind: score(totals[kind, "compared"], totals[kind, "matching"]) for kind in KINDS}
    overall = score(sum(row["compared"] for row in by_kind.values()), sum(row["matching"] for row in by_kind.values()))
    return dict(overall, batches_with_cells=len(batches), by_kind=by_kind,
                areas={owner: score(number(row["compared"]), number(row["matching"]))
                       for owner, row in sorted(areas.items())})


def cycle_score(out, batches):
    ledger = out.parent / "classes.sqlite"
    if not ledger.is_file():
        ledger = Path.home() / ".local/share/coagulate/ledger.sqlite"
    return summarize(batches, ledger)


def validate_score(row, *, fractional=False):
    if not isinstance(row, dict) or row.keys() != {"compared", "matching", "match_pct"}:
        raise ValueError("Invalid cell score fields")
    n, m = row["compared"], row["matching"]
    types = (int, float) if fractional else (int,)
    if type(n) not in types or type(m) not in types or not 0 <= m <= n or fractional and not 0 < n < math.inf:
        raise ValueError("Invalid cell totals")
    pct = row["match_pct"]
    if n == 0:
        if pct is not None:
            raise ValueError("Unexpected percentage without cells")
    elif type(pct) not in (float, int) or not 0 <= pct <= 100 or not math.isclose(pct, 100 * m / n, rel_tol=1e-12):
        raise ValueError("Invalid cell percentage")


def validate(cells, sampled):
    fields = {"compared", "matching", "match_pct", "by_kind", "areas", "batches_with_cells"}
    if not isinstance(cells, dict) or cells.keys() != fields:
        raise ValueError("Invalid cell summary")
    validate_score({k: cells[k] for k in ("compared", "matching", "match_pct")})
    batches, kinds, areas = cells["batches_with_cells"], cells["by_kind"], cells["areas"]
    if (type(batches) is not int or not 0 <= batches <= min(sampled, cells["compared"])
            or bool(batches) != bool(cells["compared"])
            or not isinstance(kinds, dict) or kinds.keys() != set(KINDS)
            or not isinstance(areas, dict) or not all(isinstance(k, str) and k.strip() for k in areas)):
        raise ValueError("Invalid cell breakdown")
    for row in kinds.values():
        validate_score(row)
    for row in areas.values():
        validate_score(row, fractional=True)
    for key in ("compared", "matching"):
        if (sum(row[key] for row in kinds.values()) != cells[key]
                or not math.isclose(sum(row[key] for row in areas.values()), cells[key], rel_tol=1e-12)):
            raise ValueError("Inconsistent cell breakdown")
