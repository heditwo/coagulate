#!/usr/bin/env python3
"""Records wither behaviour from the vanilla lab server, for wither_golden_tests.blood in
pkg/entity.

Scenarios:
- wither_charging: a wither summoned with Invul:220 and Health:100f falls and charges. Each tick
  has Pos, Motion, OnGround, Health and Invul, up to the end of the charge (the explosion). The
  charge has no random parts, so the trace is deterministic. Mob griefing is off for the run.
- wither_noai: a wither summoned with NoAI:1b and Invul:100: the NBT after summon and after
  5 ticks (customServerAiStep does not run without AI, so Invul stays).

It uses x 590..640 only and kills only its own tag. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 wither_traces.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/26.4.1/.
"""
import argparse, json, os, re, time

if __package__:
    from .traces import Rcon, vec
else:
    from traces import Rcon, vec

BX, BY, BZ = 600, -60, 0
TAG = 'witherprobe'
SEL = f'@e[tag={TAG},limit=1]'


def num(text, suffix):
    m = re.findall(r'(-?[0-9.]+(?:E-?[0-9]+)?)' + suffix, text)
    return float(m[0]) if m else None


def state(r):
    pos = vec(r.cmd(f'data get entity {SEL} Pos'))
    if pos is None:
        return None
    return {
        "pos": pos,
        "motion": vec(r.cmd(f'data get entity {SEL} Motion')),
        "on_ground": r.cmd(f'data get entity {SEL} OnGround').strip().endswith('1b'),
        "health": num(r.cmd(f'data get entity {SEL} Health'), 'f'),
        "invul": int(num(r.cmd(f'data get entity {SEL} Invul'), '') or 0),
    }


def reset(r):
    r.cmd(f'kill @e[tag={TAG}]')
    r.cmd(f'fill {BX - 8} {BY} {BZ - 8} {BX + 24} {BY + 20} {BZ + 8} air')
    r.cmd(f'fill {BX - 8} {BY - 3} {BZ - 8} {BX + 24} {BY - 2} {BZ + 8} dirt')
    r.cmd(f'fill {BX - 8} {BY - 1} {BZ - 8} {BX + 24} {BY - 1} {BZ + 8} grass_block')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/wither_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', 'gamerule mob_griefing false', f'forceload add {BX - 16} {BZ - 16} {BX + 32} {BZ + 16}']:
        print(c, r.cmd(c))
    out = open(args.out, 'w')

    reset(r)
    start = [BX + 0.5, BY + 12.0, BZ + 0.5]
    print(r.cmd(f'summon wither {start[0]} {start[1]} {start[2]} {{Invul:220,Health:100.0f,Rotation:[0.0f,0.0f],Tags:["{TAG}"]}}'))
    first = state(r)
    ticks = []
    for t in range(220):
        r.cmd('tick step 1')
        time.sleep(0.12)
        s = state(r)
        if s is None:
            break
        ticks.append(s)
    r.cmd(f'kill @e[tag={TAG}]')
    out.write(json.dumps({"name": "wither_charging", "start": first, "trace": ticks}) + '\n')
    print('wither_charging', len(ticks), ticks[-1] if ticks else None)

    reset(r)
    print(r.cmd(f'summon wither {BX + 0.5} {BY} {BZ + 0.5} {{NoAI:1b,Invul:100,Rotation:[0.0f,0.0f],Tags:["{TAG}"]}}'))
    marker = 'has the following entity data: '
    before = r.cmd(f'data get entity {SEL}').split(marker, 1)[-1]
    r.cmd('tick step 5')
    time.sleep(0.8)
    after = r.cmd(f'data get entity {SEL}').split(marker, 1)[-1]
    r.cmd(f'kill @e[tag={TAG}]')
    out.write(json.dumps({"name": "wither_noai", "snbt": before, "after": after}) + '\n')
    print('wither_noai', before)
    print('after', after)

    reset(r)
    r.cmd('gamerule mob_griefing true')
    out.close()


if __name__ == '__main__':
    main()
