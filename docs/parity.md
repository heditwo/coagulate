# Parity tracker

Goal: Coagulate is identical to the vanilla Minecraft Java Edition 26.4.1 server. A player joins with an unmodified vanilla client and plays the full game. See the parity rule in `AGENTS.md`.

The orchestrator keeps this file. Status: `missing`, `partial`, `verified` (checked against vanilla by the differential harness or golden tests).

| Area | Owner | Status |
|---|---|---|
| Status ping, RCON protocol | server | verified |
| Offline login, configuration, registries, tags, recipes, commands tree | server, protocol, codegen | verified |
| Online mode: Microsoft session server, encryption (26.4 X25519 + AES-CFB8) | online, harness | partial (lab test with the mock session server: flat-online client-platform, 17 steps, 0 packet differences on main; no test against the real Microsoft session server) |
| Chat, signed chat, chat types, secure profile | online, commands | partial (real client on main: chat, /me and /msg pass; signed chat not yet compared against vanilla: the 18 strict differences in #465 are from a vanilla-against-vanilla run and show only input and timing variance) |
| Server brand "vanilla", default `server.properties`, server files and folders | server | partial |
| Real vanilla client joins and plays (lab test) | harness | partial (client completes its session on vanilla; fixed-view screenshots proven by a vanilla-against-vanilla client run, 12 of 12 views equal; on main Coagulate passes online login, join, white list, walk, look, inventory, chat, /me, /msg and block placing (seeded run 20261228T040050Z); the 12 fixed views still differ) |
| World generation: overworld noise, biomes, carvers, features, structures (seed-exact) | worldgen | partial (default worlds generate live with noise terrain; a player joins a default world at vanilla's spawn point with the same 117 chunks sent; open: chunk section, light and heightmap content differences, and feature order between overlapping chunks) |
| Nether, End, portals, dimension travel | codegen (levels, portals, travel), worldgen (generation) | partial (the overworld, the Nether and the End are live levels on main with portal travel, the End fight state and per-level saves; riders travel with vehicles; open: player riders, lab comparison of travel and generation against vanilla; a player teleported to a Nether fortress stays connected, and blazes and wither skeletons spawn there as in vanilla) |
| Lighting engine (sky and block light, saved light) | light | partial (saved light arrays equal to vanilla in nine capture scenarios: torch, torch removed, overhang, water, slab and glass, chunk border, two sources, view edge, reload; relighting vanilla-generated normal and amplified terrain gives vanilla's arrays; light after restart and End sky light equal to vanilla; light_update content equal to vanilla in four re-run parity batches; open: the step in which light_update packets arrive) |
| Block behaviour: block updates, shapes, scheduled and random ticks, fluids, gravity, plants, fire | blocks | partial (water and lava spreading match vanilla tick by tick in lab scenarios; seven more lab scenarios equal to vanilla, including powered doors, trapdoors, fence gates, iron doors and powered and activator rails) |
| Redstone and all redstone components | redstone | partial (wire, torches, lamps, repeaters, levers and pistons match vanilla tick by tick in lab scenarios) |
| Chunk system: loading, ticking, saving, forced chunks, view and simulation distance | server | partial |
| Anvil storage, `level.dat`, player data, stats, advancements files | nbt/anvil, server | partial |
| Players: movement validation, multiplayer visibility, tab list, skins | server, entities | partial |
| Entities: physics, collision, every entity type (mobs, animals, villagers, item frames, paintings, armor stands, minecarts, boats, projectiles, display entities, interaction entities, falling blocks, TNT, XP orbs), AI and brains, pathfinding, spawning, despawning, villagers, trading, raids, wardens, ender dragon and wither boss fights | entities | partial (Nether fortress spawns work end to end in the lab: x570 run 20261229T103017Z, scenario monsters-fortress-spawns, default seed, player at the fortress for 1200 ticks; Coagulate has 3 blazes, 5 wither skeletons and 40 zombified piglins, vanilla 2, 4 and 45; the counts change between vanilla runs, so the scenario is capture only) |
| Combat, damage, health, hunger, effects, enchantments, attributes, death and respawn | combat, gameplay | missing |
| Items, inventory, containers, crafting, smelting, brewing, anvils | gameplay | partial |
| Block entities with menus: chest, barrel, shulker box, ender chest, furnace family, brewing stand, beacon, enchanting table, lectern, crafter UI, hopper UI, dispenser and dropper UI | gameplay | missing |
| Block entities without menus: signs and hanging signs (editing), banners, beds, bells, beehives and bee nests, campfires, chiseled bookshelf, conduit, decorated pot, end gateway and end portal, jukebox, mob spawner and trial spawner, vault, skulls, sculk sensor, catalyst and shrieker, brushable blocks, creaking heart | blocks | missing |
| Block entity logic that is redstone: hopper transfer, comparator output, dispenser and dropper behaviour, daylight detector, crafter crafting | redstone | partial (hopper into furnace equal to vanilla in the lab, 246 of 246 observations; daylight detector 431 of 492, fix not yet proven) |
| Block entity storage, saving, chunk data and update packets | server (pkg/world) | partial |
| Mining, placing, tool rules, drops, loot tables, experience | gameplay | missing |
| Commands: all vanilla commands, selectors, exact output and errors, permissions | commands | partial |
| Advancements, recipes unlock, statistics, scoreboards, teams, bossbars | commands, gameplay | missing |
| Weather, time, game rules, difficulty, world border | server | partial |
| Data packs, functions, `/reload` | datapack | partial (pack discovery, pack.mcmeta, overlays, zip and folder packs, tags and the function library ported and checked against vanilla lab probes; world packs load at start with load and tick functions, recipes and advancements; open: /reload and /datapack in the live server, other reloadable registries) |
| Performance at vanilla tick rate under load | harness | partial (harness/load runs the same seeded swarm on both servers; no results yet) |
| In-game parity test suite: deterministic test mode, interaction scenarios, coverage matrix, vanilla code coverage | testsuite | missing |