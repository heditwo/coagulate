# entity (pkg/entity)

The entity system of Coagulate: entity storage, physics, collision, tracking packets and every entity type. The vanilla Java Edition 26.4.1 server is the specification (see `AGENTS.md`).

Owners (orchestrator #980): the entities lead owns the entity base (Entity, LivingEntity, Mob base, physics, collision, tracking, saving, spawning, the tick loop, the hook hub `mob_extensions.blood`), vehicles, projectiles, items, decorations and the other non-mob entities. The animals lead owns the AI framework (goals, brains, memories, sensors, behaviours, navigation and pathfinding), passive mobs, villagers and raids. The monsters lead owns hostile mobs and bosses. The file lists are in board threads #986 and #989.

Attributes (`gameplay.AttributeMap`) live in pkg/gameplay and are shared with players.

## Design

```mermaid
flowchart LR
    S[server tick] -->|mut world.Level| W[EntityWorld]
    W --> T[tick_entities]
    T --> K[tick_one: dispatch by Kind]
    K --> P[physics: move, collide, fluids]
    W --> R[Tracking: track, send_changes]
    R --> O[out: Vec&lt;Out&gt; packets]
    O --> S
```

- `EntityWorld` holds the entities of one level: slots, the tick list (insertion order, as vanilla `EntityTickList`), and the entity sections (as vanilla `EntitySectionStorage`, so that `entities_in` returns entities in vanilla order).
- Blocks come from `world.Level`. Entity code takes `mut lvl: world.Level` as a parameter. The tick also takes the blocks context (`mut bcx: blocks.Context`, `needs { blocks.Host }`): the inside-block pass calls block behaviour (`entityInside`) at vanilla's point.
- Block code sees entities only through `lvl.entity_boxes` (`publish_boxes`). The entity tick publishes them before each `entityInside` call (with the running entity and its new box) and at its end; the server publishes them before other block code runs (`World.sync_entity_boxes`).
- One `Entity` struct has the fields of vanilla `Entity`. Type-specific state is in `Kind`. Vanilla virtual methods are functions that `match` on `Kind` (for example `default_gravity`, `tick_one`).
- To run code for one entity, `take` removes it from its slot and `put` returns it. Queries skip the entity that is out, as vanilla queries skip `this`.
- Output for players is `EntityWorld.out` (`Out.Tracking`, `Out.ToPlayer`, `Out.Near`). The server sends it and clears it.
- Random: each entity has a Java-exact `core.LegacyRandom` (LegacyRandomSource). Every vanilla call that draws from the entity random must draw here too, also for sounds and particles that the server does not send, so that later draws stay equal.
- Spawning: `finalize_mob_spawn` is `Mob.finalizeSpawn` with the type overrides in vanilla's class order. It takes the `SpawnReason`, the `RandomSource` of `ServerLevelAccessor.getRandom` and the incoming `SpawnGroupData`, and answers the group data for the next mob (`finalize_spawn` uses the level random). Riders that `finalizeSpawn` makes for a vehicle that is not in the world yet wait in `pending_passengers`; `add_with_passengers` (`addFreshEntityWithPassengers`) adds the vehicle first, then them.

## Files

| File | Content |
|---|---|
| `vec.blood` | Short names for the shared geometry, Java math and Java random in pkg/core (`core.Vec3`, `core.Aabb`, `core.LegacyRandom`, `core.mth_*`) |
| `shape.blood` | `VoxelShape` port: collide, join, joinIsNotEmpty, optimize, toAabbs |
| `data.blood` | `SynchedData` (entity data with dirty tracking) |
| `data_value.blood` | `DataValue`, `DataEntry`, serializer ids, vanilla default decoding |
| `events.blood` | `Event`: what players see, for the server to encode |
| `entity.blood` | `Entity` base fields, `Kind` |
| `world.blood` | `EntityWorld`: storage, sections, collision shape cache, `Out` |
| `tags.blood` | Tag cache, block properties, fluid heights and flow |
| `physics.blood` | BlockCollisions, collide with step-up, move, supporting block |
| `tick.blood` | Base tick, fluid interaction, inside-block effects, hurt |
| `block_view.blood` | The entity boxes that block code queries (`world.EntityBox` in the level, published in vanilla's section order), and `entityInside` of pressure plates, tripwire and detector rails |
| `piston.blood` | Entities that moving piston blocks push: `moveCollidedEntities`, slime bounce, `fixEntityWithinPistonBase`, honey `moveStuckEntities` |
| `item.blood` | Item entities |
| `boat.blood` | Boats and rafts without a controlling player, entity pushing |
| `minecart.blood`, `minecart_types.blood` | Minecarts (default movement); furnace push and fuel, TNT fuse and explosion, hopper enabled state, activator rails (riders get off a rideable minecart), the spawner minecart tick |
| `container_entity.blood` | `ContainerEntity` of chest minecarts, hopper minecarts and chest boats: `LootTable` or `Items` in `ContainerHelper`'s saved form, the Container access for hoppers, the contents that drop on removal (once), the item pickup of hopper minecarts (item entities and container entities above) |
| `minecart_command_block.blood` | Command block minecarts on activator rails (`activateMinecart`, `performCommand`): a `MinecartCommand` request for the server and `apply_minecart_command_result` for its result |
| `spawner.blood` | `BaseSpawner` with the `SpawnData` codec (custom spawn rules, equipment table, `SpawnPotentials`), as the spawner minecart uses it: the server tick, spawns through the load path |
| `block_callbacks.blood` | The block callbacks that vanilla calls from entity code: `Block.stepOn` (magma, slime, brittle ice, turtle eggs), `Block.fallOn` (hay, honey, slime, powder snow, farmland, turtle eggs, pointed dripstone and icicles, the fall distance reduction of beds), `entityInside` (fire, campfires, cactus, sweet berry bushes, cobwebs, wither roses, eyeblossoms, crops under ravagers, lily pads under boats, cauldrons, wooden buttons, big dripleaves, frogspawn) and `BlockState.onProjectileHit` (bells, big dripleaves, campfires, chorus flowers, pointed dripstone, TNT, amethyst); block code runs through pkg/blocks with the entity boxes and the level random |
| `falling_block.blood` | Falling blocks: landing, `canSurvive`, `onLand`, fall damage on entities |
| `tnt.blood`, `explosion.blood` | Primed TNT; `ServerExplosion` (exploded blocks in Java `HashSet` order, damage and knockback, block drops, fire, explode packet) |
| `xp_orb.blood` | Experience orbs: movement, merging, following players, value splits |
| `projectile.blood`, `arrow.blood` | Projectile base, thrown items (snowball, egg, ender pearl, experience bottle, splash potion), arrows, spectral arrows, tridents |
| `hit.blood` | Ray clips (`BlockGetter.clip`), `ProjectileUtil` entity hit tests |
| `hurting.blood` | AbstractHurtingProjectile: large and small fireballs, dragon fireballs, wither skulls, wind charges (wind burst explosion) |
| `misc_projectile.blood` | Shulker bullets, llama spit, evoker fangs, eyes of ender, firework rockets (free flight, explosion damage) |
| `fishing_hook.blood` | Fishing hooks: cast position and motion, flight, bobbing and open water, fish bites and particles, hooked entities, fishing loot on retrieve, rod damage, entity data and unsaved status |
| `effect_entities.blood` | Area effect clouds, end crystals, lightning bolts |
| `hanging.blood` | Block-attached entities: item frames, glow item frames, paintings, leash knots, cushions (survival checks, drops, item frame use and comparator signal, painting placement) |
| `simple_entities.blood` | Markers, block/item/text displays (entity data and NBT), interactions (attack and use records), ominous item spawners |
| `transformation.blood` | Display transformations: JOML float math, the quaternion, axis angle and matrix codecs (`MatrixUtil.svdDecompose`) |
| `armor_stand.blood` | Armor stands: flags, poses, dimensions, hit and break rules, use with the clicked part, NBT |
| `living_save.blood` | LivingEntity and Mob NBT: health, attributes, effects, sleeping position, brain, equipment, loot pickup, persistence, drop chances, leash, home, hand, death loot table, NoAI |
| `mob_save.blood` | NBT of the mob classes after Mob (AgeableMob, Animal, TamableAnimal, AbstractHorse) and of each mob family; the read order of vanilla, also the reads before `super` (cube size, turtle home, llama strength) |
| `value_input.blood` | `TagValueInput` reads: numbers with Java's `NumericTag` conversions, block positions, UUIDs, identifiers |
| `save_more.blood` | NBT of the types above |
| `spawning.blood`, `spawn_placement.blood` | Natural spawning (`NaturalSpawner`, mob caps, spawn potential, biome spawn lists) and `SpawnPlacements` |
| `spawning_chunk.blood` | The entity side of chunk generation spawning: the mobs that pkg/worldgen picks (`ChunkSpawn`) are created, snapped and finalized (`add_chunk_spawns`); the accepted mobs of a group share their `SpawnGroupData` |
| `spawn_group.blood`, `random_source.blood` | `finalizeSpawn` inputs: `SpawnReason` (`EntitySpawnReason`), `SpawnGroupData` (the group data types of vanilla, with `AgeableMob.finalizeSpawn`), and `RandomSource` (the level random, or the Xoroshiro or legacy random of a generation region) |
| `spawn_variant.blood` | Variants that `finalizeSpawn` picks: `VariantUtils.selectVariantToSpawn` (spawn conditions of the variant registries), random sound variants, sheep colours by biome |
| `players.blood` | `PlayerInfo`: what entity code knows about players |
| `save.blood` | Entity NBT save and load |
| `entity_chunk.blood` | Entity chunk records (`EntityStorage`), `loadEntityRecursive` (riders) for chunks and `/summon`, `saveWithoutId` with `Passengers` |
| `save_types.blood` | NBT of falling blocks, TNT, orbs, projectiles, boats and minecarts; block state and item stack codecs |
| `tracking.blood` | Tracking and update packets (`ServerEntity`, `ChunkMap.TrackedEntity`) |
| `living.blood`, `living_tick.blood`, `living_damage.blood` | LivingEntity state, tick, travel, jumping, damage, knockback, death, fall damage, effects |
| `swing.blood` | `LivingEntity.swing` and `SwingState`: the arm swing that trackers see, `Mob.swingForAttack` |
| `rotation.blood` | Rotation setters (`setXRot` clamp, head and body overrides), `Entity.lookAt` with anchors, `forceSetRotation` |
| `vehicle.blood` | `VehicleEntity.hurtServer` and `destroy` for boats and minecarts (drops, TNT minecart priming) |
| `riding.blood` | `startRiding` (forced link and the checked `mount`), `getSelfAndPassengers`, `stopRiding`, passenger ticks |
| `dismount.blood` | `LivingEntity.dismountVehicle`: `getDismountLocationForPassenger` of animals, horses, striders, boats and minecarts, `DismountHelper`, `findFreePosition` for a vehicle that is gone |
| `mob.blood` | Mob controls (move, look, jump, body), goal selector, server AI step, despawn |
| `goals.blood` | Goals and random position helpers |
| `path_types.blood`, `path_finder.blood`, `path_nav.blood` | Path types, A* path finder with the walk node evaluator, ground navigation |
| `animal.blood` | Mob construction, goal registration and type hooks (hub for all mob types) |
| `env.blood` | Level inputs for mobs: difficulty, game rules, daylight; light and sky reads (stand-ins until the server provides light) |
| `targeting.blood` | Target conditions, line of sight, nearest player or entity, `do_hurt_target` |
| `goals_combat.blood`, `goals_animal.blood` | Combat goals (targeting, melee, bow, avoid, leap, sun, swell) and animal goals (tempt, breed, eat block) |
| `equipment.blood` | Equipment slots, drop chances, default armor, loot pickup |
| `monsters.blood`, `creeper.blood` | Zombie, husk, drowned, skeleton, stray, bogged, spider, cave spider, creeper |
| `passive.blood` | Cow, sheep, chicken; player interaction with mobs (`interact_living`) |
| `level_tick.blood` | The entity loop of `ServerLevel.tick` |
| `boss.blood` | The boss family (warden, wither, ender dragon): the switch from the shared hooks to the type files |
| `warden.blood`, `warden_brain.blood`, `warden_anger.blood` | Warden: poses, darkness, melee, sonic boom, shrieker summon (`try_summon_warden`), the brain, `AngerManagement` with the fastutil save order |
| `vibration.blood` | Game events on the entity side (`GameEventPost`, `post_game_event`) and the vibration system (data codec, selector, occlusion) |
| `collision_context.blood` | `EntityCollisionContext`: the colliding entity (`use_collider`, `restore_collider`) and the block shapes that depend on it: scaffolding, powder snow, lava under striders |
| `game_events.blood` | The one posting function of entity code (`emit_game_event`): the source as it was at the post (`GameEventEmitter`), the queue for entity listeners (`run_pending_game_events`, after each entity of the loop) and `Out.GameEvent` for block listeners; the slot change and item use events that code without the entity world queues in the entity |
| `step_effects.blood` | `Entity.applyMovementEmissionAndPlaySound`: step, swim and flap game events with the step distance rules, the swim and amethyst random draws |
| `entity_sounds.blood`, `entity_sound_table.blood` | Entity sounds: `getSoundSource`, `getSoundVolume`, `getVoicePitch`, `makeSound`, the ambient sound of each type and state (sound variants of pigs, cows, chickens, cats and wolves, with the random draws of their choices), hurt and death sounds, fall sounds with the block fall sound, step sounds of the block or the type, swim, splash and flop sounds; the fixed per-type sounds in a table |
| `leash.blood` | `Leashable`: leash data and codec, attaching and dropping, the leash tick (elastic pull, angular momentum, break past the snap distance), the player's lead, shears and knot use, `LeadItem.bindPlayerMobs` |
| `death_loot.blood` | `dropAllDeathLoot`: the death loot table (seed or random sequence, the damage source and player kill context), equipment by drop chance, chested horse inventories, the enderman's block, the wither's star, experience by type |
| `wither.blood`, `wither_effects.blood` | Wither: charging phase, heads and skulls, block breaking, boss bar, `spawn_wither`; wither skull hits and wither roses |
| `dragon.blood`, `dragon_phases.blood`, `dragon_path.blood`, `dragon_fight.blood` | Ender dragon: parts as hitboxes, the 11 phases, the node graph, the entity side of `EnderDragonFight` (requests in `Out.DragonFight`) |
| `nether_family.blood` | The nether family (piglins, piglin brutes, zombified piglins, hoglins, zoglins): the state they share, sounds, baby boxes, and the switch from the shared hooks to the type files |
| `piglin.blood`, `piglin_brain.blood` | Piglins and piglin brutes: spawn setup, NBT, the overworld conversion, items (pickup, admiring, bartering, inventory), the player use, reactions to damage; the brains (`PiglinAi`, `PiglinBruteAi`, crossbow attack) and the nether sensors |
| `hoglin.blood` | Hoglins and zoglins: spawn setup, NBT, brains, the attack that throws the target, reactions to damage, the hoglin conversion |
| `zombified_piglin.blood` | Zombified piglins: goals, anger with the speed bonus, first anger sound and alerts, spawn equipment |
| `frostbite.blood` | Frostbites (`RangedZombie`): equipment, ranged ice ball attack and melee goals, the freezing hit |
| `behavior_fight.blood` | Brain behaviors that many brain mobs share (start and stop attacking, melee, back up, erase and copy memories, walk away, make love, follow adults, celebrate, mount and dismount) with the conditions and target finders of the types |
| `mob_equip.blood` | `Mob.equipItemIfPossible` and `canReplaceCurrentItem` (armor, weapons, equal items) |
| `conversions.blood` | `ConversionTracker` (the drowning and freezing trackers of zombies and skeletons, with their NBT) and `Mob.convertTo` with `ConversionType.SINGLE` |
| `shulker_trader_family.blood` | The shulker and the wandering trader: the switch from the shared hooks to the type files |
| `shulker.blood` | Shulker: attach face, peek and the box that it makes, the look and body controls, peek and attack goals (shulker bullets), teleports, the closed shell (armor, arrows), bullet hits that make new shulkers |
| `wandering_trader.blood` | Wandering trader: goals (invisibility potion and milk, trade, wander target), despawn delay, trade sets, the merchant parts that differ from villagers |
| `breeze.blood`, `long_jump.blood` | Breezes: the brain (shoot, long jump, slide, shoot when stuck, slide to target), wind charge shots, the whirl sound draws, the deflection rule for wind charges; `LongJumpUtil` and `Util.shuffledCopy` |
| `creaking.blood` | Creakings: freeze while a player looks, activation, the brain, controls that stop while frozen, heart-bound damage rules, tear down, home NBT |
| `animal_brain_family.blood` | Goats, armadillos, sniffers, nautiluses, frogs, tadpoles, axolotls, camels and camel husks: the switch from the shared hooks to the type files, the family state, dimensions and type behaviors |
| `behavior_animal.blood` | Shared animal brain behaviors and sensors: `AnimalPanic`, `FollowTemptation`, `RandomLookAround`, `LongJumpMidJump`, `LongJumpToRandomPos`, `SetEntityLookTargetSometimes` for one type, the food temptation and armadillo scare sensors |
| `goat.blood` | Goat: screaming goats, horns, ram (prepare and charge), long jump, milking, brain, NBT |
| `armadillo.blood` | Armadillo: states and their timer, rolling up, scutes, brush, brain, NBT |
| `sniffer.blood` | Sniffer: states, sniffing and the dig position, digging and its find, explored positions, the egg of breeding, brain |
| `copper_golem.blood` | Copper golem: weathering, waxing and axe scraping, lightning, antenna shearing, brain, NBT |
| `allay.blood` | Allay: held item and inventory, liked player and note block, vibration and jukebox listeners, dancing, copying with amethyst, brain (`GoAndGiveItemsToTarget`, `StayCloseToTarget`), NBT |
| `happy_ghast.blood` | Happy ghast and ghastling: still timeout near players, harness, the server side of riding, home, slow healing, adult goals and baby brain, NBT |
| `frog.blood` | Frog and tadpole: variants, tongue (eats small slimes and magma cubes), croak, frogspawn, the frog path evaluator changes, tadpole growth into a frog, golden dandelion lock, bucket data |
| `axolotl.blood` | Axolotl: variants and spawn group, play dead, hunt and hunting cooldown, supporting effects event, drying out, bucket data |
| `nautilus.blood` | Nautilus and zombie nautilus: taming, saddle and armor, the server side of riding and dashes, the home of tame nautiluses, air out of water, brain, `ChargeAttack`, NBT |
| `camel.blood` | Camel and camel husk: sitting and standing with the pose tick, dash cooldown, brain, move and look controls, feeding and riding |

## Rules for code in this package

- Names are package-wide: search the package before you add a top-level function.
- One file per entity family. Shared helpers go in `vec.blood`, `random.blood`, `tags.blood` or `physics.blood`.
- Vanilla methods that subclasses override are one function with a `match` on `Kind` (for example `is_pushable`, `default_gravity`, `air_drag`, `tick_one`). Add an arm; do not add a second function.
- Data ids come from `vanilla.entity.data_id(type, "DATA_FIELD_NAME")`, not from hand-written numbers.

## Tests

- Golden tests compare with vectors from `tools/oracles/entity/` in `~/.cache/coagulate/entity/vectors/26.4.1/`. The vectors are vanilla behaviour: they stay out of Git. Without them the tests return early.
- `tools/oracles/entity/oracle.sh` runs vanilla classes on random inputs (shapes, block shapes).
- `tools/oracles/entity/traces.py` records entity state tick by tick from a vanilla server with `/tick freeze` and `/tick step 1` over RCON. `/data get` prints -0.0 as 0.0, so trace comparisons use `==`.

## Adding a mob type

1. In `new_mob` (`animal.blood`), define the data fields after `define_living_data`, `define_mob_data` (and `define_ageable_data`), set `e.kind = .Living`, call `e.init_living()` and `w.init_mob(mut e)`, set path costs with `e.set_malus`, and add the type to `is_supported_mob`.
2. Register goals in `register_goals` with `w.add_goal(mut e, priority, goal)`.
3. A new goal kind needs a `GoalKind` variant, its flags in `goal_flags`, and arms in `goal_can_use`, `goal_can_continue`, `goal_start`, `goal_stop` and `goal_tick`.

## Status

Verified against vanilla: entities on wooden, stone and light weighted pressure plates (press tick, timed release, lamp), pistons that push items sideways and slime blocks that launch items up (`tools/oracles/entity/redstone_entity_traces.py`, compared in `server/game/entity_host_tests.blood`), shape collision and joins (4,000 random cases, 5,441 block shapes), `Mth.sin` table and `Mth.atan2`, item entity physics (8 scenarios), boats (4), minecarts (4), falling blocks, TNT with explosion knockback, experience orbs, thrown projectiles, arrows, furnace, TNT and hopper minecarts (29 scenarios), entity NBT of 44 types against `/data get entity` output, hurting projectiles, llama spit, shulker bullets, eyes of ender, fireworks, evoker fangs and area effect clouds (13 more trace scenarios), mob physics: pig (6 scenarios), cow, sheep, chicken, zombie, skeleton, creeper, the creeper fuse, armor stands (NBT after /summon, 14 damage cases, 7 physics traces), display entities (NBT with quaternion, axis angle and matrix transformations, brightness, text), interactions, and the NBT of item frames, paintings, leash knots and end crystals, mob NBT: what vanilla saves after `/summon` loads and saves equal for every mob type that `new_mob` makes, 30 `/summon` and `/data merge entity` cases with fixed NBT (`tools/oracles/entity/living_dumps.py`), the dismount position of 13 vehicle cases (`dismount_dumps.py`), boats held by a leash knot (elastic pull, angular momentum, the break and the dropped lead, `leash_traces.py`), death loot and experience of 14 seeded kills (`death_loot_dumps.py`), the warden's listener after a hurt that posts its own `entity_damage` game event (`warden_hears.py`), spawner, command block, chest and hopper minecarts (14 NBT cases after `/summon` and 9 tick scenarios: hopper pickup, merge and transfer from a minecart above, activator rails, spawner delay and nearby limit, command block activation, `minecart_dumps.py`), furnace push and TNT minecart explosions (6 more trace scenarios in `traces.py`), and block callbacks from entity code (13 scenarios: items on slime and in cobwebs, a pig on magma and in fire, zombies and chickens on farmland, an armor stand that tilts a big dripleaf, ravagers in wheat, boats on lily pads, burning and cold arrows on TNT, a burning arrow that lights a campfire, a snowball on a big dripleaf, `block_callback_dumps.py`). Mob AI and pathfinding are ported but not compared with vanilla yet (vanilla seeds the mob random from the clock).

Known gaps: block callbacks that need block operations from pkg/blocks: redstone ore and sculk sensors under steps, cauldrons that put out burning entities, decorated pots, target blocks and candles that projectiles hit; honey block slides, bubble columns, end portals, end gateways and nether portals inside the entity; hoppers that take item entities (gameplay); the block particles of a fall; `propagateFallToPassengers`; the `can_break` predicate of projectiles; the server must set `LevelEnv.spawn_protection`, `tnt_explodes`, `projectiles_can_break_blocks` and `PlayerInfo.op`; a detector rail or a slowdown that reads a container minecart with a loot table counts it as empty (vanilla unpacks the loot table there); the server must run the command of a `MinecartCommand` request and call `apply_minecart_command_result` (vanilla runs it inside the minecart tick); a hopper minecart does not take items from a block container above (block containers belong to gameplay's hopper code), and chest boats keep no items; spawner minecarts use the spawn rules of only some types (the others pass), the stand-in light levels, and do not apply the equipment table of their spawn data; entities do not collide with moving piston blocks (`PistonMovingBlockEntity.getCollisionShape` and NOCLIP need the current progress, which only pkg/blocks has), so entities standing on moving blocks fall through them; players are not pushed by pistons and do not press plates from entity code; `getEntityInsideCollisionShape` of cauldrons with content is the collision shape; ender dragon parts are not in block queries; framed maps; the text of text displays does not resolve selector, score and NBT contents; armor stand breaking particles (no particle event yet); painting placement and item frame use are not compared with vanilla (they need a player); natural spawning needs heightmaps, light and the entity-ticking chunk set from the server (closure parameters), and only spawns the mob types that `new_mob` makes; fishing hooks: rain checks use `LevelEnv.raining` with the sky light and motion-blocking heightmap and do not read the biome precipitation, `handleEntityEvent(31)` is exposed as `fishing_hook_handle_event` because the server does not deliver entity events to the entity, the `FISH_CAUGHT` statistic waits in `LootEnv.stat_awards` (`take_stat_awards`) because `Out` has no stat request in `world.blood` yet, the hook's particles and sounds are out events the server does not send yet, the world border bounce and redirectable projectile deflection are not modelled; attached fireworks; block loot tables (explosion drops use the block item), projectile block reactions and effects on living targets, item stack components in projectile NBT; entity tracking still lives here (`tracking.blood`) and moves to the server tracker later; mob types that `new_mob` cannot make yet (some others); the gallop sounds of ridden horses and the imitations of nearby mobs by parrots; the server does not call `run_pending_game_events` after its own entity calls yet; looting (`processEquipmentDropChance`, the attacker's weapon in loot tables) needs the player's loot entity in `player_loot`; the world border is not modelled; copper golems: they find no chests (`TransportItemsBetweenContainers` needs the chest block entities and containers of pkg/blocks), a fully oxidized golem does not turn into a statue (it draws the chance but needs the statue block), the honeycomb and axe tool use and the shear damage come from `Interaction`; allays: the deposit target of a liked player is its eyes but the walk target follows its feet, a liked player still counts as an enemy for `considersEntityAsAlly`, the leash offset is the default one, and the server must apply `PlayerGiveItem` (the item that a player takes back); happy ghasts: players that ride or leave a happy ghast must call `happy_ghast_passenger_added` and `happy_ghast_passenger_removed` (the server owns player riding), the still timeout does not send the position sync packet and tests the player instead of its root vehicle, the leash holder flag of quad leashes is never set, `canBeCollidedWith` is not used, the cloud height is fixed at 192, the careful ghast move control tests block and fluid cells instead of the swept shapes, ghastlings follow the feet of players and adults instead of their eyes, and a grown-up ghast does not stop its running brain behaviors; nautiluses: the rider's dash movement and the vehicle movement come from the client (the server must call `nautilus_start_riding_jump` for `START_RIDING_JUMP`), the inventory screen of a sneaking player does not open, a saddle plays the item's equip sound instead of the nautilus saddle sound, Breath of the Nautilus has no ambient flag, the charge targets ignore the world border, a drowned that rides a zombie nautilus steers with its own navigation (`Mob.getNavigation` of a controlled vehicle); goats: the long jump tries the launch angles in a fixed order (vanilla shuffles them with an unseeded random), its path test has no length limit of 8, the ram knockback ignores shields and a player gets it only when hurt; armadillos: players that sprint or ride do not scare them (entity code does not know it), the brush loot context has no tool or user; both: no type step sounds; frogs: the frog made from a tadpole does not get `fudgePositionAfterSizeChange`, no frog step sounds; tadpoles: the server does not attach `tadpole_bucket_data` to the bucket item yet, the age lock and feeding particles are not sent, a loaded age of 24000 or more becomes a frog on the next AI step; axolotls: the server must apply `PlayerSupportEffects` and the bucket data, a picked-up axolotl does not drop its leash; camels: the rider's dash and steering come from the client, items that act on the camel (saddles, leads, name tags) are not checked before food, the riders' attachment points while sitting are not used; parched: the arrows have no Weakness effect (no tipped arrows yet); breezes: the deflect sound plays only for deflected projectiles of the existing deflection code, `causeFallDamage` makes no land sound, the jump boost of `getJumpBoostPower` uses 0.1 per level; creakings: the creaking heart (pkg/blocks) does not spawn creakings or react to `creakingHurt` yet, `HomeNodeEvaluator` (paths that stay within 32 blocks of the heart) is not used, frozen creakings are still pushed by explosions and pistons; nether family: spears (SpearApproach, SpearAttack, SpearRetreat and SpearUseGoal) are not used, reactions to damage test the line of sight from the tick's cache (no level in `hurtServer`), items that a hurt piglin throws toward a random place wait for its next tick, an empty thrown stack makes no item entity, `PIGLINS_ZOMBIFY` and the dimension come from `LevelEnv` (the server sets them), hurt and ambient sounds are not sent (only the explicit `makeSound` calls are), the hoglin knockback of a hit player is not sent, zombies do not attack turtle eggs; frostbites: `makeStuckInBlock` is not modelled for any entity apart from powder snow, the ice ball has no `onHitBlock` reaction; powder snow: an entity on fire does not break it; shulkers: the parts of `hurtServer` that need the level (the teleport at low health) wait for the next tick unless a shulker bullet hit (which has the level), players in the way of an opening shell are not pushed, bullets do not follow players, brittle ice under a shulker, the defense target goal (no teams), the passengers of a teleporting shulker; wandering traders: `isDarkOutside` is `!bright_outside` (no fixed-time dimensions), `isInvisible` also reads the effect because the invisible flag does not follow effects yet, no talked_to_villager statistic. Mob NBT that is kept as loaded because the state behind it is not modelled: `Items` of chested horses, the owner of vexes, the offers, gossips and XP of zombie villagers, `locator_bar_icon`; an `Owner` written as a player name; the bed check of a loaded `sleeping_pos`; `findFreePosition` for a removed vehicle is not compared with vanilla.
## Data and events

pkg/entity does not depend on pkg/protocol. Entity data values are `DataValue` and `DataEntry` (`data_value.blood`): one variant per vanilla serializer kind, with registry holders as `Holder { serializer, id }`, VarInt enums as `Enum { serializer, value }` and other values as vanilla wire bytes (`Opaque`). Item stacks are `component.Stack`. What players must see goes into `EntityWorld.out` as `Event` values (`events.blood`); the server turns them into packets in `server/game/entity_wire.blood`.
