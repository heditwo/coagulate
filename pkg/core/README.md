# core

Shared primitives for all layers (L0). Pure code: no IO, no capabilities, no dependencies.

## Contents

| File | Contents |
|---|---|
| `errors.blood` | `InvalidIdentifier`, `OutOfRange` |
| `uuid.blood` | `Uuid` (`nil`, `text`) and `offline_uuid` |
| `identifier.blood` | `Identifier` (`new`, `minecraft`, `parse`, `text`), `valid_namespace`, `valid_path` |
| `block_pos.blood` | `BlockPos` (`in_range`, `pack`, `unpack`) and the `POSITION_*` limits |
| `section_pos.blood` | `SectionPos` (`pack`, `unpack`) |
| `chunk_pos.blood` | `ChunkPos` (`pack`, `unpack`) |
| `vec3.blood` | `Vec3`: x, y, z as f64 |
| `vec3i.blood` | `Vec3i`: x, y, z as i32 |
| `position_maps.blood` | The iteration order of vanilla's hash maps of `BlockPos`: `FastutilPositions` (fastutil Object2ObjectOpenHashMap: inserts, backward-shift removals, growth and shrinking), `JavaHashPositions` (java.util.HashMap or HashSet: bins, resizes, the resize when a bin reaches 9 entries under 64 slots, red-black tree bins), `fastutil_order`, `java_hash_order`, `block_entities_save_order` (ChunkAccess.getBlockEntitiesPos). Checked against fastutil 8.5.19 and Java 25 (golden test in pkg/blocks) and a vanilla save capture. |

## Decisions

- The packed forms (`pack`, `unpack`) are the vanilla Long forms. They are used by the network protocol and by saved worlds, so they are here and not in `protocol`.
- `pack` fails with `OutOfRange` when a coordinate does not fit. `unpack` accepts every value.
- The wire encoding (`Reader`, `Writer`) stays in `protocol`.
- The name `core` is the name from `docs/architecture.md`. It is not the Blood `pkg/core` package.

## Geometry and Java math (from pkg/entity)

| File | Content |
|---|---|
| `vec3.blood` | `Vec3` operations in vanilla's arithmetic order (add, scale, normalize, distance, with) |
| `aabb.blood` | `Aabb` (vanilla `AABB`): offset, expand, inflate, intersect, clip; `Direction` with `opposite` and `normal`; `axis_step_order` |
| `axis.blood` | `Axis` and its cycles |
| `mth.blood`, `mth_tables.blood` | Java `Math.min/max/clamp` (NaN and -0.0 rules), `Mth.floor/lfloor/equal/lerp`, the `Mth.sin` table, `Mth.atan2` with Java's lookup tables, `fastInvSqrt`, degree helpers |
| `random.blood` | `LegacyRandom`: Java's LegacyRandomSource with vanilla's float/double units and gaussian |

These are verified through pkg/entity's golden tests (physics traces against vanilla).

## Java number text

`java_number.blood`: `java_double(v)` and `java_float(v)` give Java's `Double.toString` and `Float.toString` (shortest digits, plain form for 1e-3 <= |v| < 1e7, else `d.dddE<exp>`). `java_fixed(v, digits)` gives `String.format("%.<digits>f", v)`. Vanilla uses these forms in messages, SNBT and codec error texts.

## Java UTF-8 decoding

`java_utf8.blood`: `java_utf8(bytes)` decodes UTF-8 as vanilla's Netty strings do: malformed input becomes U+FFFD by the rules at the top of the file.

Provenance: the decoder was implemented from knowledge of the JDK UTF-8 decoder's rules and of Netty's behaviour. The first version (protocol commit e4f1aca) used the JDK's structure and helper names from memory; it was then restated from the observed rules. No source file was copied and no source revision is claimed. The tests verify the behaviour only: 31 fixed vectors and 200,000 generated inputs, with expected output hashes recorded from Netty 4.2.19 on Java 25 (the generator and the hash are the same in the test and in the Java program that recorded them).

## Java URI

`java_uri.blood`: `java_uri_parse(text)` is `new URI(text)`: the RFC 2396 grammar as Java 25 implements it (scheme, opaque part, server-based authority with the registry-based fallback, IPv4 and IPv6 literals, port, path, query, fragment, the escape rule and the non-ASCII "other" characters). It returns the scheme, or a `JavaUriError` whose `message()` is `URISyntaxException.getMessage` (reason, UTF-16 index, input). `untrusted_uri.blood`: `parse_untrusted_uri(text)` is `Util.parseAndValidateUntrustedUri` (http or https only). Users: the open_url click event (`component`) and the bug-report link (`server/config`).

Known limits: the error text always has the index and the input, as in the captured vanilla text; a JDK with `jdk.includeInExceptions` unset prints neither. The parse keeps only the scheme (host, port, user info and the other parts are checked but not returned). Provenance: restated in Blood from the grammar and the Java 25 parser's behaviour (order of checks, error texts, indexes); no source copied. Only manual checks were made against expected messages; the vanilla vector (`https://ex ample.com`) is in `component` golden tests.
