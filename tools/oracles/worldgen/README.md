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

## Feature oracle

`FeatureOracle.java` runs the vanilla `FEATURES` step on the chunks of `ChunkOracle.World` and writes the chunks after decoration.

```sh
x570-run bash -c 'export PATH=$(dirname $(mise which java)):$PATH; ORACLE_MAIN=FeatureOracle tools/oracles/worldgen/run.sh MODE DIMENSION SEED CX CZ [CX CZ ...] [nostructures]'
```

The output file is `~/.cache/coagulate/worldgen-vectors/feature-MODE-DIMENSION-SEED[-nostructures].txt`. Another agent can start `x570-run` at the same time and copy its older cache back over your new file. Copy the file to a private name on the x570 in the same command, and get it with `rsync`.

### How the oracle decorates a chunk

1. It makes the 3 × 3 chunks around the chunk to `TERRAIN` (as in `ChunkOracle`, with carvers), and primes the heightmaps as `ChunkStatusTasks.buildTerrain` does.
2. It decorates the chunk on `OracleRegion`, a `WorldGenLevel` that does the same as `WorldGenRegion` for the `FEATURES` step: chunks at distance 1 are the terrain chunks, writes are limited to distance 1, the region random is `worldgen_region_random` at the chunk origin.
3. Chunks at distance 2 to 8 are empty chunks at `STRUCTURE_STARTS`. Vanilla can see other states at that distance, because it depends on the timing of the chunk system.
4. The light engine has no lit chunk, as before `INITIALIZE_LIGHT`: block light is 0, sky light is 15 where the dimension has sky light.
5. Without `nostructures`, `ChunkGenerator.applyBiomeDecoration` runs as in vanilla, with structure pieces. With `nostructures`, no chunk has structure starts, as in a world with `generate-structures=false`.
6. Entities that features add (end crystals) are not written.

### Modes

- `single`: decorates only the target chunk and writes the 3 × 3 chunks around it (features write into the neighbours).
- `full`: decorates the 3 × 3 chunks around the target, x outer, z inner (from `-1,-1` to `1,1`), each on its own region, and writes the target chunk.
- `counts`: as `single`, and before the chunks it writes one line for each placed feature: `feature STEP INDEX ID POSITIONS SETS PLACED`, and `structure STEP INDEX ID STARTS SETS` for each structure with pieces. `POSITIONS` is the number of positions that reach the feature after the placement modifiers. `SETS` is the number of `setBlock` calls in the write area.
- `survey`: only the `feature` and `structure` lines with at least one position. Use it to find chunks that have a feature.
- `terrain`: no decoration; writes the 3 × 3 terrain chunks.
- `trig`: no world; writes `Math.sin`, `Math.cos` and `Math.pow` values (raw bits) to `feature-trig.txt`.

### Output format

After the `meta MODE DIMENSION SEED MIN_Y HEIGHT structures|nostructures` line, each target starts with `target CX CZ`. Each chunk has these records:

- `blocks CX CZ TOKENS...`: as in `ChunkOracle`.
- `heightmap CX CZ TYPE TOKENS...`: the first available y of each column (z outer, x inner), for each primed heightmap.
- `post CX CZ N X,Y,Z ...`: the post-processing positions, section by section, in list order (with the duplicates that vanilla keeps).
- `ticks CX CZ N X,Y,Z,BLOCK,PRIORITY ...` and `fluidticks CX CZ N X,Y,Z,FLUID,PRIORITY ...`: the scheduled ticks in schedule order.
- `blockentities CX CZ N X,Y,Z ...`: the block entity positions, sorted by y, z, x.
## Feature steps oracle

`FeatureStepsOracle.java` runs the vanilla `FEATURES` step (the `Decorator` of `FeatureOracle.java`, with structures) on chunks in an order that you give, in one shared world, as the chunk system does. After each step it writes every chunk of an area that has its terrain.

```sh
x570-run bash -c 'export PATH=$(dirname $(mise which java)):$PATH; ORACLE_MAIN=FeatureStepsOracle tools/oracles/worldgen/run.sh DIMENSION SEED X0 Z0 X1 Z1 CX CZ [CX CZ ...] [name=TAG]'
```

- `X0 Z0 X1 Z1`: the area of chunks to write, corners included.
- `CX CZ ...`: the chunks to decorate, in order.

The output file is `feature-steps-DIMENSION-SEED[-TAG].txt`. The first line is `meta steps DIMENSION SEED MIN_Y HEIGHT structures nbt`. Each step starts with `step N CX CZ`, then the chunk records of the area, in the format of the feature oracle. The tests (`pkg/worldgen/feature_order_tests.blood`) use:

- `name=xmajor`: area `4 -4 8 0`, steps `5 -3 5 -2 5 -1 6 -3 6 -2 6 -1 7 -3 7 -2 7 -1`.
- `name=jfr`: area `4 -4 8 0`, steps `7 -2 5 -3 5 -2 5 -1 6 -3 6 -2 6 -1 7 -3 7 -1`.

## Proto chunk sample

`proto_sample.py` gives the saved proto chunks of a new vanilla world (seed 12345). Run `capture` on the x570 only.

```sh
python3 tools/oracles/worldgen/proto_sample.py capture 12345 ~/.cache/coagulate/worldgen-vectors/proto-sample-12345 [--jfr]
python3 tools/oracles/worldgen/proto_sample.py text ~/.cache/coagulate/worldgen-vectors/proto-sample-12345/region 12345 ~/.cache/coagulate/worldgen-vectors/proto-sample-12345.txt
```

- `capture` starts a private server as `locate_oracle.py` does, waits for `Done`, runs `save-all flush`, stops the server and copies the overworld region files to `OUT_DIR/region`. With `--jfr`, the server runs with `--jfrProfile`, and `OUT_DIR/steps.txt` gets one line for each `minecraft.ChunkGeneration` event, in start order: `START_NS DURATION_NS CX CZ STATUS THREAD`.
- `text` writes `meta proto-sample SEED -64 384`, then a `status CX CZ STATUS` line for each saved chunk. For each proto chunk that has heightmaps or `PostProcessing`, it also writes `chunk CX CZ STATUS SECTIONS`, `heightmap TYPE LONGS...` in saved order, and `post SECTION OFFSETS...` for each section that has offsets.

The kept captures in `~/.cache/coagulate/worldgen-vectors/` are:

- `proto-sample-12345/`: a plain start; the region files are directly in the folder. Two more plain starts gave the same chunks.
- `spawn-order-12345/`: a start with `--jfr` (`region/`, `steps.txt`). Its saved chunks differ from the plain starts in 17 chunks, because the first `FEATURES` step depends on thread timing (see `pkg/worldgen/README.md`, Decisions).

`test_proto_sample.py` has the unit tests.
## Spawn chunk oracle

`SpawnChunkOracle.java` gives the ground truth for the `SPAWN` chunk status (`NoiseBasedChunkGenerator.spawnOriginalMobs`, `NaturalSpawner.spawnMobsForChunkGeneration`). It uses the feature oracle to make the 3 × 3 chunks around each target to `FEATURES` (without structures: some structure blocks need registries that the oracle does not bind). Then it lights them as the chunk map does before `SPAWN`: `initializeLight` for the 3 × 3 chunks in one batch, then `lightChunk` for the target. Then it runs the vanilla spawn step on the target.

### Use

```sh
ORACLE_MAIN=SpawnChunkOracle tools/oracles/worldgen/run.sh chunks DIMENSION SEED CX CZ [CX CZ ...] [sparse]
ORACLE_MAIN=SpawnChunkOracle tools/oracles/worldgen/run.sh blocks
ORACLE_MAIN=SpawnChunkOracle tools/oracles/worldgen/run.sh find DIMENSION SEED RADIUS STEP PER_BIOME
```

- `chunks` writes `spawn-chunks-DIMENSION-SEED.txt`. With `sparse`, a target where the step tried no place is written only for one target in ten.
- `blocks` writes `spawn-blocks.txt`: the block predicates of the step for every block state.
- `find` writes `spawn-find-DIMENSION-SEED.txt`: for each biome, chunks whose top corner block is in the biome. Use it to choose targets for `chunks`.

### Output format

Mode `chunks`: the first line is `meta spawn DIMENSION SEED MIN_Y HEIGHT`. Then for each target:

- `target CX CZ`
- `area X0 Z0 TOKENS...`: the blocks of the 18 × 18 columns from `X0, Z0` (the target and the ring of blocks around it), after `FEATURES`. The order is Y (from `MIN_Y`, outermost), then Z, then X. Run-length tokens as in the chunk oracle.
- `heightmap CX CZ TYPE TOKENS...`: the heightmaps of the target, first free y of each column (Z outer, X inner).
- `light X Y Z VALUE`: each raw brightness (no sky darkening) that the step read, once, in the order of the first read.
- `spawn TYPE X Y Z YAW`: each mob that the step added, in order. X, Y and Z are the raw bits of the doubles, YAW the raw bits of the float.
- `passenger TYPE X Y Z YAW`: a passenger that `finalizeSpawn` added (for example the strider on a strider).

Mode `blocks`: one line `state ID BITS BLOCK` per block state. Bit 0 is `isPathfindable(LAND)`. Then, for each probe type (pig, ocelot, polar bear, strider, fox), one bit for `isValidSpawn` and one bit for `NaturalSpawner.isValidEmptySpawnBlock`.

## Biome weather oracle

`BiomeWeatherOracle.java` writes `biome-weather.txt`: `Biome.coldEnoughToSnow` and `Biome.getPrecipitationAt` for every biome of the vanilla data pack at fixed positions (low and high y, the sea level + 17 boundary, negative and far coordinates, many columns for the frozen temperature modifier) and the sea levels 63 and 32. One line per value: `weather BIOME X Y Z SEA_LEVEL COLD PRECIPITATION` (COLD 0 or 1; PRECIPITATION 0 none, 1 rain, 2 snow). `Biome.getTemperature` caches by position only, one cache per thread, so each sea level runs on its own thread.

```sh
ORACLE_MAIN=BiomeWeatherOracle tools/oracles/worldgen/run.sh
```

## Locate oracle

`locate_oracle.py SEED OUTPUT QUERY...` starts a private vanilla server (the official jar from `~/.cache/coagulate/jars/26.4.1/server.jar`, `-Xmx1G`, default `server.properties` with the seed and `online-mode=false`) in a new temporary folder under `~/.cache/coagulate/scratch/worldgen-locate/` (unique per run), runs `execute in minecraft:overworld positioned X Y Z run locate KIND TARGET` for each query (`"biome|structure X Y Z TARGET"`, TARGET an id or `#tag`), stops and reaps the server (it kills it when it does not stop), then deletes the temporary folder. SEED must be a signed 64-bit integer and queries are validated before any file or process work. Run it on the x570 only. Tests: `python3 -m unittest discover -s tools/oracles/worldgen` from the repository root (mocked process and folder; no server runs). Output (`locate-SEED.txt`): `meta locate SEED`, then one line per query: `KIND X Y Z TARGET found FOUND_ID FX FY FZ` or `KIND X Y Z TARGET none` (FY is `~` for structures, as the command prints it).


The tests (`pkg/worldgen/locate_tests.blood`) expect `locate-12345.txt` and `locate-42.txt` with exactly the 20 queries of `LOCATE_QUERIES` in that file, each answered once; pass that list as the QUERY arguments.

## Saved-chunk locate oracle

`locate_saved_oracle.py SEED CX CZ OUTPUT EVIDENCE QUERY...` gives vanilla's `/locate structure` answer when a saved chunk has no structure starts. It starts a private server as `locate_oracle.py` does, loads chunk CX CZ to FULL (`forceload add`, then `forceload remove`, `save-all flush`, stop), empties `structures.starts` of that chunk in its region file with `region_nbt.py` (`References` and `status` stay), starts the server again and runs the queries. Run it on the x570 only. Outputs, kept in `~/.cache/coagulate/worldgen-vectors/`:

- `locate-saved-SEED.txt`: `meta locate-saved SEED CX CZ STATUS`, then the answers in the locate capture form.
- `locate-saved-SEED-evidence.txt`: the chunk status and `structures` compound read back from the region file after the edit, the removed start ids, and the raw `/locate` reply lines of the server log.

```sh
python3 tools/oracles/worldgen/locate_saved_oracle.py 12345 10 55 locate-saved-12345.txt locate-saved-12345-evidence.txt 'structure 0 64 0 #minecraft:village' 'structure 0 64 0 minecraft:village_plains'
```

`region_nbt.py` reads and writes NBT (all tag types, Java modified UTF-8) and region file chunks; `test_region_nbt.py` has its unit tests (`python3 -m unittest test_region_nbt` in this folder).

## HotSpot libm stubs (stub_gen.py)

`stub_gen.py` translates the HotSpot x86-64 `dsin`, `dcos` and `dpow` stubs (Intel LIBM, GPL-2.0-only, as Coagulate) into Blood, block by block, on the machine model of `pkg/worldgen/mth_stub.blood`. Its inputs are pinned to OpenJDK commit 6c48f4ed707bf0b15f9b6098de30db8aae6fa40f (tag jdk-25+36). It downloads each source from `https://raw.githubusercontent.com/openjdk/jdk/6c48f4ed707bf0b15f9b6098de30db8aae6fa40f/src/hotspot/cpu/x86/<file>` into `~/.cache/coagulate/openjdk/6c48f4ed707bf0b15f9b6098de30db8aae6fa40f/` and checks its SHA-256 before it keeps or uses it; any other content stops the generator:

| File (src/hotspot/cpu/x86/) | SHA-256 |
|---|---|
| `stubGenerator_x86_64_sin.cpp` | 4bae3349eb354d8b3c756cd49b241e6a27c6e314ccea1df2f9252c5f5c06c5bf |
| `stubGenerator_x86_64_cos.cpp` | 2fc27bea204d43110f4287272a3b119a5350ad8c714a6e33711991f1626aa12e |
| `stubGenerator_x86_64_pow.cpp` | 500a674f0ddc1e51230e206ac39a7872977b662c4a920edef1bdc07e31ae2388 |
| `stubGenerator_x86_64_constants.cpp` | df72447825c1764105bca086cf941d222d6aca1526b788ef70b1b168665c7ce8 |

The server's JVM (Temurin 25.0.5.1) has the same sin, cos and constants files; its pow file differs only in one copyright line ("Tencent" instead of "THL A29 Limited, a Tencent company").

Output (`pkg/worldgen/`): `mth_stub_sin_N.blood`, `mth_stub_cos_N.blood`, `mth_stub_pow_N.blood` (each stub split into files under 800 lines) and `mth_stub_data.blood` (the constant tables). Each file starts with a `//` comment that names the commit, the source paths and their SHA-256, and then the exact upstream header (copyright and GPL-2.0 notice) of each source it comes from. Regenerate:

```sh
python3 tools/oracles/worldgen/stub_gen.py pkg/worldgen                      # downloads and verifies
python3 tools/oracles/worldgen/stub_gen.py pkg/worldgen --source DIR         # sources already in DIR (still verified)
```

`test_stub_gen.py` has the unit tests (checksums refused, sources verified before they are kept, provenance header).

`pkg/worldgen/mth_log.blood` is a hand port of `dlog` from OpenJDK commit 2a8e3b8e66651cc6ba2f9c53aae32dde41e72a21 (no release tag recorded; the latest change of the file on master when it was fetched on 2026-12-26), `src/hotspot/cpu/x86/stubGenerator_x86_64_log.cpp`, SHA-256 5df7b1b37127fa5ddd4bd01c7da843106e4997fdbd987c84db95cf43d9b6cec7. Its header keeps the upstream notice.

The `rcpps` tables (`mth_stub_rcp_amd.blood`, `mth_stub_rcp_intel.blood`, `RCP_STEPS` in `mth_log.blood`) are Coagulate measurements from `rcpps_table.c` and `rcpps_steps.c`, not OpenJDK code.

## Machine

Run the oracles on the x570, not on the main machine: `x570-run tools/oracles/worldgen/run.sh ...`. In a `bash -c` command, put Java on the `PATH` first: `export PATH=$(dirname $(mise which java)):$PATH`.

## Other programs

- `HashOrderOracle.java`: the iteration order of `java.util.HashSet` for block positions (the tree position sets). It needs no server classes: `java tools/oracles/worldgen/HashOrderOracle.java ~/.cache/coagulate/worldgen-vectors/hash-order.txt`.
- `rcpps_steps.c`: prints the float mantissas where the rounded 7-bit `rcpps` reciprocal changes. `mth_log.blood` keeps these steps. Compile and run it on the CPU that you measure: `gcc -O1 -o rcpps rcpps_steps.c && ./rcpps`.
