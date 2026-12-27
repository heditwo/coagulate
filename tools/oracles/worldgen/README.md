# Worldgen oracle

A small Java program that calls the vanilla server classes and writes test vectors for `pkg/worldgen`.

The output goes to `~/.cache/coagulate/worldgen-vectors/`. Do not commit the output: it is derived from Mojang code.

## Use

```sh
tools/oracles/worldgen/run.sh rng
tools/oracles/worldgen/run.sh noise 12345
tools/oracles/worldgen/run.sh density 12345 overworld
tools/oracles/worldgen/run.sh biome 12345 overworld
```

The `biome` mode accepts the dimensions `overworld`, `nether`, `end`, `large_biomes` and `amplified`. It writes the quantized climate values, the noise biomes, the zoomed biomes (`BiomeManager`), and the noise biomes and per-block biomes of some chunks. The per-block biomes come from a vanilla `ProtoChunk` filled by `CachedChunkBiomeResolver`. Biomes are written as their path without the `minecraft:` namespace. The R-tree of a parameter list remembers its last result, so the tests must send the queries in the same order as the oracle.

`run.sh` compiles `Oracle.java` against the extracted server jar and its libraries in `~/.cache/coagulate/datagen/26.4.1/`. Run `tools/vanilla/datagen.sh` first if that folder is missing.

## Output format

Plain text, one record on each line, fields separated by one space. Floats are written as their raw IEEE bits in decimal (`Float.floatToRawIntBits` or `Double.doubleToRawLongBits`).

## Chunk oracle

`ChunkOracle.java` makes vanilla chunks to an intermediate generation stage and writes their biomes or blocks. It loads the registries as the dedicated server does for a new world (vanilla data pack, `WorldLoader.load` steps, world preset of the level type). It makes the `RandomState` and the structure state as `ChunkMap` does. Then it runs the steps of `ChunkPyramid.GENERATION_PYRAMID` on `ProtoChunk` objects, with the same neighbour chunks:

1. `STRUCTURE_STARTS` for the 17 × 17 chunks around the chunk (real structure starts, with a structure template manager).
2. `STRUCTURE_REFERENCES` for the chunk (same logic as `ChunkGenerator.createReferences`).
3. `NOISE_BIOMES` for the 3 × 3 chunks around the chunk, with `Blender.empty()` (a new world has no old chunks).
4. `BIOMES` for the chunk, with the neighbour resolver of `ChunkStatusTasks.makeNoiseBiomeResolver`.
5. `TERRAIN` for the chunk (only the modes `terrain` and `noise`).

### Use

```sh
ORACLE_MAIN=ChunkOracle tools/oracles/worldgen/run.sh MODE DIMENSION SEED CX CZ [CX CZ ...]
ORACLE_MAIN=ChunkOracle tools/oracles/worldgen/run.sh compare DIMENSION SEED WORLD_DIR [MAX_CHUNKS] [nofeatures] [nocarvers]
```

- `MODE`: `biomes`, `terrain` or `noise`.
  - `biomes`: the noise biomes after `NOISE_BIOMES` and the block biomes after `BIOMES`.
  - `terrain`: the blocks after `TERRAIN` without carvers. This is `NoiseBasedChunkGenerator.buildTerrain` with a null carving mask (`NoiseChunk` and `ChunkTerrainBuilder.fillChunk`). It includes the surface rules, aquifers and the Beardifier.
  - `noise`: the blocks after the full vanilla `TERRAIN` step, with carvers.
- `DIMENSION`: `overworld`, `large_biomes`, `amplified` (the overworld of these world presets), `nether` or `end`.
- `SEED`: the world seed as a decimal `long`.
- `CX CZ`: chunk coordinates. You can give many pairs.

The output file is `~/.cache/coagulate/worldgen-vectors/chunk-MODE-DIMENSION-SEED.txt`.

### Output format

One record on each line. Fields are separated by one space. The first line is:

```
meta MODE DIMENSION SEED MIN_Y HEIGHT
```

Lists of values use run-length encoding: each token is `COUNT*VALUE` (for example `25100*minecraft:lush_caves`). Values do not contain spaces or `*`.

Mode `biomes` writes two records for each chunk:

- `noisebiomes CX CZ TOKENS...`: the 4 × 4 × 4 block cells (quarts) of the chunk after `NOISE_BIOMES`. The order is quart Y (from the bottom, outermost), then Z, then X (innermost). There are `HEIGHT / 4 × 16` values.
- `biomes CX CZ TOKENS...`: the biome of each block after `BIOMES`. The order is Y (from `MIN_Y`, outermost), then Z, then X (innermost). There are `HEIGHT × 256` values.

Biomes are registry keys, for example `minecraft:plains`.

Modes `terrain` and `noise` write three records for each chunk:

- `structures CX CZ N NAME@SX,SZ ...`: the N structure starts that the Beardifier of the chunk uses (structures with a terrain adaptation that is not `none`), sorted. `SX,SZ` is the chunk of the start. `N = 0` means that no structure changes the terrain of the chunk.
- `blocks CX CZ TOKENS...`: the block state of each block, in the same order as `biomes`. A block state is `minecraft:name` or `minecraft:name[prop=value,...]` with the properties sorted by name.
- `post CX CZ N X,Y,Z ...`: the N positions given to `markPosForPostProcessing` (absolute block coordinates), in the order of the vanilla lists (section by section).

### Validation mode

`compare` reads the region files of a world that the vanilla server made with the same seed. It compares:

- the block biomes of each saved chunk at status `biomes` or later (at most `MAX_CHUNKS`, near 0,0 first);
- the blocks and the post-processing positions of saved proto chunks that still have their terrain blocks. Use `nocarvers` to compare with mode `terrain` instead of `noise`.

Features change blocks, so make the world with features off: `java -DMC_DEBUG_ENABLED=true -DMC_DEBUG_DISABLE_FEATURES=true -jar server.jar nogui` (add `-DMC_DEBUG_DISABLE_CARVERS=true` for `nocarvers`), and give `nofeatures`. Then every proto chunk from `terrain` to `spawn` is compared. Full chunks are not compared, because post-processing and ticks change them. Without `nofeatures`, only `terrain` chunks without a `features` neighbour are compared, and a normal world has almost none.

The exit code is 0 when all compared chunks are equal.

### Limits

- The carving step gives `null` as `carverBiomeRegion`. Vanilla gives the `WorldGenRegion` and keeps the carver biome of each source chunk in that chunk. The value comes from the same position and the same biome source, so the result is the same.
- Blending with old chunks is not used (`Blender.empty()`), because a new world has no old chunks.

## Machine

Run the oracles on the x570, not on the main machine: `x570-run tools/oracles/worldgen/run.sh ...`. In a `bash -c` command, put Java on the `PATH` first: `export PATH=$(dirname $(mise which java)):$PATH`.

## Other programs

- `HashOrderOracle.java`: the iteration order of `java.util.HashSet` for block positions (the tree position sets). It needs no server classes: `java tools/oracles/worldgen/HashOrderOracle.java ~/.cache/coagulate/worldgen-vectors/hash-order.txt`.
- `rcpps_steps.c`: prints the float mantissas where the rounded 7-bit `rcpps` reciprocal changes. `mth_log.blood` keeps these steps. Compile and run it on the CPU that you measure: `gcc -O1 -o rcpps rcpps_steps.c && ./rcpps`.
