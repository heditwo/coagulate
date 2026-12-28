# combat

Pure combat rules for a living entity. The package does not know players, inventories, packets or the world.

Gameplay and entities pass numbers in. They apply the results to their own state.

## Public API

| Function | Rule |
|---|---|
| `armor_fraction(damage, armor, toughness)` | Armor reduction fraction before a weapon changes it. |
| `damage_after_absorb(damage, fraction)` | Damage after that fraction. |
| `damage_after_magic_absorb(damage, protection)` | Damage after protection points. The cap is 20 points. |
| `damage_after_resistance(damage, amplifier)` | Damage after the Resistance effect. Amplifier `-1` means no effect. |
| `split_absorption(damage, absorption)` | Health loss and the absorption that remains. |
| `apply_defenses(input)` | Armor, then resistance, then protection, then absorption. |
| `hurt_gate(...)` | Invulnerability frames. A weaker hit in the first 10 ticks does not apply. |
| `scale_mob_damage(amount, difficulty)` | Difficulty scale for damage that scales. |
| `armor_durability_loss(damage)` | Durability loss on hurt armor: `max(1, damage / 4)`. |
| `damage_type_is(kind, tag)` | Whether a damage type is in a generated damage-type tag. |
| `EffectList.add`, `remove`, `tick_start`, `tick_end` | Add, remove and tick mob effects. The caller applies the events. |
| `effect_action(id, amplifier, inverted)` | The tick action for one effect. |
| `should_apply_effect_tick(id, tick_count, amplifier)` | Whether this tick applies that action. |
| `effect_modifiers(effect)` | Attribute modifiers for that effect and amplifier. |
| `absorption_on_start(amplifier)` | Absorption hearts when the effect starts: 4 per level. |
| `eat(state, food, modifier)` | Add food and saturation. Saturation gain is food times modifier times 2. |
| `tick_food(state, health, max_health, regen, difficulty)` | One food tick. Returns heal amount and whether to apply starve damage. |
| `damage_type(kind)` | The generated damage type: message id, scaling, exhaustion, effects, death message type. |
| `scales_with_difficulty(kind, caused_by_living_non_player)` | Whether that type scales for this cause. |

## Decisions

- The same functions serve players and mobs. The caller owns state.
- Damage-type tags come from `vanilla`. This package does not copy the tag table.
- `pkg/gameplay` still has a copy of the first four functions. That copy goes away when gameplay switches to this package.

## Gaps

- Enchantment point totals, shields, knockback, hunger and death messages are not in this package yet.
- Saved effect tags are not in this package yet.
- The numeric tests pin the vanilla formulas. A vanilla server reading is still required for each new rule before the rule is called proven.
