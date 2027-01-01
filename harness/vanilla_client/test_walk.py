"""Walking course checks with fixed RCON replies and recorded input."""

from types import SimpleNamespace
import unittest
from unittest.mock import patch

from harness.vanilla_client import session, summary, walk


class WalkTest(unittest.TestCase):
    def test_course(self):
        commands = list(walk.course())
        self.assertIn("fill 6 238 31 10 238 100 minecraft:stone", commands)
        for x in (7, 9):
            self.assertIn(f"fill {x} 239 31 {x} 245 87 minecraft:stone", commands)
            self.assertIn(f"setblock {x} 239 49 minecraft:oak_fence", commands)
        for z, y in enumerate((239, 240, 241, 241, 240, 239), 34):
            facing = "south" if z < 37 else "north"
            self.assertIn(f"setblock 8 {y} {z} minecraft:oak_stairs[facing={facing},half=bottom]", commands)
        self.assertIn("fill 8 239 46 8 239 48 minecraft:stone_slab[type=bottom]", commands)
        self.assertIn("setblock 8 239 49 minecraft:oak_fence_gate[facing=south,open=false]", commands)
        for y, half in ((239, "lower"), (240, "upper")):
            self.assertIn(f"setblock 8 {y} 54 minecraft:oak_door[half={half},facing=south,hinge=left,open=false] strict",
                          commands)
        for z, layers in enumerate((1, 4, 7), 60):
            self.assertIn(f"setblock 8 239 {z} minecraft:snow[layers={layers}]", commands)
        self.assertIn("fill 8 238 65 8 238 67 minecraft:farmland", commands)
        self.assertIn("fill 8 238 71 8 238 73 minecraft:soul_sand", commands)
        self.assertIn("fill 8 239 79 8 241 84 minecraft:stone", commands)
        self.assertIn("fill 8 239 78 8 241 78 minecraft:ladder[facing=north]", commands)
        self.assertTrue(commands[-1].startswith("summon minecraft:oak_boat 8.5 239 89.5 "))

    def run_lane(self, label, stuck=False):
        args = SimpleNamespace(username="smoke", settle=8, out=".", label=label, server=label, session="walk",
                               discovery_url="")
        client = session.Session(args)
        events = []
        positions = iter([(239, 32.5), (239, 41.7), (239.5, 49.075), (239, 53.7), (239, 57.7),
                          (239, 63.7), (239, 68.7), (239, 75.7), (242, 82.7), (239, 86.7),
                          (239.2, 89.5), (239.2, 93.5), (239, 94.5)])

        def reply(command):
            events.append(("rcon", command))
            if command.endswith(" Pos"):
                y, z = next(positions)
                if stuck:
                    y, z = 239, 32.5
                return f"smoke has the following entity data: [8.5d, {y}d, {z}d]"
            if command.endswith(" Rotation"):
                return "smoke has the following entity data: [0f, 30f]"
            if command.startswith("execute if data"):
                return "Test passed. Count: 1"
            return {"execute": "Test passed", "fill": "Successfully filled 3 block(s)", "forceload": "Marked chunks",
                    "setblock": "Changed the block at 8", "summon": "Summoned new Oak Boat", "tp": "Teleported smoke"}[
                        command.split()[0]]

        client.rcon_command = reply
        client.xdo = lambda *args: events.append(args)
        with patch.object(walk.time, "sleep", lambda seconds: events.append(("wait", seconds))), patch("builtins.print"):
            walk.walk(client)
        steps = client.report["steps"]
        self.assertEqual([s["step"] for s in steps], summary.WALK_STEPS[len(summary.START):-1])
        self.assertTrue(all("position" in s for s in steps))
        self.assertEqual([s["ok"] for s in steps], [True] + [not stuck] * (len(steps) - 1))
        return events

    def test_inputs_and_waits_are_identical_even_when_stuck(self):
        events = self.run_lane("java-ref")
        self.assertEqual(events, self.run_lane("java-ref-2"))
        self.assertEqual(events, self.run_lane("coagulate", stuck=True))
        self.assertIn(("rcon", "tp smoke 8.5 239 32.5 0 30"), events)
        self.assertEqual(events.count(("click", "3")), 2)
        self.assertEqual(events.count(("keydown", "space")), 2)
        self.assertEqual(events.count(("keyup", "space")), 2)
        self.assertEqual(events.count(("keydown", "w")), 10)
        self.assertEqual(events.count(("keyup", "w")), 10)
        boat = max(i for i, event in enumerate(events) if event == ("keydown", "w"))
        self.assertEqual(events[boat + 1:boat + 3], [("wait", 2), ("keyup", "w")])
        self.assertIn(("keydown", "Shift_L"), events[boat:])
        self.assertIn(("keyup", "Shift_L"), events[boat:])
