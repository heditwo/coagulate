"""The step plan of a scenario: the prelude and the scenario steps, as the runner runs them and as the
comparison expects them in every lane's result. Standard library only."""

# Makes both worlds deterministic before any chunk is generated: no animals at chunk generation, spawn
# exactly at the spawn point, no weather, no random ticks. The first command sets the game time base.
import json
import os
import re
from threading import TIMEOUT_MAX

_GAME_TIME = re.compile(r"The game time is (0|-?[1-9][0-9]{0,18}) tick\(s\)")
PRELUDE = [
    "time query gametime",
    "gamerule spawn_mobs false",
    "gamerule respawn_radius 0",
    "gamerule advance_weather false",
    "gamerule random_tick_speed 0",
]
# Far above the first game time of a loaded lab (784 seen with a cycle and the smoke set at once); sprinted.
FREEZE_TIME = 1200
CLEAR_WEATHER = "weather clear 1000000"
# A block change made between ticks reaches the players at the next tick's chunk broadcast; the step
# must last past it, or the packets fall into whichever later step is running at that tick.
BROADCAST_SETTLE = 0.11
CLEAR_REPLY = "Set the weather to clear"
OPTIONS = ("expect", "settle", "note", "phase")

# The runner and trace reader must use the same step identifiers for chat markers and ping replies.
BARRIER_PING = 0x7A100000


def freeze_steps():
    return [{"rcon": CLEAR_WEATHER, "expect": CLEAR_REPLY}, {"freeze_at": FREEZE_TIME}]


def freeze_suite_case(case):
    # Both actions must stay outside the suite's observation indices.
    if case["steps"][:1] != [{"rcon": "tick freeze", "note": [0, "freeze"]}]:
        raise ValueError("expected the initial suite freeze")
    case["steps"][:1] = [dict(step, note=[0, "freeze"]) for step in freeze_steps()]


def frozen_reply(target):
    return f"The game is frozen at game time {target}"


def game_time(output) -> int | None:
    """Read the canonical signed Java long printed by TimeCommand."""
    match = _GAME_TIME.fullmatch(output) if isinstance(output, str) else None
    if not match:
        return None
    value = int(match[1])
    return value if -(1 << 63) <= value < 1 << 63 else None


def valid_prelude_reply(command, output):
    """Check one default flat-world setup reply before comparing lanes."""
    if command not in PRELUDE or not isinstance(output, str):
        return False
    if command == "time query gametime":
        return game_time(output) is not None
    _, key, value = command.split()
    return output == f"Game rule {key} is now set to {value}"


def require_flat_prelude(scenario, records, *, reload=False):
    expected = [] if reload else PRELUDE
    if scenario.get("prelude", PRELUDE) != expected:
        raise ValueError("incomplete flat prelude")
    for index, command in enumerate(expected):
        if index >= len(records) or not valid_prelude_reply(command, records[index].get("output")):
            raise ValueError(f"invalid flat prelude reply at step {index}")


def require_probe_setup(records):
    for step in records:
        kind, command, output = step["kind"], step["input"], step.get("output")
        if kind == "join":
            valid = (isinstance(output, dict) and output.get("spawned") is True
                     and output.get("whitelist") == "Added Probe to the whitelist")
        elif kind == "leave":
            valid = output == "left"
        elif kind == "freeze_at":
            valid = command == FREEZE_TIME and output == frozen_reply(command)
        elif kind == "rcon" and command == CLEAR_WEATHER:
            valid = output == CLEAR_REPLY
        elif kind == "wait_ticks":
            valid = "output" in step and output is None
        elif kind == "rcon" and command.startswith("forceload add "):
            x, z = (int(value) >> 4 for value in command.split()[2:])
            valid = output == f"Marked chunk [{x}, {z}] in minecraft:overworld to be force loaded"
        else:
            continue
        if not valid:
            raise ValueError(f"invalid Probe setup reply at step {step['step']}")


def require_frozen_barriers(records, origin):
    joined = next(i for i, step in enumerate(records) if step["kind"] == "join")
    if any(step["kind"] == "freeze_at" for step in records) and origin != FREEZE_TIME:
        raise ValueError("wrong frozen clock origin")
    target = origin
    for step in records[joined:]:
        earliest = target
        if step["kind"] == "rcon" and step["input"].startswith("tick step "):
            target += int(step["input"].split()[-1])
        clock = game_time(step.get("end_game_time"))
        if clock is None or not earliest <= clock <= target:
            raise ValueError(f"barrier outside frozen window at step {step['step']}")


def runs_folder() -> str:
    """Where lab runs write their results. It is under scratch/, which x570-run does not sync: a cache
    sync from another machine during a run would replace trace files that the proxy still writes."""
    cache = os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate"))
    return os.environ.get("COAGULATE_RUNS", os.path.join(cache, "scratch", "harness", "runs"))


def view_distance(scenario: dict) -> int:
    distance = scenario.get("view_distance", 4)
    if type(distance) is not int or not 2 <= distance <= 32:
        raise ValueError("view_distance must be an integer from 2 to 32")
    return distance


def validate_scenario(scenario: dict) -> None:
    if not isinstance(scenario, dict) or not isinstance(scenario.get("steps"), list):
        raise ValueError("expected a scenario with a list of steps")
    view_distance(scenario)
    prelude = scenario.get("prelude", PRELUDE)
    if not isinstance(prelude, list) or not all(isinstance(command, str) for command in prelude):
        raise ValueError("expected a list of prelude commands")
    for index, step in enumerate(scenario["steps"]):
        if not isinstance(step, dict) or len(step.keys() - OPTIONS) != 1:
            raise ValueError(f"step {index}: expected one action")
        if "phase" in step:
            raise ValueError(f"step {index}: phase is reserved for the harness")
        if "freeze_at" in step and (type(step["freeze_at"]) is not int or not 1 <= step["freeze_at"] <= 1_000_000):
            raise ValueError(f"step {index}: freeze_at must be an integer from 1 to 1000000")
        if "wait_until" in step:
            value = step["wait_until"]
            if (not isinstance(value, list) or len(value) != 3 or not all(isinstance(v, str) for v in value[:2])
                    or type(value[2]) not in (int, float) or not 0 < value[2] <= TIMEOUT_MAX):
                raise ValueError(f"step {index}: wait_until must be [command, reply, seconds]")
        settle = step.get("settle", 0)
        if type(settle) not in (int, float) or not 0 <= settle <= TIMEOUT_MAX:
            raise ValueError(f"step {index}: invalid settle time")


def steps(scenario: dict) -> list:
    """The steps in run order: the prelude (scenario "prelude" or PRELUDE), then the scenario steps."""
    prelude = scenario.get("prelude", PRELUDE)
    return [{"rcon": command, "phase": "prelude"} for command in prelude] + list(scenario.get("steps", []))


def expected(scenario: dict) -> list:
    """What each result record must say about its step: step number, phase, kind, input and expect."""
    out = []
    for index, step in enumerate(steps(scenario)):
        kind = next(k for k in step if k not in OPTIONS)
        record = {"step": index, "phase": step.get("phase", "steps"), "kind": kind, "input": step[kind]}
        if "expect" in step:
            record["expect"] = step["expect"]
        out.append(record)
    return out


def check(scenario: dict, records: list) -> list:
    """Problems of one lane's step records against the plan: a step that is not the planned one, a
    missing step (the run stopped) or a step that the plan does not have."""
    if not isinstance(records, list):
        return ["expected a list of step records"]
    plan = expected(scenario)
    problems = []
    for index, wanted in enumerate(plan):
        if index >= len(records):
            problems.append(f"{len(plan) - index} planned step(s) did not run (from step {index})")
            break
        if not isinstance(records[index], dict):
            problems.append(f"step {index}: expected a step record")
            continue
        got = {k: records[index][k] for k in wanted if k in records[index]}
        if "expect" not in wanted and "expect" in records[index]:
            got["expect"] = records[index]["expect"]
        # Python equality would accept true for step 1 and 1 for a save flag.
        if json.dumps(got, sort_keys=True) != json.dumps(wanted, sort_keys=True):
            problems.append(f"step {index}: planned {wanted}, ran {got}")
    if len(records) > len(plan):
        problems.append(f"{len(records) - len(plan)} step(s) that the plan does not have (from step {len(plan)})")
    return problems
