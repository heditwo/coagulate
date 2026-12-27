# Parity tracker

Goal: Coagulate is identical to the vanilla Minecraft Java Edition 26.4.1 server. A player joins with an unmodified vanilla client and plays the full game. See the parity rule in `AGENTS.md`.

The orchestrator keeps this file. Status: `missing`, `partial`, `verified` (checked against vanilla by the differential harness or golden tests).

| Area | Owner | Status |
|---|---|---|
| Status ping, RCON protocol | server | verified |
| Offline login, configuration, registries, tags, recipes, commands tree | server, protocol, codegen | verified |
| Online mode: Microsoft session server, encryption (26.4 X25519 + AES-CFB8) | protocol, harness | partial (crypto with vectors, no live test) |
| Chat, signed chat, chat types, secure profile | protocol, commands | missing |
| Server brand "vanilla", default `server.properties`, server files and folders | server | partial |
| Real vanilla client joins and plays (lab test) | harness | partial (client completes its session on vanilla; fixed-view screenshots proven by a vanilla-against-vanilla client run, 12 of 12 views equal; Coagulate passes join, white list, walk, look and inventory; chat and block placing fail) |
| World generation: overworld noise, biomes, carvers, features, structures (seed-exact) | worldgen | missing (flat only) |
| Nether, End, portals, dimension travel | codegen (levels, portals, travel), worldgen (generation) | missing |
| Lighting engine (sky and block light, saved light) | blocks | missing |
| Block behaviour: block updates, shapes, scheduled and random ticks, fluids, gravity, plants, fire | blocks | partial (water and lava spreading match vanilla tick by tick in lab scenarios) |
| Redstone and all redstone components | redstone | partial (wire, torches, lamps, repeaters, levers and pistons match vanilla tick by tick in lab scenarios) |
| Chunk system: loading, ticking, saving, forced chunks, view and simulation distance | server | partial |
| Anvil storage, `level.dat`, player data, stats, advancements files | nbt/anvil, server | partial |
| Players: movement validation, multiplayer visibility, tab list, skins | server, entities | partial |
| Entities: physics, collision, every entity type (mobs, animals, villagers, item frames, paintings, armor stands, minecarts, boats, projectiles, display entities, interaction entities, falling blocks, TNT, XP orbs), AI and brains, pathfinding, spawning, despawning, villagers, trading, raids, wardens, ender dragon and wither boss fights | entities | partial |
| Combat, damage, health, hunger, effects, enchantments, attributes, death and respawn | gameplay | missing |
| Items, inventory, containers, crafting, smelting, brewing, anvils | gameplay | partial |
| Block entities with menus: chest, barrel, shulker box, ender chest, furnace family, brewing stand, beacon, enchanting table, lectern, crafter UI, hopper UI, dispenser and dropper UI | gameplay | missing |
| Block entities without menus: signs and hanging signs (editing), banners, beds, bells, beehives and bee nests, campfires, chiseled bookshelf, conduit, decorated pot, end gateway and end portal, jukebox, mob spawner and trial spawner, vault, skulls, sculk sensor, catalyst and shrieker, brushable blocks, creaking heart | blocks | missing |
| Block entity logic that is redstone: hopper transfer, comparator output, dispenser and dropper behaviour, daylight detector, crafter crafting | redstone | missing |
| Block entity storage, saving, chunk data and update packets | server (pkg/world) | partial |
| Mining, placing, tool rules, drops, loot tables, experience | gameplay | missing |
| Commands: all vanilla commands, selectors, exact output and errors, permissions | commands | partial |
| Advancements, recipes unlock, statistics, scoreboards, teams, bossbars | commands, gameplay | missing |
| Weather, time, game rules, difficulty, world border | server | partial |
| Data packs, functions, `/reload` | commands | missing |
| Performance at vanilla tick rate under load | harness | partial (harness/load runs the same seeded swarm on both servers; no results yet) |
| In-game parity test suite: deterministic test mode, interaction scenarios, coverage matrix, vanilla code coverage | testsuite | missing |