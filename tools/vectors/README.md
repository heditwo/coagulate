# tools/vectors

This tool writes test vectors for data components and item stacks. It runs the vanilla 26.4.1
server jar in a JVM. The vectors are Mojang-derived. They go to `~/.cache/coagulate/vectors/26.4.1/`
and must not go into Git.

## Use

```sh
tools/vectors/vectors.sh
```

The script compiles `generator/coagulate/vectors/Vectors.java` against the server jar and its
libraries, then runs it with at most 2 GiB of heap. If the jar is not in the cache, the script
runs `tools/vanilla/datagen.sh` first. A run takes approximately one minute.

## Output

All files are JSON Lines (one JSON object on each line), except `registries.json`.

| File | Contents |
|---|---|
| `components.jsonl` | One data component value on each line. |
| `stacks.jsonl` | One item stack on each line. |
| `items.jsonl` | The default components of each item, in codec form. |
| `registries.jsonl` | The entries of each registry, in network id order. |
| `registries.json` | The same entries as one JSON object. |

A line of `components.jsonl` has these fields:

- `component`: the component type, for example `minecraft:food`.
- `source`: `default` (the default value of an item) or `sample` (a line of `samples.snbt`).
- `input`: the SNBT of the input value.
- `codec`: the SNBT that the vanilla codec gives after decode and encode with `NbtOps`.
- `hash`: the CRC32C hash of the value (`HashOps.CRC32C_INSTANCE` with the registries), as the
  server calculates it for container clicks.
- `wire`: the hex bytes of the stream codec of the component.
- `error`: the message of the vanilla codec when it refuses the input. Then there is no `codec`.
- `transient`: `true` for a component without a codec. Then there is only `wire`.

A line of `stacks.jsonl` has these fields:

- `codec`: the SNBT of the stack in codec form (`ItemStack.OPTIONAL_CODEC`).
- `wire`: the hex bytes of `ItemStack.OPTIONAL_STREAM_CODEC`.
- `untrusted`: the hex bytes of `ItemStack.OPTIONAL_UNTRUSTED_STREAM_CODEC`.
- `hashed`: the hex bytes of `HashedStack.STREAM_CODEC` for `HashedStack.create`.

## Inputs

The inputs are the default components of all items in `BuiltInRegistries.ITEM`, and the lines of
`samples.snbt`. `samples.snbt` is hand-made and is in Git. Add lines to it when a component needs
more tests. Each line is `<component> <SNBT>` or `stack <SNBT>`. Inputs that vanilla refuses are
also useful: the vector then has an `error`.

The stacks are: the empty stack, the default stack of each item (count 1 and the maximum count),
one stack for each valid sample, stacks with many components, and the `stack` lines.

## Registries

The tool loads the registries as the dedicated server does: `WorldLoader.load` with the vanilla
pack and the default data pack configuration. Thus the network ids of the synchronized registries
are the ids that the server sends in the Registry Data packets. The golden test
`vanilla.Registry ids match the ids of the vanilla server` in `pkg/item` compares
`registries.jsonl` with `vanilla.Registry`. In 26.4.1 all registries that `vanilla.Registry` knows
have the same ids.

## Order of entries

The tests read the SNBT, which has its compound keys in alphabetical order. The vanilla
`CompoundTag` is a Java `HashMap`. Keys in the same bucket keep the order in which they were put
into the map, so the order of a decoded map can change the network bytes. Thus the tool decodes
each value from a tag that it parses from the printed SNBT. Then the vanilla bytes follow from the
SNBT that the tests read. For the same reason, the tool decodes each stack again from its printed
codec form before it writes the stack.

## Values that vanilla does not repeat

Some bytes depend on Java identity hash codes, so they change from one vanilla run to the next
one:

- The enchantment maps (`enchantments`, `stored_enchantments`) use `Object2IntOpenHashMap` with
  `Holder` keys. The order of the entries on the network changes.
- `HashedStack` keeps its components in an `IdentityHashMap` and a `HashSet`. The order of the
  entries changes. Only the client writes this value.

To see these values, run the tool two times and compare the results by key. The second run
changes the identity hash codes with a warm-up:

```sh
COAGULATE_VECTORS_JAVA_OPTS="-Dcoagulate.vectors.warmup=7" tools/vectors/vectors.sh
```

In such a comparison, only the values above changed. The tests in `pkg/item` compare these values
by what they decode to, not byte by byte.