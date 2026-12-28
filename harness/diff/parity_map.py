"""Run one zero-based parity batch. Other variants receive no credit."""

import argparse
from copy import deepcopy
import json
import sys

REQUIRED = {"id", "registry", "entry", "class", "variant", "pos", "details"}
REGISTRIES = ("block", "entity_type", "block_entity_type", "item")


class ManifestError(ValueError):
    pass


def load_manifest(path: str) -> list:
    """The probes of a manifest file. Refuses a truncated line, a missing field, a duplicate id or a probe
    whose position is not three integers."""
    probes = []
    seen = set()
    with open(path) as handle:
        for line_number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                probe = json.loads(line)
            except json.JSONDecodeError as error:
                raise ManifestError(f"line {line_number}: {error}") from None
            if not isinstance(probe, dict):
                raise ManifestError(f"line {line_number}: expected an object")
            missing = REQUIRED - set(probe)
            if missing:
                raise ManifestError(f"line {line_number}: missing {sorted(missing)}")
            if not all(isinstance(probe[key], str) and probe[key] for key in REQUIRED - {"pos", "details"}):
                raise ManifestError(f"line {line_number}: invalid probe identity")
            details = probe["details"]
            ticks = details.get("ticks") if isinstance(details, dict) else None
            if not isinstance(ticks, list) or not ticks or not all(type(t) is int and t >= 0 for t in ticks) or ticks != sorted(set(ticks)):
                raise ManifestError(f"line {line_number}: invalid tick plan")
            if probe["registry"] not in REGISTRIES:
                raise ManifestError(f"line {line_number}: registry {probe['registry']}")
            if not (isinstance(probe["pos"], list) and len(probe["pos"]) == 3 and all(type(v) is int for v in probe["pos"])):
                raise ManifestError(f"line {line_number}: pos must be [x, y, z] integers")
            if probe["id"] in seen:
                raise ManifestError(f"line {line_number}: duplicate id {probe['id']}")
            seen.add(probe["id"])
            probes.append(probe)
    return probes


def batches(probes: list, per_batch: int = 256) -> list:
    """Probes in lab batches: one variant per batch (each variant needs its own world; pad coordinates
    repeat across variants), split into groups of per_batch probes. One fresh world per batch."""
    by_variant: dict = {}
    for probe in probes:
        by_variant.setdefault(probe["variant"], []).append(probe)
    out = []
    for variant in sorted(by_variant):
        probes_of = by_variant[variant]
        out += [probes_of[start:start + per_batch] for start in range(0, len(probes_of), per_batch)]
    return out


def planned_reads(probe: dict) -> list:
    phases = ("live", "reload") if probe["details"].get("restart") else ("live",)
    return [(probe["id"], phase, tick) for phase in phases for tick in probe["details"]["ticks"]]


def batch_report(probes: list, lanes: dict, differences: list) -> dict:
    """Compare decoded observations keyed by (probe ID, phase, tick). None indicates a failed read."""
    plan = {p["id"]: planned_reads(p) for p in probes}
    expected = {key for keys in plan.values() for key in keys}
    positions = {tuple(p["pos"]): p["id"] for p in probes}
    counts = dict.fromkeys(plan, 0)
    diffs = list(differences)
    missing = {(d["probe_id"], "save", d.get("tick", 0)) for d in diffs
               if d.get("key") == "saved block" and d.get("actual") is None}
    compared = {(d["probe_id"], d["phase"], d["tick"]) for d in diffs
                if d.get("kind") == "observation" and d.get("field") == "output"
                and {"probe_id", "phase", "tick"} <= d.keys()}
    for server in ("java-ref", "coagulate"):
        if server not in lanes:
            diffs.append({"kind": "run", "server": server, "error": "missing lane"})
            continue
        for key in lanes[server].keys() - expected:
            diffs.append({"kind": "run", "server": server, "error": "unexpected read", "read": key})
    for key in sorted(expected):
        values = [lanes.get(server, {}).get(key) for server in ("java-ref", "coagulate")]
        if None in values:
            missing.add(key)
        elif key not in compared and json.dumps(values[0], sort_keys=True) != json.dumps(values[1], sort_keys=True):
            diffs.append({"kind": "read", "probe_id": key[0], "phase": key[1], "tick": key[2],
                          "java-ref": values[0], "coagulate": values[1]})

    unassigned = []
    for index, difference in enumerate(diffs):
        if difference["kind"] == "run":
            continue
        if "probe_id" in difference:
            owners = {difference["probe_id"]}
        else:
            owners = set()
            for cell in difference.get("cells", []):
                place = cell[0]
                if isinstance(place, list) and len(place) >= 3 and all(type(n) is int for n in place[:3]):
                    owners.add(positions.get(tuple(place[:3])))
                else:
                    owners.add(None)
        if not owners or not owners.issubset(counts):
            unassigned.append(index)
            owners = counts.keys()
        for owner in owners:
            counts[owner] += 1

    failed = any(d["kind"] == "run" for d in diffs)
    unread = {key[0] for key in missing}
    rows = []
    for probe in probes:
        key = probe["id"]
        if failed or key in unread or not plan[key]:
            status = "missing"
        elif counts[key] or unassigned:
            status = "fail"
        else:
            status = "pass"
        rows.append(dict(deepcopy(probe), status=status, diffs=counts[key]))
    return {"parity": rows, "differences": diffs, "unassigned": unassigned, "missing_reads": sorted(missing)}


def main() -> None:
    from pathlib import Path
    from harness.diff import parity_block_entities, parity_client_entities, parity_items, parity_lab, parity_updates

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--batch", type=int, default=0)
    variants = ("debug", "placement", *parity_updates.VARIANTS, *parity_block_entities.VARIANTS,
                "summon", *parity_client_entities.VARIANTS, *parity_items.VARIANTS)
    parser.add_argument("--variant", choices=variants, default="placement")
    parser.add_argument("--size", type=int, choices=range(1, 257), metavar="1..256")
    args = parser.parse_args()
    out = args.out.resolve()
    try:
        registry = "entity_type" if args.variant in ("summon", *parity_client_entities.VARIANTS) else "block"
        if args.variant in parity_block_entities.VARIANTS:
            registry = "block_entity_type"
        if args.variant in parity_items.VARIANTS:
            registry = "item"
            if args.size not in (None, 1):
                parser.error("item actions require --size 1")
        size = args.size or (1 if registry == "item" or args.variant == "random_tick" else 256)
        groups = batches([p for p in load_manifest(args.manifest)
                          if p["registry"] == registry and p["variant"] == args.variant], size)
        if not 0 <= args.batch < len(groups):
            parser.error(f"no {args.variant} batch at this index")
        probes = groups[args.batch]
        lanes, diffs, image = parity_lab.run(probes, out)
    except (ValueError, RuntimeError) as error:
        parser.error(str(error))
    report = batch_report(probes, lanes, diffs)
    report["candidate_image_id"] = image
    (out / "batch.json").write_text(json.dumps(report, indent=1))
    (out / "parity.json").write_text(json.dumps(report["parity"], indent=1))
    sys.exit(int(any(row["status"] != "pass" for row in report["parity"])))


if __name__ == "__main__":
    main()
