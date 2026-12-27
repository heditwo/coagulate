#!/usr/bin/env python3
"""Proof for the normalisation rules (parity rule in AGENTS.md).

For vanilla-vs-vanilla runs (orchestrate.py --self), it compares each run once with all rules on
(must give no difference) and once per rule with that rule switched off. A rule is proven when
switching it off makes vanilla differ from vanilla. A rule that is not proven must be removed.

Usage: python3 -m harness.diff.prove_rules [run folders]   (default: every folder in <runs folder>/self/, see harness.diff.plan.runs_folder)
Exit status: 0 if the baseline is clean and every rule is proven.
"""

import argparse
import glob
import json
import os
import sys


from harness.diff import canon
from harness.diff import compare_runs
from harness.diff import plan


def random_pitch_sounds(folders: list, missing: list | None = None) -> set:
    """Sound events whose pitch differs between the two vanilla lanes of a self run. Only matched
    occurrences count: the same scenario, player and step, and the same non-random fields (sound,
    source, position or entity, volume) with the same number of occurrences in both lanes. A count
    difference is no evidence. Negative controls, capture-only scenarios and sounds that a playsound
    command of that step names are left out."""
    found = set()
    previous = set(canon.DISABLED)
    canon.DISABLED.add("sound_pitch")
    try:
        for run in folders:
            for definition in sorted(glob.glob(os.path.join(run, "*", "scenario.json"))):
                with open(definition) as handle:
                    scenario = json.load(handle)
                if scenario.get("negative_control") or scenario.get("capture_only"):
                    continue
                found |= _scenario_random_pitches(os.path.dirname(definition), missing)
    finally:
        canon.DISABLED.clear()
        canon.DISABLED.update(previous)
    return found


def _scenario_random_pitches(folder: str, missing: list | None) -> set:
    lanes = []
    for lane in (compare_runs.REFERENCE, compare_runs.CANDIDATE):
        path = os.path.join(folder, lane, "result.json")
        if not os.path.isfile(path):
            # A lane that is not there must not look like "no random pitch" (for example lane folders
            # named before a rename).
            if missing is not None:
                missing.append(path)
            return set()
        with open(path) as handle:
            lanes.append((lane, json.load(handle)))
    players = sorted(set(lanes[0][1].get("bots", {})) | set(lanes[1][1].get("bots", {})))
    found = set()
    for player in players:
        occurrences = []
        for lane, result in lanes:
            trace = os.path.join(folder, lane, "traces", f"{player}.jsonl")
            if not os.path.isfile(trace):
                break
            steps = result["steps"]
            commands = compare_runs.step_commands(steps)
            events = canon.canonicalize(trace, players, [s["start"] for s in steps], commands).events
            sounds = canon.command_sounds(commands)
            groups = {}
            for event in events:
                if event.name in ("sound", "sound_entity") and event.payload["sound"] not in sounds.get(event.step, ()):
                    fixed = {k: v for k, v in event.payload.items() if k != "pitch"}
                    groups.setdefault((event.step, event.name, json.dumps(fixed, sort_keys=True)), []).append(
                        event.payload["pitch"])
            occurrences.append(groups)
        if len(occurrences) != 2:
            continue
        for key in set(occurrences[0]) & set(occurrences[1]):
            a, b = occurrences[0][key], occurrences[1][key]
            if len(a) == len(b) and sorted(a) != sorted(b):
                found.add(json.loads(key[2])["sound"])
    return found


def diffs_for(folders: list) -> list:
    out = []
    for run in folders:
        for folder in sorted(glob.glob(os.path.join(run, "*", "scenario.json"))):
            with open(folder) as handle:
                if json.load(handle).get("capture_only"):
                    continue
            result = compare_runs.compare_scenario(os.path.dirname(folder))
            if not result["negative_control"]:
                out += [dict(d, run=os.path.basename(run)) for d in result["diffs"]]
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="*")
    parser.add_argument("--json", help="write the results to this file")
    args = parser.parse_args()
    runs = args.runs or sorted(glob.glob(os.path.join(plan.runs_folder(), "self", "*")))
    if not runs:
        print("no vanilla-vs-vanilla runs; make one with: harness/diff/self_check.sh")
        sys.exit(1)
    empty = [run for run in runs if not glob.glob(os.path.join(run, "*", "scenario.json"))]
    if empty:
        print(f"no scenario folders in: {', '.join(empty)}")
        sys.exit(1)
    canon.DISABLED.clear()
    baseline = diffs_for(runs)
    results = {"runs": runs, "baseline": len(baseline), "rules": {}}
    print(f"== Rule proof on {len(runs)} vanilla-vs-vanilla run(s): {', '.join(os.path.basename(r) for r in runs)}")
    print(f"{'baseline (all rules on)':<28} {len(baseline):>5} differences {'(must be 0)' if baseline else ''}")
    for d in baseline[:5]:
        print(f"    {d['run']} {d['scenario']} {d['kind']} {d['key']} [{d['field']}]")
    unproven = []
    missing_lanes: list = []
    random_pitch = random_pitch_sounds(runs, missing_lanes)
    for path in missing_lanes:
        print(f"{'sound_pitch':<28} no evidence: missing {path}")
        unproven.append(f"sound_pitch:missing:{path}")
    results["random_pitch_sounds"] = sorted(random_pitch)
    for sound in sorted(canon.RANDOM_PITCH_SOUNDS - random_pitch):
        print(f"{'sound_pitch':<28} {sound}: NOT PROVEN (same pitch in every vanilla run)")
        unproven.append(f"sound_pitch:{sound}")
    for sound in sorted(random_pitch - canon.RANDOM_PITCH_SOUNDS):
        print(f"{'sound_pitch':<28} {sound}: random in vanilla but not in RANDOM_PITCH_SOUNDS")
    for rule in sorted(canon.RULES):
        canon.DISABLED.clear()
        canon.DISABLED.add(rule)
        found = diffs_for(runs)
        canon.DISABLED.clear()
        # Only differences that the baseline does not have count as proof.
        seen = {json.dumps(d, sort_keys=True, default=str) for d in baseline}
        extra = [d for d in found if json.dumps(d, sort_keys=True, default=str) not in seen]
        example = f"{extra[0]['scenario']}: {extra[0]['kind']} {extra[0]['key']} [{extra[0]['field']}]" if extra else ""
        results["rules"][rule] = {"differences_without_rule": len(extra), "example": example}
        state = "proven" if extra else "NOT PROVEN"
        if not extra:
            unproven.append(rule)
        found = extra
        print(f"{rule:<28} {len(found):>5} differences without it: {state} {example[:90]}")
    if args.json:
        with open(args.json, "w") as handle:
            json.dump(results, handle, indent=1)
    ok = not baseline and not unproven
    print("RESULT:", "PASS" if ok else f"FAIL (not proven: {', '.join(unproven) or '-'})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
