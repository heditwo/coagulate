# 15 — Packet Framing, Wire Format, and Test Vectors

**Status:** Research only. Written 2026-12-26.
**Primary baseline:** Minecraft: Java Edition 26.3, protocol 777 (Minecraft Wiki protocol pages). 26.4 snapshots add changes to the handshake and status response; see notes below.
**Conventions:** Hex bytes are space-separated. "Payload" means Packet ID + Data. All multi-byte integers are big-endian except VarInt/VarLong. Statements marked *unverified* need a check against the vanilla jar or a packet capture before Coagulate depends on them.

## Summary

Coagulate's wire layer must handle a compact but adversarial binary protocol: 7-bit-group VarInts and VarLongs, length-prefixed UTF-8 strings with two independent limits (bytes and UTF-16 code units), length-prefixed frames capped at a 3-byte length prefix and 2^21-1 bytes, optional zlib compression keyed by a threshold, a legacy pre-1.7 ping that bypasses framing, a JSON status payload, NBT-encoded text components, and item stacks expressed with registry-ID data components.

The most important traps are not the happy-path encodings. They are: non-canonical VarInts, negative or oversized lengths, decompression bombs, NBT depth/size bombs, modified UTF-8 inside NBT strings (different from protocol String UTF-8), the JSON/NBT text component split, and per-version registry ID tables for items and data component types. The concrete vectors below give Coagulate a starting golden corpus. The fuzzing section lists the mutation classes and safety invariants a packet codec must hold under hostile input.

## Key findings

### 1. VarInt and VarLong

VarInt: signed 32-bit, 1–5 bytes. VarLong: signed 64-bit, 1–10 bytes. Each byte carries 7 data bits plus a continuation bit (0x80 = more bytes follow). Groups are little-endian (least significant first). They are **not** ZigZag encoded and **not** Protocol Buffers wire-compatible: negatives are two's-complement values and always take the maximum byte count. Within the allowed byte count, overlong encodings are explicitly allowed (for example 1 encoded as 0x81 0x00)... *but see the packet length rule below.*

| Type | Value | Hex bytes |
|---|---|---|
| VarInt | 0 | 00 |
| VarInt | 1 | 01 |
| VarInt | 127 | 7f |
| VarInt | 128 | 80 01 |
| VarInt | 255 | ff 01 |
| VarInt | 25565 | dd c7 01 |
| VarInt | 2097151 | ff ff 7f |
| VarInt | 2147483647 | ff ff ff ff 07 |
| VarInt | -1 | ff ff ff ff 0f |
| VarInt | -2147483648 | 80 80 80 80 08 |
| VarLong | 0 | 00 |
| VarLong | 128 | 80 01 |
| VarLong | 2147483647 | ff ff ff ff 07 |
| VarLong | 9223372036854775807 | ff ff ff ff ff ff ff ff 7f |
| VarLong | -1 | ff ff ff ff ff ff ff ff ff 01 |
| VarLong | -2147483648 | 80 80 80 80 f8 ff ff ff ff 01 |
| VarLong | -9223372036854775808 | 80 80 80 80 80 80 80 80 80 01 |

Non-canonical and rejection vectors:

| Input | Meaning | Expected handling |
|---|---|---|
| 81 00 | 1 in 2 bytes | Accept as value 1 |
| 81 80 00 | 1 in 3 bytes | Accept as value 1; as a packet length field, 3 bytes is the maximum |
| 81 80 80 00 | 1 in 4 bytes | Reject as a **packet length** (length field must not exceed 3 bytes) |
| 80 80 80 80 80 00 | 6-byte VarInt | Reject (more than 5 bytes) |
| 80 80 80 80 80 | 5 bytes, continuation bit still set | Reject (needs a 6th byte) |
| (nothing) / 80 | Truncated VarInt | Reject; do not block waiting forever |
| ff ff ff ff 0f as length | -1 | Reject as negative/oversized frame length |
| ff ff ff ff ff ff ff ff ff 01 | VarLong -1 | Accept as signed 64-bit -1 |

Notes:
- A 5-byte VarInt whose final byte has bits above the low 4 data bits set can overflow the 32-bit result in naive decoders. Whether vanilla rejects, truncates, or wraps these is *unverified*. Fuzz this specifically and compare with vanilla behavior.
- The packet length field is explicitly limited to 3 bytes even when the value fits in fewer. "Unnecessarily long encodings at 3 bytes or below are still allowed."

### 2. String limits and UTF-8

Protocol String encoding: VarInt byte length, then raw standard UTF-8 bytes. The limit is **both**:
1. at most **n UTF-16 code units** (Java `String.length()` semantics; a supplementary character such as an emoji counts as 2), and
2. at most **n × 3 UTF-8 bytes** (because a UTF-16 code unit can expand to at most 3 UTF-8 bytes).
Maximum n is 32767. The docs give the upper wire bound as (n × 3) + 3 bytes including the length prefix. Length prefixes are decoded as normal VarInts; implementations must bound the decoded byte count before allocating or reading.

| Vector | Hex | Notes |
|---|---|---|
| Empty string | 00 | Length 0 is valid |
| "hello" | 05 68 65 6c 6c 6f | 5 UTF-8 bytes |
| "é" (U+00E9) | 02 c3 a9 | 1 UTF-16 unit, 2 UTF-8 bytes |
| "😀" (U+1F600) | 04 f0 9f 98 80 | 2 UTF-16 units, 4 UTF-8 bytes |
| 32767 × "a" | ff ff 01 + 32767 × 61 | Max length; length prefix 32767 |
| 32767 × U+0800 (3-byte UTF-8) | fd ff 05 + 98301 bytes (each e0 a0 80) | Max byte case: 98301 = 32767×3; prefix fd ff 05 |
| 32768 × "a" | 80 80 02 + 32768 × 61 | Reject: n > 32767 even though bytes fit |
| 16383 × "😀" + "a" | fd ff 03 + 65533 UTF-8 bytes | Valid boundary: 32767 UTF-16 units, 65533 bytes < 98301 |

Check: 16383×2 + 1 = 32767 units; 16383×4 + 1 = 65533 bytes. The VarInt for 65533 is fd ff 03 (verify before using as a literal vector).

Field-specific limits commonly needed: Handshake Server Address String(255) in protocol 777 (extended to 1024 characters in 26.4 snapshot 1); Status Response JSON String(32767); player name String(16); identifiers String(32767); JSON Text Component decode limit 262144 with vanilla server refusing to encode more than 32767 since 1.20.3. Every field should use a named limit constant, not a global one.

Decoder edge cases:
- Reject invalid UTF-8: overlong sequences, stray continuation bytes, truncated multi-byte sequences, UTF-8-encoded surrogate halves (ed a0 bd), and code points above U+10FFFF.
- Do not use UTF-16 surrogate pairs as an intermediate when counting; count decoded UTF-16 code units or code points with surrogate expansion, and check the byte cap independently.
- Embedded U+0000 is allowed in protocol Strings. Identifiers have a separate restricted character set ([a-z0-9._-] namespace, [a-z0-9._/-] path).

### 3. Packet framing, with and without compression

**Frame without compression:**

| Field | Type |
|---|---|
| Length | VarInt (max 3 bytes, value 0..2097151) |
| Packet ID | VarInt |
| Data | bytes |

Length covers Packet ID + Data. A frame cannot exceed 2^21−1 = 2,097,151 bytes. This limit applies to the **Packet Length** field, i.e. the compressed length once compression is active.

**Frame with compression** (after a Set Compression packet with non-negative threshold):

| Condition | Field | Type |
|---|---|---|
| always | Packet Length | VarInt: length of (Data Length + following bytes) |
| uncompressed size >= threshold | Data Length | VarInt: uncompressed length of (Packet ID + Data), non-zero |
| | Packet ID + Data | zlib-compressed bytes |
| uncompressed size < threshold | Data Length | VarInt 0 |
| | Packet ID + Data | raw uncompressed bytes |

Rules from the spec and implementations:
- Set Compression itself is sent in the uncompressed format. Compression applies to all following packets. A negative threshold disables compression; absence of Set Compression also means no compression.
- Serverbound compressed frame: Packet Length <= 2^21−1. The uncompressed length of (Packet ID + Data) must be <= 2^23 = 8,388,608 bytes (equality permitted). The vanilla client has no incoming uncompressed-size limit (*this is dangerous for a server: enforce one anyway*).
- The vanilla **server** rejects compressed packets whose declared uncompressed length is below the threshold ("Badly compressed packet - size of X is below server threshold of Y"). It accepts uncompressed packets (Data Length 0) whose payload exceeds the threshold. The vanilla client is more permissive.
- Decompressed output must be bounded to the declared size and the 8 MiB protocol cap. Do not call an unbounded zlib inflate into a growing buffer.

**Concrete frame vectors** (payload chosen as Packet ID 0x00 + String "hi": 00 02 68 69, 4 bytes):

| Scenario | Wire bytes | Notes |
|---|---|---|
| No compression | 04 00 02 68 69 | Frame length 4 = ID(1) + Data(3). Corrected 2026-12-26: the earlier value was the compressed format. |
| Compression on, threshold 256, payload 4 < 256 | 05 00 00 02 68 69 | Data Length 0 + raw payload |
| Compression on, threshold 0 or 2, payload 4 >= threshold | 0d 04 78 9c 63 60 ca c8 04 00 01 43 00 d4 | Data Length 4; zlib level 6 output shown; outer length 13 |
| Threshold boundary: threshold 4 | compressed form | 4 >= 4 compresses |
| Threshold boundary: threshold 5 | uncompressed form | 4 < 5 uses Data Length 0 |
| Set Compression (1.21.4 login clientbound ID 0x03), threshold 256 | 03 03 80 02 | Outer length 3; ID 03; threshold VarInt 80 02. Sent uncompressed |
| Set Compression, threshold -1 (disable) | 06 03 ff ff ff ff 0f | Outer length 6; ID 03 (1.21.4); threshold -1 as signed VarInt. IDs are version-dependent |

Important: zlib output is not canonical. Compression level and zlib implementation change the bytes (`78 9c` is a common level-6 zlib header, but `78 01`/`78 da` are also valid). Golden tests for **encoders** should either use a fixed zlib settings contract or assert decompress(encode(x)) == x; golden tests for **decoders** should use known-valid streams such as the one above.

Mermaid: frame pipeline and compression decision.

```mermaid
flowchart LR
  A["TCP bytes"] --> B["Decrypt (if encryption active)"]
  B --> C{"Read VarInt length (max 3 bytes)"}
  C --> D["Read frame payload (<= 2097151 bytes)"]
  D --> E{"Compression enabled?"}
  E -- "No" --> G["Packet ID + Data"]
  E -- "Yes" --> F{"Data Length == 0?"}
  F -- "Yes" --> G
  F -- "No" --> H{"Data Length >= threshold and <= 8388608?"}
  H -- "No" --> X["Reject frame"]
  H -- "Yes" --> I["zlib inflate, hard cap = declared length"]
  I --> J{"Inflated size == Data Length?"}
  J -- "No" --> X
  J -- "Yes" --> G
  G --> K["Dispatch by state + packet ID"]
```

Decode ordering on the wire for serverbound traffic: TCP -> decrypt -> frame length -> payload -> decompress -> packet codec. On encode: packet codec -> frame -> compress -> encrypt -> TCP. (Compression is inside encryption.)

### 4. Legacy Server List Ping (pre-1.7)

Modern servers must still recognize the legacy ping because modern clients send it as a fallback when no valid status response arrives within about 30 seconds, and because old clients use it. The first byte `0xFE` identifies legacy traffic. It is **not** VarInt-length-prefixed.

1.6 client request (from the Minecraft Wiki example; path localhost:25565, protocol 0x49):

```text
fe 01 fa 00 0b 00 4d 00 43 00 7c 00 50 00 69
00 6e 00 67 00 48 00 6f 00 73 00 74 00 19 49 00 09
00 6c 00 6f 00 63 00 61 00 6c 00 68 00 6f 00 73
00 74 00 00 63 dd
```

Decoded: FE (ping) 01 (payload) FA (plugin message) 00 0b (length 11) UTF-16BE "MC|PingHost", 00 19 (rest length 25 = 7 + 18), 49 (protocol), 00 09 (host length 9) UTF-16BE "localhost", 00 00 63 dd (port 25565). Minimal legacy probes are `FE 01`, or `FE 01 FA` (modern servers only need these first 3 bytes). Pre-1.6 clients send only `FE 01`.

Server response is a 0xFF kick packet:

| Field | Encoding |
|---|---|
| Packet ID | 0xFF (1 byte) |
| Length | unsigned short, number of UTF-16 code units in the string |
| String | UTF-16BE: "§1", NUL, then NUL-separated: protocol version, server version, MOTD, online players, max players |

Concrete response vector (protocol "127", version "1.21.8", MOTD "A Minecraft Server", online 0, max 20), 77 bytes total:

```text
ff 00 25
00 a7 00 31 00 00
00 31 00 32 00 37 00 00
00 31 00 2e 00 32 00 31 00 2e 00 38 00 00
00 41 00 20 00 4d 00 69 00 6e 00 65 00 63 00 72 00 61 00 66 00 74 00 20 00 53 00 65 00 72 00 76 00 65 00 72 00 00
00 30 00 00
00 32 00 30
```

Modern servers return protocol "127" in the legacy response so old clients treat them as incompatible. No trailing NUL is needed after the final field in the wiki example; the connection closes after the response. A 26.4 snapshot adds server property `enable-legacy-status` (default true) to disable this path.

Compatibility edge: a modern frame whose VarInt length is 254 encodes as `fe 01`, which collides with the legacy prefix bytes. Vanilla-class servers decide legacy handling from the first byte before frame decoding; confirm how Coagulate should disambiguate or deliberately mirror vanilla (*unverified*).

### 5. Status (server list) JSON

Sequence (no compression in status state; encryption never starts):

```mermaid
sequenceDiagram
  participant C as Client
  participant S as Server
  C->>S: Handshake (ID 0x00, protocol -1, host, port, next state 1)
  C->>S: Status Request (ID 0x00, no fields)
  S->>C: Status Response (ID 0x00, JSON String)
  C->>S: Ping Request (ID 0x01, Long payload)
  S->>C: Pong Response (ID 0x01, same Long)
  Note over S,C: Server closes connection after Pong
```

Concrete vectors:
- Handshake for status, protocol -1, host "localhost", port 25565, next state 1 (20 bytes):
  `13 00 ff ff ff ff 0f 09 6c 6f 63 61 6c 68 6f 73 74 63 dd 01`
  Decode: length 0x13=19, packet ID 00, protocol -1 (ff ff ff ff 0f), host length 9 + "localhost", port 0x63dd=25565, intent 1.
- Status Request: `01 00`.
- Ping Request with payload 0x0123456789abcdef (10 bytes): `09 01 01 23 45 67 89 ab cd ef`.
- Pong Response: identical bytes to Ping Request.
- Status Response for the compact JSON below: prefix `91 01 00 8e 01` followed by the 142 ASCII bytes of the JSON (total 147 bytes). Outer length 0x91 0x01 = 145 = ID(1) + String length prefix(2) + JSON(142); string length 0x8e 0x01 = 142.

```json
{"version":{"name":"26.3","protocol":777},"players":{"max":20,"online":1},"description":{"text":"Hi","color":"red"},"enforcesSecureChat":true}
```

Documented vanilla fields:
- `version`: `{ "name": string, "protocol": int }`. `name` should be treated as mandatory; newer clients may tolerate omission as "Old".
- `players`: optional `{ "max": int, "online": int, "sample"?: [ { "name": string, "id": UUID string } ] }`. Max/online are 32-bit signed values (larger values were seen resetting to 20). On older clients sample UUIDs must be well formed.
- `description`: optional text component, normally a JSON string or object. Vanilla server embeds § formatting codes; Paper/Spigot can return full components. Client must handle both.
- `favicon`: optional `data:image/png;base64,` + Base64 PNG, exactly 64×64, no newlines.
- `enforcesSecureChat`: boolean.
- Extra fields such as `previewsChat`, `forgeData`/mod data, or tool-specific fields may appear; clients ignore unknown fields. **Caution:** the current wiki example (Dec 2026) lists top-level `online`, `kind`, `raw`, `motd`, `latency`, `forge_data`, `is_modded` alongside the normal fields. These look like status-library output, not vanilla fields; do not emit them without verification.
- 26.4 snapshot 1 adds `contact` from server property `status-contact-details`.

If the client cannot parse a well-formed Status Response, it closes the socket and tries the legacy ping. If Status Request is not sent immediately after Handshake (or sent twice), vanilla does not respond. A Client may send Ping Request without Status Request. Status JSON is a `String(32767)`; use a JSON serializer rather than string concatenation so arbitrary MOTD text is escaped correctly.

### 6. Text components: JSON vs NBT

There are two distinct wire types and packet fields use one or the other:

| Wire type | Encoding | Where seen |
|---|---|---|
| JSON Text Component | Protocol String (VarInt byte length + UTF-8) containing JSON | Status Response `description` (inside the JSON document), Login Disconnect Reason, some legacy/compatibility fields |
| Text Component (NBT) | Network NBT tag: a String tag for plain text, or a Compound tag for styled/translated/etc. | Most modern play/configuration packets (chat, titles, disconnect, item names, etc.) since 1.20.3 |

History and structure:
- Before 1.20.3 (protocol 765), chat components were sent as JSON Strings. 23w40a/1.20.3 changed network chat components to NBT. Plain text with no styling is serialized as an NBT String tag; everything else as an NBT Compound tag.
- 1.20.2 (protocol 764) removed the root tag name from NBT sent over the network ("network NBT"). A network NBT value starts with its tag type byte and payload directly; an empty root string `00 00` from disk NBT must not be written. A standalone `00` (TAG_End) represents an absent/optional NBT value where allowed.
- NBT strings use **modified UTF-8** with a 16-bit unsigned byte length, not protocol String UTF-8. Supplementary code points are encoded as two 3-byte surrogate sequences, and U+0000 as `c0 80`.
- 1.21.5 changed the text component data format again (optional `type`, object components); NBT framing is unchanged. Support the current schema if targeting 26.x.
- Maximum NBT compound/list nesting depth is 512. Network NBT decoders also impose a size quota (VoidMC reports about 2 MiB; *unverified* for 26.3). Text component NBT parsing has additional limits (a JSPrismarine test asserts reader rejection beyond 512 nesting levels and writer limit 100; vanilla-specific limits need checking).

Concrete vectors (all network NBT, no root name):

| Value | Bytes |
|---|---|
| Plain text component "Hi" | `08 00 02 48 69` (TAG_String; no root name; payload length 2; "Hi") |
| Styled component {"text":"Hi","color":"red"} | `0a 08 00 04 74 65 78 74 00 02 48 69 08 00 05 63 6f 6c 6f 72 00 03 72 65 64 00` |
| NBT string "😀\u0000" as text component | `08 00 08 ed a0 bd ed b8 80 c0 80` |
| Same styled component as JSON String | `1b 7b 22 74 65 78 74 22 3a 22 48 69 22 2c 22 63 6f 6c 6f 72 22 3a 22 72 65 64 22 7d` |

Note the different emoji encoding: protocol String "😀" is `04 f0 9f 98 80`; inside an NBT string it is `ed a0 bd ed b8 80` (8 bytes for emoji + NUL). A decoder that treats NBT strings as standard UTF-8 will corrupt or reject valid data.

Typical text component NBT shape: a TAG_String (plain text shorthand) or TAG_Compound containing keys such as `text`, `translate`, `with`, `color`, `bold`, `italic`, `underlined`, `strikethrough`, `obfuscated`, `font`, `insertion`, `click_event`, `hover_event`, `extra`. The component type can be explicit (`type`) or inferred. When parsing for a server, never evaluate click/hover events or resolve selectors; treat them as opaque data.

### 7. Item stacks and data components

Current Slot format (change introduced in 1.20.5): Item Count is a VarInt. If count is 0, the slot ends immediately. Otherwise:

| Field | Type |
|---|---|
| Item ID | VarInt (minecraft:item registry ID) |
| Added component count | VarInt |
| Removed component count | VarInt |
| Added components | Array of (component type VarInt ID, component data per type) |
| Removed components | Array of component type VarInt IDs |

The "hashed" variant used in Click Container replaces component data with CRC32C checksums; the checksum generation is undocumented on the wiki. The older pre-1.20.5 slot format (present boolean, ID, count, raw NBT) must be kept only if Coagulate supports older protocol versions.

Concrete slot vectors (protocol 769 / 1.21.4 IDs: stone item ID 1, custom_name component type ID 5):

| Slot | Bytes | Decode |
|---|---|---|
| Empty | `00` | count 0, no further fields |
| 1× stone, no components | `01 01 00 00` | count 1, item 1, 0 added, 0 removed |
| 1× stone with custom_name "Hi" | `01 01 01 00 05 08 00 02 48 69` | count 1, item 1, added 1, removed 0, type 5, NBT String "Hi" |
| 2× stone, remove custom_name (if type 5) | `02 01 00 01 05` | count 2, item 1, added 0, removed 1, type 5 |

Component payloads follow the component type: examples include VarInt (`max_stack_size`, `damage`), no fields (`unbreakable`), Text Component NBT (`custom_name`, `item_name`, `lore` elements), Identifier String (`item_model`), and NBT Compound (`custom_data`). Item IDs and data component type IDs are **registry IDs** that change between versions; for 26.3 they must come from the version's report/registry data, not these 1.21.4 sample numbers. The slot format itself also uses "optional" prefixed fields in some doc tables; in the normal Slot format the counts and ID are present only when count > 0.

### 8. Known safety and validation checks to encode

- Frame length: read at most 3 VarInt bytes; reject > 2,097,151, negative values, zero-length frames, and length > remaining data. Do not allocate the full frame until the length is validated and the bytes actually arrive.
- Before buffering large payloads, validate packet ID for the current connection state (Velocity bounds many pre-login packets by their known max size).
- Strings: check length prefix against maxBytes before reading; check UTF-16 unit count after decoding; reject invalid UTF-8. Never allocate based only on claimed length.
- NBT: reject negative TAG_List/array lengths; enforce depth <= 512; enforce size quota (2 MiB-ish) and text length; reject unknown tag types and malformed type/element-type combinations; avoid recursive parsing without a depth cap.
- Compression: reject compressed packets declaring size < threshold (serverbound), reject declared size > 8 MiB, stream-inflate with a hard output cap, reject if inflated size differs from declared, reject trailing garbage or failed zlib checksum according to policy. Node-minecraft-protocol's test specifically feeds a zlib stream that inflates to 8 MiB+1024 while declaring 100 and expects it dropped.
- Semantic limits: sanitize NaN/±Infinity in positions/rotations; reject invalid enum values; cap collection sizes; guard response amplification (a 15-byte Click Container with stale stateId causing full inventory reserialization; reported by lelo.dev as a real Purpur DoS, *not independently verified*).
- Never panic or unwind out of a codec on malformed input; return a typed protocol error.

### 9. Fuzzing approaches for a packet codec

Recommended layers:

1. **Table-driven golden tests.** Embed every vector in this report as unit tests. Add round-trip tests (encode then decode) and canonical-encode tests (decode then encode should produce canonical shortest VarInt, or explicitly allow noncanonical if configured).
2. **Property-based fuzzing inside the language's test framework.** Generate random integers across all bit widths; random strings including 4-byte UTF-8, NUL, unpaired surrogates, and boundary lengths n−1/n/n+1; random NBT trees; random varint byte sequences. Invariants: never panic, never allocate beyond configured bound, always return value or error, and successful decode implies valid structure.
3. **Mutation fuzzing of the full frame decoder.** Use libFuzzer/AFL++ (or Blood's equivalent / a C harness) with seeds from the golden vectors. Mutations: truncate at every byte offset, duplicate/delete/insert bytes, set/clear continuation bits, change length prefixes by ±1, set lengths to INT_MIN/INT_MAX, replace zlib streams with bombs, change threshold, flip packet IDs. Target 1: raw frame + compression decoder. Target 2: each packet decoder individually. Target 3: NBT and text component decoder. Target 4: slot/data component decoder.
4. **State-aware protocol fuzzing.** Maintain the connection state machine (Handshaking, Status, Login, Configuration, Play) and send mostly legal packets with one field mutated; include wrong-state packet IDs, multiple Status Requests, Ping before Status, Set Compression twice, Set Compression after Login Success, compression disabled then used, and legacy ping injected mid-stream. Pumpkin's fuzz targets are a useful model: one target fuzzes framing/compression/encryption, another fuzzes every packet deserializer on arbitrary bytes.
5. **Decompression and NBT bombs.** Explicit regression tests for: zlib bomb with small declared Data Length; declared Data Length > 8 MiB; compressed stream shorter than threshold; NBT compound/list nesting >512; huge list lengths with no backing bytes; negative array lengths; 65535-byte NBT string claims; tag ID outside 0..12; text component with thousands of `extra` entries.
6. **Differential fuzzing.** Run the same corpus through Coagulate's codec and a reference implementation (vanilla jar via test client, node-minecraft-protocol, MCProtocolLib, Velocity, or minestom), and compare accept/reject and decoded values. Node-minecraft-protocol and JSPrismarine already have concrete golden tests to reuse.
7. **Network-level adversarial tests.** Split frames at every byte boundary over TCP (write one byte at a time), coalesce multiple frames in one segment, trickle a large length prefix to test slowloris timeouts, and observe memory/CPU. Also fuzz semantic values (NaN, Infinity, coordinates at 3.0E7, inventory state IDs) after framing succeeds.
8. **CI and corpus management.** Keep seed corpus in the repo, minimize crashes with delta debugging, dedupe by stack hash, and gate changes on replay of the full corpus. The "26-protocol-fuzzer" project README is a design sketch (all features unchecked; *unverified* as working software) but its list of mutation classes is a reasonable checklist.

Mermaid: fuzz target split.

```mermaid
flowchart TD
  S["Seed corpus: golden vectors + captured packets"] --> M["Mutation engine (grammar-aware + byte-level)"]
  M --> F1["Frame + compression decoder"]
  M --> F2["Per-packet decoders"]
  M --> F3["NBT / text component decoder"]
  M --> F4["Slot / data component decoder"]
  F1 --> O["Invariant oracle: no panic, bounded memory/time, typed error"]
  F2 --> O
  F3 --> O
  F4 --> O
  O --> C["Crash / hang / OOM / differential mismatch"]
  C --> R["Minimize + dedupe + regression corpus"]
  R --> S
```

## Resources

- https://minecraft.wiki/w/Java_Edition_protocol/Packets — Current protocol specification (26.3, protocol 777): framing, compression, packet fields, packet IDs. Primary source for this report.
- https://minecraft.wiki/w/Java_Edition_protocol/Data_types — Wire primitives: VarInt/VarLong, String limits, Text Component vs JSON Text Component, Slot types, Identifier rules.
- https://minecraft.wiki/w/Java_Edition_protocol/VarInt_and_VarLong — VarInt/VarLong definition and complete sample tables.
- https://minecraft.wiki/w/Java_Edition_protocol/Server_List_Ping — Modern status ping sequence, JSON format, fully worked 1.6 legacy request/response dumps, LAN multicast ping.
- https://minecraft.wiki/w/Java_Edition_protocol/Slot_data — Current slot format and structured component list; hashed format caveat.
- https://minecraft.wiki/w/Data_component_format — Item data component semantics and NBT-equivalent representation.
- https://minecraft.wiki/w/Text_component_format — Current text component schema (1.21.5+), component types, events.
- https://minecraft.wiki/w/NBT_format — Binary NBT tag layout, modified UTF-8 strings, depth limit 512.
- https://wiki.vg/Protocol — Older wiki.vg snapshot (1.21, protocol 767); useful for cross-checking older text and notes.
- https://minecraft.wiki/w/Java_Edition_1.20.3 — Release notes: chat components now serialize to NBT over network; plain text as bare string; optional type tag.
- https://www.minecraft.net/en-us/article/minecraft-26-4-snapshot-1 — Official 26.4 snapshot notes: intent host parameters, 1024-char host field limit, contact status field, enable-legacy-status property.
- https://voidminecraft.github.io/VoidMC/reference/protocol-specs/v26.1.2/data-types.html — Third-party 26.1.2 wire spec; clear network-NBT, modified UTF-8, LP Vec3 notes (secondary, verify against vanilla).
- https://github.com/JSPrismarine/JSPrismarine/blob/master/packages/protocol/src/java/wire/javaTypes.test.ts — Concrete unit vectors for VarInt, VarLong, position, UUID, NBT text components, modified UTF-8, LpVec3.
- https://github.com/PaperMC/Velocity/blob/dev/4.0.0/proxy/src/test/java/com/velocitypowered/proxy/protocol/netty/MinecraftVarintFrameDecoderTest.java — Frame decoder safety tests: oversized frames, per-state packet bounds, compression header handling.
- https://github.com/PrismarineJS/node-minecraft-protocol/blob/master/test/compressionTest.js — Compression tests including decompression bomb, 8 MiB cap, threshold pass-through.
- https://github.com/GeyserMC/MCProtocolLib/blob/master/protocol/src/main/java/org/geysermc/mcprotocollib/network/netty/PacketCompressionCodec.java — Reference Java compression codec with threshold and 8 MiB validation.
- https://github.com/Pumpkin-MC/Pumpkin/tree/master/crates/pumpkin-protocol/fuzz/fuzz_targets — Rust libFuzzer targets for frame/compression/encryption and per-packet decoders.
- https://github.com/AIMatrixProMC/26-protocol-fuzzer — Spec-driven Minecraft protocol fuzzer design/checklist; implementation status unverified.
- https://lelo.dev/notes/minecraft-packet-validation — Field notes on fuzzing packet validation (NaN vs Infinity, response-amplification DoS); secondary, findings unverified.
- https://docs.rs/crate/lite-mc-ping/latest/source/tests/protocol.rs — Byte-for-byte status protocol wire tests against a fake server (VarInt -1 handshake, status response, ping/pong, frame splitting, max frame rejection).
- https://github.com/PrismarineJS/minecraft-data — Per-version protocol.json and items.json used to generate registry IDs (source of 1.21.4 slot vector IDs above).
- https://github.com/Minestom/Minestom/blob/master/src/test/java/net/minestom/server/network/ComponentNetworkBufferTypeTest.java — Text component network encode/decode tests (NBT component, modified UTF-8).
- https://minecraft.wiki/w/Java_Edition_protocol/FAQ — Connection and status ping sequence overview.

## Open questions

1. Which exact Minecraft version(s) must Coagulate target? Protocol 777 (26.3) is the wiki baseline, but 26.4 snapshots already change the handshake host field, add status `contact`, and add `enable-legacy-status`. Plan a versioned codec from day one.
2. What are the exact vanilla rules for 5-byte VarInt final bytes with bits above the 32-bit range, and for noncanonical string length prefixes? Need a differential test against the vanilla jar.
3. What are the authoritative registry IDs for items and data component types in protocol 777 (and 26.4 snapshots)? Generate them from the server report/data generator rather than trusting 1.21.4 sample IDs.
4. What exact NBT size quota and text-component depth limit does 26.3 enforce? VoidMC states ~2 MiB and NBT depth 512; confirm from vanilla code/packet tests.
5. How does vanilla handle a modern handshake frame of length 254 (`fe 01` prefix) versus legacy ping detection? Confirm the first-byte sniffing order and whether the 255-char address limit makes this unreachable in practice.
6. Does the vanilla server compare the declared Data Length to actual inflated length exactly, or only allocate that size? Should Coagulate reject a mismatch? (Node-minecraft-protocol only tests the cap; MCProtocolLib inflates into the claimed size.)
7. Is the hashed-slot CRC32C over component data specified anywhere public? Until it is, avoid or isolate the Click Container hashed format path.
8. What non-vanilla status JSON fields should Coagulate emit or tolerate (Forge/NeoForge `forgeData`, `is_modded`, `previewsChat`)? The wiki sample is polluted; test against real vanilla and modded clients.
9. What fuzzing/FFI support does Blood provide today (libFuzzer integration, AFL harness, sanitizers)? If none, plan an external harness that feeds bytes into the codec over a test entry point.
10. Should Coagulate use vanilla's permissive decoder rules or stricter ones (for example rejecting noncanonical VarInts and all compressed packets below threshold)? Compatibility with real clients/proxies (Velocity, BungeeCord, Forge) argues for matching vanilla's accept/reject behavior unless a security limit requires stricter validation.

## Recommendations for Coagulate

1. **Build a small, explicit byte codec first**: `Reader`/`Writer` with checked offsets, plus dedicated modules for VarInt/VarLong, String, NBT, TextComponent, Slot, Frame, and Compression. Every decode function returns a typed error; no panics, no unchecked indexing, no recursion without depth limits.
2. **Treat all limits as named, version-aware constants**: `MAX_FRAME_LENGTH = 2097151`, `MAX_UNCOMPRESSED_PAYLOAD = 8388608`, packet-length prefix <= 3 bytes, String max units/bytes per field, NBT depth 512 and size quota, 64×64 favicon, 1 MiB login plugin response cap (Velocity tests it). Put these in one table per protocol version.
3. **Use a versioned protocol layer**: one codec version struct per protocol number, generated packet ID and registry ID tables (items, data component types, packet IDs) from minecraft-data/server reports, plus explicit migrations for 1.20.2 network NBT, 1.20.3 NBT components, 1.20.5 data components, 1.21.5 text component format, and 26.4 intent/status additions. Avoid hardcoding IDs in handlers.
4. **Decoder rules for VarInts**: reject >5 bytes (VarInt) or >10 bytes (VarLong), continuation on final byte, and truncation; accept noncanonical encodings within byte limits; enforce the 3-byte cap only on the packet length field. Encode canonically (shortest form) on the writer. Fuzz the 5th-byte overflow case against vanilla.
5. **String handling**: decode UTF-8 strictly, count UTF-16 code units, enforce both byte and unit limits before allocation. Keep protocol String UTF-8 separate from NBT modified UTF-8. Add regression vectors for emoji (4-byte UTF-8 vs surrogate MUTF-8), NUL, and max-length strings.
6. **Framing**: implement a frame decoder that reads at most 3 VarInt bytes, rejects zero/negative/oversized lengths, waits for full frame without preallocating unbounded memory, and allows multiple frames per TCP read plus partial frames split at any byte. On the server side, add a packet-ID-specific max-size check before buffering pre-login payloads.
7. **Compression**: implement the three-state model (disabled, enabled with threshold >= 0, disabled by negative threshold). Set Compression itself is uncompressed; every following packet uses the compressed frame format. On decode use streaming inflate capped at declared length and 8 MiB; reject declared length < threshold when compressed (serverbound), declared > 8 MiB, inflate overflow, and invalid zlib. Do not rely on exact zlib bytes in encoder tests. Keep encryption outside compression in the pipeline order.
8. **Legacy ping**: sniff `0xFE` before frame decoding on the initial connection; accept `FE 01`, `FE 01 FA` and the full 1.6 form; reply immediately with 0xFF + UTF-16BE §1 string using protocol 127, version, MOTD, online, max; close after response. Respect a future `enable-legacy-status` switch. Test the `fe 01` modern-frame ambiguity.
9. **Status response**: define a typed struct with version, players, description, favicon, enforcesSecureChat, previewsChat, contact (26.4+); serialize with a real JSON serializer in compact form; allow description as string or component; accept unknown fields on decode; do not invent non-vanilla fields. Log parse failures and always be able to answer the legacy fallback if the modern response is malformed.
10. **Text components**: support both wire types explicitly in the packet schema: `JsonTextComponent` (protocol String) only where the packet says so (Login Disconnect, Status `description`) and `NbtTextComponent` (network NBT) elsewhere. NBT writer/reader must implement unnamed roots, modified UTF-8, depth/size limits, and never execute events. Add the String/Compound vectors from this report as tests.
11. **Items**: implement the current count-prefixed slot format; `0` means empty; encode added/removed component arrays using version registry IDs; validate counts and component array lengths before iteration. Keep the old format behind the version layer only if needed. Defer hashed slots until CRC32C is understood.
12. **Golden corpus and fuzzing in CI**: commit a `protocol/vectors` corpus containing every vector in this report plus captured vanilla status/login/configuration/play packets. Add table tests, round-trip property tests, differential tests against node-minecraft-protocol/MCProtocolLib where practical, and fuzz targets (frame, compression, each packet family, NBT/text, slot). Track the decompression bomb, deep-NBT, negative-length, overlong-VarInt, and partial-frame cases as permanent regression tests. Ensure the oracle checks memory/time bounds as well as panics.
