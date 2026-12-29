"""Check cycle statuses against the archived differences and missing read lists."""

from collections import Counter, defaultdict

from harness.diff.parity_map import difference_owners, planned_reads, validate_attribution
from .records import same_input


def missing_keys(records, expected):
    if not isinstance(records, list):
        raise ValueError("Invalid missing read list")
    keys = set()
    for record in records:
        if (not isinstance(record, list) or len(record) != 3 or not isinstance(record[0], str)
                or not isinstance(record[1], str) or type(record[2]) is not int or tuple(record) not in expected):
            raise ValueError(f"Invalid missing read: {record}")
        keys.add(tuple(record))
    if len(keys) != len(records):
        raise ValueError("Duplicate missing read")
    return keys


def check_missing(batch, expected):
    saves = defaultdict(set)
    for diff in batch["differences"]:
        if diff.get("key") == "saved block" and diff.get("actual") is None:
            server = diff.get("server")
            if server not in ("java-ref", "coagulate"):
                server = "unknown"
            saves[server].add((diff["probe_id"], "save", diff.get("tick", 0)))
    saved = set().union(*saves.values())
    missing = missing_keys(batch["missing_reads"], expected | saved)
    if not saved <= missing:
        raise ValueError("Missing saved block absent from missing reads")
    if "missing_reads_by_server" in batch:
        lanes = batch["missing_reads_by_server"]
        if not isinstance(lanes, dict) or lanes.keys() != {"java-ref", "coagulate"} | saves.keys():
            raise ValueError("Wrong missing read lanes")
        combined = set()
        for server, records in lanes.items():
            allowed = expected if server != "unknown" else set()
            keys = missing_keys(records, allowed | saves[server])
            if not saves[server] <= keys:
                raise ValueError(f"Missing saved block absent from {server} reads")
            combined.update(keys)
        if combined != missing:
            raise ValueError("Missing read lanes disagree with the batch")
    return {key for key, _, _ in missing}


def classify(batch):
    rows = batch["parity"]
    plan = {row["id"]: planned_reads(row) for row in rows}
    positions = defaultdict(set)
    for row in rows:
        positions[tuple(row["pos"])].add(row["id"])
    expected = {key for reads in plan.values() for key in reads}
    differences = batch["differences"]
    if not isinstance(differences, list):
        raise ValueError("Invalid batch differences")
    validate_attribution(differences, expected)
    missing = check_missing(batch, expected)
    direct = Counter()
    shared = []
    for index, diff in enumerate(differences):
        if diff["kind"] == "run":
            missing.update(plan)
            continue
        owners = difference_owners(diff, positions)
        if owners and owners.issubset(plan):
            direct.update(owners)
        else:
            shared.append(index)
    if not same_input(batch["unassigned"], shared):
        raise ValueError("Wrong shared difference indices")
    classes = {}
    for row in rows:
        key = row["id"]
        count = direct[key] + len(shared)
        if key in missing or not plan[key]:
            status = "missing"
        else:
            status = "fail" if count else "pass"
        if row["status"] != status or row["diffs"] != count:
            raise ValueError(f"Stored outcome disagrees with batch evidence: {key}")
        classes[key] = ("direct" if direct[key] else "shared") if status == "fail" else status
    return classes
