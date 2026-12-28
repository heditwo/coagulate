#!/usr/bin/env python3
"""Records a vanilla villager that walks along a glass corridor to a composter (its job site),
tick by tick, for brain_golden_tests.blood in pkg/entity.

The villager starts with the composter as its potential job site (a Brain memory in the summon
NBT), so GoToPotentialJobSite sets the walk target on the first tick and the walk does not wait
for the POI scan, whose delay comes from randoms that vanilla does not repeat between runs.
Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 tools/oracles/entity/villager_trace.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, time

if __package__:
    from .traces import Rcon, vec
else:
    from traces import Rcon, vec

X, Y, Z = 292, -60, 70
LENGTH = 12
TAG = 'vtrace'

def blocks():
    out = []
    for dx in range(-2, LENGTH + 2):
        for dz in (-1, 1):
            out.append((X + dx, Y, Z + dz, 'minecraft:glass'))
            out.append((X + dx, Y + 1, Z + dz, 'minecraft:glass'))
    out.append((X - 2, Y, Z, 'minecraft:glass'))
    out.append((X - 2, Y + 1, Z, 'minecraft:glass'))
    out.append((X + LENGTH, Y, Z, 'minecraft:composter'))
    return out

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--ticks', type=int, default=200)
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/villager_trace.json'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule spawn_mobs false', 'forceload add 280 56 312 84', 'time set 2500']:
        r.cmd(c)
    r.cmd(f'kill @e[tag={TAG}]')
    r.cmd(f'fill {X - 3} {Y} {Z - 2} {X + LENGTH + 2} {Y + 2} {Z + 2} minecraft:air')
    r.cmd(f'fill {X - 3} {Y - 1} {Z - 2} {X + LENGTH + 2} {Y - 1} {Z + 2} minecraft:grass_block')
    for (x, y, z, b) in blocks():
        r.cmd(f'setblock {x} {y} {z} {b}')
    r.cmd('tick step 2')
    time.sleep(0.5)
    job = f'{{value:{{pos:[I;{X + LENGTH},{Y},{Z}],dimension:"minecraft:overworld"}}}}'
    r.cmd(f'summon villager {X + 0.5} {Y} {Z + 0.5} {{Tags:["{TAG}"],PersistenceRequired:1b,Rotation:[0.0f,0.0f],Brain:{{memories:{{"minecraft:potential_job_site":{job}}}}}}}')
    sel = f'@e[tag={TAG},limit=1]'
    trace = []
    for _ in range(args.ticks):
        r.cmd('tick step 1')
        time.sleep(0.06)
        pos = vec(r.cmd(f'data get entity {sel} Pos'))
        mot = vec(r.cmd(f'data get entity {sel} Motion'))
        og = r.cmd(f'data get entity {sel} OnGround').strip().endswith('1b')
        trace.append({"pos": pos, "motion": mot, "on_ground": og})
    brain = r.cmd(f'data get entity {sel} Brain')
    r.cmd(f'kill @e[tag={TAG}]')
    r.cmd(f'fill {X - 3} {Y} {Z - 2} {X + LENGTH + 2} {Y + 2} {Z + 2} minecraft:air')
    json.dump({"start": [X + 0.5, Y, Z + 0.5], "length": LENGTH, "trace": trace, "brain": brain}, open(args.out, 'w'))
    print(len(trace), brain[:200])

if __name__ == '__main__':
    main()
