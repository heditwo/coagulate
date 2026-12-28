#!/usr/bin/env python3
"""Records boats held by a leash knot, tick by tick, for leash_golden_tests.blood.

Each scenario summons a boat with a fixed UUID and a `leash` tag that points at an oak fence
(the knot is made on the first tick). The saved boat after each `/tick step 1` is the vanilla
leash physics: the elastic pull, its angular momentum, and the break at the snap distance.
Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 leash_traces.py
"""
import argparse, json, os, time
if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

def pool(x0, x1, z0, z1):
    return [[x, y, z, "minecraft:water"] for x in range(x0, x1) for z in range(z0, z1) for y in (-62, -61)]

SCENARIOS = [
    {"name": "water_pull", "blocks": pool(-3, 8, -4, 5) + [[9, -61, 1, "minecraft:stone"], [9, -60, 1, "minecraft:oak_fence"]], "fence": [9, -60, 1], "pos": [0.5, -61.4, 0.5], "ticks": 80},
    {"name": "land_pull_turns", "blocks": [[0, -60, 9, "minecraft:oak_fence"]], "fence": [0, -60, 9], "pos": [1.5, -60.0, 0.5], "ticks": 60},
    {"name": "snap_far", "blocks": [[0, -60, 0, "minecraft:oak_fence"]], "fence": [0, -60, 0], "pos": [7.5, -60.0, 10.5], "ticks": 4},
]

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/leash_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', 'forceload add -16 -16 16 16']:
        r.cmd(c)
    marker = 'has the following entity data: '
    out = open(args.out, 'w')
    for n, sc in enumerate(SCENARIOS):
        r.cmd('kill @e[type=!player]')
        r.cmd('fill -12 -60 -12 12 -50 12 air')
        r.cmd('fill -12 -63 -12 12 -62 12 dirt')
        r.cmd('fill -12 -61 -12 12 -61 12 grass_block')
        for b in sc['blocks']:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        r.cmd('tick step 2')
        time.sleep(0.3)
        r.cmd('kill @e[type=item]')
        f = sc['fence']
        p = sc['pos']
        r.cmd(f'summon oak_boat {p[0]} {p[1]} {p[2]} {{UUID:[I;7,7,7,{n}],Rotation:[0.0f,0.0f],leash:[I;{f[0]},{f[1]},{f[2]}],Tags:["lt"]}}')
        time.sleep(0.15)
        ticks = []
        items = 0
        for t in range(sc['ticks'] + 1):
            text = r.cmd('data get entity @e[tag=lt,limit=1]')
            if marker not in text:
                print('no data:', text)
                break
            ticks.append(text.split(marker, 1)[1])
            r.cmd('tick step 1')
            time.sleep(0.12)
        items = r.cmd('execute if entity @e[type=item,nbt={Item:{id:"minecraft:lead"}}]')
        out.write(json.dumps({'case': sc['name'], 'blocks': sc['blocks'], 'ticks': ticks, 'lead_dropped': 'passed' in items.lower()}) + '\n')
        print(sc['name'], len(ticks), items)
    r.cmd('kill @e[type=!player]')
    r.cmd('forceload remove -16 -16 16 16')
    out.close()

if __name__ == '__main__':
    main()
