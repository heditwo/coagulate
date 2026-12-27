#!/usr/bin/env python3
"""Records the NBT that vanilla saves for entities summoned with fixed NBT, for
save_golden_tests.blood in pkg/entity.

Each case summons one entity at x 330 (tag "sprobe") on the frozen lab server and keeps the
output of /data get entity. Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 tools/oracles/entity/save_dumps.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/.
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from traces import Rcon  # noqa: E402

CASES = [
    ("falling_block", 'BlockState:{id:"minecraft:anvil",properties:{facing:"east"}},Time:5,DropItem:0b,HurtEntities:1b,FallHurtAmount:2.0f,FallHurtMax:30'),
    ("falling_block", ''),
    ("tnt", 'fuse:40s,explosion_power:6.0f'),
    ("tnt", 'block_state:{id:"minecraft:tnt",properties:{unstable:"true"}}'),
    ("experience_orb", 'Value:7s,Count:3,Age:12s'),
    ("snowball", 'Item:{id:"minecraft:snowball",count:1}'),
    ("egg", ''),
    ("ender_pearl", ''),
    ("experience_bottle", ''),
    ("splash_potion", ''),
    ("arrow", 'damage:3.5d,crit:1b,pickup:1b,life:20s,shake:3b,inGround:1b,inBlockState:"minecraft:stone",PierceLevel:2b'),
    ("spectral_arrow", 'Duration:100'),
    ("trident", 'DealtDamage:1b'),
    ("oak_boat", ''),
    ("minecart", 'DisplayState:{id:"minecraft:oak_stairs",properties:{facing:"west",half:"top",shape:"straight",waterlogged:"false"}},DisplayOffset:3'),
    ("furnace_minecart", 'PushX:0.5d,PushZ:-0.25d,Fuel:100s'),
    ("tnt_minecart", 'fuse:30,explosion_speed_factor:2.0f'),
    ("hopper_minecart", 'Enabled:0b'),
    ("chest_minecart", ''),
    ("fireball", 'ExplosionPower:2b,acceleration_power:0.05d'),
    ("small_fireball", ''),
    ("dragon_fireball", ''),
    ("wither_skull", 'dangerous:1b'),
    ("wind_charge", ''),
    ("breeze_wind_charge", ''),
    ("shulker_bullet", 'Steps:3,TXD:0.1d,TYD:-0.05d,TZD:0.0d,Dir:2b'),
    ("llama_spit", ''),
    ("evoker_fangs", 'Warmup:5'),
    ("eye_of_ender", ''),
    ("firework_rocket", 'LifeTime:20,Life:3'),
    ("area_effect_cloud", 'Radius:2.0f,Duration:100,RadiusPerTick:-0.01f,potion_contents:{custom_effects:[{id:"minecraft:speed",amplifier:1b,duration:60}]}'),
    ("end_crystal", 'ShowBottom:0b,beam_target:[I;1,2,3]'),
    ("item_frame", 'Facing:2b,Item:{id:"minecraft:stone",count:1},ItemRotation:3b,ItemDropChance:0.5f'),
    ("glow_item_frame", 'Facing:1b,Fixed:1b,Invisible:1b'),
    ("painting", 'facing:1b,variant:"minecraft:kebab"'),
    ("painting", 'facing:2b,variant:"minecraft:pointer"'),
    ("leash_knot", ''),
    ("marker", 'data:{a:1}'),
    ("block_display", 'block_state:{id:"minecraft:oak_stairs",properties:{facing:"east",half:"bottom",shape:"straight",waterlogged:"false"}},view_range:2.0f,billboard:"center"'),
    ("item_display", 'item:{id:"minecraft:apple",count:1},item_display:"head",width:1.5f'),
    ("text_display", 'text:"hi",line_width:100,alignment:"left",shadow:1b,background:5'),
    ("interaction", 'width:2.0f,height:0.5f,response:1b'),
    ("ominous_item_spawner", 'item:{id:"minecraft:apple",count:1},spawn_item_after_ticks:60L'),
    ("cushion", 'color:"red"'),
]

def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/save_dumps.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    r.cmd('tick freeze')
    r.cmd('forceload add 320 -16 340 16')
    out = open(args.out, 'w')
    for i, (kind, nbt) in enumerate(CASES):
        r.cmd('kill @e[tag=sprobe]')
        extra = nbt + ',' if nbt else ''
        r.cmd(f'summon {kind} 330.5 -40.0 {0.5 + i} {{{extra}NoGravity:1b,Tags:["sprobe"]}}')
        text = r.cmd('data get entity @e[tag=sprobe,limit=1]')
        marker = 'has the following entity data: '
        if marker not in text:
            print(kind, 'no data:', text)
            continue
        snbt = text.split(marker, 1)[1]
        out.write(json.dumps({"entity": kind, "nbt": nbt, "snbt": snbt}) + '\n')
        print(kind, len(snbt))
    r.cmd('kill @e[tag=sprobe]')
    out.close()

if __name__ == '__main__':
    main()
