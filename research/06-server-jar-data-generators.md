# 06 — Ground-Truth Data from the Vanilla Server Jar and Extractors

Research date: 2026-12-26. Sources are primary unless marked **[unverified]** or **[secondary]**. Counts come from the `MinecraftDataGenerator/data_generator` branch `s-26.4-rc-1` and from `PrismarineJS/minecraft-data` at `master` on the research date. They are snapshot examples, not permanent constants.

## Summary

The official server jar contains Mojang's own data generator, `net.minecraft.data.Main`. It is the best source of truth for numeric IDs and vanilla data: block states, registries, packet IDs, the command tree, item default components, and the vanilla data pack files. In the `s-26.4-rc-1` sample it writes 9 top-level report files plus 1,686 per-item component reports, and 8,771 data pack JSON files. It does **not** provide packet field layouts, gameplay properties such as hardness or collision shapes, or client assets.

Community projects fill the gaps:

- **PrismarineJS minecraft-data** packages the JSON files and JSON Schemas that many clients and servers use.
- **minecraft-data-generator** is a Fabric mod that starts Minecraft and reads runtime values that the reports omit: hardness, drops, collision shapes, food values, entity dimensions, and more.
- **Burger** and **minecraft-jar-extractor** read bytecode, data folders, language files, and loot tables from the client jar. They are older and slower.
- **MinecraftDataGenerator** and **misode/mcmeta** publish ready-made generator output and version histories.

For Coagulate, the strongest approach is: use the official generator as primary truth, normalize it into a pinned versioned intermediate representation (IR), generate Blood tables and codecs from that IR, and test those tables with invariants, property tests, and cross-source differential checks.

## Key findings

### 1. Built-in generator: command, output, and flags

The entry point is `net.minecraft.data.Main`. Since 1.18 the server jar is a bundler, so the command is:

```sh
java -DbundlerMainClass=net.minecraft.data.Main -jar server.jar --all
```

This runs the generator and writes `generated/data` and `generated/reports` in the working directory. The command in the research brief, `--reports --server --all`, is redundant but valid: `--all` is documented as `--client --dev --reports --server`. The automatic dump workflow in `MinecraftDataGenerator/data_generator` uses `--all` with Java 25 (Temurin) and no other flags.

| Flag or entry point | Meaning |
| --- | --- |
| `--reports` | Write the `reports` folder (blocks, registries, packets, commands, and newer reports). |
| `--server` | Write the vanilla data pack under `data/minecraft`. |
| `--dev` | Convert NBT and SNBT files found in `--input` folders. |
| `--client` | Client generators. After 24w45a this is available only from the client entry point, not from the server jar. |
| `--input <dir>` | Input folder for the NBT/SNBT converters. Can be given more than once. |
| `--output <dir>` | Output root. Default is `generated`. |
| `--all` | Documented as `--client --dev --reports --server`. On the server jar the useful output is `data` and `reports`. |
| `net.minecraft.client.data.Main` | Client-only data generator entry point added in 24w45a. |
| `net.minecraft.gametest.Main` | Separate server entry point for GameTest. |

Notes:

- The bundler extracts `libraries/` and `versions/` into the working directory before it starts the main class. Use a clean temporary directory and do not commit those files.
- Current versions need a recent JDK. The community sync workflow pins Java 25 for the 26.4 snapshots. Check `version.json` in the server jar for the Java version of other targets.
- The server jar is for the dedicated server and lacks client rendering, model, texture, and sound assets. For those assets, use the client generator or an asset extractor.

### 2. What the generator writes (sample: 26.4-rc-1)

`generated/reports` contains 7 top-level report files, 2 biome parameter files, and 1,686 item component files:

| Report | Content | Sample size |
| --- | --- | --- |
| `reports/blocks.json` | All block states, properties, state IDs, and default state. | 1,311 blocks, 37,840 states |
| `reports/registries.json` | All registries with registry `protocol_id`, entries, entry `protocol_id`, and optional `default`. | 97 registries; 1,311 blocks; 1,686 items; 163 entity types; 41 mob effects; 128 particle types; 2,049 sound events |
| `reports/packets.json` | Packet IDs by protocol state and direction, keyed by resource location. | play: 145 clientbound / 69 serverbound; configuration: 22 / 10; login: 7 / 6; status: 2 / 2; handshake: 1 serverbound |
| `reports/commands.json` | The full Brigadier-style command tree with argument types, properties, executability, and permissions. | 94 top-level commands |
| `reports/datapack.json` | Data pack registry metadata: `elements`, `format`, `stable`, `tags`, plus `others`. | Present since at least 1.21.4 |
| `reports/loot_context_requirements.json` | Allowed and required loot context parameters for each loot context type. | Present in 26.4-rc-1 |
| `reports/biome_parameters/minecraft/{overworld,nether}.json` | Multi-noise biome parameter points. | 2 files |
| `reports/minecraft/components/item/<item>.json` | Default data components for each item, keyed by component ID. | 1,686 files, one per item |
| `reports/json-rpc-api-schema.json` | OpenRPC 3.1.0 schema for "Minecraft Server JSON-RPC". | 89 methods |

Format details:

- **`blocks.json`**: object keyed by block ID. Each block has `properties` (property to value list, omitted if empty) and `states`. Each state has `id` (global network state ID), `properties`, and `default: true` on exactly one state per block. In 26.4-rc-1, every block's state IDs are contiguous, cover 0 through 37,839 with no gaps, and follow the block registry order. Block numeric IDs come from `registries.json`, not from `blocks.json`.
- **`registries.json`**: object keyed by registry name. Each registry has `protocol_id` and `entries`; entries map resource location to `{protocol_id}`. Some registries also have `default`. In 26.4-rc-1, block IDs (0-1,310) and item IDs (0-1,685) are contiguous.
- **`packets.json`**: object keyed by state: `handshake`, `status`, `login`, `configuration`, `play`. Each state maps to `clientbound` and `serverbound`; `handshake` has no `clientbound`. Each packet maps its resource location to `{protocol_id}`. IDs are contiguous per state and direction in the sample.
- **`commands.json`**: tree of nodes with `type` (`root`, `literal`, `argument`), `children`, optional `argument` (with `type`, `players_only`, `single_result`, `registry`), optional `executable`, and `permissions`. Suggestions are not included. The registry `minecraft:command_argument_type` (63 entries in the sample) supplies the numeric argument-type IDs used by the `declare_commands` packet.
- **Item components**: each file contains `components`, a map from component ID to default value. Example: `diamond_sword` has `minecraft:max_damage: 1561`, `minecraft:max_stack_size: 1`, tool rules, attribute modifiers, and so on.

`generated/data` is the vanilla data pack. In 26.4-rc-1 it has 8,771 JSON files:

| Registry or data type | Files | Registry or data type | Files |
| --- | ---: | --- | ---: |
| `recipe` | 2,107 | `block_sound_set` | 138 |
| `advancement` | 1,919 | `datapacks` | 106 |
| `loot_table` | 1,473 | `trade_set` | 68 |
| `worldgen` | 1,195 | `painting_variant`, `damage_type` | 51 each |
| `tags` | 917 | `enchantment`, `banner_pattern` | 43 each |
| `villager_trade` | 393 | `trial_spawner` | 28 |

The data folder also contains `dispense_behavior`, `context_int_provider`, `jukebox_song`, `decorated_pot_pattern`, `trim_pattern`, `trim_material`, `cat_variant`, `wolf_variant`, `instrument`, `chat_type`, `timeline`, `dimension_type`, `predicate`, `dialog`, `test_instance`, and `test_environment`, among others.

### 3. Limits of the vanilla reports

The reports are not a complete implementation specification:

- **No packet field layouts.** `packets.json` gives only packet IDs and names. Field types, order, and conditional structures come from `minecraft-data`'s ProtoDef files (`protocol.json` generated from `proto.yml`). The `minecraft-data` protocol documentation says this data is updated by hand from protocol documentation and decompiled source changes.
- **No runtime gameplay properties.** Hardness, resistance, mining material, harvest tools, drops (as evaluated), bounding boxes, collision shapes, food values, enchantment applicability, entity dimensions, and spawn categories are not in `reports/blocks.json`. Drops are partly derivable from `data/minecraft/loot_table`, but this needs a loot evaluator.
- **No behavior.** The generator does not say how blocks, entities, or commands behave.
- **No client assets.** Models, textures, and sounds need the client jar or extracted asset repositories. Translations are available from client assets or from `minecraft-data` language files.
- **Unstable additions.** For example, `reports/minecraft/components` is absent in the 26.1 snapshot branch and present in 26.3 snapshots; `loot_context_requirements.json` is present in 26.4-rc-1. Generators that assume a fixed report layout will break across versions.

### 4. minecraft-data and its generator

`PrismarineJS/minecraft-data` is a language-independent JSON repository. `data/dataPaths.json` maps each version and data type to a folder, so unchanged data can be shared between versions. Per-version files include:

`attributes.json`, `biomes.json`, `blockCollisionShapes.json`, `blocks.json`, `commands.json`, `effects.json`, `enchantments.json`, `entities.json`, `foods.json`, `instruments.json`, `items.json`, `language.json`, `loginPacket.json`, `materials.json`, `particles.json`, `protocol.json`, `proto.yml`, `recipes.json`, `sounds.json`, `tints.json`, and `version.json`.

The format differs from the vanilla reports. For example, `blocks.json` is an array ordered by block ID with `id`, `name`, `displayName`, `hardness`, `resistance`, `stackSize`, `diggable`, `material`, `transparent`, `emitLight`, `filterLight`, `defaultState`, `minStateId`, `maxStateId`, `states`, `drops`, `boundingBox`, and `harvestTools`.

The data comes from several tools:

- **`minecraft-data-generator`** (formerly `minecraft-data-generator-server`) is a Fabric mod run with `./gradlew :mc:<version>:runServer`. It runs the server on the client classpath with official Mojang mappings, starts after `DedicatedServer.initServer`, writes `minecraft-data/<version>/*.json`, then halts. It supports many versions from 1.7 through 26.3. Its generators cover attributes, biomes, block collision shapes, blocks, effects, enchantments, entities, foods, instruments, items, language, materials, particles, recipes, sounds, and tints.
- **`protocol.json`** is generated from `proto.yml` with ProtoDef YAML tooling. It includes packet ID mappers and packet layouts. `doc/protocol.md` says protocol updates are manual.
- **`Burger`** reads client jar bytecode with Jawa. `burger-extractor` converts Burger JSON into minecraft-data format for biomes, blocks, entities, items, and recipes. Burger's default branch is `1.19-dev` and its modern development appears limited; minecraft-data documentation already notes that 1.13+ recipes should move to native data generators. `burger-extractor` also merges with old data and does not reliably detect changed block properties.
- **`minecraft-jar-extractor`** extracts images and texture names, language files, protocol information from decompiled code, block loot tables, and default block states.
- **`extremeheat/minecraft-data-extractor`** wraps decompilation (DecompilerMC with Fernflower and SpecialSource), Burger, `burger-extractor`, `minecraft-jar-extractor`, and built-in extractors, and makes cross-version diffs with MCP and Mojang mappings. Its README calls it supported for 1.7+ and "really slow".
- **`minecraft-data-auto-updater`** runs extractors and opens pull requests, but its last push was January 2025.

`minecraft-data` has a strong test suite that Coagulate can copy in concept:

- Ajv validates every JSON file against `schemas/*_schema.json`.
- `protodef-validator` validates protocol files; extra checks inspect protocol switches, registry holders, and mapper values.
- Audit tests check duplicate names, ID gaps, bounding boxes against collision shapes, cross-file ID references, version regressions, and semantic details such as InteractionHand serialization.

### 5. Ready-made output repositories

- **`MinecraftDataGenerator/data_generator`** runs the official generator daily for every server version and publishes each version on a branch. Release branches use `r-<version>`; snapshot branches use `s-<yearwXX>`. Each branch has the raw `data/` and `reports/` folders. The README says it adds no license because the output is derivative of Minecraft data. It starts at 1.14 and includes 26.4 snapshots.
- **`misode/mcmeta`** keeps a processed, version-controlled history from 1.14 through recent snapshots. Its `summary` branch condenses reports into `blocks/data.json`, `commands/data.json`, `item_components/data.json`, `registries/data.json`, `sounds/data.json`, and `versions/data.json`. Other branches hold `data`, `data-json`, `assets`, `assets-json`, `assets-tiny`, `registries`, `atlas`, and `diff`. The `main.py` script carries an MIT header, but the generated data still comes from Mojang.
- **`InventivetalentDev/minecraft-assets`** stores assets extracted from Minecraft jar files per version branch.
- **`slicedlime/examples`**, **`Arcensoth/mcdata`**, and **`SPGoding/vanilla-datapack`** are older history resources cited by mcmeta.

### 6. Cross-source comparison

| Source | Best for | Limits |
| --- | --- | --- |
| Vanilla generator reports | Numeric IDs, block states, registries, packet IDs, command tree, item components | No field layouts, no runtime properties, report format changes |
| Vanilla generated data pack | Recipes, loot tables, tags, advancements, worldgen, trades | Needs schemas and a loader; no behavior code |
| minecraft-data | Combined per-version JSON with schemas; protocol field layouts | Runtime-derived files need the Java Fabric generator; protocol is hand-maintained; some latest versions are still partial |
| Burger + extractors | Historical or missing data pulled from bytecode | Slow, complex, older branches, merging heuristics |
| mcmeta / MinecraftDataGenerator | Quick start, version history, diffs, precomputed summaries | Aggregator; licensing unclear; snapshot outputs can change |

A concrete example of why cross-checking matters: I compared `minecraft-data` `protocol.json` for 1.21.9 with `reports/packets.json` from the 1.21.9 branch. Numeric packet IDs match for every state and direction, but the names use different conventions. For example, ID 1 in play clientbound is `add_entity` in `protocol.json` and `spawn_entity` in `packets.json`. `protocol.json` also keeps the legacy handshake ping packet (ID 254), which the Mojang report omits. Code generation must choose one canonical naming scheme and keep an alias table.

### 7. How to drive code generation and tests for Coagulate

```mermaid
flowchart LR
    A["Mojang version manifest"] --> B["server.jar pinned by version and SHA"]
    B --> C["net.minecraft.data.Main --reports --server"]
    C --> D["reports: blocks, registries, packets, commands, components, datapack, loot contexts, biomes, RPC schema"]
    C --> E["data: recipes, loot tables, tags, advancements, worldgen, trades"]
    F["minecraft-data / mcmeta / jar-extractor"] --> G["extra facts: protocol layouts, hardness, drops, collision shapes, assets"]
    D --> H["Normalizer and JSON Schema validation"]
    E --> H
    G --> H
    H --> I["Versioned IR plus metadata and hashes"]
    I --> J["Offline Blood code generator"]
    J --> K["Generated Blood tables and codecs"]
    I --> L["Fixtures and invariant tests"]
    K --> M["Coagulate runtime"]
    L --> M
    F -. "cross-check and version diff" .-> H
```

The packet path needs two sources:

```mermaid
flowchart TD
    P1["reports/packets.json: state, direction, protocol_id, resource name"] --> PK["Packet ID enums and dispatch"]
    P2["protocol.json or proto.yml: field layouts"] --> PK
    P3["reports/registries.json plus commands.json: registry IDs and argument types"] --> PK
    PK --> T["ID alignment, schema, and round-trip tests"]
```

Proposed code generation targets:

| Input | Generated Blood artifact | Main tests |
| --- | --- | --- |
| `reports/registries.json` | Registry IDs, typed IDs/enums, name lookup maps, default entries | IDs unique and contiguous; every entry resolves both ways; cross-file references exist |
| `reports/blocks.json` | Block table ordered by registry ID; base state ID and state count per block; property descriptors; state ID to property values; default state ID | All state IDs 0..N-1; each block contiguous; one default per block; every property permutation maps to a state and back |
| Item component reports | Default component table and item stack builder defaults | One report per item; all component IDs are known; component patch serialization round-trip |
| `reports/packets.json` + protocol layouts | Packet ID enums, alias map, encoder/decoder dispatch | IDs contiguous per state and direction; ID set matches protocol mapper; round-trip every packet |
| `reports/commands.json` + argument registry | Command node table, argument type descriptors, permission flags | Every root command loads; argument registries exist; literal graph is well formed |
| `data/**` | Data pack loader types or generic JSON loader | Parse every file; schema validation; recipe and loot table behavior tests |
| `reports/datapack.json`, `loot_context_requirements.json` | Loader capability table and loot context validation | Loader accepts stable registries; every loot table context has required parameters |
| `reports/biome_parameters/**` | Biome parameter table for multi-noise worldgen | Parameter ranges are valid and point to existing biomes |
| `minecraft-data` extras | Hardness, resistance, material, collision shapes, drops, entity sizes | Bounding box equals collision shape reference; mining formula checks |
| `json-rpc-api-schema.json` | Optional admin JSON-RPC client/server types | Method and schema conformance |

Test strategy:

1. **Schema and invariant tests** at normalization time. Run them before any Blood code generation. This catches broken IDs in one second and keeps bad data out of generated source.
2. **Golden drift tests.** Store the normalized IR and its SHA-256 hash. Regenerate from the pinned server jar in CI and fail if the output differs. On a version bump, review the diff as data, not source.
3. **Property tests in Blood** with `pkg/verify` (`verify.property`, `verify.compare`). Good targets: state ID to properties to state ID, packet encode/decode, NBT and component codecs, command tree lookup.
4. **Differential tests across sources.** Compare packet IDs, registry IDs, and state IDs between the vanilla report and `minecraft-data`; map names through an alias table. Compare version N data with version N+1 data to produce a semantic changelog.
5. **Semantic edge tests.** Add tests like minecraft-data's InteractionHand test: named enum values must serialize to the IDs that vanilla expects, not silently collapse to 0.
6. **Optional vanilla oracle.** Add a nightly job that runs the real server and compares outputs through GameTest (`net.minecraft.gametest.Main`) or the server JSON-RPC API described by `reports/json-rpc-api-schema.json`. Keep this out of the fast unit test loop.

Blood-specific notes:

- Blood has compile-time `@derive` attributes for JSON and other codecs, and `pkg/verify` for property tests and model checking. I found no documented way to read arbitrary JSON files at compile time in Blood **[unverified]**. A safe split is an offline generator that emits small Blood constant/enum/table modules, plus normalized JSON or a compact binary artifact for the large data.
- Blood is pre-alpha and changes often. Keep the generator output small and syntactically conservative. Keep normalization and codegen logic in a separate tool (Python or Node fit the existing ecosystem), not in generated Blood code.
- Generated data can tie Coagulate to an unstable Blood release. Keep the IR independent of Blood so the runtime and generator version can change separately.

## Resources

- [Tutorial: Running the data generator — Minecraft Wiki](https://minecraft.wiki/w/Tutorial:Running_the_data_generator) — Official tutorial for the bundled generator, NBT/SNBT conversion, and flags.
- [Data Generators — wiki.vg merge, Minecraft Wiki](https://minecraft.wiki/w/Minecraft_Wiki:Projects/wiki.vg_merge/Data_Generators) — Command-line options, generator table, and formats for packets, blocks, registries, and commands.
- [Data Generators — wiki.vg mirror](https://c4k3.github.io/wiki.vg/Data_Generators.html) — Older but useful HTML snapshot of the wiki.vg page.
- [server.jar — Minecraft Wiki](https://minecraft.wiki/w/Server.jar) — Bundler options, entry points, and generated directory structure.
- [MinecraftDataGenerator/data_generator](https://github.com/MinecraftDataGenerator/data_generator) — Automated raw generator output for each version branch.
- [data_sync.yml workflow](https://github.com/MinecraftDataGenerator/data_generator/blob/main/.github/workflows/data_sync.yml) — Shows the exact `--all` command, Java 25 setup, and branch layout.
- [Sample 26.4-rc-1 reports](https://github.com/MinecraftDataGenerator/data_generator/tree/s-26.4-rc-1/reports) — Concrete latest-snapshot report files and item component examples.
- [PrismarineJS/minecraft-data](https://github.com/PrismarineJS/minecraft-data) — Per-version JSON data, schemas, and wrappers.
- [minecraft-data: add data for a new version](https://github.com/PrismarineJS/minecraft-data/blob/master/doc/add-data-new-version.md) — Which extractor produces each JSON file.
- [minecraft-data: protocol documentation](https://github.com/PrismarineJS/minecraft-data/blob/master/doc/protocol.md) — ProtoDef YAML workflow and manual protocol update process.
- [minecraft-data schemas](https://github.com/PrismarineJS/minecraft-data/tree/master/schemas) — JSON Schemas for blocks, items, commands, and other files.
- [minecraft-data tests](https://github.com/PrismarineJS/minecraft-data/tree/master/tools/js/test) — Ajv, protodef-validator, and audit test suite.
- [PrismarineJS/minecraft-data-generator](https://github.com/PrismarineJS/minecraft-data-generator) — Fabric mod that extracts runtime values from a running Minecraft.
- [minecraft-data-generator: DataGenerators.java](https://github.com/PrismarineJS/minecraft-data-generator/blob/main/common/src/main/java/dev/u9g/minecraftdatagenerator/generators/DataGenerators.java) — Generator runner and JSON output logic.
- [minecraft-data-generator: BlocksDataGenerator.java](https://github.com/PrismarineJS/minecraft-data-generator/blob/main/mc/26.3/src/main/java/dev/u9g/minecraftdatagenerator/generators/BlocksDataGenerator.java) — Example runtime block extraction.
- [PrismarineJS/minecraft-jar-extractor](https://github.com/PrismarineJS/minecraft-jar-extractor) — Extracts language, images, packet names, and loot tables from the jar.
- [extremeheat/minecraft-data-extractor](https://github.com/extremeheat/minecraft-data-extractor) — Wrapper that decompiles client jars and runs multiple extractors and diffs.
- [PrismarineJS/burger-extractor](https://github.com/PrismarineJS/burger-extractor) — Converts Burger JSON to minecraft-data format.
- [Pokechu22/Burger](https://github.com/Pokechu22/Burger) — Maintained Burger fork; bytecode extraction toppings. Default branch is `1.19-dev`.
- [misode/mcmeta](https://github.com/misode/mcmeta) — Processed generated data, assets, summaries, and version diffs.
- [mcmeta summary branch](https://github.com/misode/mcmeta/tree/summary) — Condensed blocks, commands, item components, registries, sounds, and versions.
- [InventivetalentDev/minecraft-assets](https://github.com/InventivetalentDev/minecraft-assets) — Assets extracted from Minecraft jars by version.
- [Mojang version manifest v2](https://piston-meta.mojang.com/mc/game/version_manifest_v2.json) — Official list of version metadata and server jar URLs.
- [Minecraft EULA](https://www.minecraft.net/en-us/eula) — Terms that apply to use of the game and its data.
- [AnomalyCo Blood](https://github.com/anomalyco/blood) — Blood language repository and documentation.
- [Blood language guide](https://github.com/anomalyco/blood/blob/dev/docs/guide/language.md) — Syntax, `@derive`, and type rules.
- [Blood testing guide](https://github.com/anomalyco/blood/blob/dev/docs/guide/testing.md) — Test blocks, `pkg/verify`, property tests, and `verify.compare`.
- [ProtoDef](https://github.com/ProtoDef-io/node-protodef) — Schema-driven binary protocol serializer used by minecraft-data.
- [protodef-yaml](https://github.com/extremeheat/protodef-yaml) — YAML authoring format for protocol definitions.
- [slicedlime/examples](https://github.com/slicedlime/examples) — Vanilla worldgen examples used for older version history.

## Open questions

1. **Target version.** Should Coagulate target the latest release line (26.x) or a specific snapshot such as 26.4.1? The report layout and data pack format change between versions, so the normalizer and code generator must be version-aware.
2. **Redistribution.** Can Coagulate legally commit generator output and minecraft-data files? The output is derived from Mojang data and has no clear license. Is local generation from the official server jar the acceptable default?
3. **Protocol layout source.** Is the community-maintained ProtoDef YAML trusted enough for packet codecs, or will Coagulate derive layouts from decompiled code or wiki.vg? How will protocol updates be reviewed?
4. **Runtime data source.** Does Coagulate accept minecraft-data's runtime-generated blocks, collision shapes, foods, and entity data, or does it need its own Java extractor for values the vanilla reports omit?
5. **Data pack support.** Will Coagulate load vanilla recipes, loot tables, advancements, tags, and worldgen at runtime, or compile only the parts it needs? This decides how much of the 8,771-file data pack becomes Blood code.
6. **IR storage format.** Should the normalized IR be committed JSON, compact binary, or both? Is there a Blood facility for embedding binary files at compile time **[unverified]**?
7. **Toolchain cost.** How long does Blood take to compile a module with tens of thousands of generated constants? Is a compact table plus lookup code better than one constant per block state?
8. **CI oracle.** Can CI legally and reliably download the server jar and run Java 25? Is a nightly real-vanilla GameTest or JSON-RPC oracle worth the maintenance cost?
9. **Canonical names.** Should Coagulate use Mojang resource names from `packets.json` or PrismarineJS names from `protocol.json`? A clear alias policy is needed before codegen.
10. **Version policy.** How many Minecraft versions should Coagulate support at once? Supporting many versions multiplies generated tables and test matrices.

## Recommendations for Coagulate

1. **Start with the official generator.** Build a small pinned extraction step that downloads the selected server jar from Mojang's manifest, checks its hash, runs `java -DbundlerMainClass=net.minecraft.data.Main -jar server.jar --reports --server`, and records version ID, data version, protocol version, Java version, jar SHA-256, and file hashes. Do not keep the jar in the repository.
2. **Use a layered authority model.** Treat vanilla reports as the primary source for IDs, block states, packet IDs, command nodes, and item components. Use `minecraft-data` for protocol layouts and runtime properties; use mcmeta and MinecraftDataGenerator for quick snapshots and diffs; use Burger or decompilation only for historical gaps.
3. **Normalize before generating.** Convert the raw reports into one deterministic, versioned IR. Validate it with JSON Schema and explicit invariants (contiguous IDs, unique names, one default state per block, component file per item). Generate Blood code only from the IR.
4. **Generate thin Blood modules.** Emit registry constants, compact block-state tables, packet ID enums with alias maps, command metadata, and item default component tables. Avoid one function or one giant literal block per state. Measure Blood compile time early.
5. **Combine the two packet sources.** Generate packet IDs from `packets.json` and field codecs from `protocol.json` or `proto.yml`. Add a test that compares the ID sets and reports name aliases, including known exceptions such as the legacy handshake ping.
6. **Port minecraft-data's audit ideas.** Add tests for ID gaps, duplicate names, default validation, bounding box versus collision shape, cross-file references, and targeted semantic cases such as enum serialization. Run them on every data update and every Blood toolchain bump.
7. **Use Blood's test tools where they fit.** Use `pkg/verify` property tests for round-trip guarantees and `verify.compare` for differential checks. Keep large fixture-driven checks in fast deterministic test blocks.
8. **Add a drift gate on version bumps.** Regenerate data and code for a new version in a branch. Produce a reviewable diff of added, removed, and changed registries, states, packets, commands, and components before any Blood code changes.
9. **Plan licensing from day one.** Do not commit Mojang jars, textures, sounds, or decompiled code. Separate generated data from source code and keep provenance notes. Ask for legal review before shipping or redistributing any Mojang-derived files.
10. **Build one vertical slice first.** Start with registries, block states, and handshake/status/login/configuration packet IDs plus the command tree. Prove normalization, code generation, and tests on that slice before adding recipes, loot tables, worldgen, and runtime gameplay data.
