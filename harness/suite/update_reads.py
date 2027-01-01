"""Verify timed block probes with frozen client reads."""

from harness.diff import plan
from .block_pads import compact_batch
from .client_blocks import verify_client_blocks
from .parity_map import TIMED_BLOCK_VARIANTS
from .records import same_input
from .results import block_states

TELEPORT_OFFSET = 4


def check_update_lane(rows, lane, result, trace, *, compact=False):
    variant = rows[0]["variant"]
    if compact and not same_input(rows, compact_batch(rows)):
        raise ValueError("Wrong compact block positions")
    if not compact and variant == "random_tick" and len(rows) != 1:
        raise ValueError("A random_tick batch requires one target")
    if (variant not in TIMED_BLOCK_VARIANTS or result.get("scenario") != variant
            or result.get("server") != lane or result.get("error") or result.get("errors")
            or set(result["bots"]) != {"Probe"}):
        raise ValueError(f"Invalid block lane: {lane}")
    bot = result["bots"]["Probe"]
    if bot["errors"] != [] or bot["disconnect_reason"] is not None:
        raise ValueError(f"{lane}: failed client")
    steps = result["steps"]
    index = 0
    clock = "time query gametime"

    def take(command, reply, kind="rcon"):
        nonlocal index
        phase = "prelude" if index < len(plan.PRELUDE) else "steps"
        expected = dict(step=index, phase=phase, kind=kind, input=command)
        record = steps[index] if index < len(steps) else None
        if (not isinstance(record, dict) or record.get("error") or record.get("errors")
                or not same_input({k: record.get(k) for k in expected}, expected) or "output" not in record):
            raise ValueError(f"{lane} step {index}: expected {command}")
        value = record["output"]
        valid = reply(value) if callable(reply) else same_input(value, reply)
        if not valid or ("expect" in record and not same_input(record["expect"], value)):
            raise ValueError(f"{lane} step {index}: invalid reply to {command}")
        index += 1
        return value

    def read_time():
        value = take(clock, lambda s: plan.game_time(s) is not None)
        return plan.game_time(value)

    def place(x, y, z, state, *, strict=False):
        suffix = " strict" if strict else ""
        reply = "Could not set the block" if strict and state == "minecraft:air" else f"Changed the block at {x}, {y}, {z}"
        take(f"setblock {x} {y} {z} {state}{suffix}", reply)

    def advance(delta):
        take(f"tick step {delta}", f"Stepping {delta} tick(s)")
        take(delta + 4, None, "wait_ticks")

    read_time()
    for command in plan.PRELUDE[1:]:
        _, key, value = command.split()
        take(command, f"Game rule {key} is now set to {value}")
    for row in rows:
        details = row["details"]
        if (row["variant"] != variant or details["client"] is not True
                or not same_input(details["ticks"], [0, 1, 4, 20])):
            raise ValueError("Wrong client or tick plan")
        x, _, z = row["pos"]
        take(f"forceload add {x} {z}", f"Marked chunk [{x // 16}, {z // 16}] in minecraft:overworld to be force loaded")
    take(plan.CLEAR_WEATHER, plan.CLEAR_REPLY)
    take(plan.FREEZE_TIME, plan.frozen_reply(plan.FREEZE_TIME), "freeze_at")
    joined = index
    take("Probe", lambda s: isinstance(s, dict) and s.get("spawned") is True
         and s.get("whitelist") == "Added Probe to the whitelist", "join")
    take("gamemode creative Probe", "Set Probe's game mode to Creative Mode")
    base = read_time()
    if base != plan.FREEZE_TIME:
        raise ValueError(f"{lane}: wrong frozen game time")
    for row in rows:
        x, y, z = row["pos"]
        state = row["details"]["state"]
        place(x, y - 1, z, "minecraft:stone")
        if variant == "water":
            place(x + 1, y - 1, z, "minecraft:stone")
        place(x, y, z, state, strict=True)
        take(f"execute if block {x} {y} {z} {state}", "Test passed")
        place(x + TELEPORT_OFFSET, y + 2, z, "minecraft:barrier")

    position = None
    for tick in (0, 1, 4, 20):
        if tick == 1:
            for row in rows:
                x, y, z = row["pos"]
                if variant == "gravity":
                    place(x, y - 1, z, "minecraft:air")
                elif variant == "water":
                    place(x + 1, y, z, "minecraft:water")
                    take(f"execute if block {x + 1} {y} {z} minecraft:water[level=0]",
                         lambda s: s in ("Test passed", "Test failed"))
                elif variant == "random_tick":
                    take("gamerule random_tick_speed 3", "Game rule random_tick_speed is now set to 3")
                    break
                else:
                    place(x + 1, y, z, "minecraft:redstone_block")
            advance(1)
        elif tick == 4 and variant == "update":
            advance(2)
            for row in rows:
                x, y, z = row["pos"]
                place(x + 1, y, z, "minecraft:air")
            advance(1)
        elif tick:
            advance(3 if tick == 4 else 16)
        if base + tick >= 1 << 63:
            raise ValueError(f"{lane}: clock overflow")
        expected = f"The game time is {base + tick} tick(s)"
        take(clock, expected)
        for row in rows:
            x, y, z = row["pos"]
            if position is None or (not compact and max(abs(x - position[0]), abs(z - position[1])) > 32):
                take(f"tp Probe {x + 0.5 + TELEPORT_OFFSET} {y + 3} {z + 0.5}",
                     f"Teleported Probe to {x + 0.5 + TELEPORT_OFFSET:.6f}, {y + 3:.6f}, {z + 0.5:.6f}")
                position = x, z
            reply = row["details"]["state"] if tick == 0 else block_states().__contains__
            take(["Probe", x, y, z], reply, "client_block")
            if steps[index - 1].get("end_game_time") != expected:
                raise ValueError(f"{lane}: wrong client clock at step {index - 1}")
        take(clock, expected)
    take("Probe", "left", "leave")
    take(True, "Saving the game (this may take a moment!)Saved the game", "save")
    if index != len(steps):
        raise ValueError(f"{lane}: unexpected steps")
    verify_client_blocks(trace, lane, steps, "Probe", joined)
