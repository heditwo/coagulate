import unittest
from unittest.mock import patch

from harness.diff import plan
from .update_reads import check_update_lane


def sample(variant):
    details = {"state": "minecraft:sand", "client": True, "ticks": [0, 1, 4, 20]}
    row = {"variant": variant, "pos": [8, 65, 8], "details": details}
    steps = []

    def add(command, reply, kind="rcon"):
        phase = "prelude" if len(steps) < len(plan.PRELUDE) else "steps"
        steps.append(dict(step=len(steps), phase=phase, kind=kind, input=command, output=reply))

    def clock(tick):
        add("time query gametime", f"The game time is {tick + plan.FREEZE_TIME} tick(s)")

    def advance(n):
        add(f"tick step {n}", f"Stepping {n} tick(s)")
        add(n + 4, None, "wait_ticks")

    def read(tick):
        clock(tick)
        if tick == 0:
            add("tp Probe 12.5 68 8.5", "Teleported Probe to 12.500000, 68.000000, 8.500000")
        add(["Probe", 8, 65, 8], "minecraft:sand" if tick == 0 else "minecraft:air", "client_block")
        steps[-1]["end_game_time"] = f"The game time is {tick + plan.FREEZE_TIME} tick(s)"
        clock(tick)

    clock(0)
    for command in plan.PRELUDE[1:]:
        _, key, value = command.split()
        add(command, f"Game rule {key} is now set to {value}")
    add("forceload add 8 8", "Marked chunk [0, 0] in minecraft:overworld to be force loaded")
    add(plan.CLEAR_WEATHER, plan.CLEAR_REPLY)
    add(plan.FREEZE_TIME, plan.frozen_reply(plan.FREEZE_TIME), "freeze_at")
    add("Probe", {"spawned": True, "whitelist": "Added Probe to the whitelist"}, "join")
    add("gamemode creative Probe", "Set Probe's game mode to Creative Mode")
    clock(0)
    add("setblock 8 64 8 minecraft:stone", "Changed the block at 8, 64, 8")
    if variant == "water":
        add("setblock 9 64 8 minecraft:stone", "Changed the block at 9, 64, 8")
    add("setblock 8 65 8 minecraft:sand strict", "Changed the block at 8, 65, 8")
    add("execute if block 8 65 8 minecraft:sand", "Test passed")
    add("setblock 12 67 8 minecraft:barrier", "Changed the block at 12, 67, 8")
    read(0)
    if variant == "update":
        add("setblock 9 65 8 minecraft:redstone_block", "Changed the block at 9, 65, 8")
    elif variant == "water":
        add("setblock 9 65 8 minecraft:water", "Changed the block at 9, 65, 8")
        add("execute if block 9 65 8 minecraft:water[level=0]", "Test passed")
    elif variant == "random_tick":
        add("gamerule random_tick_speed 3", "Game rule random_tick_speed is now set to 3")
    else:
        add("setblock 8 64 8 minecraft:air", "Changed the block at 8, 64, 8")
    advance(1)
    read(1)
    if variant == "update":
        advance(2)
        add("setblock 9 65 8 minecraft:air", "Changed the block at 9, 65, 8")
        advance(1)
    else:
        advance(3)
    read(4)
    advance(16)
    read(20)
    add("Probe", "left", "leave")
    add(True, "Saving the game (this may take a moment!)Saved the game", "save")
    return [row], dict(server="java-ref", scenario=variant, steps=steps,
                       bots={"Probe": dict(errors=[], disconnect_reason=None)})


class UpdateReads(unittest.TestCase):
    @patch("harness.suite.update_reads.block_states", return_value={"minecraft:sand", "minecraft:air"})
    @patch("harness.suite.update_reads.verify_client_blocks")
    def test_frozen_states_require_exact_setup_actions_and_clocks(self, verify, states):
        for variant in ("update", "gravity", "water", "random_tick"):
            rows, result = sample(variant)
            steps = result["steps"]
            check_update_lane(rows, "java-ref", result, "trace")
            verify.assert_called_once_with("trace", "java-ref", steps, "Probe", 8)
            verify.reset_mock()
            with self.assertRaises(ValueError):
                check_update_lane(rows, "java-ref", result | {"errors": ["timeout"]}, "trace")
            baseline = [s for s in steps if s["input"] == "time query gametime"][1]
            for value in ("050", "５０", "9223372036854775808"):
                with patch.dict(baseline, output=f"The game time is {value} tick(s)"), self.assertRaises(ValueError):
                    check_update_lane(rows, "java-ref", result, "trace")
            for i, record in enumerate(steps):
                with self.subTest(variant=variant, step=i), patch.dict(record, output="wrong"), self.assertRaises(ValueError):
                    check_update_lane(rows, "java-ref", result, "trace")
            first, second, _, _ = [s["step"] for s in steps if s["kind"] == "client_block"]
            for i, change in ((0, {"step": False}), (first, {"output": "minecraft:air"}),
                              (first + 2, {"input": "setblock 8 64 8 stone"}),
                              (second, {"end_game_time": steps[first]["end_game_time"]}),
                              (-4, {"input": ["Probe", 8, 65, 9]}), (-2, {"error": "disconnect"})):
                with patch.dict(steps[i], change), self.assertRaises(ValueError):
                    check_update_lane(rows, "java-ref", result, "trace")
            with patch.dict(rows[0]["details"], client=1), self.assertRaises(ValueError):
                check_update_lane(rows, "java-ref", result, "trace")
            verify.assert_not_called()

    def test_water_source_and_random_tick_range_are_required(self):
        rows, result = sample("water")
        source = next(s for s in result["steps"] if "water[level=0]" in str(s["input"]))
        with patch.dict(source, input=source["input"].replace("level=0", "level=1")), self.assertRaises(ValueError):
            check_update_lane(rows, "java-ref", result, "trace")
        rows, result = sample("random_tick")
        with self.assertRaisesRegex(ValueError, "one target"):
            check_update_lane(rows * 2, "java-ref", result, "trace")
        tp = next(s for s in result["steps"] if str(s["input"]).startswith("tp "))
        with patch.dict(tp, input="tp Probe 500.5 68 8.5"), self.assertRaises(ValueError):
            check_update_lane(rows, "java-ref", result, "trace")
