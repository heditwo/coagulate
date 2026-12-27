# 16 — Server tick loop and game logic correctness

*Research date: 26 December 2026. Scope: the Java Edition game-logic behaviour that Coagulate must reproduce or deliberately change: tick-phase order, scheduled ticks, block updates, redstone, entity physics and movement validation, mob AI, random ticks, lighting, and the community's verification and regression-test assets. Version anchor: Minecraft Java Edition **26.3**, the version documented by MinecraftDocs and targeted by Tickwright; Carpet lists 26.3 and 26.4 support as of December 2026. Claims marked **[unverified]** are my inference or could not be checked against a primary source.*

## Summary

Minecraft's tick is not "run every entity and block once per 50 ms". It is a specific pipeline of named phases, and most technical-Minecraft behaviour depends on the order inside and between those phases. Changing the order while keeping the operations identical changes observable results: which piston wins, whether a repeater stretches a pulse, whether a wire updates at all, and which tick a client sees a block change.

The most important findings for Coagulate:

- In 26.3, a server tick drains client packets first, then ticks each dimension in order (Overworld, Nether, End, custom), then runs the connection/player tick and sends queued chunks. Within a dimension, block ticks run before fluid ticks; chunk work (spawning, random ticks, block-change broadcast, entity tracking) runs before block events; block events run before entities; block entities run after entities. Block changes and entity movements produced during the entity/block-entity phases reach clients one tick later.
- Scheduled ticks are per-chunk priority queues with a per-level index. They deduplicate on **(block or fluid type, position)** alone: a second booking for the same pair is silently dropped, even if it is due sooner. A booked tick cannot be cancelled; execution re-checks that the same block or fluid is still at the position. Priority and FIFO sub-order only break ties among ticks already due in the same tick. Each type has a 65,536-tick budget per dimension per tick. Saved ticks store a relative delay, and ticks loaded from disk sort ahead of new ticks at the same time and priority.
- Block updates are synchronous and depth-first. Neighbour-change (NC) updates visit west, east, down, up, north, south; shape/PP updates visit west, east, north, south, down, up; signal reads visit down, up, north, south, west, east. The modern updater is an explicit stack with a request cap (default 1,000,000), not Java recursion; shape updates carry a 512-hop depth budget. Redstone dust, by default, is still a recursive neighbour-update cascade (42 neighbour updates per changed wire) whose order is location-dependent. An Experimental Redstone feature flag provides a non-locational evaluator, but it is not the default.
- Quasi-connectivity is a narrow, block-specific rule for pistons, dispensers and droppers. It can put a piston into a powered-but-not-extended (BUD) state, which only resolves when an NC update arrives. Pistons queue block events, which are drained later in the same tick only if queued before the block-event phase; events from entities and block entities wait for the next tick.
- Player position is client-authoritative inside a checks-and-rubber-band envelope. The server also simulates the player every tick, after the level tick, then throws away the resulting position and keeps velocity and non-positional state. Mobs and ordinary non-player entities are server-authoritative; clients interpolate and replay them. Any stricter anti-cheat prediction is a deviation from vanilla.
- Random ticks are stochastic and per 16×16×16 section. Lighting in 26.3 has no tick phase of its own: the server light engine queues work and runs it off-thread when the main thread has spare time, then publishes immutable section maps. Gameplay uses server light levels; rendering uses the client engine.

The technical community verifies behaviour mainly by controlled experiment, decompile-based documentation and reproducible test worlds, not by a single conformance specification. Carpet provides tick control, fake players, counters and the Scarpet scripting language; SciCraft-scale worlds provide realistic workloads, not clean oracles; GameTest is Mojang's official harness; newer projects such as Tickwright capture tick-phase-tagged traces from a real 26.3 server and compare implementations event by event. Tickwright's fixture and trace format is the best available template for Coagulate's regression strategy. There is no published, comprehensive, version-pinned community conformance suite, so Coagulate must build one around a pinned vanilla oracle.

## Key findings

### 1. Version anchor and evidence quality

The current Java line at the research date is the 26.x line. Carpet's Modrinth project lists 26.3 and 26.4.x game versions with an update on 19 December 2026 ([Modrinth, Carpet](https://modrinth.com/mod/carpet)); MinecraftDocs states that every page is verified against the 26.3 decompile ([MinecraftDocs index](https://minecraftdocs.dev/llms.txt)); Tickwright targets 26.3 ([Tickwright README](https://github.com/httptim/tickwright)).

Evidence quality varies and version drift is real:

- **MinecraftDocs** (Alexander Fraser) is secondary but source-level, names classes and methods, and was fact-checked against a 26.3 decompile. It is the most precise freely readable account of the current tick pipeline used here.
- **The Minecraft Wiki snapshot** used for this report is a November 2025 mirror. It describes 1.21-era behaviour in places and differs from 26.3: for example, it still lists player packets near the end of the tick, whereas 26.3 drains queued packets before the server tick. Wiki pages are used here for definitions, historical context and stable mechanics, not for 26.3 ordering.
- **Technical Minecraft Wiki (techmcdocs)** and **GTMC's techmc.wiki** are written by technical players. They are excellent for concepts, terminology and test ideas. Some timing claims conflict with the 26.3 docs or with each other (notably block-event queue ordering; see Section 4.5 and Open questions).
- **Videos and world downloads** are demonstrations, not specifications. They often omit version, licence and expected outputs.

The target version should be explicit in every test and document. "Vanilla 26.3" and "vanilla 1.21.4" are different specifications.

### 2. The tick is a pipeline of named phases

Minecraft targets 20 ticks per second, 50 ms per tick. A server that overruns does not run extra ticks later to catch up indefinitely: 26.3 logs *Can't keep up* only after the backlog passes a threshold, then advances its deadline past the backlog, so the skipped ticks are lost and game time falls behind wall time ([MinecraftDocs, "The server tick"](https://minecraftdocs.dev/systems/server/server-tick)). Tick count, not wall time, is the clock for almost all game state.

At the top of the 26.3 loop, the server calls `runServer`, which invokes `processPacketsAndTick`: queued client packets are handled **before** `tickServer`. The important sub-steps of `tickChildren` then run in this order ([MinecraftDocs, "The server tick"](https://minecraftdocs.dev/systems/server/server-tick)):

1. Suspend packet flushing for every player connection.
2. Run command functions tagged `tick` or `load`.
3. Advance server clocks; synchronise game time to clients every 20 ticks.
4. Tick each dimension in `MinecraftServer.getAllLevels` order — Overworld first.
5. Tick connections: each connection, then each playing client's own connection tick (keep-alive, packet throttles, the player's phase-2 tick).
6. Broadcast player latency info every 601 calls.
7. Tick debug subscribers, `GameTestTicker`, and server tickables (the tick-rate freeze gate applies; game tests also stop while frozen).
8. Send the next chunk batch to each player, then resume flushing.

After the tick, the event loop drains queued tasks and parks until the next deadline.

Inside a dimension, `ServerLevel.tick` is one ordered column. The 26.3 sequence below is the whole game-logic order; `ServerChunkCache.tick` expands into five internal steps ([MinecraftDocs, "The level tick"](https://minecraftdocs.dev/systems/server/server-level-tick)):

```mermaid
flowchart TD
    A["ServerLevel.tick for one dimension"] --> B["handlingTick = true; drop environment cache"]
    B --> C["WorldBorder.tick; advance weather"]
    C --> D["sleep check"]
    D --> E["update sky brightness"]
    E --> F["tickTime: Overworld only advances gameTime and /schedule queue"]
    F --> G["blockTicks: due block scheduled ticks, budget 65536"]
    G --> H["fluidTicks: due fluid scheduled ticks, budget 65536"]
    H --> I["raid tick"]
    I --> J["ServerChunkCache.tick"]
    J --> J1["purge stale tickets"]
    J1 --> J2["distance-manager updates"]
    J2 --> J3["chunk tick: spawning, random ticks, thunder, custom spawners"]
    J3 --> J4["broadcast changed blocks and light"]
    J4 --> J5["entity tracking; budgeted POI and chunk unloads"]
    J5 --> K["runBlockEvents: drain piston, note block, chest events"]
    K --> L["handlingTick = false; empty-time counter"]
    L --> M["EnderDragonFight.tick, End only"]
    M --> N["entity loop: checkDespawn, tick entity, then passengers"]
    N --> O["tick block entities"]
    O --> P["entity manager: load inbox, unload set"]
    P --> Q["debug synchronizers; random-state GC"]
```

*Sources: MinecraftDocs [server tick](https://minecraftdocs.dev/systems/server/server-tick), [level tick](https://minecraftdocs.dev/systems/server/server-level-tick), [scheduled ticks](https://minecraftdocs.dev/systems/world/scheduled-ticks).*

Consequences worth designing around:

- **Packets are early.** A movement packet or use-block packet is applied before the level ticks, so entities later in the same tick see the player where the packet put them. A command typed at the console is drained in the connection phase, after the level has broadcast block changes, so it behaves like a late write.
- **Broadcast is before entities.** `ServerChunkCache.broadcastChangedChunks` runs before entity tracking and long before the entity loop. A piston or command block changed during the tick is sent next tick; a command executed between ticks is sent in the next tick's broadcast.
- **Players are ticked twice.** Phase one, in the level's entity loop, is the world acting on the player (block-breaking timer, menu broadcast, attributes); it never reaches `Player.tick`. Phase two, in the connection tick after all dimensions, simulates the player and then snaps the position back to the last accepted value ([MinecraftDocs, "The two-phase tick"](https://minecraftdocs.dev/systems/player/the-two-phase-tick)).
- **Frozen does not mean idle.** With the tick-rate manager frozen, scheduled ticks, entity ticks, block events and block-entity tickers stop, but chunk loading, distance updates, block-change broadcast, entity tracking and the connection phase still run ([MinecraftDocs, "The level tick"](https://minecraftdocs.dev/systems/server/server-level-tick)). Tests must not assume "/tick freeze" produces a completely static server.

The November 2025 Minecraft Wiki gives the older, simpler public ordering — dimensions each do border, weather, time, sleep, scheduled block ticks, scheduled fluid ticks, raids, chunk load updates, mob spawning, ice/snow, random ticks, broadcast, POI, unload, block events, dragon, entities, block entities, packets ([Minecraft Wiki, Tick](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Tick)). Use it for orientation only if the target is 1.21.x.

### 3. Scheduled ticks are promises to a block type at a position

A scheduled tick has five pieces of data: the type (a block or a fluid), the position, the trigger tick (`gameTime + delay`), a priority, and a monotonically increasing sub-order for FIFO tie-breaking. Block ticks and fluid ticks live in two parallel queue families and never mix; `ServerLevel` owns one per-level scheduler for each ([MinecraftDocs, "Scheduled ticks"](https://minecraftdocs.dev/systems/world/scheduled-ticks); [Technical Minecraft Wiki, Tile Ticks](https://techmcdocs.github.io/pages/GameTick/TileTicks)).

**Booking and deduplication.**

- Each live chunk owns two containers, one for block ticks and one for fluid ticks. Each container is a priority queue plus a dedup set keyed by **(type, position)**. The identity hash ignores trigger tick, priority and sub-order.
- If a booking for the same type and position already exists, the new booking is dropped without a log entry, even if the new one is due sooner or has higher priority. This is not a reschedule.
- Blocks that can be booked repeatedly must therefore ask first. In 26.3, diodes and redstone torches consult `willTickThisTick` (already collected to run this tick); observers, targets, lightning rods, tripwires, sculk sensors, dried ghasts and speleothems consult `hasScheduledTick`.
- Fluids exploit the key: still water and flowing water are different fluid objects, so one tick of each can be queued at one position.
- A tick aimed at a chunk with no registered container (not loaded or not at full status) is logged in an IDE and dropped; it is not deferred.

**Draining.**

- Each level tick calls the block scheduler, then the fluid scheduler, each with a budget of **65,536** ticks per dimension per tick. Excess due ticks stay queued and run in later ticks.
- Collect examines due containers whose chunk is in the **block-ticking** range, whose ticking-chunk future has completed, and whose entities are loaded. A chunk that fails waits; its ticks are late, never lost.
- Due containers are drained in order of their heads: trigger tick, then priority (lower value first, from −3 to +3), then sub-order. Once ticks are already due, time no longer matters; priority and sub-order decide. Priorities are supplied by the block, not by the scheduler.
- Repeaters choose priorities by situation: `EXTREMELY_HIGH` (−3) when feeding another diode, `VERY_HIGH` (−2) to turn off, `HIGH` (−1) to turn on; comparators choose between `HIGH` and `NORMAL` (0) and always use delay 2; observers use `NORMAL`; most other blocks use `NORMAL` ([MinecraftDocs, "Diodes and the observer"](https://minecraftdocs.dev/systems/blocks/diodes-and-observers); [Minecraft Wiki, Tick](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Tick)).
- A tick booked during the run phase joins its queue after collect has finished, so even delay 0 waits for the next drain — with one exception: a block tick that books a delay-0 **fluid** tick is caught by the fluid drain later in the same level tick. The dedup slot is freed during collect, so a running tick can book its own successor (repeater arm-off, fluid continuation).
- Execution re-checks that the same block type or fluid is still at the position and calls its tick only if so. Nothing in normal gameplay cancels an individual scheduled tick. Breaking a repeater leaves its appointment in the queue; at its turn the type check fails and it does nothing. Wrong-type replacements behave the same way.
- `ServerLevel.tick` skips this whole section in a debug world and while frozen. `/tick step` runs it for the stepped ticks.

**Persistence and load.**

- Saved ticks store a **relative delay**, so a chunk that unloaded for 1,000 ticks does not fire a backlog of overdue ticks when it reloads; each tick fires the same delay after ticking resumes.
- On load, saved ticks sit in a pending list while pre-seeding the dedup set. When the chunk starts ticking they enter the queue with **negative sub-orders**, so every loaded tick sorts before anything newly booked at the same time and priority.
- Generation books ticks at delay zero into `ProtoChunkTicks`; at promotion they become pending real ticks and are due when the chunk starts ticking.

**Random ticks are a different mechanism.** They have no appointment, no type check and no queue entry. They visit a wider or narrower chunk set depending on version (Section 7).

These rules are unusually dense with easy-to-miss details, and they are directly testable. The biggest parity traps are: replacing a booking instead of dropping it, cancelling by position, letting a block tick scheduled during the run fire in the same tick, giving fluids nonzero priorities, older ticks losing to newer ones after reload, or counting the time a chunk spent unloaded.

### 4. Block updates, redstone, pistons and block events

#### 4.1 Three channels and three direction orders

"Block update" is not one mechanism. In 26.3 there are distinct channels with distinct orders and distinct purposes ([MinecraftDocs, "Signal and dust"](https://minecraftdocs.dev/systems/blocks/signal-and-dust); [MinecraftDocs, "Block interaction"](https://minecraftdocs.dev/systems/blocks/block-interaction); [GTMC, "Update Concepts"](https://techmc.wiki/en/articles/block-update/update-concepts)):

| Channel | Trigger | Direction order | What it does |
|---|---|---|---|
| **Neighbour change (NC)** | A write carrying `UPDATE_NEIGHBORS`, or explicit `updateNeighborsAt` | West, East, Down, Up, North, South | Calls `neighborChanged`; redstone components, BUD devices, rails, gravity blocks and observers-as-neighbours respond. This is the "redstone update". |
| **Shape / post-placement (PP)** | Most state-changing writes without `UPDATE_KNOWN_SHAPE` | West, East, North, South, Down, Up | Calls `updateShape` so fences, walls, doors, torches and observers react to a neighbour's state. Observers listen **only** to shape updates, which is why they see a hand-opened door that emits no NC update. |
| **Comparator update** | Item counts, composters, cauldrons, hoppers, item frames, etc. | Specific comparator neighbourhood | Updates comparators without a general NC fan-out; can pass through one solid block. |
| **Signal read** (not an update) | Any `getSignal` query | Down, Up, North, South, West, East | Reads the strongest input; numeric reads stop early at 15, the boolean has-signal read stops at the first positive value. |

The three orders are independent. A rewrite that uses one "neighbour order" for everything will get some redstone right and break other redstone. The Wiki's older description confirms the NC order (west, east, down, up, north, south) and the shape order (west, east, north, south, down, up) ([Minecraft Wiki, Block update](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Block_update); [MinecraftDocs, "Signal and dust"](https://minecraftdocs.dev/systems/blocks/signal-and-dust)).

Block writes carry flag bits that choose which channels run. A normal `setBlockAndUpdate` uses `UPDATE_NEIGHBORS | UPDATE_CLIENTS` (3); a door write uses 10 (clients plus immediate, **no** neighbour update); repeater and observer ticks write with clients only (2) and send their outgoing notification by hand; piston placeholders use 324 (skip side effects, moved by piston, invisible, **no** clients bit) and are completed by a client-side re-run of the piston code from a block-event packet ([MinecraftDocs, "Pistons and block events"](https://minecraftdocs.dev/systems/blocks/pistons-and-block-events); [MinecraftDocs, block update flags](https://minecraftdocs.dev/reference/block-update-flags)). Flags are game logic, not an optimisation detail.

#### 4.2 The modern neighbour updater is an explicit depth-first stack with a cap

A 1.19 rewrite replaced recursive Java calls for NC updates with an explicit updater (`CollectingNeighborUpdater`). The 26.3 account ([MinecraftDocs, "Block interaction"](https://minecraftdocs.dev/systems/blocks/block-interaction); [Technical Minecraft Wiki, Update Suppression](https://techmcdocs.github.io/pages/BugsAndExploits/UpdateSuppression)):

- A top-level update push starts a stack. Requests made from inside a running handler are pushed above the current entry's remaining siblings, so processing is **depth-first**: a child cascade fully finishes before the parent's next direction.
- The counter is per **request**, not per depth and not per block touched. A multi-neighbour request counts once even though it expands to up to six calls.
- The cap is the `max-chained-neighbor-updates` entry in `server.properties`, default **1,000,000**, with the integrated server hard-coded to the same value. Beyond it, further requests are dropped after one logged error line. The count is per top-level cascade.
- Shape updates still carry a separate recursion limit, `UPDATE_LIMIT` = **512**, decremented by one per shape hop. This bounds chained block-write depth, not the NC request count.
- The old "update suppression" technique relied on a `StackOverflowError` being swallowed inside a player-triggered update. Since 1.19 that specific mechanism is gone. The modern edge case is **update skipping** at the 1,000,000-request cap, which can still create illegal states such as unsupported blocks or sliced portals ([Technical Minecraft Wiki, Update Suppression](https://techmcdocs.github.io/pages/BugsAndExploits/UpdateSuppression)).
- Pre-1.19 worlds and videos may depend on true stack-overflow suppression. That is a different target; do not assume one implementation covers both.

The 26.3 docs describe the cap as silently dropping further requests after a logged error; the older Technical Minecraft Wiki describes all already-scheduled updates still being sent, with propagation stopping beyond the cap ([techmcdocs](https://techmcdocs.github.io/pages/BugsAndExploits/UpdateSuppression)). The exact observable result at the boundary is an open question; a trace test should settle it.

#### 4.3 Redstone dust is still recursive by default

Redstone dust has no scheduler and no network graph in the default evaluator. On an NC update it calculates its target strength from neighbouring blocks and wires, compares it with its stored `POWER`, and if unchanged stops silently. If changed, it writes the new power with `UPDATE_CLIENTS` only, then hand-issues seven `updateNeighborsAt` calls (its own position and all six neighbours). Each of those visits six neighbours, so **one changed wire costs 42 neighbour updates**, and wires among those neighbours re-enter the same calculation ([MinecraftDocs, "Signal and dust"](https://minecraftdocs.dev/systems/blocks/signal-and-dust)).

The recursion terminates on **value**, not distance. A wire going dark passes through intermediate values, so a line can re-enter every wire many times in one cascade. The seven fan-out positions come from a hash set, so the order is location-dependent — a technical-Minecraft fact, not a footnote. The final client packet shows only the settled state because it is built later from the world.

Two other details matter for parity:

- A conducting block offers the maximum of its own weak signal and the strongest direct signal pushed into it. Dust asking for block power temporarily flips a global flag so no dust counts as a source while that calculation runs.
- The optional **Experimental Redstone** evaluator walks the connected wire network in two phases (all decreases to zero first, then increases), issues one write per changed wire and is non-locational. It is enabled by a feature flag / experimental data pack, not by default ([MinecraftDocs, "Signal and dust"](https://minecraftdocs.dev/systems/blocks/signal-and-dust); [Minecraft Wiki, Redstone Experiments](https://minecraft.wiki/w/Redstone_Experiments)). Alternate Current is a third-party server mod with a similar non-locational algorithm; its own README and Paper's merge notes state that changing wire update order breaks location-dependent vanilla contraptions ([Alternate Current README](https://github.com/SpaceWalkerRS/alternate-current); [Paper PR #7701](https://github.com/PaperMC/Paper/pull/7701)).

For Coagulate this is a product decision, not only an implementation detail: default dust ordering is chaotic and coordinate-dependent, while a deterministic network evaluator is faster and cleaner but not vanilla-compatible. Supporting only the clean version by default would exclude a large class of technical builds.

Dust also has output and connection rules that are easy to get wrong: dust never powers the block above it, always powers the block below, and powers horizontally only through a side its connection state says it points toward; the connection-state completion pass (no north/south connection forces west/east sides, and vice versa) means a wire can visually and electrically point into a non-conductor such as a piston ([MinecraftDocs, "Signal and dust"](https://minecraftdocs.dev/systems/blocks/signal-and-dust)).

#### 4.4 Repeaters, comparators, observers and torch burnout

- **Repeaters** schedule a turn on the neighbour channel, delay 2/4/6/8 game ticks. If they are off when their tick runs, they turn on regardless of whether the input is still present, then book their own turn-off at `VERY_HIGH` priority. Short pulses are therefore extended to the repeater delay. A repeater's output notifies the block in front and its neighbours; it does not write into the target. Side locking comes from shape updates as well as NC updates.
- **Comparators** always use delay 2; output logic is: side > front gives 0 in both modes; otherwise compare outputs front, subtract outputs front − side. Container and special-block analog output, and the "look one block further through a conductor" rule, are part of the contract ([MinecraftDocs, "Diodes and the observer"](https://minecraftdocs.dev/systems/blocks/diodes-and-observers)).
- **Observers** start a 2-tick appointment from a shape update on their face, write their powered state with clients-only flags, and notify the block in front manually. They do not listen for NC updates as such.
- **Redstone torches** track toggles in a per-level weak map. A torch that toggles eight times within 60 ticks burns out and cannot relight for 160 ticks ([MinecraftDocs, "Signal and dust"](https://minecraftdocs.dev/systems/blocks/signal-and-dust)).

The exact tick delays of all scheduled-tick components (repeaters 2–8, comparators 2, observers 2, torches 2, dispensers/droppers 4, buttons 20/30, pressure plates 20/30/10, tripwire 10, sand/anvil/concrete 2, leaves 1, etc.) are listed in the Technical Minecraft Wiki ([Tile Ticks](https://techmcdocs.github.io/pages/GameTick/TileTicks)). Treat these as data to encode and test, not constants scattered through code.

#### 4.5 Block events and pistons

Pistons, note blocks and several block-entity animations use **block events** (position, block, type, data). The 26.3 mechanics ([MinecraftDocs, "Pistons and block events"](https://minecraftdocs.dev/systems/blocks/pistons-and-block-events)):

- A piston's `checkIfExtend` first runs a dry-run structure resolve. If the push is possible it queues an extend or retract block event instead of moving anything.
- `ServerLevel.runBlockEvents` drains the event set in the block-event phase, after chunk work and before entities. It re-checks that the block at the position is still the event's block, and drains until no event remains.
- **Same tick:** events queued by a packet handler (handled before the level tick), by a scheduled tick (block ticks run before block events), or by another block event during the drain. **Next tick:** events queued by an entity or a block entity, because those phases run after block events. Events in chunks outside the block-ticking range are re-queued for a later tick, not dropped.
- A piston re-checks its power when the event runs. A pulse that has already ended by then produces nothing. Extensions/retractions then write moving-piston placeholders with flags that do not notify clients; the client re-runs the piston code from one `ClientboundBlockEventPacket` sent to players within 64 blocks. Moving-piston block entities advance the motion over the next two block-entity ticks and land on the third server tick.
- Retracting a sticky piston while its previous extension is still in flight is a distinct "drop" case (no pull-back). The `handlingTick` flag is part of that decision. This is the mechanism behind players seeing sticky pistons "spit out" blocks.

**Conflict to resolve by experiment:** MinecraftDocs and the older Technical Minecraft Wiki describe `blockEvents` as a linked hash set whose iteration order depends on position/block/type/data hashes, making block-event order locational. GTMC's newer *Block Events* article describes a FIFO queue with breadth-first generations and a "block event delay" phenomenon ([techmc.wiki, Block Events](https://techmc.wiki/en/articles/micro-timing/block-events)). Both cannot be exact for the same version. A piston-array trace on the pinned vanilla server is needed before encoding this one.

#### 4.6 Quasi-connectivity is a short list of block-specific quirks

Quasi-connectivity (QC) lets a piston, dispenser or dropper be activated by power that would activate the space **above** it, regardless of what is actually above. It is not a general redstone rule; crafters, doors and other mechanism blocks do not share it ([Minecraft Wiki, Quasi-connectivity](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Tutorial:Quasi-connectivity); [MinecraftDocs, "Pistons and block events"](https://minecraftdocs.dev/systems/blocks/pistons-and-block-events)).

In 26.3 the piston check is two loops: read signals at all six neighbours except the facing side, then, only if none answered, read the five neighbours of the position directly above the piston, skipping down. The "signal at my own position looking down" call between the loops can never return true. Dispensers and droppers duplicate the reach-up check; no other block except doors (where the position above is the door's own upper half) does.

Practical consequences:

- QC can **power** a piston without giving it an NC update, leaving it in a BUD state. Nothing happens until some NC update reaches it, at which point it extends if still QC-powered. This is why a "budded" piston is both a detector and a source of surprising timing.
- Components within two blocks' taxicab distance can deliver an immediate update, giving "immediate QC activation"; farther sources leave it BUDded until another update arrives.
- The QC checks are duplicated in piston and dispenser/dropper code, not provided by a reusable "isPowered" helper. In a rewrite, model QC as a capability/property of those block behaviours and test it explicitly across all six orientations.

### 5. Entities, physics and movement validation

#### 5.1 Who owns motion

The vanilla split is stated most clearly by MinecraftDocs ([Authority](https://minecraftdocs.dev/systems/entities/authority)):

| Entity case | Authoritative side for position | What the other side does |
|---|---|---|
| Tracked mob | Server | Client runs no collision, gravity or friction; it replays/interpolates server positions and stands still when interpolation runs out. |
| Player | Client | Server accepts reported movement unless a check fails; it also runs the full physics simulation every tick and discards the resulting position. |
| Steered boat / controlled vehicle | Client controlling passenger | Server accepts the vehicle movement packet under a cut-down check; client sends the result. |
| Unsteered vehicle, projectiles, items, TNT, falling blocks | Server | Client renders and may run client-side movement for some types; server decides. |

So "the server is authoritative" is false for players, and "the client simulates what it sees" is false for mobs. Both errors lead to wrong movement code and wrong tests.

For players, the server keeps the **velocity** from its discarded simulation (used as the expected-velocity allowance in the speed check), and keeps non-positional results of the tick: fall damage via the packet path, hunger, effects, burning, drowning, block-breaking progress, menus and last-sent diffs ([MinecraftDocs, "The two-phase tick"](https://minecraftdocs.dev/systems/player/the-two-phase-tick)).

#### 5.2 Server-side physics in one tick

For a server-simulated living entity, movement is built and applied in this order ([MinecraftDocs, "Movement and collision"](https://minecraftdocs.dev/systems/entities/movement-and-collision)):

1. Base tick refreshes fluid interaction, fire, portals, fall-distance-adjacent state.
2. AI and controls produce forward/strafe inputs; travel chooses fluid, elytra or air movement.
3. `Entity.moveRelative` turns inputs into an acceleration added to the delta; non-finite deltas are discarded.
4. `Entity.move` resolves the delta against collision shapes, then commits the position and computes `horizontalCollision`, `verticalCollision`, `verticalCollisionBelow`, `onGround`, supporting block, fall distance and fall damage.
5. After the move, air travel subtracts gravity (0.08 default), then applies drag: horizontal velocity multiplied by block friction × 0.91 (air friction 1.0), vertical by 0.98, with attribute modifiers. This means the delta moved this tick was built with the previous tick's gravity.
6. Inside-block effects, step sounds, block speed factors, block-entity-like interactions, then entity pushing close the tick.

Collision details that commonly cause parity bugs:

- Collision uses block **collision shapes**, not selection shapes. A fence is 1.5 blocks tall for collision; a slab's shape is not a full block.
- Resolution is swept, axis by axis: **Y first, then the larger horizontal component, then the smaller**. Step-up is attempted only if the entity has horizontal collision, is on ground and has a positive step height. The engine collects candidate step heights within `stepHeight` from shapes the box intersects, sorts ascending, and retries the whole resolve at each until one yields more horizontal distance than the flat attempt. It does not simply try "jump up by stepHeight".
- Most entities are not colliders: the base `canBeCollidedWith` is false; boats, shulkers and happy ghasts are exceptions. Pushing uses a separate predicate.
- Missing chunks are treated as empty for collision and pathfinding; an entity at loaded-space edge falls through rather than blocking the tick.
- Inside-block effects are replayed over every swept segment, not sampled at the destination. Ignition, freezing and extinguishing are queued per step and applied in a fixed type order, so water touched in the same step always wins over fire in that step.
- Items use a different convention: gravity and drag are applied before the move, and downward velocity reverses at half strength on landing (items bounce). Do not assume one ordering for every entity.
- Piston moves clamp to ±0.51 blocks per tick on a single axis and have their own collision rules.
- Entity pushing is horizontal, scaled about 0.05, ignored below 0.01 blocks; entity cramming uses `MAX_ENTITY_CRAMMING` (default 24), applied on a one-in-four roll.

#### 5.3 Player movement validation is an envelope, not a simulation

`ServerboundMovePlayerPacket` handling has these 26.3 steps ([MinecraftDocs, "Input to movement"](https://minecraftdocs.dev/systems/player/input-to-movement)):

- **Before any level ticks**, the packet is handled.
- **Shape checks:** non-finite rotations or NaN coordinates disconnect; infinite coordinates are clamped to ±3×10⁷ horizontally and ±2×10⁷ vertically. A second position packet before the packet that closes the client tick (`ServerboundClientTickEndPacket`) disconnects.
- **Pending teleport:** while a teleport is awaiting acknowledgement, incoming positions are ignored (rotation is still taken); teleports are re-sent after more than 20 ticks. Moves made during that window are not replayed. A passenger's own movement packets only rotate and re-register chunks.
- **"Moved too quickly":** compares squared displacement from the last good position, minus expected velocity squared, against a budget of **100** per move packet (**300** while fall-flying), scaled by how many move packets arrived since the last tick. Above five packets, the count used is clamped to one, so flooding packets makes the allowance stricter, not looser. The check is skipped for the singleplayer host, during dimension change, when the world is frozen, when `playerMovementCheck` is off, or for elytra when `elytraMovementCheck` is off. Failure teleports the player back and stops processing.
- **Apply and residual check:** the accepted move is applied with `Entity.move(MoverType.PLAYER)`. If the residual between requested and allowed movement exceeds **0.0625** (in practice the horizontal residual; the vertical guard is dead code), or if the player ends inside a collider it was not previously inside, the server rubber-bands the player. Exemptions include sleeping, creative, spectator, no-physics and the post-impulse grace time after a mace/wind-charge/lunge impulse.
- **Accepted side effects:** the position change is committed; the server infers a jump when a grounded player reports leaving the ground while moving upward; fall damage is applied from the packet path; statistics use the reported delta; "known movement" is stored for later mechanics.
- **Floating kick:** separately in the connection tick, a player who is not falling and has only air around and just over half a block below is "floating". The budget is 80 ticks, stretched by lower gravity; it is suppressed by spectator, mayfly, allow-flight, levitation, elytra, riptide, sleeping, riding and dying. A vehicle has its own copy of the check.
- **Vehicles:** `ServerboundMoveVehiclePacket` has a cut-down copy of the same logic: flat squared budget 100, no elytra case, no game rule and no horizontal-collision flag.

This is the vanilla acceptance envelope. A server that predicts player movement and corrects every tiny divergence will reject behaviour vanilla accepts (and is much harder to keep compatible). A server that accepts every packet will miss the checks technical servers and anti-cheats expect. Coagulate should make the policy explicit and configurable, with vanilla 26.3 as the default compatibility profile.

### 6. Mob AI and pathfinding

AI runs only on the server. There are no futures, executors or worker threads in the AI/pathfinding code; both the goal system and pathfinding run inside `Mob.serverAiStep` on the server thread ([MinecraftDocs, "AI: goals and brains"](https://minecraftdocs.dev/systems/entities/ai-goals-and-brains); [MinecraftDocs, "Pathfinding"](https://minecraftdocs.dev/systems/entities/pathfinding)).

**Goal selector (most mobs).**

- A mob has two selectors (goal and target), each an insertion-ordered set of wrapped goals plus a per-flag owner table.
- Goals declare flags (move, look, jump, target, etc.); lower priority number wins a contested flag; non-interruptible incumbents keep their flags.
- `Goal.canUse` is asked every **other** tick, staggered by `tickCount + id`, except on a mob's first tick. On off ticks only goals that request per-tick updates are ticked, and no goal is stopped. The full pass cleans up goals that should stop, drops locks, starts eligible new goals, then ticks running survivors.
- Control flags and leashing are refreshed on the same selector; `Mob.updateControlFlags` runs every five ticks.

**Brain (villagers and about 20 mob classes).**

- Memories, sensors, activities and behaviours replace goals. Sensors scan at their own rates (default 20 ticks, some 200 or 40) and write memories. The active activity can be driven by a data-pack timeline through the environment-attribute system, evaluated at the mob's position and the current time.
- Each tick runs a fixed four-phase sequence: forget expired memories, tick sensors, update activity from schedule, then evaluate and tick behaviours in priority order. Behaviour start conditions and memory requirements decide what runs; 52 of 115 memory types are saved.
- `Sensing` memoises line-of-sight for one tick and is cleared at the top of each mob tick. All brain mobs share six static targeting-condition objects that are re-ranged from each mob's follow-range attribute immediately before a scan — safe only because AI is strictly single-threaded.

**Pathfinding.**

- Searches use a snapshot of already-loaded chunks (`getChunkNow`); they never load a chunk and never block on one. Missing chunks read as air.
- A* is synchronous, bounded by a node budget (16 × follow range) and by a maximum path length (the larger of follow range and the mob's required path length). The heuristic is inflated by 1.5, so paths are greedy and not guaranteed shortest.
- A mob gives up through machinery, not absence of machinery: per-node timeouts scaled from distance and speed, three times over budget aborts the path, and a stuck check every 100 ticks compares actual progress with expected progress. Block changes can force a recompute, rate-limited to once per 20 game ticks.
- A mob that appears to "randomly" stop at a fence usually hit one of these budgets or a path-type cost. Path types have costs; negative cost means impassable. Lava, water, fences, doors and powder snow are classified per mob.

Testing implication: pathfinding is deterministic enough for golden tests if world snapshot, start/target, mob attributes and tie-breaking are controlled. Mob AI as a whole is not: sensor timing, random goals, line-of-sight and environment make exact-step goldens brittle. Test goals, brains and paths through component tests and outcome-based scenario tests.

### 7. Random ticks

Random ticks are the stochastic block updates (crop growth, leaf decay, ice/snow, fire spread, sapling growth, etc.). In 26.3 ([MinecraftDocs, "The level tick"](https://minecraftdocs.dev/systems/server/server-level-tick); [Minecraft Wiki, Tick](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Tick)):

- The level tick reads `randomTickSpeed` once (default **3**, minimum 0) and applies it per random-ticking 16×16×16 section. Each eligible section receives that many random positions per tick, drawn uniformly from 4096 with replacement. A single block can therefore be chosen multiple times in one tick.
- Only sections that report `isRandomlyTicking` are visited. This is a per-section counter maintained on block changes, so a solid-stone section costs nothing. A block state's own random-tick eligibility is baked when the block state is initialised, not checked per tick.
- For an eligible block, probability per tick is `randomTickSpeed / 4096`; at 3, one in 1,365.33 ticks, mean 68.27 seconds, matching the Wiki's figure. This is only the chance of being chosen; whether anything happens is the block's own random-tick logic.
- In 26.3 the random position comes from a dedicated linear congruential generator (`Level.randValue`), while the block's random-tick action uses the level's main RNG. Ice/snow precipitation rolls use the same `randomTickSpeed` value (three 1-in-48 rolls in 26.3). The 1.21-era Wiki instead describes a 1-in-16 weather roll per chunk; do not hard-code either without pinning the version.
- Random ticks visit only the **entity-ticking** chunk set. Scheduled ticks gate on the wider **block-ticking** set, so at the edge of simulation distance there is a ring where scheduled ticks fire but random ticks never do. In 1.21.5+ all fully loaded chunks can random tick regardless of an 8-chunk player radius; the exact loaded-chunk set still matters.
- Lava is random-ticked twice: once through `LiquidBlock.isRandomlyTicking` and again through `LavaFluid.randomTick`. Water is never random-ticked; all its motion is scheduled ticks.

Tests cannot assume one random tick per second, one block per chunk, or that random ticks occur only near players without pinning the version and simulation distance. Statistical tests need large samples or an injectable RNG; exact-position goldens must control RNG state and call order.

### 8. Lighting

Light has two 4-bit layers, sky and block, stored in nibble arrays per 16×16×16 section, plus `DataLayer` padding sections above and below the world ([MinecraftDocs, "Lighting"](https://minecraftdocs.dev/systems/world/lighting); [Minecraft Wiki, Light](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Light)).

**Levels and propagation.**

- Block light from a source of level E floods outward, losing `max(1, dampening)` per step. Dampening is 15 for a solid render, 0 for states that propagate skylight down (air, glass, etc.) and 1 by default, with leaves, tinted glass and similar blocks overriding. Shape occlusion prevents light crossing certain faces of slabs, stairs, pistons, farmland, lecterns and similar shaped blocks. A torch (14) reaches 13 blocks; level 1 is written but not propagated further.
- Sky light is 15 in a column open to the sky. Downward propagation through transparent blocks keeps 15; horizontal or upward propagation loses 1; sky light below 15 behaves like ordinary flood-fill light. Some blocks are sky-light filters (water, ice, cobweb, leaves, slime, honey, lava, shulker boxes and others) and reduce sky light by 1 without affecting block light.
- Sky propagation uses a per-column table of the lowest Y that still sees the sky (`ChunkSkyLightSources`), not the heightmaps. A block placed in the column repairs this table inline during the block write; that is the one piece of light work done on the server thread. Light sections with no stored data can inherit sky light by special rules, and newly created lower sections repeat the bottom slice of the section above instead of starting dark.
- **Gameplay light is not the rendered 15.** In the Overworld, internal sky light is derived from sky light plus time and weather: at sky light 15, noon clear is 15, rain 12, thunder 10, midnight 4; a lower sky light subtracts `15 − s`. Internal light is `max(internal sky light, block light)` in the Overworld and block light only in dimensions without sky light. Mob spawning and crop growth also read internal light. Render brightness uses a separate time/weather lightmap interpolation.

**Server engine in 26.3.**

- `LevelLightEngine` is a facade over separate block and sky engines. The server wraps it in `ThreadedLevelLightEngine`: every update becomes a PRE_UPDATE or POST_UPDATE task queued through `ChunkMap.lightTaskDispatcher`; nothing is computed in the block write itself.
- There is **no light thread and no light phase of the tick**. The light executor (a `ConsecutiveExecutor` borrowing shared pool threads) runs when the Server thread looks for idle work (after distance-graph work is empty), when chunks are unloaded, or when 1,000 queued tasks force a batch. The main thread never blocks on a light result.
- A batch processes up to 1,000 queued tasks. Within a batch: run `checkNode` on changed positions, propagate **decreases to empty**, then propagate **increases to empty**, then swap an immutable visible section map into place and run POST tasks. Readers never see a half-applied flood. The visible map is updated copy-on-write per touched section.
- Lighting a newly generated chunk happens in two stages during generation (`initializeLight`, then `lightChunk`); a chunk read from disk with `isLightOn` skips propagation. Lighting data is saved with the chunk.
- Changed light sections are recorded on the chunk holder and broadcast at the end of the chunk-source step. In 26.3 a `ClientboundLightUpdatePacket` goes only to players for whom this chunk lies on the **tracked border** and who therefore cannot derive the flood from blocks they already have; players in the middle of their view compute lighting locally from block updates. Chunk sends carry full light data. The client applies queued light updates per frame, not per tick.

**Implication for Coagulate.** If Coagulate keeps vanilla clients, it must reproduce the client-facing light contract (chunk light masks/data, border light updates) and the server-side internal light used by spawning and blocks. If Coagulate has its own client, the wire format can be simpler, but gameplay light still needs the time/weather-dependent internal sky light and shape/filter semantics. Off-thread execution is an implementation choice; correctness is defined by the eventual light values and saved state, not by matching wall-clock batch timing. Starlight's technical notes confirm that the 1.20+ vanilla light engine adopted most of Starlight's design, so Starlight is historical background rather than a current behavioural spec ([Starlight TECHNICAL_DETAILS.md](https://raw.githubusercontent.com/PaperMC/Starlight/fabric/TECHNICAL_DETAILS.md)).

### 9. How technical Minecraft communities verify vanilla behaviour

There is no single authoritative test suite. The community combines four practices: decompile reading, controlled in-world experiments, reproducible instrumentation, and long-duration farm runs. The following is what primary sources support.

**Carpet Mod** is a server-side Fabric mod whose rules default to vanilla behaviour and are opt-in ([Carpet README](https://github.com/gnembon/fabric-carpet); [Carpet wiki: Commands](https://github.com/gnembon/fabric-carpet/wiki/Commands); [Modrinth](https://modrinth.com/mod/carpet)). Its testing value comes from instrumentation, not from changing mechanics:

- Tick control: `/tick freeze`, `/tick step <ticks>`, `/tick warp <ticks>` (run as fast as possible, e.g. 72,000 ticks for an hour of game time), `/tick rate`, `/tick health` and `/tick entities` profiling. Vanilla 1.20.3+ now has its own `/tick` command with freeze, step and sprint; Carpet's warp and rule system remain its distinguishing features.
- `/player <name> ...` fake players that can use and attack blocks continuously, jump, ride, look at positions and perform scripted actions.
- `/log` subscribers for hoppers and item counters, mob caps, falling blocks, projectiles, TNT, pathfinding, packets and TPS/MSPT.
- **Scarpet**, an in-game scripting language with events, block/entity/inventory access, scheduled tasks, `without_updates`, tick counters and timer APIs, and the ability to load apps from the world's `scripts` directory. This is how technical players automate setup, input, assertions and measurement ([Scarpet wiki](https://github.com/gnembon/fabric-carpet/wiki/Scarpet); [Scarpet API](https://github.com/gnembon/fabric-carpet/blob/master/docs/scarpet/Full.md)).

Carpet's stated purpose is to let farms be tested "over several hours in only a few minutes" and measured with hopper counters and logs. It is a test *instrument* running inside vanilla mechanics, not a specification or oracle: if Carpet is installed with non-default rules, it is no longer vanilla.

**SciCraft** is the best-known technical server in this tradition. Its public downloads are two large survival worlds, the *Peaceful Challenge World* (14.8 GiB decompressed) and *SciCraft Blitz* (5.8 GiB) ([SciCraft Downloads](https://download.scicraft.net/)). Carpet is widely described as the technical-server mod used by SciCraft and similar servers (for example a 2019 server advertisement: "which is what is used on the SciCraft server" [Minecraft Forum](https://www.minecraftforum.net/forums/servers-java-edition/pc-servers/2977720-1-14-4-technical-server-carpet-mod)); the exact internal testing workflow of SciCraft is not documented in a primary spec and is **[unverified]**. What can be verified is that SciCraft members publish world downloads, schematics and videos of individual contraptions and farms, and the public server worlds are full of large, interdependent machines. Those worlds are excellent soak and performance corpora, but they are not deterministic pass/fail tests: they contain years of player state, random ticks, mobs and version history.

**Redstone test worlds** exist in large numbers, usually as creative maps with a collection of contraptions (examples include Mumbo Jumbo-style "redstone testing world" downloads and Planet Minecraft test maps). They are showcases or personal test beds. Typically they do not pin a Minecraft version, do not include expected tick traces, and do not carry a clear licence. A few narrow ones are useful reference designs (for example t5gy5's piston-bolt transition world, linked from ilmango's 2018 video), but they are not regression suites. The general rule: **do not treat a showcase world as an oracle**.

The storage-tech community is an exception that has formalised part of the problem. Minecraft Storage Catalog publishes **Testing Guides** — versioned Litematica item sets used as standard inputs for storage-system tests. Examples: TG001 Hermitcraft item set (Seasons 8–10, up to 3.12 million items, with reduced sets), TG002 Glotz test sets (including a "Sci Mooshroom" leftover set and Wavetech sets), TG003 Quarry items, TG005 Nether digsort items, TG006 survival item sets ([TG001](https://storagecatalog.org/archives/TG001-Hermitcraft-Item-Set/), [TG002](https://storagecatalog.org/archives/TG002-Glotz-Test-Sets/), [TG003](https://storagecatalog.org/archives/TG003-Quarry-Items-Large-Test-Set/), [TG005](https://storagecatalog.org/archives/TG005-Nether-Digsort-Itemset/), [TG006](https://storagecatalog.org/archives/TG006-Survival-item-sets/)). These are still inputs, not oracles: a test must add invariants (item conservation, no loss/duplication, correct sorting) or compare against a reference run. They are directly relevant to hopper/dropper/container correctness.

**Mojang's GameTest framework** (Java Edition) is the official automated harness ([MinecraftDocs, "Game tests"](https://minecraftdocs.dev/systems/commands/game-tests); [Minecraft Wiki, GameTest](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/GameTest)):

- A test is a data-pack registry entry in `data/<namespace>/test_instance/`; its structure is a template, and its body is either a block-based test or a registered Java function. Environments (weather, difficulty, game rules, clocks, functions, all-of) are undo logs around a batch.
- **Block-based tests** need no Java: a start block emits redstone to begin, log blocks log, fail blocks fail, and an accept block being powered passes the test. This is a natural fit for redstone/piston/hopper contraptions authored in-world.
- Function tests run Java assertions on the server thread with `GameTestHelper` and sequences. The test ticker runs in `tickChildren`, after the levels and connections, and is suspended by `/tick freeze`.
- `/test` exists on every server (with gamemaster permission), not only in development. `net.minecraft.gametest.Main` is a headless entry point in `server.jar`; it takes `--packs`, `--report` (JUnit-like XML), `--tests`, `--universe` and `--verify`. Verify runs each selected test 100 times per 90° rotation; exit code is 0 for all pass, the failure count otherwise. The shipped jar contains only one always-passing built-in test; Mojang's real suite is not shipped.
- Test layouts are pasted into a spare area, encased in barriers, and left standing after a pass (except `/test verify`, which clears). A failure leaves its shell for inspection.

**Trace-differential projects (2026).** Tickwright is an open-source (Apache-2.0) tick-accurate redstone simulator and capture harness targeting 26.3 ([Tickwright](https://github.com/httptim/tickwright)). It defines a human-readable fixture (layered ASCII with full block states, plus stimuli such as "use lever at tick 2"), runs each fixture in all eight orientations (rotations and mirrors) in a real 26.3 server, and records a trace of every block change tagged with tick and tick phase. It compares at three escalating levels: **state** (end-of-tick blocks), **phase** (changes within a tick and their phase), and **order** (every update, scheduled tick and block event in order). Its fixture set includes phase-1 mechanics (dust, torches, repeaters, pistons, buttons), phase-2 mechanics (observers, comparators, note blocks, doors, trapdoors, rails, water, hoppers, droppers, dispensers, barrels, copper bulbs, bells), player-placement fixtures, Nucleation conformance fixtures, and community builds (Jeb door, Etho hopper clock, Grizdale T flip-flop, ilmango potion sorter, FirewolfQuasar four-way flying machine). The capture harness downloads the official server jar, verifies its SHA-1, and an oracle workflow re-runs captures to detect nondeterminism. Caveats: the repository is new (created October 2026, very few stars at the research date), the README itself is the main documentation, comparator updates are not yet recorded, and it does not cover AI, lighting or large-scale gameplay.

Nucleation (MIT) is a Rust schematic library that also advertises a vanilla-phase-order redstone tick simulator; Tickwright converts and recaptures its conformance fixtures ([Nucleation](https://github.com/Schem-at/Nucleation)). It is a related simulator, not an independent oracle unless validated against the real game.

Paper's 2022 merge of Alternate Current included a downloadable benchmark world of redstone dust grids and lines, with vanilla/Eigencraft/Alternate Current MSPT numbers ([Paper PR #7701](https://github.com/PaperMC/Paper/pull/7701)). It is a performance benchmark, not a correctness suite, but it is a useful seed for tick-cost regression tests.

### 10. Candidate regression tests and test worlds

The table separates **oracles** (something that decides pass/fail) from **corpora** (inputs or workloads). A world download without expected outputs is only a corpus.

| Asset / suite | Covers | Oracle | Fit for Coagulate |
|---|---|---|---|
| **Custom GameTest suite** written for Coagulate (block-based + function tests) | Piston/hopper/redstone micro-contraptions; timing, NBT, inventories, entity interactions | Test assertions and timeouts on pinned vanilla 26.3 | **High.** Official design, cheap to run, headless, rotation verification. Block-based tests need a powered accept/fail block and cannot easily assert exact tick counts; use function tests or trace captures for timing. |
| **Tickwright fixtures + community builds** | Dust, torches, repeaters, comparators, observers, pistons, doors, rails, water, hoppers, droppers, dispensers, note blocks, copper bulbs, bells; well-known builds | Traces captured from real 26.3 server at state/phase/order levels | **High, as template and seed.** Best available definition of what "tick-accurate" means. Early-stage project; check licence and fixture quality; no AI/lighting. |
| **Nucleation conformance fixtures** (as converted by Tickwright) | Roughly fifty small contraptions: doors, slime/honey, hopper races, water, dust, rails, item transport | Recaptured 26.3 traces in Tickwright | **Medium–High.** Useful variety; rely on the recaptured traces, not on Nucleation's simulator claims. |
| **Storage Tech Testing Guides TG001–TG006** | Inventory/hopper/box-processing systems with realistic item mixes and large counts | None inherent; add conservation/duplication/order invariants or reference-run diff | **Medium.** Strong standardised inputs and versioned Litematica files; requires schematic import and harness work. |
| **SciCraft public worlds (Blitz, Peaceful Challenge)** | Huge real technical builds, farms, chunk loaders, redstone | None; manual inspection or measured rates | **Low for CI; high for soak/performance.** Permission/licence for use is unclear. |
| **Paper Alternate Current benchmark world** | Large dust grids and lines | MSPT only | **Performance only.** Mediafire link may expire; not a correctness oracle. |
| **Carpet + Scarpet scenario app** | Any scriptable setup, fake-player input, item counters, block/state assertions, tick stepping | Script assertions against vanilla+Carpet | **High for integration/soak harness**, provided Carpet rules are default and the app version is pinned. Not a source of expected values. |
| **YouTube/Planet Minecraft "redstone test worlds"** | Demonstrations | None | **Avoid as canonical tests.** Licence and version unclear; at most inspiration. |
| **Mojang internal GameTests** | Unknown | Not shipped | **Unavailable.** Do not plan around them. |

## Resources

**26.3 system documentation (decompile-based, secondary)**

- [MinecraftDocs — The server tick](https://minecraftdocs.dev/systems/server/server-tick) — Top-level loop, packet drain, tick-children order, lag/skip behaviour, double flush.
- [MinecraftDocs — The level tick](https://minecraftdocs.dev/systems/server/server-level-tick) — Dimension tick order, chunk-source steps, random ticks, block events, entity and block-entity phases.
- [MinecraftDocs — Scheduled ticks](https://minecraftdocs.dev/systems/world/scheduled-ticks) — Queue layout, dedup rule, priorities, drain, budgets, persistence, negative sub-orders.
- [MinecraftDocs — Signal and dust](https://minecraftdocs.dev/systems/blocks/signal-and-dust) — Signal reads, dust recursion, 42 updates, experimental evaluator, torch burnout.
- [MinecraftDocs — Diodes and the observer](https://minecraftdocs.dev/systems/blocks/diodes-and-observers) — Repeater/comparator/observer scheduling, pulse extension, priorities, output paths.
- [MinecraftDocs — Pistons and block events](https://minecraftdocs.dev/systems/blocks/pistons-and-block-events) — Block-event drain, piston dry run, flags, moving piston, QC loops.
- [MinecraftDocs — Block interaction](https://minecraftdocs.dev/systems/blocks/block-interaction) — Shape channel, depth-first neighbour updater, 1,000,000-request cap, 512 shape depth.
- [MinecraftDocs — Block update flags](https://minecraftdocs.dev/reference/block-update-flags) — Meaning of the ten update-flag bits and named combinations.
- [MinecraftDocs — Lighting](https://minecraftdocs.dev/systems/world/lighting) — Block/sky engines, sky table, off-thread batches, visible-map swap, light packets.
- [MinecraftDocs — Authority](https://minecraftdocs.dev/systems/entities/authority) — Who simulates mobs, players, boats and other entities.
- [MinecraftDocs — Movement and collision](https://minecraftdocs.dev/systems/entities/movement-and-collision) — Integrated tick order, swept collision, step-up, gravity-after-move, inside-block replay.
- [MinecraftDocs — AI: goals and brains](https://minecraftdocs.dev/systems/entities/ai-goals-and-brains) — Goal selector cadence, brain phases, sensors, memories, single-threaded AI.
- [MinecraftDocs — Pathfinding](https://minecraftdocs.dev/systems/entities/pathfinding) — A* budgets, loaded-chunk snapshot, recompute limits, give-up rules.
- [MinecraftDocs — Input to movement](https://minecraftdocs.dev/systems/player/input-to-movement) — Movement packets, speed/residual checks, teleport handshake, floating kick.
- [MinecraftDocs — The two-phase tick](https://minecraftdocs.dev/systems/player/the-two-phase-tick) — Player phase-one vs phase-two tick and record-simulate-snap-back bracket.
- [MinecraftDocs — Game tests](https://minecraftdocs.dev/systems/commands/game-tests) — Test registries, block-based vs function tests, runner, environments, reporting.
- [MinecraftDocs — Index / full text](https://minecraftdocs.dev/llms.txt) — Chapter index; markdown twins are available by appending `.md` to a page URL.

**Minecraft Wiki (read via a November 2025 offline mirror; canonical pages linked)**

- [Minecraft Wiki — Tick](https://minecraft.wiki/w/Tick) — 20 TPS, public phase list, scheduled-tick priorities and cap, random-tick definition; text read at [mirror](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Tick).
- [Minecraft Wiki — Block update](https://minecraft.wiki/w/Block_update) — NC vs PP update orders, update categories, component-specific fan-outs; read at [mirror](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Block_update).
- [Minecraft Wiki — Tutorial: Quasi-connectivity](https://minecraft.wiki/w/Tutorial:Quasi-connectivity) — QC definition, immediate vs update-based activation, BUD behaviour; read at [mirror](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Tutorial:Quasi-connectivity).
- [Minecraft Wiki — Light](https://minecraft.wiki/w/Light) — Sky/block light rules, filter blocks, internal sky light values by time/weather; read at [mirror](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/Light).
- [Minecraft Wiki — GameTest](https://minecraft.wiki/w/GameTest) — GameTest test instances, block-based test blocks, `/test`, headless entry point and `--verify`; read at [mirror](https://wiki.ronlab.site/content/minecraftwiki_en_all_maxi_2025-11/GameTest).
- [Minecraft Wiki — Redstone Experiments](https://minecraft.wiki/w/Redstone_Experiments) — The non-default redstone evaluator experiment.

**Technical community references**

- [Technical Minecraft Wiki — Game Tick](https://techmcdocs.github.io/pages/GameTick/) — Older but very detailed phase walkthrough (block events as a hash-ordered set, tile ticks, entities).
- [Technical Minecraft Wiki — Tile Ticks](https://techmcdocs.github.io/pages/GameTick/TileTicks) — Scheduled-tick priorities, delays for common components, cap, player-input timing.
- [Technical Minecraft Wiki — Block Updates](https://techmcdocs.github.io/pages/GameMechanics/BlockUpdates) — NC, PP, comparator updates and BUDs.
- [Technical Minecraft Wiki — Update Suppression](https://techmcdocs.github.io/pages/BugsAndExploits/UpdateSuppression) — Stack-overflow suppression pre-1.19, list rewrite, update skipping.
- [GTMC — Update Concepts and Update Types](https://techmc.wiki/en/articles/block-update/update-concepts) — Modern community treatment of NC/PP/comparator updates and QC; revised December 2026.
- [GTMC — A First Look at Intra-Tick Timing](https://techmc.wiki/en/articles/micro-timing/intra-tick-timing) — Phase vocabulary, micro-timing examples, component phase table (describes older player-action placement).
- [GTMC — Scheduled Ticks and Scheduled Tick Components](https://techmc.wiki/en/articles/micro-timing/scheduled-ticks) — Scheduled-tick structure, ordering, repeater/comparator timing.
- [GTMC — Block Events](https://techmc.wiki/en/articles/micro-timing/block-events) — FIFO/BFS block-event model and "block event delay"; conflicts with hash-set descriptions.
- [PaperMC Starlight — Technical Details](https://raw.githubusercontent.com/PaperMC/Starlight/fabric/TECHNICAL_DETAILS.md) — Light propagation algorithms, vanilla/Starlight comparisons, and notice that 1.20 vanilla adopted most of Starlight.

**Carpet, SciCraft and test tooling**

- [Fabric Carpet — repository/README](https://github.com/gnembon/fabric-carpet) — Vanilla-preserving technical server mod; feature overview.
- [Carpet wiki — Commands](https://github.com/gnembon/fabric-carpet/wiki/Commands) — `/tick freeze|step|warp|health`, `/player`, `/log` and other commands.
- [Carpet wiki — Scarpet](https://github.com/gnembon/fabric-carpet/wiki/Scarpet) — In-game scripting language overview and installation.
- [Scarpet API reference](https://github.com/gnembon/fabric-carpet/blob/master/docs/scarpet/Full.md) — Events, block/entity/inventory APIs, scheduling, `without_updates`, task docking.
- [Scarpet app repository](https://github.com/gnembon/scarpet) — Community Scarpet programs.
- [Modrinth — Carpet](https://modrinth.com/mod/carpet) — Current supported game versions and project description.
- [SciCraft Downloads](https://download.scicraft.net/) — Public Blitz (5.8 GiB) and Peaceful Challenge (14.8 GiB) world downloads.
- [Minecraft Forum — technical server advertisement](https://www.minecraftforum.net/forums/servers-java-edition/pc-servers/2977720-1-14-4-technical-server-carpet-mod) — Anecdotal evidence that technical servers, including SciCraft, run Carpet; not an official SciCraft source.

**Suites and research projects**

- [Tickwright](https://github.com/httptim/tickwright) — 26.3 redstone simulator, fixtures, real-server capture harness, state/phase/order trace diffs, community builds.
- [Nucleation](https://github.com/Schem-at/Nucleation) — Rust schematic library with a claimed vanilla-phase-order tick simulator and conformance fixtures.
- [Paper PR #7701 — Alternate Current](https://github.com/PaperMC/Paper/pull/7701) — Redstone-dust performance benchmark world and merge notes on locational parity.
- [Alternate Current](https://github.com/SpaceWalkerRS/alternate-current) — Non-locational redstone-dust implementation; explains why update order is observable.
- [Storage Catalog — Hermitcraft Item Set (TG001)](https://storagecatalog.org/archives/TG001-Hermitcraft-Item-Set/) — Versioned standard item set for mixed-box storage tests.
- [Storage Catalog — Glotz Test Sets (TG002)](https://storagecatalog.org/archives/TG002-Glotz-Test-Sets/) — Test item sets including Sci leftovers and Wavetech items.
- [Storage Catalog — Quarry Items Large Test Set (TG003)](https://storagecatalog.org/archives/TG003-Quarry-Items-Large-Test-Set/) — Standard quarry item set (1.21.4 Litematica).
- [Storage Catalog — Nether Digsort Itemset (TG005)](https://storagecatalog.org/archives/TG005-Nether-Digsort-Itemset/) — Nether-dig item set for storage tests.
- [Storage Catalog — Survival Item Sets (TG006)](https://storagecatalog.org/archives/TG006-Survival-item-sets/) — Leftover survival-project item sets.
- [Storage Catalog — Archive index](https://storagecatalog.org/archives/) — Browsable collection of functional, recommended and independently tested designs.

## Open questions

1. **Target version(s).** Is Coagulate's contract Minecraft 26.3 only, 26.4 too, or also 1.21.x? The tick pipeline and several mechanics (player packet timing, random-tick chunk set, redstone evaluator, component list) differ between these versions. A versioned compatibility profile is needed.
2. **Bug-for-bug parity vs cleaned mechanics.** Will Coagulate keep quasi-connectivity, locational redstone-dust order, update skipping, zero-tick behaviour, sticky-piston drop, TNT duplication and other "bug-turned-feature" mechanics? If not, which deviations are intentional and how are they documented for players and map makers?
3. **Vanilla client/protocol support.** Are vanilla Java clients first-class, or is Coagulate paired with its own client? This decides whether the border-only light packet logic, client-side piston re-simulation, movement packet envelope and all 26.3 packet semantics are required.
4. **World format.** Will Coagulate read and write vanilla Anvil chunks, including `block_ticks`, `fluid_ticks`, light arrays, `isLightOn`, entity NBT and scheduled-tick sub-orders? If so, which data version and which lossy conversions are acceptable?
5. **Block-event ordering conflict.** 26.3 MinecraftDocs says `ServerLevel.blockEvents` is a linked hash set drained until empty, while GTMC describes FIFO/BFS generations. Which matches real 26.3 for piston chains? Only a direct experiment or independent decompile review will settle it.
6. **Packet timing across versions.** In 26.3 packets are handled before the tick; older community models put player actions at the end of the tick. Which model do Coagulate's tests and redstone documentation use, and how is the "player input tick" defined for tools?
7. **Randomness contract.** Must Coagulate reproduce Java's exact `RandomSource`/LCG sequences and RNG draw order for a seed, or only distributions and eligibility rules? Exact randomness determines random-tick order, mob spawning, loot and entity AI noise; distribution-only parity makes world-level golden tests impossible.
8. **Threading and determinism.** Vanilla lighting already runs off-thread and vanilla has nondeterminism in some chunk-generation and entity-order corners. How much nondeterminism will Coagulate permit, and how will regionised/parallel ticking preserve phase and update order if adopted later?
9. **AI and physics scope.** Are all mobs, all projectiles and all vehicle types required, or is there a priority subset? Which float math (Java strict floating-point behaviour versus Blood's numeric semantics) is required for trajectory parity, especially trigonometry in TNT/projectile motion?
10. **Lighting scope.** Is server light needed only for gameplay (spawning, growth, portal checks) or also for exact vanilla client light packets? Must lighting be deterministic and save/load-stable? What are the tolerances for chunk-border light?
11. **Licensing of corpora.** Tickwright is Apache-2.0 and Nucleation is MIT, but the licence of SciCraft public worlds, Storage Catalog Litematic test sets, Tickwright's community fixtures (derived from Wiki schematics) and YouTube test worlds is **[unverified]**. Which assets can be vendored into Coagulate's repository or CI?
12. **GameTest compatibility.** Should Coagulate accept vanilla `test_instance` data packs and `/test` commands, or only a Coagulate-native equivalent? Interoperability would let existing GameTest structures run, but function tests depend on Java classes and cannot be portable without a compatibility layer.
13. **Performance vs parity.** A clean, deterministic redstone/collision/lighting model will be faster. Is there a separate "technical parity" mode and a "clean" mode, or one default? How will user worlds declare which semantics they need?

## Recommendations for Coagulate

### 1. Pin the contract before optimising

Adopt **Minecraft Java 26.3** as the first compatibility profile and record the exact version, data pack and server jar hash used as oracle. Maintain a `VANILLA-QUIRKS.md` list: each quirk gets an ID, a status (supported, intentionally different, out of scope), the versions it applies to, and at least one regression test. Treat 1.21.x as a second profile only if there is a concrete requirement.

Default the game to **bug-for-bug vanilla behaviour**, including quasi-connectivity, BUDs, update order, pulse extension, zero-tick and update skipping. Put cleaned semantics (network redstone, deterministic non-locational wire order, stricter anti-cheat, simplified lighting) behind explicit experimental flags, as Mojang does with Redstone Experiments. Do not silently substitute a clean implementation in the compatibility profile.

### 2. Make phases and ordering first-class types

- Define an explicit phase enum for every server, dimension, chunk-source, player, scheduled-tick and light step. The tick runner should be a flat ordered sequence of named phase functions, not implicit calls inside unrelated objects.
- Give every world mutation, scheduled-tick booking, block event, packet handling, entity move and light change a phase tag. Emit trace records `(tick, phase, sequence, kind, position/entity, before, after)` when tracing is enabled.
- Keep world mutation single-threaded within a dimension for the compatibility profile. If work must be deferred (lighting, chunk IO), make the observable commit point explicit and deterministic.
- Make time, RNG streams and task scheduling injectable. A headless simulation runner should execute ticks without sockets or rendering, and a replay runner should reproduce a recorded input trace.

### 3. Implement the queue semantics exactly, with property tests

Build scheduled ticks as: per-chunk containers (priority queue + dedup set + pending loaded list), a per-level index keyed by chunk and next trigger time, and a drain that collects due containers once per type per tick.

Non-negotiable behaviours:

- Dedup key = `(type, position)` only; later duplicate booking is dropped even if earlier or higher priority.
- Order key = trigger tick, then priority (−3 highest), then sub-order; priority never jumps time.
- Budget = 65,536 block and 65,536 fluid ticks per dimension per tick; overflow stays due, not lost.
- Chunk gating = block-ticking range, live ticking chunk, entities loaded; out-of-range chunks simply wait.
- Type re-check at execution; no individual cancellation; wrong block at position = no-op.
- Bookings made during the run phase wait for the next drain; block-to-fluid delay-0 within one tick is the sole same-tick exception.
- Saved ticks store relative delay; loaded ticks get negative sub-orders; pending list pre-seeds dedup.
- Debug worlds skip scheduled ticks; `/tick freeze` stops them; `/tick step` runs them.

Add invariant tests for queue order, dedup, budget carry-over, save/load and "tick cannot fire twice" as pure data-structure tests before integrating with blocks.

### 4. Model update channels and block-event queues as separate subsystems

- Implement NC updates with the explicit depth-first stack, the six-direction NC order, request counting and a configurable cap (default 1,000,000). Include the cap behaviour in tests, not just the happy path.
- Implement shape updates with their own order and the 512-hop budget. Implement comparator updates separately. Signal reads use their own direction array.
- Represent per-write update flags explicitly (`UPDATE_NEIGHBORS`, `UPDATE_CLIENTS`, `UPDATE_INVISIBLE`, `UPDATE_IMMEDIATE`, `UPDATE_KNOWN_SHAPE`, `UPDATE_SKIP_ON_PLACE`, piston/side-effect flags, etc.). Block behaviours should choose flags intentionally; a generic "set block and notify everyone" helper will not reproduce doors, diodes, observers or pistons.
- Implement block events as a distinct queue with block/type/data re-check, chunk-range parking, same-drain recursion, and phase timing (packets/scheduled ticks/events same tick; entities/block entities next tick). Settle the hash-set vs FIFO conflict against the pinned vanilla oracle before freezing the data structure.
- Model moving piston placeholders as block entities that advance on block-entity ticks and land later; send the block event to clients within 64 blocks if targeting vanilla clients.

### 5. Treat player movement and physics as policies around a shared collision core

- Separate **collision/swept movement** (shared by all entities) from **movement authority** (who may set position) and from **packet validation**.
- For players, implement the vanilla envelope first: pre-tick packet drain, NaN/infinity handling, pending teleport discard and re-send, squared-distance speed budget with packet-count scaling and five-packet clamp, 0.0625 residual / new-collider rubber-band, jump inference, fall damage and known movement, floating timer, and the cut-down vehicle variant.
- Keep a strict server-prediction anti-cheat as an optional policy, not the default. Test both policies: vanilla-compatible acceptance cases and rejection cases.
- Use the server tick order for entities: gravity after move for living air travel, items gravity-before-move, Y→larger-horizontal→smaller-horizontal sweep, ascending step-up retries, missing-chunk-as-empty, shape-based collision, inside-block effect replay order, pushing and cramming.
- Port and test float behaviour deliberately. Trajectory tests with TNT, arrows, ender pearls, boats, ice and slime should be goldens with tolerances, and the platform math-difference policy must be documented.

### 6. Build the test harness before filling in content

Minimum harness features:

- Headless server runner with deterministic tick execution, fixed seed, scripted input events at tick boundaries, and trace output.
- Commands: `/tick freeze`, `/tick step`, `/tick sprint`/`rate` (test-only or operator-only as appropriate), `/test`-style test execution, and a `/trace` or debug subscriber for block changes, scheduled ticks and block events.
- Fixture format modelled on Tickwright: layered, human-readable blocks with full block states; declarative stimuli at ticks; expected trace compared at **state**, **phase** and **order** levels. Support rotations, mirrors and a translation offset (dust order is coordinate-dependent, so add translations as well as rotations).
- A real-vanilla capture path: download pinned 26.3 server.jar, verify SHA-1, run fixtures on a fixed Java runtime, store gzipped traces. Re-capture only through a reviewed workflow; never hand-edit goldens.
- A differential runner: for any input script or fixture, run `vanilla` and `coagulate`, diff traces, and report the first divergence with tick, phase, position and kind. Triage each divergence as a Coagulate bug or a documented quirk.
- A replay tool for entity/player/packet scenarios: record inputs and timestamps, replay on both servers, compare committed state and outbound packets (or at least block/entity state and timing).

### 7. Stand up a layered regression suite

Suggested build order; each layer catches a different class of bug.

1. **Pure unit tests (fast, no world).**
   - Scheduled-tick ordering: time, priority, sub-order; dedup drop; priority-only tie-break; budget overflow, carry-over and next-tick collection; negative sub-orders on load; relative-delay persistence.
   - Update engine: NC order, shape order, depth-first sibling order, request counting, cap, 512 shape depth.
   - Redstone math: dust target strength, attenuation, connection completion, weak vs strong power, comparator compare/subtract and container signal formula, torch toggle window and burnout.
   - Lighting math: block attenuation, sky column table, filter blocks, shape occlusion, internal sky light values by time/weather.
   - Collision math: axis order, step-up selection, shape vs outline, supporting block, fall-distance resets.
2. **Trace-level micro-fixtures (differential, dozens to hundreds).**
   - Every scheduled-tick component's delay, priority and pulse behaviour; repeater feeding diode; repeater pulse extension; observer 2-tick pulses; comparator update timing.
   - Scheduled-tick edge cases: duplicate earlier booking dropped, booking during run, block-to-fluid same-tick, chunk unload/reload, non-ticking chunk wait, budget overflow, block replaced mid-flight.
   - Updates: NC vs PP observability (door and observer), dust single change with 42 updates, dust line power/depower staircase, update skipping at the cap, quasi-connectivity/BUD and immediate QC in all orientations, piston block-event timing and moving-piston landing, sticky piston drop, block event queued by entity/block entity next tick.
   - Redstone contraptions from Tickwright's community set and similar Wiki designs: Jeb door, Etho hopper clock, T flip-flop, shulker-box potion sorter, four-way flying machine. Add at least one large clocked contraption for cascade-order coverage.
   - All fixtures in eight orientations and several translations/chunk-boundary positions.
3. **Scenario / integration tests (oracle = invariants or reference trace).**
   - **Random ticks:** set `randomTickSpeed` to 0, 1 and 3; test eligible sections only, multiple selections with replacement, crop growth/sapling/leaf decay/fire/ice-snow, lava double tick, water never random-ticked, no effect in non-entity-ticking chunk ring, statistical rate over large samples with a seeded RNG.
   - **Lighting:** block light around sources, slabs/stairs/piston shape occlusion, filter blocks, sky under overhangs, cross-chunk propagation, chunk load from disk with `isLightOn`, save/load, border light packets and full chunk light data, gameplay spawn-light checks.
   - **Physics/entities:** falling-block and item arcs, water/lava/ice/slime/honey/cobweb, ladder climbing, step-up onto slabs, boat movement, projectile drag, piston pushing and clamping, fall damage, entity cramming; golden trajectories with version-pinned math.
   - **Player movement validation:** normal movement; speed budget boundary; packet flood (stricter); elytra budget; teleport pending and ack; residual rubber-band; new-collider rubber-band; jump inference; floating timeout and exemptions; vehicle packet checks; NaN/infinity handling.
   - **Mob AI/pathfinding:** deterministic path tests over fixed arenas (obstacles, doors, water, fences); goal arbitration and flag ownership; brain sensor/memory phase tests; 100-tick stuck check; recompute rate limit; outcome tests for target acquisition and navigation with fixed seed.
   - **Storage:** import Storage Tech TG item sets (or generated equivalents) into a simple loader/sorter, assert item conservation and slot-level expected outcomes against a reference run.
   - **Save/load and versioning:** round-trip chunks with pending ticks, block entities, entities, light data; verify no lost/duplicated ticks and stable sub-order after reload.
4. **Differential packet scenarios (only if vanilla clients/protocol are in scope).**
   - Record packet sequences for block placement, piston events, door use, movement, teleport and chunk send; compare Coagulate's outbound streams with vanilla within the allowed timing (packet order and tick boundaries, not byte-for-byte compression).
5. **Soak and performance tests (nightly, not per-PR correctness gates).**
   - Paper's dust grids/lines as a redstone MSPT regression; SciCraft worlds or generated large farms as long-run memory/throughput workloads; mob farms, hopper arrays, large rail networks; tick-time percentiles and chunk unload/reload churn. Keep these separate from functional traces.

### 8. Treat random and nondeterministic systems specially

- Do not use exact-position goldens for random ticks or mob spawning. Use seeded RNG injection plus statistical bounds, or construct controlled unit tests for the chooser (e.g., feed a known RNG sequence and verify selected sections/positions/eligibility).
- For mob AI, test the deterministic components (pathfinder, goal arbitration, sensor cadence) separately from emergent behaviour (does a zombie reach a villager). Keep arena geometry small and seed fixed for outcome tests.
- Record every RNG draw in the trace when diagnosing a divergence; most "physics" mismatches in stochastic scenarios are RNG-stream mismatches.

### 9. Be explicit about lighting architecture

- Start with a single-threaded, deterministic light queue that drains at a fixed point (for example, after chunk work and before block events, or at end of tick). If final levels and saved state match vanilla, the exact batch timing is unlikely to matter to gameplay. If later moving light off-thread, preserve the immutable-publish contract: readers see whole batches, and a light change is not visible before it is committed.
- Separate raw sky/block levels from gameplay "internal light" and from rendering brightness. Test all three. Do not let a client light query or time-of-day darkening leak into saved raw light.
- If vanilla clients are supported, implement border-only light updates and full chunk light data exactly; otherwise document the simpler client protocol and skip those tests.

### 10. Use community assets with eyes open

- Use Carpet on the vanilla oracle side only, with default rules, pinned versions, and a captured list of enabled rules. Scarpet is useful for generating scenarios and assertions; do not add Carpet as a runtime dependency of Coagulate.
- Do not vendor SciCraft worlds or Storage Catalog Litematics into CI until licences are checked. Prefer generated fixtures you own, Tickwright fixtures under Apache-2.0 with attribution, and GameTest structures you author. If SciCraft/Storage Tech assets are used, keep them in a separate, optional benchmark corpus.
- Treat Tickwright as a strong seed and methodology, not as ground truth itself: re-capture its fixtures (or your own) against the exact 26.3 server jar you target, and verify the capture harness records all four relevant streams (block state, phase, scheduled ticks, block events). Extend it to cover player packets, random-tick statistics and light levels, which it currently does not.
- Track upstream changes. Minecraft 26.4 exists; a new version should produce a new compatibility profile and a new re-captured trace set, not a silent update of old goldens.

### 11. Suggested first milestone (narrow but real)

A realistic first parity milestone is:

- single dimension, single thread, fixed 20 TPS step with freeze/step;
- block, scheduled-tick, block-event and chunk phases implemented and trace-tagged;
- block update channels + block events + scheduled ticks working for dust, repeaters, comparators, observers, torches, pistons, buttons/levers/pressure plates, note blocks, doors/trapdoors and hoppers;
- 100–200 micro-fixtures in all eight orientations, with captured 26.3 traces at state/phase/order levels;
- headless `/test` runner and trace diff against real vanilla 26.3 in CI;
- player movement packet envelope and collision core covered by focused scenarios;
- lighting correct for block/sky propagation, save/load and gameplay queries, with off-thread batching deferred.

AI, random ticks, worldgen integration and full protocol can follow once this core is trusted. The key sequencing point is that the test harness and trace format must exist before the mechanics are optimised; otherwise every later optimisation risks destroying the ordering guarantees the tests were supposed to protect.