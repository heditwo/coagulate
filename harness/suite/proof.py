"""Check a saved --self run and list identical tick observations."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from .lab import agent_sites, check_coverage
from .results import candidate_lane, comparison, count_observations, observation_output, verify
from .scenario import CONTROL_FIELDS


def observations(folder, scenario, lane):
    records = json.loads((folder / lane / "result.json").read_text())
    if records["server"] != "java-ref":
        raise ValueError(f"{lane} did not run vanilla")
    steps = [s for s in records["steps"] if s["phase"] != "prelude"]
    values = []
    for step, record in zip(scenario["steps"], steps, strict=True):
        tick, field = step["note"]
        if record["input"] != step[record["kind"]] or "error" in record:
            raise ValueError(f"{lane} failed at tick {tick}: {field}")
        if field == "clock" and tick == len(values):
            values.append([])
        elif field not in CONTROL_FIELDS:
            values[tick].append([field, observation_output(record)])
    return values


def check(folder):
    report = json.loads((folder / "report.json").read_text())
    if report.get("ok") is not True:
        raise ValueError(f"Failed comparison: {folder}")
    entry, = report["scenarios"]
    case = folder / entry["scenario"]
    scenario = json.loads((case / "scenario.json").read_text())
    diffs, passed = comparison(report, scenario["name"])
    selection = folder.parent / "selection.json"
    driver = folder / "driver.json"
    current = "evidence_version" in report or driver.exists()
    options = json.loads(selection.read_text()) if selection.exists() or current else {}
    if current and report.get("evidence_version", 1) != options.get("evidence_version", 1):
        raise ValueError("The report and selection use different evidence versions")
    if current or selection.exists():
        if options.get("self") is not True:
            raise ValueError("Not a vanilla comparison")
        written = folder.parent / "cases" / (scenario["name"] + ".json")
        if json.loads(written.read_text()) != scenario:
            raise ValueError("The saved scenario differs from the requested case")
        if options.get("restart", False) != scenario.get("restart", False):
            raise ValueError("The restart option differs from the requested case")
        if options.get("evidence_version", 1) >= 3 and options["real_client"] != (scenario.get("client") == "vanilla"):
            raise ValueError("The client option differs from the requested case")
        sites = agent_sites(folder, True, options.get("verify_agent", False), options.get("restart", False))
        if json.loads((folder / "agent-sites.json").read_text()) != sites:
            raise ValueError("Seed agent evidence does not match")
        if options.get("coverage"):
            check_coverage(folder.parent / "record")
    if current:
        totals = json.loads((folder.parent / "parity.json").read_text())
        area, name = scenario["name"].split("--", 1)
        if totals.get("_run") or not totals.get(area, {}).get("pass"):
            raise ValueError("Missing pass or failed lab run")
        matches = []
        reported = set()
        observations_by_area = {}
        cases_by_area = defaultdict(Counter)
        check_totals = options.get("evidence_version", 1) >= 2
        with (folder.parent / "results.jsonl").open() as stream:
            for row in map(json.loads, stream):
                if check_totals:
                    key = row["area"] + "--" + row["case"]
                    if key in reported:
                        raise ValueError(f"Duplicate case result: {key}")
                    reported.add(key)
                    count_observations(observations_by_area, row["area"], row)
                    cases_by_area[row["area"]][row["status"]] += 1
                if (row["area"], row["case"]) == (area, name):
                    matches.append(row)
        saved, = matches
        if check_totals and cases_by_area != totals:
            raise ValueError("Case counts by area differ from the case results")
        if check_totals and reported != {p.stem for p in (folder.parent / "cases").glob("*.json")}:
            raise ValueError("Reported cases differ from the requested cases")
        if check_totals and observations_by_area != json.loads((folder.parent / "observations.json").read_text()):
            raise ValueError("Observation counts by area differ from the case results")
    if (current or options.get("evidence_version")) and json.loads(driver.read_text())["exit_code"] != 0:
        raise ValueError("The scenario driver failed")
    result = verify(case, scenario, diffs, int(not passed), True, evidence_version=options.get("evidence_version", 1),
                    verify_agent=options.get("verify_agent", False))
    if result["status"] != "pass":
        raise ValueError(f"{case} failed: {result}")
    if current and any(saved.get(k) != result[k] for k in (
            "status", "observations_planned", "observations_compared", "observations_equal")):
        raise ValueError("The saved counts or status differ from the replay")
    if current and options.get("evidence_version", 1) >= 4:
        for key in ("sound_pitches", "sound_seeds"):
            if saved.get(key) != json.loads(json.dumps(result.get(key))):
                raise ValueError(f"The saved {key} differ from the trace")
    left, right = (observations(case, scenario, lane) for lane in ("java-ref", candidate_lane(case)))
    digests = []
    for tick, (a, b) in enumerate(zip(left, right, strict=True)):
        if not a or a != b:
            raise ValueError(f"{case} tick {tick}: missing or different observations")
        encoded = json.dumps(a, separators=(",", ":"), sort_keys=True).encode()
        digests.append({"tick": tick, "observations": len(a), "sha256": hashlib.sha256(encoded).hexdigest()})
    return {"scenario": entry["scenario"], "ticks": digests}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(check(parser.parse_args().folder), indent=2))
