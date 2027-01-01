"""Replay vanilla comparisons or a run with a specified Coagulate image."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

from .records import read_json
from .lab import SLOTS, agent_sites, check_coverage
from .results import (EVIDENCE_VERSION, candidate_lane, suite_comparison, count_observations,
                      observation_output, same_input, verify)
from .scenario import CONTROL_FIELDS, matches_profile


def observations(folder, scenario, lane, self_test=True):
    records = read_json((folder / lane / "result.json").read_text())
    if records["server"] != ("java-ref" if self_test else lane):
        raise ValueError(f"Wrong server for {lane}")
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


def run_rows(folder, version):
    totals = read_json((folder / "parity.json").read_text())
    if not isinstance(totals, dict) or not all(isinstance(group, dict) for group in totals.values()):
        raise ValueError("Invalid case totals in parity.json")
    if totals.get("_run"):
        raise ValueError("Missing pass or failed lab run")
    rows = {}
    observations_by_area = {}
    cases_by_area = defaultdict(Counter)
    with (folder / "results.jsonl").open() as stream:
        for line, row in enumerate(map(read_json, stream), 1):
            if (not isinstance(row, dict)
                    or not all(isinstance(row.get(k), str) and re.fullmatch(r"[a-z0-9_-]+", row[k])
                               for k in ("area", "case"))
                    or row.get("status") not in ("pass", "fail", "unsupported")):
                raise ValueError(f"Invalid case result on line {line}")
            key = row["area"] + "--" + row["case"]
            if key in rows:
                raise ValueError(f"Duplicate case result: {key}")
            if row["area"] == "_run" or key.partition("--")[0] != row["area"]:
                raise ValueError(f"Invalid case result: {key}")
            rows[key] = row
            if version >= 2:
                count_observations(observations_by_area, row["area"], row)
                cases_by_area[row["area"]][row["status"]] += 1
    if not rows:
        raise ValueError("No recorded cases")
    if version >= 2:
        if (cases_by_area != totals
                or any(type(n) is not int for area in totals.values() for n in area.values())):
            raise ValueError("Case counts by area differ from the case results")
        if rows.keys() != {p.stem for p in (folder / "cases").glob("*.json")}:
            raise ValueError("Reported cases differ from the requested cases")
        recorded = read_json((folder / "observations.json").read_text())
        if (observations_by_area != recorded or any(type(n) is not int for group in recorded.values()
                                                    for by_status in group.values() for n in by_status.values())):
            raise ValueError("Observation counts by area differ from the case results")
        if version >= 7:
            completed = read_json((folder / "completed.json").read_text())
            if version >= 9:
                digest = hashlib.sha256((folder / "selection.json").read_bytes()).hexdigest()
                if not isinstance(completed, dict) or completed.get("selection_sha256") != digest:
                    raise ValueError("Run selection differs from the completed run")
                completed = completed.get("plans")
            plans = [[name, hashlib.sha256((folder / "cases" / f"{name}.json").read_bytes()).hexdigest()]
                     for name in rows]
            if completed != plans:
                raise ValueError("Completed run differs from the ordered case plans")
    elif any(not totals.get(row["area"], {}).get(row["status"]) for row in rows.values()):
        raise ValueError("Missing pass or failed lab run")
    return rows


def check_candidate(folder, options, image_id):
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
        raise ValueError("Supply a complete Coagulate image ID")
    if options.get("verify_agent") is not False or options.get("self") is not False:
        raise ValueError("Expected a Coagulate comparison")
    if (folder / "candidate.txt").read_text().splitlines() != [image_id]:
        raise ValueError("Wrong Coagulate image ID")
    service = read_json((folder / "lab.json").read_text())["services"]["coagulate"]
    images = [options["image"]] if options["image"] else [f"{name}/coagulate:local" for name, _ in SLOTS]
    if (service.get("image") not in images
            or service.get("environment", {}).get("COAGULATE_TEST_SEED") != "1"):
        raise ValueError("Wrong Coagulate image or seed configuration")


def read_selection(path):
    options = read_json(path.read_text())
    if not isinstance(options, dict):
        raise ValueError("Run selection must be an object")
    for key in ("self", "verify_agent", "coverage", "restart", "real_client"):
        if key in options and type(options[key]) is not bool:
            raise ValueError(f"Run selection requires a boolean for {key}")
    return options


def check_run(folder, *, candidate_image=None):
    options = read_selection(folder / "selection.json")
    version = options.get("evidence_version")
    self_test = candidate_image is None
    if not self_test:
        if type(version) is not int or not 10 <= version <= EVIDENCE_VERSION:
            raise ValueError("Coagulate replay requires evidence version 10 or later")
        check_candidate(folder, options, candidate_image)
    elif type(version) is not int or not 2 <= version <= EVIDENCE_VERSION or options.get("self") is not True:
        raise ValueError("Run replay requires vanilla self evidence from version 2 or later")
    rows = run_rows(folder, version)
    if options.get("coverage"):
        check_coverage(folder / "record", version)
    areas = {}
    for key, row in rows.items():
        if row["status"] != "pass":
            raise ValueError(f"{key}: recorded {row['status']}")
        proof = _check(folder / key, rows, self_test)
        if proof["scenario"] != key:
            raise ValueError(f"Wrong scenario in {key}")
        area = areas.setdefault(row["area"], {"cases": 0, "ticks": 0, "observations": 0})
        area["cases"] += 1
        area["ticks"] += len(proof["ticks"])
        area["observations"] += sum(tick["observations"] for tick in proof["ticks"])
    return areas if self_test else {"candidate_image": candidate_image, "areas": areas}


def check(folder):
    return _check(folder, None)


def _check(folder, rows, self_test=True):
    report = read_json((folder / "report.json").read_text())
    if report.get("ok") is not True:
        raise ValueError(f"Failed comparison: {folder}")
    entry, = report["scenarios"]
    if ((rows is not None or "evidence_version" in report) and entry["scenario"] != folder.name
            or not re.fullmatch(r"[a-z0-9_-]+", entry["scenario"])):
        raise ValueError(f"Wrong scenario in {folder.name}")
    case = folder / entry["scenario"]
    scenario = read_json((case / "scenario.json").read_text())
    selection = folder.parent / "selection.json"
    driver = folder / "driver.json"
    current = "evidence_version" in report or driver.exists()
    options = read_selection(selection) if selection.exists() or current else {}
    version = options.get("evidence_version", 1)
    if type(version) is not int or not 1 <= version <= EVIDENCE_VERSION:
        raise ValueError("Unsupported evidence version")
    reported_version = report.get("evidence_version", 1)
    if type(reported_version) is not int or reported_version != version:
        raise ValueError("The report and selection use different evidence versions")
    diffs, passed = suite_comparison(report, scenario["name"], self_test=self_test, version=version)
    if current or "evidence_version" in options:
        driver_record = read_json(driver.read_text())
        exit_code = driver_record["exit_code"]
        if type(exit_code) is not int or exit_code != 0:
            raise ValueError("The scenario driver failed")
        if version >= 10:
            expected = "suite" if scenario.get("client") == "vanilla" else "harness"
            if driver_record.get("barrier") != expected:
                raise ValueError("Missing or incorrect barrier driver")
    if current or selection.exists():
        if options.get("self") is not self_test:
            raise ValueError("Wrong comparison mode")
        if "profile" in options and not matches_profile(scenario, options["profile"]):
            raise ValueError("The selected profile differs from the requested case")
        written = folder.parent / "cases" / (scenario["name"] + ".json")
        if not same_input(read_json(written.read_text()), scenario):
            raise ValueError("The saved scenario differs from the requested case")
        if options.get("restart", False) is not scenario.get("restart", False):
            raise ValueError("The restart option differs from the requested case")
        if version >= 3 and options["real_client"] is not (scenario.get("client") == "vanilla"):
            raise ValueError("The client option differs from the requested case")
        sites = agent_sites(folder, self_test, options.get("verify_agent", False), options.get("restart", False),
                            joined=any("join" in step for step in scenario["steps"]))
        if read_json((folder / "agent-sites.json").read_text()) != sites:
            raise ValueError("Seed agent evidence does not match")
        if version >= 5:
            recorded = "recording_sha256" in driver_record
            if options.get("coverage") is not recorded:
                raise ValueError("The coverage option differs from the driver record")
        if rows is None and options.get("coverage"):
            check_coverage(folder.parent / "record", version)
    if current:
        if rows is None:
            rows = run_rows(folder.parent, version)
        saved = rows.get(scenario["name"])
        if saved is None or saved["status"] != "pass":
            raise ValueError("Missing pass or failed lab run")
    elif rows is not None:
        raise ValueError("Missing case driver evidence")
    result = verify(case, scenario, diffs, int(not passed), self_test, evidence_version=version,
                    verify_agent=options.get("verify_agent", False))
    if result["status"] != "pass":
        raise ValueError(f"{case} failed at tick {result['tick']}: {result}")
    if current and any(saved.get(k) != result[k] for k in (
            "status", "observations_planned", "observations_compared", "observations_equal")):
        raise ValueError("The saved counts or status differ from the replay")
    if current and version >= 4:
        for key in ("sound_pitches", "sound_seeds", "tree_blocks"):
            if not same_input(saved.get(key), read_json(json.dumps(result.get(key)))):
                raise ValueError(f"The saved {key} differ from the replay")
    left, right = (observations(case, scenario, lane, self_test) for lane in ("java-ref", candidate_lane(case)))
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
    parser.add_argument("--run", action="store_true", help="Replay every case and print verified totals by area")
    parser.add_argument("--candidate-image", help="Require this Coagulate image ID for a complete paired run")
    args = parser.parse_args()
    if args.candidate_image is not None and not args.run:
        parser.error("--candidate-image requires --run")
    result = check_run(args.folder, candidate_image=args.candidate_image) if args.run else check(args.folder)
    print(json.dumps(result, indent=2))
