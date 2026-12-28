#!/usr/bin/env python3
"""Records the physics of the land mob families, tick by tick, from a running vanilla server.

Each mob first waits in a glass pen until its idle time passes 100 ticks, so that it stops
starting random walks (the golem scenarios use a glass floor, where random walks find no
target). In water a mob keeps following an old path, so the skeleton horse waits with NoAI
on a glass floor and gets its AI back when the trace starts. Then the pen goes away (in a
pool the pen becomes the fluid again), the mob gets a motion, and the trace starts. Usage:
    land_traces.py [--port 25681] [--password entitylab] [--out FILE]
The server is LAB_HOST (default x570). Run it under flock ~/.cache/coagulate/entity-lab/lab.lock.
It uses x 732..764 only and kills only its own tag. The output is vanilla behaviour: keep it in
~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, re, time
if __package__:
    from .traces import Rcon, vec
else:
    from traces import Rcon, vec

BX, BY, BZ = 740, -60, 0
TAG = 'landprobe'


def pool(fluid, x0, x1, z0, z1, depth):
    """A pool of source blocks over the floor, with stone walls around it."""
    out = []
    for x in range(x0 - 1, x1 + 2):
        for z in range(z0 - 1, z1 + 2):
            for y in range(0, depth):
                edge = x in (x0 - 1, x1 + 1) or z in (z0 - 1, z1 + 1)
                out.append([x, y, z, "minecraft:stone" if edge else fluid])
    return out


GLASS_FLOOR = [[x, -1, z, "minecraft:glass"] for x in range(-3, 10) for z in range(-3, 4)]
WATER = pool("minecraft:water", -2, 6, -2, 2, 3)
LAVA = pool("minecraft:lava", -2, 6, -2, 2, 2)

SCENARIOS = [
    {"name": "wolf_slide_flat", "entity": "wolf", "blocks": [], "motion": [0.4, 0.0, 0.1], "ticks": 30},
    {"name": "cat_jump_motion", "entity": "cat", "blocks": [], "motion": [0.1, 0.45, 0.2], "ticks": 30},
    {"name": "ocelot_into_wall", "entity": "ocelot", "blocks": [[3, y, z, "minecraft:stone"] for y in (0, 1) for z in range(-2, 3)], "motion": [0.5, 0.1, 0.02], "ticks": 30},
    {"name": "rabbit_slide_flat", "entity": "rabbit", "blocks": [], "motion": [0.4, 0.0, -0.1], "ticks": 30},
    {"name": "rabbit_jump_motion", "entity": "rabbit", "blocks": [], "motion": [0.2, 0.5, 0.0], "ticks": 30},
    {"name": "fox_step_slab", "entity": "fox", "blocks": [[x, 0, z, "minecraft:stone_slab[type=bottom]"] for x in range(2, 6) for z in range(-1, 2)], "motion": [0.5, 0.0, 0.0], "ticks": 30},
    {"name": "polar_bear_slide", "entity": "polar_bear", "blocks": [], "motion": [0.4, 0.0, 0.1], "ticks": 30},
    {"name": "panda_jump_motion", "entity": "panda", "after": 'MainGene:"normal",HiddenGene:"normal"', "blocks": [], "motion": [0.2, 0.4, 0.1], "ticks": 30},
    {"name": "mooshroom_off_ledge", "entity": "mooshroom", "blocks": [[x, y, z, "minecraft:stone"] for x in range(-1, 2) for z in range(-1, 2) for y in range(0, 6)], "base_y": 6, "motion": [0.35, 0.0, 0.0], "ticks": 30},
    {"name": "horse_slide_flat", "entity": "horse", "blocks": [], "motion": [0.5, 0.0, 0.1], "ticks": 30, "pen": 2},
    {"name": "horse_step_block", "entity": "horse", "blocks": [[x, 0, z, "minecraft:stone"] for x in range(3, 7) for z in range(-2, 3)], "motion": [0.5, 0.0, 0.0], "ticks": 30, "pen": 2},
    {"name": "donkey_jump_motion", "entity": "donkey", "blocks": [], "motion": [0.1, 0.5, 0.2], "ticks": 30, "pen": 2},
    {"name": "mule_into_wall", "entity": "mule", "blocks": [[4, y, z, "minecraft:stone"] for y in (0, 1, 2) for z in range(-3, 4)], "motion": [0.6, 0.0, 0.0], "ticks": 30, "pen": 2},
    # A stone roof keeps the zombie horse out of the sun, where it burns at random times.
    {"name": "zombie_horse_slide", "entity": "zombie_horse", "blocks": [[x, 4, z, "minecraft:stone"] for x in range(-4, 6) for z in range(-4, 5)], "motion": [0.4, 0.0, -0.2], "ticks": 30, "pen": 2},
    {"name": "skeleton_horse_water", "entity": "skeleton_horse", "blocks": WATER + GLASS_FLOOR, "noai_wait": True, "motion": [0.3, 0.3, 0.0], "ticks": 40, "pen": 2},
    {"name": "llama_slide_flat", "entity": "llama", "blocks": [], "motion": [0.4, 0.0, 0.1], "ticks": 30},
    {"name": "trader_llama_jump", "entity": "trader_llama", "blocks": [], "motion": [0.0, 0.5, 0.3], "ticks": 30},
    {"name": "strider_on_lava", "entity": "strider", "blocks": LAVA, "motion": [0.3, 0.0, 0.1], "ticks": 40},
    {"name": "strider_jump_on_lava", "entity": "strider", "blocks": LAVA, "motion": [0.1, 0.6, 0.0], "ticks": 40},
    {"name": "strider_slide_land", "entity": "strider", "blocks": [], "motion": [0.4, 0.0, 0.1], "ticks": 30},
    {"name": "iron_golem_glass", "entity": "iron_golem", "blocks": GLASS_FLOOR, "motion": [0.5, 0.0, 0.1], "ticks": 30, "pen": 2},
    {"name": "iron_golem_step_block", "entity": "iron_golem", "blocks": GLASS_FLOOR + [[x, 0, z, "minecraft:stone"] for x in range(3, 7) for z in range(-2, 3)], "motion": [0.5, 0.0, 0.0], "ticks": 30, "pen": 2},
    {"name": "snow_golem_trail", "entity": "snow_golem", "blocks": [], "motion": [0.3, 0.0, 0.05], "ticks": 30},
]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/scratch/land_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', f'forceload add {BX - 8} {BZ - 16} {BX + 24} {BZ + 16}']:
        r.cmd(c)
    out = open(args.out, 'w')
    only = os.environ.get('ONLY')
    sel = f'@e[tag={TAG},limit=1]'
    for sc in SCENARIOS:
        if only and sc['name'] != only:
            continue
        r.cmd(f'kill @e[tag={TAG}]')
        r.cmd(f'fill {BX - 8} {BY} {BZ - 8} {BX + 24} {BY + 12} {BZ + 8} air')
        r.cmd(f'fill {BX - 8} {BY - 3} {BZ - 8} {BX + 24} {BY - 2} {BZ + 8} dirt')
        r.cmd(f'fill {BX - 8} {BY - 1} {BZ - 8} {BX + 24} {BY - 1} {BZ + 8} grass_block')
        r.cmd(f'kill @e[type=item,x={BX},y={BY},z={BZ},distance=..30]')
        blocks = [[BX + b[0], BY + b[1], BZ + b[2], b[3]] for b in sc['blocks']]
        for b in blocks:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        y0 = BY + sc.get('base_y', 0)
        k = sc.get('pen', 1)
        pen = [(BX + dx, y0 + dy, BZ + dz) for dx in range(-k, k + 1) for dz in range(-k, k + 1) if max(abs(dx), abs(dz)) == k for dy in (0, 1, 2)]
        for p in pen:
            r.cmd(f'setblock {p[0]} {p[1]} {p[2]} glass strict')
        noai = 'NoAI:1b,' if sc.get('noai_wait') else ''
        r.cmd(f'summon {sc["entity"]} {BX + 0.5} {y0} {BZ + 0.5} {{{noai}Tags:["{TAG}"]}}')
        if sc.get('after'):
            r.cmd(f'data merge entity {sel} {{{sc["after"]}}}')
        r.cmd(f"tick step {sc.get('wait', 110)}")
        time.sleep(8.0 * sc.get('wait', 110) / 110)
        for p in pen:
            # Inside a pool the pen becomes the fluid again; the pool walls stay stone.
            orig = next((b[3] for b in blocks if (b[0], b[1], b[2]) == p), None)
            state = orig if orig else 'air'
            r.cmd(f'setblock {p[0]} {p[1]} {p[2]} {state} strict')
        for b in blocks:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        m = sc['motion']
        if sc.get('noai_wait'):
            r.cmd(f'data merge entity {sel} {{NoAI:0b}}')
        r.cmd(f'data merge entity {sel} {{Motion:[{m[0]}d,{m[1]}d,{m[2]}d]}}')
        hp0 = re.findall(r'(-?[0-9.]+)f', r.cmd(f'data get entity {sel} Health'))
        start = {"pos": vec(r.cmd(f'data get entity {sel} Pos')), "motion": vec(r.cmd(f'data get entity {sel} Motion')),
                 "on_ground": r.cmd(f'data get entity {sel} OnGround').strip().endswith('1b'),
                 "health": float(hp0[0]) if hp0 else None}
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
        sc2 = {k2: v for k2, v in sc.items() if k2 != 'blocks'}
        sc2['blocks'] = blocks
        sc2['start'] = start
        sc2['trace'] = ticks
        out.write(json.dumps(sc2) + '\n')
        out.flush()
        print(sc['name'], len(ticks), start, flush=True)
    r.cmd(f'fill {BX - 8} {BY} {BZ - 8} {BX + 24} {BY + 12} {BZ + 8} air')
    r.cmd(f'kill @e[type=item,x={BX},y={BY},z={BZ},distance=..30]')
    out.close()


if __name__ == '__main__':
    main()
