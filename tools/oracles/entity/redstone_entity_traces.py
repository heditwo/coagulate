#!/usr/bin/env python3
"""Records entities that press pressure plates and that pistons push, tick by tick, from a
running vanilla server (RCON).

Each scenario builds blocks at x 800..806, summons one probe entity (tag "redprobe"), can wait
some ticks, can then place trigger blocks with block updates (a redstone block next to a
piston), and records the probe position and motion and the result of block checks
(`execute if block`) after each `/tick step 1`. `remove_at` kills the probe after that tick, to
record the timed release of a plate.

The entity id decides behaviour (a resting ItemEntity moves only when (tickCount + id) % 4 is
0), and commands do not show it. So a bot (harness/joinkit) joins as a spectator next to the
scenario area and reads the id of the probe from its Add Entity packet; `entity_id` in the
vectors is that id. Usage:
    redstone_entity_traces.py [--port 25681] [--password entitylab] [--game-port 25680] [--out FILE]
The server is LAB_HOST (default x570). Run it under flock ~/.cache/coagulate/entity-lab/lab.lock.
A killed mob stays for its death animation (20 ticks), so mob scenarios come last.
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
from harness.joinkit.bot import Bot
if __package__:
    from .traces import Rcon, vec
else:
    from traces import Rcon, vec

BX, BY, BZ = 800, -60, 0
TAG = 'redprobe'
ITEM = 'item', 'Item:{id:"minecraft:stone",count:1},PickupDelay:32767,Age:-32768,'

SCENARIOS = [
    {"name": "item_oak_plate", "entity": ITEM, "pos": [0.5, 0.5, 0.5],
     "blocks": [[0, 0, 0, "minecraft:oak_pressure_plate"], [1, 0, 0, "minecraft:redstone_lamp"]],
     "checks": [[0, 0, 0, "minecraft:oak_pressure_plate[powered=true]"], [1, 0, 0, "minecraft:redstone_lamp[lit=true]"]],
     "ticks": 45, "remove_at": 12},
    {"name": "item_stone_plate", "entity": ITEM, "pos": [0.5, 0.5, 0.5],
     "blocks": [[0, 0, 0, "minecraft:stone_pressure_plate"]],
     "checks": [[0, 0, 0, "minecraft:stone_pressure_plate[powered=true]"]], "ticks": 15},
    {"name": "item_light_weighted_plate", "entity": ITEM, "pos": [0.5, 0.5, 0.5],
     "blocks": [[0, 0, 0, "minecraft:light_weighted_pressure_plate"]],
     "checks": [[0, 0, 0, "minecraft:light_weighted_pressure_plate[power=1]"]], "ticks": 15},
    {"name": "piston_push_item", "entity": ITEM, "pos": [1.5, 0.0, 0.5],
     "blocks": [[0, 0, 0, "minecraft:piston[facing=east]"]], "settle": 3,
     "triggers": [[-1, 0, 0, "minecraft:redstone_block"]],
     "checks": [[1, 0, 0, "minecraft:piston_head[facing=east]"]], "ticks": 6},
    # One block above the floor: a honey block on the floor would stick to it.
    {"name": "piston_pushes_honey_with_item", "entity": ITEM, "pos": [1.5, 2.0, 0.5],
     "blocks": [[0, 1, 0, "minecraft:piston[facing=east]"], [1, 1, 0, "minecraft:honey_block"]], "settle": 4,
     "triggers": [[-1, 1, 0, "minecraft:redstone_block"]],
     "checks": [[2, 1, 0, "minecraft:honey_block"]], "ticks": 6},
    {"name": "piston_pushes_slime_with_item_up", "entity": ITEM, "pos": [0.5, 1.0, 0.5],
     "blocks": [[0, -1, 0, "minecraft:piston[facing=up]"], [0, 0, 0, "minecraft:slime_block"]], "settle": 3,
     "triggers": [[1, -1, 0, "minecraft:redstone_block"]],
     "checks": [[0, 1, 0, "minecraft:slime_block"]], "ticks": 10},
    {"name": "piston_push_item_up", "entity": ITEM, "pos": [0.5, 1.0, 0.5],
     "blocks": [[0, -1, 0, "minecraft:piston[facing=up]"]], "settle": 3,
     "triggers": [[1, -1, 0, "minecraft:redstone_block"]],
     "checks": [[0, 0, 0, "minecraft:piston_head[facing=up]"]], "ticks": 8},
    # Last: a killed mob stays in the level for its death animation and would press later plates.
    {"name": "pig_stone_plate", "entity": ("pig", "NoAI:1b,"), "pos": [0.5, 0.0, 0.5],
     "blocks": [[0, 0, 0, "minecraft:stone_pressure_plate"]],
     "checks": [[0, 0, 0, "minecraft:stone_pressure_plate[powered=true]"]], "ticks": 10},
]


BOT = 'RedProbe'


def probe_id(bot, pos, deadline=5.0):
    """The id of the newest entity that the bot saw added at exactly `pos`."""
    end = time.monotonic() + deadline
    while time.monotonic() < end:
        found = [i for i, (_, p) in list(bot.world.entities.items()) if all(abs(a - b) < 1e-9 for a, b in zip(p, pos))]
        if found:
            return max(found)
        time.sleep(0.05)
    raise SystemExit(f'the bot saw no entity added at {pos}: {bot.errors}')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--game-port', type=int, default=25680)
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/redstone_entity_traces.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', f'forceload add {BX - 16} {BZ - 16} {BX + 16} {BZ + 16}']:
        r.cmd(c)
    # Mobs killed by an earlier run must finish their death animation first.
    r.cmd(f'kill @e[tag={TAG}]')
    r.cmd('tick step 25')
    time.sleep(3)
    bot = Bot(os.environ.get('LAB_HOST', 'x570'), args.game_port, BOT, view_distance=4)
    bot.join()
    r.cmd(f'gamemode spectator {BOT}')
    r.cmd(f'tp {BOT} {BX + 0.5} {BY} {BZ - 12}')
    time.sleep(3)
    out = open(args.out, 'w')
    for sc in SCENARIOS:
        r.cmd(f'fill {BX - 4} {BY - 1} {BZ - 4} {BX + 8} {BY + 6} {BZ + 4} air')
        r.cmd(f'fill {BX - 4} {BY - 3} {BZ - 4} {BX + 8} {BY - 2} {BZ + 4} dirt')
        r.cmd(f'fill {BX - 4} {BY - 1} {BZ - 4} {BX + 8} {BY - 1} {BZ + 4} grass_block')
        # After the fills: a plate that loses its floor drops as an item. Leftovers of earlier
        # runs, and the loot and experience of killed mobs, would press plates.
        r.cmd(f'kill @e[tag={TAG}]')
        for kind in ('!player', 'item', 'experience_orb'):
            r.cmd(f'kill @e[type={kind},x={BX - 10},y={BY - 10},z={BZ - 10},dx=30,dy=30,dz=20]')
        for b in sc['blocks']:
            r.cmd(f'setblock {BX + b[0]} {BY + b[1]} {BZ + b[2]} {b[3]} strict')
        r.cmd('tick step 2')
        time.sleep(0.3)
        kind, extra = sc['entity']
        p = sc['pos']
        at = (BX + p[0], BY + p[1], BZ + p[2])
        r.cmd(f'summon {kind} {at[0]} {at[1]} {at[2]} {{{extra}Motion:[0.0d,0.0d,0.0d],Tags:["{TAG}"]}}')
        entity_id = probe_id(bot, at)
        for _ in range(sc.get('settle', 0)):
            r.cmd('tick step 1')
            time.sleep(0.12)
        for b in sc.get('triggers', []):
            r.cmd(f'setblock {BX + b[0]} {BY + b[1]} {BZ + b[2]} {b[3]}')
        ticks = []
        for t in range(sc['ticks']):
            r.cmd('tick step 1')
            time.sleep(0.12)
            sel = f'@e[tag={TAG},limit=1]'
            pos = vec(r.cmd(f'data get entity {sel} Pos'))
            mot = vec(r.cmd(f'data get entity {sel} Motion'))
            checks = [r.cmd(f'execute if block {BX + c[0]} {BY + c[1]} {BZ + c[2]} {c[3]}').startswith('Test passed') for c in sc['checks']]
            rel = [pos[0] - BX, pos[1] - BY, pos[2] - BZ] if pos else None
            ticks.append({"pos": rel, "motion": mot, "checks": checks})
            if t + 1 == sc.get('remove_at'):
                r.cmd(f'kill @e[tag={TAG}]')
        sc2 = dict(sc)
        sc2['entity'] = kind
        sc2['entity_id'] = entity_id
        sc2['trace'] = ticks
        out.write(json.dumps(sc2) + '\n')
        print(sc['name'], len(ticks))
    # In the void the last mob dies with its loot out of the scenario area.
    r.cmd(f'tp @e[tag={TAG}] {BX} -200 {BZ}')
    r.cmd('tick step 25')
    bot.close()
    out.close()


if __name__ == '__main__':
    main()