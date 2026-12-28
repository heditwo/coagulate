#!/usr/bin/env python3
"""Read vanilla player death drops over RCON with one test client: items, experience, keepInventory."""

import os
import sys
import time

sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from probe_damage import PASSWORD, PORT, RCON_PORT, Rcon, start_server  # noqa: E402
from harness.joinkit.bot import Bot  # noqa: E402


def main():
    os.environ.setdefault("COMBAT_GAMEMODE", "survival")
    proc = start_server()
    bot = None
    try:
        rcon = Rcon("127.0.0.1", RCON_PORT)
        rcon.login(PASSWORD)
        bot = Bot("127.0.0.1", PORT, "Bob", label="combat", chat_session=False)
        bot.join()
        if os.environ.get("COMBAT_SEND_LOADED"):
            bot.send("player_loaded")
        time.sleep(4)

        def cmd(c):
            reply = rcon.command(c)
            print("$", c, "->", reply, flush=True)
            return reply

        for keep in ("false", "true"):
            cmd(f"gamerule keep_inventory {keep}")
            cmd("kill @e[type=minecraft:item]")
            cmd("kill @e[type=minecraft:experience_orb]")
            cmd("give Bob minecraft:diamond 5")
            cmd("give Bob minecraft:iron_sword")
            cmd("experience set Bob 5 levels")
            cmd("experience set Bob 3 points")
            time.sleep(1)
            cmd("kill Bob")
            time.sleep(3)
            bot.respawn()
            time.sleep(3)
            cmd("kill @e[type=minecraft:item]")
            cmd("kill @e[type=minecraft:experience_orb]")
            cmd("data get entity Bob Inventory")
            cmd("data get entity Bob XpLevel")
            cmd("data get entity Bob XpP")
            cmd("clear Bob")
        cmd("summon minecraft:zombie ~ ~ ~ " + '{NoAI:1b,PersistenceRequired:1b,Tags:["killer"],CustomName:"Zed"}')
        for kind, extra in (("minecraft:generic", ""), ("minecraft:fall", ""), ("minecraft:mob_attack", " by @e[tag=killer,limit=1]"), ("minecraft:on_fire", ""), ("minecraft:bad_respawn_point", ""), ("minecraft:starve", "")):
            cmd(f"damage Bob 1000 {kind}{extra}")
            time.sleep(1)
            bot.respawn()
            if os.environ.get("COMBAT_SEND_LOADED"):
                time.sleep(0.5)
                bot.send("player_loaded")
            time.sleep(2)
        log = (__import__("probe_damage").LAB / "server.log").read_text(errors="replace")
        for line in log.splitlines():
            if "Bob" in line and ("died" in line or "was " in line or "hit the ground" in line or "burned" in line or "starved" in line):
                print("DEATHLOG", line.split("]: ", 1)[-1], flush=True)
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