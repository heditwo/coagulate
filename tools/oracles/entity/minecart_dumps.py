#!/usr/bin/env python3
"""Records what vanilla does with spawner, command block, chest and hopper minecarts, for
minecart_golden_tests.blood.

Two kinds of records:
- "nbt": a minecart summoned with fixed NBT and the output of /data get entity (the summon input
  goes through the same load as a saved entity).
- "ticks": a scenario of entities on a small track; after each tick the listed fields of each
  entity, and the number of entities of some types. A bot reads the entity id of the first
  entity from its Add Entity packet (the others follow in summon order). The bot is a spectator,
  or in creative mode at "player" for the spawner (spawners need a player that is not a
  spectator).

Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 tools/oracles/entity/minecart_dumps.py --out FILE
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

BOT = 'cartbot'
MARKER = 'has the following entity data: '

NBT_CASES = [
    ("spawner_minecart", ''),
    ("spawner_minecart", 'Delay:5s,MinSpawnDelay:10,MaxSpawnDelay:10,SpawnCount:2,MaxNearbyEntities:3,RequiredPlayerRange:8,SpawnRange:2,SpawnData:{entity:{id:"pig"}}'),
    ("spawner_minecart", 'SpawnPotentials:[{data:{entity:{id:"minecraft:zombie",CustomName:"z"},custom_spawn_rules:{block_light_limit:[0,7],sky_light_limit:{min_inclusive:3,max_inclusive:3}}},weight:3},{data:{entity:{id:"skeleton"},equipment:{loot_table:"minecraft:equipment/trial_chamber",slot_drop_chances:0.5f}},weight:1}]'),
    ("spawner_minecart", 'SpawnData:{entity:{id:"not an id",x:1}},SpawnPotentials:[{data:{entity:{}},weight:-1}]'),
    ("spawner_minecart", 'SpawnData:{entity:{id:"cow"},custom_spawn_rules:{block_light_limit:{min_inclusive:0,max_inclusive:15},sky_light_limit:20}}'),
    ("spawner_minecart", 'SpawnData:{entity:{id:"cow"},custom_spawn_rules:{block_light_limit:[5,3],sky_light_limit:4b}}'),
    ("spawner_minecart", 'SpawnData:{entity:{id:"cow"},equipment:{loot_table:"a:b",slot_drop_chances:{head:0.25f,feet:1.0f}}},SpawnPotentials:[{data:{entity:{id:"cow"}},weight:2.7f}]'),
    ("spawner_minecart", 'SpawnData:{entity:{id:"cow"},equipment:{loot_table:"a:b",slot_drop_chances:{head:0.5f,feet:0.5f,legs:0.5f,chest:0.5f,mainhand:0.5f,offhand:0.5f,body:0.5f,saddle:0.5f}}},Delay:70000'),
    ("command_block_minecart", 'Command:"say hi",SuccessCount:3,TrackOutput:0b,LastOutput:"x",LastExecution:7L'),
    ("command_block_minecart", 'Command:"Searge",CustomName:"Bob",UpdateLastExecution:0b,LastExecution:9L'),
    ("chest_minecart", 'Items:[{Slot:0b,id:"stone",count:3},{Slot:30b,id:"dirt",count:1},{Slot:2b,id:"diamond_sword",count:1,components:{damage:5}},{id:"apple",count:2}]'),
    ("hopper_minecart", 'Items:[{Slot:4b,id:"stone",count:64},{Slot:5b,id:"dirt",count:1},{Slot:-3b,id:"dirt",count:1}],Enabled:0b'),
    ("chest_minecart", 'LootTable:"minecraft:chests/simple_dungeon",LootTableSeed:0L'),
    ("chest_minecart", 'LootTable:"minecraft:chests/simple_dungeon",LootTableSeed:5L,Items:[{Slot:0b,id:"stone",count:1}]'),
]

RAIL = [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(-2, 4)]
POWERED = [[0, -61, 0, "minecraft:redstone_block"], [0, -60, 0, "minecraft:activator_rail[shape=east_west,powered=true]"]]

TICK_CASES = [
    {"name": "hopper_pickup", "blocks": RAIL, "ticks": 6, "entities": [
        {"kind": "hopper_minecart", "pos": [0.5, -60.0, 0.5], "nbt": "", "fields": ["Items"]},
        {"kind": "item", "pos": [0.5, -59.0, 0.5], "nbt": 'Item:{id:"minecraft:stone",count:5},PickupDelay:40', "fields": ["Item"]},
        {"kind": "item", "pos": [1.2, -60.0, 0.5], "nbt": 'Item:{id:"minecraft:dirt",count:70},PickupDelay:40', "fields": ["Item"]},
    ]},
    {"name": "hopper_merge", "blocks": RAIL, "ticks": 3, "entities": [
        {"kind": "hopper_minecart", "pos": [0.5, -60.0, 0.5], "nbt": 'Items:[{Slot:0b,id:"stone",count:62},{Slot:1b,id:"dirt",count:64},{Slot:2b,id:"dirt",count:64},{Slot:3b,id:"dirt",count:64},{Slot:4b,id:"dirt",count:64}]', "fields": ["Items"]},
        {"kind": "item", "pos": [0.5, -59.0, 0.5], "nbt": 'Item:{id:"minecraft:stone",count:5},PickupDelay:40', "fields": ["Item"]},
    ]},
    {"name": "hopper_from_cart", "blocks": RAIL, "ticks": 5, "entities": [
        {"kind": "hopper_minecart", "pos": [0.5, -60.0, 0.5], "nbt": "", "fields": ["Items"]},
        {"kind": "chest_minecart", "pos": [0.5, -59.0, 0.5], "nbt": 'NoGravity:1b,Items:[{Slot:3b,id:"stone",count:2},{Slot:5b,id:"dirt",count:1}]', "fields": ["Items"]},
    ]},
    {"name": "hopper_disabled", "blocks": POWERED, "ticks": 4, "entities": [
        {"kind": "hopper_minecart", "pos": [0.5, -60.0, 0.5], "nbt": "", "fields": ["Items", "Enabled"]},
        {"kind": "item", "pos": [0.5, -59.0, 0.5], "nbt": 'Item:{id:"minecraft:stone",count:5},PickupDelay:40', "fields": ["Item"]},
    ]},
    {"name": "spawner_cart", "blocks": RAIL, "ticks": 14, "player": [0.5, -58.0, 6.5], "counts": ["armor_stand"], "entities": [
        {"kind": "spawner_minecart", "pos": [0.5, -60.0, 0.5], "nbt": 'Delay:2s,MinSpawnDelay:5,MaxSpawnDelay:5,SpawnCount:4,MaxNearbyEntities:6,SpawnRange:4,SpawnData:{entity:{id:"minecraft:armor_stand",Pos:[3.5d,-60.0d,0.5d],Invisible:1b}}', "fields": ["Delay", "SpawnData"]},
    ]},
    {"name": "spawner_cart_no_player", "blocks": RAIL, "ticks": 4, "counts": ["armor_stand"], "entities": [
        {"kind": "spawner_minecart", "pos": [0.5, -60.0, 0.5], "nbt": 'Delay:1s,SpawnData:{entity:{id:"minecraft:armor_stand",Pos:[3.5d,-60.0d,0.5d]}}', "fields": ["Delay"]},
    ]},
    {"name": "command_cart_searge", "blocks": POWERED, "ticks": 10, "entities": [
        {"kind": "command_block_minecart", "pos": [0.5, -60.0, 0.5], "nbt": 'Command:"sEaRgE"', "fields": ["SuccessCount", "LastOutput", "LastExecution"]},
    ]},
    {"name": "command_cart_empty", "blocks": POWERED, "ticks": 10, "entities": [
        {"kind": "command_block_minecart", "pos": [0.5, -60.0, 0.5], "nbt": 'Command:"",SuccessCount:4', "fields": ["SuccessCount", "LastOutput", "LastExecution"]},
    ]},
    {"name": "command_cart_unpowered", "blocks": [[0, -60, 0, "minecraft:activator_rail[shape=east_west,powered=false]"]], "ticks": 8, "entities": [
        {"kind": "command_block_minecart", "pos": [0.5, -60.0, 0.5], "nbt": 'Command:"Searge"', "fields": ["SuccessCount", "LastOutput"]},
    ]},
]


def data(r, sel, path):
    text = r.cmd(f'data get entity {sel} {path}'.rstrip())
    if MARKER not in text:
        return None
    return text.split(MARKER, 1)[1]


def count(r, kind):
    text = r.cmd(f'execute if entity @e[type={kind}]')
    digits = ''.join(c for c in text if c.isdigit())
    return int(digits) if digits else 0


def probe_id(bot, pos, deadline=10.0):
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        found = [i for i, (_, p) in list(bot.world.entities.items()) if all(abs(a - b) < 1e-9 for a, b in zip(p, pos))]
        if found:
            return max(found)
        time.sleep(0.05)
    raise SystemExit(f'the bot saw no entity added at {pos}: {bot.errors}')


def reset(r, blocks):
    r.cmd('kill @e[type=!player]')
    r.cmd('fill -8 -60 -8 8 -50 8 air')
    r.cmd('fill -8 -63 -8 8 -62 8 dirt')
    r.cmd('fill -8 -61 -8 8 -61 8 grass_block')
    for b in blocks:
        r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
    r.cmd('tick step 2')
    time.sleep(0.3)
    r.cmd('kill @e[type=!player]')
    for b in blocks:
        r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')


def main():
    from harness.joinkit.bot import Bot
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--game-port', type=int, default=25680)
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/minecart_dumps.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', 'gamerule send_command_feedback true', 'forceload add -16 -16 16 16', 'forceload add 320 -16 340 16']:
        r.cmd(c)
    out = open(args.out, 'w')
    for i, (kind, nbt) in enumerate(NBT_CASES):
        r.cmd('kill @e[tag=mprobe]')
        extra = nbt + ',' if nbt else ''
        r.cmd(f'summon {kind} 330.5 -40.0 {0.5 + i} {{{extra}NoGravity:1b,Tags:["mprobe"]}}')
        snbt = data(r, '@e[tag=mprobe,limit=1]', '')
        if snbt is None:
            print(kind, 'no data')
            continue
        out.write(json.dumps({"record": "nbt", "entity": kind, "nbt": nbt, "z": 0.5 + i, "snbt": snbt}) + '\n')
        print(kind, len(snbt))
    r.cmd('kill @e[tag=mprobe]')
    bot = Bot(os.environ.get('LAB_HOST', 'x570'), args.game_port, BOT, view_distance=4)
    bot.join()
    time.sleep(2)
    for sc in TICK_CASES:
        player = sc.get('player')
        if player:
            r.cmd(f'gamemode creative {BOT}')
            r.cmd(f'tp {BOT} {player[0]} {player[1]} {player[2]}')
        else:
            r.cmd(f'gamemode spectator {BOT}')
            r.cmd(f'tp {BOT} 0.5 -40 -12')
        time.sleep(1)
        reset(r, sc['blocks'])
        for n, e in enumerate(sc['entities']):
            p = e['pos']
            extra = e['nbt'] + ',' if e['nbt'] else ''
            r.cmd(f'summon {e["kind"]} {p[0]} {p[1]} {p[2]} {{{extra}Tags:["m{n}"]}}')
        first = probe_id(bot, tuple(sc['entities'][0]['pos']))
        gametime = int(''.join(c for c in r.cmd('time query gametime') if c.isdigit()) or 0)

        def snapshot():
            snap = {"fields": [], "counts": {}}
            for n, e in enumerate(sc['entities']):
                sel = f'@e[tag=m{n},limit=1]'
                alive = data(r, sel, 'Pos') is not None
                snap["fields"].append({f: data(r, sel, f) for f in e['fields']} if alive else None)
            for k in sc.get('counts', []):
                snap["counts"][k] = count(r, k)
            return snap

        trace = [snapshot()]
        for t in range(sc['ticks']):
            r.cmd('tick step 1')
            time.sleep(0.15)
            trace.append(snapshot())
        rec = dict(sc)
        rec['record'] = 'ticks'
        rec['entity_id'] = first
        rec['gametime'] = gametime
        rec['trace'] = trace
        out.write(json.dumps(rec) + '\n')
        print(sc['name'], len(trace))
    r.cmd(f'gamemode spectator {BOT}')
    r.cmd('kill @e[type=!player]')
    bot.close()
    out.close()


if __name__ == '__main__':
    main()
