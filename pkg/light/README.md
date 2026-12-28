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

## Known gaps

- The server must run the engine before it saves chunks and once per tick (`Engine.run`), so that the light of the last block changes is in the saved chunk. With that, the harness persistence scenario gives the same saved light as vanilla.
- Light update packets for changed sections (`take_changed_sections`) are not sent by the server yet.
