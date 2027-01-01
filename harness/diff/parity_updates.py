"""Observe client block states at fixed ticks after a world change."""

from harness.diff import plan
from harness.joinkit.decoders import blocks_report
from harness.suite.block_pads import compact_batch
from harness.suite.parity_map import TIMED_BLOCK_VARIANTS
from harness.suite.records import same_input

TICKS = (0, 1, 4, 20)
VARIANTS = TIMED_BLOCK_VARIANTS
# The pad column and its water neighbour are unsafe for a barrier. Four blocks to the side
# stays in the pad chunk (pads have local x 8) and clear of every pad in a batch.
TELEPORT_OFFSET = 4


def scenario(probes, *, compact=False):
    variant = probes[0]["variant"]
    if compact and not same_input(probes, compact_batch(probes)):
        raise ValueError("wrong compact block positions")
    if not compact and variant == "random_tick" and len(probes) != 1:
        raise ValueError("random_tick requires one pad within player range")
    steps = []
    owners = {}
    chunks = set()
    for probe in probes:
        x, y, z = probe["pos"]
        details = probe["details"]
        if (variant not in VARIANTS or probe["variant"] != variant or probe["registry"] != "block"
                or type(details.get("state_id")) is not int or not isinstance(details.get("state"), str)
                or probe["id"] != f"block/{details['state_id']}/{variant}"
                or details["state"].split("[")[0] != probe["entry"]
                or details["ticks"] != list(TICKS) or details.get("seed") != 123456789
                or details.get("client") is not True or details.get("restart")
                or (x % 16, y, z % 16) != (8, 65, 8) or (x, z) in chunks):
            raise ValueError(f"invalid {variant} probe: {probe['id']}")
        chunks.add((x, z))
        steps.append({"rcon": f"forceload add {x} {z}"})

    def emit(probe, **step):
        owners[len(plan.PRELUDE) + len(steps)] = probe["id"]
        steps.append(step)

    def set_block(probe, x, y, z, state):
        emit(probe, rcon=f"setblock {x} {y} {z} minecraft:{state}", expect=f"Changed the block at {x}, {y}, {z}")

    steps.extend([*plan.freeze_steps(),
                  {"join": "Probe"}, {"rcon": "gamemode creative Probe"}, {"rcon": "time query gametime"}])
    for probe in probes:
        x, y, z = probe["pos"]
        state = probe["details"]["state"]
        set_block(probe, x, y - 1, z, "stone")
        if variant == "water":
            set_block(probe, x + 1, y - 1, z, "stone")
        emit(probe, rcon=f"setblock {x} {y} {z} {state} strict")
        emit(probe, rcon=f"execute if block {x} {y} {z} {state}", expect="Test passed")
        set_block(probe, x + TELEPORT_OFFSET, y + 2, z, "barrier")

    def advance(delta):
        steps.extend([{"rcon": f"tick step {delta}", "expect": f"Stepping {delta} tick(s)"},
                      {"wait_ticks": delta + 4}])

    position = None
    previous = 0
    for tick in TICKS:
        if tick == 1:
            for probe in probes:
                x, y, z = probe["pos"]
                if variant == "gravity":
                    set_block(probe, x, y - 1, z, "air")
                elif variant == "update":
                    set_block(probe, x + 1, y, z, "redstone_block")
                elif variant == "water":
                    set_block(probe, x + 1, y, z, "water")
                    # Compared between lanes, not required: a neighbour can change the new water (#6044).
                    emit(probe, rcon=f"execute if block {x + 1} {y} {z} minecraft:water[level=0]")
                elif variant == "random_tick":
                    steps.append({"rcon": "gamerule random_tick_speed 3", "expect": "Game rule random_tick_speed is now set to 3"})
                    break
        if tick == 4 and variant == "update":
            advance(2)
            previous += 2
            for probe in probes:
                x, y, z = probe["pos"]
                set_block(probe, x + 1, y, z, "air")
        if tick:
            advance(tick - previous)
        steps.append({"rcon": "time query gametime"})
        for probe in probes:
            x, y, z = probe["pos"]
            if position is None or (not compact and max(abs(x - position[0]), abs(z - position[1])) > 32):
                emit(probe, rcon=f"tp Probe {x + 0.5 + TELEPORT_OFFSET} {y + 3} {z + 0.5}", settle=2)
                position = (x, z)
            emit(probe, client_block=["Probe", x, y, z])
        steps.append({"rcon": "time query gametime"})
        previous = tick
    steps.extend([{"leave": "Probe"}, {"save": True, "expect": "Saving the game (this may take a moment!)Saved the game"}])
    if compact:
        for step in steps:
            if "rcon" in step and step["rcon"].startswith("setblock "):
                step.setdefault("settle", plan.BROADCAST_SETTLE)
            elif "rcon" in step or "client_block" in step:
                step.setdefault("settle", 0)
    return {"name": variant, "profile": "flat-online", "steps": steps}, owners


def observations(scenario, owners, result):
    if result.get("error") or result.get("errors") or plan.check(scenario, result["steps"]):
        raise ValueError("failed or incomplete block lane")
    plan.require_flat_prelude(scenario, result["steps"])
    plan.require_probe_setup(result["steps"])
    states = set(blocks_report()["names"].values())
    clocks = iter([0] + [t for tick in TICKS for t in (tick, tick)])
    base = None
    reads = {}
    targets = {}
    for index, step in enumerate(result["steps"]):
        output = step.get("output")
        if step.get("error") or step.get("errors") or ("expect" in step and output != step["expect"]):
            raise ValueError(f"failed block step {index}")
        if step["phase"] == "prelude":
            continue
        if step["kind"] == "rcon":
            command = step["input"]
            if command.startswith("tp Probe "):
                coords = ", ".join(f"{float(v):.6f}" for v in command.split()[2:])
                if output != f"Teleported Probe to {coords}":
                    raise ValueError(f"failed teleport at step {index}")
            elif command == "time query gametime":
                tick = next(clocks)
                clock = plan.game_time(output)
                if clock is None:
                    raise ValueError(f"unreadable clock at step {index}")
                if base is None:
                    base = clock
                if clock != base + tick:
                    raise ValueError(f"wrong clock at step {index}, expected tick {tick}")
            elif command.startswith("setblock ") and command.endswith(" minecraft:barrier"):
                _, x, y, z, _ = command.split()
                if output != f"Changed the block at {x}, {y}, {z}":
                    raise ValueError(f"failed barrier at step {index}")
            elif command.startswith("execute if block ") and owners[index] not in targets:
                targets[owners[index]] = command.split()[-1]
        elif step["kind"] == "client_block":
            key = owners[index]
            if step.get("end_game_time") != f"The game time is {base + tick} tick(s)":
                raise ValueError(f"wrong client clock at step {index}")
            if tick == 0 and output != targets[key]:
                raise ValueError(f"client did not see initial block for {key}")
            if isinstance(output, str) and output in states:
                reads[key, "live", tick] = output
    plan.require_frozen_barriers(result["steps"], base)
    return reads
