# loot

The loot table, item modifier, loot condition, number provider and predicate engine of vanilla Minecraft Java Edition 26.4.1 (`net.minecraft.world.level.storage.loot` and the predicates in `net.minecraft.advancements.predicates`).

Dependencies: `nbt`, `vanilla`, `component`, `item`. Caps: none. The engine reads the data pack files from `vanilla.data` and works on their codec form (`nbt.Tag` from `component.parse_json_tag`).

## Public API

| Function | Vanilla |
|---|---|
| `get_table_items(sch, table, mut ctx) -> Vec<component.Stack>` | `LootTable.getRandomItems` with the stack splitter |
| `table_items(sch, table_tag, id, mut ctx)` | the same for a table given as NBT |
| `run_table(...)`, `split_stacks(...)` | `getRandomItemsRaw`, `createStackSplitter` |
| `condition(sch, cond, mut ctx) -> bool` | `LootItemCondition.test` (an object, a list, or a predicate id) |
| `apply_modifier(sch, f, move st, mut ctx)` | `LootItemFunction.apply` |
| `item_predicate(sch, pred, st) -> bool` | `ItemPredicate.test` |
| `entity_matches(sch, pred, e, origin, ctx)` | `EntityPredicate.matches` |
| `location_matches`, `damage_source_matches`, `block_predicate_state`, `state_properties_match` | the other predicates |
| `int_value`, `float_value`, `int_unsafe`, `float_unsafe`, `float_or_throw` | `ContextIntProvider` / `ContextFloatProvider` (`getInt`, `getFloat`, `getIntUnsafe`, `getFloatUnsafe`, `getFloatOrThrow`) |
| `int_checked`, `float_checked`, `float_or_throw_checked` | the same, with the message of the `ArithmeticException` in `.Err` (for `/compute`) |
| `context_int(sch, provider, default, mut ctx)`, `context_float(...)` | `ResolvableInt.get` / `ResolvableFloat.get` (cooking fuel, compostable, brewing fuel) |
| `level_value(v, level)` | `LevelBasedValue.calculate` |
| `enchantment_value(sch, tool, component, value, mut ctx)`, `value_effect(...)` | enchantment value effects (`minecraft:block_experience` and others) |
| `entity_enchantment_level`, `item_enchantment_level`, `select_enchantments`, `enchant_item` | `EnchantmentHelper` |
| `block_loot_table(block)` | `BlockBehaviour.Properties.drops` (own table, `dropsLike` for wall blocks, `noLootTable`) |
| `validate_table`, `validate_condition`, `validate_number` | codec checks |
| `provide_slots(sch, source, ctx, host)` | `SlotSource.provide` and `SlotCollection.itemCopies`: the slots (`SlotRef`) and stack copies, in order (`execute if items`, `execute if slots`) |
| `replace_slots(sch, source, mut items, ctx, mut host)`, `modify_slots(sch, source, modifier, ctx, mut modifier_ctx, mut host)` | `replaceSlotItems` and `modifySlots` with a `TrackingSlotSelector` (`item replace/fill/override`, `item modify`), for one target; `SlotChanges` has the selected and changed slot counts |
| `check_slot_source(source)` | `SlotSourceArgument` decode and `ValidationWrapper.validateAndGet(COMMAND_SLOT_SOURCE)` (`SlotSourceError`: `Invalid` or `ValidationFailed`) |
| `SlotHost` (trait), `SlotOwner`, `SlotProviders` (`Context.slot_providers`), `SlotTarget` | `SlotProvider.getSlot` and `SlotAccess` of the server's entities and block entities; the `LootContextArg` targets of `RangeSlotSource` |
| `ItemProvider` (`replace`, `fill`, `override`) | `ItemProvider.of`, `cycle`, `orElseProvide(EMPTY)` |
| `slot_ranges()`, `slot_range(name)`, `slot_range_names()`, `single_slot_names()` | `SlotRanges` (the one slot name table) |
| `component_items(sch, stack, kind)`, `container_component(name)` | `ContainerComponent.itemCopies`, `ContainerComponentManipulators` |
| `Random` | `LegacyRandomSource` and `XoroshiroRandomSource` (`RandomSequence.createSequence`) |
| `RandomSequences` | `RandomSequences` (`random_sequences.dat`) |

## Context

`Context` is `LootContext` with its `LootParams`: origin, the entities (`EntityInfo`, filled by the caller), block state, block entity (`BlockEntityInfo`) and its components, tool, explosion radius, damage source (`DamageSourceInfo`), enchantment level and active flag, luck, the random source, dynamic drops (`minecraft:contents`, `minecraft:sherds`), weather, world clocks, scores, command storage and location facts (`LocationInfo`; a position without an entry is not loaded).

## Decisions

- The engine interprets the codec-form NBT directly. There is no second, typed copy of the data.
- Items go through the entry, pool and table modifiers at once, so the random calls keep vanilla's order and a seeded run gives the same items.
- A table that has a `random_sequence` uses that sequence in vanilla. The caller gives the `Random` (see `RandomSequences.take`).

## Known gaps

- Item modifiers that pass the stack unchanged: `exploration_map` (vanilla's result when it finds no structure), `set_attributes`, `set_banner_pattern`, `set_random_dyes`, `set_random_potion`, `set_fireworks`, `set_firework_explosion`, `set_book_cover`, `set_written_book_pages`, `set_writable_book_pages`, `fill_player_head`, `copy_custom_data`, `set_custom_model_data`, `toggle_tooltips`, `set_contents`, `modify_contents`. `set_name` does not resolve text with an entity.
- Conditions and providers that need the world environment: `environment_attribute_check` is false, `environment_attribute` providers fail (0).
- Predicates that answer false: base potion effects in `potion_contents` (custom effects only), `attribute_modifiers`, `firework_explosion`, `fireworks`, `writable_book_content`, `written_book_content`, fluid state properties, `type_specific/player` other than `gamemode`, `type_specific/lightning`.
- The `slots` pool entry gives no items.
- Slot sources: the `minecraft:slot_source` registry has no entries, so a reference (a string in `slot_source` or `terms`, or a `#tag`) is refused as unknown. Contents of an empty parent slot: vanilla changes its shared `ItemStack.EMPTY`, so later reads of any empty slot show those items; Coagulate counts the changes and keeps nothing.
- The order of a `set_enchantments` map is the order in the file (vanilla's `Map.copyOf` order can differ when the providers are random).
