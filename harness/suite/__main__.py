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
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--shard", type=int, default=0)
    args = parser.parse_args()
    if args.restart and (args.verify_agent or args.coverage or args.real_client):
        parser.error("--restart requires a separate joinkit run without coverage or agent verification")
    if args.verify_agent:
        if args.coverage or args.self or args.image:
            parser.error("--verify-agent requires separate lanes without coverage, --self or --image")
        args.self = True
    if not 0 <= args.shard < args.shards:
        parser.error("Check the shard index.")
    stream = cases(args)
    first = next(stream, None)
    if not first:
        parser.error("No matching cases")
    selected = itertools.chain([first], stream)
    if args.list:
        for area, name, _ in selected:
            print(area, name)
        return 0
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    with run_folder(stamp) as out:
        return run(args, selected, out)


def run(args, selected, out):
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
        with lab(out, args.coverage, args.self, args.image, args.real_client) as env:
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
