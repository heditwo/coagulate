#!/usr/bin/env python3
"""Records water, flying and hostile mob physics, tick by tick, from a running vanilla server (RCON).

The method is the one of mob_traces.py: each mob waits in a glass pen until its idle time passes
100 ticks, so that it stops starting random walks and swims. Then the pen goes away (water comes
back in water scenarios), the mob gets a motion, and the trace starts. Only scenarios whose AI
does not draw random movement after the wait are here (fish, guardians and dolphins in water,
turtles, blazes and parrots on land, resting bats). Usage:
    air_traces.py [--port 25681] [--password entitylab] [--out FILE]
With SET=hostile it records the hostile set (drowned, witch, zombie villager, spider jockey) under
a stone ceiling, with the time of day; write it to hostile_traces.jsonl.
The server is LAB_HOST (default x570). Run it under flock ~/.cache/coagulate/entity-lab/lab.lock. It
uses x 650..690 only and kills only its own tag. The output is vanilla behaviour: keep it in
~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, re, time
if __package__:
    from .traces import Rcon, vec
else:
    from traces import Rcon, vec

BX, BY, BZ = 660, -60, 0
TAG = os.environ.get('TRACE_TAG', 'airprobe')

POOL = [-5, 0, -5, 15, 5, 5]

HOSTILE = [
    {"name": "drowned_water_sink", "entity": "drowned", "water": True, "pool": [-7, 0, -7, 12, 6, 7], "base_y": 2, "roof": True, "wait": 400, "motion": [0.2, 0.1, -0.1], "ticks": 40},
    {"name": "witch_slide", "entity": "witch", "motion": [0.4, 0.0, 0.1], "ticks": 30},
    {"name": "witch_jump", "entity": "witch", "motion": [0.1, 0.5, -0.1], "ticks": 30},
    {"name": "zombie_villager_slide", "entity": "zombie_villager", "nbt": "IsBaby:0b,", "motion": [0.4, 0.0, -0.1], "ticks": 30},
    {"name": "spider_jockey_rider", "entity": "spider", "nopen": True, "nbt": "NoAI:1b,Passengers:[{id:\"minecraft:skeleton\",Tags:[\"airprobe_rider\"]}],", "rider": True, "motion": [0.0, 0.0, 0.0], "ticks": 20},
]

SCENARIOS = [
    {"name": "cod_water_motion", "entity": "cod", "water": True, "base_y": 2, "roof": True, "wait": 400, "motion": [0.3, 0.05, 0.1], "ticks": 40},
    {"name": "pufferfish_water_motion", "entity": "pufferfish", "water": True, "base_y": 2, "roof": True, "wait": 400, "motion": [0.2, -0.1, 0.0], "ticks": 40},
    {"name": "tropical_fish_water_rise", "entity": "tropical_fish", "water": True, "base_y": 1, "roof": True, "wait": 400, "motion": [0.0, 0.3, 0.2], "ticks": 40},
    {"name": "guardian_water_motion", "entity": "guardian", "water": True, "base_y": 2, "roof": True, "wait": 400, "motion": [0.4, 0.0, -0.1], "ticks": 40},
    {"name": "dolphin_water_motion", "entity": "dolphin", "water": True, "base_y": 1, "roof": True, "wait": 400, "motion": [0.5, 0.0, 0.0], "ticks": 40},
    {"name": "squid_water_still", "entity": "squid", "water": True, "base_y": 2, "roof": True, "motion": [0.0, 0.0, 0.0], "ticks": 30},
    {"name": "turtle_slide", "entity": "turtle", "pen": 2, "motion": [0.4, 0.0, 0.1], "ticks": 30},
    {"name": "blaze_jump", "entity": "blaze", "motion": [0.2, 0.6, 0.0], "ticks": 40},
    {"name": "parrot_jump", "entity": "parrot", "roof": True, "wait": 400, "motion": [0.1, 0.5, -0.2], "ticks": 40},
    {"name": "bat_resting", "entity": "bat", "nbt": "BatFlags:1b,", "nopen": True, "base_y": 3, "blocks": [[0, 4, 0, "minecraft:stone"]], "motion": [0.0, 0.0, 0.0], "ticks": 20},
]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/scratch/air_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', f'forceload add {BX - 16} {BZ - 16} {BX + 32} {BZ + 16}']:
        r.cmd(c)
    out = open(args.out, 'w')
    only = os.environ.get('ONLY')
    for sc in (HOSTILE if os.environ.get('SET') == 'hostile' else SCENARIOS):
        if only and sc['name'] != only:
            continue
        r.cmd(f'kill @e[tag={TAG}]')
        r.cmd(f'kill @e[tag={TAG}_rider]')
        r.cmd(f'kill @e[type=item,x={BX},y={BY},z={BZ},distance=..20]')
        r.cmd(f'fill {BX - 8} {BY} {BZ - 8} {BX + 24} {BY + 12} {BZ + 8} air')
        r.cmd(f'fill {BX - 8} {BY - 3} {BZ - 8} {BX + 24} {BY - 2} {BZ + 8} dirt')
        r.cmd(f'fill {BX - 8} {BY - 1} {BZ - 8} {BX + 24} {BY - 1} {BZ + 8} grass_block')
        blocks = [[BX + b[0], BY + b[1], BZ + b[2], b[3]] for b in sc.get('blocks', [])]
        if sc.get('water'):
            p = sc.get('pool', POOL)
            blocks = [[BX + x, BY + y, BZ + z, 'minecraft:water'] for x in range(p[0], p[3] + 1) for y in range(p[1], p[4] + 1) for z in range(p[2], p[5] + 1)] + blocks
            r.cmd(f'fill {BX + p[0] - 1} {BY + p[1]} {BZ + p[2] - 1} {BX + p[3] + 1} {BY + p[4]} {BZ + p[5] + 1} glass')
            r.cmd(f'fill {BX + p[0]} {BY + p[1]} {BZ + p[2]} {BX + p[3]} {BY + p[4]} {BZ + p[5]} water')
            blocks += [[BX + x, BY + y, BZ + z, 'minecraft:glass'] for y in range(p[1], p[4] + 1) for x in range(p[0] - 1, p[3] + 2) for z in range(p[2] - 1, p[5] + 2) if x in (p[0] - 1, p[3] + 1) or z in (p[2] - 1, p[5] + 1)]
        for b in sc.get('blocks', []):
            r.cmd(f'setblock {BX + b[0]} {BY + b[1]} {BZ + b[2]} {b[3]} strict')
        if os.environ.get('SET') == 'hostile':
            # A stone ceiling keeps the sun off, so undead mobs do not burn by day.
            r.cmd(f'fill {BX - 8} {BY + 9} {BZ - 8} {BX + 24} {BY + 9} {BZ + 8} stone')
            blocks += [[BX + x, BY + 9, BZ + z, 'minecraft:stone'] for x in range(-8, 25) for z in range(-8, 9)]
        y0 = BY + sc.get('base_y', 0)
        k = sc.get('pen', 1)
        pen = [] if sc.get('nopen') else [(BX + dx, y0 + dy, BZ + dz) for dx in range(-k, k + 1) for dz in range(-k, k + 1) if max(abs(dx), abs(dz)) == k for dy in (0, 1, 2)]
        if sc.get('water') and not sc.get('nopen'):
            pen += [(BX + dx, y0 - 1, BZ + dz) for dx in range(-k + 1, k) for dz in range(-k + 1, k)]
        if sc.get('roof') and not sc.get('nopen'):
            pen += [(BX + dx, y0 + 2, BZ + dz) for dx in range(-k + 1, k) for dz in range(-k + 1, k)]
        for q in pen:
            r.cmd(f'setblock {q[0]} {q[1]} {q[2]} glass strict')
        kind = sc.get('entity')
        r.cmd(f'summon {kind} {BX + 0.5} {y0} {BZ + 0.5} {{{sc.get("nbt", "")}Tags:["{TAG}"]}}')
        if not sc.get('nopen'):
            r.cmd(f"tick step {sc.get('wait', 110)}")
            time.sleep(8.0 * sc.get('wait', 110) / 110 + 1.0)
        restore = 'water' if sc.get('water') else 'air'
        for q in pen:
            r.cmd(f'setblock {q[0]} {q[1]} {q[2]} {restore} strict')
        m = sc['motion']
        sel = f'@e[tag={TAG},limit=1]'
        if not sc.get('nopen'):
            r.cmd(f'data merge entity {sel} {{Motion:[{m[0]}d,{m[1]}d,{m[2]}d]}}')
        day = re.findall(r'at (\d+) tick', r.cmd('time query day'))
        sc_day = int(day[0]) if day else -1
        start = {"day": sc_day, "pos": vec(r.cmd(f'data get entity {sel} Pos')), "motion": vec(r.cmd(f'data get entity {sel} Motion')),
                 "on_ground": r.cmd(f'data get entity {sel} OnGround').strip().endswith('1b')}
        ticks = []
        for _ in range(sc['ticks']):
            r.cmd('tick step 1')
            time.sleep(0.12)
            pos = vec(r.cmd(f'data get entity {sel} Pos'))
            mot = vec(r.cmd(f'data get entity {sel} Motion'))
            og = r.cmd(f'data get entity {sel} OnGround').strip().endswith('1b')
            hp = re.findall(r'(-?[0-9.]+)f', r.cmd(f'data get entity {sel} Health'))
            if pos is None:
                break
            row = {"pos": pos, "motion": mot, "on_ground": og, "health": float(hp[0]) if hp else None}
            if sc.get('rider'):
                row["rider_pos"] = vec(r.cmd(f'data get entity @e[tag={TAG}_rider,limit=1] Pos'))
            ticks.append(row)
        r.cmd(f'kill @e[tag={TAG}]')
        r.cmd(f'kill @e[type=item,x={BX},y={BY},z={BZ},distance=..20]')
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
