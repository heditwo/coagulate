# 12 — World storage: NBT, Anvil, chunks, and DataFixerUpper

Research date: 2026-12-26. Target of interest: Java Edition world saves as written by the latest release at this date (26.4.1, data version 5141, protocol 779) and nearby versions (26.1–26.3, 1.18–1.21.x).

Source labels used below:

- **Primary / official**: Mojang version manifest and library metadata, Mojang DataFixerUpper repository.
- **Wiki-documented**: Minecraft Wiki pages and wiki.vg merge pages (community-maintained, widely used as the de-facto format specification).
- **Source-derived**: the decompiled Minecraft 26.3 source browser at mc-packet-reference.netlify.app (unofficial mirror; names match Mojang mappings). Treat as strong evidence, not as an official specification.
- **Unverified / second-hand**: community issue reports (for example the horizon-rust 26.4 datafix issue). Explicitly marked where used.

## Summary

- Java world storage is three layers: **NBT** (typed binary tree, big-endian, modified UTF-8 strings), **Anvil region files** (4096-byte-sector containers, 32×32 chunks each), and the **chunk / entity / POI / level NBT schemas** carried inside them. SNBT is only a text representation used by commands and tools, not a storage format.
- The 1.18 chunk schema (`xPos`, `yPos`, `zPos`, `Status`, `sections[]`, `Heightmaps`, `block_entities`, `entities`, `block_ticks`, `fluid_ticks`, `structures`, `PostProcessing`, `isLightOn`) is still the skeleton in 26.3, but three recent changes matter for a new implementation: **26.1 restructured the world directory** (`dimensions/<ns>/<path>/{region,entities,poi}` and new level.dat fields), **26.3 renamed block palette fields** to `id`/`properties` (and allows string palette entries), and **26.4 stores biomes per block (16³)**, renames `Status` to `status`, and replaces `below_zero_retrogen` with `retrogen` (wiki history plus community decompilation report; the 26.4 details are not yet in the 1.18-era wiki schema text).
- Region files use zlib by default (compression id 2); 3 = uncompressed, 4 = LZ4 (24w04a+), 1 = gzip, 127 = custom, and bit 0x80 marks an oversized chunk stored in `c.X.Z.mcc`. The Minecraft 26.4.1 version manifest lists **DataFixerUpper 11.0.22** as a library.
- **DataFixerUpper (DFU)** is an MIT-licensed Mojang library with two halves: `com.mojang.serialization` (Codec/DynamicOps/DataResult) and `com.mojang.datafixers` (typed versioned rewrites). Minecraft keeps the actual fix rules in its own (closed) code: around **260 fix classes** in the 1.21.11 mapping list. Every persisted root carries a `DataVersion`; vanilla loads old data through `DataFixer.update(type, dynamic, from, to)` and saves back as current. There is no public official test corpus for the fixes.
- **Test corpora are plentiful for NBT and Anvil reading** (hematite_nbt, fastnbt/fastanvil, Querz/NBT, twoolie/NBT, simdnbt, PrismarineJS, fidian/mca-json) and include real region files from 1.7.10 through 26.3, LZ4-compressed regions, deliberately malformed region headers, bigtest/hello_world NBT, a NaN double, modified-UTF-8/hypixel NBT, and per-version chunk dumps. **No public 26.4 region fixture was found**; the newest checked-in region fixture is 26.3 (data version 5023).
- For Coagulate, the low-risk path is a small, strict, version-explicit stack: NBT reader/writer with vanilla-equivalent limits, separate unnamed-root network NBT writer/reader, SNBT only at the command layer, a region layer that supports zlib + uncompressed + LZ4 + external `.mcc`, a schema layer pinned to one target `DataVersion`, and a narrow migration pass only for the older version(s) actually supported. Porting DFU's generic typed-rewrite engine is not worth it for a new server; the value is in the per-version rules.

## Key findings

### 1. NBT binary format

Tags (13 tag types, ids 0–12):

| ID | Tag | Payload |
|---|---|---|
| 0x00 | TAG_End | none (terminates a Compound; used as element type for empty Lists) |
| 0x01 | TAG_Byte | i8 (also used for booleans: 0 false, non-zero true) |
| 0x02 | TAG_Short | i16 BE |
| 0x03 | TAG_Int | i32 BE |
| 0x04 | TAG_Long | i64 BE |
| 0x05 | TAG_Float | IEEE 754 binary32 BE |
| 0x06 | TAG_Double | IEEE 754 binary64 BE |
| 0x07 | TAG_Byte_Array | i32 length + length bytes |
| 0x08 | TAG_String | u16 length + bytes (modified UTF-8, no NUL terminator) |
| 0x09 | TAG_List | u8 element tag id + i32 length + length elements (homogeneous) |
| 0x0A | TAG_Compound | sequence of full named tags, terminated by END (0x00); duplicate keys: last wins |
| 0x0B | TAG_Int_Array | i32 length + length × i32 |
| 0x0C | TAG_Long_Array | i32 length + length × i64 |

Framing details:

- A **file NBT tag** is: tag id byte, u16 name length, name bytes, payload. Root is almost always a Compound, and its name is usually the empty string (`0x00 0x00`), but the name field is still present.
- **Network NBT** (Java Edition, since 1.20.2 / protocol 764): the root Compound's *name is omitted*: root is `0x0A` followed directly by the payload. Everything inside is unchanged. World saves are not affected. This is the format used by modern packets (data components, etc.). ([wiki.vg merge NBT](https://minecraft.wiki/w/Minecraft_Wiki:Projects/wiki.vg_merge/NBT))
- Byte order: big-endian in Java Edition. Bedrock uses little-endian on disk and a VarInt variant on the network; ignore for Coagulate except in tests (prismarine-nbt includes LE fixtures).
- Strings and tag names are **modified UTF-8** (Java `DataOutput.writeUTF` semantics: U+0000 encoded as `C0 80`, supplementary code points as two 3-byte surrogates). The wiki calls this out explicitly and simdnbt has a dedicated `mutf8.rs`; this is a real interop trap versus ordinary UTF-8.
- Max string/name length is 65,535 **bytes** (u16), not code points. Compound/List nesting is limited to **512** in vanilla. Vanilla also has an **NBT quota** (approx. deserialized memory size): default 2,097,152 bytes for network data, 104,857,600 for some uncompressed contexts; accounting formulas are on the wiki.vg merge page and in `NbtAccounter` (26.3). A server must apply these limits to client-provided NBT.
- Compression:
  - `level.dat`, player data, `data/*.dat`, structures, etc. are **GZip**-compressed NBT (vanilla `NbtIo.readCompressed` uses `GZIPInputStream` only; it does not auto-detect zlib).
  - Region-file chunks are **Zlib** by default (a 4-byte length + 1-byte scheme prefix is outside the compressed stream).
  - Some files are uncompressed (e.g. `servers.dat`); for robustness a reader can sniff gzip `1F 8B`, zlib `78`, else raw.
- Empty lists: older game versions wrote an empty list as a list of End tags or even Byte tags; modern vanilla writes element type 0 (End) with length 0. A reader should accept any element type when length is 0 and preserve type when re-emitting.
- Since 1.21.5, **SNBT** (command input) can represent heterogeneous lists through hidden wrapper objects; the binary NBT format itself remains strictly homogeneous. Do not implement heterogeneous lists in the NBT binary layer.

SNBT (text form, commands and tools only):

- `{}` compounds, `[]` lists, `[B;...]`, `[I;...]`, `[L;...]` arrays; unquoted keys/strings allowed for `[0-9A-Za-z_.+-]`; single or double quotes; escapes.
- Numeric suffixes: `b`/`B` byte, `s`/`S` short, `i`/`I` int (optional), `l`/`L` long, `f`/`F` float, `d`/`D` double (optional); `true`/`false` = `1b`/`0b`.
- Since the recent SNBT update: signedness suffixes (`s`/`u`), hexadecimal (`0x`) and binary (`0b`) prefixes, `_` digit separators, signed/unsigned range checking, explicit type suffix required when signedness is given (e.g. `1ub`, `65535us` = `-1s`), floats cannot use signedness, and suffixes may be combined left-to-right (`16sb`, etc.). See the Minecraft Wiki NBT page; Querz/NBT's `SNBTParserTest`/`SNBTWriterTest` and fastsnbt's tests are useful behavior oracles.

### 2. Anvil region files (`.mca`, `.mcr`)

Anvil (1.2.1, 12w07a) changed only the chunk format and the extension; the container is the same "Region file format" as McRegion. The same container is reused for `region/`, `entities/`, and `poi/`.

Mermaid layout:

~~~mermaid
flowchart LR
  subgraph RF["r.X.Z.mca — sectors are 4096 bytes, file is sector-aligned"]
    direction LR
    S0["Sector 0<br/>location table<br/>1024 × u32 BE"] --> S1["Sector 1<br/>timestamp table<br/>1024 × u32 BE"]
    S1 --> S2["Sector 2..N<br/>chunk records, variable sectors"]
  end
  subgraph CR["One chunk record at sector offset"]
    direction LR
    L["u32 BE length L<br/>(compressed bytes + 1)"] --> V["u8 scheme<br/>1 gzip · 2 zlib · 3 none · 4 lz4 · 127 custom<br/>bit 0x80 = external .mcc"]
    V --> D["L-1 bytes compressed NBT"]
  end
  S2 -.-> CR
~~~

Facts and rules:

- **Naming / coordinates**: file `r.<rx>.<rz>.mca`, where region coordinate = chunk coordinate `>> 5` (arithmetic shift, so floor division for negative values). Chunk local `lx = chunkX & 31`, `lz = chunkZ & 31`, header index `i = lx + lz * 32` (x fastest). Example: chunk (30, -3) is in region (0, -1).
- **Location entry** (u32 BE at byte `4*i` in sector 0): top 24 bits = sector offset from start of file; low 8 bits = sector count (1–255). Value 0 means chunk absent. Offset must be ≥ 2 for valid chunks. **Timestamp entry** (u32 BE at byte 4096 + `4*i` in sector 1): Unix time in seconds; informational only in modern vanilla.
- **Payload**: at `offset * 4096`: 4-byte BE length `L` = 1 + length of compressed data (compression byte included, padding excluded), 1-byte scheme, then compressed bytes. Compression schemes:
  - 1 = GZip (legacy, unused by current writing)
  - 2 = Zlib (normal vanilla output, default)
  - 3 = uncompressed (written occasionally, valid)
  - 4 = LZ4 block stream (since 24w04a; selected via server.properties `region-file-compression`; vanilla uses lz4-java `LZ4BlockOutputStream`/`LZ4BlockInputStream`, not the LZ4 frame format)
  - 127 = custom algorithm, followed by a namespaced id string in Java `DataInput.readUTF()` form (2-byte length + bytes); vanilla logs an error and refuses because it has no custom implementations.
- **Sector padding**: record occupies whole sectors; the last record is padded to a 4096-byte boundary. The wiki states vanilla rejects files whose last chunk is not padded. The file has no magic number and total length should be a multiple of 4096.
- **Oversized chunks**: if the payload needs ≥256 sectors (vanilla threshold; wiki says >1020 KiB), it is written to `c.<chunkX>.<chunkZ>.mcc` inside the region directory. The `.mca` slot then contains a 5-byte stub: length = 1 and scheme = actual scheme OR 0x80; the `.mcc` file holds only the compressed bytes (vanilla seeks past the 5-byte header when writing it). Readers must mask off 0x80 and load the external file; writers should support or at least detect the case.
- **Allocation / durability**: vanilla scans the header, builds a sector bitmap, allocates contiguous free runs or appends; writes the record then updates the header. Since 20w14a the file is opened in synchronous mode to reduce data loss. Region files can be concurrently read, but writes are serialized per region.
- **Recovery / corruption**: header corruption loses all chunks in vanilla (Paper adds recalculation for block chunks only; entity/poi lack their own coordinates inside the chunk payload). A Coagulate implementation should treat out-of-range offsets, overlapping sectors, truncated records, and bad scheme bytes as per-chunk errors, not crashes. `PaperMC/SectorTool` SPECIFICATION.MD has a good description and proposes a replacement `SectorFile` (not used by vanilla, do not implement for compatibility).
- **Entities and POI** files use exactly this container, with different NBT payloads (see §5).

### 3. Chunk NBT

Current shape (1.18 through 26.3, source-verified against the 26.3 `SerializableChunkData` and the wiki):

~~~mermaid
flowchart TD
  CH["Chunk root compound"] --> META["DataVersion: i32 · xPos i32 · yPos i32 · zPos i32<br/>LastUpdate i64 · InhabitedTime i64<br/>Status: str → 26.4: status · isLightOn: byte"]
  CH --> SEC["sections: list of compounds (Y byte ...)"]
  CH --> HM["Heightmaps: compound of long arrays"]
  CH --> BE["block_entities: list of compounds"]
  CH --> EN["entities: list (proto-chunks / pre-split chunks)"]
  CH --> TICKS["block_ticks / fluid_ticks: lists"]
  CH --> OTHER["PostProcessing · structures · blending_data<br/>below_zero_retrogen → 26.4: retrogen · UpgradeData"]
  SEC --> BS["block_states: compound"]
  BS --> BP["palette: list of block states<br/>1.18–26.2: {Name, Properties}<br/>26.3+: {id, properties} or plain string"]
  BS --> BD["data: long array (optional when palette size ≤ 1)"]
  SEC --> BI["biomes: compound (pre-26.4: 4×4×4 cells, 64 entries)<br/>26.4: 16×16×16 blocks, 4096 entries"]
  SEC --> LIGHT["BlockLight / SkyLight: byte array 2048 each (optional)"]
~~~

Root fields in detail:

- `DataVersion` i32 — written with current version on every save (`NbtUtils.addCurrentDataVersion`).
- `xPos`, `zPos` i32 — absolute chunk coordinates (not region-relative). `yPos` i32 — Y of the **lowest section** (e.g. −4 in the Overworld; 0 in Nether/End).
- `Status` string — generation status, e.g. `minecraft:full` or worldgen stages. 1.20 added `minecraft:initialize_light`; 26.4 snapshot renamed the field to `status` and changed the stage list (see §6).
- `LastUpdate` i64, `InhabitedTime` i64.
- `sections` list — each compound has `Y` (byte section coordinate, may be negative), optional `block_states`, optional `biomes`, optional `BlockLight`/`SkyLight`. Sections can also exist only to carry light. Vanilla writes only non-empty section tags in 26.3. Pre-1.18 sections used `Y` as 0–15. Height range: Overworld 24 sections (−4..19, 384 blocks); Nether/End 16 sections (0..15, 256 blocks) by default; dimension data may define other ranges, so read min/max from the dimension type.
- `Heightmaps` — compound keyed by heightmap type: `WORLD_SURFACE_WG`, `WORLD_SURFACE`, `OCEAN_FLOOR_WG`, `OCEAN_FLOOR`, `MOTION_BLOCKING`, `MOTION_BLOCKING_NO_LEAVES` (confirmed in 26.3 source). Each is a long array: 256 columns (index = `z*16 + x`), 9 bits per value, packed 7 values per 64-bit long (bit 63 unused per long), **37 longs** since 1.16 (pre-1.16: uninterrupted bit stream in 36 longs). Values are unsigned 0..384 and are measured from the **bottom of the world** (converting a pre-1.18 world added 64). Semantics: height of the first block *above* the highest matching block (e.g. motion-blocking or fluid for `MOTION_BLOCKING`).
- `block_entities` list (renamed from `TileEntities` at 1.18). `entities` list is used in proto-chunks; fully generated chunks store entities separately (see §5). Some servers/mods still populate `entities` in region chunks.
- `block_ticks` and `fluid_ticks` (renamed from `TileTicks`/`LiquidTicks`): entries `{i: id string, p: priority i32, t: tick i32, x, y, z i32}`.
- `PostProcessing` — list of up to 24 lists of packed shorts (`0ZYX`, 4 bits per axis) for proto-chunk neighbour updates.
- `structures` — compound of starts/references (large, worldgen detail; opaque blob for storage).
- `blending_data` (heights list, `min_section`, `max_section`), `below_zero_retrogen` (26.4: `retrogen` with `statuses_to_rerun`), `UpgradeData`, `isLightOn` byte (light-correct flag; only written when true; if absent/false light is recomputed on load).

Paletted containers:

- Disk format inside chunk NBT is a compound with `palette` (list) and optional `data` (long array). It is *always* a local palette on disk in vanilla-written chunks (`pack()` re-encodes to a local palette); readers must still cope with large palettes (the wiki says vanilla accepts palettes larger than its own write cap).
- **Block states**: entry count 4096 (16³), index order `x` fastest, then `z`, then `y`: `index = y*256 + z*16 + x`. Bits per entry = `max(4, ceil(log2(paletteSize)))`; palette size 1 means data is omitted. Since 1.16 entries are packed LSB-first within each 64-bit long and **never span long boundaries** (padding bits in the high end of each long); pre-1.16 streams crossed boundaries with no padding.
- **Biomes (1.18–26.3)**: 64 entries, one per 4×4×4 cell: `index = (y>>2)*16 + (z>>2)*4 + (x>>2)`; palette entries are biome ids (strings); bits per entry = `ceil(log2(paletteSize))` with **no minimum**; palette size 1 → no data. Since **26.4** the `biomes` container is per 1×1×1 block (4096 entries); proto-chunks additionally carry the old 4×4×4 container as `noise_biomes`, dropped once the biome stage finishes (wiki history + horizon-rust decompilation notes; exact bit thresholds unverified).
- Palette entries: 1.18–26.2 compounds `{Name: "minecraft:stone", Properties: {"facing": "north"}}` (properties optional); **26.3+** `{id: "...", properties: {...}}`, properties may be elided for default state, and a palette entry may be a plain string. Accept both spellings when reading old worlds; write only the target-version spelling.
- **Network format** (chunk packets, unchanged in spirit; see [Java Edition protocol/Chunk format](https://minecraft.wiki/w/Java_Edition_protocol/Chunk_format)): each section starts with non-air block count and fluid count (shorts), then two paletted containers. Each container is: `bits per entry` u8; depending on that value either single valued (VarInt global id, BPE 0), indirect (VarInt palette length + VarInt global ids; blocks BPE 4–8, biomes BPE 1–3), or direct (global ids packed in the data array; blocks BPE 15, biomes BPE 7 unless registry changes); then the data array. Since 1.21.5 the long-array length is no longer sent (derived from BPE and 4096/64 entry counts); before 1.21.5 a VarInt length was included. Data entries are LSB-first with no spanning, same as disk.
- Vanilla's on-disk palette is local-only, so **block/biome names in saves are resource locations, not numeric registry ids**. The network and gameplay layers need a numeric registry mapping; keep that out of the disk layer.

Light data:

- Per section: `BlockLight` and/or `SkyLight` byte arrays, exactly 2048 bytes = 4096 nibbles. Index `i = (y << 8) | (z << 4) | x`; byte `i >> 1`; even index = low nibble, odd index = high nibble (confirmed in 26.3 `DataLayer`). Sections may contain only light tags.
- `SkyLight` may be omitted: for a missing section, take the bottom 16×16 layer of the section above and repeat it 16 times downward; if there is no section above, the top section is all `0xF`. `BlockLight` omits sections with no block light (all zero).
- `isLightOn` (light-correct flag) tells whether stored light can be trusted; absent/false means recompute when loading.

### 4. level.dat, session.lock, and directory layout

`level.dat` is GZip NBT with a single root `Data` compound. Current (26.1+) fields include (Minecraft Wiki):

- `DataVersion` i32, `Version {Id i32, Name string, Series string, Snapshot byte}`, `version_history` list of ints (added 26.3 snap7).
- `LevelName`, `LastPlayed` (i64 ms), `GameType` (int), `allowCommands` (byte), `initialized` (byte), `WasModded` (byte), `ServerBrands` (list), `enabled_features` (list), `DataPacks {Enabled[], Disabled[]}`, `Time` (i64 ticks), `version` (i32; 19133 for Anvil, 19132 for McRegion), `singleplayer_uuid` (int array, replaces old `Player` compound in 26.1), `spawn {dimension, ...}` (wiki lists `pos` int array + yaw/pitch), `difficulty_settings {difficulty string, hardcore byte, locked byte}` (replaced `Difficulty`/`DifficultyLocked` in 26.1).
- 26.1 moved game rules, weather, world clocks, scheduled events, custom boss events, worldgen settings, wandering trader, etc. into `data/<namespace>/*.dat`, and the ender dragon fight into the End dimension's data folder.
- Writes go to `level.dat_new` and are renamed; previous file becomes `level.dat_old`. A server should do the same (temp file + atomic rename).
- `session.lock`: since 1.16 pre1 the process writes the UTF-8 bytes `E2 98 83` (☃) and then acquires an OS file lock; before 1.16 it stored an i64 BE timestamp. Keep an exclusive lock while the world is open.

World directory layout (26.1 snapshot 6 onward, per Minecraft Wiki history):

~~~text
world/
  level.dat  level.dat_old  session.lock
  data/<namespace>/*.dat          (namespaced shared world data)
  datapacks/
  resourcepacks/
  players/{data, advancements, stats}/
  dimensions/<namespace>/<path>/  (e.g. minecraft/overworld, minecraft/the_nether, minecraft/the_end)
     region/r.X.Z.mca
     entities/r.X.Z.mca
     poi/r.X.Z.mca
     data/<namespace>/*.dat
~~~

Before 26.1 the three vanilla dimensions lived at the world root as `region/`, `entities/`, `poi/`, `DIM-1/`, `DIM1/`, with player files in `playerdata/`, `advancements/`, `stats/`. A Coagulate world loader that intends to open pre-26.1 saves must branch on directory layout; the 26.1 change is a pure relocation, chunk NBT itself was not restructured then.

### 5. Entity and POI storage

Both use region files (`r.X.Z.mca`) with the same header/sector layout, per dimension:

- **Entities** (`entities/` since 1.17; earlier inline in chunk `Level.Entities`):
  `DataVersion` i32, `Position` int array `[chunkX, chunkZ]`, `Entities` list of entity compounds (the entity compound itself is another topic: `id`, `UUID` int[4], `Pos` double[3], etc.). The wiki entity-format page gives exactly this root shape.
- **POI** (`poi/` since 1.14; replaced `villages.dat`):
  root `DataVersion` i32; `Data { Sections: { "<sectionY>": { Valid: byte, Records: [ { pos: int[3] (x,y,z), type: string, free_tickets: i32 } ] } } }`. Section keys are stringified section Y (can be negative; Y=2 starts at block Y=32). `Valid` is effectively always true; `free_tickets` tracks villager claim capacity (e.g. `minecraft:meeting`/bell has 32, most villager POIs 1, non-villager POIs 0).
- Legacy worlds stored entities inside chunk NBT (`Level.Entities`), so the chunk reader needs an optional inline-entities path if it loads pre-1.17 chunks.

### 6. Version changes that affect storage

Data versions below are from the wiki's `Module:Protocol_version/Versions` (fetched raw on 2026-12-26); 26.4.1 = data version 5141, protocol 779; latest release per Mojang `version_manifest_v2.json` is 26.4.1.

| Version (data version) | Storage-relevant change |
|---|---|
| Pre-1.13 (≤ 1343 for 1.12.2) | Chunk root has `Level` wrapper; sections contain `Blocks`/`Add`/`Data` byte arrays (numeric block ids + 4-bit metadata), `Biomes` 256 bytes, `HeightMap` int array, `TileEntities`, `Entities`, `TileTicks`. `BlockLight`/`SkyLight` nibble arrays present per section. Documented at [Chunk format/Anvil/Before 1.13](https://minecraft.wiki/w/Chunk_format/Anvil/Before_1.13). |
| 1.13 (1519) | Flattening: block states as named ids, sections get `Palette` + `BlockStates` long arrays, `Biomes` int array. `Chunk format` history notes many 1.13 changes (page history). |
| 1.16 (2586) | Heightmaps become 37 longs (7 × 9-bit values per long, no spanning); pre-1.16 36-long layout still needs read support for old saves. |
| 1.18 (2860) | Chunk root fields moved out of `Level`; `sections[]` entries gain `block_states`/`biomes` compounds (palettes); `yPos`; heightmap heights shift by +64 to be relative to world min Y; light is stored per section; `block_entities`; `block_ticks`/`fluid_ticks`; `isLightOn`; heightmap names current set. `Chunk format` current schema is essentially this. |
| 1.20.2 (3578) | Network NBT drops the root name (protocol 764). Also numeric mob-effect ids become resource locations in saved NBT; other field renames start (wiki history). |
| 1.21.5 (4325) | Network chunk packet no longer sends the paletted-container data-array length; heterogeneous SNBT lists in commands via hidden wrappers; many block-entity fields become optional with defaults. |
| 26.1 (4786) | World directory restructure (`dimensions/<ns>/<path>`, `players/`, namespaced `data/`), level.dat format changes (`singleplayer_uuid`, `difficulty_settings`, many fields moved out to data files). |
| 26.3 (5023) | Block palette fields `Name`/`Properties` → `id`/`properties`; properties elidable; palette may be a list of strings, or compound entries with empty key shortcut. `level.dat` gains `version_history` list. |
| 26.4 (5136) / 26.4.1 (5141) | Biomes stored per 1×1×1 block (16³ container) instead of 4×4×4 cells; proto-chunks carry `noise_biomes` (old 4³) until the biome stage; chunk `Status` → `status`; `below_zero_retrogen` → `retrogen` (`statuses_to_rerun`); chunk statuses become `empty, structure_starts, structure_references, noise_biomes, biomes, terrain, features, initialize_light, light, spawn, full`. Datafixes 5116–5125 are required to upgrade 26.3 saves. **Source: wiki history for biome/Status changes and horizon-rust issue #21350 (community decompilation analysis) for the rest — unverified against Mojang code in this research.** |

Older-version details (1.13–1.17) were not re-read from a dedicated schema page during this research; they are noted qualitatively and should be confirmed from the wiki history/decompiled jars if support is planned.

### 7. DataFixerUpper (DFU) and data versions

What it is:

- Mojang library, MIT license: https://github.com/Mojang/DataFixerUpper. README: "a set of utilities designed for incremental building, merging, and optimization of data transformations", created for Minecraft: Java Edition version conversion. Published releases page is stale (1.0.20, 2018), but master is version 11.0 (gradle.properties) and **Minecraft 26.4.1's version manifest lists `com.mojang:datafixerupper:11.0.22`**.
- Two packages:
  - `com.mojang.serialization`: `Codec`, `MapCodec`, `RecordCodecBuilder`, `DynamicOps` (e.g. `NbtOps`, `JsonOps`), `Dynamic`, `DataResult`, dispatch codecs. This is how modern Minecraft both serializes and validates NBT; codecs also drive network codecs in many places. Readers in 26.3 are lenient about missing optional fields and use defaults (e.g. `getIntOr`, `getCompoundOrEmpty`, codec `orElsePartial`).
  - `com.mojang.datafixers`: typed, versioned data rewriting. `Schema`/`Type`/`TypeReference` define data types; `DataFix` is a rewrite rule from one type/version to another; `DSL` builds them; `DataFixerBuilder` composes fixes into a `DataFixer` and optimizes the rule composition using point-free program transformation (README cites Cunha & Pinto, Lämmel & Visser etc.); recursive shapes use `TypeFamily`/Algebra/templates. API call is `DataFixer.update(TypeReference type, Dynamic<T> input, int fromVersion, int toVersion)`.
- Minecraft's own fix definitions are **not** in the library; they live in the game jar (package `net.minecraft.util.datafix.fixes`). In the 1.21.11 mappings listing there are **260 fix classes** (mappings.dev), spanning block state renames, item/component changes, chunk format migrations, entity field renames, POI changes, etc. `References.java` in 26.3 defines about 60 type references (`level`, `chunk`, `entity_chunk`, `poi_chunk`, `player`, `item_stack`, `block_entity`, `data_components`, `structure`, `advancements`, `stats`, `saved_data/...`, etc.).
- How vanilla uses it:
  - Every persisted NBT root carries an int `DataVersion` (level.dat, chunks, entity chunks, POI chunks, player data, structures, etc.). `DataFixTypes` enum maps logical file kinds to `References` and wraps codecs; `wrapCodec` reads `DataVersion` (or a default), strips it, runs `DataFixer.update` from `fromVersion` to current, then decodes with the current codec. `DataFixTypes.update` is shared by direct callers (level, chunk, player, etc.).
  - Files are written back with the current `DataVersion`; fixes are not written back until the data is saved.
  - The data-version space starts at 100 (15w32a, 1.9) and reached 5141 at 26.4.1: 1.12.2=1343, 1.13=1519, 1.16.5=2586, 1.18=2860, 1.20.2=3578, 1.20.4=3700, 1.21.4=4189, 1.21.5=4325, 1.21.10=4556, 1.21.11=4671, 26.1=4786, 26.2=4903, 26.3=5023, 26.4=5136. (Wiki `Module:Protocol_version/Versions`.)
  - DFU bootstrap has historically been a noticeable startup cost; mods such as LazyDFU exist to defer it. This is a warning against embedding a port of the generic engine in a server unless needed.
- Testability: the DFU repository has no Minecraft fix test corpus; the fixes themselves cannot be unit-tested from public sources without extracting vanilla data or generating old worlds with old server jars and checking vanilla's upgraded output. Community Rust server `horizon-rust` is implementing 26.4 datafixes (issue #21350, PR #21595) and has save-upgrade tests; useful as prior art but community code.

Implications:

1. A flavor of "DataFixTypes + versioned codecs" maps cleanly onto a Blood design (structs per file kind, read function takes `DataVersion`, migration functions from version N to N+1). What does not map cheaply is DFU's generic type-level rule optimizer.
2. Skipping DFU is legitimate if Coagulate declares one supported data version and refuses (or backs up and refuses) older worlds. For many new servers this is the right first milestone.
3. If older worlds must open, the fixes are numerous and spread across block/item/entity schemas (not just chunk envelope). Pre-1.13 → 1.18+ migrations in particular are a large body of work. Bounding support (e.g. "26.0+ only" or a couple of recent versions) is recommended.
4. Never rewrite `DataVersion` upward without actually applying all required transformations: vanilla trusts the number and will misinterpret old shapes, risking silent corruption.

### 8. Test vectors and corpora

Best finds (all were checked by listing the repositories on 2026-12-26; descriptions from their READMEs/test files):

- **fidian/mca-json** `test/fixtures/` — the single most convenient version matrix: real region files from 1.7.10 (no DataVersion), 1.8.9, 1.12 (1139), 1.12.2 (1343), 1.15 (2225), 1.15.2 (2230), 1.16.5 (2586), 1.18 (2860), 1.20 (3463), 1.21.4 (4189), 1.21.10 (4556, **LZ4**), 1.21.11 (4671, region + entities, 16 KiB), **26.3 (5023, region + entities)**. README documents each chunk's coordinates, data version, placed blocks, and provenance; small (288 KiB total). Includes an old-world fixture with block states spanning longs (1.15) and pre-1.16 heightmaps (via 1.15/1.16.5 fixtures).
- **owengage/fastnbt** (`fastanvil/resources/`, `fastnbt/src/test/resources/`) — `1.19.4.mca` (4.2 MB real region), per-version raw chunk payloads 1.12, 1.17.0, 1.17.1, `1.17.1-custom-heights`, `21w44a-test1.nbt`, `forge-1.20.1.nbt`, `etho*.chunk` variants covering old heightmaps and old-in-new conversions, `issue99-chunk.nbt`, `unicode.chunk`, plus `chunk.nbt` and `chunk1.14.nbt`. Tests (`standard_chunks.rs`, `rogue_chunks.rs`, `section_data.rs`) encode specific reader expectations.
- **Querz/NBT** `src/test/resources/` — `r.0.0.mca`, `r.2.2.mca`, plus malformed inputs `invalid_compression.dat`, `invalid_data_tag.dat`, `max_depth_reached.dat`; test classes cover SNBT parser/writer and MCA read/write/copy.
- **twoolie/NBT** `tests/` — `bigtest.nbt`, `regiontest.mca` (110 KB), `world_test/data/scoreboard.dat`, `world_test/region/r.4.-4.mca`; `regiontests.py` has ~60 tests for malformed headers, wrong compression, zero-length chunks, overlapping chunks, out-of-file reads, chunk growth/shrink, multi-sector writes, oversized chunks.
- **PistonDevelopers/hematite_nbt** `tests/` — `arrays.nbt`, `big1.nbt`, `small1–4.nbt` (33–77 byte minimal cases), `complex_player.dat`, `simple_player.dat`, `level.dat`; tests in `filetests.rs`.
- **azalea-rs/simdnbt** `tests/` — `bigtest.nbt`, `hello_world.nbt`, `complex_player.dat`, `simple_player.dat`, `level.dat`, `hypixel.nbt` (18.7 KB real SkyBlock item NBT), `inttest1023.nbt` (4 KB). Simdnbt also has `mutf8.rs` for modified UTF-8 and fuzz/bench infrastructure.
- **PrismarineJS/prismarine-nbt** `sample/` — `bigtest.nbt`, `bigtest.nbt.gz`, `emptyComp.nbt`, `level.dat`, Bedrock little-endian `biome_definitions.le.nbt`, `block_states.lev.nbt`; JS tests cover datatypes, protodef, cross-encoding.
- **PrismarineJS/prismarine-chunk** `test/<version>/` — chunk dumps/metadata from 1.10 upward (1.10, 1.11, 1.12, 1.13.2, 1.14.4, …) for network chunk decode tests; use alongside the protocol page.
- **Moulberry/Graphite** `assets/bigtest.nbt` and NBT benches; **chmod222/cNBT** `testdata/`; **Dav1dde/nbd** `test/` (`hello_world.nbt` uncompressed, `bigtest.nbt` gzip); **VADemon/nbd** `test/` (NaN double fixture); **Kaitai Struct minecraft_nbt** page lists additional sample files and a formal grammar.
- **SNBT edge cases**: FTBTeam/FTB-Library `common/src/test/resources/snbt_test.snbt` is intentionally ugly (comments, missing/extra commas, mixed quotes, whitespace); fastsnbt `src/tests/{de,ser}_tests.rs`; Querz SNBT tests.
- **VilleOlof/mca** — Rust region reader/writer with gzip/zlib/none/LZ4 + custom compression support; `data/lz4.mca` (commit b8454dd) is the LZ4 fixture reused by mca-json. Good reference for the LZ4 path and sector allocation.
- **PaperMC/SectorTool** `SPECIFICATION.MD` — precise restatement of the region format and a description of its limitations; useful for edge-case tests (header recalculation, external chunks).
- **No public 26.4 region fixture found.** Fixtures stop at 26.3. The horizon-rust issue #21350 describes vanilla 26.4 upgrade tests but no data file URL was verified. To test 26.4, generate worlds with the 26.4.1 server jar (official version manifest → server jar) or synthesize chunks; verify against vanilla by having the vanilla server open a Coagulate-written world.

## Resources

Primary / official:

- https://piston-meta.mojang.com/mc/game/version_manifest_v2.json — official version manifest; used to confirm latest release 26.4.1 and fetch server jars for generating reference worlds.
- https://piston-meta.mojang.com/v1/packages/2e78ccd27d8b41f8450ba452a9d47689ee544578/26.4.1.json — 26.4.1 version metadata; lists `com.mojang:datafixerupper:11.0.22` and Java version.
- https://github.com/Mojang/DataFixerUpper — DFU source (MIT), README, API packages.
- https://github.com/Mojang/DataFixerUpper/blob/master/gradle.properties — shows master at 11.0.x.

Minecraft Wiki / wiki.vg-merge (format specifications):

- https://minecraft.wiki/w/NBT_format — NBT data types, SNBT syntax (incl. signedness suffixes, 1.21.5 heterogeneous lists note), compression usage.
- https://minecraft.wiki/w/Minecraft_Wiki:Projects/wiki.vg_merge/NBT — binary spec, network NBT (unnamed root since 1.20.2), quota accounting table, Bedrock notes, test file downloads.
- https://minecraft.wiki/w/Region_file_format — region container details, compression ids, external `.mcc`, coordinates.
- https://minecraft.wiki/w/Anvil_file_format — history of Anvil and its relation to Region; compression options.
- https://minecraft.wiki/w/Chunk_format — current chunk NBT schema, palettes, heightmaps, light, generation statuses, 26.3/26.4 history entries.
- https://minecraft.wiki/w/Chunk_format/Anvil/Before_1.13 — legacy pre-flattening chunk schema.
- https://minecraft.wiki/w/Java_Edition_level_format — directory layout (incl. 26.1 restructure), level.dat, session.lock, POI format, history.
- https://minecraft.wiki/w/Entity_format — entity chunk root (`DataVersion`, `Position`, `Entities`) and entity fields.
- https://minecraft.wiki/w/DataFixerUpper — summary of DFU packages and Minecraft's use since 1.13.
- https://minecraft.wiki/w/Data_version — data version concept and storage locations.
- https://minecraft.wiki/w/Module:Protocol_version/Versions — raw wiki module mapping versions to protocol/data versions (source for version numbers in this report).
- https://minecraft.wiki/w/Java_Edition_protocol/Chunk_format — network chunk section and paletted-container format (BPE regimes, single/indirect/direct palettes, 1.21.5 length change).

Source-derived / decompiled source mirrors (strong but unofficial):

- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/world/level/chunk/storage/serializablechunkdata/ — decompiled 26.3 `SerializableChunkData` (parse/write keys, light, sections).
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/world/level/chunk/PalettedContainer/ — 26.3 codec (`palette` + optional `data`), unpack/pack and re-encoding behavior.
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/world/level/chunk/storage/RegionFile/ — 26.3 region I/O, external flag logic, sector threshold.
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/world/level/chunk/storage/RegionFileVersion/ — compression ids 1/2/3/4/127 and default.
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/world/level/chunk/DataLayer/ — nibble ordering (index/y shift, low/high nibble).
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/nbt/NbtAccounter/ — quota constants (2 MiB network, 100 MiB uncompressed) and depth 512.
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/nbt/NbtIo/ — readCompressed uses GZIPInputStream.
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/util/datafix/DataFixTypes/ — logical DFU types and `wrapCodec`/`update`.
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/util/datafix/fixes/References/ — type reference ids.
- https://mappings.dev/1.21.11/net/minecraft/util/datafix/fixes/index.html — list of 260 fix classes in 1.21.11.
- https://mc-packet-reference.netlify.app/26.x/source/net/minecraft/world/level/levelgen/Heightmap/ — heightmap type names and order.
- https://mcsrc.dev — decompiled Minecraft source browser (referenced by the wiki for 26.3 diffs); use to check 26.4.1 code.

Community analysis / prior art:

- https://github.com/horizon-rust/horizon/issues/21350 — detailed 26.4 chunk/biome/status changes and datafixes 5116–5125, written by a Rust server maintainer from decompiled 26.4 client (second-hand; not independently verified here).
- https://github.com/horizon-rust/horizon/pull/21595 — 26.4 save datafix implementation and tests in horizon-rust.
- https://github.com/chunky-dev/chunky/issues/1914 — confirms 26.4 biomes are per 1×1×1 block instead of 4×4×4.
- https://github.com/PaperMC/SectorTool/blob/master/SPECIFICATION.MD — RegionFile format spec + proposed SectorFile; notes header-corruption data loss.
- https://github.com/neoforged/.github/blob/main/primers/1.21.5/index.md — 1.21.5 migration primer; shows how `DataFixTypes`/codecs are used by mods and how fixers are invoked.
- https://github.com/morluto/rea/blob/main/docs/guides/artifacts/anvil-regions.md — example of a third-party tool reporting region-file structure (not needed for spec).

Test corpora and libraries:

- https://github.com/fidian/mca-json — JS/TS MCA+NBT tool; `test/fixtures/` version matrix 1.7.10 → 26.3 with documented DataVersions and LZ4 fixture.
- https://github.com/owengage/fastnbt — Rust fastnbt/fastanvil/fastsnbt; `fastanvil/resources` chunk corpus + `1.19.4.mca`; good reader edge-case tests and Anvil implementation reference.
- https://github.com/PistonDevelopers/hematite_nbt — Rust NBT with `tests/` fixtures (small/large, player, level, arrays) and file tests.
- https://github.com/azalea-rs/simdnbt — fast Rust NBT (borrow/owned), `tests/` fixtures incl. hypixel.nbt and inttest1023.nbt; modified-UTF-8 handling.
- https://github.com/Querz/NBT — Java NBT/MCA library; region and malformed-input fixtures; SNBT parser/writer tests.
- https://github.com/twoolie/NBT — Python NBT + RegionFile implementation; `regiontests.py` with extensive malformed/oversize region cases; `bigtest.nbt`, `regiontest.mca`, `scoreboard.dat`.
- https://github.com/PrismarineJS/prismarine-nbt — JS NBT with sample files incl. gzip, empty compound, Bedrock little-endian files, level.dat.
- https://github.com/PrismarineJS/prismarine-chunk — JS chunk codec with per-version network chunk dumps (1.10+).
- https://github.com/VilleOlof/mca — Rust region reader/writer supporting gzip/zlib/none/LZ4 + custom; `data/lz4.mca` fixture.
- https://github.com/Moulberry/Graphite — Rust Minecraft tooling (Graphite); `assets/bigtest.nbt`, NBT benchmarks, chunk tests.
- https://github.com/chmod222/cNBT/tree/master/testdata — original wiki.vg NBT sample test data (linked from Kaitai).
- https://github.com/Dav1dde/nbd/tree/master/test — original `hello_world.nbt` and `bigtest.nbt` downloads.
- https://github.com/VADemon/nbd/tree/master/test — `Player-nan-value.dat` NaN-double fixture.
- https://github.com/FTBTeam/FTB-Library/blob/dev/common/src/test/resources/snbt_test.snbt — hostile SNBT formatting corpus.
- https://formats.kaitai.io/minecraft_nbt/ — Kaitai Struct spec + list of sample files for NBT.
- https://github.com/conic-apps/conic-worldmap — Rust world-map library with `tests/legacy_world.rs`, `palette_formats.rs`, `world.rs` (useful for old palette-format test ideas).

## Open questions

1. **Which DataVersion(s) will Coagulate support?** Latest is 5141 (26.4.1); 26.3=5023 and 1.21.11=4671 are common fixture points. This decision drives the schema layer more than anything else.
2. **26.4.1 exact on-disk schema**: the wiki schema text is still 1.18-era; the 26.4 changes (`status`, `retrogen`, per-block `biomes`, `noise_biomes` lifecycle, palette bit thresholds for 16³ biomes) are only partially documented. Need direct inspection of 26.4.1 decompiled/vanilla-written chunks (generate with 26.4.1 server jar and inspect) before coding the writer.
3. **Current chunk-status list and `retrogen` fields** in 26.4.1: second-hand list exists; exact allowed strings and byte/string types should be verified.
4. **Does vanilla 26.3+ still accept legacy palette field names** when reading? The 26.3 codec likely supports both via `ExtraCodecs.orElsePartial` / alternative parsing, but the 26.3 `SerializableChunkData` page only shows the codec call. If Coagulate writes 26.3+ worlds only, write `id`/`properties`; for reading old worlds, parse both.
5. **Modified UTF-8 vs standard UTF-8**: confirm whether vanilla writers emit MUTF-8 for strings with NUL or supplementary characters and how real fixtures encode them (fastanvil `unicode.chunk`, simdnbt tests). Also confirm whether Java writes NBT strings with `DataOutput.writeUTF` (MUTF-8) or uses a custom UTF-8 path in newer versions.
6. **LZ4 details**: vanilla uses lz4-java `LZ4BlockInputStream`/`OutputStream` with its own block size framing/checksum, not LZ4 frame or raw block. Which LZ4 variant/libraries are available in Blood's stdlib/ecosystem? If Coagulate writes scheme 4, vanilla must be able to read it.
7. **Custom compression (scheme 127)** handling: exact string encoding (`DataInput.readUTF()` = 2-byte length modified UTF-8) and whether vanilla ever accepts any id. Plan is to reject.
8. **Reader leniency tests**: does current vanilla reject unpadded final chunks as the wiki says? Does it accept gzip chunk payloads (scheme 1), non-zero padding bytes, timestamp 0, overlapping sectors? Needs a matrix against vanilla.
9. **External `.mcc` behavior**: whether `.mcc` files store compressed data or NBT, and whether the stub is exactly 5 bytes; verify against 26.4.1 RegionFile source (26.3 source read here; likely unchanged).
10. **DataFixerUpper portability**: are Blood's effects/memory model and available libraries able to run a DFU-like codec layer? More importantly, will Coagulate rely on vanilla server jars as an oracle for fixes (licensing/EULA and jar availability) or implement fixes by hand? The horizon-rust issue shows this is a large, active body of work even for a mature Rust server.
11. **Region directory layout on save**: will Coagulate write the 26.1+ `dimensions/...` layout only, or also accept legacy layout? What does it do when opening a pre-26.1 world with 26.4.1-level data version expectations?
12. **Worldgen `noise_biomes`**: does the server need to persist `noise_biomes` for partially generated chunks, and when is it dropped? Needed only if Coagulate does worldgen or edits proto-chunks.
13. **Dimension heights**: whether non-default datapack dimensions with custom min_y/height are in scope; the chunk reader should not hardcode Overworld dimensions.
14. **NBT limits on disk**: vanilla's quota values differ by context (network 2 MiB, uncompressed 100 MiB); what should disk reads use, and how are giant legitimately large chunks handled (oversized `mcc` plus quota)? Test with the 1.19.4 region fixture and construct an oversized chunk.

## Recommendations for Coagulate

### Architectural shape

~~~mermaid
flowchart TD
  A["storage/nbt — Tag enum, reader/writer<br/>file root (named) and network root (unnamed)<br/>MUTF-8, limits/quota, gzip/zlib sniffing"] --> B["storage/snbt — parser/writer for commands + tests"]
  A --> C["storage/region — .mca/.mcc container<br/>header tables, sector allocator, compression ids 1/2/3/4"]
  C --> D["storage/chunk — versioned Chunk / Section structs<br/>paletted containers, heightmaps, light, block entities, ticks"]
  C --> E["storage/entity — entity-chunk root"]
  C --> F["storage/poi — POI chunk root"]
  A --> G["storage/level — level.dat + world directory layout"]
  D --> H["world model + registries (block states, biomes)"]
  E --> H
  F --> H
  G --> H
  I["datafix — per-type version migrations<br/>(optional, narrow scope)"] --> D
  I --> E
  I --> F
  I --> G
~~~

1. **Separate the layers and keep each version-explicit.**
   - `nbt`: pure value tree, bytes in/bytes out. Have two entry points: `read_named_root` (file format: root name present) and `read_unnamed_root` (network NBT). Writer mirrors this. Take a `Limits {max_depth, quota, max_string_bytes, ...}` value; default to vanilla network limits for packets and generous-but-bounded limits for disk. Reject declared lengths that exceed remaining bytes before allocating.
   - `region`: container only. API roughly `RegionFile::open(path)`, `read_chunk(lx, lz) -> Option<CompressedChunk>`, `write_chunk(lx, lz, data, scheme)`, `remove_chunk`, iteration over present chunks. Hide sector allocation and header maintenance here. Always emit fully padded files and sector-aligned lengths; mask 0x80 and follow `.mcc`; keep an in-memory sector bitmap or rebuild it from the header.
   - `chunk`/`entity`/`poi`/`level`: NBT → typed structs and back. No I/O.
   - **Pin a `TARGET_DATA_VERSION` constant** (5141 for 26.4.1 if that is the chosen target) in one place and use it in tests and writers.

2. **Make NBT parsing zero-copy or borrowed where possible, but start simple.** Chunks are read often, so avoid building a heap-allocated tree twice (once generic, once typed). Either (a) parse the section palettes directly from the byte slice through a typed view, or (b) borrow string/array slices from the decompressed buffer (`NbtValue<'a>` like simdnbt) and materialize owned data only when mutating. The 1.19.4 region fixture and mca-json's 26.3 fixture are good performance and correctness baselines.

3. **Implement the paletted container once, generically**, parameterized by entry type and shape (4096 entries for blocks; 64 cells pre-26.4, 4096 for 26.4 biomes; optional network direct palette). Have a `BitStorage` that packs/unpacks LSB-first with no long-boundary crossing, and handle the single-value no-data case. Keep the "disk: local palette only; network: single/indirect/direct" distinction in adapters, not in the core. Support reading pre-1.16 spanning storage only if pre-1.16 saves are in scope.

4. **Target the latest format but decide a compatibility window early.**
   - Minimum viable: write only 26.4.1 format, read only 26.4.x (same schema), reject others with a clear error that names the file, its `DataVersion`, and the supported range. Do not silently load.
   - If reading 26.3 or 1.21.x is desired, add explicit version gates in the schema parsers (palette keys, `Status` vs `status`, `below_zero_retrogen` vs `retrogen`, biome container size, absence of `version_history`). Use the 26.3 fixture and 1.21.11/26.3 entity fixtures to test.
   - Treat anything older than 1.18 as out of scope initially. 1.18+ world loading already covers the modern paletted format; pre-1.13/1.13–1.17 requires the legacy readers and heightmap/coordinate conversions, and vanilla's DFU would not help without its fix code.

5. **Do not port DataFixerUpper's generic engine.** If version migration becomes a requirement, build a small registry of typed migrations keyed by `(DataType, from_version, to_version)`: e.g. `chunk: 5023 -> 5136` (biomes upscale to 16³, add `noise_biomes` for proto-chunks, `Status`→`status`, `below_zero_retrogen`→`retrogen`), `chunk: 4671 -> 5023` (palette field renames), `level: 4671 -> 4786` (layout and level.dat restructure). Each migration is a normal function over typed data. This gives explicit, testable behavior without the combinator library. If you later need many versions, consider running the real DFU on a JVM only as an offline import tool (if licensing and operational constraints permit) — but that still needs Minecraft's fixer code from a game jar, so treat it as a tooling question, not a runtime dependency.

6. **Structure version validation as a first-class invariant.** Every reader returns a `Versioned<T>` or takes `expected DataVersion`; every writer stamps the current version. Add a test that writing any file with a stale version fails to compile or panics in debug. Keep `version_history` updated in `level.dat` (26.3+).

7. **Cover the latest format's recent changes explicitly in the schema, but verify them first.**
   - 26.1 directory layout: implement `dimensions/<namespace>/<path>/{region,entities,poi}` and namespaced `data/`; keep a layout detector if legacy worlds are ever accepted.
   - 26.3 palette entries: accept `{id, properties}` and plain string; read old `{Name, Properties}` only if old formats are supported.
   - 26.4: model both `biomes` (16³) and optional `noise_biomes` (4³); `status` lowercase; `retrogen`; the new chunk-status set. Generate a 26.4.1 world with the vanilla server and inspect actual NBT before finalizing field names, and use vanilla as an acceptance oracle: **if vanilla 26.4.1 can open a save written by Coagulate and re-save it, the writer is compatible.**
   - Because the wiki may lag, add a small "golden save" test that loads a vanilla-generated 26.4.1 chunk and asserts block states, biomes, heightmaps, and light at known coordinates.

8. **Design the test suite around the corpora.**
   - NBT unit tests: `hello_world.nbt`, `bigtest.nbt` (exact values documented on the wiki), `small1–4.nbt`, arrays.nbt, complex_player.dat, level.dat, `hypixel.nbt`, `inttest1023.nbt`, NaN-double fixture, Unicode chunk/hypixel strings, depth > 512 rejection, quota rejection, truncated inputs, invalid tag ids, trailing bytes, empty lists with type 0 vs Byte vs End.
   - SNBT: round-trip Querz/fastsnbt test cases plus the FTB messy file; separate parser from NBT binary.
   - Region: all fidian/mca-json fixtures (assert DataVersion and chunk/section counts), fastanvil 1.19.4.mca, twoolie regiontest.mca + r.4.-4.mca, Querz r.0.0/r.2.2, LZ4 fixture, large `.mca` chunk. Synthetic cases for external `.mcc`, 255/256-sector boundary, last-chunk padding, sector reuse after growth/shrink, overlapping sectors, header-only corruption. Round-trip every fixture: read → write to a new file → read again → compare decoded chunk NBT; also compare raw chunk payloads for unchanged chunks if keeping compression byte-identical is a goal (it should not be required; compare semantic NBT).
   - Chunk schema: per-version fixture matrix (1.7.10 through 26.3) marked `read-only unsupported` or migrated; light/heightmap bit-level unit tests with hand-computed expected nibbles/values; paletted container random-property tests for every palette size around 16/17/32/33 and bits 4..12, single-value, and (network) direct.

9. **Be strict on writes and tolerant on reads.** Readers should accept missing optional fields with vanilla defaults (studying 26.3 codecs shows defaults are broad: e.g. absent sections data for single-state palettes, absent block_states → default), accept gzip/zlib/none for chunks, accept legacy palette spellings when in compatibility window, and skip unknown compound keys. Writers should emit exactly the target format and current `DataVersion`, fully padded region sectors, and only compression schemes you can test.

10. **Concurrency and durability.** Use one writer task per region file (or a lock keyed by region path); reads can be parallel. Write chunk record and header under the lock; prefer writing via a temp file and atomic rename for whole-region compactions, but vanilla writes in place — at minimum flush/fsync around header updates if crash safety matters. Take `session.lock` with the snowman byte and an OS lock before opening the world. For a first version single-threaded chunk I/O is fine; make the region API thread-safe later.

11. **Keep an eye on dependencies not yet verified for Blood.** Zlib (raw deflate via `zlib` C library or Blood stdlib), gzip header parsing, LZ4 block framing (lz4-java variant), and modified UTF-8 are the external/edge pieces. If Blood's stdlib has zlib but not LZ4 (or vice versa), make compression codecs pluggable and support at least schemes 2 and 3 for writing; scheme 4/127 can be read-only or implemented only once a library is proven. At compression time, default to zlib for maximum vanilla compatibility (server.properties parity).

12. **Explicitly out of scope for v1** (record as TODO): implementing DFU-compatible upgrades for pre-1.18 worlds; LZ4 writing until codec verified; custom compression 127; SectorFile; region header recalculation; worldgen proto-chunk statuses beyond preserving them faithfully; `UpgradeData` semantics. Preserve unknown/opaque fields (structures, UpgradeData, blending/retrogen, extra section keys) when round-tripping so vanilla does not lose state.