#!/usr/bin/env python3
"""Records what vanilla mobs drop when /kill kills them, for death_loot_golden_tests.blood.

Each scenario summons a NoAI mob with fixed NBT (a DeathLootTableSeed makes the loot table roll
the same items; `last_hurt_by_player_memory_time` makes the kill count as a player kill for
experience and equipment), kills it, and lists the dropped items (id and count, sorted) and the
total experience of the orbs. Only scenarios without entity random draws are kept, as vanilla
seeds the entity random from the clock. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 death_loot_dumps.py
"""
import argparse, json, os, re, time
if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

PK = 'last_hurt_by_player:[I;1,2,3,4],last_hurt_by_player_memory_time:100'
SCENARIOS = [
    {"name": "pig_seed", "type": "pig", "nbt": "DeathLootTableSeed:12345L"},
    {"name": "pig_seed_2", "type": "pig", "nbt": "DeathLootTableSeed:-9876543210L"},
    {"name": "baby_pig", "type": "pig", "nbt": "DeathLootTableSeed:12345L,Age:-24000"},
    {"name": "zombie_preserved_helmet", "type": "zombie", "nbt": "DeathLootTableSeed:42L,equipment:{head:{id:\"minecraft:iron_helmet\",count:1}},drop_chances:{head:2.0f}"},
    {"name": "zombie_player_kill", "type": "zombie", "nbt": "DeathLootTableSeed:43L,equipment:{mainhand:{id:\"minecraft:iron_sword\",count:1}},drop_chances:{mainhand:2.0f}," + PK},
    {"name": "baby_zombie_player_kill", "type": "zombie", "nbt": "DeathLootTableSeed:44L,IsBaby:1b," + PK},
    {"name": "blaze_player_kill", "type": "blaze", "nbt": "DeathLootTableSeed:45L," + PK},
    {"name": "red_sheep", "type": "sheep", "nbt": "DeathLootTableSeed:46L,Color:14b"},
    {"name": "sheared_sheep", "type": "sheep", "nbt": "DeathLootTableSeed:47L,Color:3b,Sheared:1b"},
    {"name": "slime_player_kill", "type": "slime", "nbt": "DeathLootTableSeed:48L,Size:1," + PK},
    {"name": "small_slime", "type": "slime", "nbt": "DeathLootTableSeed:49L,Size:0"},
    {"name": "wither_skeleton", "type": "wither_skeleton", "nbt": "DeathLootTableSeed:50L," + PK},
    {"name": "custom_table", "type": "cow", "nbt": "DeathLootTable:\"minecraft:entities/blaze\",DeathLootTableSeed:51L"},
    {"name": "creeper_player_kill", "type": "creeper", "nbt": "DeathLootTableSeed:52L," + PK},
    {"name": "ghast_player_kill", "type": "ghast", "nbt": "DeathLootTableSeed:53L," + PK},
]

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/death_loot.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule spawn_mobs false', 'forceload add -16 -16 16 16']:
        r.cmd(c)
    out = open(args.out, 'w')
    for sc in SCENARIOS:
        r.cmd('kill @e[type=!player]')
        r.cmd('fill -8 -60 -8 8 -50 8 air')
        r.cmd('tick step 2')
        time.sleep(0.3)
        r.cmd('kill @e[type=!player]')
        r.cmd(f'summon {sc["type"]} 0.5 -60.0 0.5 {{NoAI:1b,Silent:1b,Tags:["dl"],{sc["nbt"]}}}')
        time.sleep(0.1)
        r.cmd('kill @e[tag=dl]')
        time.sleep(0.1)
        items = []
        while True:
            t = r.cmd('data get entity @e[type=item,limit=1,sort=nearest,x=0,y=-60,z=0] Item')
            m = re.search(r'id: "([a-z_:]+)"', t)
            if not m:
                break
            c = re.search(r'count: (\d+)', t)
            items.append(f'{m.group(1)}:{c.group(1) if c else 1}')
            r.cmd('kill @e[type=item,limit=1,sort=nearest,x=0,y=-60,z=0]')
        xp = 0
        while True:
            t = r.cmd('data get entity @e[type=experience_orb,limit=1,sort=nearest,x=0,y=-60,z=0]')
            m = re.search(r'Value: (\d+)s', t)
            if not m:
                break
            c = re.search(r'Count: (\d+)', t)
            xp += int(m.group(1)) * int(c.group(1) if c else 1)
            r.cmd('kill @e[type=experience_orb,limit=1,sort=nearest,x=0,y=-60,z=0]')
        items.sort()
        out.write(json.dumps({'case': sc['name'], 'type': sc['type'], 'nbt': sc['nbt'], 'items': items, 'xp': xp}) + '\n')
        print(sc['name'], items, xp)
    r.cmd('forceload remove -16 -16 16 16')
    out.close()

if __name__ == '__main__':
    main()
