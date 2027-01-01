"""Load test: a swarm of test clients joins one server in stages and walks; the server's tick times
(RCON 'tick query') and the swarm's own load are sampled. Runs inside the lab (harness/load/run.sh).

The same seed gives every server the same bots, names, joins and walks. Standard library only.
"""

import argparse
import json
import math
import os
import random
import re
import threading
import time

from harness.diff.runner import Rcon
from harness.joinkit.bot import Bot, BotError
from harness.load.report import positive_seconds, stage_counts, validate

TICK_QUERY = re.compile(r"Average time per tick: ([0-9.]+)ms.*P50: ([0-9.]+)ms P95: ([0-9.]+)ms P99: ([0-9.]+)ms",
                        re.S)
TICK = 0.05
SPAWN = (0.5, -59.0, 0.5)


def parse_tick_query(text: str) -> dict | None:
    """The mean and the percentiles (ms) of vanilla's 'tick query' reply, or None."""
    match = TICK_QUERY.search(text or "")
    if not match:
        return None
    try:
        mean, p50, p95, p99 = (float(v) for v in match.groups())
    except ValueError:
        return None
    if not all(map(math.isfinite, (mean, p50, p95, p99))):
        return None
    return {"mean_ms": mean, "p50_ms": p50, "p95_ms": p95, "p99_ms": p99}


class Walker(threading.Thread):
    """Moves one bot each client tick on a seeded random walk near the spawn; counts late ticks."""

    def __init__(self, bot: Bot, seed: int, radius: float):
        super().__init__(daemon=True)
        self.bot, self.random, self.radius = bot, random.Random(seed), radius
        self.stop = threading.Event()
        self.late = 0
        self.moves = 0
        self.error = None

    def run(self) -> None:
        try:
            self.walk()
        except Exception as error:
            self.error = f"{type(error).__name__}: {error}"

    def walk(self) -> None:
        x, y, z = SPAWN
        heading = self.random.uniform(0, 360)
        next_tick = time.monotonic()
        while not self.stop.is_set() and self.bot.alive():
            heading += self.random.uniform(-20, 20)
            step = 0.2
            x -= step * math.sin(math.radians(heading))
            z += step * math.cos(math.radians(heading))
            if abs(x) > self.radius or abs(z) > self.radius:
                heading += 180
                x, z = max(-self.radius, min(self.radius, x)), max(-self.radius, min(self.radius, z))
            self.bot.move(x, y, z, yaw=heading % 360, pitch=0.0)
            self.moves += 1
            next_tick += TICK
            delay = next_tick - time.monotonic()
            if delay < 0:
                self.late += 1
                next_tick = time.monotonic()
            else:
                self.stop.wait(delay)


def sample(rcon: Rcon, started: float, bots: list, walkers: list) -> dict:
    times = os.times()
    result = {"t": round(time.monotonic() - started, 1), "bots": len(bots),
              "swarm_cpu_s": round(times.user + times.system, 2)}
    reply = rcon.command("tick query")
    # The game time over the sample times gives the achieved tick rate; 'tick query' gives only durations.
    clock = re.fullmatch(r"The game time is (\d+) tick\(s\)", rcon.command("time query gametime"))
    result["game_time"] = int(clock.group(1)) if clock else None
    result["alive"] = sum(1 for bot in bots if bot.alive())
    result["tick"] = parse_tick_query(reply)
    if result["tick"] is None:
        result["tick_reply"] = reply
    result.update(late_ticks=sum(w.late for w in walkers), moves=sum(w.moves for w in walkers))
    return result


def run(args) -> dict:
    with open(args.rcon_password_file) as handle:
        rcon = Rcon(args.server, args.rcon_port, handle.read().strip())
    started = time.monotonic()
    report = {"server": args.server, "seed": args.seed, "stages": [], "joins": [], "errors": []}
    bots, walkers = [], []
    for stage in stage_counts(args.stages):
        while len(bots) < stage:
            name = f"{args.prefix}{len(bots):03d}"
            bot = Bot(args.server, args.port, name, label=args.server, view_distance=args.view_distance)
            bot.world.keep_blocks = False
            begun = time.monotonic()
            try:
                bot.join()
            except BotError as error:
                report["errors"].append(f"{name}: {error}")
                break
            report["joins"].append({"bot": name, "ms": round((time.monotonic() - begun) * 1000)})
            walker = Walker(bot, args.seed * 1000 + len(bots), args.radius)
            walker.start()
            bots.append(bot)
            walkers.append(walker)
        samples = []
        until = time.monotonic() + args.hold
        while (remaining := until - time.monotonic()) > 0:
            time.sleep(min(args.interval, remaining))
            samples.append(sample(rcon, started, bots, walkers))
        report["stages"].append({"bots": len(bots), "samples": samples})
        if len(bots) < stage:
            break
    for walker in walkers:
        walker.stop.set()
    deadline = time.monotonic() + 2
    for join, walker in zip(report["joins"], walkers, strict=True):
        walker.join(max(0, deadline - time.monotonic()))
        if walker.is_alive():
            report["errors"].append(f"{join['bot']}: movement worker did not stop")
        elif walker.error:
            report["errors"].append(f"{join['bot']}: movement failed: {walker.error}")
        elif not walker.moves:
            report["errors"].append(f"{join['bot']}: no movement recorded")
    for join, bot in zip(report["joins"], bots, strict=True):
        if not bot.alive():
            report["errors"].append(f"{join['bot']}: disconnected before shutdown")
        bot.stopping.set()
        bot.close()
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--server", required=True)
    parser.add_argument("--port", type=int, default=25565)
    parser.add_argument("--rcon-port", type=int, default=25575)
    parser.add_argument("--rcon-password-file", default="/run/secrets/rcon_password")
    parser.add_argument("--stages", default="1,5,10,20", help="bot counts, one stage each")
    parser.add_argument("--hold", type=positive_seconds, default=60.0, help="seconds per stage")
    parser.add_argument("--interval", type=positive_seconds, default=5.0, help="seconds between samples")
    parser.add_argument("--radius", type=float, default=24.0, help="walk area around the spawn")
    parser.add_argument("--view-distance", type=int, default=4)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--prefix", default="load")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    report = run(args)
    with open(args.out, "w") as handle:
        json.dump(report, handle, indent=1)
    print(json.dumps({"server": args.server, "stages": [
        {"bots": s["bots"], "mean_ms": [x["tick"]["mean_ms"] for x in s["samples"] if x["tick"]]}
        for s in report["stages"]], "errors": report["errors"][:3]}))
    try:
        validate(report, args.server, stage_counts(args.stages))
    except ValueError as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
