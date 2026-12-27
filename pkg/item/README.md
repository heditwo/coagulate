# item

Item stack behaviour of vanilla Minecraft Java Edition 26.4.1 on top of `component` (which holds the stack type, the data component values and every stack codec): maximum stack size, durability and stacking rules.

Dependencies: `nbt`, `vanilla`, `component`. Caps: none.

## API

- `item.max_stack_size(s, st)`, `item.max_damage(s, st)`, `item.damage(s, st)` (clamped as vanilla's getDamageValue), `item.is_damageable(s, st)` (isDamageableItem), `item.is_stackable(s, st)`.

`s` is the `component.Schemas` that the caller loaded once (`component.Schemas.vanilla()` and `load_defaults()`).
