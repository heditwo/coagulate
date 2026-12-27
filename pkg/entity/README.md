# entity (pkg/entity)

The entity system of Coagulate: entity storage, physics, collision, tracking packets and every entity type. The vanilla Java Edition 26.4.1 server is the specification (see `AGENTS.md`).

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
- Blocks come from `world.Level`. Entity code takes `mut lvl: world.Level` as a parameter.
- One `Entity` struct has the fields of vanilla `Entity`. Type-specific state is in `Kind`. Vanilla virtual methods are functions that `match` on `Kind` (for example `default_gravity`, `tick_one`).
- To run code for one entity, `take` removes it from its slot and `put` returns it. Queries skip the entity that is out, as vanilla queries skip `this`.
- Output for players is `EntityWorld.out` (`Out.Tracking`, `Out.ToPlayer`, `Out.Near`). The server sends it and clears it.
- Random: each entity has a Java-exact `core.LegacyRandom` (LegacyRandomSource). Every vanilla call that draws from the entity random must draw here too, also for sounds and particles that the server does not send, so that later draws stay equal.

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
| `item.blood` | Item entities |
| `boat.blood` | Boats and rafts without a controlling player, entity pushing |
| `minecart.blood`, `minecart_types.blood` | Minecarts (default movement); furnace push and fuel, TNT fuse and explosion, hopper enabled state |
| `falling_block.blood` | Falling blocks: landing, `canSurvive`, `onLand`, fall damage on entities |
| `tnt.blood`, `explosion.blood` | Primed TNT; `ServerExplosion` (exploded blocks in Java `HashSet` order, damage and knockback, block drops, fire, explode packet) |
| `xp_orb.blood` | Experience orbs: movement, merging, following players, value splits |
| `projectile.blood`, `arrow.blood` | Projectile base, thrown items (snowball, egg, ender pearl, experience bottle, splash potion), arrows, spectral arrows, tridents |
| `hit.blood` | Ray clips (`BlockGetter.clip`), `ProjectileUtil` entity hit tests |
| `hurting.blood` | AbstractHurtingProjectile: large and small fireballs, dragon fireballs, wither skulls, wind charges (wind burst explosion) |
| `misc_projectile.blood` | Shulker bullets, llama spit, evoker fangs, eyes of ender, firework rockets (free flight, explosion damage), fishing hooks without a player |
| `effect_entities.blood` | Area effect clouds, end crystals, lightning bolts |
| `hanging.blood` | Block-attached entities: item frames, glow item frames, paintings, leash knots, cushions (survival checks, drops) |
| `simple_entities.blood` | Markers, block/item/text displays (entity data and NBT), interactions, ominous item spawners |
| `save_more.blood` | NBT of the types above |
| `spawning.blood`, `spawn_placement.blood` | Natural spawning (`NaturalSpawner`, mob caps, spawn potential, biome spawn lists) and `SpawnPlacements` |
| `players.blood` | `PlayerInfo`: what entity code knows about players |
| `save.blood` | Entity NBT save and load |
| `save_types.blood` | NBT of falling blocks, TNT, orbs, projectiles, boats and minecarts; block state and item stack codecs |
| `tracking.blood` | Tracking and update packets (`ServerEntity`, `ChunkMap.TrackedEntity`) |
| `living.blood`, `living_tick.blood`, `living_damage.blood` | LivingEntity state, tick, travel, jumping, damage, knockback, death, fall damage, effects |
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

Verified against vanilla: shape collision and joins (4,000 random cases, 5,441 block shapes), `Mth.sin` table and `Mth.atan2`, item entity physics (8 scenarios), boats (4), minecarts (4), falling blocks, TNT with explosion knockback, experience orbs, thrown projectiles, arrows, furnace, TNT and hopper minecarts (29 scenarios), entity NBT of 44 types against `/data get entity` output, hurting projectiles, llama spit, shulker bullets, eyes of ender, fireworks, evoker fangs and area effect clouds (13 more trace scenarios), mob physics: pig (6 scenarios), cow, sheep, chicken, zombie, skeleton, creeper, and the creeper fuse. Mob AI and pathfinding are ported but not compared with vanilla yet (vanilla seeds the mob random from the clock).

Known gaps: natural spawning needs heightmaps, light and the entity-ticking chunk set from the server (closure parameters), and only spawns the mob types that `new_mob` makes; display transformation, brightness and text entity data; fishing hooks of players; attached fireworks; block loot tables (explosion drops use the block item), projectile block reactions and effects on living targets, hopper minecart item pickup, container items of minecarts (kept as saved NBT), item stack components in projectile NBT; entity tracking still lives here (`tracking.blood`) and moves to the server tracker later; collision contexts (scaffolding, powder snow, fluids for striders) are not modelled; no villagers, raids or brain-based mobs yet.
## Data and events

pkg/entity does not depend on pkg/protocol. Entity data values are `DataValue` and `DataEntry` (`data_value.blood`): one variant per vanilla serializer kind, with registry holders as `Holder { serializer, id }`, VarInt enums as `Enum { serializer, value }` and other values as vanilla wire bytes (`Opaque`). Item stacks are `component.Stack`. What players must see goes into `EntityWorld.out` as `Event` values (`events.blood`); the server turns them into packets in `server/game/entity_wire.blood`.
