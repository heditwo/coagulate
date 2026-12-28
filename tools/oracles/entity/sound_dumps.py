#!/usr/bin/env python3
"""Records the sound packets of mobs that /damage hurts, /kill kills or a fall hurts, for
entity_sounds_golden_tests.blood.

A spectator bot near (0, -60, 0) records every Sound packet of each scenario. The sound, the
source and the volume do not depend on the random; the pitch of the entity's voice does (vanilla
seeds the entity random from the clock), so the tests check its range. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 sound_dumps.py
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

BOT = 'soundbot'
SCENARIOS = [
    {"name": "cow_hurt", "type": "cow", "nbt": "NoAI:1b", "action": "damage", "amount": 1},
    {"name": "baby_pig_death", "type": "pig", "nbt": "NoAI:1b,Age:-24000", "action": "kill"},
    {"name": "small_slime_hurt", "type": "slime", "nbt": "NoAI:1b,Size:0", "action": "damage", "amount": 1},
    {"name": "angry_wolf_variant_hurt", "type": "wolf", "nbt": "NoAI:1b,sound_variant:\"minecraft:angry\"", "action": "damage", "amount": 1},
    {"name": "zombie_villager_death", "type": "zombie_villager", "nbt": "NoAI:1b", "action": "kill"},
    {"name": "zombie_fall", "type": "zombie", "nbt": "PersistenceRequired:1b", "action": "fall", "height": 10},
    {"name": "villager_hurt", "type": "villager", "nbt": "NoAI:1b", "action": "damage", "amount": 1},
    {"name": "starve_no_hurt_sound", "type": "cow", "nbt": "NoAI:1b", "action": "damage", "amount": 1, "damage_type": "minecraft:starve"},
]

def main():
    from harness.joinkit.bot import Bot
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--game-port', type=int, default=25680)
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/sound_dumps.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule spawn_mobs false', 'forceload add -16 -16 16 16']:
        r.cmd(c)
    sounds = []

    class SoundBot(Bot):
        def on_play_sound(self, value):
            sounds.append(value)

    bot = SoundBot(os.environ.get('LAB_HOST', 'x570'), args.game_port, BOT, view_distance=4)
    bot.join()
    r.cmd(f'gamemode spectator {BOT}')
    r.cmd(f'tp {BOT} 0.5 -55 -6')
    time.sleep(3)
    out = open(args.out, 'w')
    for sc in SCENARIOS:
        r.cmd('kill @e[type=!player]')
        r.cmd('fill -8 -60 -8 8 -40 8 air')
        r.cmd('fill -8 -61 -8 8 -61 8 grass_block')
        r.cmd('tick step 2')
        time.sleep(0.5)
        y = -60.0 + sc.get('height', 0)
        r.cmd(f'summon {sc["type"]} 0.5 {y} 0.5 {{Tags:["snd"],{sc["nbt"]}}}')
        time.sleep(0.3)
        sounds.clear()
        if sc['action'] == 'damage':
            r.cmd(f'damage @e[tag=snd,limit=1] {sc["amount"]} {sc.get("damage_type", "minecraft:generic")}')
        elif sc['action'] == 'kill':
            r.cmd('kill @e[tag=snd]')
        else:
            for _ in range(30):
                r.cmd('tick step 1')
                time.sleep(0.08)
        time.sleep(0.6)
        got = [s for s in sounds if abs(s['x'] / 8.0 - 0.5) < 2 and abs(s['z'] / 8.0 - 0.5) < 2]
        out.write(json.dumps({'case': sc['name'], 'type': sc['type'], 'nbt': sc['nbt'], 'sounds': got}) + '\n')
        print(sc['name'], [(s['sound'], s['source'], s['volume'], round(s['pitch'], 3)) for s in got])
    r.cmd('kill @e[type=!player]')
    r.cmd('forceload remove -16 -16 16 16')
    bot.stopping.set()
    out.close()

if __name__ == '__main__':
    main()
