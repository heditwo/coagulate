#!/usr/bin/env python3
"""Records the block callbacks that vanilla calls from entity code (Block.stepOn, Block.fallOn,
entityInside, BlockState.onProjectileHit), for block_callback_golden_tests.blood.

Each scenario places blocks on the flat lab world, summons entities and steps the frozen server
tick by tick. After each tick it keeps the listed fields of each entity (/data get entity) and,
for each watched block, the index of the first candidate state that matches
(/execute if block), or -1. A spectator bot reads the entity id of the first entity from its
Add Entity packet; the others follow in summon order. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 tools/oracles/entity/block_callback_dumps.py --out FILE
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
if __package__:
    from .traces import Rcon
    from .minecart_dumps import data, probe_id, reset
else:
    from traces import Rcon
    from minecart_dumps import data, probe_id, reset

BOT = 'blockbot'
ITEM = 'Item:{id:"minecraft:stone",count:1},PickupDelay:32767,Age:-32768'


def ring(y0, y1):
    """Glass around the column (0, y, 0), so that a mob with AI stays on its block."""
    return [[x, y, z, "minecraft:glass"] for y in range(y0, y1 + 1) for x in (-1, 0, 1) for z in (-1, 0, 1) if (x, z) != (0, 0)]


CASES = [
    {"name": "item_on_slime", "blocks": [[x, -61, 0, "minecraft:slime_block"] for x in range(-1, 6)], "ticks": 12, "entities": [
        {"kind": "item", "pos": [0.5, -60.0, 0.5], "nbt": ITEM + ',Motion:[0.3d,0.0d,0.0d]', "fields": ["Pos", "Motion"]},
    ]},
    {"name": "item_in_cobweb", "blocks": [[0, -60, 0, "minecraft:cobweb"], [0, -59, 0, "minecraft:cobweb"]], "ticks": 12, "entities": [
        {"kind": "item", "pos": [0.5, -58.5, 0.5], "nbt": ITEM + ',Motion:[0.05d,0.0d,0.02d]', "fields": ["Pos", "Motion"]},
    ]},
    {"name": "pig_on_magma", "blocks": [[0, -61, 0, "minecraft:magma_block"]] + ring(-60, -58), "ticks": 24, "entities": [
        {"kind": "pig", "pos": [0.5, -60.0, 0.5], "nbt": '', "fields": ["Health", "HurtTime"]},
    ]},
    {"name": "pig_in_fire", "blocks": [[0, -61, 0, "minecraft:netherrack"], [0, -60, 0, "minecraft:fire"]], "ticks": 24, "entities": [
        {"kind": "pig", "pos": [0.5, -60.0, 0.5], "nbt": 'NoAI:1b', "fields": ["Health", "Fire"]},
    ]},
    {"name": "zombie_tramples_farmland", "blocks": [[0, -61, 0, "minecraft:farmland"]] + ring(-60, -56), "ticks": 14, "watch": [
        {"pos": [0, -61, 0], "states": ["minecraft:farmland", "minecraft:dirt"]},
    ], "entities": [
        {"kind": "zombie", "pos": [0.5, -57.0, 0.5], "nbt": 'PersistenceRequired:1b', "fields": ["Health"]},
    ]},
    {"name": "chicken_on_farmland", "blocks": [[0, -61, 0, "minecraft:farmland"]] + ring(-60, -56), "ticks": 20, "watch": [
        {"pos": [0, -61, 0], "states": ["minecraft:farmland", "minecraft:dirt"]},
    ], "entities": [
        {"kind": "chicken", "pos": [0.5, -57.0, 0.5], "nbt": '', "fields": []},
    ]},
    {"name": "armor_stand_on_dripleaf", "blocks": [[0, -61, 0, "minecraft:clay"], [0, -60, 0, "minecraft:big_dripleaf[facing=north,tilt=none]"]], "ticks": 40, "watch": [
        {"pos": [0, -60, 0], "states": ["minecraft:big_dripleaf[tilt=none]", "minecraft:big_dripleaf[tilt=unstable]", "minecraft:big_dripleaf[tilt=partial]", "minecraft:big_dripleaf[tilt=full]"]},
    ], "entities": [
        {"kind": "armor_stand", "pos": [0.5, -59.0, 0.5], "nbt": '', "fields": ["Pos"]},
    ]},
    {"name": "ravager_in_wheat", "blocks": [[0, -61, 0, "minecraft:farmland"], [0, -60, 0, "minecraft:wheat[age=7]"]], "ticks": 3, "watch": [
        {"pos": [0, -60, 0], "states": ["minecraft:wheat", "minecraft:air"]},
    ], "entities": [
        {"kind": "ravager", "pos": [0.5, -60.0, 0.5], "nbt": 'NoAI:1b,PersistenceRequired:1b', "fields": []},
    ]},
    {"name": "boat_on_lily_pad", "blocks": [[0, -61, 0, "minecraft:water"], [0, -60, 0, "minecraft:lily_pad"]], "ticks": 3, "watch": [
        {"pos": [0, -60, 0], "states": ["minecraft:lily_pad", "minecraft:air"]},
    ], "entities": [
        {"kind": "oak_boat", "pos": [0.5, -60.2, 0.5], "nbt": 'NoGravity:1b', "fields": []},
    ]},
    {"name": "burning_arrow_primes_tnt", "blocks": [[0, -60, 0, "minecraft:tnt"]], "ticks": 4, "counts": ["tnt"], "watch": [
        {"pos": [0, -60, 0], "states": ["minecraft:tnt", "minecraft:air"]},
    ], "entities": [
        {"kind": "arrow", "pos": [0.5, -59.5, -1.5], "nbt": 'Motion:[0.0d,0.0d,1.0d],Fire:100s', "fields": ["Pos", "inGround"]},
    ]},
    {"name": "cold_arrow_leaves_tnt", "blocks": [[0, -60, 0, "minecraft:tnt"]], "ticks": 4, "counts": ["tnt"], "watch": [
        {"pos": [0, -60, 0], "states": ["minecraft:tnt", "minecraft:air"]},
    ], "entities": [
        {"kind": "arrow", "pos": [0.5, -59.5, -1.5], "nbt": 'Motion:[0.0d,0.0d,1.0d]', "fields": ["Pos", "inGround"]},
    ]},
    {"name": "burning_arrow_lights_campfire", "blocks": [[0, -60, 0, "minecraft:campfire[lit=false,facing=north]"]], "ticks": 4, "watch": [
        {"pos": [0, -60, 0], "states": ["minecraft:campfire[lit=false]", "minecraft:campfire[lit=true]"]},
    ], "entities": [
        {"kind": "arrow", "pos": [0.5, -59.7, -1.5], "nbt": 'Motion:[0.0d,0.0d,1.0d],Fire:100s', "fields": ["Pos"]},
    ]},
    {"name": "snowball_tilts_dripleaf", "blocks": [[0, -61, 0, "minecraft:clay"], [0, -60, 0, "minecraft:big_dripleaf[facing=north,tilt=none]"]], "ticks": 6, "watch": [
        {"pos": [0, -60, 0], "states": ["minecraft:big_dripleaf[tilt=none]", "minecraft:big_dripleaf[tilt=unstable]", "minecraft:big_dripleaf[tilt=partial]", "minecraft:big_dripleaf[tilt=full]"]},
    ], "entities": [
        {"kind": "snowball", "pos": [0.5, -58.0, 0.5], "nbt": 'Motion:[0.0d,-0.5d,0.0d]', "fields": []},
    ]},
]


def count(r, kind):
    text = r.cmd(f'execute if entity @e[type={kind}]')
    digits = ''.join(c for c in text if c.isdigit())
    return int(digits) if digits else 0


def watch_index(r, w):
    x, y, z = w['pos']
    for i, s in enumerate(w['states']):
        if 'passed' in r.cmd(f'execute if block {x} {y} {z} {s}'):
            return i
    return -1


def main():
    from harness.joinkit.bot import Bot
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--game-port', type=int, default=25680)
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/block_callback_dumps.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', 'gamerule fire_spread_radius_around_player 0', 'time set midnight', 'weather clear', 'forceload add -16 -16 16 16']:
        r.cmd(c)
    bot = Bot(os.environ.get('LAB_HOST', 'x570'), args.game_port, BOT, view_distance=4)
    bot.join()
    r.cmd(f'gamemode spectator {BOT}')
    r.cmd(f'tp {BOT} 0.5 -40 -12')
    time.sleep(2)
    out = open(args.out, 'w')
    for sc in CASES:
        reset(r, sc['blocks'])
        for n, e in enumerate(sc['entities']):
            p = e['pos']
            extra = e['nbt'] + ',' if e['nbt'] else ''
            r.cmd(f'summon {e["kind"]} {p[0]} {p[1]} {p[2]} {{{extra}Tags:["b{n}"]}}')
        first = probe_id(bot, tuple(sc['entities'][0]['pos']))

        def snapshot():
            snap = {"fields": [], "counts": {}, "watch": []}
            for n, e in enumerate(sc['entities']):
                sel = f'@e[tag=b{n},limit=1]'
                alive = data(r, sel, 'Pos') is not None
                snap["fields"].append({f: data(r, sel, f) for f in e['fields']} if alive else None)
            for k in sc.get('counts', []):
                snap["counts"][k] = count(r, k)
            for w in sc.get('watch', []):
                snap["watch"].append(watch_index(r, w))
            return snap

        trace = [snapshot()]
        for t in range(sc['ticks']):
            r.cmd('tick step 1')
            time.sleep(0.15)
            trace.append(snapshot())
        rec = dict(sc)
        rec['entity_id'] = first
        rec['trace'] = trace
        out.write(json.dumps(rec) + '\n')
        print(sc['name'], len(trace), trace[-1])
    r.cmd('kill @e[type=!player]')
    bot.close()
    out.close()


if __name__ == '__main__':
    main()
