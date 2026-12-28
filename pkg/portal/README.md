# portal

Portal travel between the levels, as vanilla 26.4.1 does it: nether portals, End portals and End gateways, and the End fight state. It is a game system (layer 4, after `entity`). It changes a `world.Level` through `blocks.Context`; the server (`server/game/dimensions.blood`) owns the levels and moves the entities.

## Contents

| File | Contents |
|---|---|
| `border.blood` | `Border`: the world border checks and clamping that portal travel uses (vanilla `WorldBorder`) |
| `dimension_facts.blood` | `facts(dimension_type)`: coordinate scale and logical height from the vanilla data; `teleportation_scale` |
| `rectangle.blood` | `largest_rectangle`: vanilla `BlockUtil.getLargestRectangleAround` with the same-state test; `loaded_block`: a read that never makes a template chunk |
| `exit.blood` | `closest_portal` (the choice among nether portal points of interest; `Search.Unloaded` when a candidate's chunk is not loaded), `relative_position` and `exit_target` (vanilla `PortalShape.getRelativePosition` and `NetherPortalBlock.createDimensionTransition`), `horizontal_axis` |
| `processor.blood` | `enter`, `tick`, `Processor`: vanilla `Entity.setAsInsidePortal`, `Entity.handlePortal` and `PortalProcessor` (portal time, decay, cooldown); `transition_time` (the two nether portal delay game rules for players), `dimension_changing_delay`, `TickState`, `User` |
| `end.blood` | `end_arrival`, `end_exit` (an entity that is no player leaving the End) and `create_end_platform`: vanilla `EndPortalBlock.getPortalDestination` into the End and `EndPlatformFeature.createEndPlatform` |
| `dragon_fight.blood` | `FightState` (vanilla `EnderDragonFight` saved fields, read and written as its CODEC), `RespawnStage`, `init_gateways` (the seeded gateway order), `next_gateway` and `gateway_position` (`spawnNewGateway`) |
| `gateway.blood` | `tentative_exit_xz`, `valid_spawn_in_chunk`, `tallest_block`, `gateway_exit_position`, `chunk_is_empty`: vanilla `TheEndGatewayBlockEntity` exit search (loaded chunks only) |
| `forcer.blood` | `create_portal`: vanilla `PortalForcer.createPortal` (spiral search, frame or fallback platform); `portal_chunk_box`: the chunks it reads and writes (-17 to +18 blocks along the portal axis, -17 to +17 across), which must be in the level; `spiral_columns`, `motion_blocking_height` |

## Status

Started. Done: the creation of a new nether portal, the choice of an existing exit portal (the caller gives the points of interest in the square, radius 16 or 128) and the exit position before the collision-free adjustment. Done also: the entry timing and cooldown. Done also: the End arrival and platform. Done also: the End fight's saved state and the gateway order and positions. Done also: the exit from the End for entities that are no player. Done also: the End gateway exit search. Next: placing the exit gateway and the End island (with worldgen) and the teleport itself (TheEndGatewayBlockEntity), the fight's tick with the dragon code. The specification with source references is in the codegen lead's notes (`~/.cache/coagulate/scratch/codegen/dimension-spec.md`, not in Git).

## Tests

`forcer_tests.blood`: the spiral order and size, the dimension facts, the border, a new portal on a floor and on a fallback platform, the chunk box, no portal and no writes when a chunk of the box is missing, and an obstruction across a chunk boundary. Parity against vanilla is in `harness/scenarios/suite/dimensions/` and needs the level split in the server.

## Loaded chunks

Vanilla loads every chunk that portal travel reads. Here the server must load them first: `create_portal` needs every chunk of `portal_chunk_box`, and `closest_portal`, `largest_rectangle` and `exit_target` read only loaded chunks. They never call `Level.ensure`, so a level template cannot stand in for an unloaded saved chunk; they report the missing data (`None` or `Search.Unloaded`) instead.
