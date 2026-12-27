# blocks

Block behaviour of the vanilla 26.4.1 server: `Level.setBlock` and its update flow, neighbour and shape updates, redstone, fluids, pistons, block events, block entity tickers for moving pistons, and the block side of the commands `/setblock` and `/fill`.

## Public API

- `Context.vanilla(dimension, seed)`: one context for each dimension. It owns the light engine (`cx.light`, see `pkg/light`).
- Block changes: `cx.set(mut level, x, y, z, state, flags)`, `cx.set_block(..., flags, limit)`, `cx.destroy_block`, `cx.remove_block`. Use these instead of `world.Level.set_block` in game logic.
- Commands: `cx.setblock_command`, `cx.fill_command`, `named_properties`.
- Player actions: `cx.use_without_item`, `cx.gate_use` (needs the player facing), `cx.note_attack`, `cx.hook_placed`, `cx.ice_player_destroyed`.
- Entity hooks: `cx.plate_entity_inside`, `cx.tripwire_entity_inside`, `cx.detector_rail_entity_inside`, `cx.farmland_fall_on`.
- Tick, in the order of `ServerLevel.tick`: `cx.run_block_ticks`, `cx.run_fluid_ticks`, then for each ticking chunk `cx.random_tick_chunk` (after the precipitation part), `cx.run_block_events`, then after the entities `cx.tick_block_entities(mut level, runs)`, then `cx.light.run(level)`.
- Level state that the server sets: `cx.sky_darken`, `cx.difficulty`, `cx.fire_spread_radius`, `cx.fast_lava`, `cx.water_source_conversion`, `cx.lava_source_conversion`.
- Side effects that other packages own go through the service `Host` (drops, game events, entity queries, block event packets, piston entity movement). `Host.Quiet` does nothing.

## Decisions

- Each file ports a vanilla class or a small group of classes. Doc comments name the vanilla method.
- Java hash order is kept where vanilla iterates a `HashSet` or `HashMap` of positions (redstone wire updates, piston `deleteAfterMove`).
- Per-state data comes from `pkg/vanilla` (`Data.from_vanilla`).
- Differential tests: `tools/oracles/blocks/run_scenarios.py` runs the scenarios in `tools/oracles/blocks/scenarios/` on a private vanilla server and saves region files to `~/.cache/coagulate/blocks-traces`. `lab_tests.blood` replays them and compares every block. It skips scenarios with no trace.

## Known gaps

- Not ported yet: droppers, dispensers, hoppers, crafters, gravity blocks (falling block entities), brittle ice, nether portal blocks, sculk, and smaller blocks. Helpers are porting connection shapes (walls, fences, panes, stairs, chests) and vines, growing plants, dripleaf, dripstone, scaffolding, chorus, bamboo and coral.
- Placement states (`getStateForPlacement`), `playerWillDestroy`, explosions, bone meal.
- Weather: precipitation (snow and ice forming, cauldrons) is not ported.
- The collision shape of a moving piston comes from its block entity in vanilla. Here it is empty.
