#!/usr/bin/env python3
"""Generates seeded survival play-session scenarios (harness/scenarios/survival-<seed>.json).

The same seed always gives the same scenario, so both servers get exactly the same actions. Actions:
small walking steps (one position per client tick), looking around, picking hotbar slots, placing
blocks from the hotbar, digging (start, wait the vanilla dig time, finish), chat, and waits. The
flat profile keeps the terrain known: grass at y=-60, the player stands at y=-59.
Standard library only.

Usage: python3 -m harness.diff.gen_survival SEED [SEED ...] [--actions N]
"""

import argparse
import json
import math
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
SCENARIOS = os.path.join(os.path.dirname(HERE), "scenarios")
GROUND = -60
FEET = -59.0
HOTBAR = ["minecraft:dirt", "minecraft:cobblestone", "minecraft:oak_planks", "minecraft:glass", "minecraft:stone"]
# Ticks to break a block by hand on the ground: ceil(1 / (1 / hardness / 30)) (vanilla's formula for
# blocks that do not need a tool) plus margin, because the server measures from its own tick count.
HARDNESS = {"minecraft:grass_block": 0.6, "minecraft:dirt": 0.5, "minecraft:oak_planks": 2.0,
            "minecraft:glass": 0.3, "minecraft:cobblestone": 2.0, "minecraft:stone": 1.5}
TOOL_DIVISOR = {"minecraft:cobblestone": 100, "minecraft:stone": 100}


def block_data(block: str) -> tuple[float, bool]:
    """(hardness, requires correct tool) from the extracted vanilla data, with the table as fallback."""
    path = os.path.join(os.environ.get("COAGULATE_CACHE", os.path.expanduser("~/.cache/coagulate")),
                        "extract", "26.4.1", "harness.json")
    if os.path.isfile(path):
        with open(path) as handle:
            for state in json.load(handle)["block_states"]:
                if state["block"] == block:
                    return state["hardness"], state["requires_correct_tool"]
    return HARDNESS[block], block in TOOL_DIVISOR


def dig_ticks(block: str) -> int:
    hardness, needs_tool = block_data(block)
    return math.ceil(hardness * (100 if needs_tool else 30)) + 4


def generate(seed: int, actions: int) -> dict:
    rng = random.Random(seed)
    x, z = 0.5, 0.5
    placed: dict = {}
    steps = [
        {"join": "Alice"},
        {"rcon": "gamemode survival Alice"},
    ]
    for slot, item in enumerate(HOTBAR):
        steps.append({"rcon": f"item replace entity Alice hotbar.{slot} with {item} 16"})
    steps.append({"wait_ticks": 5})
    for _ in range(actions):
        kind = rng.choices(["walk", "look", "slot", "place", "dig", "chat", "wait"], [5, 2, 2, 3, 3, 1, 1])[0]
        if kind == "walk":
            angle = rng.uniform(0, 2 * math.pi)
            for _ in range(rng.randint(1, 6)):
                nx, nz = x + 0.25 * math.cos(angle), z + 0.25 * math.sin(angle)
                if abs(nx) > 6 or abs(nz) > 6 or (math.floor(nx), math.floor(nz)) in placed:
                    break
                x, z = round(nx, 4), round(nz, 4)
                steps.append({"move": ["Alice", x, FEET, z], "settle": 0.06})
        elif kind == "look":
            steps.append({"move": ["Alice", x, FEET, z, round(rng.uniform(-180, 180), 2), round(rng.uniform(-60, 60), 2)],
                          "settle": 0.1})
        elif kind == "slot":
            steps.append({"slot": ["Alice", rng.randrange(len(HOTBAR))]})
        elif kind == "place":
            bx, bz = math.floor(x) + rng.choice([-2, -1, 1, 2]), math.floor(z) + rng.choice([-2, -1, 1, 2])
            if (bx, bz) in placed:
                continue
            slot = rng.randrange(len(HOTBAR))
            steps.append({"slot": ["Alice", slot]})
            steps.append({"use_on": ["Alice", bx, GROUND, bz], "settle": 0.2})
            steps.append({"client_block": ["Alice", bx, GROUND + 1, bz]})
            placed[(bx, bz)] = HOTBAR[slot]
        elif kind == "dig":
            if placed and rng.random() < 0.6:
                (bx, bz), block = rng.choice(sorted(placed.items()))
                by = GROUND + 1
            else:
                bx, bz, by, block = math.floor(x) + rng.choice([-2, 2]), math.floor(z) + rng.choice([-2, 2]), GROUND, "minecraft:grass_block"
                if (bx, bz) in placed:
                    continue
            steps.append({"dig": ["Alice", bx, by, bz, 0]})
            steps.append({"punch": "Alice"})
            steps.append({"wait_ticks": dig_ticks(block)})
            steps.append({"dig": ["Alice", bx, by, bz, 3], "settle": 0.3})
            steps.append({"client_block": ["Alice", bx, by, bz]})
            steps.append({"rcon": f"execute if block {bx} {by} {bz} minecraft:air"})
            placed.pop((bx, bz), None)
        elif kind == "chat":
            steps.append({"chat": ["Alice", f"message {rng.randrange(1000)}"]})
        else:
            steps.append({"wait_ticks": rng.randint(2, 20)})
    steps.append({"rcon": "data get entity Alice Inventory"})
    steps.append({"leave": "Alice"})
    return {
        "description": f"Seeded survival play session (seed {seed}, {actions} actions): walking, looking, hotbar, "
                       "placing, digging and chat by one survival player. Made by harness/diff/gen_survival.py.",
        "profile": "flat",
        "generator": {"tool": "gen_survival.py", "seed": seed, "actions": actions},
        "steps": steps,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("seeds", nargs="+", type=int)
    parser.add_argument("--actions", type=int, default=40)
    args = parser.parse_args()
    for seed in args.seeds:
        path = os.path.join(SCENARIOS, f"survival-{seed}.json")
        with open(path, "w") as handle:
            json.dump(generate(seed, args.actions), handle, indent=2)
            handle.write("\n")
        print(path)


if __name__ == "__main__":
    main()
