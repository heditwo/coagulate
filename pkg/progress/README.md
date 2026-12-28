# progress

Progression and scores of vanilla Minecraft Java Edition 26.4.1: advancement criteria and their triggers (`net.minecraft.advancements`), statistics (`net.minecraft.stats`) and the scoreboard (`net.minecraft.world.scores`).

Dependencies: `core`, `nbt`, `vanilla`, `component`, `item`, `loot`. Caps: none. The package is pure: callers give the facts, the package gives the result.

## Public API

| Item | Vanilla |
|---|---|
| `criterion_matches(sch, trigger, conditions, fired, mut ctx) -> bool` | `SimpleCriterionTrigger.trigger` for one listener: the `TriggerInstance.matches` of the trigger, then the `player` condition |
| `Fired` | the arguments of the `trigger(...)` method of each of the 58 trigger types in `CriteriaTriggers` |
| `BlockUse` | the block context of `ItemUsedOnLocationTrigger`, `AnyBlockInteractionTrigger` and `DefaultBlockInteractionTrigger` |
| `Hit`, `damage_matches` | `DamagePredicate` |

pkg/gameplay calls `criterion_matches` from `Game.fire(player, trigger, fired)`. Other packages fire a trigger through `Game.fire`.

## Decisions

- Conditions stay in codec form (`nbt.Tag` from the data pack JSON), as in pkg/loot. The predicates of `net.minecraft.advancements.predicates` (item, entity, location, damage source, block, state properties, bounds) are in pkg/loot. This package calls them and does not copy them.
- `ctx` is `EntityPredicate.createContext(player, player)`. A condition on another entity runs in the same context with `this` replaced, so all conditions use one random source, as vanilla's level random.
- The caller goes through the listeners in vanilla's order and awards the matched criteria after the loop (`Game.fire_in`).

## Known gaps

- The predicates that pkg/loot answers false for (see its README), for example `effects` in a potion predicate.
- The advancement tree, progress and rewards, statistics and the scoreboard model are still in pkg/gameplay and pkg/commands. They move here class by class.