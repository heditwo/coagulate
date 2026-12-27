# component

Data component values, their schemas and every item stack codec of vanilla Minecraft Java Edition 26.4.1: the network form (normal, untrusted and hashed stacks), the NBT (codec) form, SNBT normalisation and the CRC32C hash that the client sends in container clicks. It sits in layer L2 (docs/architecture.md) so that `protocol`, `anvil` and `item` use one codec.

Dependencies: `nbt`, `vanilla`. Caps: none.

## Public API

- `component.Schemas.vanilla()`: the schemas of all components (build once, read-only after). `s.load_defaults()`: the default components of every item from pkg/vanilla.
- `component.Stack { item, count, patch }`, `Stack.empty()`, `Stack.of(item, count)`, `is_empty()`, `with_count(n)`; `component.HashedStack`.
- Component access: `s.get(st, kind)`, `s.set`, `s.remove`, `s.has`, `s.get_int`, `same_item_same_components(a, b)`, `stacks_match(a, b)`; typed readers such as `food_of`, `tool_of`, `equippable_of`, `container_items`.
- Network: `s.write_stack` / `s.read_stack`, `write_stack_untrusted` / `read_stack_untrusted`, `write_patch` / `read_patch`, `HashedStack.decode` / `encode`, `s.hashed(st)`, `s.hash_matches(h, st)`, byte helpers `s.stack_bytes(st)` and `s.read_stack_at(bytes)`. `component.Reader` / `component.Writer` are the small wire primitives (pkg/component does not depend on pkg/protocol).
- NBT: `st.to_codec(s)`, `Stack.from_codec(s, tag)`; SNBT input goes through `s.normalize(node, tag)`.

## Values

A data component value is kept in its vanilla codec form as an `nbt.Tag`: the NBT that vanilla
saves to disk. Booleans are bytes (0 or 1). One schema node gives all other forms of the value:

- `Schemas.normalize(node, tag)` decodes and encodes the value like the vanilla codec with
  `NbtOps`. It accepts the lenient input forms that vanilla accepts and gives the canonical form.
  It fails with `Invalid` when vanilla refuses the value.
- `Schemas.hash(node, tag)` gives the CRC32C hash of vanilla's `HashOps`. The client sends these
  hashes for item stacks in a container click.
- `Schemas.write(node, tag, writer)` and `Schemas.read(node, reader, depth)` are the vanilla
  stream codec: the network form.

## Files

| File | Contents |
|---|---|
| `schema.blood` | Node kinds, the `Schemas` arena and builder helpers (`req`, `opt`, `dflt`, `lenient`). |
| `hash.blood` | `HashOps` with CRC32C. |
| `normalize.blood` | The codec decode and encode. Text components. Java `HashMap` order. |
| `wire.blood` | The stream codecs. |
| `stack.blood` | `Stack`, component patches, network and codec forms of stacks, `HashedStack`. |
| `json.blood` | JSON to codec-form NBT, and the item defaults (`load_defaults`). |
| `bytes.blood` | `Reader`, `Writer`, `DecodeError`, identifiers, byte helpers for other packages. |
| `custom.blood` | Values that the generic nodes cannot express (book pages, typed entity data, containers, profiles). |
| `components*.blood` | The schema of each vanilla component (`Schemas.vanilla()`). |
| `golden_tests.blood` | Tests against vanilla vectors. |

## Schemas

Each component has one `ComponentDef` with a node. A node of `NONE` means that the schema is not
written yet.

- List record fields in the order of the stream codec. A field that the codec has but the stream
  codec does not have uses `.on_wire(.Skip)`.
- `optionalFieldOf(name, default)`: use `dflt(...)`. The codec omits the field when the value is
  equal to the default. The stream codec writes the value.
- `optionalFieldOf(name)` without a default: use `opt(...)`. The stream codec writes a boolean and
  then the value.
- `lenientOptionalFieldOf(name, default)`: use `lenient(...)`. A value that does not decode
  becomes the default.
- A component without a stream codec uses `def_nbt`: vanilla sends the codec form as NBT.
- A component without a codec uses `def_transient`: vanilla does not save it.

## Order of entries

Vanilla's `CompoundTag` is a Java `HashMap`. A map or a component patch that vanilla decodes from
NBT keeps the iteration order of that `HashMap`. The stream codec writes the entries in that
order. `java_key_order` gives this order, and `java_ordered` gives a tag with this order for NBT
on the network.

The enchantment maps (`enchantments`, `stored_enchantments`) are different. Vanilla keeps them in
an `Object2IntOpenHashMap` with keys that use the identity hash code of the Java object. Thus the
order on the network changes from one vanilla run to the next one. The client does not use the
order.

## Vanilla vectors

`tools/vectors/vectors.sh` runs the vanilla server jar and writes test vectors to
`~/.cache/coagulate/vectors/26.4.1/`. Refer to `tools/vectors/README.md`. The golden tests read these
files. When the files are not there, the tests pass and do nothing.

Run the tests in a scratch workspace:

```sh
blood test pkg/item -k vanilla
```

To check only some components, set `COAGULATE_ITEM_VECTORS` to a list of names with commas between
them. Add `stack` to also check the item stack vectors:

```sh
COAGULATE_ITEM_VECTORS=food,minecraft:tool,stack blood test pkg/item -k vectors
```

Each run writes all failures to `~/.cache/coagulate/vectors/26.4.1/report-item.txt`. Each failure
gives the component, the input and the difference. The report also lists the components that
have no schema.