# portal

Portal travel between the levels, as vanilla 26.4.1 does it: nether portals, End portals and End gateways, and the End fight state. It is a game system (layer 4, after `entity`). It changes a `world.Level` through `blocks.Context`; the server (`server/game/dimensions.blood`) owns the levels and moves the entities.

## Contents

| File | Contents |
|---|---|
| `border.blood` | `Border`: the world border checks and clamping that portal travel uses (vanilla `WorldBorder`) |
| `dimension_facts.blood` | `facts(dimension_type)`: coordinate scale and logical height from the vanilla data; `teleportation_scale` |
| `rectangle.blood` | `largest_rectangle`: vanilla `BlockUtil.getLargestRectangleAround` with the same-state test |
| `exit.blood` | `closest_portal` (the choice among nether portal points of interest), `relative_position` and `exit_target` (vanilla `PortalShape.getRelativePosition` and `NetherPortalBlock.createDimensionTransition`), `horizontal_axis` |
| `forcer.blood` | `create_portal`: vanilla `PortalForcer.createPortal` (spiral search, frame or fallback platform); `portal_chunk_box`: the chunks it reads and writes (-17 to +18 blocks along the portal axis, -17 to +17 across), which must be in the level; `spiral_columns`, `motion_blocking_height` |

## Status

Started. Done: the creation of a new nether portal, the choice of an existing exit portal (the caller gives the points of interest in the square, radius 16 or 128) and the exit position before the collision-free adjustment. Next: the entry timing and cooldown, End portals and the platform, End gateways, the End fight state. The specification with source references is in the codegen lead's notes (`~/.cache/coagulate/scratch/codegen/dimension-spec.md`, not in Git).

## Tests

`forcer_tests.blood`: the spiral order and size, the dimension facts, the border, a new portal on a floor and on a fallback platform, the chunk box, no portal and no writes when a chunk of the box is missing, and an obstruction across a chunk boundary. Parity against vanilla is in `harness/scenarios/suite/dimensions/` and needs the level split in the server.
