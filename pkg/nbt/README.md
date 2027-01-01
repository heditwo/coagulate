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
| `path.blood` | `Path`, `PathNode`, `PathError`: read paths and select or change tags |
| `snbt_write.blood` | SNBT writer |
| `snbt_grammar.blood` | SNBT parser (vanilla `SnbtGrammar`), `SnbtError` |
| `snbt_strings.blood` | SNBT quoted strings, escapes, `uuid(..)` text |
| `snbt_names.blood` | Unicode character names for `\N{name}` escapes (generated) |
| `*_tests.blood` | Tests |

## Tag tree

`Tag` has one variant for each of the 13 tag types. A `Compound` keeps its entries in insertion order. `Compound.put` replaces the value of a key that exists, at the same position.

```blood
let c = nbt.Compound.new()
c.put_string("name", "Bananrama")
c.put("pos", nbt.Tag.list([.Double { value: 1.0 }, .Double { value: 64.0 }]))
let tag = nbt.Tag.compound(move c)
```

A `List` can hold items of different types, as in vanilla 26.4.1. Its `kind` is the element type on the wire: the shared item type, or `Compound` for mixed items, where each item that is not a plain compound is written as `{"": item}` and read back without the wrapper. An empty list is written with element type `End`, as vanilla does. `ByteArray` keeps raw `u8` bytes. NBT bytes are signed: use `to_i8()`.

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
| `surrogates` | `.Keep` | What to do with a lone UTF-16 surrogate in a string. |

Presets: `Options.network()` (2 MiB), `Options.uncompressed()` (100 MiB), `Options.file()` (no quota). The decoder always checks a length against the remaining input before it allocates, also with no quota.

Quota units, as in vanilla: compound 48, compound entry 36 (once for each distinct key), compound key 28 + 2 for each UTF-16 unit, list 36 + 4 for each item, string 36 + 2 for each UTF-16 unit, byte 9, short 10, int 12, long 16, float 12, double 16, arrays 24 + item size for each item.

The decoder never traps. Each failure is an `Error { at, fault }`, where `at` is the byte offset. Faults: `UnexpectedEnd`, `InvalidTagType`, `MissingListType` (list of `End` with items), `NegativeLength`, `DepthLimit`, `QuotaExceeded`, `MalformedString`, `TrailingBytes`.

The file form (`encode_named`, `write_named`) writes a string or key longer than 65,535 modified UTF-8 bytes as the empty string, as vanilla `NbtIo.write` does. The network form refuses it. The encoder refuses a list with items of the wrong type, an `End` tag in a list or compound, more than 2,147,483,647 items, and more than 512 levels.

## Modified UTF-8

NBT strings use Java "modified UTF-8": U+0000 is `C0 80`, and a code point above U+FFFF is a surrogate pair of two 3-byte sequences. `encode_mutf8`, `decode_mutf8` and `mutf8_len` are public.

The decoder accepts what Java `DataInput.readUTF` accepts: overlong 2-byte and 3-byte forms and a raw `00` byte. It refuses 4-byte sequences, bad continuation bytes and cut sequences. A Blood `str` must be valid UTF-8, so a lone surrogate becomes U+FFFD (`Surrogates.Replace`) or a failure (`Surrogates.Reject`).

## SNBT

`to_snbt(tag)` gives compact text, for example `{name:"Bananrama",count:3b}`. `to_snbt_pretty(tag, indent)` gives the form of vanilla's `SnbtPrinterTagVisitor`: sorted keys with the structure-template key order, indentation of `indent` spaces, and compact structure paths. `Tag` and `Compound` implement `std.Show` with the compact form.

The SNBT parser is the vanilla 26.4.1 `SnbtGrammar`. It is the only SNBT parser in Coagulate: commands and test fixtures use it.

| Function | Vanilla | Use |
|---|---|---|
| `read_snbt(text, start) -> Result<(Tag, u64), SnbtError>` | `TagParser.parseAsArgument` | Reads one value at byte offset `start`. Gives the tag and the byte offset after it. Use it for command arguments. |
| `parse_snbt_full(text) -> Result<Tag, SnbtError>` | `TagParser.parseFully` | Reads one value that fills all of `text`. Whitespace after the value is allowed. |
| `parse_snbt(text) -> Tag fails { SnbtError }` | `TagParser.parseFully` | The same as `parse_snbt_full`, for use with `?`. |
| `parse_snbt_compound(text) -> Compound fails { SnbtError }` | `TagParser.parseCompoundFully` | The value must be a compound. |

The parser reads compounds, lists with items of different types, `[B;..]`, `[I;..]`, `[L;..]`, quoted and unquoted strings, `true` and `false` (any case), number suffixes `b s i l f d`, signs, `_` separators, `0x` and `0b` prefixes, `u` and `s` signedness marks (`255ub` is `-1b`), and the operations `bool(..)` and `uuid(..)`. Escapes: `\\ \" \' \n \t \r \b \f \s \xNN \uNNNN \UNNNNNNNN \N{name}`.

A failure is `SnbtError { at, key, arg }`:

- `at` is the byte offset of the cursor in `text`.
- `key` is the vanilla translation key of the message, for example `snbt.parser.number_parse_failure` or `argument.literal.incorrect`.
- `arg` is the single argument of the message, or `""` when the message has no argument.

The parser gives the same key, argument and cursor as vanilla. When the value is not a compound, `parse_snbt_compound` fails with the key `argument.nbt.expected.compound` and `at` 0, because vanilla gives no cursor.

Notes:

- A Blood `str` cannot hold a lone UTF-16 surrogate. A lone `\uD800` escape becomes U+FFFD.
- The parser refuses values that nest deeper than 512 levels, so that hostile text cannot use all of the stack. Vanilla has no limit.
- The writer gives `NaNf`, `Infinityd`, empty keys as `""` and `END` for `Tag.End`. Vanilla SNBT does not read these forms back: `NaNf` is read as a string.
- A float or double of -0.0 is 0.0 in every reader and writer, and in `Compound.put` (also inside float and double lists) and the visitor collector, as `FloatTag.valueOf` and `DoubleTag.valueOf` give the shared `ZERO`. So vanilla NBT never holds -0.0.

## Decisions

- Duplicate compound keys: the last value wins, at the position of the first key. The decoder finds duplicates with a sort when the compound ends, so hostile input cannot make it slow. Then it counts the 36 entry units for each distinct key. Vanilla counts them after each new key, but the count only grows, so the same inputs exceed the quota.
- A list with an element type that is not 0 to 12 is accepted when its length is 0, as in vanilla. It becomes an empty list.
- The root name of a file tag is not counted in the quota, as in vanilla. A name that is not valid modified UTF-8 reads as "" (vanilla skips the name bytes without decoding them). `read_named` leaves bytes after the root tag unread, as NbtIo.read does; `decode_named` refuses them. Floats and doubles are written with Java's canonical NaN.
- A lone surrogate is replaced by default, because vanilla accepts such strings.
- Recursion depth is the nesting depth, which `max_depth` limits.

## Tests

```sh
blood test pkg/nbt
blood test pkg/nbt/property_tests.blood --seeds 0:3000
blood test pkg/nbt/property_tests.blood --fuzz 40s
```

The SNBT corpus test compares the parser with replies of the vanilla server in `~/.cache/coagulate/commands-lab/snbt/corpus.jsonl`. When the file is not there, the test stops and passes.

The test vectors are written by hand from the NBT specification and from `research/15-packet-framing-vectors.md`. The package has no Mojang files and no files from other projects.
