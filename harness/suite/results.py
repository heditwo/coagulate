from functools import cache
import re

from harness.diff import anvil, compare_runs, snbt
from harness.diff.plan import PRELUDE, game_time, valid_prelude_reply
from harness.joinkit import wire
from harness.joinkit.decoders import blocks_report
from . import animals, gametest, vehicles
from .records import read_json, same_input
from .chat import chat_inputs
from .client_profile import online
from .entity_data import entity_vector, living_value, pig_attack_reading, structure_data, tagged_entity_data
from .inventory import missing_actions
from .portals import transfer_failure, transfer_steps
from .recipe_book import book_failure
from .rider import rider_failure
from .saved import (BLOCK_QUERY, PLACED_STACK, RELEASE_ARENA, RELEASE_REPLY, block_data,
                    reloaded, stacks, world_problem)
from .scenario import (BLOCK_TEST, CONTROL_FIELDS, CONTROL_REPLIES, ENTITY_COUNT, SADDLE_SLOT, SADDLE_TEST,
                       FORCE_QUERY, HARNESS, check_observations, check_players, compile_case, initial_inventories)
from .sound import SADDLE_CASES, command_pitch, pitches, saddle_sounds
from .trace import barrier_failure, client_barrier_failure, complete_trace
from .trees import check_tree, compare_trees, setup_reply, tree_box

EVIDENCE_VERSION = 11 if hasattr(wire, "barrier_marker") else 9
POSITIVE_COUNT = re.compile(r"Test passed\. Count: [1-9][0-9]*")
SETUP_ENTITY = re.compile(r"execute if entity @e\[type=(?:minecraft:)?[a-z0-9_]+,tag=[a-zA-Z0-9_-]+\]")
TAGGED_ENTITY = re.compile(r"data get entity @e\[tag=([a-zA-Z0-9_-]+),limit=1\]")
PLAYER_INVENTORY = re.compile(r"data get entity ([a-zA-Z0-9_]{1,16}) Inventory")
COMMAND_ERROR = re.compile(r"unknown (?:or incomplete )?command|not implemented|unsupported command", re.I)
EXECUTION_ERROR = "An unexpected error occurred while trying to execute that command"


@cache
def block_states():
    report = blocks_report()
    states = frozenset(report.get("names", {}).values())
    if not states or len(states) != report.get("count"):
        raise ValueError("Missing or incomplete vanilla block report")
    return states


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


def player_inventory(player, output):
    prefix = f"{player} has the following entity data: "
    if not isinstance(output, str) or not output.startswith(prefix):
        return None
    try:
        inventory = stacks(snbt.parse(output[len(prefix):]))
    except (ValueError, KeyError, TypeError, IndexError, AttributeError):
        return None
    for slot, (item, count, _) in inventory.items():
        if (not -128 <= slot <= 127 or count.value <= 0
                or not re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", item.value)):
            return None
    return inventory


def hand_matches(action, output):
    if "hold" in action:
        player, item, slot = action["hold"][:3]
    else:
        player, slot = action["slot"]
        item = None
    inventory = player_inventory(player, output)
    if inventory is None:
        return False
    if item is None:
        return slot not in inventory
    return slot in inventory and inventory[slot][0].value == item and inventory[slot][1].value == 1


ENTITY_PATH = re.compile(r"data get entity \S+ (\S+)")


def missing_path_replies(path):
    """The replies of a data get for a path whose first missing node is any prefix of it (vanilla names that node)."""
    ends = [m.start() for m in re.finditer(r"[.\[]", path)] + [len(path)]
    return {f"Found no elements matching {path[:end]}" for end in ends if end}


def has_change(records, indices, *, test_instance=False):
    initial = None
    for index in indices:
        row = records[index]
        output = observation_output(row)
        if BLOCK_QUERY.fullmatch(row["input"]):
            block = block_data(row)
            value = block["data"]["status"] if test_instance else stacks(block["Items"])
        elif player := PLAYER_INVENTORY.fullmatch(row["input"]):
            value = player_inventory(player[1], output)
            if value is None:
                continue
        elif SADDLE_TEST.fullmatch(row["input"]):
            if output not in ("Test failed", "Test passed. Count: 1"):
                continue
            value = output
        elif ENTITY_COUNT.fullmatch(row["input"]):
            if not POSITIVE_COUNT.fullmatch(output):
                continue
            value = output
        elif row["input"].startswith("execute if block "):
            if output not in ("Test passed", "Test failed"):
                continue
            value = output
        else:
            _, found, text = output.partition(" has the following entity data: ")
            if found:
                value = snbt.parse(text)
            elif (path := ENTITY_PATH.fullmatch(row["input"])) and output in missing_path_replies(path[1]):
                # A path that appears later (a name tag, a new effect) is a change from absent to present.
                value = ("absent",)
            else:
                continue
        if initial is None:
            initial = value
        elif value != initial:
            return True
    return False


def candidate_lane(folder):
    # Pre-rename captures use the same old name for the lane directory and the report key.
    if not (folder / "coagulate").exists() and (folder / "coagula").is_dir():
        return "coagula"
    return "coagulate"


def suite_comparison(report, name, *, self_test, version):
    if (version >= 11 or "self_test" in report) and report.get("self_test") is not self_test:
        raise ValueError(f"Wrong comparison mode for {name}")
    return comparison(report, name)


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


def force_reply(query, forced):
    x, z = (int(value) // 16 for value in query.groups())
    status = "marked" if forced else "not marked"
    return f"Chunk at [{x}, {z}] in minecraft:overworld is {status} for force loading"


def observation_indices(scenario):
    return {i for i, step in enumerate(scenario["steps"]) if step["note"][1] not in CONTROL_FIELDS}


def unreported_outputs(name, records, candidate, diffs):
    if len(records) != 2:
        return
    reported = {entry["key"].split(" ", 2)[1] for entry in diffs
                if entry["kind"] == "observation" and entry.get("field") == "output"
                and entry["key"].startswith("step ")}
    lanes = {compare_runs.REFERENCE: {"steps": records["java-ref"]},
             compare_runs.CANDIDATE: {"steps": records[candidate]}}
    for entry in compare_runs.compare_steps(name, lanes):
        if entry["field"] == "output" and entry["key"].split(" ", 2)[1] not in reported:
            if candidate != compare_runs.CANDIDATE:
                entry[candidate] = entry.pop(compare_runs.CANDIDATE)
            yield entry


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
    counts = {key: result.get("observations_" + key) for key in ("planned", "compared", "equal")}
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
    check_observations(scenario["steps"])
    animal = scenario["name"] in animals.NAMES
    if animal:
        expected, = (compile_case(area, name, case) for area, name, case in animals.cases()
                     if scenario["name"] == area + "--" + name)
        if not same_input(scenario, expected):
            raise ValueError("Incomplete animal interaction plan")
    vehicle_case = scenario["name"] == "entities--" + vehicles.NAME
    if vehicle_case:
        expected = compile_case("entities", vehicles.NAME, vehicles.case())
        if scenario.get("restart"):
            expected["restart"] = True
        if not same_input(scenario, expected):
            raise ValueError("Incomplete chest vehicle plan")
    if scenario["name"] == "gameplay--attack-pig":
        case = read_json((HARNESS / "scenarios/suite/gameplay/attack-pig.json").read_text())
        case.pop("tier")
        if not same_input(scenario, compile_case("gameplay", "attack-pig", case)):
            raise ValueError("Incomplete pig attack setup or observation window")
    test_plan = gametest.expected_plan(scenario["name"])
    if test_plan is not None and not same_input(scenario, test_plan):
        raise ValueError("Incomplete GameTest setup or observation window")
    if test_plan is not None:
        test_replies, rotation, completion = gametest.start(scenario["name"])
    placed = initial_inventories(scenario["steps"])
    if scenario.get("reference_runs", 1) != 1 or any(folder.glob("java-ref-*")):
        raise ValueError("Suite cases require exactly one reference lane")
    if not observations:
        issues.append((-1, "no_observations"))
    checked = observations.copy()
    sound = {}
    seeds = {}
    lane_records = {}
    reloads = {}
    trees = {}
    tree_summary = None
    candidate = candidate_lane(folder)
    players = check_players(plan)
    for lane in ("java-ref", candidate):
        path = folder / lane / "result.json"
        if not path.is_file():
            issues.append((-1, lane + ".missing"))
            checked.clear()
            continue
        result = read_json(path.read_text())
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
        traces = {trace.stem for trace in (path.parent / "traces").glob("*.jsonl")}
        if bots.keys() - players or traces - players:
            issues.append((-1, lane + ".unexpected_player"))
            checked.clear()
            continue
        seeds[lane] = {}
        sound[lane] = pitches(path.parent, records, seeds=seeds[lane])
        lane_records[lane] = records
        containers = dict.fromkeys(scenario.get("saved_containers", []))
        base = None
        verified_tick = None
        joined = False
        baseline_index = next((n for n, step in enumerate(plan) if step["note"] == [0, "clock"]), None)
        if baseline_index is None:
            raise ValueError("Missing tick 0 clock")
        planned_base = (game_time(records[baseline_index].get("output"))
                        if baseline_index < len(records) else None)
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
            if (type(record.get("step")) is not int or record["step"] != index
                    or record.get("phase") != phase or record.get("kind") != kind
                    or not same_input(record.get("input"), step[kind]) or "expect" in record
                    or record.get("error") or record.get("errors")
                    or (kind in ("attack", "interact") and record.get("output") != "done")
                    or (i in observations and isinstance(record.get("output"), str) and not record["output"].strip())
                    or "output" not in record or (needs_output and record["output"] is None)):
                issues.append((index, lane + (".missing_observation" if i in observations else ".invalid_step")))
                checked.discard(i)
                if i not in observations and field != "clock":
                    checked.difference_update(range(i, len(scenario["steps"])))
                if tick == 0 and field == "clock":
                    checked.clear()
                continue
            if (field == "prelude" and (test_plan is not None or record["input"] == "time query gametime")
                    and not valid_prelude_reply(record["input"], record["output"])):
                issues.append((index, lane + ".prelude_reply"))
                checked.clear()
            if i in observations and kind == "client_block" and record["output"] not in block_states():
                issues.append((index, lane + ".invalid_block_state"))
                checked.discard(i)
            force = FORCE_QUERY.fullmatch(step.get("rcon", "")) if i in observations else None
            if force and record["output"] not in (force_reply(force, True), force_reply(force, False)):
                issues.append((index, lane + ".invalid_force_query"))
                checked.discard(i)
            if test_plan is not None:
                if i in observations:
                    active = completion is None or tick < completion
                    if force:
                        valid = record["output"] == force_reply(force, active)
                    else:
                        valid = gametest.valid_observation(scenario["name"], record, field, tick, rotation, completion)
                    if not valid:
                        issues.append((index, lane + ".test_instance"))
                        checked.discard(i)
                elif step.get("rcon") in test_replies and record["output"] != test_replies[step["rcon"]]:
                    issues.append((index, lane + ".test_start"))
                    checked.clear()
            if (animal and i in observations and field != "inventory"
                    and not animals.valid_read(scenario["name"], field, tick, record["output"])):
                issues.append((index, lane + ".invalid_animal_read"))
                checked.discard(i)
            if (scenario["name"] == "gameplay--attack-pig" and i in observations
                    and not pig_attack_reading(tick, field, record["output"])):
                issues.append((index, lane + ".attack_target"))
                checked.discard(i)
            if scenario["profile"] == "village":
                if i in observations and not structure_data(record["input"], record["output"]):
                    issues.append((index, lane + ".missing_structure_data"))
                    checked.discard(i)
            if (field == "setup" and kind == "rcon" and BLOCK_TEST.fullmatch(record["input"])
                    and record["output"] != "Test passed"):
                issues.append((index, lane + ".missing_setup_block"))
                checked.clear()
            if (field == "setup" and kind == "rcon" and SETUP_ENTITY.fullmatch(record["input"])
                    and record["output"] != "Test passed. Count: 1"):
                issues.append((index, lane + ".setup_entity_count"))
                checked.clear()
            if field == "check_hand" and not hand_matches(plan[index - 1], record["output"]):
                issues.append((index, lane + ".initial_hand"))
                checked.clear()
            if i in observations and kind == "rcon" and (player := PLAYER_INVENTORY.fullmatch(record["input"])):
                inventory = player_inventory(player[1], record["output"])
                if inventory is None or (animal and not animals.valid_inventory(scenario["name"], tick, inventory)):
                    issues.append((index, lane + ".invalid_inventory"))
                    checked.discard(i)
            if (i in observations and kind == "rcon" and ENTITY_COUNT.fullmatch(record["input"])
                    and record["output"] != "Test failed" and not POSITIVE_COUNT.fullmatch(record["output"])):
                issues.append((index, lane + ".invalid_entity_count"))
                checked.discard(i)
            if (i in observations and kind == "rcon" and SADDLE_SLOT.fullmatch(record["input"])
                    and record["output"] != "Test passed. Count: 1"):
                issues.append((index, lane + ".missing_saddle_slot"))
                checked.discard(i)
            if (i in observations and kind == "rcon" and SADDLE_TEST.fullmatch(record["input"])
                    and record["output"] not in ("Test failed", "Test passed. Count: 1")):
                issues.append((index, lane + ".invalid_saddle_count"))
                checked.discard(i)
            if (i in observations and kind == "rcon" and BLOCK_TEST.fullmatch(record["input"])
                    and record["output"] not in ("Test passed", "Test failed")):
                issues.append((index, lane + ".invalid_block_test"))
                checked.discard(i)
            if (i in observations and kind == "rcon" and record["input"].startswith("data get entity ")
                    and record["input"].endswith((" Health", " HurtTime"))
                    and (tick == 0 or record["output"] != "No entity was found")
                    and not living_value(record["input"].rsplit(" ", 1)[1], record["output"])):
                issues.append((index, lane + ".invalid_living_value"))
                checked.discard(i)
            if (i in observations and kind == "rcon" and record["input"].startswith("data get entity ")
                    and record["input"].endswith((" Pos", " Motion"))
                    and record["output"] != "No entity was found" and not entity_vector(record["output"])):
                issues.append((index, lane + ".invalid_vector"))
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
                    checked.difference_update(range(i, len(scenario["steps"])))
                trace = path.parent / "traces" / (step["join"] + ".jsonl")
                authenticated = online(scenario["profile"])
                if step["join"] not in bots or not complete_trace(trace, authenticated=authenticated):
                    issues.append((index, lane + ".trace"))
                    checked.clear()
                else:
                    if scenario["name"] == "commands--test-position":
                        failed = gametest.highlight_failure(trace, records, index)
                        if failed is not None:
                            issues.append((failed, lane + ".test_highlight"))
                            checked.clear()
                    if scenario["name"] in SADDLE_CASES:
                        sound_step, values = saddle_sounds(trace, records, scenario["name"])
                        if values:
                            seeds[lane][sound_step] = values
                    if scenario["name"] in ("entities--pig-rider-effects", "entities--pig-rider-spawn",
                                             "entities--pig-rider-infinite"):
                        height = 65.0 if scenario["name"] == "entities--pig-rider-effects" else -59.0
                        failed = rider_failure(trace, records, step["join"], index, spawn_y=height,
                                               infinite=scenario["name"] == "entities--pig-rider-infinite")
                        if failed is not None:
                            issues.append((failed, lane + ".rider_effects"))
                            checked.clear()
                    if scenario["name"] == "commands--recipe-book":
                        failed = book_failure(trace, records, index)
                        if failed is not None:
                            issues.append((failed, lane + ".recipe_book"))
                            checked.clear()
                    target_uuid = animals.TARGET if animal else None
                    for failed in missing_actions(trace, records, step["join"], target_uuid=target_uuid):
                        issues.append((failed, lane + ".inventory_input"))
                        checked.difference_update(range(failed - offset, len(scenario["steps"])))
                    real = scenario.get("client") == "vanilla"
                    if evidence_version >= (8 if real else 6):
                        if real:
                            failed = client_barrier_failure(trace, plan, step["join"], index)
                        else:
                            failed = barrier_failure(trace, plan, step["join"], index, chat=evidence_version >= 10)
                        if failed is not None:
                            issues.append((failed, lane + ".barrier"))
                            checked.difference_update(range(failed - offset, len(scenario["steps"])))
                    if not real or authenticated:
                        for failed in chat_inputs(trace, records, step["join"], signed=real):
                            issues.append((failed, lane + (".invalid_signed_chat" if real else ".missing_chat_input")))
                            checked.difference_update(range(failed - offset, len(scenario["steps"])))
            if kind == "rcon" and (target := PLACED_STACK.fullmatch(record["input"])):
                position = target[1].replace(" ", ", ")
                reply = str(record["output"])
                if not re.fullmatch(rf"Replaced 1 slot\(s\) at {position} with \[.+\]", reply):
                    issues.append((index, lane + ".item_replace"))
                    checked.difference_update(range(i, len(scenario["steps"])))
            if field in containers:
                if vehicle_case:
                    vehicles.reading(field, record)
                containers[field] = record
            if tick == 0 and i in observations and kind == "rcon" and record["input"] in placed:
                contents = stacks(block_data(record)["Items"])
                if not placed[record["input"]].matches(contents):
                    issues.append((index, lane + ".initial_stack"))
                    checked.clear()
            if ("tree" in scenario and field == "setup" and kind == "rcon"
                    and record["output"] != setup_reply(step["rcon"])):
                issues.append((index, lane + ".tree_setup"))
                checked.clear()
            if "tree" in scenario and field == "plant" and tick == 0 and record["output"] != "Test passed":
                issues.append((index, lane + ".missing_plant"))
                checked.clear()
            if ("tree" in scenario and step.get("rcon") == "save-off"
                    and record["output"] != "Automatic saving is now disabled"):
                issues.append((index, lane + ".save_off"))
            if field == "finish" and step.get("rcon") == RELEASE_ARENA and record["output"] != RELEASE_REPLY:
                issues.append((index, lane + ".arena_release"))
            if "save" in step:
                if record["output"] != "Saving the game (this may take a moment!)Saved the game":
                    issues.append((index, lane + ".save_failed"))
                world = path.parent / "world"
                problem = world_problem(world, {} if vehicle_case else containers)
                if not problem and vehicle_case:
                    problem = vehicles.saved_problem(world, containers)
                if not problem and "tree" in scenario:
                    trees[lane] = tree_box(anvil.read_chunks(path.parent / "world"))
                if not problem and scenario.get("restart"):
                    setup, readings = reloaded(path.parent, scenario, server)
                    problem = vehicles.saved_problem(world, readings) if vehicle_case else world_problem(world, readings)
                    if problem:
                        problem = "reload." + problem
                    else:
                        decode = vehicles.reading if vehicle_case else lambda key, row: block_data(row)
                        reloads[lane] = setup, {key: decode(key, row) for key, row in readings.items()}
                        if plan[index - 1].get("rcon") == RELEASE_ARENA:
                            for key, row in containers.items():
                                if decode(key, row) != reloads[lane][1][key]:
                                    issues.append((index, lane + ".reload.block_data." + key))
                if problem:
                    issues.append((index, lane + "." + problem))
            if field == "clock":
                current = game_time(record.get("output"))
                if current is not None and tick == 0 and base is None:
                    base = current
                if current is None or base is None or current - base != tick:
                    issues.append((index, lane + ".clock"))
                    if tick == 0:
                        checked.clear()
                else:
                    verified_tick = tick
            if joined and evidence_version >= 4:
                end = game_time(record.get("end_game_time"))
                timed = field == "clock" or i in observations or ("tree" in scenario and field in ("action", "finish"))
                expected_tick = max(0, tick - 1) if field == "action" else tick
                if end is None or ((timed or evidence_version >= 5) and planned_base is not None
                                   and end - planned_base != expected_tick):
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
                    if i in observations:
                        checked.discard(i)
                    else:
                        checked.difference_update(range(i, len(scenario["steps"])))
                if field in ("setup", "arena") and "not loaded" in output.lower():
                    issues.append((index, "unloaded_arena"))
                    checked.clear()
            if field in CONTROL_REPLIES and record["output"] != CONTROL_REPLIES[field]:
                issues.append((index, lane + ".control_reply"))
                checked.difference_update(range(i, len(scenario["steps"])))
    if placed and any(i not in checked and step["note"][0] == 0 and step.get("rcon") in placed
                      for i, step in enumerate(scenario["steps"]) if i in observations):
        checked.clear()
    transfer = transfer_steps(scenario, observations)
    if transfer:
        failures = []
        for lane, records in lane_records.items():
            failed = transfer_failure(transfer, records, offset, checked)
            if failed is not None:
                failures.append((offset + failed, lane + ".portal_transfer"))
        if failures:
            issues.extend(failures)
            checked.clear()
    absent = {step["note"][1] for i, step in enumerate(scenario["steps"])
              if i in observations and i not in checked and step["note"][0] == 0
              and TAGGED_ENTITY.fullmatch(step.get("rcon", ""))}
    checked.difference_update(i for i in observations if scenario["steps"][i]["note"][1] in absent)
    for field in scenario.get("require_change", []):
        indices = sorted(i for i in observations if scenario["steps"][i]["note"][1] == field)
        verified = [offset + i for i in indices
                    if i in checked and scenario["steps"][i]["note"][0] >= scenario.get("change_from", 0)]
        for lane, records in lane_records.items():
            if not has_change(records, verified, test_instance=test_plan is not None):
                checked.difference_update(indices)
                issues.append((offset + max(indices), lane + ".no_change"))
    if "tree" in scenario and issues:
        checked.clear()
    elif "tree" in scenario:
        if len(trees) != 2:
            issues.append((len(plan) - 1, "tree.missing_box"))
        else:
            tree_summary = compare_trees(trees["java-ref"], trees[candidate])
            if "position" in tree_summary:
                issues.append((len(plan) - 1, f"tree.block{tuple(tree_summary['position'])}"))
            check_tree(trees["java-ref"], scenario["tree"])
    if scenario.get("restart") and (len(reloads) != 2 or reloads["java-ref"] != reloads[candidate]):
        issues.append((len(plan) - 1, "reload.mismatch"))
    if any(0 <= index < offset for index, _ in issues):
        checked.clear()
    if scenario["name"] == "gameplay--saddle-pig-delayed" and not verify_agent:
        for index, reference in seeds.get("java-ref", {}).items():
            if reference != seeds.get(candidate, {}).get(index):
                issues.append((index, ".sound.seed"))
    for index, reference in sound.get("java-ref", {}).items():
        received = sound.get(candidate, {}).get(index, [])
        if not reference or not received:
            issues.append((index, ".sound.missing"))
        elif len(reference) != 1 or len(received) != 1:
            issues.append((index, ".sound.count"))
        elif reference != received or reference[0] != command_pitch(lane_records["java-ref"][index]["input"]):
            issues.append((index, ".sound.pitch"))
        elif not verify_agent and seeds["java-ref"][index] != seeds[candidate][index]:
            issues.append((index, ".sound.seed"))
    unsupported = False
    mismatches = set()
    if (not issues and not diffs and not exit_code and (folder / "scenario.json").is_file()
            and any("join" in step or "save" in step for step in scenario["steps"])):
        replay = compare_runs.compare_scenario(str(folder), candidate, self_test=self_test)
        if replay["unstable"] or replay["negative_control"]:
            raise ValueError("Invalid differential replay")
        diffs = replay["diffs"]
    for diff in [*diffs, *unreported_outputs(scenario["name"], lane_records, candidate, diffs)]:
        match = re.match(r"step (\d+)", str(diff.get("step", diff["key"])))
        index = int(match[1]) if match else -1
        if diff["kind"] == "world" or (diff["kind"] == "run" and diff["key"] in ("java-ref/world", candidate + "/world")):
            index = next((n for n, step in enumerate(plan) if "save" in step), -1)
        if diff["kind"] == "observation":
            mismatches.add(index - offset)
        suffix = nbt_field(diff, candidate)
        if diff["kind"] == "packet":
            suffix = "." + diff["key"] + "." + diff["field"]
        elif diff["kind"] == "order":
            suffix = ".order." + (diff.get("field") or diff["key"])
        issues.append((index, suffix or diff.get("field") or diff["kind"]))
        if (not self_test and diff["kind"] == "observation"
                and COMMAND_ERROR.search(str(diff.get(candidate)))
                and not COMMAND_ERROR.search(str(diff.get("java")))):
            unsupported = True
    counts = {"observations_planned": len(observations), "observations_compared": len(checked),
              "observations_equal": len(checked - mismatches)}
    if tree_summary is not None:
        counts["tree_blocks"] = tree_summary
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
