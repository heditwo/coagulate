"""Assign isolated block targets to one frozen client view in a fresh flat world."""

from .parity_map import TIMED_BLOCK_VARIANTS

_OFFSETS = sorted(((x, z) for x in range(-2, 3) for z in range(-2, 3)),
                  key=lambda pair: sum(v * v for v in pair))
CAPACITY = len(_OFFSETS)


def compact_batch(rows):
    if not 1 <= len(rows) <= CAPACITY:
        raise ValueError(f"Expected 1 to {CAPACITY} block targets")
    variant = rows[0]["variant"]
    if variant not in (*TIMED_BLOCK_VARIANTS, "placement"):
        raise ValueError("Compact pads require a flat block variant")
    seen = set()
    result = []
    for row, (dx, dz) in zip(rows, _OFFSETS):
        if row["registry"] != "block" or row["variant"] != variant or row["id"] in seen:
            raise ValueError("Expected distinct block probes of one variant")
        seen.add(row["id"])
        result.append(row | {"pos": [8 + 32 * dx, 65, 8 + 32 * dz]})
    return result
