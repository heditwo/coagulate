# nbt

The `nbt` package reads and writes Minecraft NBT (Named Binary Tag) data. It is pure code: it has no capabilities and does no IO. Compression (gzip, zlib) is not in this package.

## Contents

| File | Contents |
|---|---|
| `tag.blood` | `TagType`, `Tag`, `Compound`, `Entry`, equality |
| `mutf8.blood` | Java modified UTF-8 encoder and decoder |
| `options.blood` | `Options` (limits), `Error`, `Fault`, `EncodeError`, `EncodeFault` |
| `decode.blood` | Binary decoder, file form and network form |
| `encode.blood` | Binary encoder, file form and network form |
| `snbt_write.blood` | SNBT writer |
| `snbt_parse.blood` | SNBT parser |
| `*_tests.blood` | Tests |

## Tag tree

`Tag` has one variant for each of the 13 tag types. A `Compound` keeps its entries in insertion order. `Compound.put` replaces the value of a key that exists, at the same position.

```blood
let c = nbt.Compound.new()
c.put_string("name", "Bananrama")
c.put("pos", nbt.Tag.list([.Double { value: 1.0 }, .Double { value: 64.0 }]))
let tag = nbt.Tag.compound(move c)
```

A `List` has an element type (`kind`). An empty list keeps its element type, so the encoder writes the type that the decoder read. `ByteArray` keeps raw `u8` bytes. NBT bytes are signed: use `to_i8()`.

`==` compares the structure. The order of compound entries counts. Floats compare by bits.

## Binary NBT

| Function | Use |
|---|---|
| `decode_network(data, opts) -> Tag` | Network NBT (no root name, since 1.20.2). All of `data` must be one tag. |
| `read_network(data, opts) -> Decoded` | Network NBT at the start of `data`. `consumed` tells where the tag ends. Use this in packet decoders. |
| `decode_named(data, opts) -> Decoded` | File NBT (named root). All of `data` must be one tag. |
| `read_named(data, opts) -> Decoded` | File NBT at the start of `data`. |
| `encode_network(tag) -> Vec<u8>`, `write_network(mut out, tag)` | Network NBT. |
| `encode_named(name, tag) -> Vec<u8>`, `write_named(mut out, name, tag)` | File NBT. |

A single `00` byte is `Tag.End`. Packets use it for "no value". `decode_named` accepts a root of any type. Vanilla files have a compound root: check `tag.as_compound()` if you need one.

The `write_*` functions append to `out`. If they fail, `out` keeps its old length.

## Limits

`Options` limits the decoder:

| Field | Default | Meaning |
|---|---|---|
| `max_depth` | 512 | Nested compounds and lists. The root container is level 1. 512 levels are accepted, 513 are refused. |
| `quota` | 2,097,152 | Approximate memory, counted as vanilla `NbtAccounter` counts it. |
| `surrogates` | `.Replace` | What to do with a lone UTF-16 surrogate in a string. |

Presets: `Options.network()` (2 MiB), `Options.uncompressed()` (100 MiB), `Options.file()` (no quota). The decoder always checks a length against the remaining input before it allocates, also with no quota.

Quota units, as in vanilla: compound 48, compound entry 36, list 37 + 4 for each item, string 36 + 2 for each UTF-16 unit (keys too), byte 9, short 10, int 12, long 16, float 12, double 16, arrays 24 + item size for each item.

The decoder never traps. Each failure is an `Error { at, fault }`, where `at` is the byte offset. Faults: `UnexpectedEnd`, `InvalidTagType`, `MissingListType` (list of `End` with items), `NegativeLength`, `DepthLimit`, `QuotaExceeded`, `MalformedString`, `TrailingBytes`.

The encoder refuses a string longer than 65,535 modified UTF-8 bytes, a list with items of the wrong type, an `End` tag in a list or compound, more than 2,147,483,647 items, and more than 512 levels.

## Modified UTF-8

NBT strings use Java "modified UTF-8": U+0000 is `C0 80`, and a code point above U+FFFF is a surrogate pair of two 3-byte sequences. `encode_mutf8`, `decode_mutf8` and `mutf8_len` are public.

The decoder accepts what Java `DataInput.readUTF` accepts: overlong 2-byte and 3-byte forms and a raw `00` byte. It refuses 4-byte sequences, bad continuation bytes and cut sequences. A Blood `str` must be valid UTF-8, so a lone surrogate becomes U+FFFD (`Surrogates.Replace`) or a failure (`Surrogates.Reject`).

## SNBT

`to_snbt(tag)` gives compact text, for example `{name:"Bananrama",count:3b}`. `to_snbt_pretty(tag, indent)` adds line breaks. `Tag` and `Compound` implement `std.Show` with the compact form.

`parse_snbt(text)` and `parse_snbt_compound(text)` read SNBT for test fixtures. They accept compounds, lists, `[B;..]`, `[I;..]`, `[L;..]`, quoted and unquoted strings, `true`, `false`, number suffixes `b s i l f d`, signs, `_` separators, `0x` and `0b` prefixes, and `u`/`s` signedness marks (`255ub` is `-1b`). Escapes: `\\ \" \' \n \t \r \b \f \s \xNN \uNNNN \UNNNNNNNN`.

Differences from vanilla SNBT:

- Heterogeneous lists and SNBT operations (`bool(..)`, `uuid(..)`) are not supported. A list with items of different types is an error.
- `NaNf`, `Infinityf`, `-Infinityf` and the `d` forms are accepted, because the writer uses them for non-finite floats.
- A `0x` or `0b` number without a signedness mark may use the unsigned range of its type (`0xFFFFFFFF` is `-1`).
- `END` is the text of `Tag.End`. The parser does not read it.

## Decisions

- Duplicate compound keys: the last value wins, at the position of the first key. The decoder finds duplicates with a sort when the compound ends, so hostile input cannot make it slow. Vanilla counts 36 quota units only for a new key; this decoder counts 36 for each entry, so input with duplicate keys can reach the quota sooner than in vanilla.
- A list with an element type that is not 0 to 12 is refused also when its length is 0. Vanilla accepts it.
- The root name of a file tag is read and checked as modified UTF-8, but it is not counted in the quota, as in vanilla.
- A lone surrogate is replaced by default, because vanilla accepts such strings.
- Recursion depth is the nesting depth, which `max_depth` limits.

## Tests

```sh
blood test pkg/nbt
blood test pkg/nbt/property_tests.blood --seeds 0:3000
blood test pkg/nbt/property_tests.blood --fuzz 40s
```

The test vectors are written by hand from the NBT specification and from `research/15-packet-framing-vectors.md`. The package has no Mojang files and no files from other projects.
