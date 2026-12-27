# light

The vanilla 26.4.1 light engine: a port of `LightEngine`, `BlockLightEngine`, `SkyLightEngine`, `LayerLightSectionStorage`, `ChunkSkyLightSources` and the task batches of `ThreadedLevelLightEngine`.

## Public API

- `Engine`: the engine of one dimension. `light.Table` gives the per-state light data.
- Trait `World`: block access for the engine. `world.Level` implements it (`world.blood`).
- `Engine.on_block_changed`, `Engine.run`: queue changes and run them as the server does each tick.
- `Engine.packet_data`, `Engine.take_changed_sections`: light masks and arrays for chunk and light update packets.

## Decisions

- Keys use vanilla's packed `BlockPos` and `SectionPos` layout, so the order of queues and maps is the same as in vanilla.
- Golden tests light the saved vanilla worlds from nothing and compare with vanilla's saved light. They skip when `~/.cache/coagulate` does not have the worlds.

## Known gaps

- None known. The server does not call the engine yet (see the server integration in `pkg/blocks`).
