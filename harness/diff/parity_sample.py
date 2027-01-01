"""Draw a reproducible stratified sample and count demonstrated passes."""

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from math import log, sqrt
from random import Random

SAMPLE_SIZE = 2500


def valid_stop(reason, unstarted):
    if reason == "queues_exhausted":
        return unstarted == 0
    return reason in ("deadline", "disk_space") and unstarted > 0


def sample_digest(sample):
    return hashlib.sha256(json.dumps(sample, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def draw(plan, size, seed, allocation="proportional"):
    if allocation not in ("proportional", "equal"):
        raise ValueError(f"Unknown sample allocation: {allocation}")
    groups = defaultdict(list)
    seen = set()
    for row in plan:
        if row["id"] in seen:
            raise ValueError(f"duplicate planned probe: {row['id']}")
        seen.add(row["id"])
        groups[row["group"]].append(row)
    populations = {key: len(rows) for key, rows in sorted(groups.items())}
    equal = allocation == "equal"
    quotas = {key: min(1 if equal else 2, count) for key, count in populations.items()}
    size = min(size, len(seen))
    if not size or size < sum(quotas.values()):
        raise ValueError("sample too small for all groups")
    if equal:
        # A change to map iteration order must not change a fixed smoke sample.
        for rows in groups.values():
            rows.sort(key=lambda row: row["id"])
    for _ in range(size - sum(quotas.values())):
        eligible = (key for key in populations if quotas[key] < populations[key])
        if equal:
            key = min(eligible, key=quotas.get)
        else:
            key = max(eligible, key=lambda k: size * populations[k] - quotas[k] * len(seen))
        quotas[key] += 1
    random = Random(seed)
    selected = [row for key, count in quotas.items() for row in random.sample(groups[key], count)]
    return selected, populations


def report(commit, seed, populations, selected, statuses):
    sample = []
    counts = defaultdict(Counter)
    seen = set()
    for row in selected:
        key, group = row["id"], row["group"]
        status = statuses.get(key, "missing")
        if key in seen or group not in populations or status not in ("pass", "fail", "missing"):
            raise ValueError(f"invalid sample result: {key}")
        seen.add(key)
        counts[group][status] += 1
        sample.append({"id": key, "group": group, "class": row["class"], "status": status})
    if statuses.keys() - seen or not populations:
        raise ValueError("unplanned result or empty population")
    population = sum(populations.values())
    groups = {}
    estimate = bound = 0.0
    for group, total in populations.items():
        n = counts[group].total()
        if not 0 < n <= total:
            raise ValueError(f"invalid stratum size: {group}")
        passed = counts[group]["pass"]
        groups[group] = {"population": total, "sampled": n, "passed": passed, "failed": n - passed,
                         "missing": counts[group]["missing"]}
        weight = total / population
        estimate += weight * passed / n
        # Hoeffding applies to either the sample sum or its complement without replacement.
        # Use the smaller bound. A census has no sampling error, even for a tiny group.
        bound += weight ** 2 * min(n, total - n) / n ** 2
    passed = sum(g["passed"] for g in groups.values())
    missing = sum(g["missing"] for g in groups.values())
    return {"commit": commit, "at": datetime.now(timezone.utc).isoformat(), "method": "sample",
            "seed": seed, "sample_sha256": sample_digest(sample),
            "population": population, "sampled": len(sample), "passed": passed,
            "failed": len(sample) - passed, "missing": missing, "groups": groups,
            "estimate_pct": round(100 * estimate, 8),
            "ci95_pct": min(100, 100 * sqrt(log(40) * bound / 2)),
            "ci_method": "Stratified Hoeffding bound for sampling error only"}, sample
