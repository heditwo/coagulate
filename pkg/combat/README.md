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
| `EffectList.add`, `force_add`, `remove`, `remove_all`, `tick_start`, `tick_end`, `Effect.scaled` | Add, remove and tick mob effects. The caller applies the events. |
| `can_be_affected(entity_type, id)` | The immune_to entity type tags for seven effects. |
| `effect_action(id, amplifier, inverted)` | The tick action for one effect. |
| `instantaneous_action(id, amplifier, scale, inverted, origin)` | applyInstantaneousEffect for splash potions and clouds: scaled heal and harm, indirect magic from an entity. |
| `should_apply_effect_tick(id, tick_count, amplifier)` | Whether this tick applies that action. |
| `effect_modifiers(effect)` | Attribute modifiers for that effect and amplifier. |
| `absorption_on_start(amplifier)` | Absorption hearts when the effect starts: 4 per level. |
| `eat(state, food, modifier)` | Add food and saturation. Saturation gain is food times modifier times 2. |
| `tick_food(state, health, max_health, regen, difficulty)` | One food tick. Returns heal amount and whether to apply starve damage. |
| `eat_food`, `saturation_by_modifier`, `consume_sound_pitch`, `burp_pitch` | Eating a food component, and the consume and burp pitches in draw order. |
| `player_hurt_sound(effects)` | DamageEffects: the player hurt sound. |
| `damage_type(kind)` | The generated damage type: message id, scaling, exhaustion, effects, death message type. |
| `scales_with_difficulty(kind, caused_by_living_non_player)` | Whether that type scales for this cause. |
| `food_from_tag`, `food_to_tag`, `has_enough_food`, `needs_food` | Saved food fields and the food level checks. |
| `effect_to_tag`, `effect_from_tag`, `EffectList.to_tag`, `effect_list_from_tag` | Saved `active_effects`. Fields equal to their default are left out. `show_icon` is always written. |
| `Tracker.record_damage`, `recheck_status`, `combat_duration` | Damage history and combat status. The caller runs onEnterCombat and onLeaveCombat from `StatusChange`. |
| `fell_from_location(climbable_state, in_water)` | The fall location id from the last climbable block (by class chain) or water. |
| `Tracker.death_message(victim, kill_credit)` | The death message as a text component in codec form. |
| `entity_source`, `projectile_source`, `fireball_source`, `explosion_source`, `Source.is_direct` | DamageSources: the type and the two entities of a source. |
| `ActiveLocationEffects.was_active`, `step`, `finish`, `remove` | Which location_changed effects are active per slot and enchantment (frost walker, soul speed). |
| `location_changed_actions`, `location_deactivated_actions` | What a change asks for: attribute modifiers with the slot suffix, or an entity effect to run. |
| `replace_disk_positions` | The ReplaceDisk block positions in vanilla order. The caller tests the predicate and sets the block. |
| `enchant_from_provider(sch, stack, provider, special_multiplier, random)` | EnchantmentHelper.enchantItemFromProvider: by_cost, by_cost_with_difficulty, single. |
| `world_actions(effect, level, target, x, y, z, level_random)` | Plans for the world-acting entity effects: apply_impulse (look quaternion as JOML computes it), explode, summon_entity, replace_block, set_block_properties, run_function. |
| `sample_float_provider(provider, random)` | FloatProvider in codec form on an entity random (all four types). |
| `spawn_particles_plan(effect, source, x, y, z, random)` | SpawnParticlesEffect: position, velocity and speed in vanilla draw order. |
| `knockback_motion` | LivingEntity.knockback: resistance, the random redraw of a zero direction, the ground lift. |
| `attack_strength_delay`, `attack_strength_scale`, `base_damage_scale` | Player attack charge. |
| `effect_particle`, `EffectList.particles`, `all_ambient`, `effect_added_sound`, `effect_flags` | Effect visuals, including the effects with their own particle type. |
| `EffectList.dig_speed_amplification`, `has_water_breathing`, `should_refill_air` | MobEffectUtil checks. |
| `oozing_slime_count`, `weaving_cobweb_count`, `infested_silverfish_count`, `wind_charged_gust_strength` | The numbers for the effects that act on the world. The caller spawns or places. |

## Vanilla readings

`tools/combat/probe_damage.py` starts one private vanilla server on the x570 (`x570-run`), reads health, saved effects and named-mob death messages over RCON, and stops the server. `tools/combat/probe_food.py` does the same with one test client (`harness/joinkit`) for player food and regeneration. The tests marked `lab:` hold those readings.

## Decisions

- The same functions serve players and mobs. The caller owns state.
- Damage-type tags come from `vanilla`. This package does not copy the tag table.
- `pkg/gameplay` still has a copy of the first four functions. That copy goes away when gameplay switches to this package.

## Gaps

- Enchantment point totals, shields and knockback are not in this package yet.
- The caller finds the display names, because they need items, and the last climbable position.
- The numeric tests pin the vanilla formulas. A vanilla server reading is still required for each new rule before the rule is called proven.
