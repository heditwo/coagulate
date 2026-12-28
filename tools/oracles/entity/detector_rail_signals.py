#!/usr/bin/env python3
"""Records the comparator output of a detector rail under minecarts from a running vanilla
server (RCON): container minecarts by contents, command block minecarts by success count.

Each scenario puts a detector rail at (BX, BY, BZ) with a comparator east of it that reads the
rail, summons one minecart on the rail, steps 6 ticks and reads the comparator OutputSignal.
Usage:
    detector_rail_signals.py [--port 25681] [--password entitylab] [--out FILE]
The server is LAB_HOST (default x570). Run it under flock ~/.cache/coagulate/entity-lab/lab.lock
on this machine. It uses x 860..870 only. The output is vanilla behaviour: keep it in
~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, re, time
if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

BX, BY, BZ = 864, -60, 0
TAG = 'railsignal'

SCENARIOS = [
    {"name": "chest_minecart_two_stacks", "entity": "chest_minecart", "nbt": 'Items:[{Slot:0b,id:"minecraft:stone",count:64},{Slot:1b,id:"minecraft:ender_pearl",count:16}]'},
    {"name": "hopper_minecart_three_full", "entity": "hopper_minecart", "nbt": 'Items:[{Slot:0b,id:"minecraft:stone",count:64},{Slot:2b,id:"minecraft:stone",count:64},{Slot:4b,id:"minecraft:stone",count:64}]'},
    {"name": "hopper_minecart_one_item", "entity": "hopper_minecart", "nbt": 'Items:[{Slot:3b,id:"minecraft:stone",count:1}]'},
    {"name": "chest_minecart_empty", "entity": "chest_minecart", "nbt": ''},
    {"name": "command_block_minecart_success", "entity": "command_block_minecart", "nbt": 'SuccessCount:7,Command:"say hi",TrackOutput:0b'},
    {"name": "command_block_minecart_no_command", "entity": "command_block_minecart", "nbt": 'SuccessCount:7'},
    {"name": "plain_minecart", "entity": "minecart", "nbt": ''},
]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/detector_rail_signals.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', f'forceload add {BX - 8} {BZ - 8} {BX + 8} {BZ + 8}']:
        r.cmd(c)
    out = open(args.out, 'w')
    area = f'x={BX - 6},y={BY - 4},z={BZ - 6},dx=12,dy=10,dz=12'
    for sc in SCENARIOS:
        # A killed container minecart drops its contents and itself: remove them before the next
        # minecart (a hopper minecart would pick them up).
        r.cmd(f'kill @e[type=!player,{area}]')
        r.cmd(f'kill @e[type=item,{area}]')
        r.cmd(f'fill {BX - 3} {BY} {BZ - 3} {BX + 3} {BY + 3} {BZ + 3} air')
        r.cmd(f'fill {BX - 3} {BY - 1} {BZ - 3} {BX + 3} {BY - 1} {BZ + 3} stone')
        r.cmd('tick step 4')
        time.sleep(0.4)
        r.cmd(f'setblock {BX} {BY} {BZ} detector_rail[shape=north_south]')
        r.cmd(f'setblock {BX + 1} {BY} {BZ} comparator[facing=west]')
        r.cmd('tick step 4')
        time.sleep(0.4)
        r.cmd(f'summon {sc["entity"]} {BX + 0.5} {BY} {BZ + 0.5} {{{sc["nbt"]}{"," if sc["nbt"] else ""}Tags:["{TAG}"]}}')
        r.cmd('tick step 6')
        time.sleep(0.6)
        text = r.cmd(f'data get block {BX + 1} {BY} {BZ} OutputSignal')
        m = re.search(r'(-?\d+)\s*$', text.strip())
        rail = r.cmd(f'execute if block {BX} {BY} {BZ} detector_rail[powered=true]').startswith('Test passed')
        sc2 = dict(sc)
        sc2['signal'] = int(m.group(1)) if m else None
        sc2['rail_powered'] = rail
        out.write(json.dumps(sc2) + '\n')
        print(sc['name'], sc2['signal'], rail)
    r.cmd(f'kill @e[type=!player,{area}]')
    r.cmd(f'kill @e[type=item,{area}]')
    r.cmd(f'forceload remove {BX - 8} {BZ - 8} {BX + 8} {BZ + 8}')
    out.close()


if __name__ == '__main__':
    main()
