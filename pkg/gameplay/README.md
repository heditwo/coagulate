# gameplay

Survival game logic of vanilla Minecraft Java Edition 26.4.1: inventories, container menus, crafting and the other recipe types, mining, placing, combat, health, food, effects, experience and the game modes.

Dependencies: `component` (stacks and data components), `item` (stack rules), `world` (the shared world model), `nbt`, `vanilla`. Caps: none. No network or file access (docs/architecture.md): the server decodes packets into actions, calls gameplay, and turns gameplay events into packets.

## Model

- `Game` holds the item schemas, the recipes, the advancements, the state of each player (`PlayerState`, by entity id), the shared state of opened block containers, and the output of the last calls: `events` (`take_events()`, see `events.blood`), `drops` (items that a player drops) and `block_drops` (items that come out of blocks); the server makes item entities from them.
- `Inventory`: 43 container slots as vanilla's `Inventory`: 0 to 8 hotbar, 9 to 35 main, 36 feet, 37 legs, 38 chest, 39 head, 40 offhand, 41 body, 42 saddle.
- `Menu`: vanilla's `AbstractContainerMenu`: slots, carried stack, data slots, remote slots (the last state that the client knows, also from the hashes in container clicks), state id and quick-craft (drag) state. A slot refers to a container (`Store`) and an index in it, and has a `SlotKind` for the slot rules.

## Server API

- Actions: `container_click(player, ClickPacket)`, `container_closed`, `creative_slot`, `set_carried_item`, `player_action(level, ...)` (digging, drops, swap hands), `handle_use_item_on(level, ...)`, `handle_use_item(level, ...)`, `pickup(player, stack)`.
- Player life cycle: `put_player`, `join_sync`, `load_*` / `save_*` (inventory, food, experience), `player_level_tick` (ServerPlayer.tick), `player_connection_tick` (doTick), `save_block_containers(level)`.
- Damage formulas used by every living entity: `combat_rules.blood` (pkg/entity calls them for mobs).

## Decisions

- One ordered event stream: every packet that gameplay causes, also level events, sounds, block destruction stages and entity events (`Event.World`), goes into `events` at the point where vanilla sends it. The server sends them in that order (`World.gameplay_flush`). Gameplay never writes to the level event queue. Menu actions that change blocks (`queue_action`) keep their place among the events.
- Each player has vanilla's own random source (`PlayerState.random`, Entity.random), seeded by the server at the join and not saved. Gameplay uses it where vanilla uses `this.random` or `entity.getRandom()` of the player, and `Game.random` where vanilla uses the level random or the thread-safe random of sound seeds.

- Item stacks are values, not shared references. Where vanilla changes a stack in place (`grow`, `shrink`, `setCount` on the stack in a slot), the code writes the new stack back to its slot.
- Block entities that pkg/blocks reaches through GameplayHost live only in the level's block entity data; gameplay's copies (`Game.blocks`, `Game.machines`) remember the data they last read or wrote (`seen`), are read again by `Game.refresh_block_caches` at the start of each gameplay call when the level data differs, and are written back at the end of each call (block_entity_tick.blood).
- Each player always has the inventory menu (container id 0). An open menu replaces it as the current menu until it closes.

## Status

| Part | State |
|---|---|
| Inventory menu: clicks, drag, swap, throw, pick all, quick move, synchronisation with hashed stacks | done, unit tests |
| Creative slot, carried item, container close, drop item, swap hands | done |
| Saved inventory, food and experience fields | done |
| Crafting: shaped, shapeless, transmute in 2x2 and 3x3 grids; crafting table menu | done, unit tests |
| Chest (single and double), barrel, ender chest menus | done, no vanilla comparison yet |
| Digging: destroy progress, delayed destroy, tool rules, durability, unbreaking | done, no vanilla comparison yet |
| Advancements: tree, layout, visibility, listeners in HashMap order, rewards, Update Advancements | done; first tick byte-equal to vanilla |
| Recipe book: Recipe Book Add with vanilla entry bodies | done; first tick byte-equal to vanilla |
| Advancements file (`advancement_file.blood`): save and load in vanilla's order and Gson format | done; criteria and progress order follow Java HashMap, LinkedHashMap and fastutil set order |
| Location trigger (`location_trigger.blood`, every 20 ticks): biome and structures from the server, block state, light, sky and smoke from the level | done; Coagulate gap: the biome of the feet block is used for the blocks below the feet |
| Recipe book in the player data (`recipe_book.blood`): `recipeBook` and the join Recipe Book Settings and Recipe Book Add | done; Coagulate gap: vanilla keeps recipes in identity hash sets with an order that changes between runs, Coagulate keeps the order they came in |
| Food tick, natural regeneration, set_health, experience and set_experience | done |
| Use item: books (open_book), equippable swap, eating and drinking | done; bows, crossbows, tridents and the other item uses missing |
| Loot tables and predicates | done: block drops through pkg/loot (loot_glue.blood) |
| Block placement | done for every block class, unit tests; block changes go through pkg/blocks (neighbour and shape updates) |
| Block menus: furnace family, brewing stand, beacon, enchanting table, anvil, grindstone, smithing table, stonecutter, loom, cartography table, hopper, dispenser, dropper, shulker box, crafter, lectern | done, unit tests (block_menus_tests.blood) |
| Mount menus (`mount_inventory.blood`): HorseInventoryMenu and NautilusInventoryMenu for horses, donkeys, mules, llamas, camels, camel husks, nautiluses and zombie nautiluses: Mount Screen Open, saddle and body ArmorSlots, chest slots, quickMoveStack, slot rules and the validity check | done, unit and server tests with entity write-back |
| Container open counts (`container_openers.blood`): ContainerOpenersCounter of chests, trapped and copper chests, ender chests (PlayerEnderChestContainer.activeChest) and barrels; the open count of shulker boxes | done, unit and server tests: startOpen and stopOpen from the menus, Block Event 1 with the count, the open and close sounds, the barrel open state, the trapped chest neighbour updates, the game events through EntityHost, the recheck tick in the level and `Game.recheck_openers`. Gaps: nothing runs `Game.recheck_openers` when the tick comes (pkg/blocks); the trapped chest gives no signal (pkg/blocks); the shulker lid animation (pkg/blocks); copper golems do not count; a leaving player's close runs at the next block action point |
| pkg/blocks' GameplayHost (block_hooks.blood, block_store.blood, machine_tick.blood, hopper.blood, container_loot.blood; the server's GameplayHooks layer) | furnaces, brewing stands, hoppers and crafters tick in pkg/blocks' ticker loop on the block entity data; container size, getItem, setItem, comparator values (containers, lectern, crafter), campfire recipes, jukebox songs, loot unpacking. Gaps: block state changes and setChanged from host ops have no light, neighbour, shape or comparator updates (the ops get no pkg/blocks context); hoppers do not reach item entities, minecarts, composters or other packages' containers; getItem and comparator reads do not unpack loot tables; loot unpacking has no player luck and keeps chest random sequences per run; beacons tick in gameplay's order; grow_tree does nothing |
| Special crafting recipes (map cloning, firework stars, banner duplication, repairs and the others) | missing |
| Combat, damage, effects, death and respawn | done; no vanilla comparison yet. Model: pkg/combat (EffectList, also for mobs), effects.blood, damage.blood, enchant_effects.blood, equipment.blood, consume_effects.blood, death.blood, attack.blood, living.blood |
| Player attacks (attack.blood) and mob hits on players | done; spear stab missing |
| Book editing, villager trading | missing (signs are the blocks lead's) |
| Command support (command_api.blood: recipes, advancements, experience, effects, attributes, damage, kill, swing, enchant, spawnpoint, give, clear, player NBT) | done, unit tests; the commands lead wires them |
| Player attributes (AttributeMap): saved, synced through the tracker (Update Attributes), pairing data | done; join and two-player traces byte-equal |
| Respawn packets, teleports, effect particles, level particles | missing (events exist, the server side is not wired) |
| Sleeping (sleep.blood): bed rules, the sleeping problems and their messages, the respawn point, the sleep statistics and trigger, the sleep timer, SleepStatus, the night skip, the sky darkness of the overworld (timeline and weather), the saved fields | done; the server side is server/game/gameplay_sleep.blood. Gaps: no villager is kicked out of a bed; damage does not wake the player (LivingEntity.hurtServer has no blocks.Context in gameplay); death wakes the player at the next sleep tick, not in LivingEntity.die; the bed explosion in the Nether and the End is only recorded (`Game.sleep.explosions`); a player saved in a bed keeps the bed occupied |
| Server integration | done: server/game/gameplay.blood routes the packets and sends gameplay's ordered event stream; item entities from drops are the entities lead's (lead/entities) |
| Arm swings (LivingEntity.swing, SwingState) for use and punch | done |
