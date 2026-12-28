#!/usr/bin/env python3
"""Records the ConversionTracker timers of zombies and skeletons from a running vanilla server.

Each mob stands in a 1x1 pit with a stone roof (no sun, no escape): powder snow for the freezing
trackers, two water blocks for the drowning tracker. The tracker does not depend on the mob
random, so the AI stays on. The script reads the timers each tick at the start and around the
conversion, and the type of the mob (conversions keep the entity tags). Usage:
    conversion_traces.py [--port 25681] [--password entitylab] [--out FILE]
The server is LAB_HOST (default x570). Run it under flock ~/.cache/coagulate/entity-lab/lab.lock.
It uses x 860..880 only. The output is vanilla behaviour: keep it in
~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, re, time

if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

X, Y, Z = 860, -60, 0

# (name, entity, fill block, summon NBT, affliction key, conversion key, sampled ticks)
SCENARIOS = [
    ('zombie_freezes', 'zombie', 'powder_snow', 'FreezingTime:130', 'FreezingTime', 'FrostbiteConversionTime', list(range(0, 14)) + list(range(305, 316))),
    ('skeleton_freezes', 'skeleton', 'powder_snow', 'FreezingTime:130', 'FreezingTime', 'StrayConversionTime', list(range(0, 14)) + list(range(305, 316))),
    ('husk_freezes', 'husk', 'powder_snow', 'FreezingTime:136,FrostbiteConversionTime:-1', 'FreezingTime', 'FrostbiteConversionTime', list(range(0, 8)) + list(range(300, 310))),
    ('zombie_drowns', 'zombie', 'water', 'InWaterTime:590', 'InWaterTime', 'DrownedConversionTime', list(range(0, 14)) + list(range(305, 316))),
    ('piglin_zombifies', 'piglin', 'air', 'TimeInOverworld:295,IsBaby:0b', 'TimeInOverworld', 'TimeInOverworld', list(range(0, 10))),
    ('hoglin_zombifies', 'hoglin', 'air', 'TimeInOverworld:295,Age:0', 'TimeInOverworld', 'TimeInOverworld', list(range(0, 10))),
    ('immune_piglin_stays', 'piglin', 'air', 'TimeInOverworld:295,IsImmuneToZombification:1b,IsBaby:0b', 'TimeInOverworld', 'TimeInOverworld', list(range(0, 4))),
]


def number(text):
    m = re.search(r'data: (-?\d+)', text)
    return int(m.group(1)) if m else None


def game_time(r):
    return int(re.search(r'(-?\d+)', r.cmd('time query gametime').split('is', 1)[1]).group(1))


def step(r, n):
    before = game_time(r)
    r.cmd(f'tick step {n}')
    deadline = time.time() + 5.0 + n * 0.1
    while time.time() < deadline:
        if game_time(r) >= before + n:
            return
        time.sleep(0.02)
    raise RuntimeError('tick step did not finish')


def build(r, x, block):
    for dx in (-1, 0, 1):
        for dz in (-1, 0, 1):
            for dy in (0, 1, 2):
                inside = dx == 0 and dz == 0 and dy < 2
                fill = ('minecraft:' + block if block == 'powder_snow' and dy == 0 or block == 'water' else 'minecraft:air') if inside else ('minecraft:air' if block == 'clear' else 'minecraft:stone')
                r.cmd(f'setblock {x + dx} {Y + dy} {Z + dz} {fill}')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/conversion_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    r.cmd('tick freeze')
    r.cmd('forceload add 848 -16 896 16')
    rows = []
    for i, (name, kind, block, nbt, akey, ckey, ticks) in enumerate(SCENARIOS):
        x = X + 5 * i
        tag = f'cprobe{i}'
        r.cmd(f'kill @e[type=!player,x={x},y={Y},z={Z},distance=..4]')
        step(r, 25)
        build(r, x, block)
        body = f'{nbt},PersistenceRequired:1b,UUID:[I;0,0,7,{i + 1}],Tags:["{tag}"]'
        out = r.cmd(f'summon {kind} {x}.5 {Y} {Z}.5 {{{body}}}')
        if 'Summoned' not in out:
            print(name, 'summon failed:', out)
            continue
        samples = []
        now = 0
        for t in ticks:
            if t > now:
                step(r, t - now)
                now = t
            sel = f'@e[tag={tag},limit=1]'
            found = None
            for k in (kind, 'frostbite', 'stray', 'drowned', 'zombie', 'zombified_piglin', 'zoglin'):
                if 'passed' in r.cmd(f'execute if entity @e[tag={tag},type={k}]'):
                    found = k
                    break
            samples.append({'tick': t, 'type': found, 'affliction': number(r.cmd(f'data get entity {sel} {akey}')), 'conversion': number(r.cmd(f'data get entity {sel} {ckey}'))})
        rows.append({'case': name, 'entity': kind, 'block': block, 'nbt': nbt, 'affliction_key': akey, 'conversion_key': ckey, 'samples': samples})
        print(name, [s['type'] for s in samples][-3:])
        r.cmd(f'kill @e[tag={tag}]')
        build(r, x, 'clear')
    step(r, 25)
    with open(args.out, 'w') as f:
        for row in rows:
            f.write(json.dumps(row) + '\n')
    r.cmd('forceload remove 848 -16 896 16')
    print('cases', len(rows))


if __name__ == '__main__':
    main()
