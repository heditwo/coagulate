"""Flat setup replies for parity runner tests."""

from harness.diff import plan


def flat_steps(scenario):
    records = plan.expected(scenario)
    for record in records:
        record["output"] = record.get("expect")
        if record["kind"] == "rcon" and record["input"].startswith("forceload add "):
            x, z = map(int, record["input"].split()[2:])
            record["output"] = f"Marked chunk [{x // 16}, {z // 16}] in minecraft:overworld to be force loaded"
        if record["phase"] == "prelude" and record["input"].startswith("gamerule "):
            _, key, value = record["input"].split()
            record["output"] = f"Game rule {key} is now set to {value}"
    return records
