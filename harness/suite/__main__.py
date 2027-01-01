"""Run a suite tier on x570. Use --list for a local preview."""

import argparse
import collections
import datetime
import fnmatch
import hashlib
import itertools
import json
import subprocess

from .lab import execute, lab, run_folder
from .matrix import generated
from .records import read_json
from .results import EVIDENCE_VERSION, count_observations, failed_evidence, verify
from .scenario import TIERS, authored, compile_case, matches_profile


def cases(args):
    index = 0
    profile = getattr(args, "profile", None)
    stream = authored(args.tier)
    if not args.real_client and not getattr(args, "restart", False):
        stream = itertools.chain(stream, generated(args.tier, args.area))
    for area, name, case in stream:
        if not matches_profile(case, profile):
            continue
        if getattr(args, "restart", False) and not case.get("saved_containers"):
            continue
        if (case.get("client") == "vanilla") != args.real_client:
            continue
        if (args.area and args.area != area) or not fnmatch.fnmatchcase(name, args.match):
            continue
        if index % args.shards == args.shard:
            yield area, name, case
        index += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tier", choices=TIERS)
    parser.add_argument("--area")
    parser.add_argument("--profile", help="Select cases with this profile. Default runs exclude flat-redstone.")
    parser.add_argument("--match", default="*")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--self", action="store_true")
    parser.add_argument("--restart", action="store_true", help="Run only saved container cases and check them after restart")
    parser.add_argument("--verify-agent", action="store_true",
                        help="Compare stock vanilla with seeded vanilla")
    parser.add_argument("--coverage", action="store_true")
    parser.add_argument("--real-client", action="store_true")
    parser.add_argument("--image", help="Use an existing local Coagulate image")
    parser.add_argument("--shards", type=int, default=None)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--sweep-shards", type=int, default=None,
                        help="Run the selection as N shards, one suite lock each (default 16 for nightly and exhaustive)")
    args = parser.parse_args()
    if args.restart and (args.verify_agent or args.coverage or args.real_client):
        parser.error("--restart requires a separate joinkit run without coverage or agent verification")
    if args.verify_agent:
        if args.coverage or args.self or args.image:
            parser.error("--verify-agent requires separate lanes without coverage, --self or --image")
        args.self = True
    explicit = args.shards is not None
    if args.shards is None:
        args.shards = 1
    if not 0 <= args.shard < args.shards:
        parser.error("Check the shard index.")
    sweep = args.sweep_shards
    if sweep is None:
        sweep = 16 if args.tier in ("nightly", "exhaustive") and not explicit else 1
    if sweep < 1 or (sweep > 1 and explicit):
        parser.error("Use either --shards or --sweep-shards.")
    stream = cases(args)
    first = next(stream, None)
    if not first:
        parser.error("No matching cases")
    selected = itertools.chain([first], stream)
    if args.list:
        for area, name, _ in selected:
            print(area, name)
        return 0
    if sweep == 1:
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        with run_folder(stamp) as out:
            return run(args, selected, out)
    # A long sweep takes the suite lock once per shard, so fast runs go between its shards.
    status = 0
    args.shards = sweep
    for shard in range(sweep):
        args.shard = shard
        stream = cases(args)
        first = next(stream, None)
        if first is None:
            continue
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        with run_folder(stamp) as out:
            status = max(status, run(args, itertools.chain([first], stream), out, background=True))
    return status


def run(args, selected, out, background=False):
    selection = json.dumps(dict(vars(args), evidence_version=EVIDENCE_VERSION), indent=2).encode()
    (out / "selection.json").write_bytes(selection)
    totals = collections.defaultdict(collections.Counter)
    observations = {}
    plans = {}

    def record(area, name, result):
        count_observations(observations, area, result)
        totals[area][result["status"]] += 1
        line = json.dumps(dict(area=area, case=name, **result))
        print(line, flush=True)
        with (out / "results.jsonl").open("a") as file:
            print(line, file=file)
        (out / "parity.json").write_text(json.dumps(totals, indent=2))
        (out / "observations.json").write_text(json.dumps(observations, indent=2))

    failures = (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, subprocess.SubprocessError)
    try:
        with lab(out, args.coverage, args.self, args.image, args.real_client, background) as env:
            for area, name, case in selected:
                scenario = compile_case(area, name, case)
                if getattr(args, "restart", False):
                    scenario["restart"] = True
                if scenario["name"] in plans:
                    raise ValueError(f"Duplicate scenario: {scenario['name']}")
                plans[scenario["name"]] = hashlib.sha256(json.dumps(scenario).encode()).hexdigest()
                try:
                    folder, diffs, code = execute(out, scenario, env, args.self, args.verify_agent, args.coverage)
                    result = verify(folder, scenario, diffs, code, args.self, verify_agent=args.verify_agent)
                except failures as error:
                    result = failed_evidence(scenario, "run.evidence", error)
                record(area, name, result)
                if result["status"] != "pass":
                    mark_failed(out / scenario["name"], result)
        if not totals:
            raise ValueError("No cases executed")
        completed = {"selection_sha256": hashlib.sha256(selection).hexdigest(), "plans": list(plans.items())}
        (out / "completed.json").write_text(json.dumps(completed, indent=2))
    except failures as error:
        record("_run", "lab", {"status": "fail", "field": "run.lab", "detail": str(error), "tick": None})
    print(json.dumps(totals, indent=2))
    return int(any(status != "pass" for row in totals.values() for status in row))


def mark_failed(folder, result):
    folder.mkdir(exist_ok=True)
    path = folder / "report.json"
    report = {}
    if path.is_file():
        original = folder / "harness-report.json"
        path.replace(original)
        try:
            report = read_json(original.read_text())
        except ValueError:
            pass
    if not isinstance(report, dict):
        report = {}
    entries = report.get("scenarios")
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        entries = [{"scenario": folder.name}]
    entries[0].update(ok=False, suite=result)
    report.update(ok=False, scenarios=entries)
    path.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
