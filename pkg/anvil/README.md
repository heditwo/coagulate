# anvil

The `anvil` package reads and writes Minecraft Java Edition world storage for data version 5141 (Minecraft 26.4.1): region files, chunk NBT, gzip NBT files and `level.dat`. The public codecs use bytes and need no file system. The server handles file IO in `server/persist/`.

## Contents

| File | Contents |
|---|---|
| `region.blood` | `Region`: region file image, header checks, reads, writes with sector allocation, external `.mcc` chunks |
| `compress.blood` | `Compression` (1 gzip, 2 zlib, 3 none, 4 LZ4, 127 custom), `compress`, gzip NBT files |
| `lz4.blood` | LZ4 block codec, the vanilla "LZ4Block" stream, XXH32 |
| `palette.blood` | `Paletted<T>` containers, bit packing |
| `chunk.blood` | `Chunk`, `Section`, `BlockState`, `Heightmap`, light helpers |
| `level.blood` | `LevelData`, `read_level_dat`, `write_level_dat` |
| `model.blood` | `ModelError` and field helpers |

## World layout (26.1 and later)

```text
<world>/level.dat
<world>/dimensions/minecraft/overworld/region/r.X.Z.mca     chunks
<world>/dimensions/minecraft/overworld/entities/r.X.Z.mca   entities
<world>/dimensions/minecraft/overworld/poi/r.X.Z.mca        points of interest
```

`region_of(cx, cz)` gives the region of a chunk (floor division by 32). `region_file_name(rx, rz)` gives `r.X.Z.mca`. `chunk_index(cx, cz)` gives the header index `(cx & 31) + (cz & 31) * 32`. `external_file_name(cx, cz)` gives `c.X.Z.mcc`.

## Region files

```blood
let r = anvil.Region.parse(std.sys.Fs.read(path)?)?
let root = r.read(anvil.chunk_index(cx, cz), anvil.ReadOptions {})?   // Option<nbt.Compound>
let w = r.write(anvil.chunk_index(cx, cz), new_root, .Zlib, now_seconds)?
std.sys.Fs.write(path, r.bytes())?
```

- `Region.parse` accepts an empty file (an empty region). It fills a short header with zeros up to 8 KiB. It pads a file whose length is not a whole number of 4 KiB sectors.
- Bad header entries do not stop the parse. The `SlotFault` values are: `OffsetInHeader`, `ZeroSectors`, `PastEnd` (starts after the end of the file), `RunsPastEnd` (starts exactly at the end), `ZeroLength`, `LengthPastSectors` (the record is longer than the bytes of its sectors that the file has), `BadCompression`. As in vanilla, an entry that overlaps another one, or whose sectors go past the end of the file while its record fits, reads normally, and an external stub is not checked against its length. A read of a bad entry fails with `ChunkFault.BadSlot`, and `Region.chunks()` does not list it. The next write to that chunk replaces it.
- Sector reservation follows vanilla RegionFile: every entry that starts after the header and in the file keeps its sectors reserved whatever its record holds (also overlapping entries and sectors past the end), so a write to another chunk never reuses or zeroes them. Entries with `OffsetInHeader`, `ZeroSectors` or `PastEnd` reserve nothing; vanilla clears them when it opens the file, so the next write or remove sets their location to 0 and lists those header bytes in `Write.changed`. A write or remove frees the old sectors of that chunk (also of a bad entry) only where no other header entry covers them. Vanilla's RegionFile frees the whole old location even when an overlapping entry still uses it, so a later write could overwrite the other chunk; Coagulate keeps those sectors (data safety over this vanilla behaviour).
- `Region.write` allocates as vanilla does: the first free run of sectors that is large enough, after sector 1. The old sectors become free after the write. The file grows when no free run is large enough. `Write.changed` lists the changed byte ranges; you can write only these ranges, or the full image.
- A record that needs 256 sectors or more (1 MiB) goes to an external file. The region gets a 1-sector stub with compression id + 128, and `Write.external` holds the bytes for `c.X.Z.mcc`. When a chunk stops being external, `Write.remove_external` is true. A read of an external chunk fails with `ChunkFault.External`: read the `.mcc` file and call `decode_external`.
- `Region.remove` frees a chunk.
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
- `BlockLight` and `SkyLight` are 2048 bytes, two blocks per byte, low nibble first (`nibble`). Sections can omit them.
- Heightmaps are long arrays with 9 bits per column for 384-block worlds (`heightmap_bits(384)`), measured from the bottom of the world.
- The overworld has 24 sections from `yPos` -4. Chunks at the edge of the generated area have other statuses (`minecraft:structure_starts`, `minecraft:noise_biomes`, ...). The model keeps them unchanged.

Editing: `Chunk.new(x, z, -4, 24, "minecraft:plains")`, `chunk.block(x, y, z)` and `chunk.set_block(x, y, z, BlockState.new("minecraft:oak_log").with("axis", "y"))`. `x` and `z` are local (0 to 15), `y` is the world y. `Paletted.set` adds new states at the end of the palette.

The model checks untrusted data and fails with `ModelError { field, fault }`. The field is a path such as `sections[3].block_states.`. Faults: `Missing`, `WrongType`, `BadPalette` (empty palette, more than 4096 entries, missing or wrong-length `data`, index past the palette), `BadLength` (light arrays).

## Level and saved data files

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

The test `export: rewrite java-ref through anvil` runs only with `COAGULATE_ANVIL_EXPORT=1`. It rewrites a copy of `java-ref` in `~/.cache/coagulate/worlds/anvil-out/` with zlib and LZ4. It keeps entity and POI records as NBT, sets `LevelName` to `coagulate-anvil` and puts a diamond block at (8, -59, 8). The vanilla server loaded this world with no errors on 2026-12-26: `execute if block` found the diamond block, the chest with its items and the waterlogged stairs, and the pig and item entities were present.

To make the worlds again, run only `java-ref` in a separate compose project (`docker compose -p coagulate-anvil up -d --wait java-ref` in `harness/`), send the commands with `rcon-cli`, run `save-all flush`, stop the container and `docker cp` its `/data/world` to a new folder. Never delete or overwrite `java-ref/persistence/`: the harness docs point to it.

Cross-check with the harness reader: `harness/diff/worlddiff.py` `compare_worlds` between `java-ref` and an `anvil-out` made with `COAGULATE_ANVIL_EXPORT=1 COAGULATE_ANVIL_EXPORT_ZLIB=1` reports only the diamond block that the export adds (and `LevelName`). The harness reader also reads LZ4: the default export (half of the chunks with LZ4) gives the same result.

## Known gaps

- No real external `.mcc` chunk from vanilla was tested; the `.mcc` path has unit tests only.
- Old chunk formats (before 1.18) and old world layouts (before 26.1) are not supported. There is no data fixer.
- The model does not know default block state properties: a state with no properties means "the default state of this block". The server needs the block registry to resolve it.
- `level.dat` spawn: `Spawn.from_tag` decodes the `spawn` compound as LevelData.RespawnData.CODEC (dimension identifier, `pos` of exactly three numbers, yaw in [-180, 180], pitch in [-90, 90], all required). Anything that does not decode gives `Spawn.default()` (RespawnData.DEFAULT: overworld 0 0 0, yaw 0, pitch 0), and the load goes on. Other keys in `spawn` are not kept, as vanilla writes only these four.
