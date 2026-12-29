"""Run one generated command with an authenticated target in a fresh world."""

from harness.diff import anvil, parity_gametests, parity_map, plan
from harness.diff.compare_runs import normalize_output
from harness.diff.parity_client_entities import login_identity
from harness.diff.parity_player_save import player_data
from harness.joinkit.wire import Tag
from harness.suite import gametest
from harness.suite.results import COMMAND_ERROR, EXECUTION_ERROR
from harness.suite.trace import barrier_failure

ROOTS = frozenset("data execute gamerule list loot playsound scoreboard stopsound tag team time".split())
CREATE = "test create suite:probe 1 1 1"
CLEAR_THESE = "test clearthese"
FLAT_SPAWN = (0, -59, 0)
INSTANCE = (FLAT_SPAWN[0], FLAT_SPAWN[1], FLAT_SPAWN[2] + 3)
QUERY = "data get block %d %d %d" % INSTANCE


def supported(probe):
    if (probe["registry"] != "command" or probe["variant"] not in parity_map.COMMAND_VARIANTS
            or probe["details"]["available"] is not True):
        return False
    if probe["entry"] == "test":
        return probe["details"]["command"] in (*gametest.FAILED_RUNS, CREATE, CLEAR_THESE)
    return probe["entry"] in ROOTS


def scenario(probes):
    if len(probes) != 1 or not supported(probes[0]):
        raise ValueError("expected one supported command")
    parity_map.check_inputs(probes)
    probe, = probes
    command = probe["details"]["command"]
    action = {"rcon": command, "note": "command"}
    if command in gametest.FAILED_RUNS:
        action["expect"] = gametest.NO_SELECTION["test runfailed true"]
    if command == CLEAR_THESE:
        action["expect"] = gametest.start("commands--test-clear")[0][gametest.NEARBY]
    if command == CREATE:
        action["expect"] = gametest.start("commands--test-create-forms")[0][gametest.UNIT_CREATE]
    steps = [{"rcon": "tick freeze", "expect": "The game is frozen"}, {"join": "Probe"},
             {"rcon": "time query gametime"}, action, {"rcon": "time query gametime"}]
    if command == CREATE:
        steps.extend([{"rcon": QUERY}, {"rcon": "execute if block 0 -58 4 minecraft:bedrock", "expect": "Test passed"}])
    steps.extend([{"leave": "Probe", "expect": "left"},
                  {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    case = {"name": "command-" + probe["variant"], "profile": "flat-online", "steps": steps}
    index, = [i for i, step in enumerate(plan.steps(case)) if step.get("note") == "command"]
    return case, {index: (probe, 0, "reply")}


def observations(case, owners, result):
    steps = result["steps"]
    if (result.get("error") or result.get("errors") or result["scenario"] != case["name"]
            or set(result["bots"]) != {"Probe"} or result["bots"]["Probe"]["errors"] != []
            or result["bots"]["Probe"]["disconnect_reason"] is not None or plan.check(case, steps)):
        raise ValueError("invalid command lane")
    plan.require_flat_prelude(case, steps)
    plan.require_probe_setup(steps)
    for step in steps:
        if step.get("error") or step.get("errors") or "expect" in step and step.get("output") != step["expect"]:
            raise ValueError(f"failed command step {step['step']}")
    (index, (probe, tick, _)), = owners.items()
    if steps[index]["input"] == CREATE:
        record = steps[index + 2]
        if not isinstance(record.get("output"), str) or not gametest.successful_instance(
                record, tick, completion=None, created_size=["1"] * 3):
            raise ValueError("invalid created GameTest instance")
    origin = plan.game_time(steps[index - 1].get("output"))
    if origin is None or plan.game_time(steps[index + 1].get("output")) != origin:
        raise ValueError("command outside frozen clock window")
    plan.require_frozen_barriers(steps, origin)
    output = steps[index].get("output")
    if not isinstance(output, str) or output == EXECUTION_ERROR:
        raise ValueError("invalid command reply")
    if result["server"] == "java-ref" and (not output.strip() or COMMAND_ERROR.search(output) or "<--[HERE]" in output):
        raise ValueError("vanilla rejected the generated command")
    if steps[index]["input"] == "time query gametime" and plan.game_time(output) != origin:
        raise ValueError("command clock disagrees with frozen window")
    state = {}
    normalize_output(steps[index - 1], state)
    return {(probe["id"], "live", tick): normalize_output(steps[index], state)}


def verify_lane(folder, result):
    trace = folder / "traces/Probe.jsonl"
    profile, _ = login_identity(trace)
    actions = [{s["kind"]: s["input"]} for s in result["steps"]]
    joined = actions.index({"join": "Probe"})
    if barrier_failure(trace, actions, "Probe", joined, chat=True) is not None:
        raise ValueError("invalid command barriers")
    player_data(folder, profile)
    if {"rcon": CREATE} in actions:
        root = anvil.read_nbt_file(folder / "world/level.dat", typed=True)
        spawn = root.value["Data"].value["spawn"].value
        if (spawn["pos"] != Tag("int_array", list(FLAT_SPAWN))
                or spawn["dimension"] != Tag("string", "minecraft:overworld")):
            raise ValueError("unexpected flat world spawn")
        record = result["steps"][actions.index({"rcon": QUERY})]
        parity_gametests.verify_instance(folder, INSTANCE, record, created=True)
