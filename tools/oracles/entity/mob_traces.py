#!/usr/bin/env python3
"""Records mob physics, tick by tick, from a running vanilla server (RCON).

Each mob first waits in a glass pen until its idle time (noActionTime) passes 100 ticks, so that
it stops starting random walks. Then the pen goes away, the mob gets a motion, and the trace
starts. Only motion that the AI does not change is deterministic this way. Usage:
    mob_traces.py [--port 25681] [--password entitylab] [--out FILE]
The server is LAB_HOST (default x570). Run it under flock ~/.cache/coagulate/entity-lab/lab.lock. It uses x 590..640 only and kills only
its own tag. The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from traces import Rcon, vec

BX, BY, BZ = 600, -60, 0
TAG = 'mobprobe'

SCENARIOS = [
    {"name": "pig_slide_flat", "blocks": [], "motion": [0.4, 0.0, 0.1], "ticks": 30},
    {"name": "pig_jump_motion", "blocks": [], "motion": [0.2, 0.5, -0.05], "ticks": 30},
    {"name": "pig_on_ice", "blocks": [[x, -1, z, "minecraft:ice"] for x in range(-2, 14) for z in range(-2, 3)], "motion": [0.6, 0.0, 0.0], "ticks": 40},
    {"name": "pig_step_slab", "blocks": [[x, 0, z, "minecraft:stone_slab[type=bottom]"] for x in range(2, 6) for z in range(-1, 2)], "motion": [0.5, 0.0, 0.0], "ticks": 30},
    {"name": "pig_into_wall", "blocks": [[3, y, z, "minecraft:stone"] for y in (0, 1) for z in range(-2, 3)], "motion": [0.5, 0.1, 0.02], "ticks": 30},
    {"name": "pig_off_ledge", "blocks": [[x, y, z, "minecraft:stone"] for x in range(-1, 2) for z in range(-1, 2) for y in range(0, 6)], "base_y": 6, "motion": [0.35, 0.0, 0.0], "ticks": 30},
    {"name": "cow_slide_flat", "entity": "cow", "blocks": [], "motion": [0.4, 0.0, -0.1], "ticks": 30},
    {"name": "sheep_jump_motion", "entity": "sheep", "blocks": [], "motion": [0.1, 0.45, 0.2], "ticks": 30},
    {"name": "chicken_off_ledge", "entity": "chicken", "blocks": [[x, y, z, "minecraft:stone"] for x in range(-1, 2) for z in range(-1, 2) for y in range(0, 6)], "base_y": 6, "motion": [0.3, 0.0, 0.0], "ticks": 40},
    {"name": "zombie_step_slab", "entity": "zombie", "nbt": "IsBaby:0b,equipment:{head:{id:\"minecraft:leather_helmet\",count:1}},", "blocks": [[x, 0, z, "minecraft:stone_slab[type=bottom]"] for x in range(2, 6) for z in range(-1, 2)], "motion": [0.5, 0.0, 0.0], "ticks": 30},
    {"name": "skeleton_into_wall", "entity": "skeleton", "nbt": "equipment:{head:{id:\"minecraft:leather_helmet\",count:1}},", "blocks": [[3, y, z, "minecraft:stone"] for y in (0, 1) for z in range(-2, 3)], "motion": [0.5, 0.1, 0.02], "ticks": 30},
    {"name": "creeper_on_ice", "entity": "creeper", "blocks": [[x, -1, z, "minecraft:ice"] for x in range(-2, 14) for z in range(-2, 3)], "motion": [0.6, 0.0, 0.0], "ticks": 40},
    {"name": "creeper_fuse", "entity": "creeper", "nbt": "NoAI:1b,ignited:1b,", "blocks": [], "motion": [0.0, 0.0, 0.0], "ticks": 40, "nopen": True},
]

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/mob_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', f'forceload add {BX - 16} {BZ - 16} {BX + 32} {BZ + 16}']:
        r.cmd(c)
    out = open(args.out, 'w')
    a2 = os.environ.get('ONLY')
    for sc in SCENARIOS:
        if a2 and sc['name'] != a2:
            continue
        r.cmd(f'kill @e[tag={TAG}]')
        r.cmd(f'fill {BX - 8} {BY} {BZ - 8} {BX + 24} {BY + 12} {BZ + 8} air')
        r.cmd(f'fill {BX - 8} {BY - 3} {BZ - 8} {BX + 24} {BY - 2} {BZ + 8} dirt')
        r.cmd(f'fill {BX - 8} {BY - 1} {BZ - 8} {BX + 24} {BY - 1} {BZ + 8} grass_block')
        blocks = [[BX + b[0], BY + b[1], BZ + b[2], b[3]] for b in sc['blocks']]
        for b in blocks:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        y0 = BY + sc.get('base_y', 0)
        k = sc.get('pen', 1)
        pen = [] if sc.get('nopen') else [(BX + dx, y0 + dy, BZ + dz) for dx in range(-k, k + 1) for dz in range(-k, k + 1) if max(abs(dx), abs(dz)) == k for dy in (0, 1, 2)]
        if sc.get('roof'):
            pen += [(BX + dx, y0 + 2, BZ + dz) for dx in range(-k + 1, k) for dz in range(-k + 1, k)]
        for p in pen:
            r.cmd(f'setblock {p[0]} {p[1]} {p[2]} glass strict')
        kind = sc.get('entity', 'pig')
        r.cmd(f'summon {kind} {BX + 0.5} {y0} {BZ + 0.5} {{{sc.get("nbt", "")}Tags:["{TAG}"]}}')
        if not sc.get('nopen'):
            r.cmd(f"tick step {sc.get('wait', 110)}")
            time.sleep(8.0 * sc.get('wait', 110) / 110)
        for p in pen:
            r.cmd(f'setblock {p[0]} {p[1]} {p[2]} air strict')
        for b in blocks:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        m = sc['motion']
        if not sc.get('nopen'):
            r.cmd(f'data merge entity @e[tag={TAG},limit=1] {{Motion:[{m[0]}d,{m[1]}d,{m[2]}d]}}')
        sel = f'@e[tag={TAG},limit=1]'
        start = {"pos": vec(r.cmd(f'data get entity {sel} Pos')), "motion": vec(r.cmd(f'data get entity {sel} Motion')),
                 "on_ground": r.cmd(f'data get entity {sel} OnGround').strip().endswith('1b')}
        ticks = []
        for t in range(sc['ticks']):
            r.cmd('tick step 1')
            time.sleep(0.12)
            pos = vec(r.cmd(f'data get entity {sel} Pos'))
            mot = vec(r.cmd(f'data get entity {sel} Motion'))
            og = r.cmd(f'data get entity {sel} OnGround').strip().endswith('1b')
            hp = re.findall(r'(-?[0-9.]+)f', r.cmd(f'data get entity {sel} Health'))
            if pos is None:
                break
            ticks.append({"pos": pos, "motion": mot, "on_ground": og, "health": float(hp[0]) if hp else None})
        r.cmd(f'kill @e[tag={TAG}]')
        sc2 = dict(sc)
        sc2['blocks'] = blocks
        sc2['start'] = start
        sc2['trace'] = ticks
        out.write(json.dumps(sc2) + '\n')
        print(sc['name'], len(ticks), start)
    r.cmd(f'fill {BX - 8} {BY} {BZ - 8} {BX + 24} {BY + 12} {BZ + 8} air')
    out.close()

if __name__ == '__main__':
    main()
