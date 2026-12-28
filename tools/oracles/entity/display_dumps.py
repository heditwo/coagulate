#!/usr/bin/env python3
"""Records vanilla behaviour of armor stands, display entities, interactions and the decoration
entities (item frames, paintings, leash knots, end crystals) for pkg/entity golden tests.

Three outputs, in ~/.cache/coagulate/entity/vectors/26.4.1/ by default:
- display_dumps.jsonl: the NBT that vanilla saves after /summon with fixed NBT (SCENARIOS). The
  world is frozen, so the entities do not tick before /data get.
- armor_stand_damage.jsonl: armor stands that /damage hits (DAMAGE), with the state after each
  step: present or not, health, fire, and the items that dropped (id and count only, because the
  drop position comes from the level random).
- armor_stand_traces.jsonl: armor stand physics tick by tick (TRACES).

It uses x 760..800 only and kills only its own tags. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 tools/oracles/entity/display_dumps.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, re, time

if __package__:
    from .traces import Rcon, vec
else:
    from traces import Rcon, vec

BX, BY, BZ = 780, -60, 0
TAG = 'dprobe'

SCENARIOS = [
    ("armor_stand", ''),
    ("armor_stand", 'Small:1b,ShowArms:1b,NoBasePlate:1b,DisabledSlots:4144959,Invisible:1b'),
    ("armor_stand", 'Marker:1b,NoGravity:1b'),
    ("armor_stand", 'Pose:{Head:[10.0f,20.0f,30.0f],LeftArm:[-5.5f,0.0f,7.25f],RightLeg:[1.0f,2.0f,3.0f]},NoGravity:1b'),
    ("armor_stand", 'equipment:{head:{id:"minecraft:diamond_helmet",count:1},mainhand:{id:"minecraft:stick",count:3},feet:{id:"minecraft:leather_boots",count:1}},NoGravity:1b'),
    ("armor_stand", 'Health:5.0f,HurtTime:3s,AbsorptionAmount:2.0f,Fire:40s,Invulnerable:1b,CustomName:"Bob",CustomNameVisible:1b'),
    ("armor_stand", 'ShowArms:0b,Small:0b,Marker:0b,DisabledSlots:16'),
    ("block_display", ''),
    ("block_display", 'block_state:{id:"minecraft:oak_stairs",properties:{facing:"east",half:"bottom",shape:"straight",waterlogged:"false"}},view_range:2.0f,billboard:"center"'),
    ("block_display", 'transformation:{translation:[1.0f,2.0f,3.0f],left_rotation:[0.0f,0.0f,1.0f,1.0f],scale:[2.0f,0.5f,1.0f],right_rotation:{angle:1.5f,axis:[1.0f,0.0f,0.0f]}},interpolation_duration:10,start_interpolation:-3,teleport_duration:80'),
    ("block_display", 'transformation:[1.0f,0.0f,0.0f,0.5f,0.0f,1.0f,0.0f,0.0f,0.0f,0.0f,1.0f,-0.5f,0.0f,0.0f,0.0f,1.0f]'),
    ("block_display", 'transformation:[2.0f,0.0f,0.0f,0.0f,0.0f,0.0f,-1.0f,1.0f,0.0f,3.0f,0.0f,0.0f,0.0f,0.0f,0.0f,1.0f]'),
    ("block_display", 'transformation:[0.5f,0.3f,-0.2f,1.0f,0.1f,0.8f,0.4f,-2.0f,0.6f,-0.3f,0.9f,0.25f,0.0f,0.0f,0.0f,2.0f]'),
    ("block_display", 'brightness:{block:12,sky:3},shadow_radius:1.5f,shadow_strength:0.25f,glow_color_override:16711680,width:2.5f,height:1.25f,Glowing:1b'),
    ("block_display", 'billboard:"vertical",teleport_duration:-5,view_range:0.5f'),
    ("item_display", ''),
    ("item_display", 'item:{id:"minecraft:apple",count:1},item_display:"head",width:1.5f'),
    ("item_display", 'item:{id:"minecraft:diamond_sword",count:1,components:{"minecraft:damage":5}},item_display:"thirdperson_righthand",billboard:"horizontal"'),
    ("text_display", ''),
    ("text_display", 'text:"hi",line_width:100,alignment:"left",shadow:1b,background:5'),
    ("text_display", 'text:{text:"Hello",color:"red",bold:1b,extra:[" world"]},text_opacity:127b,see_through:1b,default_background:1b,alignment:"right"'),
    ("text_display", 'text:["a",{text:"b",italic:1b}],background:-16777216,line_width:-1'),
    ("interaction", ''),
    ("interaction", 'width:2.0f,height:0.5f,response:1b'),
    ("interaction", 'attack:{player:[I;1,2,3,4],timestamp:100L},interaction:{player:[I;-5,6,-7,8],timestamp:-3L}'),
    ("item_frame", 'Facing:2b,Item:{id:"minecraft:stone",count:1},ItemRotation:3b,ItemDropChance:0.5f'),
    ("item_frame", 'Facing:0b,Item:{id:"minecraft:compass",count:1},ItemRotation:9b,Invisible:1b'),
    ("glow_item_frame", 'Facing:1b,Fixed:1b,Invisible:1b'),
    ("painting", 'facing:1b,variant:"minecraft:kebab"'),
    ("painting", 'facing:2b,variant:"minecraft:pointer"'),
    ("painting", 'facing:3b,variant:"minecraft:skeleton"'),
    ("leash_knot", ''),
    ("end_crystal", ''),
    ("end_crystal", 'ShowBottom:0b,beam_target:[I;1,2,3]'),
]

DAMAGE = [
    {"name": "two_hits_in_5_ticks", "nbt": "", "steps": [["damage", 1, "player_attack"], ["step", 3], ["damage", 1, "player_attack"]]},
    {"name": "two_hits_apart", "nbt": "", "steps": [["damage", 1, "player_attack"], ["step", 6], ["damage", 1, "player_attack"], ["step", 6], ["damage", 1, "player_attack"]]},
    {"name": "hit_with_equipment", "nbt": 'equipment:{head:{id:"minecraft:iron_helmet",count:1},mainhand:{id:"minecraft:stick",count:2}},CustomName:"Al"', "steps": [["damage", 1, "player_attack"], ["step", 1], ["damage", 1, "player_attack"]]},
    {"name": "explosion", "nbt": 'equipment:{chest:{id:"minecraft:golden_chestplate",count:1}}', "steps": [["damage", 1, "explosion"]]},
    {"name": "player_explosion", "nbt": '', "steps": [["damage", 1, "player_explosion"]]},
    {"name": "in_fire_then_more", "nbt": '', "steps": [["damage", 1, "in_fire"], ["damage", 1, "in_fire"], ["damage", 1, "in_fire"], ["step", 1], ["damage", 1, "in_fire"]]},
    {"name": "on_fire_burns", "nbt": 'equipment:{feet:{id:"minecraft:iron_boots",count:1}}', "steps": [["damage", 1, "on_fire"], ["damage", 1, "on_fire"], ["damage", 1, "on_fire"], ["damage", 1, "on_fire"], ["damage", 1, "on_fire"]]},
    {"name": "generic_ignored", "nbt": '', "steps": [["damage", 5, "generic"], ["damage", 5, "mob_attack"]]},
    {"name": "arrow_hits", "nbt": '', "steps": [["damage", 1, "arrow"], ["step", 2], ["damage", 1, "arrow"]]},
    {"name": "trident_kills", "nbt": '', "steps": [["damage", 1, "trident"]]},
    {"name": "invisible_ignores", "nbt": 'Invisible:1b', "steps": [["damage", 1, "player_attack"], ["damage", 1, "explosion"]]},
    {"name": "marker_ignores", "nbt": 'Marker:1b', "steps": [["damage", 1, "player_attack"], ["damage", 1, "explosion"]]},
    {"name": "out_of_world", "nbt": 'equipment:{head:{id:"minecraft:iron_helmet",count:1}}', "steps": [["damage", 1, "out_of_world"]]},
    {"name": "invulnerable", "nbt": 'Invulnerable:1b', "steps": [["damage", 1, "player_attack"], ["step", 1], ["damage", 1, "player_attack"], ["damage", 1, "explosion"]]},
]

TRACES = [
    {"name": "stand_fall", "nbt": "", "y": 4.0, "motion": [0.0, 0.0, 0.0], "ticks": 30},
    {"name": "stand_slide", "nbt": "", "y": 0.0, "motion": [0.4, 0.2, -0.1], "ticks": 30},
    {"name": "small_slide", "nbt": "Small:1b,", "y": 0.0, "motion": [0.3, 0.0, 0.25], "ticks": 30},
    {"name": "marker_motion", "nbt": "Marker:1b,", "y": 2.0, "motion": [0.3, 0.1, 0.0], "ticks": 10},
    {"name": "no_gravity_motion", "nbt": "NoGravity:1b,", "y": 2.0, "motion": [0.3, 0.1, 0.0], "ticks": 10},
    {"name": "into_wall", "nbt": "", "y": 0.0, "motion": [0.6, 0.0, 0.0], "ticks": 20, "blocks": [[3, y, z, "minecraft:stone"] for y in (0, 1, 2) for z in range(-2, 3)]},
    {"name": "into_water", "nbt": "", "y": 3.0, "motion": [0.1, 0.0, 0.0], "ticks": 40, "blocks": [[x, -1, z, "minecraft:water"] for x in range(-2, 5) for z in range(-2, 3)]},
]

MARKER = 'has the following entity data: '


def fresh_area(r):
    r.cmd(f'kill @e[tag={TAG}]')
    r.cmd(f'kill @e[type=item,x={BX - 10},y={BY - 5},z={BZ - 10},dx=30,dy=30,dz=20]')
    r.cmd(f'fill {BX - 8} {BY} {BZ - 8} {BX + 12} {BY + 10} {BZ + 8} air')
    r.cmd(f'fill {BX - 8} {BY - 3} {BZ - 8} {BX + 12} {BY - 2} {BZ + 8} dirt')
    r.cmd(f'fill {BX - 8} {BY - 1} {BZ - 8} {BX + 12} {BY - 1} {BZ + 8} grass_block')


def entity_snbt(r, sel):
    text = r.cmd(f'data get entity {sel}')
    return text.split(MARKER, 1)[1] if MARKER in text else None


def items_near(r):
    out = []
    sel = f'@e[type=item,x={BX - 10},y={BY - 5},z={BZ - 10},dx=30,dy=30,dz=20]'
    m = re.search(r'count: (\d+)', r.cmd(f'execute if entity {sel}'), re.I)
    n = int(m.group(1)) if m else 0
    for i in range(n):
        t = r.cmd(f'data get entity @e[type=item,x={BX - 10},y={BY - 5},z={BZ - 10},dx=30,dy=30,dz=20,limit=1,sort=arbitrary] Item')
        m = re.search(r'id: "([^"]+)"', t)
        c = re.search(r'count: (\d+)', t)
        if m:
            out.append([m.group(1), int(c.group(1)) if c else 1])
        r.cmd(f'kill @e[type=item,x={BX - 10},y={BY - 5},z={BZ - 10},dx=30,dy=30,dz=20,limit=1,sort=arbitrary]')
    return sorted(out)


def stand_state(r):
    sel = f'@e[tag={TAG},limit=1]'
    snbt = entity_snbt(r, sel)
    if snbt is None:
        return {"present": False, "items": items_near(r)}
    def num(key):
        m = re.search(r'(?:^|[{,] ?)' + key + r': (-?[0-9.E-]+)[fsbd]?', snbt)
        return float(m.group(1)) if m else None
    return {"present": True, "health": num('Health'), "fire": num('Fire'), "items": items_near(r)}


def save_cases(r, path):
    out = open(path, 'w')
    for i, (kind, nbt) in enumerate(SCENARIOS):
        fresh_area(r)
        extra = nbt + ',' if nbt else ''
        r.cmd(f'summon {kind} {BX + 0.5} {BY + 2.0} {BZ + 0.5} {{{extra}Tags:["{TAG}"]}}')
        snbt = entity_snbt(r, f'@e[tag={TAG},limit=1]')
        if snbt is None:
            print(kind, 'no data')
            continue
        out.write(json.dumps({"entity": kind, "nbt": nbt, "snbt": snbt}) + '\n')
        print(kind, len(snbt))
    out.close()


def damage_cases(r, path):
    out = open(path, 'w')
    for sc in DAMAGE:
        fresh_area(r)
        extra = sc['nbt'] + ',' if sc['nbt'] else ''
        r.cmd(f'summon armor_stand {BX + 0.5} {BY} {BZ + 0.5} {{{extra}NoGravity:1b,Tags:["{TAG}"]}}')
        # Moves the game time away from lastHit = 0 the same way for every case.
        r.cmd('tick step 10')
        time.sleep(0.8)
        results = []
        for st in sc['steps']:
            if st[0] == 'damage':
                r.cmd(f'damage @e[tag={TAG},limit=1] {st[1]} minecraft:{st[2]}')
            else:
                r.cmd(f'tick step {st[1]}')
                time.sleep(0.1 * st[1] + 0.2)
            results.append(stand_state(r))
        sc2 = dict(sc)
        sc2['results'] = results
        out.write(json.dumps(sc2) + '\n')
        print(sc['name'], results)
    out.close()


def traces(r, path):
    out = open(path, 'w')
    for sc in TRACES:
        fresh_area(r)
        blocks = [[BX + b[0], BY + b[1], BZ + b[2], b[3]] for b in sc.get('blocks', [])]
        for b in blocks:
            r.cmd(f'setblock {b[0]} {b[1]} {b[2]} {b[3]} strict')
        m = sc['motion']
        r.cmd(f'summon armor_stand {BX + 0.5} {BY + sc["y"]} {BZ + 0.5} {{{sc["nbt"]}Motion:[{m[0]}d,{m[1]}d,{m[2]}d],Tags:["{TAG}"]}}')
        sel = f'@e[tag={TAG},limit=1]'
        start = {"pos": vec(r.cmd(f'data get entity {sel} Pos')), "motion": vec(r.cmd(f'data get entity {sel} Motion'))}
        ticks = []
        for t in range(sc['ticks']):
            r.cmd('tick step 1')
            time.sleep(0.12)
            pos = vec(r.cmd(f'data get entity {sel} Pos'))
            mot = vec(r.cmd(f'data get entity {sel} Motion'))
            og = r.cmd(f'data get entity {sel} OnGround').strip().endswith('1b')
            if pos is None:
                break
            ticks.append({"pos": pos, "motion": mot, "on_ground": og})
        sc2 = dict(sc)
        sc2['blocks'] = sc.get('blocks', [])
        sc2['base'] = [BX, BY, BZ]
        sc2['start'] = start
        sc2['trace'] = ticks
        out.write(json.dumps(sc2) + '\n')
        print(sc['name'], len(ticks))
    out.close()


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--dir', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1'))
    a.add_argument('--only', default='', help='save, damage or traces')
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    for c in ['tick freeze', 'gamerule random_tick_speed 0', 'gamerule spawn_mobs false', f'forceload add {BX - 16} {BZ - 16} {BX + 16} {BZ + 16}']:
        r.cmd(c)
    if args.only in ('', 'save'):
        save_cases(r, os.path.join(args.dir, 'display_dumps.jsonl'))
    if args.only in ('', 'damage'):
        damage_cases(r, os.path.join(args.dir, 'armor_stand_damage.jsonl'))
    if args.only in ('', 'traces'):
        traces(r, os.path.join(args.dir, 'armor_stand_traces.jsonl'))
    fresh_area(r)


if __name__ == '__main__':
    main()
