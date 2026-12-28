#!/usr/bin/env python3
"""Records where vanilla puts a mob that stops riding (LivingEntity.dismountVehicle), for
living_golden_tests.blood in pkg/entity.

Each case builds its blocks around x 850 on the flat lab world (ground top at y -60), summons a
NoAI vehicle with a NoAI zombie rider (fixed UUIDs), runs /ride <rider> dismount on the frozen
server, and keeps the output of /data get entity for the rider. The server is LAB_HOST (default
x570). Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 tools/oracles/entity/dismount_dumps.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/26.4.1/.
"""
import argparse, json, os, time

if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

Y = -60.0

# (case, vehicle, vehicle NBT, rider NBT, blocks as (dx, dy, dz, block) around the vehicle block)
WALL = [(dx, dy, dz, 'minecraft:stone') for dx in (-1, 0, 1) for dz in (-1, 0, 1) for dy in (0, 1) if (dx, dz) != (0, 0)]
SCENARIOS = [
    ('pig_south', 'pig', 'Rotation:[0.0f,0.0f]', 'Rotation:[0.0f,0.0f]', []),
    ('pig_west', 'pig', 'Rotation:[90.0f,0.0f]', '', []),
    ('pig_walled', 'pig', '', '', WALL),
    ('pig_right_blocked', 'pig', 'Rotation:[0.0f,0.0f]', '', [(-1, 0, 0, 'minecraft:stone'), (-1, 1, 0, 'minecraft:stone')]),
    ('pig_slab', 'pig', 'Rotation:[180.0f,0.0f]', '', [(-1, 0, 0, 'minecraft:stone_slab'), (1, 0, 0, 'minecraft:stone_slab')]),
    ('horse_right', 'horse', 'Rotation:[30.0f,0.0f]', '', []),
    ('horse_left_hand', 'horse', 'Rotation:[30.0f,0.0f]', 'LeftHanded:1b', []),
    ('horse_side_blocked', 'horse', 'Rotation:[0.0f,0.0f]', '', [(-1, 0, 0, 'minecraft:stone'), (-1, 1, 0, 'minecraft:stone'), (-2, 0, 0, 'minecraft:stone'), (-2, 1, 0, 'minecraft:stone')]),
    ('boat_ground', 'oak_boat', 'Rotation:[30.0f,0.0f]', 'Rotation:[45.0f,0.0f]', []),
    ('minecart_ground', 'minecart', 'Rotation:[0.0f,0.0f]', '', []),
    ('strider_ground', 'strider', '', 'Rotation:[10.0f,0.0f]', []),
    ('ravager_top', 'ravager', '', '', []),
    ('chicken_jockey', 'chicken', 'Rotation:[270.0f,0.0f]', 'IsBaby:1b', []),
]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/dismount_dumps.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    r.cmd('tick freeze')
    r.cmd('forceload add 832 -16 880 160')
    marker = 'has the following entity data: '
    rows = []
    for i, (name, vehicle, vnbt, rnbt, blocks) in enumerate(SCENARIOS):
        x = 850.5
        z = 0.5 + 10 * i
        bx, bz = 850, 10 * i
        r.cmd(f'fill {bx - 4} -60 {bz - 4} {bx + 4} -55 {bz + 4} minecraft:air')
        for (dx, dy, dz, b) in blocks:
            r.cmd(f'setblock {bx + dx} {-60 + dy} {bz + dz} {b}')
        tag = f'dprobe{i}'
        rider = ','.join(x for x in (rnbt, f'id:"minecraft:zombie",NoAI:1b,UUID:[I;0,0,1,{i + 1}],Tags:["{tag}r"]') if x)
        body = ','.join(x for x in (vnbt, f'NoAI:1b,UUID:[I;0,0,2,{i + 1}],Tags:["{tag}"],Passengers:[{{{rider}}}]') if x)
        out = r.cmd(f'summon {vehicle} {x} {Y} {z} {{{body}}}')
        if 'Summoned' not in out:
            print(name, 'summon failed:', out)
            continue
        out = r.cmd(f'ride @e[tag={tag}r,limit=1] dismount')
        text = r.cmd(f'data get entity @e[tag={tag}r,limit=1]')
        if marker not in text:
            print(name, 'no data:', text)
            continue
        rows.append({'case': name, 'vehicle': vehicle, 'nbt': body, 'pos': [x, Y, z], 'blocks': [[dx, dy, dz, b] for (dx, dy, dz, b) in blocks], 'snbt': text.split(marker, 1)[1]})
        print(name, out, text.split('Pos: ', 1)[1][:60])
    with open(args.out, 'w') as f:
        for row in rows:
            f.write(json.dumps(row) + '\n')
    for i in range(len(SCENARIOS)):
        r.cmd(f'kill @e[tag=dprobe{i}]')
        r.cmd(f'kill @e[tag=dprobe{i}r]')
    r.cmd('tick step 30')
    time.sleep(2.0)
    r.cmd('kill @e[type=item,x=850,y=-60,z=60,distance=..120]')
    r.cmd('kill @e[type=experience_orb,x=850,y=-60,z=60,distance=..120]')
    for i in range(len(SCENARIOS)):
        bx, bz = 850, 10 * i
        r.cmd(f'fill {bx - 4} -60 {bz - 4} {bx + 4} -55 {bz + 4} minecraft:air')
    r.cmd('forceload remove 832 -16 880 160')
    print('cases', len(rows))


if __name__ == '__main__':
    main()