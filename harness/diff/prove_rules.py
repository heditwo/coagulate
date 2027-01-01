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
                try:
                    scenario = compare_runs.read_definition(os.path.dirname(definition))
                except (OSError, ValueError, RecursionError):
                    if missing is not None:
                        missing.append(definition + " (invalid scenario)")
                    continue
                if scenario.get("negative_control") or scenario.get("capture_only"):
                    continue
                found |= _scenario_random_pitches(os.path.dirname(definition), scenario, missing)
    finally:
        canon.DISABLED.clear()
        canon.DISABLED.update(previous)
    return found


def _scenario_random_pitches(folder: str, definition: dict, missing: list | None) -> set:
    lanes = []
    for lane in (compare_runs.REFERENCE, compare_runs.CANDIDATE):
        path = os.path.join(folder, lane, "result.json")
        if not os.path.isfile(path):
            # A lane that is not there must not look like "no random pitch" (for example lane folders
            # named before a rename).
            if missing is not None:
                missing.append(path)
            return set()
        try:
            lanes.append((lane, compare_runs.read_result(path, os.path.basename(folder), compare_runs.REFERENCE)))
        except (OSError, ValueError, RecursionError):
            if missing is not None:
                missing.append(path + " (invalid vanilla result)")
            return set()
    for lane, result in lanes:
        if result.get("error") or plan.check(definition, result.get("steps", [])):
            # A lane that is not exactly the plan pairs steps wrongly: no evidence from this scenario.
            if missing is not None:
                missing.append(os.path.join(folder, lane, "result.json (not the plan)"))
            return set()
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


def _identity(d: dict) -> tuple:
    return (d.get("run"), d["scenario"], d["kind"], d["key"], d.get("field"), d.get("player"), d.get("step"))


def held_evidence(baseline: list, with_rule: list) -> list:
    """Baseline mismatches that are completely gone with the held rule on. A mismatch that is still there
    in a changed form (same scenario, kind, key, field, player and step) is not gone."""
    remaining = {_identity(d) for d in with_rule}
    return [d for d in baseline if _identity(d) not in remaining]


def verdict(baseline: list, unproven: list) -> bool:
    """Approval needs no difference with all active rules on and evidence for every active rule and every
    random-pitch sound. Held rules are not part of it."""
    return not baseline and not unproven


def _compare(job: tuple) -> list:
    """One scenario folder with the given rule state (runs in a worker process)."""
    folder, run, disabled, proof_enabled = job
    canon.DISABLED.clear()
    canon.DISABLED.update(disabled)
    canon.PROOF_ENABLED.clear()
    canon.PROOF_ENABLED.update(proof_enabled)
    result = compare_runs.compare_scenario(folder, self_test=True, skip_capture=True)
    if result.get("capture_only"):
        return []
    if result["negative_control"]:
        return [dict(d, run=run) for d in result["diffs"] if d["kind"] != "expect" and compare_runs._is_failure(d)]
    return [dict(d, run=run) for d in result["diffs"]]


_POOL = None


def _pool():
    """Worker processes for the scenario comparisons (PROVE_JOBS, default 4; 1 compares in this process).
    Each job carries the rule state, so the result is the same as in one process."""
    global _POOL
    jobs = int(os.environ.get("PROVE_JOBS", "4"))
    if jobs <= 1:
        return None
    if _POOL is None:
        import concurrent.futures
        import multiprocessing
        _POOL = concurrent.futures.ProcessPoolExecutor(jobs, mp_context=multiprocessing.get_context("fork"))
    return _POOL


def diffs_for(folders: list) -> list:
    jobs = []
    for run in folders:
        for folder in sorted(glob.glob(os.path.join(run, "*", "scenario.json"))):
            jobs.append((os.path.dirname(folder), os.path.basename(run), set(canon.DISABLED), set(canon.PROOF_ENABLED)))
    pool = _pool()
    results = pool.map(_compare, jobs) if pool else map(_compare, jobs)
    out = []
    for diffs in results:
        out += diffs
    if pool is None:
        canon.DISABLED.clear()
        canon.DISABLED.update(jobs[0][2] if jobs else set())
        canon.PROOF_ENABLED.clear()
        canon.PROOF_ENABLED.update(jobs[0][3] if jobs else set())
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("runs", nargs="*")
    parser.add_argument("--json", help="write the results to this file")
    args = parser.parse_args()
    runs = args.runs or sorted(run for run in glob.glob(os.path.join(plan.runs_folder(), "self", "*"))
                               if os.path.isfile(os.path.join(run, "report.json")) and not os.path.islink(run))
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
    seen = {json.dumps(d, sort_keys=True, default=str) for d in baseline}
    results["held"] = {}
    for rule in sorted(canon.HELD & set(canon.RULES)):
        # Diagnostics only: a held rule never decides the exit status. It is evidence for leaving hold
        # only when the baseline (rule off) has differences that disappear completely with the rule on.
        canon.PROOF_ENABLED.add(rule)
        with_rule = diffs_for(runs)
        canon.PROOF_ENABLED.discard(rule)
        vanished = held_evidence(baseline, with_rule)
        example = f"{vanished[0]['scenario']}: {vanished[0]['kind']} {vanished[0]['key']} [{vanished[0]['field']}]" if vanished else ""
        results["held"][rule] = {"mismatches_gone_with_rule": len(vanished), "example": example}
        print(f"{rule:<28} {len(vanished):>5} baseline mismatches gone with it (held, diagnostics only) {example[:80]}")
    for rule in sorted(set(canon.RULES) - canon.HELD):
        canon.DISABLED.clear()
        canon.DISABLED.add(rule)
        found = diffs_for(runs)
        canon.DISABLED.clear()
        # Only differences that the baseline does not have count as proof.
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
    ok = verdict(baseline, unproven)
    print("RESULT:", "PASS" if ok else f"FAIL (not proven: {', '.join(unproven) or '-'})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
