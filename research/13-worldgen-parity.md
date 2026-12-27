# 13 — Seed-exact world generation parity

Research date: 2026-12-26. Scope: Java Edition seed-exact world generation for Coagulate. All claims below name a source. Claims marked **[unverified]** are my inference or could not be checked against a primary source.

## Summary

Seed-exact parity means that for a fixed world seed, Minecraft version and data pack, Coagulate produces the same blocks, biomes, structures and features as the vanilla Java server. Since 1.18 this generator is mostly data-driven: JSON files define noises, density functions, the noise router, biomes, surface/material rules, carvers, features and structures.

The generator has two random number generators:

- **Java LCG** (`LegacyRandomSource`, 48-bit state). Used before 1.18 for almost everything. Still used after 1.18 for structure placement, slime chunks, stronghold and spawn search, the Nether legacy noise, and some per-chunk seeds.
- **Xoroshiro128++** (`XoroshiroRandomSource`). Added in 1.18 and used for the overworld `RandomState` when `legacy_random_source` is false. Noise instances, positional factories and decoration randoms derive from it.

Parity is achieved by porting the vanilla algorithms exactly, including integer overflow, float rounding, evaluation order and seeded random streams. The community verifies parity with a **Java oracle**: a small program runs real vanilla classes in a JVM and dumps values, then the port is compared against those values. Internal values are compared bitwise. Whole chunks are compared as block states. Static regression hashes exist for biome maps.

Known limits:

- Vanilla itself is not fully deterministic at feature level. Chunk decoration that crosses chunk borders depends on the thread that decorates a neighbour first. Seedcraft reports 99.99995% block equality for terrain and surface, and 99.64% for features and structures, with the remainder attributed to this server nondeterminism and to post-generation ticks.
- 26.x changes the JSON shape (see Key findings). Parity must be pinned to a version and to that version's vanilla data pack.
- Bedrock Edition shares terrain and biomes for terrain-only stages but uses a different generator for later stages. It is out of scope for Java parity.

## Key findings

### 1. Pipeline and where randomness enters

```mermaid
flowchart TD
    S["World seed (64-bit long)"] --> RS{"noise_settings.legacy_random_source"}
    RS -->|false, Overworld 1.18+| XR["RandomState = Xoroshiro128++ seed, then forkPositional()"]
    RS -->|true, Nether or legacy| LR["LegacyRandomSource (Java 48-bit LCG)"]
    XR --> N["NormalNoise per noise ID: random.fromHashOf(id)"]
    N --> PN["PerlinNoise: forkPositional().fromHashOf('octave_' + k) -> ImprovedNoise"]
    XR --> DF["Density functions and noise router"]
    N --> DF
    DF --> NC["NoiseChunk: cell sampling (4x8x4) and interpolation"]
    NC --> AQ["Aquifer and material rules"]
    AQ --> BI["Biome source (multi_noise) per 4x4x4 cell"]
    LR --> ST["Structure placement: region grid + salt"]
    XR --> DEC["Decoration seeds per chunk (WorldgenRandom)"]
    LR --> DEC
```

Sources: [XoroshiroRandomSource.java, 1.21.11 mirror](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/XoroshiroRandomSource.java), [RandomState.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/RandomState.java), [JSPrismarine cross-edition research](https://github.com/JSPrismarine/JSPrismarine/blob/master/docs/research/cross-edition-worldgen-parity.md).

### 2. Seeds and the two RNGs

| Mechanism | Formula or constant | Source |
|---|---|---|
| Seed input | 64-bit integer. Text seeds go through Java `String.hashCode()`, which gives a 32-bit value. | [Minecraft Wiki, World seed](https://minecraft.wiki/w/World_seed) |
| Java LCG state | `state = (seed ^ 0x5DEECE66D) & ((1<<48)-1)`; `state = state * 0x5DEECE66D + 0xB` mod 2^48; output `state >>> (48 - bits)` | [cubiomes rng.h](https://github.com/Cubitect/cubiomes/blob/master/rng.h) |
| `nextInt(bound)` | Power-of-two fast path; rejection loop for other bounds | [cubiomes rng.h](https://github.com/Cubitect/cubiomes/blob/master/rng.h), [XoroshiroRandomSource.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/XoroshiroRandomSource.java) |
| Seed to 128-bit | `lo = seed ^ 0x6a09e667f3bcc909`; `hi = lo + 0x9e3779b97f4a7c15`; then Stafford-13 mix on both halves | [RandomSupport.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/RandomSupport.java), [cubiomes rng.h](https://github.com/Cubitect/cubiomes/blob/master/rng.h) |
| Stafford-13 multipliers | `-4658895280553007687`, `-7723592293110705685`; shifts 30, 27, 31 | [RandomSupport.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/RandomSupport.java) |
| Xoroshiro128++ `nextLong` | `next = rotl(lo + hi, 17) + lo`; `hi ^= lo`; `lo = rotl(lo, 49) ^ hi ^ (hi << 21)`; `hi = rotl(hi, 28)` | [Xoroshiro128PlusPlus.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/Xoroshiro128PlusPlus.java) |
| Zero state | If both halves are 0, replace with golden and silver ratio constants | [Xoroshiro128PlusPlus.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/Xoroshiro128PlusPlus.java) |
| `fork()` | Two `nextLong()` calls form the child state | [XoroshiroRandomSource.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/XoroshiroRandomSource.java) |
| `forkPositional()` | Two `nextLong()` calls form `(seedLo, seedHi)` | [XoroshiroRandomSource.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/XoroshiroRandomSource.java) |
| Positional `at(x,y,z)` | `i = Mth.getSeed(x,y,z)`; new state `(i ^ seedLo, seedHi)` | [XoroshiroRandomSource.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/XoroshiroRandomSource.java) |
| `Mth.getSeed` | `s = (x*3129871) ^ (z*116129781) ^ y` (the x product overflows as 32-bit int), then `s = s*s*42317861 + s*11`, then `s >> 16` | [randomSupport.ts, JSPrismarine](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/src/random/randomSupport.ts) |
| Name-keyed factory | `seedFromHashOf(name)` = MD5 of UTF-8 name, read as two big-endian longs; XOR with factory state | [RandomSupport.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/RandomSupport.java), [JSPrismarine research](https://github.com/JSPrismarine/JSPrismarine/blob/master/docs/research/cross-edition-worldgen-parity.md) |
| Legacy positional factory | Uses `String.hashCode` of the name instead of MD5 | [randomSupport.ts](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/src/random/randomSupport.ts) |
| Per-chunk decoration seed | `setDecorationSeed`: `k = cx*(nextLong()|1) + cz*(nextLong()|1) ^ seed` | [WorldgenRandom.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/WorldgenRandom.java) |
| Feature seed | `setFeatureSeed`: `seed + cx + 10000*cz` | [WorldgenRandom.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/WorldgenRandom.java) |
| Large feature seed | `setLargeFeatureSeed`: `cx*nextLong() ^ cz*nextLong() ^ seed` | [WorldgenRandom.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/WorldgenRandom.java) |
| Large feature with salt | `cx*341873128712 + cz*132897987541 + seed + salt` | [WorldgenRandom.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/WorldgenRandom.java) |
| Slime chunk | `seed + x*x*4987142 + x*5947611 + z*z*4392871 + z*389711 ^ salt` | [WorldgenRandom.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/WorldgenRandom.java) |

Notes:

- The Xoroshiro128++ algorithm is the standard Blackman and Vigna design. The Minecraft class is short. See the [reference C code](https://xoroshiro.di.unimi.it/xoroshiro128plusplus.c).
- `WorldgenRandom` extends `LegacyRandomSource`, but delegates to the wrapped source. In the Overworld the wrapped source is Xoroshiro-based. In the Nether it is legacy. **[unverified]** This delegation detail is easy to miss in a port.
- `XoroshiroRandomSource.nextDouble()` uses `nextBits(53) * 1.110223E-16F` and `nextFloat()` uses `nextBits(24) * 5.9604645E-8F`. Copy the exact expressions.
- `nextGaussian()` uses a stateful Marsaglia polar method. It caches a second value.

### 3. Noise stack

| Item | Detail | Source |
|---|---|---|
| Noise registry entry | `firstOctave` (int) and `amplitudes` (double list) | [NormalNoise.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/synth/NormalNoise.java) |
| Seeding a noise | `RandomState.getOrCreateNoise` calls `Noises.instantiate(noises, this.random, key)`. The positional factory is keyed from the noise ID. | [RandomState.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/RandomState.java) |
| `NormalNoise` | Two `PerlinNoise` samplers with the same parameters. Value = `(first(x,y,z) + second(x,y,z) * 1.0181268882175227) * valueFactor` | [NormalNoise.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/synth/NormalNoise.java) |
| `valueFactor` | `0.16666666666666666 / expectedDeviation(maxIndex - minIndex)` over non-zero amplitudes; `expectedDeviation(n) = 0.1 * (1 + 1/(n+1))` | [NormalNoise.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/synth/NormalNoise.java) |
| Perlin octave seeding | `PerlinNoise` calls `random.forkPositional().fromHashOf("octave_" + octave)` for each non-zero amplitude and builds an `ImprovedNoise` | [PerlinNoise.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/synth/PerlinNoise.java) |
| Octave scaling | `lowestFreqInputFactor = 2^-(-firstOctave)`; `lowestFreqValueFactor = 2^(n-1)/(2^n - 1)` where `n` = number of amplitudes | [PerlinNoise.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/synth/PerlinNoise.java) |
| `ImprovedNoise` init | `xo,yo,zo = nextDouble()*256`; permutation array built with `nextInt(256 - k)` for k = 0..255 | [ImprovedNoise.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/synth/ImprovedNoise.java) |
| Gradients | `SimplexNoise.GRADIENT` 16-entry int table; `SimplexNoise` constants `F2`, `G2` from `sqrt(3)` | [SimplexNoise.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/synth/SimplexNoise.java) |
| `Mth.sin/cos` | 65536-entry `float[]` table filled with `(float)Math.sin(i / 10430.378350470453)`; index uses `& 65535` | [Mth.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/util/Mth.java) |
| NoiseChunk cells | Cell size defaults to 4 blocks horizontally and 8 vertically (4x8x4 corner grid), then interpolated. Later versions set the cell size through the `interpolated` density function. | [NoiseChunk.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/levelgen/NoiseChunk.java), [depuschm terrain.md](https://github.com/depuschm/procedural-generation-guidelines/blob/main/examples/minecraft/terrain.md) |

### 4. Density functions and the noise router

- Density functions are JSON expressions that evaluate to one double at a position. The type list in 1.21-era data includes: `abs`, `add`, `beardifier`, `blend_alpha`, `blend_density`, `blend_offset`, `cache`, `clamp`, `constant`, `cube`, `div`, `flat_cache`, `y_clamped_gradient` (newer data calls this `gradient` with an `axis`), `half_negative`, `interpolated`, `lerp`, `max`, `min`, `mul`, `noise`, `old_blended_noise`, `quarter_negative`, `range_choice`, `shift`, `shift_a`, `shift_b`, `spline`, `square`, `squeeze`, `sub`.
- Newer 26.x types seen in 26.3 data: `find_top_surface`, `interval_select`, `upscale` (26.4 pre-release). See [Minecraft Wiki, Density function](https://minecraft.wiki/w/Density_function) and the JSPrismarine research note.
- The noise router binds one density function to each job. In 1.21.11 these were: `barrier`, `fluid_level_floodedness`, `fluid_level_spread`, `lava`, `temperature`, `vegetation`, `continents`, `erosion`, `depth`, `ridges`, `preliminary_surface_level`, `final_density`, `vein_toggle`, `vein_ridged`, `vein_gap`. In 26.3 the wiki and research note list `chunk_surface_level` in place of the preliminary surface level field, and 15 router entries in `noise_settings/overworld.json`.
- The climate parameters for biome lookup come from the router fields `temperature`, `vegetation`, `continents`, `erosion`, `depth`, `ridges`. `RandomState` builds `Climate.Sampler` from them directly.
- A density function that appears twice is evaluated once per position when wrapped in `cache`.
- **Recommendation driver:** do not hard-code the overworld formula. Write an interpreter for the version's density function types and load the JSON.

26.x data shape, measured on the 26.3 data generator output (from the [JSPrismarine research note](https://github.com/JSPrismarine/JSPrismarine/blob/master/docs/research/cross-edition-worldgen-parity.md)):

| Registry | Files | Notes |
|---|---|---|
| `noise_settings` | 7 | `overworld.json` is 3881 bytes, has a 15-entry `noise_router`, `aquifers` as an object of density functions, `material_rule` as a reference, `legacy_random_source: false` |
| `density_function` | 55 | Router closure reaches 24 files, 27 noise files, 29 types |
| `noise` | 64 | |
| `multi_noise_biome_source_parameter_list` | 2 | `overworld.json` is a preset `{"preset":"minecraft:overworld"}`; the data generator expands it in `reports/biome_parameters/minecraft/overworld.json` to 7594 entries over 56 biomes |
| `material_rule` / `material_condition` | 42 / 8 | New in 26.x; 1.21 used inline `surface_rule` |
| `carver` | 4 | `cave`, `cave_extra_underground`, `canyon`, `nether_cave` |
| `structure_set` | 21 | |
| `placed_feature` / `feature` | 273 / 240 | |
| `biome` | 67 | |

### 5. Biome source

- The Overworld uses `multi_noise`: each biome is described by a point or interval in six climate dimensions plus an offset (7 numbers). The biome is the parameter point with the smallest fitness to the target point. `Climate.quantizeCoord` is `(long)(coord * 10000.0F)`, so the comparison is exact on quantized integers. Source: [Climate.java](https://github.com/dawalishi0396/mc-1.21.11-/blob/main/main/java/net/minecraft/world/level/biome/Climate.java), [Minecraft Wiki, Dimension definition](https://minecraft.wiki/w/Dimension_definition).
- Biome resolution per position is 4x4x4 blocks (quart coordinates). Biome storage in chunks is per 4x4x4 section cell. Source: [depuschm README](https://github.com/depuschm/procedural-generation-guidelines/blob/main/examples/minecraft/README.md).
- cubiomes implements the 1.18+ biome noise lookup with a precomputed binary search tree over the parameter list: [tables/btree18.h](https://github.com/Cubitect/cubiomes/blob/master/tables/btree18.h), [biomenoise.h](https://github.com/Cubitect/cubiomes/blob/master/biomenoise.h).
- Other biome sources exist for the Nether (`multi_noise`), The End (`the_end`) and fixed/checkerboard test dimensions.

### 6. Structures and features

- **Structure placement is two-stage.** Most structures use a region grid (for example 32x32 chunks) with a salt. A `LegacyRandomSource` seeded from region coordinates and seed gives the attempt position inside the region. Then a biome check (and sometimes a surface-height check) decides if the structure starts. Source: [cubiomes README](https://github.com/Cubitect/cubiomes/blob/master/README.md).
- Structure attempt positions depend only on the lower 48 bits of the seed and the salt. cubiomes uses this to search seeds massively in parallel.
- cubiomes does not do block-level terrain. It warns that some structures (desert pyramids, jungle temples, woodland mansions in 1.18+) also check surface height and can give false positives in a biome-only check. Source: cubiomes README.
- `random_spread` placement in deepslate uses `LegacyRandom` seeded with `rx*341873128712 + rz*132897987541 + seed + salt`. The JSPrismarine research note cites this. **[unverified against 26.x source]**
- Strongholds use an iterative ring search. Spawn uses a biome-search loop. Both are expensive and order-dependent. Source: cubiomes README.
- **Features and decoration** run per chunk through the remaining generation statuses: `features`, etc. Every placed feature derives its own random from the chunk decoration seed or the feature seed. Tree shape, ore blob, chest loot, carver paths and jigsaw piece selection all consume random values.
- Jigsaw structures (villages, trail ruins, trial chambers, ancient cities) use templates and pools from the data pack.
- **Terrain-adapting structures** add a `beardifier` density function term to `final_density`. Before 26.3 this was implicit; from 26.3 it is part of the data. Source: [depuschm terrain.md](https://github.com/depuschm/procedural-generation-guidelines/blob/main/examples/minecraft/terrain.md).

### 7. How the community verifies parity

Verification practice has three layers.

```mermaid
flowchart LR
    VJ["Vanilla server jar + libraries<br/>pinned by SHA-256"] --> OR["Java oracle program<br/>runs real vanilla classes"]
    OR --> VEC["Golden vectors<br/>JSON: RNG, noise, density, biomes, chunks"]
    OR --> SRV["Dedicated server world<br/>region files or chunk dumps"]
    VEC --> TEST["Port test suite<br/>bitwise compare internals"]
    SRV --> TEST
    TEST --> LEDGER["Parity ledger per stage<br/>exact / partial / blocked"]
```

**Layer 1 — Java oracle dumps of internal values**

- **JSPrismarine** keeps golden vectors per Java release under `packages/worldgen/vectors/<release>/`. Files: `random.json` (seed mixing, nextLong/nextInt/nextFloat/nextDouble/nextGaussian/nextBoolean/fork/positional factory/name hash), `noise.json` (Perlin, simplex, smeared Perlin, legacy Perlin, normal continentalness), `density.json` (router and aquifer values for all seven vanilla noise settings), `spawn.json`, `chunk.json` (nine whole overworld columns by run-length at seed 1234). The comments name `utils/oracle/DumpWorldgenVectors.java` and `utils/oracle/run.mjs` as the generators. Samples use six fixed positions `[0,0,0]`, `[1,2,3]`, `[16,64,32]`, `[-37,-51,119]`, `[1000,200,-1000]`, `[12345,7,-54321]`. Source: [vectors.ts](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/vectors/vectors.ts), [vectors/26.4](https://github.com/JSPrismarine/JSPrismarine/tree/master/packages/worldgen/vectors/26.4).
- **SeedFindersToolkit** runs `oracle/Oracle.java` against un-obfuscated server classes. Modes: `climate`, `chunkbiomes`, `heights`, `structures`, `slime`, `blockbiomes`, `spawn`, `surface`, `carvers`. Fixtures go to `cache/oracle/<mode>-<seed>.json`. Rust tests compare floating-point values with `to_bits()` for strict equality. Test names: `climate_and_point_biomes_match`, `chunk_biomes_match`, `block_biomes_match`, `spawn_matches`, `surface_chunks_match`, `carved_chunks_match`, `deco_terrain_matches`, `deco_features_matches`. Sources: [DeepWiki 6.1](https://deepwiki.com/jackstanton6/SeedFindersToolkit/6.1-java-oracle-and-fixture-generation), [DeepWiki 6.2](https://deepwiki.com/jackstanton6/SeedFindersToolkit/6.2-rust-parity-tests).
- **horizon-rust** builds a corpus from seeds (including `-9223372036854775808`, `-1`, `0`, `1`, `9223372036854775807` and 20 random longs) and operation lists. Operations include `bits`, `bound`, `int`, `long`, `float`, `double`, `bool`, `decoration`, `feature`, `large`, `salt`, `slime`, `fork`, `pos`, `pos_seed`, `pos_hash`, `consume`. Both legacy and Xoroshiro wrappers are tested at depths 1 to 3. A Java oracle (`VanillaWorldgenRandomOracle.java`) runs against the pinned server jar, and output lines must match the Rust probe line for line. Source: [test_worldgen_random_parity.py](https://github.com/horizon-rust/horizon/blob/main/tools/test_worldgen_random_parity.py).

**Layer 2 — Vanilla chunk dumps**

- **Pumpkin** compares generated chunks against vanilla dumps in `crates/pumpkin-world/assets/tests/` through `src/generation/proto_chunk_test/`. Files include `dumps.rs` (with an `allowed_mismatches` budget and the message "Chunk noise generation mismatches vanilla!"), `stage_parity.rs` (per-stage section hashes), `biome_hashes.rs`, `structure_starts.rs`, `surface_biomes`. Its AGENTS.md says worldgen values must come from the vanilla data pack through codegen, and that tests must compare with vanilla, not with a previous Pumpkin build. Sources: [AGENTS.md](https://github.com/Pumpkin-MC/Pumpkin/blob/master/crates/pumpkin-world/AGENTS.md), [proto_chunk_test/mod.rs](https://github.com/Pumpkin-MC/Pumpkin/blob/master/crates/pumpkin-world/src/generation/proto_chunk_test/mod.rs).
- **SeedFindersToolkit** uses headless dedicated servers: `decoration_oracle.py` injects custom data packs to disable selected features or structures, runs `tick freeze`, force-loads chunks, and reads Anvil `.mca` files. `loot_oracle.py` does the same for chest loot. Source: DeepWiki 6.1.
- **seedcraft** reports block-by-block checks against the official server for each version from 1.20 to 26.4 through `tools/vtest/`. Its accuracy table: random/noise/density functions bit-exact; stored biomes 100%; terrain and surface 99.99995% of blocks; with carvers 99.99965%; features and structures 99.64%; structure starts and pieces 100%; Nether and End 100%. It attributes leftover differences to server thread order in cross-chunk decoration, and to flowing water, leaf distance, and random-tick ice and snow. Source: [seedcraft README, Accuracy](https://github.com/mrdarrengriffin/seedcraft#-accuracy).

**Layer 3 — Static regression hashes and test vectors**

- **cubiomes `tests.c`** contains reference hashes for 1x1 biome queries over 15 versions. `b6_hashes` (seed range ±32) and `b10_hashes` (seed range ±512) are per-version 32-bit hashes of biome IDs over hashed seeds and positions. Example: MC 1.18 6-bit hash `0xade7f891`, 10-bit hash `0xfdede71d`. MC 1.20 6-bit hash `0x0f8888ab`. It also has `testAreas` area hashes and `testNoiseRangeFinder` (compares a fast range finder with brute force). Source: [tests.c](https://github.com/Cubitect/cubiomes/blob/master/tests.c).
- Cubiomes tests are small, fast and independent of a JVM. They are good for regression, but they hash values, so they localise errors poorly.

Concrete vector examples (to show the granularity that is available):

| Vector | Value |
|---|---|
| `random.json`, seed `0`, `upgradeSeedTo128bit` | `["3847398142028685078", "7192185014346937746"]` |
| `random.json`, seed `0`, first Xoroshiro `nextLong` | `"3038984756725240190"` |
| `random.json`, seed `0`, first Xoroshiro `nextInt()` | `-160476802` |
| `random.json`, seed `0`, first Xoroshiro `nextDouble()` | `0.16474369376959186` |
| `noise.json`, Perlin at `[0,0,0]` | `-0.4088919` (f32) |
| `density.json`, seed `1234`, overworld `final_density` at position 0 | `-0.02499884` (f32) |
| `density.json`, seed `1234`, overworld `chunk_surface_level` at positions 0..5 | `[24, 24, 24, 24, 32, 56]` |

Sources: [random.json](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/vectors/26.4/random.json), [noise.json](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/vectors/26.4/noise.json), [density.json](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/vectors/26.4/density.json).

Vector files use `Float.toString` decimal strings, so a reader must round back to f32 before comparison. See [vectors.ts](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/vectors/vectors.ts).

### 8. Prior art and what each one covers

| Project | Language | Coverage | Notes |
|---|---|---|---|
| [cubiomes](https://github.com/Cubitect/cubiomes) | C (MIT) | Biome generation 1.0 to 1.21, structure positions, spawn, strongholds, slime chunks, noise climate sampling | No block terrain, surface, carvers or features. Supported versions stop at `MC_1_21_WD` in `biomes.h`. Has reference hashes in `tests.c`. |
| [xpple/cubiomes](https://github.com/xpple/cubiomes) | C | Adds terrain height to cubiomes | Used by SimpleSeedAnalyser. **[unverified]** version coverage |
| [cubiomes-viewer](https://github.com/Cubitect/cubiomes-viewer) | C/C++ GUI | Map viewer on cubiomes | A reference seed finder. |
| [SimpleSeedAnalyser](https://github.com/ZennithMc/SimpleSeedAnalyser) | C++/Qt on cubiomes | 1.0 to 26.4, 3D terrain view, loot, seed cracking | Uses xpple cubiomes for terrain height and jellejurre's `seed-checker` to confirm against real Minecraft. |
| [seedcraft](https://github.com/mrdarrengriffin/seedcraft) | JavaScript (MIT) | Exact port of the 26.3 and 26.4 generator and all releases back to 1.20 | Reads worldgen JSON from the official client jar at run time. Accuracy table in README. |
| [JSPrismarine](https://github.com/JSPrismarine/JSPrismarine) | TypeScript | Java worldgen with golden vectors; parity suite under `packages/parity` | `packages/worldgen` has random, noise, density, biome, chunk code. Vector directory is the key artefact. |
| [Pumpkin](https://github.com/Pumpkin-MC/Pumpkin) | Rust | Full chunk generation and checking against vanilla dumps | `crates/pumpkin-world` with `proto_chunk_test`. |
| [SeedFindersToolkit](https://github.com/jackstanton6/SeedFindersToolkit) | Rust + Python + Java oracle | RNG, noise, density, biomes, chunk terrain, surface, carvers, decoration, structures, loot | Detailed oracle and test structure. |
| [horizon-rust/horizon](https://github.com/horizon-rust/horizon) | Rust + Java oracle | Worldgen random adapter (legacy and Xoroshiro), counters, forks, seeds | Corpus-driven parity harness. |
| [Amidst](https://github.com/toolbox4minecraft/amidst) | Java (GPL) | Map viewer; historical version support | The older upstream lists up to 1.17; a fork wiki claims newer snapshots. **[unverified]** |
| Chunkbase | Closed source | Web map across many versions | No vectors or source. Only useful for spot checks. |
| [Minecraft Seedfinding Wiki](https://mcseedfinding.miraheze.org/wiki/Java_LCG) | Wiki | Java LCG, Xoroshiro128++, seedfinding methods | Cloudflare blocks automated fetches. Read in a browser. |
| [misode/deepslate](https://github.com/misode/deepslate) | TypeScript (MIT) | Density functions, noise router, aquifers, surface rules, multi-noise biome source, Xoroshiro and legacy randoms, structure-set placement | Useful as an executable specification. No carvers or placed features in the surface pass per the JSPrismarine note. |
| [misode/mcmeta](https://github.com/misode/mcmeta) | Data | Per-version vanilla data generator and asset output (`data`, `data-json`, `summary` branches) | Source of worldgen JSON for each version without a jar. |
| [depuschm/procedural-generation-guidelines](https://github.com/depuschm/procedural-generation-guidelines/blob/main/examples/minecraft/README.md) | Documentation | Current 26.3 pipeline, terrain, structures | Secondary, but current and cites the wiki. |

### 9. Version drift that affects parity

| Change | Version | Impact |
|---|---|---|
| Xoroshiro128++ for overworld worldgen | 1.18 | New RNG path; legacy LCG remains in specific places. |
| Density function and noise router JSON | 1.18+ | Core terrain is data, not code. |
| `multi_noise_biome_source_parameter_list` | 1.19.4 | Overworld parameter list can be a preset in code or an explicit JSON list. |
| `material_rule` and `material_condition` registries replace inline surface rules | 26.x | A 1.21 parser does not read 26.x packs. |
| `aquifers` becomes an object of density functions | 26.x | Replaces `aquifers_enabled` and `ore_veins_enabled` booleans. |
| Structure beard term no longer implicit in `final_density` | 26.3 | Density stack differs from 1.21.x. |
| `chunk_surface_level` router field; `interpolated` sets cell size | 26.3 | Router field names and cell grid differ. |
| `upscale` density function with five interpolation modes | 26.4 pre-release | New interpolation semantics. |
| Template palettes keyed `id`/`properties` | 26.x | Different from 1.21 `Name`/`Properties`. |

Source for the 26.x rows: [JSPrismarine research note](https://github.com/JSPrismarine/JSPrismarine/blob/master/docs/research/cross-edition-worldgen-parity.md) (measured on 26.3 data generator output) and [depuschm terrain.md](https://github.com/depuschm/procedural-generation-guidelines/blob/main/examples/minecraft/terrain.md).

### 10. Traps that break bit-exactness

1. **Signed and unsigned integer semantics.** Java `int` overflow in `Mth.getSeed`, `long` wrapping, `>>>` versus `>>`, and `Integer.remainderUnsigned` in `nextInt(bound)`. Use explicit wrapping types in Blood.
2. **`float` versus `double`.** Vanilla mixes both. `Mth.sin` returns a `float` from a table. Vectors encode f32 values as decimal strings. Re-implement f32 arithmetic with exact rounding at each step.
3. **No fast math.** No reassociation, no fused multiply-add, no `-ffast-math`. Java `double` and `float` expressions have strict evaluation order since Java 17.
4. **Library math functions.** `Mth.sin/cos` depends on `Math.sin` values baked into vanilla's 65536-entry table. `Math.pow(2.0, n)` for integer `n` is exact. Other `Math` functions such as `sin`, `cos`, `atan2`, `exp` may differ between Blood's libm and Java's fdlibm. Prefer tables or an fdlibm-compatible implementation where vanilla uses them.
5. **Evaluation order and caching.** `cache` and `flat_cache` wrappers change how often a function is evaluated. Some density function types short-circuit. Keep the same traversal order.
6. **RNG consumption counts.** Skipping an octave consumes 262 draws from the legacy random source (`skipOctave`). A zero amplitude skips an octave. `consumeCount(n)` on Xoroshiro calls `nextLong` n times. A wrong draw count desynchronises everything after it.
7. **Missed forks.** `forkPositional` consumes two `nextLong` from its parent. `PerlinNoise.create` calls `forkPositional` and then one `fromHashOf` per octave. `fromHashOf` uses MD5 for Xoroshiro factories and `String.hashCode` for legacy factories.
8. **Zero state guard.** An all-zero Xoroshiro state is replaced. `[unverified]` Whether any reachable path hits it, but implement it.
9. **Feature-level nondeterminism in vanilla.** A port can be bit-exact on deterministic stages and still differ on cross-chunk decorations because the vanilla server orders those by thread. Do not use those differences as failure signals without a tolerance budget.
10. **Version mix-ups.** The decompiled 1.21.11 and the 26.3 data pack differ. Keep code and data on the same version.

## Resources

- [cubiomes](https://github.com/Cubitect/cubiomes) — C library for Java biome generation and feature/structure finding; README explains structure search and limits.
- [cubiomes rng.h](https://github.com/Cubitect/cubiomes/blob/master/rng.h) — Reference C for Java LCG, Xoroshiro128++, `nextInt`, `nextFloat`, `nextDouble`, seed helpers.
- [cubiomes noise.h](https://github.com/Cubitect/cubiomes/blob/master/noise.h) — Perlin, simplex, octave and double Perlin interfaces.
- [cubiomes tests.c](https://github.com/Cubitect/cubiomes/blob/master/tests.c) — Reference biome hashes for 15 versions; noise range finder test.
- [cubiomes biomes.h](https://github.com/Cubitect/cubiomes/blob/master/biomes.h) — Version enum up to `MC_1_21_WD`, biome IDs.
- [cubiomes biomenoise.h](https://github.com/Cubitect/cubiomes/blob/master/biomenoise.h) — 1.18+ biome noise interface.
- [cubiomes tables/btree18.h](https://github.com/Cubitect/cubiomes/blob/master/tables/btree18.h) — Binary search tree for 1.18 biome parameters.
- [cubiomes-viewer](https://github.com/Cubitect/cubiomes-viewer) — GUI map viewer built on cubiomes.
- [SimpleSeedAnalyser](https://github.com/ZennithMc/SimpleSeedAnalyser) — Seed finder with 3D terrain, loot and cracking; notes on verification and dependencies.
- [seedcraft](https://github.com/mrdarrengriffin/seedcraft) — JavaScript exact generator 1.20 to 26.4; README has accuracy table and verification notes.
- [seedcraft tools/vtest/NOTES.md](https://github.com/mrdarrengriffin/seedcraft/blob/main/tools/vtest/NOTES.md) — Notes on how the reference checks work. **[unverified: path assumed from README link]**
- [JSPrismarine cross-edition research](https://github.com/JSPrismarine/JSPrismarine/blob/master/docs/research/cross-edition-worldgen-parity.md) — Java vs Bedrock, RNG, data pack statistics, verification method.
- [JSPrismarine worldgen package](https://github.com/JSPrismarine/JSPrismarine/tree/master/packages/worldgen) — TypeScript worldgen implementation.
- [JSPrismarine worldgen vectors](https://github.com/JSPrismarine/JSPrismarine/tree/master/packages/worldgen/vectors/26.4) — random, noise, density, spawn, chunk JSON vectors.
- [JSPrismarine vectors.ts](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/vectors/vectors.ts) — Documents the vector files, the oracle generator, and the six fixed positions.
- [JSPrismarine random.test.ts](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/src/random/random.test.ts) — Tests over seed mixing, positional factory, RNG sequences.
- [JSPrismarine randomSupport.ts](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/worldgen/src/random/randomSupport.ts) — Seed mixing, MD5 name hash, `Mth.getSeed`, positional seed.
- [JSPrismarine terrain parity test](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/parity/src/worldgen.terrain.test.ts) — Compares whole overworld columns at seed 1234.
- [JSPrismarine parity README](https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/parity/README.md) — Describes the parity families and golden files.
- [SeedFindersToolkit Java oracle (DeepWiki)](https://deepwiki.com/jackstanton6/SeedFindersToolkit/6.1-java-oracle-and-fixture-generation) — Oracle modes, fixture scripts, decoration and loot checks.
- [SeedFindersToolkit Rust parity tests (DeepWiki)](https://deepwiki.com/jackstanton6/SeedFindersToolkit/6.2-rust-parity-tests) — Test functions, bitwise comparison, run-length fixtures.
- [horizon test_worldgen_random_parity.py](https://github.com/horizon-rust/horizon/blob/main/tools/test_worldgen_random_parity.py) — Corpus-driven RNG parity harness with a Java oracle.
- [Pumpkin AGENTS.md (pumpkin-world)](https://github.com/Pumpkin-MC/Pumpkin/blob/master/crates/pumpkin-world/AGENTS.md) — Rules for worldgen work: vanilla data pack through codegen, tests against vanilla dumps.
- [Pumpkin proto_chunk_test](https://github.com/Pumpkin-MC/Pumpkin/blob/master/crates/pumpkin-world/src/generation/proto_chunk_test/mod.rs) — Test module list (dumps, stage parity, biome hashes, structure starts).
- [Xoroshiro128++ reference C](https://xoroshiro.di.unimi.it/xoroshiro128plusplus.c) — Blackman and Vigna reference implementation.
- [Scrambled Linear Pseudorandom Number Generators (paper)](https://vigna.di.unimi.it/ftp/papers/ScrambledLinear.pdf) — Design and analysis of Xoroshiro/Xoshiro.
- [Minecraft Seedfinding Wiki, Java LCG](https://mcseedfinding.miraheze.org/wiki/Java_LCG) — Community reference for Java LCG in Minecraft.
- [Minecraft Seedfinding Wiki, Xoroshiro128++](https://mcseedfinding.miraheze.org/wiki/Xoroshiro128%2B%2B) — Community reference; states it was added in 1.18.
- [Minecraft Wiki, World seed](https://minecraft.wiki/w/World_seed) — Seed format, text hashing to 32-bit.
- [Minecraft Wiki, Density function](https://minecraft.wiki/w/Density_function) — Every density function type and its fields, with history notes.
- [Minecraft Wiki, Noise router](https://minecraft.wiki/w/Noise_router) — Router fields and how they are used.
- [Minecraft Wiki, Noise settings](https://minecraft.wiki/w/Noise_settings) — `noise_settings` JSON layout.
- [Minecraft Wiki, Dimension definition](https://minecraft.wiki/w/Dimension_definition) — `multi_noise` biome source and parameter lists.
- [Minecraft Wiki, World generation](https://minecraft.wiki/w/World_generation) — Generation steps and stage descriptions.
- [misode/deepslate](https://github.com/misode/deepslate) — TypeScript library that emulates density functions, noise router, multi-noise, randoms.
- [misode/mcmeta](https://github.com/misode/mcmeta) — Versioned vanilla data generator output; `data`, `data-json`, `summary` branches.
- [misode worldgen generators](https://misode.github.io/worldgen) — Web tools showing the current schema for worldgen JSON files.
- [depuschm minecraft README](https://github.com/depuschm/procedural-generation-guidelines/blob/main/examples/minecraft/README.md) — Current pipeline steps and sources (26.3).
- [depuschm terrain.md](https://github.com/depuschm/procedural-generation-guidelines/blob/main/examples/minecraft/terrain.md) — Climate parameters, terraces, stage order, 26.x notes.
- [1.21.11 source mirror (dawalishi0396)](https://github.com/dawalishi0396/mc-1.21.11-) — Decompiled vanilla classes used above.
- [MultiNoiseBiomeSource reference, 26.x](https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/world/level/biome/multinoisebiomesource) — 26.x class reference for the biome source.
- [Amidst](https://github.com/toolbox4minecraft/amidst) — Historical Java map viewer.
- [Chunkbase](https://www.chunkbase.com/) — Closed-source seed map; use for manual spot checks only.

## Open questions

1. **Target version.** Which Java version does Coagulate aim to match first: 26.3, 26.4, or an older 1.21.x? The data schema, noise router fields and interpolation types differ. Most public test vectors and decompiled mirrors are for 1.21.x and 26.4.
2. **Blood numeric semantics.** Does Blood define wrapping integer arithmetic, signed and unsigned shifts, exact IEEE 754 f32/f64 rounding, float-to-int casts, and access to bit reinterpretation? Do its math functions match Java's fdlibm? This must be verified with the Blood language agents.
3. **Oracle access.** Which version's server jar can Coagulate legally download and run in CI, and what is Mojang's EULA position on automated oracle runs and on committed vectors derived from game classes?
4. **Vector licensing.** JSPrismarine and SeedFindersToolkit vectors are generated from Mojang code and data. Can Coagulate reuse them, or must it generate its own from a pinned jar?
5. **Feature-level target.** Should Coagulate target zero differences on deterministic stages and use a tolerance for cross-chunk decorations, or should it define a deterministic feature order of its own? Vanilla's own server does not give one fixed result for those features.
6. **Scope of stages.** Is block-level terrain needed in v1, or is biome, structure and spawn parity enough for seed finding first? cubiomes-level parity is much cheaper than full block generation.
7. **Old versions.** Is legacy (pre-1.18) layered biome generation and legacy noise in scope? cubiomes covers it for biomes; the 1.18+ noise stack is a different design.
8. **26.x source truth.** The clean source mirror found is 1.21.11. For 26.3 and 26.4, the data generator output and deepslate cover much of the schema, but a class-level reference for the new density function types and `material_rule` code is not yet identified.
9. **Bedrock.** Is Bedrock parity ever wanted? Terrain and biomes can match, but structures and features use an undocumented RNG and cannot be bit-identical.
10. **Structure piece layout.** cubiomes and biome-level tools do not compute jigsaw piece lists. Seedcraft claims 100% structure starts and pieces. What piece-level parity, if any, does Coagulate need?

## Recommendations for Coagulate

### 1. Set a parity ladder and do not skip levels

```mermaid
flowchart TD
    L0["L0 RNG core<br/>Legacy LCG, Xoroshiro128++, seed upgrade,<br/>positional factories, decoration seeds"] --> L1["L1 Noise<br/>NormalNoise, PerlinNoise, ImprovedNoise,<br/>SimplexNoise, Mth sin/cos table"]
    L1 --> L2["L2 Density functions<br/>interpreter + noise router samples"]
    L2 --> L3["L3 Biome source<br/>multi_noise, quantized climate, 4x4x4 cells"]
    L2 --> L4["L4 Terrain chunk<br/>noise cells, interpolation, aquifer, material rules"]
    L4 --> L5["L5 Carvers"]
    L4 --> L6["L6 Structure starts<br/>region grid, salt, biome check"]
    L6 --> L7["L7 Features and decoration"]
```

Each level needs its own golden file and its own ledger row: target version, oracle jar SHA-256, vector file, pass count, known gaps. Levels 0 to 3 are cheap to test and catch most porting errors early. Level 4 is where block-level parity starts.

### 2. Build a Java oracle harness first, and keep it out of the runtime server

- Write a small Java program under `tools/oracle/` that runs against a pinned vanilla server jar (plus libraries) and dumps JSON vectors. Mirror the modes already used by the community: random sequences and seed mixing, noise samples, density function and router samples per noise setting, biome per 4x4x4 cell, whole chunk columns as block-state run-lengths, structure starts.
- Pin the jar by SHA-256 and store the hash with each vector file. Store the oracle source and the dump command in the repository.
- Do not call Java from Coagulate. Coagulate tests read JSON vectors that the oracle produced.
- Make an `oracle-refresh` task for maintainers. Normal CI needs no JVM and no network.

### 3. Use only vanilla as the oracle

- Two independent ports that agree prove only that they share bugs. JSPrismarine states this explicitly: expected numbers come from the Java oracle, not from a second formula.
- Other ports are useful for locating a difference, for reading algorithm structure, and for comparison counts. Do not make them pass/fail sources.

### 4. Pin one version and freeze its data pack

- Pick one target version at the start, for example 26.4 or 26.3. Record it in one constant.
- Freeze the vanilla data pack JSON for that version in test fixtures, from `misode/mcmeta` `data-json` branch or the jar. Include the data pack format number.
- State clearly in the README that other versions are out of scope until the ladder is 100% green on the pinned version.
- If old versions are needed later, treat each as a separate data pack and code path. Do not add version branches inside the hot noise code.

### 5. Implement the data-driven stack as an interpreter, not as hardcoded Overworld code

- Load `noise_settings`, `noise`, `density_function`, `multi_noise_biome_source_parameter_list`, `material_rule`, `carver`, `structure_set`, `placed_feature`, `biome` from JSON.
- Compile density function JSON into an immutable expression graph once per world. Evaluate in the exact order of the JSON types. Give `cache`, `interpolated`, `flat_cache`, `squeeze`, and `range_choice` the same semantics as vanilla.
- Handle the type set of the pinned version only. Keep an explicit list of unsupported types that fails loudly.
- A custom data pack should work without code changes once the interpreter is complete. That is the real test of the design.

### 6. Make the numeric layer explicit in Blood

- Define wrapper types or helper functions for Java `int` and `long` arithmetic (wrap on overflow), `>>>`, and `Mth.floor`. Do not rely on default overflow behaviour.
- Use `f32` and `f64` with strict rounding. Check compiler flags and codegen: no fast-math, no FMA contraction, no automatic vectorisation that changes summation order in noise octave loops. This needs a check with the Blood toolchain.
- Copy constants and expressions literally from source, including `1.0181268882175227`, `10430.378350470453`, `0.16666666666666666`, and the `1.110223E-16F` double constant.
- For `Mth.sin/cos`, embed the 65536-entry f32 table as data or generate it from an fdlibm-equivalent `sin`. Do not call the host libm.
- Where vanilla calls `Math.sin`, `Math.cos`, `Math.atan2` or `Math.exp`, find out whether Blood's library gives the same bits. If not, provide a compatible implementation or precomputed tables.

### 7. Structure the RNG module around naming, not around one seed

- Model the vanilla types directly: `RandomSource`, `LegacyRandomSource`, `XoroshiroRandomSource`, `PositionalRandomFactory`, `WorldgenRandom`.
- Make each type a small state machine that counts consumed draws. Add tests that assert the draw count after each operation (horizon's `consume` operation is an example).
- Cover both the legacy positional factory (`String.hashCode`) and the Xoroshiro positional factory (MD5). They coexist in one world: structure placement uses the legacy one, noise uses the MD5 one.
- Test the known edge seeds: `0`, `-1`, `Long.MIN_VALUE`, `Long.MAX_VALUE`, and a few random 64-bit values, for both legacy and Xoroshiro.

### 8. Compare at the right granularity per level

| Level | Comparison unit | Equality rule |
|---|---|---|
| L0 | Each RNG operation result, seed mix, positional seed | Exact integer equality |
| L1 | Noise sample at fixed positions | Exact f32/f64 bit equality (compare bit patterns after rounding to the stored type) |
| L2 | Router and aquifer samples at fixed and random positions, per noise setting | Exact bit equality |
| L3 | Biome ID per 4x4x4 cell over a region, and climate tuple per point | Exact equality |
| L4 | Whole chunk block states after terrain, surface and aquifer; plus section hashes | Exact equality with a tracked budget of zero for terrain; record any exception explicitly |
| L5 | Chunk block states after carvers | Same |
| L6 | Structure starts per chunk and structure piece bounding boxes | Exact for starts; piece lists only if needed |
| L7 | Block states after features | Tolerance ledger; note cross-chunk order effects |

- For f32 vectors, parse decimal strings and round to f32, then compare bit patterns. Do not compare decimal strings.
- For chunks, normalise block states before comparing: put block ID first and sort properties. Pumpkin and SeedFindersToolkit both do this.

### 9. Track vanilla's own nondeterminism honestly

- Write a short section in the parity ledger that repeats seedcraft's finding: terrain, biomes, surface, carvers, structure starts and stored biomes can reach exact parity; cross-chunk feature decoration and post-generation ticks vary between two vanilla server runs.
- Run the same seed twice on a vanilla server, at two thread counts if possible, and record where results differ. Keep those differences out of failure budgets.
- Do not tune Coagulate code to match one server run on those features until the deterministic stages are exact.

### 10. Respect vanilla's threading only where it matters

- Coagulate can generate chunks in parallel. The generator must be pure per chunk with respect to the seed, version and neighbouring chunk state that vanilla uses (for example beardifier inputs and feature placement that reads neighbour chunks). If chunk results depend on order, the parallel schedule is part of the semantics. Avoid this at first: keep the dependency set explicit, and test with one chunk at a time.

### 11. Reuse community artefacts carefully

- **Use as reference:** cubiomes source for structure/salt configs, biome tree, and the fast biome noise; deepslate for schema and density evaluation order; the JSPrismarine research note for 26.x data statistics and Bedrock differences; depuschm docs for a reading list and current pipeline.
- **Reuse only with a licence check:** cubiomes (MIT) can be translated when useful. JSPrismarine and SeedFindersToolkit vectors should be regenerated from your own oracle unless their licence clearly allows redistribution. seedcraft is MIT for code only; its README notes that no game data is committed.
- **Do not ship a vanilla data pack unless the project decides to accept Mojang's asset terms.** Fetch it at build time or from the user's own jar, or keep only the minimum JSON needed for tests.

### 12. Suggested first milestone

A realistic first milestone is L0 to L3, on one pinned version:

1. L0 passes JSPrismarine-style RNG vectors retargeted to the pinned version, with at least a few thousand draw values across several seeds, including `nextInt(bound)` with power-of-two and non-power-of-two bounds, `nextGaussian`, `fork`, `forkPositional`, `fromHashOf`, and `at(x,y,z)`.
2. L1 passes noise vectors for Perlin, simplex, smeared and normal noise at the six fixed positions plus 100 random positions.
3. L2 passes router and aquifer values for all seven noise settings at the same positions.
4. L3 passes biome IDs for a set of chunks at a few seeds.
5. The oracle script regenerates all vectors from the pinned jar with one command, and the test suite reports a per-level pass count.

This path gives a working seed and biome layer for seed-finder-style search early, and it builds the numeric and RNG foundation that the block-level terrain levels need.
