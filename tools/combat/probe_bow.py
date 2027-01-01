#!/usr/bin/env python3
"""Read a player's bow, crossbow and throw results over RCON with one test client.

Set COMBAT_SERVER_BIN to run Coagulate instead of the vanilla jar."""

import os
import sys
import time

sys.path.insert(0, os.getcwd())
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from probe_damage import PASSWORD, PORT, RCON_PORT, Rcon, start_server  # noqa: E402
from harness.joinkit.bot import Bot  # noqa: E402

RELEASE_USE_ITEM = 6


def main():
    os.environ.setdefault("COMBAT_GAMEMODE", "survival")
    os.environ.setdefault("COMBAT_LEVEL_TYPE", "minecraft:flat")
    proc = start_server()
    bot = None
    try:
        rcon = Rcon("127.0.0.1", RCON_PORT)
        rcon.login(PASSWORD)
        bot = Bot("127.0.0.1", PORT, "Bob", label="combat", chat_session=False)
        bot.join()
        bot.send("player_loaded")
        time.sleep(4)

        def cmd(c):
            reply = rcon.command(c)
            print("$", c, "->", reply, flush=True)
            return reply

        def arrows():
            cmd("data get entity @e[type=arrow,limit=1,sort=nearest] crit")
            cmd("data get entity @e[type=arrow,limit=1,sort=nearest] pickup")
            cmd("data get entity @e[type=arrow,limit=1,sort=nearest] damage")
            cmd("data get entity @e[type=arrow,limit=1,sort=nearest] SoundEvent")
            cmd("data get entity @e[type=arrow,limit=1,sort=nearest] weapon")
            cmd("execute if entity @e[type=arrow]")

        cmd("time set noon")
        cmd("clear Bob")
        cmd("give Bob minecraft:bow")
        cmd("give Bob minecraft:arrow 5")
        time.sleep(0.5)
        print("CASE quick release", flush=True)
        bot.use_item(0)
        bot.player_action(RELEASE_USE_ITEM)
        time.sleep(0.5)
        cmd("execute if entity @e[type=arrow]")
        cmd("clear Bob minecraft:arrow 0")
        print("CASE full draw", flush=True)
        bot.use_item(0)
        time.sleep(1.5)
        bot.player_action(RELEASE_USE_ITEM)
        time.sleep(0.3)
        arrows()
        cmd("clear Bob minecraft:arrow 0")
        cmd("data get entity Bob SelectedItem")
        cmd("kill @e[type=arrow]")

        print("CASE crossbow", flush=True)
        cmd("clear Bob")
        cmd("give Bob minecraft:crossbow")
        cmd("give Bob minecraft:arrow 2")
        time.sleep(0.5)
        bot.use_item(0)
        time.sleep(1.8)
        bot.player_action(RELEASE_USE_ITEM)
        time.sleep(0.3)
        cmd("data get entity Bob SelectedItem")
        cmd("clear Bob minecraft:arrow 0")
        bot.use_item(0)
        time.sleep(0.3)
        arrows()
        cmd("data get entity Bob SelectedItem")
        cmd("kill @e[type=arrow]")

        print("CASE throws", flush=True)
        for item, kind in (("snowball", "snowball"), ("ender_pearl", "ender_pearl"), ("egg", "egg")):
            cmd("clear Bob")
            cmd(f"give Bob minecraft:{item} 2")
            time.sleep(0.3)
            bot.use_item(0)
            time.sleep(0.1)
            cmd(f"execute if entity @e[type={kind}]")
            cmd(f"clear Bob minecraft:{item} 0")
            cmd(f"kill @e[type={kind}]")

        print("CASE fishing", flush=True)
        cmd("clear Bob")
        cmd("give Bob minecraft:fishing_rod")
        time.sleep(0.3)
        bot.use_item(0)
        time.sleep(2.0)
        cmd("execute if entity @e[type=fishing_bobber]")
        cmd("data get entity @e[type=fishing_bobber,limit=1] OnGround")
        bot.use_item(0)
        time.sleep(0.3)
        cmd("execute if entity @e[type=fishing_bobber]")
        cmd("data get entity Bob SelectedItem")

        print("CASE pearl", flush=True)
        cmd("clear Bob")
        cmd("effect give Bob minecraft:instant_health 1 10")
        cmd("give Bob minecraft:ender_pearl 1")
        x, y, z = bot.position[:3]
        cmd(f"tp Bob {x} {y} {z} 0 60")
        time.sleep(1.0)
        bot.use_item(0)
        time.sleep(3.0)
        cmd("data get entity Bob Health")
        pos = cmd("data get entity Bob Pos")
        print("PEARL moved", pos, flush=True)


        print("CASE spear stab", flush=True)
        cmd("clear Bob")
        cmd("kill @e[type=!player]")
        cmd("give Bob minecraft:iron_spear")
        x, y, z = bot.position[:3]
        cmd(f"tp Bob {x} {y} {z} 0 0")
        cmd(f"summon minecraft:husk {x} {y} {z + 2.5} " + '{NoAI:1b,PersistenceRequired:1b}')
        time.sleep(1.5)
        bot.player_action(9)
        time.sleep(0.5)
        cmd("data get entity @e[type=husk,limit=1] Health")
        cmd("data get entity Bob SelectedItem")
    finally:
        if bot is not None:
            bot.close()
        proc.terminate()
        proc.wait(timeout=60)


if __name__ == "__main__":
    main()
