#!/usr/bin/env python3
"""Records warden NBT from the lab vanilla server for warden_golden_tests.blood in pkg/entity.

Each case summons one NoAI warden (tag "wprobe") at x 700 on the frozen lab server and keeps the
output of /data get entity after 0..TICKS steps. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 warden_saves.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/26.4.1/.
"""
import argparse, json, os, time
if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

TICKS = 6
CASES = [
    ('plain', ''),
    ('anger', 'anger:{suspects:[{uuid:[I;1,2,3,4],anger:50},{uuid:[I;9,9,9,9],anger:3}]}'),
    ('brain', 'Brain:{memories:{"minecraft:sniff_cooldown":{value:{},ttl:50L},"minecraft:dig_cooldown":{value:{},ttl:7L},"minecraft:touch_cooldown":{value:{}}}}'),
    ('vibration', 'listener:{event:{game_event:"minecraft:step",distance:3.0f,pos:[703.5d,-40.0d,0.5d]},selector:{tick:-1L},event_delay:3}'),
    ('vibration_source', 'listener:{event:{game_event:"minecraft:eat",distance:2.5f,pos:[702.0d,-39.0d,0.5d],source:[I;5,6,7,8],projectile_owner:[I;1,1,1,1]},selector:{event:{game_event:"minecraft:step",distance:9.0f,pos:[709.5d,-40.0d,0.5d]},tick:12L},event_delay:1}'),
    ('emerging', 'Pose:"emerging"'),
]

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/warden_saves.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    r.cmd('tick freeze')
    r.cmd('forceload add 690 -16 720 16')
    out = open(args.out, 'w')
    marker = 'has the following entity data: '
    for i, (name, nbt) in enumerate(CASES):
        r.cmd('kill @e[tag=wprobe]')
        extra = nbt + ',' if nbt else ''
        r.cmd(f'summon warden 700.5 -40.0 0.5 {{{extra}NoAI:1b,NoGravity:1b,Silent:1b,Tags:["wprobe"]}}')
        time.sleep(0.15)
        ticks = []
        for t in range(TICKS + 1):
            text = r.cmd('data get entity @e[tag=wprobe,limit=1]')
            if marker not in text:
                print(name, 'no data:', text)
                break
            ticks.append(text.split(marker, 1)[1])
            r.cmd('tick step 1')
            time.sleep(0.15)
        out.write(json.dumps({'case': name, 'nbt': nbt, 'ticks': ticks}) + '\n')
        print(name, len(ticks))
    r.cmd('kill @e[tag=wprobe]')
    r.cmd('forceload remove 690 -16 720 16')
    out.close()

if __name__ == '__main__':
    main()
