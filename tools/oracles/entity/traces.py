#!/usr/bin/env python3
"""Records item entity physics, tick by tick, from a running vanilla server (RCON).

The server must use a flat world with the default layers. Usage:
    item_traces.py [--port 25681] [--password entitylab] [--out FILE]
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, re, socket, struct, time

def rx(s, n):
    b = b''
    while len(b) < n:
        c = s.recv(n - len(b))
        if not c:
            raise EOFError
        b += c
    return b

class Rcon:
    def __init__(self, port, pw):
        self.s = socket.create_connection((os.environ.get('LAB_HOST', 'x570'), port), timeout=30)
        self.i = 1
        self.send(3, pw)
        self.recv()
    def send(self, k, p):
        b = struct.pack('<ii', self.i, k) + p.encode() + b'\0\0'
        self.i += 1
        self.s.sendall(struct.pack('<i', len(b)) + b)
    def recv(self):
        (n,) = struct.unpack('<i', rx(self.s, 4))
        return rx(self.s, n)[8:-2].decode()
    def cmd(self, c):
        self.send(2, c)
        return self.recv()

NUM = r'(-?[0-9.]+(?:E-?[0-9]+)?)d'

def vec(text):
    m = re.findall(NUM, text)
    return [float(v) for v in m[:3]] if len(m) >= 3 else None

SCENARIOS = [
    {"name": "fall_and_slide", "blocks": [], "pos": [0.5, -59.0, 0.5], "motion": [0.1, 0.3, 0.05], "ticks": 40},
    {"name": "into_wall", "blocks": [[3, -60, 0, "minecraft:stone"], [3, -59, 0, "minecraft:stone"], [3, -60, 1, "minecraft:stone"]], "pos": [0.5, -59.5, 0.7], "motion": [0.45, 0.1, 0.0], "ticks": 40},
    {"name": "on_ice", "blocks": [[x, -61, z, "minecraft:ice"] for x in range(-1, 8) for z in range(-1, 2)], "pos": [0.5, -60.0, 0.5], "motion": [0.4, 0.0, 0.02], "ticks": 60},
    {"name": "onto_slab", "blocks": [[1, -60, 0, "minecraft:stone_slab[type=bottom]"], [2, -60, 0, "minecraft:oak_stairs[facing=east]"]], "pos": [0.2, -58.0, 0.5], "motion": [0.15, 0.0, 0.0], "ticks": 50},
    {"name": "water_pool", "blocks": [[x, -61, z, "minecraft:water"] for x in range(-2, 3) for z in range(-2, 3)], "pos": [0.3, -59.0, 0.6], "motion": [0.05, 0.0, -0.03], "ticks": 80},
    {"name": "flowing_water", "blocks": [[0, -61, 0, "minecraft:water"], [1, -61, 0, "minecraft:water[level=1]"], [2, -61, 0, "minecraft:water[level=2]"], [3, -61, 0, "minecraft:water[level=3]"], [1, -61, 1, "minecraft:stone"], [2, -61, 1, "minecraft:stone"], [1, -61, -1, "minecraft:stone"], [2, -61, -1, "minecraft:stone"]], "pos": [0.5, -60.5, 0.5], "motion": [0.0, 0.0, 0.0], "ticks": 80},
    {"name": "fence_top", "blocks": [[1, -60, 0, "minecraft:oak_fence"], [2, -60, 0, "minecraft:oak_fence"]], "pos": [0.9, -57.5, 0.5], "motion": [0.08, 0.0, 0.0], "ticks": 60},
    {"name": "boat_drop_water", "entity": "oak_boat", "blocks": [[x, y, z, "minecraft:water"] for x in range(-3, 4) for z in range(-3, 4) for y in (-62, -61)], "pos": [0.5, -58.0, 0.5], "motion": [0.0, 0.0, 0.0], "ticks": 80},
    {"name": "boat_slide_ice", "entity": "spruce_boat", "blocks": [[x, -61, z, "minecraft:packed_ice"] for x in range(-2, 8) for z in range(-2, 3)], "pos": [0.5, -60.0, 0.5], "motion": [0.6, 0.0, 0.1], "ticks": 80},
    {"name": "boat_land", "entity": "bamboo_raft", "blocks": [], "pos": [0.5, -59.0, 0.5], "motion": [0.3, 0.2, -0.2], "ticks": 60},
    {"name": "boat_into_wall_water", "entity": "oak_boat", "blocks": [[x, y, z, "minecraft:water"] for x in range(-3, 5) for z in range(-3, 4) for y in (-62, -61)] + [[5, -61, z, "minecraft:stone"] for z in range(-3, 4)] + [[5, -60, z, "minecraft:stone"] for z in range(-3, 4)], "pos": [0.5, -60.5, 0.5], "motion": [0.4, 0.0, 0.0], "ticks": 60},
    {"name": "cart_straight", "entity": "minecart", "blocks": [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(-2, 9)], "pos": [0.5, -60.0, 0.5], "motion": [0.3, 0.0, 0.0], "ticks": 60},
    {"name": "cart_slope", "entity": "minecart", "blocks": [[0, -60, 0, "minecraft:stone"], [0, -59, 0, "minecraft:rail[shape=north_south]"], [0, -59, 1, "minecraft:rail[shape=ascending_north]"], [0, -60, 2, "minecraft:rail[shape=north_south]"], [0, -60, 3, "minecraft:rail[shape=south_east]"], [1, -60, 3, "minecraft:rail[shape=east_west]"], [2, -60, 3, "minecraft:rail[shape=east_west]"], [3, -60, 3, "minecraft:rail[shape=east_west]"]] + [[0, -60, 1, "minecraft:stone"]], "pos": [0.5, -59.0, 0.5], "motion": [0.0, 0.0, 0.05], "ticks": 70},
    {"name": "cart_powered", "entity": "chest_minecart", "blocks": [[x, -60, 0, "minecraft:powered_rail[shape=east_west,powered=true]"] for x in range(0, 6)] + [[x, -60, 0, "minecraft:rail[shape=east_west]"] for x in range(6, 9)] + [[-1, -60, 0, "minecraft:stone"]], "pos": [0.5, -60.0, 0.5], "motion": [0.0, 0.0, 0.0], "ticks": 60},
    {"name": "cart_off_rail", "entity": "minecart", "blocks": [], "pos": [0.5, -59.0, 0.5], "motion": [0.2, 0.0, 0.25], "ticks": 50},
    {"name": "high_throw", "blocks": [[x, -60, 4, "minecraft:glass"] for x in range(-3, 4)], "pos": [0.5, -58.0, 0.5], "motion": [0.03, 0.8, 0.35], "ticks": 70},
]

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/entity_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', 'forceload add -16 -16 16 16']:
        r.cmd(c)
    out = open(args.out, 'w')
    for sc in SCENARIOS:
        r.cmd('kill @e[type=!player]')
        r.cmd('fill -8 -60 -8 8 -50 8 air')
        r.cmd('fill -8 -63 -8 8 -62 8 dirt')
        r.cmd('fill -8 -61 -8 8 -61 8 grass_block')
        for b in sc['blocks']:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        r.cmd('tick step 2')
        time.sleep(0.3)
        for b in sc['blocks']:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        p, m = sc['pos'], sc['motion']
        kind = sc.get('entity', 'item')
        extra = 'Item:{id:"minecraft:stone",count:1},PickupDelay:32767,Age:-32768,' if kind == 'item' else ''
        r.cmd(f'summon {kind} {p[0]} {p[1]} {p[2]} {{{extra}Motion:[{m[0]}d,{m[1]}d,{m[2]}d],Tags:["probe"]}}')
        time.sleep(0.1)
        ticks = []
        for t in range(sc['ticks']):
            r.cmd('tick step 1')
            time.sleep(0.12)
            pos = vec(r.cmd('data get entity @e[tag=probe,limit=1] Pos'))
            mot = vec(r.cmd('data get entity @e[tag=probe,limit=1] Motion'))
            og = r.cmd('data get entity @e[tag=probe,limit=1] OnGround').strip().endswith('1b')
            if pos is None:
                break
            ticks.append({"pos": pos, "motion": mot, "on_ground": og})
        sc2 = dict(sc)
        sc2['trace'] = ticks
        out.write(json.dumps(sc2) + '\n')
        print(sc['name'], len(ticks))
    out.close()

if __name__ == '__main__':
    main()
