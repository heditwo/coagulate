#!/usr/bin/env python3
"""Read a vanilla player's natural regeneration over RCON with one test client.

Starts one private server (tools/combat/probe_damage.py), joins one offline player, lowers its
health with /damage, waits, then reads health and the four food fields. Stops the server.
"""

import os
import sys
import time

sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from probe_damage import PASSWORD, PORT, RCON_PORT, Rcon, start_server  # noqa: E402
from harness.joinkit.bot import Bot  # noqa: E402


def main():
    proc = start_server()
    bot = None
    try:
        rcon = Rcon("127.0.0.1", RCON_PORT)
        rcon.login(PASSWORD)
        bot = Bot("127.0.0.1", PORT, "Bob", label="combat", chat_session=False)
        bot.join()
        time.sleep(5)
        for c in ("gamemode survival Bob", "difficulty normal"):
            print("$", c, "->", rcon.command(c), flush=True)
        def read(field):
            return rcon.command(f"data get entity Bob {field}")
        for f in ("Health", "foodLevel", "foodSaturationLevel", "foodExhaustionLevel", "foodTickTimer"):
            print("BEFORE", f, read(f), flush=True)
        print("$ damage ->", rcon.command("damage Bob 10 minecraft:generic"), flush=True)
        for f in ("Health", "foodLevel", "foodSaturationLevel", "foodExhaustionLevel"):
            print("HIT", f, read(f), flush=True)
        time.sleep(45)
        for f in ("Health", "foodLevel", "foodSaturationLevel", "foodExhaustionLevel", "foodTickTimer"):
            print("AFTER", f, read(f), flush=True)
        print("$ hunger ->", rcon.command("effect give Bob minecraft:hunger 5 255"), flush=True)
        time.sleep(20)
        for f in ("Health", "foodLevel", "foodSaturationLevel", "foodExhaustionLevel", "foodTickTimer"):
            print("HUNGER", f, read(f), flush=True)
        print("$ saturation ->", rcon.command("effect give Bob minecraft:saturation 1 1"), flush=True)
        time.sleep(2)
        for f in ("foodLevel", "foodSaturationLevel", "foodExhaustionLevel"):
            print("SATURATION", f, read(f), flush=True)
        print("$ absorption ->", rcon.command("effect give Bob minecraft:absorption 30 1"), flush=True)
        time.sleep(1)
        print("ABSORB before", read("AbsorptionAmount"), read("Health"), flush=True)
        print("$ damage ->", rcon.command("damage Bob 6 minecraft:generic"), flush=True)
        time.sleep(1)
        print("ABSORB after", read("AbsorptionAmount"), read("Health"), read("foodExhaustionLevel"), flush=True)
        print("ALIVE", bot.alive(), bot.errors, flush=True)
        bot.close()
        bot = None
        try:
            rcon.command("stop")
        except OSError:
            pass
        rcon.close()
    finally:
        if bot is not None:
            bot.close()
        try:
            proc.wait(timeout=30)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    main()