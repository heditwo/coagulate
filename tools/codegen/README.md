# Code generator for `pkg/vanilla`

`gen.py` reads the output of the vanilla data generator and writes the Blood package `vanilla` to `pkg/vanilla/`.

> **Warning:** `pkg/vanilla/` contains data that comes from Mojang. It is in `.gitignore`. Do not commit it, and do not copy it to other paths in the repository.

```mermaid
flowchart LR
    J[server.jar 26.4.1] -->|tools/vanilla/datagen.sh| D["~/.cache/coagulate/datagen/26.4.1/generated"]
    J -->|version.json| G
    D --> G[tools/codegen/gen.py]
    T[tools/codegen/templates/*.blood] --> G
    G --> P["pkg/vanilla/ (gitignored)"]
```

## Layout

| Path | Content |
|---|---|
| `gen.py` | Entry point: command line, runs the steps, writes `pkg/vanilla/` and `harness.json`. |
| `generator/` | Generator modules (Python standard library only). Shared: `common` (errors, Blood literal and table writers), `wire` (VarInt, strings), `nbt` (Registry Data NBT), `trace` (parsers for captured packet bodies), `model` (reads the reports, the captures and the extractor output). One module for each output area: `protocol`, `blocks`, `config`, `commands`, `recipes`, `items`, `extracted`, `data_pack`, `harness`. |
| `templates/` | Hand-written Blood API and tests. The generator copies them into `pkg/vanilla/`. |
| `extractor/` | Gets the data that the reports do not contain. `extract.sh` runs `coagulate/extract/Extract.java` on the vanilla classes in a JVM. `entity_nbt.py` and `block_entity_nbt.py` ask a private vanilla server, through the shared lab code in `lab.py` (server start on loopback and free ports, RCON, the SNBT parser and the comparison of captures). |
| `traces/` | `capture.py` records vanilla packets. `compare.py` compares the generated packet bodies with them. |

The generated `pkg/vanilla/README.md` points to this file.

## Run the generator

You need Python 3 (standard library only). Run it from any folder:

```sh
python3 tools/codegen/gen.py
```

- If the data generator output is missing, `gen.py` runs `tools/vanilla/datagen.sh` first (on the x570 through `x570-run`, see below). This downloads the server jar and needs Java 25 from `mise.toml`. Use `--no-datagen` to stop with an error instead.
- The run takes approximately 0.3 seconds. The output is deterministic: the same input gives the same files. The last line shows a SHA-256 of all files. `pkg/vanilla/README.md` also records it.
- `gen.py` writes into a temporary folder and then replaces `pkg/vanilla/` in one step. Files that do not change keep their time stamps.

Options:

| Option | Default | Use |
|---|---|---|
| `--version` | `26.4.1` | Minecraft version |
| `--cache` | `$COAGULATE_CACHE` or `~/.cache/coagulate` | Cache root |
| `--generated` | `<cache>/datagen/<version>/generated` | Data generator output |
| `--jar` | `<cache>/jars/<version>/server.jar` | Jar that contains `version.json` |
| `--out` | `pkg/vanilla` | Output folder |
| `--no-datagen` | off | Do not run `tools/vanilla/datagen.sh` |
| `--check` | off | Write nothing. Exit with status 1 and list the files when the output folder differs from what `gen.py` makes, for example a stale `pkg/vanilla` after `git merge main`. |

Then test the package:

```sh
export PATH="$HOME/.blood/bin:$PATH" MISE_QUIET=1
blood check pkg/vanilla
blood test pkg/vanilla
blood test pkg/vanilla -k any --seeds 1000   # more cases for the property tests
blood lint vanilla
```

## Extractor (data the reports do not contain)

`tools/codegen/extractor/extract.sh` compiles `tools/codegen/extractor/coagulate/extract/Extract.java` against the vanilla server jar and its libraries (from `tools/vanilla/datagen.sh`), runs it in a JVM with Java 25 from `mise.toml`, and writes JSON to `~/.cache/coagulate/extract/<version>/`. It takes approximately 15 seconds. `gen.py` runs it when the output is missing (`--no-extract` stops with an error instead, `--extract DIR` reads another folder).

JVMs must not run on the main Coagulate machine (see `AGENTS.md`). `gen.py` therefore runs `extract.sh` and `tools/vanilla/datagen.sh` on the x570 through `x570-run` (`~/.local/share/coagulate/bin/x570-run`, or `$COAGULATE_X570_RUN`), which syncs `~/.cache/coagulate` back. To run the extractor by hand: `x570-run tools/codegen/extractor/extract.sh`. On another machine, pass `--local-jvm` to run them locally.

The extractor is our own code: it only calls the public vanilla API (and reads a few private fields by reflection: fire odds, attribute supplier instances). It contains no Mojang code and is committed. Its output is Mojang-derived and stays in the cache and in the gitignored `pkg/vanilla`.

| File | Content |
|---|---|
| `blocks.json` | Per block: class, class chain up to `Block` and all interfaces. `path_types`: the vanilla `PathType` enum names in ordinal order. Per block state: `path_type_raw` (see below), `pathfindable` (`isPathfindable` for LAND, WATER, AIR), `heightmap_opaque` (`Heightmap.Types.isOpaque` for each type, in id order), collision, outline, interaction, occlusion, support and 6 face occlusion shapes (boxes), face sturdiness for each direction and support type, hardness, light emission and dampening, skylight, solidity and other flags, replaceable, map color, piston push reaction, sound set, instrument, fluid state, random ticking, block entity. Per block: explosion resistance, friction, speed and jump factors, fire burn and ignite odds, dynamic shape, item. |
| `items.json` | Item class name, the block of each block item, crafting remainder, and the default components as SNBT: `DataComponentMap.CODEC` with registry NBT ops, then `Tag.toString()` (the whole compound and each component value). |
| `entities.json` | Entity type dimensions and eye height, tracking range, update interval, category, flags, default loot table. |
| `entity_details.json` | Entity class, synchronised entity data fields (id, field name, declaring class, serializer id) and their default values as wire bytes, entity data serializer names, default attributes of living entities, spawn placement type and heightmap. |

Entity data defaults: the extractor allocates each entity without its constructor, defines the 8 `Entity` fields as the `Entity` constructor does (checked with `javap -c`), and calls `defineSynchedData`. It gives the entity a level whose registry access has the static registries and the vanilla dynamic registries (from `VanillaRegistries.createWorldLookup`) with entries in sorted identifier order, the network order. It runs twice with different random seeds and marks defaults that differ (`random`). `worldgen/material_rule` cannot be rebuilt this way and is left out; entity data does not use it.
| `attributes.json` | Default value, range, client sync, sentiment. |
| `effects.json` | Category, color, beneficial, attribute modifiers. |
| `game_rules.json` | Game rule id, value type, category, default value, feature flag, and the `MinMaxBounds` of integer rules (only the limits that are set). |
| `sound_sets.json` | Block sound sets as vanilla decodes them: volume, pitch and the five sounds (registry key, inline sound event, or none). |
| `enums.json` | Vanilla enums that the reports do not list, in enum order: `PathComputationType`, `MobCategory` (spawn cap, friendly, persistent, despawn distances), `Heightmap.Types` (key, network id, sent to the client, kept after worldgen), `SoundSource` names, `PathType` (id, malus). |
| `commands_order.json` | The child order of every node of the dedicated server's command suggestion tree (see below). |
| `registry_nbt.json` | Every synced registry entry as vanilla sends it to a client without known packs: `RegistrySynchronization.packRegistries` with the server's registry ops, as network NBT in hex. |
| `recipes.json` | Every recipe display entry (display id, recipe, wire bytes) from vanilla `RecipeManager.unpackRecipeInfo` with the data pack recipes and item tags. |
| `components_particles.json` | Data component types: transient, ignore swap animation, NBT fallback on the wire. Particle types: options class, override limiter. |

`blocks.json` also has the block entity type of each block.

`entity_nbt.json` comes from a real vanilla server, not from the extractor: `tools/codegen/extractor/entity_nbt.py` (run it with `x570-run python3 tools/codegen/extractor/entity_nbt.py`; `gen.py` runs it this way when the file is missing). It starts a private server with the default `server.properties`, except RCON, offline mode, free ports, a flat world and seed 123456789. It makes 100 marker entities at (0.5, -60, 0.5), and for each summonable entity type it sends one RCON command, `execute as <markers> at @s run execute summon <type> run data get entity @s`. That command summons the type 100 times, and each entity is saved in the same command that makes it, before any tick. It does this on two servers with new worlds. It records the first text that vanilla prints, and the NBT paths whose values differ between the summons or between the two runs, as vanilla-against-vanilla proof for normalisation. Lists of compounds with an `id` (attributes, modifiers) are compared by id (`attributes[minecraft:max_health].base`), and `attributes (order)` marks a list order that changes. A path also covers its sub-paths. The attribute list order comes from an identity hash map. Two new JVMs often give the same identity hashes, so one capture does not always show the change. A capture on 2026-12-26 showed it, so the script marks it for every type with two or more attributes. Values that are random only rarely (such as held items) can still be missing from one capture. A capture takes approximately 1 minute.

Output folders: all worktrees share `~/.cache/coagulate`, and branches can have different extractor versions. `gen.py` therefore writes the extractor output to `~/.cache/coagulate/extract/<version>/by-source/<hash>/`, where `<hash>` is the first 16 hex digits of a SHA-256 of all files in `tools/codegen/extractor/` (the Java extractor, `extract.sh` and the lab captures). A branch with a different capture script therefore gets its own folder: otherwise it would run the capture again over another branch's output, and the random values in the captures (UUIDs) would change `pkg/vanilla` each time. Branches with the same extractor share one folder, and a different extractor cannot overwrite it. Use this folder when you need a stable copy of one version (`gen.py` prints nothing about it; list `by-source/` or compute the hash). After a successful run, `gen.py` copies the JSON files, including `harness.json`, to `~/.cache/coagulate/extract/<version>/` for the tools that read that fixed path. The fixed path has the files of the last branch that ran `gen.py`. `extract.sh <version> [folder]` and `entity_nbt.py --extract-dir <folder>` write their output to the folder. Their build files and lab worlds go to new temporary folders in `~/.cache/coagulate/tmp/`, which `x570-run` never syncs, and the lab server uses free ports on `127.0.0.1` only (`server-ip=127.0.0.1` also binds RCON). So runs from several worktrees and the cache syncs of other agents cannot change a running job. A failed capture keeps its lab folder and `server.log` there.

Concurrent runs: `gen.py` takes a lock (`.lock-extract`, `.lock-entity_nbt` in the output folder) before it checks a stamp, and holds it while the tool runs, so for one extractor version only one run starts the tool and the others then find its stamp. The copy to the fixed folder takes `.lock-publish` there, and every file (also `harness.json` and the stamps) is written to its own temporary file and renamed, so a reader never sees a part of a file. `tools/codegen/test_gen.py` tests both with two concurrent writers: `python3 -m unittest discover -s tools/codegen -p 'test_*.py'`.

In each output folder, `block_entity_nbt.json` also comes from the lab: `tools/codegen/extractor/block_entity_nbt.py` places the first block of each block entity type (in block registry order) at 0 -60 0 with `setblock` and reads it back with `data get block`, five times on each of two servers, and records the text and the paths that differ. `setblock moving_piston` leaves no block entity, so the piston type has none. It takes approximately 30 seconds.

`gen.py` writes `stamp-extract.sha256` and `stamp-entity_nbt.sha256`, `stamp-block_entity_nbt.sha256`: a SHA-256 of the tool source. When the tool source changes, `gen.py` runs the tool again (with `--no-extract`, it stops with an error), so an old cache (for example a restored CI cache) cannot give old data.

`gen.py` also writes `harness.json` to the same folder for the Python harness: `block_states` (list index = state id: block, hardness, requires correct tool, `minecraft:mineable/*` tags of the block), `items` (list index = item id: max stack size, max damage, `tool`, `food` and `consumable` components as in the reports) and `entity_types` (list index = type id: width, height, eye height) and `block_tags` (resolved block tags: name to block ids, for the tags in tool rules). The other JSON files are also in id order.

Each shape in `blocks.json` has its boxes and the exact vanilla `VoxelShape`: class (`CubeVoxelShape`, `ArrayVoxelShape`, `SliceShape`), grid size and coordinates per axis (`getCoords`), the full cells of the discrete shape (bit `(x * ySize + y) * zSize + z`, little-endian bytes of `BitSet.toByteArray`), first and last full cell per axis, whether the coordinate list of each axis is a `CubePointRange` (`coords_is_cube_range`; one shape can mix it with `DoubleArrayList`), and whether it is `Shapes.block()` or `Shapes.empty()` itself. Shapes with the same boxes but a different grid or different coordinate list classes are separate shapes.

The extractor binds the vanilla data pack tags of blocks, fluids and items before it reads anything, as a vanilla server does: many block state checks use tags (for example `isSuffocating` uses `BlockTags.CAUSES_SUFFOCATION`, and the path types use the `pathfinding_*` tags, `FENCES`, `WALLS` and `FluidTags.LAVA`). Before 2026-12-27 the tags were not bound, and the `suffocating` flag was false for 2,927 states that suffocate in vanilla, for example stone.

`path_type_raw` is the raw ground-mob path type of the state alone: vanilla `WalkNodeEvaluator.getPathTypeFromState`, called with a block getter that has the state at every position. It is the `PathType` enum name. It does not include the checks that use other blocks or the mob: the block below (`WALKABLE`, `ON_TOP_OF_*`), the neighbour checks (`*_IN_NEIGHBOR`, `BIG_MOBS_CLOSE_TO_DANGER`), mob size, abilities and malus.

Shapes are taken for an empty world at the origin, with no entity context: the collision shape is `getCollisionShape(EmptyBlockGetter.INSTANCE, BlockPos.ZERO)`, which is the state cache or `getCollisionShape(..., CollisionContext.empty())`, the same value; blocks with `has_dynamic_shape` (shulker boxes, moving pistons) need their block entity for the real shape.

`spawn_predicate` is the kind of `BlockBehaviour.Properties.isValidSpawn`. Vanilla sets it with lambdas and method references that have no stable name, so the extractor calls the predicate with probe states (stone, air, glowstone) and probe entity types (zombie, ocelot, parrot, polar bear, blaze). It fails on a result pattern that it does not know. `Default` is vanilla's default predicate: the top face of the state is sturdy and its light emission is below 14. The caller evaluates it with its own level.

## Feature packs

`generator/feature_packs.py` writes `vanilla.feature_pack` from the jar's built-in feature packs (`data/minecraft/datapacks/<id>/`: `minecart_improvements`, `redstone_experiments`, `trade_rebalance`). The functions are `ids()`, `meta(id)` (the `pack.mcmeta` text), `files(id)` (the paths under `data/`) and `get(id, path)`. The text is as in the jar, so `pkg/datapack` needs no files at run time.

## Potions

`vanilla.potion` holds the potion registry entries of `Potions.java`. `base_name(potion)` is `Potion.name()`, the base of the translation keys. `effects(potion)` gives the `MobEffectInstance`s in order: effect id, duration, amplifier, ambient, visible and show icon. `has_instant_effects(potion)` is `Potion.hasInstantEffects`. The color of each effect is `vanilla.effect.color`, and the potion tags are data pack tags (`vanilla.config.tag`).

## Entity classes

`vanilla.entity.class_chain(type)` gives the simple class names from the entity type's class up to `Entity`. `extends(type, class)` is vanilla's `instanceof` for a class, for example `Zombie`, `Monster`, `Animal`, `AbstractFish` or `Raider`. `interfaces(type)` and `implements(type, interface)` do the same for interfaces, for example `Enemy`, `NeutralMob` or `Bucketable`. The extractor reads the class from the type argument of each `EntityType` constant.

## Sulfur cube archetypes

`generator/sulfur.py` writes `vanilla.sulfur_cube_archetype` from the data pack files `data/minecraft/sulfur_cube_archetype/*.json` (vanilla `SulfurCubeArchetype`). An archetype is an entry id of the synchronised `sulfur_cube_archetype` registry. Functions: `items_holder_set`, `items` (resolved item ids), `for_item`, `modifiers` (`Modifier`: attribute id, modifier id, amount, `Operation`), `buoyant`, `explosion`, `contact_damage` (the amount stays as its FloatProvider JSON), `knockback`, `sounds` (sound event ids), `location_based_effects_json` (the enchantment effect JSON list).

## Java enums and number constants

`generator/java.py` writes `pkg/vanilla/java_data.blood` from `enums.json`. The extractor lists the classes in `JAVA_ENUMS` and `CONSTANT_CLASSES` (`Extract.java`); add a class there to generate it.

- `vanilla.java.<enum>` for each enum, for example `pose`, `difficulty`, `equipment_slot`, `dye_color`, `panda_gene`, `fox_variant`, `display_billboard`, `item_display_context`: one `pub const` per constant with its ordinal; `count()`, `name(ordinal)`, `by_name(name)`; `serialized_name` and `by_serialized_name` when the enum is `StringRepresentable`; `id` and `by_id` when it has `getId()` or `id()`. `equipment_slot` also has `index` and `slot_type` (an ordinal of `equipment_slot_type`).
- `vanilla.entity_event` (`EntityEvent`), `vanilla.level_event` (`LevelEvent`): every static final number field, with the Java type (`i8` for `byte`, `i32` for `int`).
- `vanilla.flag.<class>`: the static final number fields with `FLAG` in the name, for example `vanilla.flag.entity.FLAG_INVISIBLE`, `vanilla.flag.armor_stand.CLIENT_FLAG_MARKER`, `vanilla.flag.mob.MOB_FLAG_NO_AI`.

- `vanilla.game_event.vibration_frequency(event)` (`VibrationSystem.getGameEventFrequency`, 0 for events without one) and `resonance_event(frequency)` (`getResonanceEventByFrequency`, frequencies 1 to 15), with entry ids of the `game_event` registry.

- `vanilla.memory.saved_codec(memory)`: the `SavedCodec` (`Unit`, `Bool`, `Int`, `Long`, `Uuid`, `BlockPos`, `GlobalPos`, `GlobalPosList`, `GlobalPosSet`) of a memory type that vanilla saves in `Brain.Packed`, or None. A memory type keeps only its `ExpirableValue` codec, so the extractor finds the kind as the first sample value that the codec encodes (the unit codec ignores its value, so a plain `Object` tests it first). An unknown codec fails the extraction.

## Compare with vanilla captures

`capture.py` joins a vanilla server in offline mode and records each packet body (state, direction, id, name, hex body) to JSONL. `compare.py` compares the generated bodies with the captured bodies. The captures are Mojang-derived. They stay in `~/.cache/coagulate/traces/codegen/`.

1. Start a local vanilla 26.4.1 server with `online-mode=false`, `white-list=false`, `network-compression-threshold=-1` and `server-port=25599`. Put the player `Codegen4` in `ops.json` with level 4. (The 26.4.1 server writes `white-list=true` when it starts the first time.)
2. Record three joins:

   ```sh
   T=~/.cache/coagulate/traces/codegen
   python3 tools/codegen/traces/capture.py --name Codegen0 --known-packs core  --out $T/join-core-level0.jsonl
   python3 tools/codegen/traces/capture.py --name Codegen4 --known-packs core  --out $T/join-core-level4.jsonl
   python3 tools/codegen/traces/capture.py --name Codegen4 --known-packs empty --out $T/join-empty-level4.jsonl
   ```

3. Run `python3 tools/codegen/gen.py`, then `python3 tools/codegen/traces/compare.py`. The exit status is not zero if a body differs.

The reports do not contain two orders:

- The child order of command nodes. Brigadier keeps children in registration order, and the report sorts them by name. The extractor writes the order of the dedicated server's command suggestion tree (`commands_order.json`: `Commands.createVanilla(DEDICATED)`, the tree that `SuggestionBox.toPacket` sends), so `gen.py` needs no capture for it. Only the children of `/gamerule` change from one vanilla run to the next: `GameRuleCommand` adds them in `GameRules.visitGameRuleTypes` order, a `Reference2ObjectOpenHashMap` keyed by identity. The level-4 captures of five vanilla runs give five different orders. `gen.py` uses the game rule registry order there (short name, then `minecraft:` name), one order that vanilla can send, so that the output does not change between extractor runs. If `join-core-level4.jsonl` exists (`--commands-trace`), `gen.py` checks that the generated level-4 body is byte-identical to it, with the capture's own `/gamerule` order, and fails if not.
- The key order of NBT compounds. Each key order comes from the field order of a codec and from hash maps. `gen.py` takes it from `registry_nbt.json`, vanilla's own network encoding, and checks that each generated entry is byte-identical to it. Only the environment attribute maps (`attributes` of biomes and dimension types) and the timeline tracks (`tracks`) change order from one vanilla run to the next: their keys hash by object identity. For these maps `gen.py` keeps its own fixed order, so that the output does not change between extractor runs, and compares them with the vanilla order of the same map. If `join-empty-level4.jsonl` exists (`--registry-trace`), every entry must also be byte-identical to it in the same way (601 of 601).

The values come from the data generator output and are checked against vanilla's encoding. The output is the same with and without captures. `pkg/vanilla/README.md` records the source of each order. Use `--no-commands-trace` and `--no-registry-trace` to switch the captures off. A capture that is present but has no records is an error, not a fallback: the Commands capture must hold a Commands packet, and the Registry Data capture must hold every synced entry with full NBT, equal to the generated NBT (601 of 601 today). The golden test `registry data and commands match the vanilla capture` also fails for a present capture that does not hold one Registry Data packet for each synced registry (34) and exactly one Commands packet; only an absent file skips it.

### Results (26.4.1)

| Body | Result |
|---|---|
| Registry Data, known pack `minecraft:core` confirmed | All 34 bodies byte-identical. Vanilla sends names only (no NBT) when the client echoes `minecraft:core 26.4.1`. |
| Registry Data, empty known-pack reply | Vanilla sends full NBT for every entry. All 601 entries byte-identical with vanilla's own encoding and with the capture, with or without captures, apart from the order inside environment attribute maps (`attributes`) and timeline tracks (`tracks`). Their keys hash by object identity, so vanilla changes that order on each start (586 entries are byte-identical, 15 differ only in that order). |
| Update Tags | Same registries, tags and entry ids in the same entry order. The order of registries and of tags is different. Vanilla changes this order each time it starts (two vanilla runs give different bytes), so `compare.py` compares them as maps. |
| Commands, level 4 and level 0 | Byte-identical (33,288 and 244 bytes) with the captures, with or without them, apart from the `/gamerule` child order, which vanilla changes on each start. |

| Update Recipes | Same item sets and the same stonecutter list (in sorted recipe id order). The item order inside the sets is different; vanilla keeps them in hash sets, and two vanilla runs give different bytes. |
| Recipe Book Add (join, new player) | Identical (`00 01`). |
| Recipe Book Add (first tick) | Identical. |
| Update Advancements (first tick) | Identical except the completion times. |

`compare.py` also reads the harness traces (`~/.cache/coagulate/traces/java-ref/*.jsonl`, `"type": "frame"` records) and finds the command level of a trace from the tree size. Checked against `known-packs-core.jsonl`, `known-packs-none.jsonl`, `op0.jsonl` and `op4.jsonl`: no value differences.

`compare.py` checks the recipe book and the advancements only for a new player (empty recipe book at join). A returning player gets the known recipes at join.

Rules that came from the captures (format facts, recorded in `gen.py`):

- A tag slot display writes `0` before the tag name. Each advancement without a display has 8 more zero bytes after the telemetry flag. Progress criteria are in Java `HashMap` order.
- Commands: `publish` and `unpublish` are integrated-server commands, and `gamerule max_minecart_speed` needs a feature flag that is not on. A dedicated server sends none of them. `/execute run` and `/return run` redirect to the root (the report leaves this out, MC-184512). `minecraft:time` writes a flags byte and an optional int minimum, as the numeric ranges do. A node that needs a level above 0 has the restricted flag `0x20`. Suggestion providers are entry ids of `minecraft:command_suggestion_type`; `minecraft:literal` adds a list of strings.

## What the generator checks

`gen.py` stops with an error if the input breaks one of these rules:

- Packet ids, registry protocol ids and entry ids are dense (0 to n-1).
- `blocks.json` has the same blocks as the block registry. State ids follow registry order, each block has contiguous states and exactly one default state, and each state id agrees with the property order (properties sorted by name, the last one changes fastest).
- Each synchronised registry has data. Each entry gives network NBT that decodes back to the same value.
- The entries and tags that the vanilla client needs (research/19) are present.
- Each tag reference resolves. A missing optional (`"required": false`) reference is skipped.
- Each command argument type is in `minecraft:command_argument_type`, and each redirect target exists.

## Files

The generator copies the hand-written files in `templates/` and writes the `*_data.blood` files from the data.

| File | Kind | Content |
|---|---|---|
| `README.md` | generated | Pointer to this file, version, order sources, content SHA-256 |
| `package.blood` | generated | `Package { name: "vanilla", caps: [] }` |
| `version_data.blood` | generated | From `version.json` in the jar: `vanilla.VERSION_NAME`, `VERSION_ID`, `SERIES_ID`, `STABLE`, `BUILD_TIME_EPOCH_SECONDS` (`build_time` as Unix seconds), `PROTOCOL_VERSION`, `DATA_VERSION`, pack formats |
| `packet.blood`, `packet_data.blood` | template, generated | Packet ids |
| `registry.blood`, `registry_data.blood` | template, generated | `vanilla.Registry` and its tables |
| `id_data.blood` | generated | One constant for each registry entry |
| `block.blood`, `block_data.blood` | template, generated | Block states |
| `config.blood`, `config_data.blood` | template, generated | Configuration phase data |
| `command.blood`, `command_data.blood` | template, generated | Command tree |
| `*_tests.blood` | template | Tests |

## Public API

All ids are `u32`. Functions that take an id from outside the server return `Option` and never trap.

### Version

`vanilla.VERSION_NAME` (`"26.4.1"`), `vanilla.VERSION_ID` (`"26.4.1"`), `vanilla.SERIES_ID` (`"main"`), `vanilla.STABLE` (`true`), `vanilla.BUILD_TIME_EPOCH_SECONDS` (`1797518077`, from `2026-12-17T14:34:37+00:00`), `vanilla.PROTOCOL_VERSION` (`779`), `vanilla.DATA_VERSION` (`5141`), `vanilla.DATA_PACK_FORMAT_MAJOR`/`MINOR`, `vanilla.RESOURCE_PACK_FORMAT_MAJOR`/`MINOR`.

### Packets (`vanilla.packet`)

- Constants: `vanilla.packet.<state>.<direction>.<NAME>`, for example `vanilla.packet.configuration.clientbound.REGISTRY_DATA` (7). The name is the packet identifier from `packets.json` in upper case.
- `State { Handshake, Status, Login, Configuration, Play }`, `Direction { Clientbound, Serverbound }`.
- `count(state, direction) -> u32`, `name(state, direction, id) -> Option<str>` (`"minecraft:login"`), `id(state, direction, name) -> Option<u32>`.

### Registries (`vanilla.Registry`)

There are 131 registries: the 97 static registries from `registries.json` (index = protocol id), then the 34 synchronised registries in the order of the Registry Data packets. Entries of a synchronised registry are sorted by identifier, as the vanilla server loads them.

- Constants: `vanilla.Registry.BLOCK`, `vanilla.Registry.WORLDGEN_BIOME`, `vanilla.Registry.DAMAGE_TYPE`, ...
- `vanilla.registry_count()`, `Registry.at(index)`, `Registry.by_name(name)`.
- `r.index()`, `r.name()`, `r.is_static()`, `r.is_synced()`, `r.protocol_id() -> Option<u32>`, `r.len()`, `r.contains(id)`, `r.default_entry()`, `r.entry_name(id) -> Option<str>`, `r.entry_id(name) -> Option<u32>`.
- Entry constants: `vanilla.id.<registry>.<ENTRY>`, for example `vanilla.id.block.STONE`, `vanilla.id.item.DIAMOND_SWORD`, `vanilla.id.worldgen_biome.PLAINS`, `vanilla.id.dimension_type.OVERWORLD`. A `/` in the registry name becomes `_`. Characters other than letters and digits become `_`. A name that starts with a digit gets `N` in front (`vanilla.id.jukebox_song.N11`).
- Lookups by name accept an identifier without a namespace and add `minecraft:`.

### Block states (`vanilla.block`, `vanilla.block_state`)

- `STATE_COUNT` (37,840), `BLOCK_COUNT` (1,311). Block ids are `vanilla.Registry.BLOCK` entry ids.
- `vanilla.block_state.<BLOCK>`: the default state id of each block, for example `vanilla.block_state.GRASS_BLOCK`.
- `is_valid_state`, `is_valid_block`, `block_of(state)`, `first_state(block)`, `state_count(block)`, `default_state(block)`, `name(block)`, `by_name(name)`.
- Properties are in name order: `property_count(block)`, `property_name(block, i)`, `property_index(block, name)`, `value_count(block, i)`, `property_values(block, i)`.
- `value_index(state, i)`, `value(state, name)`, `with_value_index(state, i, value)`, `with_value(state, name, value)`.
- `state_string(state)` gives `minecraft:oak_stairs[facing=east,half=bottom,shape=straight,waterlogged=false]`. `parse_state(text)` reads that form. Properties that the text leaves out keep their default values.

The tables use approximately 90 KB of source. A state id maps to its block with a binary search over the first state of each block, and to its property values with the mixed-radix rule.

### Configuration phase (`vanilla.config`)

- `KNOWN_PACK_NAMESPACE` (`"minecraft"`), `KNOWN_PACK_ID` (`"core"`), `KNOWN_PACK_VERSION` (`"26.4.1"`), `FEATURE_VANILLA` (`"minecraft:vanilla"`).
- `SYNCED_REGISTRY_COUNT` (34), `synced_registry(i)`, `synced_registries()`.
- `entry_nbt(r, id) -> Option<Vec<u8>>` and `push_entry_nbt(mut out, r, id) -> bool`: network NBT of one entry (tag type byte, then the payload, no root name). The root is a compound, or a list for `dispense_behavior`.
- `push_registry_data(mut out, r, with_nbt) -> bool`: writes the body of clientbound Registry Data (registry identifier, entry count, then each entry identifier with optional NBT). Use `with_nbt: false` only when the client confirmed `minecraft:core` with `KNOWN_PACK_VERSION`.
- `TAG_REGISTRY_COUNT` (16), `tag_registry(i)`, `tag_registries()`, `tag_count(r)`, `tag_name(r, i)`, `tag_index(r, name)`, `tag_entries(r, i) -> Vec<u32>` (nested tags are resolved).
- `push_update_tags(mut out)`: writes the body of clientbound Update Tags (60,905 bytes, the same size as the vanilla 26.4 capture in research/19).

The `push_*` functions write only the packet body. The caller adds the packet id and the frame.

### Flat world and chunks (`vanilla.dimension`)

- `min_y(dimension_type)`, `height`, `section_count`, `logical_height`, `has_skylight`, `has_ceiling`. Use `vanilla.id.dimension_type.OVERWORLD` (0).
- `vanilla.dimension.BIOME_BITS` (7) and `vanilla.block.STATE_BITS` (16): bits for one entry of the global palettes.
- Layer states: `vanilla.block_state.BEDROCK`, `STONE`, `DIRT`, `GRASS_BLOCK`. Biome: `vanilla.id.worldgen_biome.PLAINS`.

### Recipes and advancements for a new player (`vanilla.recipe`)

Vanilla sends Update Recipes and an empty Recipe Book Add at join. On the first tick, the advancement `recipes/decorations/crafting_table` completes (its criterion `minecraft:tick`), and vanilla sends a second Recipe Book Add and Update Advancements.

- `push_update_recipes(mut out)`: the item property sets (furnace, blast furnace, smoker, campfire, smithing and brewing inputs) and the 382 stonecutter recipes.
- `push_join_recipe_book_add(mut out)`: no entries, replace = true.
- `push_first_tick_recipe_book_add(mut out)`: the crafting table recipe display, replace = false.
- `push_first_tick_advancements(mut out, now_ms)`: `recipes/decorations/crafting_table` and `recipes/root` with their progress. `now_ms` is the completion time in Unix milliseconds.
- `RECIPE_COUNT`, `DISPLAY_COUNT`, `display_id(recipe)` (first display), `recipe_displays(recipe) -> Vec<u32>`, `display_recipe(id)`, `push_entry(mut out, display)` and `entry_body(display)` (one Recipe Book Add entry without the flags byte). The extractor builds the entries with vanilla `RecipeManager.unpackRecipeInfo` and encodes them with `RecipeDisplayEntry.STREAM_CODEC`: 1,798 displays from 1,791 recipes (`map_cloning` has 8; brewing, banner duplicate and 8 special recipes have none). All 163 entries in the vanilla traces match byte for byte.

The generator derives these from the recipe and advancement data, including the brewing item sets (`minecraft:brewing` recipes, `input` and `reagent`).

### Block arguments, texts and items (`vanilla.block`, `vanilla.lang`, `vanilla.item`)

- `vanilla.block.read_argument(text, start) -> Result<Argument, ArgumentError>` reads a block state argument such as `oak_stairs[facing=east]` as vanilla commands do (Brigadier string rules, quoted values, spaces). `Argument` has `state` and `end`; a `{` at `end` starts block entity data, which the caller reads. `ArgumentError` has the translation `key`, `args` and the `cursor`; `e.message()` gives the English text. Keys: `argument.block.id.invalid`, `argument.block.tag.disallowed`, `argument.id.invalid`, `argument.block.property.unknown`, `.invalid`, `.duplicate`, `.novalue`, `.unclosed`, `parsing.quote.expected.end`, `parsing.quote.escape`.
- `vanilla.command.error_context(input, cursor)` gives the context that vanilla adds after a syntax error (`...`, 10 characters before the cursor, the rest of the input, `<--[HERE]`). Message plus context is the vanilla RCON reply; a test pins four real replies from a vanilla 26.4.1 server.
- `vanilla.lang.text(key)` and `vanilla.lang.format(key, args)`: the 8,281 English texts of the server: `assets/minecraft/lang/en_us.json` in the server jar after `assets/minecraft/lang/deprecated.json` as vanilla `Language.loadDefault` applies it (`DeprecatedTranslationsInfo.applyToMap`: 477 keys removed, then 165 renames in file order, such as `commands.setworldspawn.success.new` to `commands.setworldspawn.success`). Formats `%s`, `%1$s` and `%%`.
- `vanilla.item.max_stack_size(item)`, `max_damage(item)`, `default_components(item)` (entry ids of `minecraft:data_component_type`), `has_default_component(item, type)`, from `reports/minecraft/components/item`.

### Extracted properties

- `vanilla.shape`: `kind`, `is_cube`, `first_full`, `last_full`, `full_bits`, `size(shape, axis)`, `coords(shape, axis)`, `coord(shape, axis, i)`, `coords_is_cube_range(shape, axis)`, `is_full(shape, x, y, z)`, `is_block`, `is_empty`, `boxes`. `vanilla.block.collision_shape`, `outline_shape`, `support_shape`. `FULL_CUBE_SHAPE` is `Shapes.block()`, `EMPTY_SHAPE` is `Shapes.empty()`.
- `vanilla.block` per state: `shape(state, kind)` (`.Collision`, `.Outline`, `.Interaction`, `.Occlusion`, `.Support`), `face_occlusion_shape(state, direction)`, `shape_boxes(id) -> Vec<Aabb>`, `EMPTY_SHAPE`, `FULL_CUBE_SHAPE`, `hardness`, `light_emission`, `light_dampening`, `map_color`, `push_reaction`, `sound_set`, `instrument`, `fluid`, `fluid_amount`, `is_face_sturdy(state, direction, support)`, `flag(state, StateFlag)`. Directions: 0 down, 1 up, 2 north, 3 south, 4 west, 5 east.
- `vanilla.block` per block: `explosion_resistance`, `friction`, `speed_factor`, `jump_factor`, `burn_odds`, `ignite_odds`, `has_dynamic_shape`, `item`, `spawn_predicate` (`SpawnPredicate`: `Default`, `Never`, `Always`, `OcelotOrParrot`, `PolarBear`, `FireImmune`).
- `vanilla.item`: `block(item)`, `item_class(item)`, `crafting_remainder(item)`, `default_components_snbt(item)` (the whole default component compound as vanilla `Tag.toString()` writes it: sorted keys, no transient components), `default_component_snbt(item, component_type)` (one value).
- `vanilla.entity`: `width`, `height`, `eye_height`, `tracking_range`, `update_interval`, `category`, `flag(type, TypeFlag)`, `default_loot_table`, `entity_class`, `data_field_count`, `data_field(type, id) -> DataField`, `data_id(type, field)`, `serializer_name`, `has_attributes`, `default_attributes`, `default_attribute`, `spawn_placement`, `spawn_heightmap`, `summoned_nbt_text(type)` (what vanilla `/data get entity` prints after "<name> has the following entity data: " for an entity that `/summon` just made; see `entity_nbt.json` above), `summoned_nbt_varying(type)` (paths with random values).
- `vanilla.block_entity`: `default_nbt_text(type)` (what `/data get block` prints for a new block entity of the type after `setblock`; None for the piston), `default_nbt_block(type)` (the block that the capture placed), `default_nbt_varying(type)`. Ids are entry ids of `vanilla.Registry.BLOCK_ENTITY_TYPE`.
- `vanilla.attribute`: `default_value`, `range`, `is_syncable`, `sentiment -> Sentiment` (`Positive`, `Neutral`, `Negative`). `vanilla.effect`: `category`, `color`, `is_beneficial`, `is_instantaneous`, `effect_class`, `modifiers(effect, amplifier)`.

- `vanilla.block.offset_type(block)` (`.None`, `.Xz`, `.Xyz`), `max_offsets(block)`, `flag(state, .CollisionContextDependent)` (collision shape changes with the collision context, found by comparing several contexts: water, lava, scaffolding).
- `vanilla.block.bounce_restitution(block)`. `vanilla.entity.flag(type, .TrackDeltas | .HasUpdateInterval)`.
- `vanilla.entity.spawn_dimensions_scale`, `attachments(type, .Passenger|.Vehicle|.NameTag|.WardenChest)`, `data_default(type, id)` (value bytes of the default, without index and serializer id), `data_default_is_random(type, id)`.
- `vanilla.component`: `is_transient`, `ignores_swap_animation`, `uses_nbt_on_wire` (in 26.4.1 every component type is synchronised; types without their own stream codec use `ByteBufCodecs.fromCodecWithRegistries`, so the wire value is network NBT of the codec). `vanilla.particle`: `options_class`, `overrides_limiter`.
- `vanilla.block.sound_type(state)` and `block_sound_type(block)` -> `SoundType { set, volume, pitch, break_sound, step_sound, place_sound, hit_sound, fall_sound }`; each sound is `Sound { event, direct, range }` (registry entry, or inline as for fire's break sound) or none.
- `vanilla.block.fields_json(block)`: the declared instance fields of the block class chain below `BlockBehaviour` (constructor parameters such as button press time, stair base state, sapling tree grower), as stable JSON (no object hashes; checked across two runs). `flag(state, .FluidFalling)`.
- `vanilla.block.block_entity_type(block)`, `block_class(block)` (simple vanilla class name), `path_type_raw(state)` (raw ground-mob path type name), `is_pathfindable(state, .Land | .Water | .Air)`, `is_heightmap_opaque(state, heightmap)`, `class_chain(block)` (simple class names from the block class up to `Block`), `interfaces(block)` (all interfaces, also inherited, sorted) and `implements(block, name)` (vanilla `instanceof`, such as `LiquidBlockContainer`, `BucketPickup`, `SimpleWaterloggedBlock`, `Fallable`, `BonemealableBlock`, `EntityBlock`). `vanilla.config.tag(registry, name) -> Vec<u32>`. `vanilla.game_rule`: `default_value`, `kind`, `category`, `is_enabled`, `min_value`, `max_value` (`Option<i64>`, None when the rule has no such limit).
- `vanilla.entity.mob_category(name) -> Option<MobCategory>` (`max_per_chunk`, `friendly`, `persistent`, `despawn_distance`, `no_despawn_distance`), `mob_category_names()`, `serializer_id(name)` (the reverse of `serializer_name`). `vanilla.entity.serializer.*`: one constant for each entity data serializer id (`BYTE` is 0, `BLOCK_STATE`, `OPTIONAL_LIVING_ENTITY_REFERENCE` and so on), for match arms.
- `vanilla.heightmap`: `type_count()`, `by_id(id) -> Option<Type>` (`id`, `name`, `send_to_client`, `keep_after_worldgen`), `id(name)`. `vanilla.sound`: `source_count()`, `source_name(id)`, `source_id(name)` (the network id is the index). `vanilla.path`: `type_count()`, `type_name(id)`, `type_id(name)`, `malus(id)`.

### Structure templates (`vanilla.structure_template`)

The 1,511 structure templates from `data/minecraft/structure` in the jar: `get(id) -> Option<Vec<u8>>` (the gzip-compressed file NBT, as in the jar; decompress with `std.compress.gzip.decompress`, read with `nbt.decode_named`), `ids()`, `COUNT`.

### Data pack files (`vanilla.data`)

All files under `data/minecraft` (except the optional packs in `datapacks/`) and the multi-noise biome parameter reports, as minified JSON: `get(kind, id) -> Option<str>`, `ids(kind)`, `kinds()`. Kind `item_components` holds the default components of each item (the `components` object of `reports/minecraft/components/item`). Other kinds are folder names such as `loot_table`, `recipe`, `advancement`, `worldgen/noise_settings`, `tags/block`, `biome_parameters`. Parse the text with `std.json`.

Tags of every tag folder (also those not in Update Tags, such as `worldgen/structure` and `villager_trade`), resolved to identifier strings: `tag_kinds()`, `tag_names(kind)`, `tag(kind, name) -> Vec<str>`.

### Commands (`vanilla.command`)

- `NODE_COUNT` (2,475), `ROOT` (0), `NodeKind { Root, Literal, Argument }`.
- `kind(node)`, `name(node)`, `is_executable(node)`, `redirect(node)`, `child_count(node)`, `children(node)`, `child(node, name)`.
- `parser(node)`: entry id in `vanilla.Registry.COMMAND_ARGUMENT_TYPE`. `parser_name(node)`.
- `properties(node)`: parser properties as compact JSON with sorted keys, for example `{"max":1000,"min":1}`, or empty.
- `permission_level(node)`: 0 (all), 1 moderators, 2 gamemasters, 3 admins, 4 owners.
- `suggestion(node)`: custom suggestion provider as compact JSON, for example `{"type":"minecraft:ask_server"}`, or empty.
- `is_sent(node)`: false for nodes that a dedicated server does not send.
- `push_commands(mut out, level)`: writes the body of the clientbound Commands packet for a player with command level 0 to 4.

## Decisions

- **Readable constant tables.** Blood 0.0.24 compiles large `const` arrays fast: 10,000 constants, a 60,000-element `[u32; N]` array or a 1 MB `b"..."` literal each take approximately 1 second. A byte array constant can have at most 1,048,576 bytes, so the generator splits NBT into chunks of at most 1,000,000 bytes. A cold `blood check pkg/vanilla` takes approximately 2 seconds.
- **Owned results.** Blood cannot return a view into a `const`, so the functions return owned `str` and `Vec` values, or write into a `std.bytes.Bytes`.
- **Hand-written logic stays in `templates/`.** The templates contain no Mojang data, so they are committed. Only the `*_data.blood` tables come from the data.
- **Synchronised registry list.** `reports/` does not say which registries the server sends. The list and its order come from the 26.4 capture in research/19. All 34 registries have data, and the entry counts agree with that capture.
- **Registry Data NBT from vanilla's own encoding.** The entry NBT is the extractor's `registry_nbt.json` (`RegistrySynchronization.packRegistries`), so tag types, server-only fields and key orders are vanilla's, with no conversion rules of ours. `gen.py` checks that its NBT writer gives the same bytes back and that the entries are the same as the data pack's. Before 2026-12-27 the generator converted the data pack JSON with its own rules; on that day the two gave the same bytes for all 601 entries.
- **Required tags.** research/19 lists `block_transformer` `axe`, `hoe` and `shovel` as tags. The data pack has them as entries and has no `block_transformer` tags, so the generator checks them as entries.
- **Tag registries.** Update Tags contains each static or synchronised registry that has at least one tag. This gives the same 16 registries and 807 tags as the vanilla capture.
- **Block property order.** `blocks.json` lists properties in declaration order (for example `chest` has `type, facing, waterlogged`), but the state ids use name order. The package uses name order everywhere, as the vanilla text form does.

## Known gaps

- Update Tags can never be byte-identical with one vanilla run, because vanilla changes its order on each start.
