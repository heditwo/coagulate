import json
import math
import re

from harness.diff import compare_runs, plan as harness_plan, snbt
from harness.diff.plan import PRELUDE
from .chat import signed_inputs
from .inventory import missing_actions
from .saved import BLOCK_QUERY, block_data, reloaded, stacks, world_problem
from .scenario import BLOCK_TEST, CONTROL_FIELDS
from .sound import pitches

EVIDENCE_VERSION = 4 if hasattr(harness_plan, "BARRIER_PING") else 3
TIME = re.compile(r"The game time is (-?\d+) tick\(s\)")
TAGGED_ENTITY = re.compile(r"data get entity @e\[tag=([a-zA-Z0-9_-]+),limit=1\]")
COMMAND_ERROR = re.compile(r"unknown (?:or incomplete )?command|not implemented|unsupported command", re.I)
EXECUTION_ERROR = "An unexpected error occurred while trying to execute that command"


def complete_trace(path):
    if not path.is_file():
        return False
    with path.open("rb") as stream:
        header = json.loads(next(stream, b"{}"))
        if header.get("type") != "header":
            return False
        for count, line in enumerate(stream):
            frame = json.loads(line)
            if frame.get("type") == "end":
                return (count > 0 and frame.get("frames") == count and not frame.get("errors")
                        and not stream.read(1))
            if frame.get("type") != "frame" or frame.get("error") or not frame.get("hex"):
                return False
    return False


def changed(a, b):
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(a.keys() | b.keys()):
            if key not in a or key not in b:
                return "." + key
            if a[key] != b[key]:
                return "." + key + changed(a[key], b[key])
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                return f"[{i}]" + changed(x, y)
        if len(a) != len(b):
            return ".length"
    return ""


def observation_output(record):
    output = record["output"]
    if record["kind"] == "rcon" and isinstance(output, str) and " has the following entity data: " in output:
        return compare_runs.normalize_output(record, {})
    return output


def has_change(records, indices):
    initial = None
    for index in indices:
        row = records[index]
        output = observation_output(row)
        if BLOCK_QUERY.fullmatch(row["input"]):
            value = stacks(block_data(row)["Items"])
        elif row["input"].startswith("execute if block "):
            if output not in ("Test passed", "Test failed"):
                continue
            value = output
        else:
            _, found, text = output.partition(" has the following entity data: ")
            if not found:
                continue
            value = snbt.parse(text)
        if initial is None:
            initial = value
        elif value != initial:
            return True
    return False


def finite_double(value):
    return isinstance(value, str) and value.endswith(("d", "D")) and math.isfinite(float(value[:-1]))


def tagged_entity_data(tag, output):
    _, found, payload = output.partition(" has the following entity data: ")
    if not found:
        return False
    data = snbt.parse(payload)
    if not isinstance(data, dict) or not isinstance(data.get("Tags"), list) or f'"{tag}"' not in data["Tags"]:
        return False
    for key in ("Pos", "Motion"):
        vector = data.get(key)
        if not isinstance(vector, list) or len(vector) != 3 or not all(map(finite_double, vector)):
            return False
    return True


def structure_data(command, output):
    path = command.rsplit(" ", 1)[-1]
    _, found, payload = output.partition(" has the following entity data: ")
    if not found:
        return False
    value = snbt.parse(payload)
    if path == "LeftHanded":
        return value in ("0b", "1b")
    if path in ("variant", "sound_variant"):
        return isinstance(value, str) and re.fullmatch(r'"minecraft:[a-z0-9_./-]+"', value) is not None
    if path != "attributes" or not isinstance(value, list):
        return False
    ranges = [entry for entry in value if isinstance(entry, dict) and entry.get("id") == '"minecraft:follow_range"']
    if len(ranges) != 1 or not isinstance(ranges[0].get("modifiers"), list):
        return False
    bonuses = [mod for mod in ranges[0]["modifiers"]
               if isinstance(mod, dict) and mod.get("id") == '"minecraft:random_spawn_bonus"']
    if len(bonuses) != 1:
        return False
    return finite_double(bonuses[0].get("amount"))


def candidate_lane(folder):
    # Pre-rename captures use the same old name for the lane directory and the report key.
    if not (folder / "coagulate").exists() and (folder / "coagula").is_dir():
        return "coagula"
    return "coagulate"


def comparison(report, name):
    entry, = report["scenarios"]
    if (entry["scenario"] != name or entry.get("capture_only") or entry.get("negative_control")
            or not isinstance(entry["unknown"], list)):
        raise ValueError(f"Invalid comparison for {name}")
    if any(entry.get(key) for key in ("known", "known_ids", "known_diffs", "unstable_in_vanilla", "masked_in_vanilla")):
        raise ValueError(f"Known or masked differences in {name}")
    passed = (report.get("ok") is True and entry.get("ok") is True and not report.get("error")
              and not entry.get("error") and not report.get("errors") and not entry.get("errors")
              and not report.get("stale_known") and not entry["unknown"])
    return entry["unknown"], passed


def nbt_field(diff, candidate):
    try:
        a, b = (snbt.parse(diff[key].split(" data: ", 1)[1]) for key in ("java", candidate))
        return changed(a, b)
    except (KeyError, AttributeError, IndexError, snbt.SnbtError):
        return ""


def observation_indices(scenario):
    return {i for i, step in enumerate(scenario["steps"]) if step["note"][1] not in CONTROL_FIELDS}


def failed_evidence(scenario, field, error):
    try:
        planned = len(observation_indices(scenario))
    except (KeyError, TypeError, IndexError):
        planned = 0
    return {"status": "fail", "field": field, "detail": str(error), "tick": None, "step": -1,
            "observations_compared": 0, "observations_equal": 0,
            "observations_planned": planned}


def count_observations(totals, area, result):
    if area == "_run":
        return
    status = result["status"]
    counts = {key: result["observations_" + key] for key in ("planned", "compared", "equal")}
    if (any(type(value) is not int for value in counts.values())
            or not 0 <= counts["equal"] <= counts["compared"] <= counts["planned"]
            or status == "pass" and (not counts["planned"] or counts["equal"] != counts["planned"])):
        raise ValueError(f"Invalid observation counts for {area}: {counts}")
    group = totals.setdefault(area, {}).setdefault(status, {})
    for key, count in counts.items():
        group[key] = group.get(key, 0) + count


def verify(folder, scenario, diffs, exit_code, self_test, *, evidence_version=EVIDENCE_VERSION, verify_agent=False):
    try:
        return verify_records(folder, scenario, diffs, exit_code, self_test, evidence_version, verify_agent)
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        return failed_evidence(scenario, "run.invalid_evidence", error)


def verify_records(folder, scenario, diffs, exit_code, self_test, evidence_version, verify_agent):
    if verify_agent and not self_test:
        raise ValueError("Agent verification requires two vanilla lanes")
    issues = []
    prelude = scenario.get("prelude", PRELUDE)
    offset = len(prelude)
    plan = [{"rcon": command, "note": (None, "prelude")} for command in prelude] + scenario["steps"]
    observations = observation_indices(scenario)
    if scenario.get("reference_runs", 1) != 1 or any(folder.glob("java-ref-*")):
        raise ValueError("Suite cases require exactly one reference lane")
    if not observations:
        issues.append((-1, "no_observations"))
    checked = observations.copy()
    sound = {}
    seeds = {}
    lane_records = {}
    reloads = {}
    candidate = candidate_lane(folder)
    for lane in ("java-ref", candidate):
        path = folder / lane / "result.json"
        if not path.is_file():
            issues.append((-1, lane + ".missing"))
            checked.clear()
            continue
        result = json.loads(path.read_text())
        records = result["steps"]
        server = "java-ref" if self_test else lane
        if ((evidence_version >= 3 or "client" in result)
                and result.get("client", "joinkit") != scenario.get("client", "joinkit")):
            issues.append((-1, lane + ".wrong_client"))
            checked.clear()
            continue
        if result.get("scenario") != scenario["name"] or result.get("server") != server:
            issues.append((-1, lane + ".wrong_result"))
            checked.clear()
            continue
        if result.get("error") or result.get("errors") or not isinstance(records, list) or not records:
            issues.append((-1, lane + ".runner"))
            checked.clear()
            continue
        bots = result.get("bots", {})
        if any(bot.get("errors") or bot.get("disconnect_reason") for bot in bots.values()):
            issues.append((-1, lane + ".client_error"))
            checked.clear()
            continue
        seeds[lane] = {}
        sound[lane] = pitches(path.parent, records, seeds=seeds[lane])
        lane_records[lane] = records
        containers = dict.fromkeys(scenario.get("saved_containers", []))
        base = None
        verified_tick = None
        joined = False
        if len(records) > len(plan):
            issues.append((len(plan), lane + ".unexpected_step"))
        for index, step in enumerate(plan):
            i = index - offset
            if index >= len(records):
                issues.append((index, lane + ".missing_step"))
                checked.difference_update(range(i, len(scenario["steps"])))
                if step["note"] == [0, "clock"]:
                    checked.clear()
                break
            record = records[index]
            tick, field = step["note"]
            if field == "clock":
                verified_tick = None
            if i in observations and (verified_tick is None or verified_tick != tick):
                checked.discard(i)
                issues.append((index, lane + ".unverified_tick"))
            phase = "prelude" if i < 0 else "steps"
            kind, = step.keys() - {"note", "settle"}
            needs_output = kind not in ("sleep", "wait_ticks") or i in observations
            if (record.get("step") != index or record.get("phase") != phase or record.get("kind") != kind
                    or record.get("input") != step[kind] or "expect" in record or record.get("error") or record.get("errors")
                    or (i in observations and isinstance(record.get("output"), str) and not record["output"].strip())
                    or "output" not in record or (needs_output and record["output"] is None)):
                issues.append((index, lane + (".missing_observation" if i in observations else ".invalid_step")))
                checked.discard(i)
                if tick == 0 and field in ("clock", "freeze"):
                    checked.clear()
                continue
            if scenario["profile"] == "village":
                if field == "freeze" and record["output"] != "The game is frozen":
                    issues.append((index, lane + ".freeze"))
                    checked.clear()
                if i in observations and not structure_data(record["input"], record["output"]):
                    issues.append((index, lane + ".missing_structure_data"))
                    checked.discard(i)
            if (i in observations and kind == "rcon" and BLOCK_TEST.fullmatch(record["input"])
                    and record["output"] not in ("Test passed", "Test failed")):
                issues.append((index, lane + ".invalid_block_test"))
                checked.discard(i)
            if (i in observations and kind == "rcon" and (target := TAGGED_ENTITY.fullmatch(record["input"]))
                    and (tick == 0 or record["output"] != "No entity was found")
                    and not tagged_entity_data(target[1], record["output"])):
                issues.append((index, lane + ".missing_entity_data"))
                checked.discard(i)
            if "join" in step:
                joined = True
                if not isinstance(record["output"], dict) or record["output"].get("spawned") is not True:
                    issues.append((index, lane + ".spawn"))
                trace = path.parent / "traces" / (step["join"] + ".jsonl")
                if step["join"] not in bots or not complete_trace(trace):
                    issues.append((index, lane + ".trace"))
                else:
                    for failed in missing_actions(trace, records, step["join"]):
                        issues.append((failed, lane + ".inventory_input"))
                    if scenario.get("client") == "vanilla" and scenario["profile"] == "default":
                        for failed in signed_inputs(trace, records, step["join"]):
                            issues.append((failed, lane + ".missing_signed_input"))
            if field in containers:
                containers[field] = record
            if "save" in step:
                problem = world_problem(path.parent / "world", containers)
                if not problem and scenario.get("restart"):
                    setup, readings = reloaded(path.parent, scenario, server)
                    problem = world_problem(path.parent / "world", readings)
                    if problem:
                        problem = "reload." + problem
                    else:
                        reloads[lane] = setup, {key: block_data(row) for key, row in readings.items()}
                if problem:
                    issues.append((index, lane + "." + problem))
            if field == "clock":
                match = TIME.fullmatch(str(record.get("output")))
                if match and tick == 0 and base is None:
                    base = int(match[1])
                if not match or base is None or int(match[1]) - base != tick:
                    issues.append((index, lane + ".clock"))
                    if tick == 0:
                        checked.clear()
                else:
                    verified_tick = tick
            if joined and evidence_version >= 4:
                end = TIME.fullmatch(str(record.get("end_game_time")))
                if not end or ((field == "clock" or i in observations)
                               and (base is None or int(end[1]) - base != tick)):
                    issues.append((index, lane + ".end_game_time"))
                    if field == "clock":
                        verified_tick = None
                        if tick == 0:
                            checked.clear()
                    elif i in observations:
                        checked.discard(i)
                    else:
                        checked.difference_update(range(i, len(scenario["steps"])))
            if record["kind"] == "rcon" and record["output"] == EXECUTION_ERROR:
                issues.append((index, lane + ".command_error"))
                if i in observations:
                    checked.discard(i)
                else:
                    checked.difference_update(range(i, len(scenario["steps"])))
            if lane == "java-ref" and record["kind"] == "rcon":
                output = str(record.get("output"))
                if COMMAND_ERROR.search(output) or "<--[HERE]" in output:
                    issues.append((index, "invalid_reference_command"))
                if field in ("setup", "arena") and "not loaded" in output.lower():
                    issues.append((index, "unloaded_arena"))
    absent = {step["note"][1] for i, step in enumerate(scenario["steps"])
              if i in observations and i not in checked and step["note"][0] == 0
              and TAGGED_ENTITY.fullmatch(step.get("rcon", ""))}
    checked.difference_update(i for i in observations if scenario["steps"][i]["note"][1] in absent)
    for field in scenario.get("require_change", []):
        indices = sorted(i for i in observations if scenario["steps"][i]["note"][1] == field)
        verified = [offset + i for i in indices
                    if i in checked and scenario["steps"][i]["note"][0] >= scenario.get("change_from", 0)]
        for lane, records in lane_records.items():
            if not has_change(records, verified):
                checked.difference_update(indices)
                issues.append((offset + max(indices), lane + ".no_change"))
    if scenario.get("restart") and (len(reloads) != 2 or reloads["java-ref"] != reloads[candidate]):
        issues.append((len(plan) - 1, "reload.mismatch"))
    if any(0 <= index < offset for index, _ in issues):
        checked.clear()
    for index, reference in sound.get("java-ref", {}).items():
        received = sound.get(candidate, {}).get(index, [])
        if not reference or not received:
            issues.append((index, ".sound.missing"))
        elif reference != received:
            issues.append((index, ".sound.pitch"))
        elif not verify_agent and seeds["java-ref"][index] != seeds[candidate][index]:
            issues.append((index, ".sound.seed"))
    unsupported = False
    mismatches = set()
    for diff in diffs:
        match = re.match(r"step (\d+)", str(diff.get("step", diff["key"])))
        index = int(match[1]) if match else -1
        if diff["kind"] == "world":
            index = next((n for n, step in enumerate(plan) if "save" in step), -1)
        if diff["kind"] == "observation":
            mismatches.add(index - offset)
        suffix = nbt_field(diff, candidate)
        if diff["kind"] == "packet":
            suffix = "." + diff["key"] + "." + diff["field"]
        issues.append((index, suffix or diff.get("field") or diff["kind"]))
        if (not self_test and diff["kind"] == "observation"
                and COMMAND_ERROR.search(str(diff.get(candidate)))
                and not COMMAND_ERROR.search(str(diff.get("java")))):
            unsupported = True
    counts = {"observations_planned": len(observations), "observations_compared": len(checked),
              "observations_equal": len(checked - mismatches)}
    if sound.get("java-ref"):
        counts["sound_pitches"] = sound
        counts["sound_seeds"] = seeds
    if not issues and exit_code:
        issues.append((-1, "driver"))
    if not issues:
        return {"status": "pass", **counts}
    index, suffix = min(issues, key=lambda issue: issue[0])
    tick, field = plan[index]["note"] if 0 <= index < len(plan) else (None, "run")
    if field in ("setup", "action", "finish") and tick is not None:
        step = scenario["steps"][index - offset]
        if step.get("rcon", "").strip():
            field += "." + step["rcon"].split()[0]
        else:
            field += "." + next(k for k in step if k not in ("note", "settle"))
    return {**counts, "status": "unsupported" if unsupported else "fail", "tick": tick,
            "field": field + ("" if suffix.startswith(".") else ".") + suffix, "step": index}
