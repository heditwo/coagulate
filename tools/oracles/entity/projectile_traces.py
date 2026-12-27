#!/usr/bin/env python3
"""Records falling blocks, primed TNT, experience orbs and projectiles tick by tick from a
running vanilla server (RCON), for projectile_golden_tests.blood.

The server must use a flat world with the default layers. The scenarios use x 290..312 only and
tag their entities "plab". Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 projectile_traces.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from traces import Rcon, vec  # noqa: E402

X = 300

def ent(kind, pos, motion=(0.0, 0.0, 0.0), probe=False, nbt=''):
    return {"entity": kind, "pos": list(pos), "motion": list(motion), "probe": probe, "nbt": nbt}

def platform(y, x0, x1, z0, z1, block="minecraft:obsidian"):
    return [[x, y, z, block] for x in range(x0, x1 + 1) for z in range(z0, z1 + 1)]

SCENARIOS = [
    {"name": "falling_sand_land", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("falling_block", (X + 0.5, -55.0, 0.5), (0.05, 0.0, 0.02), True, 'BlockState:"minecraft:sand"')]},
    {"name": "falling_gravel_on_torch", "blocks": [[X, -60, 0, "minecraft:torch"]], "ticks": 40, "check": [],
     "entities": [ent("falling_block", (X + 0.5, -56.0, 0.5), (0.0, 0.0, 0.0), True, 'BlockState:"minecraft:gravel"')]},
    {"name": "falling_anvil_into_wall", "blocks": [[X + 2, y, 0, "minecraft:stone"] for y in range(-60, -54)], "ticks": 40, "check": [],
     "entities": [ent("falling_block", (X + 0.5, -55.0, 0.5), (0.3, 0.2, 0.0), True, 'BlockState:{id:"minecraft:anvil",properties:{facing:"east"}}')]},
    {"name": "tnt_bounce", "blocks": [], "ticks": 40, "check": ["fuse"],
     "entities": [ent("tnt", (X + 0.5, -58.0, 0.5), (0.1, 0.3, -0.05), True, 'fuse:30s')]},
    {"name": "tnt_knockback", "blocks": platform(-41, X - 4, X + 6, -4, 4), "ticks": 50, "check": ["fuse"],
     "entities": [ent("tnt", (X + 0.5, -40.0, 0.5), (0.0, 0.0, 0.0), False, 'fuse:10s'),
                  ent("tnt", (X + 2.5, -40.0, 0.8), (0.0, 0.0, 0.0), True, 'fuse:200s')]},
    {"name": "tnt_knockback_snowball", "blocks": platform(-41, X - 4, X + 6, -4, 4), "ticks": 30, "check": [],
     "entities": [ent("tnt", (X + 0.5, -40.0, 0.5), (0.0, 0.0, 0.0), False, 'fuse:5s'),
                  ent("snowball", (X + 1.5, -39.0, -1.5), (0.0, 0.0, 0.0), True, 'NoGravity:1b')]},
    {"name": "xp_orb_bounce", "blocks": [[x, -61, z, "minecraft:ice"] for x in range(X - 2, X + 8) for z in range(-2, 3)], "ticks": 60, "check": ["Count"],
     "entities": [ent("experience_orb", (X + 0.5, -57.0, 0.5), (0.15, 0.1, 0.02), True, 'Value:5s')]},
    {"name": "xp_orb_merge", "blocks": [], "ticks": 30, "check": ["Count"],
     "entities": [ent("experience_orb", (X + 0.5, -60.0, 0.5), (0.0, 0.0, 0.0), True, 'Value:3s'),
                  {"entity": "marker", "pos": [X + 5.5, -60.0, 5.5], "motion": [0, 0, 0], "probe": False, "nbt": "", "repeat": 39},
                  ent("experience_orb", (X + 0.9, -60.0, 0.6), (0.0, 0.0, 0.0), False, 'Value:3s')]},
    {"name": "xp_orb_water", "blocks": [[x, y, z, "minecraft:water"] for x in range(X - 2, X + 3) for z in range(-2, 3) for y in (-61, -60, -59)], "ticks": 60, "check": [],
     "entities": [ent("experience_orb", (X + 0.5, -56.0, 0.5), (0.05, 0.0, 0.0), True, 'Value:7s')]},
    {"name": "snowball_arc", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("snowball", (X + 0.5, -58.0, 0.5), (0.4, 0.3, 0.1), True)]},
    {"name": "snowball_hits_tnt", "blocks": [], "ticks": 30, "check": [],
     "entities": [ent("tnt", (X + 4.5, -59.0, 0.5), (0.0, 0.0, 0.0), False, 'fuse:500s,NoGravity:1b'),
                  ent("snowball", (X + 0.5, -58.6, 0.5), (0.6, 0.0, 0.0), True)]},
    {"name": "egg_into_wall", "blocks": [[X + 4, y, z, "minecraft:stone"] for y in range(-60, -55) for z in range(-2, 3)], "ticks": 30, "check": [],
     "entities": [ent("egg", (X + 0.5, -58.0, 0.5), (0.7, 0.1, 0.05), True)]},
    {"name": "pearl_into_water", "blocks": [[x, y, z, "minecraft:water"] for x in range(X, X + 8) for z in range(-2, 3) for y in (-61, -60)], "ticks": 40, "check": [],
     "entities": [ent("ender_pearl", (X + 0.5, -57.0, 0.5), (0.5, 0.1, 0.0), True)]},
    {"name": "xp_bottle_arc", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("experience_bottle", (X + 0.5, -58.0, 0.5), (0.3, 0.5, -0.1), True)]},
    {"name": "splash_potion_arc", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("splash_potion", (X + 0.5, -58.0, 0.5), (-0.2, 0.4, 0.3), True)]},
    {"name": "arrow_into_ground", "blocks": [], "ticks": 40, "check": ["inGround"],
     "entities": [ent("arrow", (X + 0.5, -57.0, 0.5), (0.9, 0.2, 0.15), True)]},
    {"name": "arrow_into_wall", "blocks": [[X + 5, y, z, "minecraft:stone"] for y in range(-60, -54) for z in range(-2, 3)], "ticks": 30, "check": ["inGround"],
     "entities": [ent("arrow", (X + 0.5, -57.5, 0.3), (1.3, 0.05, 0.0), True)]},
    {"name": "arrow_onto_slab", "blocks": [[x, -60, z, "minecraft:stone_slab[type=bottom]"] for x in range(X, X + 6) for z in range(-1, 2)], "ticks": 30, "check": ["inGround"],
     "entities": [ent("arrow", (X + 0.5, -57.0, 0.5), (0.5, -0.3, 0.0), True)]},
    {"name": "arrow_hits_tnt", "blocks": [], "ticks": 30, "check": ["inGround"],
     "entities": [ent("tnt", (X + 4.5, -59.5, 0.5), (0.0, 0.0, 0.0), False, 'fuse:500s,NoGravity:1b'),
                  ent("arrow", (X + 0.5, -59.0, 0.5), (1.2, 0.0, 0.0), True)]},
    {"name": "arrow_into_water", "blocks": [[x, y, z, "minecraft:water"] for x in range(X, X + 10) for z in range(-2, 3) for y in (-61, -60, -59)], "ticks": 40, "check": ["inGround"],
     "entities": [ent("arrow", (X + 0.5, -57.0, 0.5), (0.8, -0.2, 0.0), True)]},
    {"name": "spectral_arrow_drop", "blocks": [], "ticks": 30, "check": ["inGround"],
     "entities": [ent("spectral_arrow", (X + 0.5, -45.0, 0.5), (0.0, 0.0, 0.0), True)]},
    {"name": "trident_into_water", "blocks": [[x, y, z, "minecraft:water"] for x in range(X, X + 10) for z in range(-2, 3) for y in (-61, -60, -59)], "ticks": 40, "check": ["inGround"],
     "entities": [ent("trident", (X + 0.5, -57.0, 0.5), (0.9, -0.1, 0.05), True)]},
    {"name": "furnace_cart_push", "blocks": [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(X - 2, X + 30)], "ticks": 60, "check": ["Fuel"],
     "entities": [ent("furnace_minecart", (X + 0.5, -60.0, 0.5), (0.0, 0.0, 0.0), True, 'Fuel:40s,PushX:1.0d,PushZ:0.0d')]},
    {"name": "furnace_cart_turn", "blocks": [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(X - 2, X + 4)] + [[X + 4, -60, 0, "minecraft:rail[shape=south_west]"]] + [[X + 4, -60, z, "minecraft:rail[shape=north_south]"] for z in range(1, 12)], "ticks": 60, "check": ["Fuel"],
     "entities": [ent("furnace_minecart", (X + 0.5, -60.0, 0.5), (0.1, 0.0, 0.0), True, 'Fuel:100s,PushX:0.6d,PushZ:0.1d')]},
    {"name": "furnace_cart_no_fuel", "blocks": [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(X - 2, X + 20)], "ticks": 30, "check": ["Fuel"],
     "entities": [ent("furnace_minecart", (X + 0.5, -60.0, 0.5), (0.3, 0.0, 0.0), True, 'PushX:1.0d,PushZ:0.0d')]},
    {"name": "tnt_cart_activator", "blocks": [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(X - 2, X + 3)] + [[X + 3, -61, 0, "minecraft:redstone_block"], [X + 3, -60, 0, "minecraft:activator_rail[shape=east_west,powered=true]"]] + [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(X + 4, X + 30)], "ticks": 120, "check": ["fuse"],
     "entities": [ent("tnt_minecart", (X + 0.5, -60.0, 0.5), (0.3, 0.0, 0.0), True)]},
    {"name": "tnt_cart_fall", "blocks": [], "ticks": 40, "check": ["fuse"],
     "entities": [ent("tnt_minecart", (X + 0.5, -54.0, 0.5), (0.0, 0.0, 0.0), True)]},
    {"name": "tnt_cart_wall", "blocks": [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(X - 2, X + 6)] + [[X + 6, y, 0, "minecraft:obsidian"] for y in (-60, -59)], "ticks": 40, "check": ["fuse"],
     "entities": [ent("tnt_minecart", (X + 0.5, -60.0, 0.5), (0.4, 0.0, 0.0), True)]},
    {"name": "hopper_cart_activator", "blocks": [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(X - 2, X + 3)] + [[X + 3, -61, 0, "minecraft:redstone_block"], [X + 3, -60, 0, "minecraft:activator_rail[shape=east_west,powered=true]"]] + [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(X + 4, X + 20)], "ticks": 40, "check": ["Enabled"],
     "entities": [ent("hopper_minecart", (X + 0.5, -60.0, 0.5), (0.3, 0.0, 0.0), True)]},
    {"name": "fireball_flight", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("fireball", (X + 0.5, -55.0, 0.5), (0.2, -0.1, 0.05), True, 'ExplosionPower:1b')]},
    {"name": "small_fireball_flight", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("small_fireball", (X + 0.5, -56.0, 0.5), (0.3, -0.15, 0.0), True)]},
    {"name": "dragon_fireball_flight", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("dragon_fireball", (X + 0.5, -56.0, 0.5), (0.1, -0.2, 0.1), True)]},
    {"name": "wither_skull_flight", "blocks": [[X + 6, y, z, "minecraft:stone"] for y in range(-60, -54) for z in range(-2, 3)], "ticks": 40, "check": [],
     "entities": [ent("wither_skull", (X + 0.5, -57.0, 0.5), (0.3, 0.0, 0.0), True, 'dangerous:1b')]},
    {"name": "wind_charge_flight", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("wind_charge", (X + 0.5, -56.0, 0.5), (0.4, -0.3, 0.1), True)]},
    {"name": "wind_charge_knockback", "blocks": [], "ticks": 40, "check": ["fuse"],
     "entities": [ent("tnt", (X + 3.5, -60.0, 0.5), (0.0, 0.0, 0.0), False, 'fuse:400s'), ent("wind_charge", (X + 3.5, -56.0, 0.9), (0.0, -0.5, 0.0), False), ent("tnt", (X + 4.5, -60.0, 1.5), (0.0, 0.0, 0.0), True, 'fuse:300s')]},
    {"name": "llama_spit_arc", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("llama_spit", (X + 0.5, -57.0, 0.5), (0.6, 0.3, -0.1), True)]},
    {"name": "shulker_bullet_drop", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("shulker_bullet", (X + 0.5, -56.5, 0.5), (0.05, 0.0, 0.0), True)]},
    {"name": "eye_of_ender_drift", "blocks": [], "ticks": 90, "check": [],
     "entities": [ent("eye_of_ender", (X + 0.5, -50.0, 0.5), (0.05, 0.02, 0.0), True)]},
    {"name": "firework_flight", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("firework_rocket", (X + 0.5, -60.0, 0.5), (0.01, 0.05, 0.0), True, 'LifeTime:25')]},
    {"name": "firework_under_roof", "blocks": [[X, -55, 0, "minecraft:stone"]], "ticks": 40, "check": [],
     "entities": [ent("firework_rocket", (X + 0.5, -60.0, 0.5), (0.02, 0.05, 0.0), True, 'LifeTime:30')]},
    {"name": "evoker_fangs_life", "blocks": [], "ticks": 40, "check": [],
     "entities": [ent("evoker_fangs", (X + 0.5, -60.0, 0.5), (0.0, 0.0, 0.0), True, 'Warmup:3')]},
    {"name": "cloud_shrink", "blocks": [], "ticks": 60, "check": [],
     "entities": [ent("area_effect_cloud", (X + 0.5, -60.0, 0.5), (0.0, 0.0, 0.0), True, 'Radius:2.0f,RadiusPerTick:-0.05f,WaitTime:5')]},
]

def check_value(r, key):
    t = r.cmd(f'data get entity @e[tag=pprobe,limit=1] {key}').strip()
    if 'has the following entity data:' not in t:
        return None
    v = t.split(':')[-1].strip()
    if v.endswith('b') or v.endswith('s'):
        v = v[:-1]
    try:
        return int(v)
    except ValueError:
        return None

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--only', default='')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/projectile_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'forceload add 272 -32 344 32']:
        r.cmd(c)
    out = open(args.out, 'w')
    area = f'x={X - 12},y=-64,z=-12,dx=44,dy=40,dz=24'
    for sc in SCENARIOS:
        if args.only and sc['name'] != args.only:
            continue
        r.cmd('kill @e[tag=plab]')
        r.cmd(f'kill @e[{area},type=item]')
        r.cmd(f'kill @e[{area},type=experience_orb]')
        r.cmd(f'kill @e[{area},type=chicken]')
        r.cmd(f'fill {X - 12} -60 -12 {X + 32} -36 12 air')
        r.cmd(f'fill {X - 12} -63 -12 {X + 32} -62 12 dirt')
        r.cmd(f'fill {X - 12} -61 -12 {X + 32} -61 12 grass_block')
        for b in sc['blocks']:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        r.cmd('tick step 2')
        time.sleep(0.3)
        for b in sc['blocks']:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        for e in sc['entities']:
            p, m = e['pos'], e['motion']
            tag = '"plab","pprobe"' if e['probe'] else '"plab"'
            extra = e['nbt'] + ',' if e['nbt'] else ''
            for _ in range(e.get('repeat', 1)):
                r.cmd(f'summon {e["entity"]} {p[0]} {p[1]} {p[2]} {{{extra}Motion:[{m[0]}d,{m[1]}d,{m[2]}d],Tags:[{tag}]}}')
        time.sleep(0.1)
        ticks = []
        removed_at = None
        for t in range(sc['ticks']):
            r.cmd('tick step 1')
            time.sleep(0.12)
            pos = vec(r.cmd('data get entity @e[tag=pprobe,limit=1] Pos'))
            if pos is None:
                removed_at = t
                break
            mot = vec(r.cmd('data get entity @e[tag=pprobe,limit=1] Motion'))
            og = r.cmd('data get entity @e[tag=pprobe,limit=1] OnGround').strip().endswith('1b')
            row = {"pos": pos, "motion": mot, "on_ground": og}
            for k in sc['check']:
                row[k] = check_value(r, k)
            ticks.append(row)
        sc2 = dict(sc)
        sc2['trace'] = ticks
        sc2['removed_at'] = removed_at
        out.write(json.dumps(sc2) + '\n')
        print(sc['name'], len(ticks), 'removed' if removed_at is not None else '')
    r.cmd('kill @e[tag=plab]')
    r.cmd(f'kill @e[{area},type=item]')
    r.cmd(f'kill @e[{area},type=experience_orb]')
    r.cmd(f'kill @e[{area},type=chicken]')
    out.close()

if __name__ == '__main__':
    main()
