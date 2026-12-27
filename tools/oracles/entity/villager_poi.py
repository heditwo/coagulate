#!/usr/bin/env python3
"""Records how a vanilla villager claims points of interest, for brain_golden_tests.blood in
pkg/entity.

A villager (tag "vpoi") stands in a glass pen at x 300 with a composter, a bed and a bell. The
script steps the frozen lab server and keeps the villager's Brain memories, VillagerData and
the saved NBT after each step block. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 tools/oracles/entity/villager_poi.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from traces import Rcon  # noqa: E402

X, Y, Z = 300, -60, 0

def blocks():
    out = []
    for dx in range(-6, 7):
        for dz in range(-6, 7):
            if abs(dx) == 6 or abs(dz) == 6:
                out.append((X + dx, Y, Z + dz, 'minecraft:glass'))
                out.append((X + dx, Y + 1, Z + dz, 'minecraft:glass'))
    out.append((X + 3, Y, Z, 'minecraft:composter'))
    out.append((X - 3, Y, Z + 3, 'minecraft:white_bed[part=foot,facing=south]'))
    out.append((X - 3, Y, Z + 4, 'minecraft:white_bed[part=head,facing=south]'))
    out.append((X, Y, Z - 4, 'minecraft:bell[attachment=floor,facing=north]'))
    return out

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/villager_poi.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule spawn_mobs false', 'forceload add 288 -16 316 16', 'time set 2500']:
        r.cmd(c)
    r.cmd('kill @e[tag=vpoi]')
    r.cmd(f'fill {X - 7} {Y} {Z - 7} {X + 7} {Y + 2} {Z + 7} minecraft:air')
    for (x, y, z, b) in blocks():
        r.cmd(f'setblock {x} {y} {z} {b}')
    r.cmd('tick step 5')
    time.sleep(1.0)
    r.cmd(f'summon villager {X + 0.5} {Y} {Z + 0.5} {{Tags:["vpoi"],PersistenceRequired:1b}}')
    out = open(args.out, 'w')
    marker = 'has the following entity data: '
    for step in range(30):
        # A step command runs its ticks at the tick rate and returns at once.
        r.cmd('tick step 20')
        time.sleep(1.5)
        brain = r.cmd('data get entity @e[tag=vpoi,limit=1] Brain')
        data = r.cmd('data get entity @e[tag=vpoi,limit=1] VillagerData')
        rec = {"tick": (step + 1) * 20,
               "brain": brain.split(marker, 1)[1] if marker in brain else brain,
               "villager_data": data.split(marker, 1)[1] if marker in data else data}
        out.write(json.dumps(rec) + '\n')
        print(rec["tick"], rec["villager_data"], rec["brain"][:200])
    full = r.cmd('data get entity @e[tag=vpoi,limit=1]')
    out.write(json.dumps({"final": full.split(marker, 1)[1] if marker in full else full}) + '\n')
    r.cmd('kill @e[tag=vpoi]')
    r.cmd(f'fill {X - 7} {Y} {Z - 7} {X + 7} {Y + 2} {Z + 7} minecraft:air')
    out.close()

if __name__ == '__main__':
    main()
