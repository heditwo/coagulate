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

- Item stacks are values, not shared references. Where vanilla changes a stack in place (`grow`, `shrink`, `setCount` on the stack in a slot), the code writes the new stack back to its slot.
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
| Food tick, natural regeneration, set_health, experience and set_experience | done |
| Use item: books (open_book), equippable swap, eating and drinking | done; bows, crossbows, tridents and the other item uses missing |
| Loot tables and predicates | done: block drops through pkg/loot (loot_glue.blood) |
| Block placement | done for every block class, unit tests; block changes go through pkg/blocks (neighbour and shape updates) |
| Special crafting recipes, furnaces, brewing, anvils, enchanting, other menus | missing |
| Combat, damage, effects, death and respawn | done, unit tests (combat_tests.blood); no vanilla comparison yet. Model: effect_list.blood (EffectList, also for mobs), effects.blood, damage.blood, enchant_effects.blood, equipment.blood, consume_effects.blood, death.blood, attack.blood, living.blood |
| Signs, books editing, villager trading, attack | missing |
| Server integration | done: server/game/gameplay.blood routes the packets and sends the events; item entities from drops wait for the entities lead |
| Arm swings (LivingEntity.swing, SwingState) for use and punch | done |
