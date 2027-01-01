"""Count failed probes per cause and lead."""

from collections import defaultdict
import json
import re

from harness.diff.parity_map import difference_owners
from .cause_owners import owner


def path_part(part):
    if type(part) is int:
        return None
    if isinstance(part, str):
        return part
    if isinstance(part, list) and part and isinstance(part[0], str):
        if len(part) == 1 and part[0] in ("keys", "length", "element", "bytes"):
            return part
        if len(part) == 2 and type(part[1]) is int:
            return part
        if len(part) == 3 and part[0] == "chunk" and all(type(n) is int for n in part[1:]):
            return part
    raise ValueError("Invalid saved file path component")


def text(diff, name):
    value = diff.get(name)
    if not isinstance(value, str) or not value:
        raise ValueError(f"Invalid difference {name}")
    return value


def region_name(name):
    return re.sub(r"(^|/)r\.-?\d+\.-?\d+\.mca$", r"\1r.X.X.mca", name)


def client_cause(value):
    """The first problem of one lane's bot record: no record, an error type or a disconnect."""
    if value is None:
        return "no bot record"
    if not isinstance(value, list) or len(value) != 2 or not isinstance(value[0], list):
        raise ValueError("Invalid client record")
    errors, disconnect = value
    if errors:
        # Group by the error type, so one broken connection cause ranks once.
        return str(errors[0]).split(":")[0]
    return "disconnect" if disconnect is not None else None


def fields(diff):
    kind = text(diff, "kind")
    if kind == "read":
        probe = text(diff, "probe_id").split("/")
        yield kind, f"{probe[0]}/{probe[-1]}", text(diff, "phase")
        return
    if kind == "expect":
        match = re.match(r'step \d+ rcon: "([^"\s]+)', text(diff, "key"))
        yield kind, match[1] if match else text(diff, "key").split(":")[0], "reply"
        return
    if kind in ("run", "trace-check"):
        # Producers name the lane in server or in the key prefix, and the cause in error or detail.
        server = diff.get("server")
        if not isinstance(server, str) or not server:
            server = text(diff, "key").split("/")[0] if kind == "trace-check" else "both"
        cause = diff.get("error") if isinstance(diff.get("error"), str) else text(diff, "detail")
        if kind == "trace-check" or "error" not in diff:
            cause = cause.split(":")[0]
        yield kind, server, cause
        return
    if kind == "client":
        causes = {lane: client_cause(diff.get(lane)) for lane in ("java", "coagulate")}
        lanes = [lane for lane, cause in causes.items() if cause]
        if not lanes:
            raise ValueError("Client difference without errors")
        yield kind, "+".join(lanes), f"{text(diff, 'field')}: {causes[lanes[0]]}"
        return
    key = text(diff, "key")
    if kind in ("packet", "order"):
        yield "packet", key, text(diff, "field")
    elif kind == "observation":
        match = re.fullmatch(r'step -?\d+(?: ([a-z_]+): (.*))?', key, re.DOTALL)
        if not match:
            raise ValueError("Invalid step observation")
        step, label = match[1], match[2]
        if step == "rcon":
            root = re.match(r'"([^"\s]+)', label)
            if not root:
                raise ValueError("Invalid RCON observation")
            name = root[1]
        else:
            name = f"step {step}" if step else "step"
        yield kind, name, text(diff, "field")
    elif kind == "world" and key.startswith("file "):
        name = key[5:]
        cells = diff.get("cells")
        if not name or not isinstance(cells, list) or not cells:
            raise ValueError("Invalid saved file difference")
        for cell in cells:
            if not isinstance(cell, list) or len(cell) not in (3, 5):
                raise ValueError("Invalid saved file cell")
            location = cell[0]
            if not isinstance(location, list) or not location or location[0] != name:
                raise ValueError("Wrong saved file location")
            if len(location) == 1:
                yield "file", region_name(name), text(diff, "field")
                continue
            if len(location) != 2 or not isinstance(location[1], list):
                raise ValueError("Invalid saved file path")
            path = [path_part(part) for part in location[1]]
            yield "path", region_name(name), json.dumps(path, separators=(",", ":"))
    elif kind == "world":
        if key == "saved block" and "actual" in diff and "field" not in diff:
            yield kind, key, "actual"
        else:
            yield kind, region_name(key), text(diff, "field")
    else:
        raise ValueError(f"Unknown difference kind: {kind}")


class DifferenceRanking:
    def __init__(self):
        self.counts = defaultdict(int)
        self.examples = {}
        self.unranked = 0

    def add(self, slot, batch, classes):
        positions = defaultdict(set)
        for row in batch["parity"]:
            positions[tuple(row["pos"])].add(row["id"])
        failed = {probe for probe, label in classes.items() if label in ("direct", "shared")}
        shared = set(batch["unassigned"])
        hits = defaultdict(set)
        for index, diff in enumerate(batch["differences"]):
            if diff["kind"] == "run":
                # A lane failure marks every probe missing.
                probes = classes.keys()
            elif index in shared:
                probes = failed
            else:
                probes = failed.intersection(difference_owners(diff, positions))
            for key in fields(diff):
                if not probes:
                    continue
                lead = owner(*key)
                if key[:2] == ("observation", "data") and 'rcon: "data get entity ' in diff["key"]:
                    lead = "entities"
                # Two commands with the same root can have different owners in one batch.
                for group in (None, lead):
                    bucket = group, key
                    if bucket not in self.examples:
                        self.examples[bucket] = dict(slot=slot, difference=index, probe=min(probes))
                    hits[bucket].update(probes)
        for bucket, probes in hits.items():
            self.counts[bucket] += len(probes)
        ranked = set().union(*hits.values()) if hits else set()
        self.unranked += len(failed - ranked)

    def _rank(self, limit, grouped):
        results = defaultdict(list)
        for bucket in sorted(self.counts, key=lambda b: (-self.counts[b], b[1])):
            lead, (kind, name, field) = bucket
            if (lead is not None) != grouped or len(results[lead]) >= limit:
                continue
            results[lead].append(dict(kind=kind, name=name, field=json.loads(field) if kind == "path" else field,
                                      probes=self.counts[bucket], example=self.examples[bucket]))
        return results

    def top(self, limit):
        return self._rank(limit, False)[None]

    def by_owner(self, limit):
        return dict(self._rank(limit, True))
