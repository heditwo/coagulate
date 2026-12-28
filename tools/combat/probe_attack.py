#!/usr/bin/env python3
"""Read a vanilla player melee hit over RCON with one test client: damage and knockback."""

import os
import sys
import time

sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from probe_damage import PASSWORD, PORT, RCON_PORT, Rcon, start_server  # noqa: E402
from harness.joinkit.bot import Bot  # noqa: E402
from harness.joinkit.wire import encode_varint  # noqa: E402


def main():
    os.environ.setdefault("COMBAT_GAMEMODE", "survival")
    proc = start_server()
    bot = None
    try:
        rcon = Rcon("127.0.0.1", RCON_PORT)
        rcon.login(PASSWORD)
        bot = Bot("127.0.0.1", PORT, "Bob", label="combat", chat_session=False)
        bot.join()
        # The vanilla client sends Player Loaded after spawning.
        if os.environ.get("COMBAT_SEND_LOADED"):
            bot.send("player_loaded")
        time.sleep(4)

        def cmd(c):
            reply = rcon.command(c)
            print("$", c, "->", reply, flush=True)
            return reply

        x, y, z = bot.position[:3]
        bot.move(x, y, z, yaw=0.0, pitch=0.0)
        cmd("time set midnight")
        cmd("give Bob minecraft:iron_sword")
        time.sleep(1)
        cmd(f"summon minecraft:husk {x} {y} {z + 2.0} " + '{NoAI:1b,PersistenceRequired:1b,Tags:["target"]}')
        time.sleep(2)
        target = None
        for eid, (kind, pos) in bot.world.entities.items():
            if abs(pos[0] - x) < 0.01 and abs(pos[2] - (z + 2.0)) < 0.01:
                target = eid
        print("TARGET", target, flush=True)
        cmd("data get entity @e[tag=target,limit=1] Health")
        cmd("data get entity Bob SelectedItem")
        cmd("attribute Bob minecraft:attack_damage get")
        bot.attack(target)
        time.sleep(0.5)
        cmd("data get entity @e[tag=target,limit=1] Health")
        cmd("data get entity @e[tag=target,limit=1] Motion")
        cmd("data get entity Bob foodExhaustionLevel")
        cmd(f"summon minecraft:husk {x + 1.0} {y} {z + 2.0} " + '{NoAI:1b,PersistenceRequired:1b,Tags:["a"]}')
        cmd(f"summon minecraft:husk {x - 1.0} {y} {z + 2.0} " + '{NoAI:1b,PersistenceRequired:1b,Tags:["b"]}')
        time.sleep(2)
        ids = {}
        for eid, (kind, pos) in bot.world.entities.items():
            if abs(pos[2] - (z + 2.0)) < 0.01 and abs(pos[0] - (x + 1.0)) < 0.01:
                ids["a"] = eid
            if abs(pos[2] - (z + 2.0)) < 0.01 and abs(pos[0] - (x - 1.0)) < 0.01:
                ids["b"] = eid
        bot.send("attack", encode_varint(ids["a"]))
        bot.send("attack", encode_varint(ids["b"]))
        bot.send("client_tick_end")
        time.sleep(0.5)
        cmd("data get entity @e[tag=a,limit=1] Health")
        cmd("data get entity @e[tag=b,limit=1] Health")
        cmd("kill @e[type=minecraft:husk]")
        cmd(f"summon minecraft:husk {x} {y} {z + 2.0} " + '{NoAI:1b,PersistenceRequired:1b,Tags:["main"]}')
        cmd(f"summon minecraft:husk {x + 0.9} {y} {z + 2.0} " + '{NoAI:1b,PersistenceRequired:1b,Tags:["side"]}')
        time.sleep(2)
        main_id = side_id = None
        for eid, (kind, pos) in bot.world.entities.items():
            if abs(pos[2] - (z + 2.0)) < 0.01 and abs(pos[0] - x) < 0.01:
                main_id = eid
            if abs(pos[2] - (z + 2.0)) < 0.01 and abs(pos[0] - (x + 0.9)) < 0.01:
                side_id = eid
        print("SWEEP ids", main_id, side_id, flush=True)
        bot.attack(main_id)
        time.sleep(0.5)
        cmd("data get entity @e[tag=main,limit=1] Health")
        cmd("data get entity @e[tag=side,limit=1] Health")
        cmd("data get entity @e[tag=side,limit=1] Motion")
        cmd("data get entity @e[tag=side,limit=1] Pos")
        cmd("data get entity @e[tag=main,limit=1] Motion")
        cmd("data get entity @e[tag=main,limit=1] Pos")
        cmd("data get entity Bob Pos")
        cmd("data get entity Bob Rotation")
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