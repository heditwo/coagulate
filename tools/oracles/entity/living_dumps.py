#!/usr/bin/env python3
"""Records the NBT that vanilla saves for mobs that /summon makes with fixed NBT, and after
/data merge entity, for living_golden_tests.blood in pkg/entity.

/summon with NBT does not call finalizeSpawn, and each case has a fixed UUID, so the output
repeats between runs. Each case summons one mob (with its riders) at x 800 on the frozen lab
server (tag "lprobe<n>"), runs the optional /data merge, and keeps the output of /data get entity.
The server is LAB_HOST (default x570). Run it with the lab lock:
    flock ~/.cache/coagulate/entity-lab/lab.lock python3 tools/oracles/entity/living_dumps.py
The output is vanilla behaviour: keep it in ~/.cache/coagulate/entity/vectors/26.4.1/.
"""
import argparse, json, os, time

if __package__:
    from .traces import Rcon
else:
    from traces import Rcon

X = 800.5
Y = -40.0

# (case, entity, summon NBT, /data merge NBT or '')
SCENARIOS = [
    ('pig_noai_health', 'pig', 'NoAI:1b,Health:3.0f', ''),
    ('pig_defaults', 'pig', '', ''),
    ('pig_home_loot', 'pig', 'home_pos:[I;801,-40,3],home_radius:6,DeathLootTable:"minecraft:entities/cow",DeathLootTableSeed:42L,PersistenceRequired:1b,LeftHanded:1b', ''),
    ('pig_steering', 'pig', 'item_based_steering:{boosting:1b,boost_time:5,boost_time_total:40},variant:"minecraft:cold",sound_variant:"minecraft:big"', ''),
    ('zombie_equipment', 'zombie', 'equipment:{mainhand:{id:"minecraft:iron_sword",count:1},head:{id:"minecraft:diamond_helmet",count:1}},drop_chances:{mainhand:1.0f,head:0.0f},CanPickUpLoot:1b', ''),
    ('zombie_baby_conversion', 'zombie', 'IsBaby:1b,CanBreakDoors:1b,DrownedConversionTime:120,InWaterTime:40', ''),
    ('husk_freezing', 'husk', 'FrostbiteConversionTime:30,FreezingTime:5', ''),
    ('wolf_tamed', 'wolf', 'Owner:[I;1,2,3,4],Sitting:1b,CollarColor:5b,variant:"minecraft:ashen"', ''),
    ('wolf_angry', 'wolf', 'anger_end_time:5000L,angry_at:[I;9,8,7,6]', ''),
    ('cow_baby', 'cow', 'Age:-24000,ForcedAge:3,AgeLocked:1b,InLove:100,LoveCause:[I;5,5,5,5]', ''),
    ('creeper_fuse', 'creeper', 'Fuse:15s,ExplosionRadius:5b,powered:1b', ''),
    ('horse_tame_saddle', 'horse', 'Tame:1b,Temper:50,Variant:513,Owner:[I;1,2,3,4],equipment:{saddle:{id:"minecraft:saddle",count:1},body:{id:"minecraft:iron_horse_armor",count:1}}', ''),
    ('donkey_chest', 'donkey', 'ChestedHorse:1b,Items:[{Slot:0b,id:"minecraft:apple",count:3},{Slot:20b,id:"minecraft:stone",count:1}]', ''),
    ('llama_strength', 'llama', 'Strength:4,Variant:2', ''),
    ('slime_size', 'slime', 'Size:3', ''),
    ('slime_size_health', 'slime', 'Size:1,Health:2.0f', ''),
    ('sheep_color', 'sheep', 'Color:4b,Sheared:1b', ''),
    ('chicken_jockey', 'chicken', 'IsChickenJockey:1b,EggLayTime:77', ''),
    ('skeleton_bow', 'skeleton', 'equipment:{mainhand:{id:"minecraft:bow",count:1}},StrayConversionTime:50', ''),
    ('fox_snow', 'fox', 'Type:"snow",Trusted:[[I;1,1,1,1]],Sleeping:1b,Crouching:1b', ''),
    ('panda_genes', 'panda', 'MainGene:"lazy",HiddenGene:"brown"', ''),
    ('bee_nectar', 'bee', 'HasNectar:1b,hive_pos:[I;800,-40,0],CannotEnterHiveTicks:30,CropsGrownSincePollination:2', ''),
    ('enderman_block', 'enderman', 'carriedBlockState:{Name:"minecraft:grass_block",Properties:{snowy:"false"}}', ''),
    ('enderman_block_codec', 'enderman', 'carriedBlockState:"minecraft:dirt"', ''),
    ('phantom_size', 'phantom', 'size:3,anchor_pos:[I;800,-30,0]', ''),
    ('effects_attributes', 'zombie', 'active_effects:[{id:"minecraft:speed",amplifier:1b,duration:600}],attributes:[{id:"minecraft:max_health",base:30.0d}],Health:25.0f,AbsorptionAmount:4.0f', ''),
    ('pig_rider', 'pig', 'Passengers:[{id:"minecraft:zombie",UUID:[I;0,0,9,1],IsBaby:1b}]', ''),
    ('merge_pig', 'pig', '', 'Health:2.0f,NoAI:1b,PersistenceRequired:1b'),
    ('merge_zombie', 'zombie', 'equipment:{head:{id:"minecraft:iron_helmet",count:1}}', 'equipment:{mainhand:{id:"minecraft:stone_sword",count:1}},drop_chances:{mainhand:0.5f}'),
    ('merge_wolf_tame', 'wolf', '', 'Owner:[I;4,3,2,1]'),
    ('shulker_face_peek', 'shulker', 'AttachFace:2b,Peek:30b,Color:5b', ''),
    ('shulker_legacy_face', 'shulker', 'AttachFace:9b,Color:16b', ''),
    ('merge_shulker', 'shulker', '', 'Peek:100b,AttachFace:1b,Color:0b'),
    ('trader_offers', 'wandering_trader', 'DespawnDelay:1200,wander_target:[I;810,-40,5],Age:-50,Offers:{Recipes:[{buy:{id:"minecraft:emerald",count:1},sell:{id:"minecraft:blue_dye",count:3},maxUses:12,uses:2,xp:1,priceMultiplier:0.05f}]},Inventory:[{id:"minecraft:apple",count:2}]', ''),
    ('merge_trader', 'wandering_trader', '', 'DespawnDelay:5,wander_target:[I;1,2,3]'),
    ('piglin_items', 'piglin', 'CannotHunt:1b,TimeInOverworld:7,IsImmuneToZombification:1b,CanPickUpLoot:0b,Inventory:[{id:"minecraft:gold_nugget",count:5},{id:"minecraft:porkchop",count:1}],equipment:{offhand:{id:"minecraft:gold_ingot",count:1}},Brain:{memories:{"minecraft:admiring_disabled":{value:1b,ttl:300L},"minecraft:hunted_recently":{value:1b,ttl:100L},"minecraft:angry_at":{value:[I;1,2,3,4],ttl:50L}}}', ''),
    ('piglin_baby', 'piglin', 'IsBaby:1b', ''),
    ('piglin_brute_home', 'piglin_brute', 'TimeInOverworld:3,Brain:{memories:{"minecraft:home":{value:{pos:[I;1,2,3],dimension:"minecraft:the_nether"}}}}', ''),
    ('zombified_piglin_angry', 'zombified_piglin', 'anger_end_time:5000L,angry_at:[I;1,2,3,4],IsBaby:1b,CanBreakDoors:1b', ''),
    ('hoglin_baby', 'hoglin', 'Age:-100,CannotBeHunted:1b,IsImmuneToZombification:1b,TimeInOverworld:9,InLove:30,Brain:{memories:{"minecraft:pacified":{value:1b,ttl:20L}}}', ''),
    ('zoglin_baby', 'zoglin', 'IsBaby:1b', ''),
    ('zombie_freezing_timers', 'zombie', 'FreezingTime:50,FrostbiteConversionTime:120,InWaterTime:10,DrownedConversionTime:-1', ''),
    ('skeleton_freezing_timers', 'skeleton', 'FreezingTime:30,StrayConversionTime:200', ''),
    ('frostbite_ice_ball', 'frostbite', 'equipment:{mainhand:{id:"minecraft:ice_ball",count:2}},DrownedConversionTime:40,InWaterTime:5,IsBaby:1b', ''),
    ('merge_piglin', 'piglin', '', 'IsBaby:1b,CannotHunt:1b'),
    ('breeze_memories', 'breeze', 'Brain:{memories:{"minecraft:breeze_jump_target":{value:[I;1,2,3]},"minecraft:breeze_shoot_cooldown":{value:{},ttl:5L}}}', ''),
    ('creaking_home', 'creaking', 'home_pos:[I;3,-40,4],PersistenceRequired:1b', ''),
    ('creaking_noai', 'creaking', 'NoAI:1b', ''),
    ('goat_horns_memories', 'goat', 'IsScreamingGoat:1b,HasLeftHorn:0b,Brain:{memories:{"minecraft:ram_cooldown_ticks":{value:50},"minecraft:long_jump_cooling_down":{value:20,ttl:100L}}}', ''),
    ('goat_baby', 'goat', 'Age:-1000', ''),
    ('armadillo_scared', 'armadillo', 'state:"scared",scute_time:77', ''),
    ('armadillo_baby', 'armadillo', 'Age:-200,scute_time:5', ''),
    ('merge_armadillo', 'armadillo', '', 'state:"rolling",Brain:{memories:{"minecraft:danger_detected_recently":{value:1b,ttl:40L}}}'),
    ('sniffer_explored', 'sniffer', 'Brain:{memories:{"minecraft:sniffer_explored_positions":{value:[{dimension:"minecraft:overworld",pos:[I;1,2,3]}]},"minecraft:sniff_cooldown":{value:{},ttl:500L}}}', ''),
    ('sniffer_baby', 'sniffer', 'Age:-30000', ''),
    ('nautilus_tame_saddle', 'nautilus', 'Owner:[I;1,2,3,4],equipment:{saddle:{id:"minecraft:saddle",count:1}},home_pos:[I;5,-40,6],home_radius:32,Brain:{memories:{"minecraft:angry_at":{value:[I;5,6,7,8],ttl:300L},"minecraft:charge_cooldown_ticks":{value:40}}}', ''),
    ('nautilus_baby', 'nautilus', 'Age:-500,AgeLocked:1b', ''),
    ('nautilus_noai_air', 'nautilus', 'NoAI:1b,Air:40', ''),
    ('zombie_nautilus_variant', 'zombie_nautilus', 'variant:"minecraft:warm",Age:-100', ''),
    ('merge_zombie_nautilus', 'zombie_nautilus', '', 'Sitting:1b,Owner:[I;1,1,1,1]'),
    ('happy_ghast_still_harness', 'happy_ghast', 'still_timeout:5,home_pos:[I;1,-40,2],home_radius:64,equipment:{body:{id:"minecraft:white_harness",count:1}}', ''),
    ('happy_ghast_baby', 'happy_ghast', 'Age:-1000', ''),
    ('merge_happy_ghast', 'happy_ghast', '', 'still_timeout:3,Age:-50'),
    ('frog_cold_pregnant', 'frog', 'variant:"minecraft:cold",Brain:{memories:{"minecraft:is_pregnant":{value:{}},"minecraft:long_jump_cooling_down":{value:7}}}', ''),
    ('frog_unknown_variant', 'frog', 'variant:"minecraft:nonexistent"', ''),
    ('tadpole_age', 'tadpole', 'Age:1200,AgeLocked:1b,FromBucket:0b', ''),
    ('merge_tadpole', 'tadpole', '', 'Age:50'),
    ('axolotl_variant', 'axolotl', 'Variant:3,FromBucket:1b', ''),
    ('axolotl_bad_variant', 'axolotl', 'Variant:12', ''),
    ('axolotl_hunting', 'axolotl', 'Age:-500,Brain:{memories:{"minecraft:has_hunting_cooldown":{value:1b,ttl:500L},"minecraft:play_dead_ticks":{value:40}}}', ''),
    ('merge_axolotl', 'axolotl', '', 'Variant:4'),
    ('allay_items', 'allay', 'equipment:{mainhand:{id:"minecraft:diamond",count:1}},Inventory:[{id:"minecraft:diamond",count:5}],DuplicationCooldown:100L,Brain:{memories:{"minecraft:liked_player":{value:[I;1,2,3,4]},"minecraft:liked_noteblock":{value:{pos:[I;1,2,3],dimension:"minecraft:overworld"}},"minecraft:liked_noteblock_cooldown_ticks":{value:300}}}', ''),
    ('allay_listener', 'allay', 'listener:{selector:{tick:-1L},event_delay:0}', ''),
    ('merge_allay', 'allay', '', 'DuplicationCooldown:5L'),
    ('camel_sitting', 'camel', 'LastPoseTick:-100L,Temper:5,Age:-200,Tame:0b', ''),
    ('camel_husk_eating', 'camel_husk', 'EatingHaystack:1b,Bred:1b', ''),
    ('parched_loot', 'parched', 'CanPickUpLoot:1b', ''),
    ('merge_camel', 'camel', '', 'LastPoseTick:300L'),
    ('copper_golem_weathered_waxed', 'copper_golem', 'weather_state:"weathered",next_weather_age:-2L', ''),
    ('copper_golem_antenna', 'copper_golem', 'equipment:{saddle:{id:"minecraft:poppy",count:1}},next_weather_age:600000L,Brain:{memories:{"minecraft:transport_items_cooldown_ticks":{value:50}}}', ''),
    ('merge_copper_golem', 'copper_golem', '', 'weather_state:"oxidized"'),
]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--port', type=int, default=25681)
    a.add_argument('--password', default='entitylab')
    a.add_argument('--out', default=os.path.expanduser('~/.cache/coagulate/entity/vectors/26.4.1/living_dumps.jsonl'))
    args = a.parse_args()
    r = Rcon(args.port, args.password)
    r.cmd('tick freeze')
    # The cases stand 2 blocks apart along z; load and clear the whole row of them.
    z_max = int(2 * len(SCENARIOS)) + 16
    r.cmd(f'forceload add 784 -16 816 {z_max}')
    # Riders and slime children of an earlier run carry no case tag; clear the whole area first.
    r.cmd(f'kill @e[type=!player,x={X - 16},y=-64,z=-16,dx=32,dy=128,dz={z_max + 16}]')
    r.cmd('tick step 30')
    time.sleep(2.0)
    r.cmd(f'kill @e[type=!player,x={X - 16},y=-64,z=-16,dx=32,dy=128,dz={z_max + 16}]')
    marker = 'has the following entity data: '
    rows = []
    for i, (name, kind, nbt, merge) in enumerate(SCENARIOS):
        tag = f'lprobe{i}'
        z = 0.5 + 2 * i
        uuid = f'UUID:[I;0,0,0,{i + 1}]'
        body = ','.join(x for x in (nbt, uuid, f'Tags:["{tag}"]') if x)
        out = r.cmd(f'summon {kind} {X} {Y} {z} {{{body}}}')
        if 'Summoned' not in out:
            print(name, 'summon failed:', out)
            continue
        if merge:
            out = r.cmd(f'data merge entity @e[tag={tag},limit=1] {{{merge}}}')
            print(name, 'merge:', out)
        text = r.cmd(f'data get entity @e[tag={tag},limit=1]')
        if marker not in text:
            print(name, 'no data:', text)
            continue
        rows.append({'case': name, 'entity': kind, 'nbt': body, 'merge': merge, 'pos': [X, Y, z], 'snbt': text.split(marker, 1)[1]})
        print(name, len(rows[-1]['snbt']))
    with open(args.out, 'w') as f:
        for row in rows:
            f.write(json.dumps(row) + '\n')
    # The mobs stay dead until the next ticks; let them go, then clear their drops.
    r.cmd('kill @e[tag=lprobe0]')
    for i in range(len(SCENARIOS)):
        r.cmd(f'kill @e[tag=lprobe{i}]')
    r.cmd('tick step 30')
    time.sleep(2.0)
    r.cmd(f'kill @e[type=!player,x={X - 16},y=-64,z=-16,dx=32,dy=128,dz={z_max + 16}]')
    r.cmd(f'forceload remove 784 -16 816 {z_max}')
    print('cases', len(rows))


if __name__ == '__main__':
    main()