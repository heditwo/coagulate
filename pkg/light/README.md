# light

The vanilla 26.4.1 light engine: a port of `LightEngine`, `BlockLightEngine`, `SkyLightEngine`, `LayerLightSectionStorage`, `ChunkSkyLightSources` and the task batches of `ThreadedLevelLightEngine`.

## Public API

- `Engine`: the engine of one dimension. `light.Table` gives the per-state light data.
- Trait `World`: block access for the engine. `world.Level` implements it (`world.blood`).
- `Engine.on_block_changed`, `Engine.run`: queue changes and run them as the server does each tick.
- `Engine.packet_data`, `Engine.take_changed_sections`: light masks and arrays for chunk and light update packets.

## Decisions

- Keys use vanilla's packed `BlockPos` and `SectionPos` layout, so the order of queues and maps is the same as in vanilla.
- Horizontal coordinates wrap at the int limits, as Java int arithmetic does. A chunk past `±2^31 / 16` still lights.
- A chunk loaded with light already on keeps the queued section arrays. The engine does not light that chunk again.
- Golden tests light the saved vanilla worlds from nothing and compare with vanilla's saved light. They skip when `~/.cache/coagulate` does not have the worlds.

## Proof against vanilla

- Golden tests light saved vanilla worlds from nothing and compare every light section with the saved light: the lab worlds and the harness captures light-torch, light-water, light-slab-glass, light-overhang, light-border, light-two-sources, light-view-edge and light-reload. Worlds that end with a removal compare light values only. A fresh lighting does not make the all-zero arrays that vanilla keeps after a removal.
- A golden test lights the vanilla oracle worlds of the worldgen lead (normal and amplified generated terrain) in the Overworld, the Nether and the End, and compares the light values. A missing saved sky array means the bottom slice of the saved array above it, or full sky light at the top.
- A golden test removes the torch of light-torch through the engine and compares with light-torch-removed, including which arrays exist.
- Harness runs show light_update packets with the same bytes as vanilla. Vanilla does not repeat the order of several light_update packets in one tick.

## Known gaps

- Light on load after a restart is not proven: the server generates the saved chunk again (board #1603).
- The server sends a chunk's block changes one tick before its light_update. Vanilla sends the light_update first, then the block changes of that chunk, in the same tick (board #1642).
- Vanilla does not save a chunk for 10 seconds after an earlier point; the server can save a chunk at once (board #1616). This changes which empty light arrays are saved.
- Light during noise world generation waits for normal worlds in worldgen.
