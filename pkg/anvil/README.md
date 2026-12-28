# anvil

The `anvil` package reads and writes Minecraft Java Edition world storage for data version 5141 (Minecraft 26.4.1): region files, chunk NBT, entity and POI chunks, and `level.dat`. It is pure code (`caps: []`). It does no file IO: you give it the bytes of a file, and it gives you bytes to write.

## Contents

| File | Contents |
|---|---|
| `region.blood` | `Region`: region file image, header checks, reads, writes with sector allocation, external `.mcc` chunks |
| `compress.blood` | `Compression` (1 gzip, 2 zlib, 3 none, 4 LZ4, 127 custom), `compress`, `decompress`, gzip NBT files |
| `lz4.blood` | LZ4 block codec, the vanilla "LZ4Block" stream, XXH32 |
| `palette.blood` | `Paletted<T>` containers, bit packing |
| `chunk.blood` | `Chunk`, `Section`, `BlockState`, `Heightmap`, light helpers |
| `entities.blood` | `EntityChunk`, `PoiChunk` |
| `level.blood` | `LevelData`, `read_level_dat`, `write_level_dat` |
| `model.blood` | `ModelError` and field helpers |
| `saved.blood` | Saved data files: `SavedData`, `WorldGenSettings` (flat presets), `Weather`, world clocks, forced chunks |
| `world.blood` | `World`: a world folder with file IO through `std.sys.Fs` (the caller provides it) |

## World layout (26.1 and later)

```text
<world>/level.dat
<world>/dimensions/minecraft/overworld/region/r.X.Z.mca     chunks
<world>/dimensions/minecraft/overworld/entities/r.X.Z.mca   entities
<world>/dimensions/minecraft/overworld/poi/r.X.Z.mca        points of interest
```

`region_of(cx, cz)` gives the region of a chunk (floor division by 32). `region_file_name(rx, rz)` gives `r.X.Z.mca`. `chunk_index(cx, cz)` gives the header index `(cx & 31) + (cz & 31) * 32`. `external_file_name(cx, cz)` gives `c.X.Z.mcc`.

## World folders

`World` is the only part that does file IO. Its functions have `needs { std.sys.Fs }`, so the package keeps `caps: []` and the caller provides the file system.

```blood
let w = anvil.World.create(dir, anvil.LevelData.new("world", 0, -59, 0),
    anvil.WorldGenSettings.flat(seed, layers, "minecraft:plains", false))?   // or World.open(dir)
let chunk = w.read_chunk(cx, cz)?          // Option<Chunk>; read_root(.Region, cx, cz) gives the NBT
w.write_chunk(chunk, now_seconds)?          // in memory until flush
w.set_forced_chunks([(0, 0)])?
w.flush()?                                  // writes the changed region files (atomic replace)
```

- `World.create` writes `level.dat`, `data/minecraft/world_gen_settings.dat`, `session.lock` and the overworld folders. Vanilla fills the other saved data files (game rules, weather, clocks) with defaults when they are absent.
- `read_level` / `write_level`: `write_level` writes `level.dat_new`, moves `level.dat` to `level.dat_old`, then moves `level.dat_new` to `level.dat`, as vanilla does.
- `read_saved(name)` / `write_saved(name, data)` for `data/minecraft/<name>.dat` (`game_rules`, `weather`, `world_clocks`, `world_gen_settings`, ...). `read_dimension_saved` / `write_dimension_saved` for `<dimension>/data/minecraft/<name>.dat` (`chunk_tickets`, `world_border`, ...).
- `forced_chunks` / `set_forced_chunks` read and write the `minecraft:forced` tickets (level 31) of `chunk_tickets.dat`. Other tickets stay.
- `read_root` / `write_root` / `remove_root` work on any `Folder` (`Region`, `Entities`, `Poi`). External `.mcc` chunks are read and written automatically.
- `World.with_dimension("minecraft:the_nether")` gives the same folder for another dimension.
- `flush` writes each changed region file whole, through `Fs.write_atomic`. `release_clean` drops clean regions from memory.
- No file lock: `session.lock` gets the vanilla content (U+2603), but the process does not lock it.

26.4.1 keeps these values outside `level.dat`:

| Value | File | Model |
|---|---|---|
| Seed, generator, flat layers and biome | `data/minecraft/world_gen_settings.dat` | `WorldGenSettings`, `flat`, `flat_layers` |
| Game rules (`minecraft:random_tick_speed`, ...) | `data/minecraft/game_rules.dat` | `SavedData.data` (a compound of rule values) |
| Weather (`raining`, `rain_time`, `thundering`, `thunder_time`, `clear_weather_time`) | `data/minecraft/weather.dat` | `Weather` |
| Day time (`minecraft:overworld` clock `total_ticks`) | `data/minecraft/world_clocks.dat` | `clock_ticks`, `set_clock_ticks` |
| Forced chunks | `dimensions/minecraft/overworld/data/minecraft/chunk_tickets.dat` | `forced_chunks`, `with_forced_chunks` |

`level.dat` keeps `Time` (game time) and `spawn`.

## Region files

```blood
let r = anvil.Region.parse(std.sys.Fs.read(path)?)?
let root = r.read(anvil.chunk_index(cx, cz), anvil.ReadOptions {})?   // Option<nbt.Compound>
let w = r.write(anvil.chunk_index(cx, cz), new_root, .Zlib, now_seconds)?
std.sys.Fs.write(path, r.into_bytes())?
```

- `Region.parse` accepts an empty file (an empty region). It refuses a file shorter than the 8 KiB header. It pads a file whose length is not a whole number of 4 KiB sectors.
- Bad header entries do not stop the parse. `Region.faults()` lists them with a `SlotFault`: `OffsetInHeader`, `ZeroSectors`, `PastEnd` (starts after the end of the file), `RunsPastEnd`, `Overlap` (sectors of a chunk with a lower index), `ZeroLength`, `LengthPastSectors`, `BadCompression`. A read of a bad entry fails with `ChunkFault.BadSlot`, and `Region.chunks()` does not list it. The next write to that chunk replaces it.
- Sector reservation follows vanilla RegionFile: every entry that starts after the header and in the file keeps its sectors reserved whatever its record holds (also overlapping entries and sectors past the end), so a write to another chunk never reuses or zeroes them. Entries with `OffsetInHeader`, `ZeroSectors` or `PastEnd` reserve nothing; vanilla clears them when it opens the file, so the next write or remove sets their location to 0 and lists those header bytes in `Write.changed`. A write or remove frees the old sectors of that chunk (also of a bad entry) only where no other header entry covers them. Vanilla's RegionFile frees the whole old location even when an overlapping entry still uses it, so a later write could overwrite the other chunk; Coagulate keeps those sectors (data safety over this vanilla behaviour).
- `Region.write` allocates as vanilla does: the first free run of sectors that is large enough, after sector 1. The old sectors become free after the write. The file grows when no free run is large enough. `Write.changed` lists the changed byte ranges; you can write only these ranges, or the full image.
- A record that needs 256 sectors or more (1 MiB) goes to an external file. The region gets a 1-sector stub with compression id + 128, and `Write.external` holds the bytes for `c.X.Z.mcc`. When a chunk stops being external, `Write.remove_external` is true. A read of an external chunk fails with `ChunkFault.External`: read the `.mcc` file and call `decode_external`.
- `Region.remove` frees a chunk. `Region.compact` gives a new image with no free sectors.
- `ReadOptions` limits a decompressed chunk to 64 MiB and decodes NBT with depth 512 and no quota.

## Compression

All five ids are known. Gzip and zlib use `std.compress`. LZ4 (id 4, `region-file-compression=lz4`) is in this package: vanilla uses the lz4-java `LZ4BlockOutputStream` stream, not the LZ4 frame format. Each block has the magic `LZ4Block`, a token, the compressed length, the original length and an XXH32 checksum (seed `0x9747B28C`, low 28 bits). The writer uses 64 KiB blocks, as vanilla does. Custom compression (127) is refused with `CompressFault.Unsupported`, as vanilla has no custom algorithms.

## Chunk model

`Chunk.from_nbt(root)` reads `DataVersion`, `xPos`, `zPos`, `yPos`, `status`, `LastUpdate`, `InhabitedTime`, `isLightOn`, `sections`, `Heightmaps` and `block_entities`. Other root fields (`structures`, `block_ticks`, `fluid_ticks`, `PostProcessing`, proto-chunk fields, ...) stay in `Chunk.rest`. `Chunk.to_nbt()` writes them back. Sections keep unknown fields in `Section.rest`.

Facts from the vanilla 26.4.1 files (checked by the golden tests):

- Block state palettes use the 26.3 format. If no state in the palette has properties, the palette is a list of strings. Otherwise it is a list of compounds: `{"": "minecraft:stone"}` for a state with no properties, and `{id: "...", properties: {...}}` for a state with properties. Vanilla does not write the properties of a default state. The reader also accepts the old `{Name, Properties}` form.
- Biomes are per block since 26.4: 4096 entries, like block states. Biome palettes are lists of strings.
- Bits per entry: block states `max(4, ceil(log2(palette size)))`, biomes `ceil(log2(palette size))`. A palette with one entry has no `data`. Values are LSB first and do not cross long boundaries.
- Index of a block in a section: `y * 256 + z * 16 + x` (`section_index`).
- `BlockLight` and `SkyLight` are 2048 bytes, two blocks per byte, low nibble first (`nibble`, `set_nibble`). Sections can omit them.
- Heightmaps are long arrays with 9 bits per column for 384-block worlds (`heightmap_bits(384)`), measured from the bottom of the world.
- The overworld has 24 sections from `yPos` -4. Chunks at the edge of the generated area have other statuses (`minecraft:structure_starts`, `minecraft:noise_biomes`, ...). The model keeps them unchanged.

Editing: `Chunk.new(x, z, -4, 24, "minecraft:plains")`, `chunk.block(x, y, z)` and `chunk.set_block(x, y, z, BlockState.new("minecraft:oak_log").with("axis", "y"))`. `x` and `z` are local (0 to 15), `y` is the world y. `Paletted.set` adds new states at the end of the palette. `Paletted.compacted` removes unused states.

The model checks untrusted data and fails with `ModelError { field, fault }`. The field is a path such as `sections[3].block_states.`. Faults: `Missing`, `WrongType`, `BadPalette` (empty palette, more than 4096 entries, missing or wrong-length `data`, index past the palette), `BadLength` (light arrays, int arrays).

## Entities, POI and level.dat

- `EntityChunk { data_version, x, z, entities, rest }` from `{DataVersion, Position: [I; x, z], Entities: [...]}`.
- `PoiChunk { data_version, sections }` from `{DataVersion, Sections: {"<y>": {Valid, Records: [{pos, type, free_tickets}]}}}`.
- `read_level_dat(bytes)` and `write_level_dat(level)`: gzip, empty root name, one `Data` compound. Typed fields: `DataVersion`, `LevelName`, `GameType`, `Time`, `LastPlayed`, `allowCommands`, `initialized`, `spawn {dimension, pos, yaw, pitch}`, `difficulty_settings {difficulty, hardcore, locked}`. Other fields stay in `rest`. `LevelData.new(name, x, y, z)` makes the fields that 26.4.1 writes for a new world.
- `read_gzip_nbt` and `write_gzip_nbt` read and write other gzip NBT files, for example `data/minecraft/*.dat`.

## Tests

```sh
blood test pkg/anvil
blood test pkg/anvil/property_tests.blood --seeds 0:1500
```

The golden tests read worlds that the vanilla 26.4.1 server saved in the lab. These worlds are in `~/.cache/coagulate/worlds/` and never in Git. Without them, the golden tests pass and check nothing.

- `java-ref`: the lab flat world (`harness/server.env`), with 36 force-loaded chunks around (0, 0) and test blocks: chest, sign, bell, bed, torch, stone bricks up to y -40, glass at y 100, waterlogged stairs and water at (-20, -59, -20), desert biome in x and z 16 to 31, jungle in a 2 x 2 x 2 box at (17, -60, 17), an armor stand, a pig and an item entity.
- `java-ref/persistence`: the harness world (diamond block, chest, east-facing oak stairs, snowy grass). Its last chunk records are not padded to a whole sector, and `Region.parse` pads them.
- `java-ref-lz4`: the same world saved again with `region-file-compression=lz4`, after an oak plank layer at y -58 and two hollow glass boxes in chunk (2, 2) (a chunk larger than one 64 KiB LZ4 block).

The test `export: rewrite java-ref through anvil` runs only with `COAGULATE_ANVIL_EXPORT=1`. It rewrites a copy of `java-ref` in `~/.cache/coagulate/worlds/anvil-out/` through the typed models (region chunks with zlib and LZ4, entities, POI, `level.dat` with the name `coagulate-anvil`) and puts a diamond block at (8, -59, 8). The vanilla server loaded this world with no errors on 2026-12-26: `execute if block` found the diamond block, the chest with its items and the waterlogged stairs, and the pig and item entities were present.

The test `export: create a new world` (same variable) makes `~/.cache/coagulate/worlds/anvil-new/` with `World.create` and one chunk. The vanilla server loaded it on 2026-12-26: our blocks were present, it generated new flat chunks from our `world_gen_settings.dat` (seed 123456789), and it kept the forced chunk.

To make the worlds again, run only `java-ref` in a separate compose project (`docker compose -p coagulate-anvil up -d --wait java-ref` in `harness/`), send the commands with `rcon-cli`, run `save-all flush`, stop the container and `docker cp` its `/data/world` to a new folder. Never delete or overwrite `java-ref/persistence/`: the harness docs point to it.

Cross-check with the harness reader: `harness/diff/worlddiff.py` `compare_worlds` between `java-ref` and an `anvil-out` made with `COAGULATE_ANVIL_EXPORT=1 COAGULATE_ANVIL_EXPORT_ZLIB=1` reports only the diamond block that the export adds (and `LevelName`). The harness reader also reads LZ4: the default export (half of the chunks with LZ4) gives the same result.

## Known gaps

- No real external `.mcc` chunk from vanilla was tested; the `.mcc` path has unit tests only.
- Old chunk formats (before 1.18) and old world layouts (before 26.1) are not supported. There is no data fixer.
- The model does not know default block state properties: a state with no properties means "the default state of this block". The server needs the block registry to resolve it.
- `level.dat` spawn: `Spawn.from_tag` decodes the `spawn` compound as LevelData.RespawnData.CODEC (dimension identifier, `pos` of exactly three numbers, yaw in [-180, 180], pitch in [-90, 90], all required). Anything that does not decode gives `Spawn.default()` (RespawnData.DEFAULT: overworld 0 0 0, yaw 0, pitch 0), and the load goes on. Other keys in `spawn` are not kept, as vanilla writes only these four.
