"""Flat setup replies for parity runner tests."""

from harness.diff import plan


def flat_steps(scenario):
    records = plan.expected(scenario)
    for record in records:
        record["output"] = record.get("expect")
        if record["kind"] == "freeze_at":
            record["output"] = plan.frozen_reply(record["input"])
        if record["kind"] == "wait_until":
            record["output"] = record["input"][1]
        if record["kind"] == "rcon" and record["input"].startswith("forceload add "):
            x, z = map(int, record["input"].split()[2:])
            record["output"] = f"Marked chunk [{x // 16}, {z // 16}] in minecraft:overworld to be force loaded"
        if record["phase"] == "prelude" and record["input"].startswith("gamerule "):
            _, key, value = record["input"].split()
            record["output"] = f"Game rule {key} is now set to {value}"
    return records


def command_steps(scenario):
    steps = flat_steps(scenario)
    clock = f"The game time is {plan.FREEZE_TIME} tick(s)"
    joined = False
    for step in steps:
        if step["input"] == "time query gametime":
            step["output"] = "The game time is 50 tick(s)" if step["phase"] == "prelude" else clock
        if step["kind"] == "join":
            joined = True
            step["output"] = {"spawned": True, "whitelist": "Added Probe to the whitelist"}
        if joined:
            step["end_game_time"] = clock
    return steps


def placement_steps(scenario):
    steps = flat_steps(scenario)
    for step in steps:
        command = step["input"]
        if step["kind"] != "rcon":
            continue
        if command == "time query gametime":
            step["output"] = f"The game time is {plan.FREEZE_TIME} tick(s)"
        elif command.startswith("setblock "):
            step["output"] = "Changed the block at " + ", ".join(command.split()[1:4])
        elif command.startswith("execute if block "):
            step["output"] = "Test passed"
    return steps
