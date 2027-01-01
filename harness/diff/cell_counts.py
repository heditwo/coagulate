"""Count the canonical values compared in one scenario."""

from collections import Counter

KINDS = ("packets", "world", "outputs")


def world_differences(difference):
    cells = difference.get("cells", ())
    if difference["key"] == "chunk" and difference["field"] == "blocks":
        # The mask works per position, but blocks/Y is one canonical field per section.
        return len({(x >> 4, y >> 4, z >> 4) for (x, y, z), *_ in cells})
    return len(cells)


class CellCounts:
    def __init__(self):
        self.outputs = self.world = self.packets = 0
        self.packet_changes = {}

    def events(self, player, step, key, left, right, coord=()):
        if left == right:
            self.packets += len(left)
            return
        if coord:
            # Chunk packets of one coordinate are compared in sequence, so a swap differs too.
            changed = sum(a != b for a, b in zip(left, right)) + abs(len(left) - len(right))
            self.packets += max(len(left), len(right))
            self.packet_changes[player, step, key, coord] = changed
            return
        common = (Counter(left) & Counter(right)).total()
        self.packets += len(left) + len(right) - common
        self.packet_changes[player, step, key, coord] = len(left) + len(right) - 2 * common

    def differing(self, diffs):
        changes = Counter()
        groups = set()
        for d in diffs:
            if d["kind"] == "world":
                changes["world"] += world_differences(d)
            elif d["kind"] == "observation" and d["field"] in ("output", "missing"):
                changes["outputs"] += 1
            elif d["kind"] == "packet":
                # A single multiset can produce several field diagnostics.
                for coord in d.get("coords", [()]):
                    groups.add((d["player"], d["step"], d["key"], tuple(coord)))
        changes["packets"] = sum(self.packet_changes[group] for group in groups)
        return changes

    def report(self, diffs, before=None):
        changed = self.differing(diffs)
        result = {}
        for kind in KINDS:
            result[kind] = {"compared": getattr(self, kind), "differing": changed[kind]}
            if before is not None:
                result[kind]["masked"] = before[kind] - changed[kind]
        return result
