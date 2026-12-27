# worldgen

Seed-exact world generation for Minecraft Java Edition 26.4.1. Vanilla is the specification.

## Sources of truth

- The vanilla classes, decompiled with Vineflower into `~/.cache/coagulate/decompiled/src/` (never in Git). Read the 26.4.1 code, not older guides: 26.4 changed the noise and density function system (float values, `DensityBuffer`, `upscale`, new `NormalNoise` parameters).
- The vanilla data pack JSON, built into `pkg/vanilla` (`vanilla.data`, `vanilla.structure_template`). `DataPack.vanilla()` reads it; no files at run time.
- Test vectors from `tools/oracles/worldgen` in `~/.cache/coagulate/worldgen-vectors/`. Tests skip when the vectors are missing.

## Parity ladder

Each level uses the levels above it. A level is "verified" only when its tests compare it with vanilla vectors or vanilla chunks.

| Level | Files | Tests | Status |
|---|---|---|---|
| 1. RNG and Java math | `rng.blood`, `mth.blood`, `mth_log.blood` | `rng_tests.blood` | verified |
| 2. Noise | `noise.blood` | `density_tests.blood` (noises) | verified |
| 3. Density functions | `df.blood`, `interval.blood`, `state.blood`, `density.blood`, `density_volume.blood`, `density_upscale.blood`, `volume.blood` | `density_tests.blood` | verified (7 noise settings) |
| 4. Biomes and spawn | `climate.blood`, `biome_presets.blood`, `biome.blood`, `spawn.blood` | `biome_tests.blood`, `spawn_tests.blood` | verified |
| 5. Terrain | `terrain.blood`, `material.blood`, `generator.blood`, `carver.blood`, `structure_beard.blood` | `terrain_tests.blood` | verified (5 presets and dimensions, with structure beards) |
| 6. Structure placement and starts | `structure_set.blood`, `structure.blood`, `structure_start.blood`, `jigsaw.blood`, `template.blood`, `pieces*.blood` | `structure_set_tests.blood`, `structure_start_tests.blood`, `template_tests.blood` | verified, except the starts in progress |
| 7. Features | `feature.blood`, `feature_sort.blood`, `feature_dispatch.blood`, `feature_*.blood`, `tree_*.blood`, `blockpred.blood`, `ruletest.blood`, `providers.blood`, `survive.blood`, `update_shape.blood`, `region.blood` | `feature_sort_tests.blood`, `feature_tests.blood`, `tree_tests.blood` | feature order verified; feature placement in progress |
| 8. Structure pieces in the world | `structure_step.blood`, `pieces_place.blood`, `template_place.blood`, `template_processor.blood`, `template_rotation.blood` | `feature_tests.blood` | in progress |
| 9. Chunk pipeline (server entry point) | `chunkgen.blood`, `generate.blood`, `end_gateways.blood`, `data.blood`, `blocks.blood` | `end_gateways_tests.blood` | API ready; complete when levels 7 and 8 are |

## Files

| File | Content |
|---|---|
| `rng.blood` | Legacy LCG, Xoroshiro128++, `WorldgenRandom`, positional factories, seed helpers |
| `mth.blood` | Java and `Mth` arithmetic (floor, lerp, sine table, Java min/max/clamp) |
| `mth_log.blood` | `Math.log` as the HotSpot x86-64 intrinsic computes it |
| `noise.blood` | Perlin, smeared Perlin, simplex, `NoiseStack`, `NormalNoise` |
| `interval.blood` | `Interval` range analysis (it changes which samplers vanilla compiles) |
| `data.blood` | Data pack files and JSON helpers |
| `df.blood` | Density function trees (interned, so equal trees have equal ids), parser, ranges, domain axes |
| `state.blood` | `RandomState`: noise seeding, the vanilla rewrite rules and the compiler |
| `density.blood` | Compiled samplers, `SamplerContext`, the point path |
| `density_volume.blood` | The volume path of each sampler |
| `density_upscale.blood` | `upscale` samplers (`PolymorphicUpscaler`) |
| `volume.blood` | `DensityVolume` |
| `climate.blood` | `Climate`: quantization, parameter points, the R-tree search with its "last result" cache |
| `biome_presets.blood` | The overworld (`OverworldBiomeBuilder`) and nether parameter lists |
| `biome.blood` | Biome registry, climate sampler, biome sources, noise biome chunks, per-block chunk biomes, zoom |
| `blocks.blood` | Block state strings to vanilla state ids |
| `material.blood` | Material rules and conditions (surface rules, ore veins) |
| `terrain.blood` | `NoiseChunk`, `Aquifer`, `NoiseColumn`, terrain chunk output |
| `generator.blood` | `NoiseBasedChunkGenerator`: settings and the terrain step with carvers |
| `carver.blood` | Cave and canyon carvers, `CarvingMask` |
| `providers.blood` | Int, float and height providers |
| `spawn.blood` | `NoiseSpawnFinder` |
| `feature_sort.blood` | `FeatureSorter` |
| `region.blood` | Proto chunks, heightmaps, block tags, `WorldGenRegion` |
| `chunkgen.blood` | `WorldGen`: one dimension's chunk steps |
| `generate.blood` | `ChunkPipeline`: the server entry point (chunks to `world.Chunk`, spawn column) |
| `end_gateways.blood` | The gateway order of the dragon fight |
| `feature.blood` | Decoration step, placement modifiers, block state providers |
| `feature_dispatch.blood` | Feature type dispatcher and the selector features |
| `feature_*.blood` | Feature types |
| `blockpred.blood` | Block predicates |
| `ruletest.blood` | Rule tests |
| `survive.blood` | `canSurvive` rules for generated blocks |
| `update_shape.blood` | `BlockState.updateShape` for generated blocks, `StructureTemplate.updateShapeAtEdge`, direction helpers |
| `feature_tree.blood` | `tree` and `fallen_tree` features, Java `HashSet` order of the tree position sets, leaf distances |
| `tree_trunk.blood` | Trunk placers and root placers |
| `tree_foliage.blood` | Foliage placers |
| `tree_decorator.blood` | Tree decorators |

## Parity status

| Level | Status |
|---|---|
| RNG (all kinds, forks, positional, seeds) | verified against vectors |
| `Mth` sine table | verified (65536 entries) |
| `Math.log` (Gaussian draws, climate search) | verified against vectors from an Intel and an AMD machine |
| Noises (all 64, point and volume paths) | verified |
| Density functions, all 7 noise settings, point and volume paths | verified |
| Biomes (climate, R-tree, all sources, noise and per-block chunk biomes, zoom) | verified against vectors |
| Spawn origin search (`NoiseSpawnFinder`) | verified against vectors |
| Feature order (`FeatureSorter`) | verified against vectors |
| Terrain, aquifers, surface rules, ore veins, carvers (all 5 presets and dimensions) | verified against vanilla chunks (ChunkOracle) |
| Structure beards (Beardifier) in terrain | hooked in; acceptance test not run yet |
| Tree position set order (`HashSet<BlockPos>`) | verified against vectors (300 sets) |
| Features (trees, decorators, `updateShape`) | written, not verified yet: the feature oracle is in progress |
| Structure placement and starts | see the structure files; fortress, stronghold and mansion in progress |
| Structure pieces in the world | missing |

## Decisions

- Density values are `f32` and every expression keeps the vanilla evaluation order. Blood does not contract `a * b + c` into FMA (checked).
- Caches are kept faithful: a cache hit can return a value from the volume path, which can differ from the point path.
- `Math.log` is not `StrictMath.log`: HotSpot replaces it with the Intel LIBM stub, which differs in the last bit for about 5% of inputs. The stub starts from the CPU's `rcpps` reciprocal, which differs between Intel and AMD, but the final values were equal for 3 million sampled inputs.
- Proto chunk ticks keep one tick per position and type and no delay, as `ProtoChunkTicks` saves them.
- The volume path and the point path of each sampler are both ported, because vanilla uses both and they can give different floats (for example `upscale`).
