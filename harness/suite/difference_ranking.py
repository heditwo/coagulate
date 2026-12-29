"""Count failed probes per packet field or saved file path."""

from collections import defaultdict
import json

from harness.diff.parity_map import difference_owners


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


def fields(diff):
    key = diff.get("key", "")
    if diff["kind"] in ("packet", "order"):
        yield ("packet", key, diff["field"])
    elif diff["kind"] == "world" and key.startswith("file "):
        name = key[5:]
        for cell in diff["cells"]:
            location = cell[0]
            if not isinstance(location, list) or not location or location[0] != name:
                raise ValueError("Wrong saved file location")
            if len(location) == 1:
                yield ("file", name, diff["field"])
                continue
            if len(location) != 2 or not isinstance(location[1], list):
                raise ValueError("Invalid saved file path")
            path = [path_part(part) for part in location[1]]
            yield ("path", name, json.dumps(path, separators=(",", ":")))


class DifferenceRanking:
    def __init__(self):
        self.counts = defaultdict(int)
        self.examples = {}

    def add(self, slot, batch, classes):
        positions = defaultdict(set)
        for row in batch["parity"]:
            positions[tuple(row["pos"])].add(row["id"])
        failed = {probe for probe, label in classes.items() if label in ("direct", "shared")}
        shared = set(batch["unassigned"])
        hits = defaultdict(set)
        for index, diff in enumerate(batch["differences"]):
            owners = failed if index in shared else failed.intersection(difference_owners(diff, positions))
            if not owners:
                continue
            for key in fields(diff):
                if key not in self.examples:
                    self.examples[key] = dict(slot=slot, difference=index, probe=min(owners))
                hits[key].update(owners)
        for key, probes in hits.items():
            self.counts[key] += len(probes)

    def top(self, limit):
        result = []
        for key in sorted(self.counts, key=lambda k: (-self.counts[k], k))[:limit]:
            kind, name, field = key
            result.append(dict(kind=kind, name=name, field=json.loads(field) if kind == "path" else field,
                               probes=self.counts[key], example=self.examples[key]))
        return result
