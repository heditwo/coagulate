#!/usr/bin/env python3
"""Records a warden with AI that hears a pig get hurt, for warden_golden_tests.blood.

A NoAI pig stands 4 blocks from a warden on a stone floor at x 750; the pig takes damage on
tick 1 (an entity_damage game event). The warden's saved anger and listener after each tick
do not depend on the random. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 warden_hears.py
"""
import argparse, json, os, time
if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

TICKS = 200

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/warden_hears.jsonl'))
    a.add_argument('--runs', type=int, default=2)
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    r.cmd('tick freeze')
    r.cmd('forceload add 730 -20 770 20')
    r.cmd('fill 735 -62 -15 765 -62 15 minecraft:stone')
    r.cmd('fill 735 -61 -15 765 -50 15 minecraft:air')
    out = open(args.out, 'w')
    marker = 'has the following entity data: '
    for run in range(args.runs):
        r.cmd('kill @e[tag=wh]')
        r.cmd('tick step 25')
        time.sleep(1.5)
        r.cmd(f'summon pig 754.5 -61.0 0.5 {{NoAI:1b,Silent:1b,Tags:["wh","whpig"],UUID:[I;11,22,33,{40 + run}]}}')
        r.cmd(f'summon warden 750.5 -61.0 0.5 {{Silent:1b,Rotation:[0.0f,0.0f],Tags:["wh","whw"],UUID:[I;55,66,77,{80 + run}],Brain:{{memories:{{"minecraft:dig_cooldown":{{value:{{}},ttl:100000L}}}}}}}}')
        time.sleep(0.15)
        ticks = []
        for t in range(TICKS + 1):
            if t == 1:
                r.cmd('damage @e[tag=whpig,limit=1] 0.5 minecraft:generic')
            text = r.cmd('data get entity @e[tag=whw,limit=1]')
            if marker not in text:
                print('no data:', text)
                break
            ticks.append(text.split(marker, 1)[1])
            r.cmd('tick step 1')
            time.sleep(0.12)
        out.write(json.dumps({'case': f'hears_{run}', 'ticks': ticks}) + '\n')
        print('run', run, len(ticks))
    r.cmd('kill @e[tag=wh]')
    r.cmd('forceload remove 730 -20 770 20')
    out.close()

if __name__ == '__main__':
    main()
