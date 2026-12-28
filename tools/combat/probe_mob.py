#!/usr/bin/env python3
"""Read a vanilla mob melee hit on a player over RCON with one test client."""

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
        own_motion = []
        def on_motion(entity):
            if entity == (bot.world.login or {}).get("entity_id"):
                own_motion.append(time.time())
        bot.on_play_set_entity_motion = on_motion
        bot.join()
        if os.environ.get("COMBAT_SEND_LOADED"):
            bot.send("player_loaded")
        time.sleep(4)

        def cmd(c, show=True):
            reply = rcon.command(c)
            if show:
                print("$", c, "->", reply, flush=True)
            return reply

        x, y, z = bot.position[:3]
        cmd("time set noon")
        for mob, label in (("minecraft:husk", "husk"), ("minecraft:zombie", "zombie")):
            cmd("effect clear Bob")
            cmd("effect give Bob minecraft:instant_health 1 10")
            time.sleep(1)
            cmd(f"summon {mob} {x} {y} {z + 1.2} " + '{PersistenceRequired:1b,Tags:["mob"]}')
            start = time.time()
            health = None
            while time.time() - start < 10:
                reply = cmd("data get entity Bob Health", show=False)
                value = float(reply.rsplit(" ", 1)[-1].rstrip("f"))
                if value < 20.0:
                    health = value
                    break
                time.sleep(0.05)
            print("HIT", label, "health", health, flush=True)
            time.sleep(0.3)
            print("OWN MOTION packets", label, len(own_motion), flush=True)
            own_motion.clear()
            cmd("data get entity Bob active_effects")
            cmd("data get entity Bob Motion")
            cmd("kill @e[tag=mob]")
            time.sleep(1)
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