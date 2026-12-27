# protocol

Wire codec for Minecraft Java Edition 26.4.1 (protocol 779). Pure code: no IO, no capabilities.

## Contents

| File | Contents |
|---|---|
| `errors.blood` | `DecodeError` and `EncodeError` |
| `limits.blood` | Protocol limits as named constants |
| `reader.blood` | `Reader`: bounded cursor over `[u8]` |
| `writer.blood` | `Writer`, VarInt and VarLong helpers |
| `wld_common.blood` | Shared world codecs: `Reader.vec3`, `Reader.vec3i` and the `Writer` forms |
| `frame.blood` | Frame splitter, `FrameBuffer`, compression |
| `packets.blood` | Handshake, Status Request/Response, Ping/Pong |
| `legacy.blood` | Reply to the pre-1.7 legacy ping |
| `login.blood` | Login packets (26.4 form with options byte) |
| `configuration.blood` | Configuration packets |
| `play/clientbound.blood` | `PlayClientbound` and `decode_play_clientbound` |
| `play/clientbound_payload.blood` | `PlayClientbound.payload` |
| `play/serverbound.blood` | `PlayServerbound`, its payload and `decode_play_serverbound` |
| `play/spawn.blood` | Login (play), spawn info, default spawn position, game events |
| `play/player.blood` | Player position, teleport, abilities, movement, health and experience |
| `play/player_info.blood` | Player Info Update |
| `play/chunks.blood` | Center chunk, chunk data and light |
| `play/world_state.blood` | Difficulty, world border, time, ticking state |
| `play/messages.blood` | System chat and server data |
| `items.blood` | Item stacks in packets: `Reader.stack` / `Writer.stack` and the other stack forms of pkg/component, `SetCreativeModeSlot` |
| `chunk.blood` | Paletted containers, chunk sections, heightmaps, light data |
| `text.blood` | Network NBT text components |
| `bitset.blood` | Java BitSet |

Shared primitives (`core.Uuid`, `core.Identifier`, `core.BlockPos`, `core.SectionPos`, `core.ChunkPos`, `core.Vec3`, `core.Vec3i`, `core.offline_uuid`) are in `pkg/core`. This package has only their wire forms: `r.uuid()`, `r.identifier()`, `r.position()`, `r.vec3()`, `r.vec3i()` and the `Writer` methods with the same names.

## Rules

- A decoder never traps on input from the network. It returns a `DecodeError`. Close the connection on a failure.
- VarInt is 1 to 5 bytes and VarLong is 1 to 10 bytes. They use two's complement, not ZigZag. Long forms inside the byte limit are accepted. Bits above the type width in the last byte are dropped, as vanilla does.
- A String limit is in UTF-16 code units. The decoder checks the byte length against 3 × limit before it reads the bytes. Then it checks the UTF-8 and the unit count.
- The frame length prefix is at most 3 bytes. A frame body is 1 to 2,097,151 bytes.
- With compression on, the decoder refuses a Data Length below the threshold, above 8 MiB, or above 1032 × the compressed size. It inflates into one buffer of exactly the declared size. Any other size is refused.
- A packet decoder refuses bytes after the last field (`TrailingBytes`).
- Any non-zero byte decodes as `true`, as in Netty.

## Packets

Packet ids come from `pkg/vanilla` (`vanilla.packet.*`). For each state and direction there is an enum with one variant for each packet:

| Enum | Encode | Decode |
|---|---|---|
| `LoginClientbound`, `LoginServerbound` | `p.payload()` | `decode_login_clientbound`, `decode_login_serverbound` |
| `ConfigurationClientbound`, `ConfigurationServerbound` | `p.payload()` | `decode_configuration_*` |
| `PlayClientbound`, `PlayServerbound` | `p.payload_with(s)`, `p.payload()` | `decode_play_*_with(payload, s)`, `decode_play_*` |

Item stacks use the codecs of pkg/component (`component.Stack`, `component.HashedStack`). A packet with item stacks or particles needs `s = component.Schemas.vanilla()`. Build it one time and use the `_with` functions. `payload()` and `decode_play_*` without `s` build the schemas again for each such packet: this is the slow path.

`payload()` gives the packet id and the fields. A decoder refuses an id that it does not model with `UnknownPacket`. `PlayClientbound.Raw` sends a packet that has no model.

26.4.1 facts that differ from the 26.3 wiki (all checked by the golden tests):

- Login Success ends with the session UUID and an options byte. Set Compression only announces the threshold. Compression starts after Login Acknowledged.
- Login (play) has no hashed seed and no debug flag. Game modes are VarInts; the previous game mode is "none = 0, else id + 1".
- Biomes have 4096 entries for each section. A block container reads 1 to 4 bits as 4. Direct block ids use `ceil(log2(37840)) = 16` bits.
- Light masks are BitSets in the `toByteArray` form: a VarInt byte count, then bytes.

## Golden tests

`golden_tests.blood` reads the traces that the harness proxy records in `~/.cache/coagulate/traces`. It decodes every captured packet that this package models, encodes it again and requires identical bytes. Chunk sections are decoded and encoded too. Without the cache the tests have nothing to check and pass.

## Use

```blood
let fb = protocol.FrameBuffer.with_max_len(1024)
fb.push(received)
while true {
    let .Some(body) = fb.next_frame()? else { break }
    let payload = protocol.decode_frame_body(body, compression)?
    let r = protocol.Reader.new(payload)
    let id = r.packet_id()?
}
```

## Tests

```sh
blood test pkg/protocol
blood test pkg/protocol -k fuzz --fuzz 120s
```

## Strings

`Reader.string` decodes malformed UTF-8 to U+FFFD as vanilla does, with `core.java_utf8`. See `pkg/core/README.md` for how that decoder was made and how it is verified.
