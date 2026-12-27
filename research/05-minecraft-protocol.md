# 05 — Minecraft Java Edition Network Protocol

Research date: 2026-12-26. Sources: Mojang version manifest, release notes and wiki pages (Minecraft Wiki), plus secondary protocol implementations. The live `minecraft.wiki` site blocks automated fetching, so wiki pages were read through Wayback Machine captures from November and December 2026. Items marked **[secondary]** or **[unverified]** are not confirmed by Mojang or the wiki page under discussion.

## Summary

The latest Java Edition release on 2026-12-26 is **26.4.1** ("Deep Freeze" hotfix), **protocol 779**, data version 5141. Mojang's manifest gives its release time as 2026-12-17 and requires Java SE 25. The protocol is still TCP on port 25565, with packet framing by VarInt length prefix, optional zlib compression, and optional AES/CFB8 encryption.

The authoritative protocol documentation is now on **minecraft.wiki**. wiki.vg was sunset on 2024-11-30, and its pages were imported under `Java Edition protocol/*` and `Minecraft Wiki:Projects/wiki.vg merge/*`. The full packet reference (captured 2026-11-20) documents **26.3, protocol 777**, not 26.4.1. The 26.4 release reworked login encryption and option negotiation, so the wiki lags the current release by one minor version plus a hotfix.

A connection has five states: **Handshaking → Status** (server list ping) or **Handshaking → Login → Configuration → Play**. Configuration was added in 1.20.2 and can be re-entered from Play. Core data types are VarInt, UTF-8 strings, packed 64-bit positions and NBT; each has traps that differ from common library defaults.

**Verdict for Coagulate:** target **26.4.1, protocol 779**, first. A 26.3 server cannot accept a default 26.4.1 client, and implementing the old login flow only to replace it is wasted work. Use the 26.3 wiki pages as the baseline, add the 26.4 login and packet deltas, and prove the stack with a status-only server first, then an offline-mode join.

## Key findings

### 1. Where the documentation lives now

| Source | What it is | Status |
|---|---|---|
| `minecraft.wiki/w/Java_Edition_protocol` | Entry page and index for current protocol documentation | Live, updated 2026-12-05 in capture |
| `minecraft.wiki/w/Java_Edition_protocol/Packets` | Full packet reference: framing, states, every packet, IDs | Capture from 2026-11-20 documents 26.3, protocol 777 |
| `minecraft.wiki/w/Java_Edition_protocol/Data_types` | Primitive types, VarInt, Position, arrays, registry references | Capture from 2026-11-10; current enough for the core types |
| `minecraft.wiki/w/Java_Edition_protocol/FAQ` | Recommended login sequence and status ping sequence | Capture from 2026-12-13; sequence text says "as of 1.21" |
| `minecraft.wiki/w/Java_Edition_protocol/Server_List_Ping` | Status JSON schema and legacy ping | Capture from 2026-12-22 |
| `minecraft.wiki/w/Java_Edition_protocol/Encryption` | Key exchange, hashes and AES/CFB8 details | Capture from 2026-12-16 still describes RSA; not updated for 26.4 |
| `minecraft.wiki/w/Java_Edition_protocol/Development_version` | Differences between last release and snapshots | Useful between releases; no late-2026 capture found |
| `minecraft.wiki/w/Protocol_version` | Version-to-protocol-number table | Capture from 2026-12-19 lists 26.4.1 = 779 |
| `Minecraft_Wiki:Projects/wiki.vg_merge/Protocol_History` | Changelog of protocol changes | Last edited 2026-10-10; misses 26.4 |
| `Minecraft_Wiki:Projects/wiki.vg_merge/NBT` | NBT binary format, network NBT, quota and depth | Capture from 2026-11-25 |

wiki.vg was sunset on **2024-11-30**. Its owner announced the shutdown on 2024-11-11; the wiki.vg merge project moved the content to minecraft.wiki. Archived copies of wiki.vg remain on the Wayback Machine for history, but they stop at late 2024 and are not current.

**Primary Mojang sources that do not depend on the wiki:**

- The version manifest at `piston-meta.mojang.com/mc/game/version_manifest_v2.json` gives the latest release ID, release time, version JSON, and server/client JAR URLs.
- The client JAR contains `version.json` with `protocol_version`. The protocol number is not in the launcher version JSON; minecraft-data and the wiki both read it from the JAR.
- Official release notes describe user-visible and technical changes. The 26.4 notes list the new login protocol, option packets, `minecraft:intention` changes, and `minecraft:mod_list`.
- The server JAR includes data generators. The wiki says packet IDs and official packet names for any version since 1.21 (protocol 767) can be exported with:
  `java -DbundlerMainClass=net.minecraft.data.Main -jar server.jar --reports`
  This is the best source for a generated packet-ID table for 26.4.1.

### 2. Latest release and protocol numbers

Source: Mojang version manifest for dates and Java version; minecraft.wiki Protocol version and minecraft-data `protocolVersions.json` for protocol and data versions.

| Release | Release date | Protocol | Data version | Notes |
|---|---|---:|---:|---|
| **26.4.1** | 2026-12-17 | **779** | 5141 | Latest release; hotfix for 26.4; Java SE 25 |
| 26.4 "Deep Freeze" | 2026-12-08 | 778 | 5136 | New login protocol; X25519 key exchange; option negotiation; intention host properties |
| 26.3 | 2026-09-15 | 777 | 5023 | The version fully documented by the current Packets page capture |
| 26.2 "Chaos Cubed" | 2026-06-16 | 776 | 4903 | Added Session ID UUID to Login Success |
| 26.1.2 | 2026-04-09 | 775 | 4790 | Shares protocol 775 with 26.1 and 26.1.1 |
| 26.1.1 | 2026-04-01 | 775 | 4788 | |
| 26.1 | 2026-03-24 | 775 | 4786 | |
| 1.21.11 | 2025-12-09 | 774 | — | Last release before the year-based 26.x naming |

Java Edition 26.x is the 2026 naming scheme; "26.4.1" is not a 1.21.x patch. Clients and servers with different protocol numbers are incompatible. 26.1, 26.1.1 and 26.1.2 connect to each other because all three use 775. 26.4 and 26.4.1 do not: the hotfix bumped the protocol from 778 to 779. **[secondary]** A Rust implementation reports that the only packet difference between 26.4 and 26.4.1 is serverbound `set_game_rule`; the 26.4.1 generated spec also lists `Set Game Rule`. The official 26.4.1 notes do not explain the protocol bump.

Release cadence is high: five release families (protocols 775 to 779) arrived in nine months. Coagulate should isolate version-specific data from the start.

### 3. Connection states

```mermaid
stateDiagram-v2
    [*] --> Handshaking: TCP connect
    Handshaking --> Status: Handshake intent 1 (Status)
    Handshaking --> Login: Handshake intent 2 (Login) or 3 (Transfer)
    Status --> Status: Status Request / Response
    Status --> Status: Ping Request / Pong Response
    Status --> [*]: close after response or Pong
    Login --> Login: Key exchange, optional compression, cookies, plugin query
    Login --> Configuration: Login Success/Finished + Login Acknowledged
    Login --> [*]: Disconnect / close
    Configuration --> Configuration: Client Info, Known Packs, Registry Data, Tags, Resource Packs
    Configuration --> Play: Finish Configuration + Acknowledge Finish Configuration
    Configuration --> [*]: Disconnect / close
    Play --> Play: gameplay packets
    Play --> Configuration: Start Configuration + Acknowledge Configuration
    Play --> [*]: Disconnect / close
```

| State | Purpose | Notes |
|---|---|---|
| **Handshaking** | First packet on every connection | Serverbound only. The Handshake sets the next state. No encryption or compression is active yet. |
| **Status** | Server list ping | Read-only server info, then optional latency ping. The server closes after Pong. No encryption. |
| **Login** | Authentication, optional encryption and compression, player profile | Ends with Login Success (or Login Finished in 26.4) and the client's Login Acknowledged. |
| **Configuration** | Synchronise registries, tags, features, resource packs and related data | Added in 1.20.2. Both sides must agree before Play starts. |
| **Play** | Gameplay | Packet IDs are dense and change often. The server can send the client back to Configuration. |

The Handshake packet is serverbound ID 0x00. Its fields are Protocol Version (VarInt), Server Address (String 255; 1024 in 26.4), Server Port (Unsigned Short), and Intent (VarInt: 1 = Status, 2 = Login, 3 = Transfer). Intents 2 and 3 both enter Login; intent 3 means the client was redirected by a Transfer packet. The server may reject a transfer if it does not expect one.

The wiki's introductory sentence says state changes use "Handshake and Login Success". That wording is older than 1.20.2. In practice, Login Success is followed by the client's Login Acknowledged, and only then does the connection enter Configuration.

### 4. Packet framing, compression and encryption

All multi-byte integers are **big-endian**, except VarInt and VarLong, which are effectively little-endian 7-bit groups. Packet IDs are VarInts and are scoped by **state and direction**.

```text
Uncompressed:
  Length: VarInt (max 3 bytes) | Packet ID: VarInt | Data

Compressed, after a non-negative compression threshold:
  Packet Length: VarInt | Data Length: VarInt | payload

  Data Length = 0  -> payload is uncompressed Packet ID + Data
  Data Length > 0  -> payload is zlib(Packet ID + Data); Data Length is the uncompressed size
```

Limits from the Packets page:

- Packet Length must be at most 2^21 - 1 (2,097,151) and its VarInt must not use more than 3 bytes.
- For compressed packets, the 3-byte limit applies to the compressed length.
- Serverbound uncompressed Packet ID + Data must be at most 2^23 (8,388,608) bytes. Equality is allowed.
- Once compression is enabled, everything after the Set Compression packet uses the compressed format. The vanilla server rejects compressed packets below the threshold; it accepts uncompressed packets above it. A negative threshold disables compression. Compression is optional; a server can omit the packet entirely.
- Compression applies to the packet ID and data, not to the Packet Length field.

Encryption, up to 26.3:

- Optional. Offline-mode servers skip it. Online-mode servers use it to authenticate with the Mojang session server.
- The server sends an RSA public key and verify token. The client sends a random 16-byte shared secret, encrypted with RSA, plus the encrypted verify token. The wiki specifies RSA with PKCS#1 v1.5 padding.
- Both sides enable **AES-128/CFB8**. The key and the IV are both the shared secret. Each direction has its own cipher object, and the cipher state is continuous across packets. From then on, the packet length, packet ID, data length and data are all encrypted.
- Authentication uses an HTTP request to the Mojang session server. The wiki has the hash construction; the server then verifies the client with `hasJoined`.

Encryption from 26.4 **[secondary for details, official for the change]**:

- 26.4 replaced the RSA exchange with an **X25519 key agreement**, an HMAC integrity value, and **HKDF-SHA256** derivation of per-direction session keys. The release notes only say "Changed the encryption key establishment procedure".
- Encryption and compression are no longer switched on implicitly when a packet arrives. The server sends an option packet, and the client acknowledges it before the new framing is used in that direction. A second implementation reports separate key and IV per direction, where 26.3 used the shared secret as both key and IV.

### 5. Login path: 26.3 versus 26.4

| Step | Up to 26.3 (protocol 777) | 26.4 and 26.4.1 (protocol 778, 779) |
|---|---|---|
| Handshake | Serverbound Handshake, intent Login or Transfer. Host field limit 255. | Same intent values. Host field limit 1024; it can carry URI-style `?key=value&...` properties. Official packet name is `minecraft:intention`. |
| Start | Clientbound/Serverbound: Login Start (name, UUID). | Hello (name, profile UUID). |
| Key exchange | Optional Encryption Request / Encryption Response using RSA. | Key (clientbound: salt, server ID, X25519 public key, authenticate flag) and Key (serverbound: client public key, signature). Offline mode can skip it. |
| Authentication | Client joins session server; server calls `hasJoined`. | Session authentication still occurs. Wire details differ. |
| Options | Set Compression applies immediately to following packets. Login Success is sent after encryption and compression are active. | Options are carried by `login_finished` (clientbound) and `login_acknowledged` (serverbound), and by `apply_options` (clientbound) and `options_applied` (serverbound). The client acknowledges each change before that direction's framing changes. |
| Success | Login Success (Game Profile; Session ID UUID added in 26.2). Client replies Login Acknowledged. | Login Finished. Client replies Login Acknowledged. |
| Next state | Both sides enter Configuration. | Both sides enter Configuration. |

The 26.4.1 clientbound Login packet names from a generated spec are **[secondary]**: Disconnect 0x00, Key 0x01, Login Finished 0x02, Setup Compression 0x03, Custom Query 0x04, Cookie Request 0x05, Apply Options 0x06. Serverbound: Hello 0x00, Key 0x01, Custom Query Answer 0x02, Login Acknowledged 0x03, Cookie Response 0x04, Options Applied 0x05. Verify these IDs against the 26.4.1 JAR before use.

An official 26.4 note says `minecraft:mod_list` is a new custom payload that the vanilla client sends empty at the start of Configuration. It is informational. The server must not require it to contain data.

### 6. Configuration state

Configuration runs after Login Acknowledged and before Play. A typical minimum exchange for a vanilla client, based on the FAQ and 26.3 Packet page, is:

1. Optional client packets: Client Information, plugin message with the client brand, and cookies.
2. Server sends Feature Flags (optional), Known Packs.
3. Client sends Known Packs. The vanilla server waits for this packet before it continues.
4. Server sends Registry Data (one or more packets), Update Tags (optional), and any resource-pack or server-links data.
5. Server sends Finish Configuration (clientbound ID 0x03 in 26.3).
6. Client sends Acknowledge Finish Configuration (serverbound ID 0x03 in 26.3). Both sides enter Play.

Known Packs matters for implementation: if the client reports a vanilla pack it already has, the server may omit that pack's NBT data from Registry Data. It must still send entry listings. This reduces the registry payload for current vanilla clients.

**Reconfiguration:** the server can send Start Configuration (Play clientbound 0x78 in 26.3) during Play. The client answers Acknowledge Configuration (Play serverbound 0x10 in 26.3), and both sides return to Configuration. The client drops world state but keeps cookies. A later Finish Configuration returns to Play. Packet IDs for these two packets are Play IDs and can move between releases.

Configuration has its own Keep Alive and Ping/Pong packets. The server must handle them in this state as well as in Play.

### 7. Play state

Play carries the game. The first server packets after Configuration normally include Login (play), Change Difficulty, Player Abilities, Set Held Item, Update Recipes, Commands, Synchronize Player Position, Server Data, Player Info Update, world border, time, spawn position, Game Event, chunks and time packets. The FAQ gives the full sequence.

Important details:

- "Login (play)" is a Play packet, not the Login-state Login Success. It carries the player's entity ID and world/dimension data.
- **Bundle Delimiter** groups packets so the client applies them on the same tick. The vanilla server uses it for entity spawn bundles. A vanilla client accepts at most 4096 packets in one bundle.
- Packet IDs are dense (over 130 clientbound Play packets in 26.3) and shift between releases. The 26.4 notes and secondary sources report shifted clientbound Play IDs and changed chunk/biome encoding. Treat Play as a generated table, not handwritten constants.

### 8. Data types

The core wire definitions, from the Data types page and NBT page:

| Type | Encoding | Traps |
|---|---|---|
| Boolean | 1 byte, 0x00 or 0x01 | Reject other values when strictness matters. |
| Byte / Short / Int / Long | Signed two's-complement, big-endian; 1, 2, 4, 8 bytes | Not little-endian. |
| Float / Double | IEEE 754 big-endian; 4, 8 bytes | NaN is possible. |
| VarInt | 1 to 5 bytes, 7 data bits per byte, MSB is continuation, least-significant group first | Signed 32-bit, **no ZigZag**. Negative values always use 5 bytes. Reject more than 5 bytes. Overlong encodings within 5 bytes are accepted. |
| VarLong | 1 to 10 bytes, same scheme | Signed 64-bit. Reject more than 10 bytes. |
| String (n) | VarInt byte length, then UTF-8 | Regular UTF-8, not Java modified UTF-8. Limit n is counted in UTF-16 code units; max bytes are 3n + 3. Max n is 32767. |
| Identifier | String (32767) | Namespace `[a-z0-9._-]`, value `[a-z0-9._/-]`; default namespace is `minecraft`. |
| UUID | 16 bytes: two unsigned 64-bit halves | Big-endian; not a string. |
| Position | One signed 64-bit Long | Packed x, z, y, not x, y, z. See below. |
| NBT | Tag tree, big-endian | Network root has no name since 1.20.2. NBT strings are modified UTF-8. |
| Slot | Item stack | Since 1.20.5 this is item count, item ID and a component patch, not a plain NBT slot. |

**VarInt examples:** 0 -> `00`; 127 -> `7F`; 128 -> `80 01`; 25565 -> `DD C7 01`; 2147483647 -> `FF FF FF FF 07`; -1 -> `FF FF FF FF 0F`; -2147483648 -> `80 80 80 80 08`.

**Position layout (1.14+):**

```text
encode: ((x & 0x3FFFFFF) << 38) | ((z & 0x3FFFFFF) << 12) | (y & 0xFFF)

decode (arithmetic shifts, signed 64-bit):
  x = val >> 38
  y = (val << 52) >> 52
  z = (val << 26) >> 38

ranges: x, z in [-33,554,432, 33,554,431]; y in [-2048, 2047]
```

The three fields occupy bits 63..38 (x), 37..12 (z), and 11..0 (y). In languages without an arithmetic-shift primitive, sign-extend each field explicitly after masking.

**NBT:**

- There are 13 tag types: 0 TAG_End, 1 TAG_Byte, 2 TAG_Short, 3 TAG_Int, 4 TAG_Long, 5 TAG_Float, 6 TAG_Double, 7 TAG_Byte_Array, 8 TAG_String, 9 TAG_List, 10 TAG_Compound, 11 TAG_Int_Array, 12 TAG_Long_Array.
- TAG_String uses a 2-byte unsigned length and Java **modified UTF-8**. This is different from the protocol String type, which uses a VarInt length and standard UTF-8.
- TAG_List has a one-byte element type and a signed 4-byte length; all elements have the same type and no names.
- A TAG_Compound is a sequence of named tags ending in TAG_End. Since 1.20.2 (protocol 764), NBT sent over the network omits the root compound name. NBT in world saves still keeps it.
- Vanilla enforces **quota** and **depth** limits on network NBT. The quota is an approximation of deserialized memory; the depth counts nested Compound/List tags. Packet descriptions state limits per field, for example `quota=32768, depth=16`. Treat them as security limits, not suggestions.
- Text components on the wire are NBT in current versions (a String tag for plain text, a Compound tag for styled components). JSON text components still appear in the Status Response and in some command or data structures; do not use JSON for Play chat packets.

**Other types** exist for registry holders, ID sets, bit sets, teleport flags, chunk sections, light data, game profiles, and velocity vectors. They are built from the primitives above. The Data types page defines them; this report does not repeat all of them.

### 9. Status ping and the legacy fallback

Status is the cheapest interoperability test:

1. Client sends Handshake with intent 1. The protocol version field is "not important for the ping"; a client that is probing versions sends -1 by convention.
2. Client sends Status Request (serverbound 0x00).
3. Server sends Status Response (clientbound 0x00) with a JSON string.
4. Client may send Ping Request (serverbound 0x01) with an arbitrary Long. Server sends Pong Response (clientbound 0x01) with the same Long and closes.

The Status Response JSON should include:

```json
{
  "version": { "name": "26.4.1", "protocol": 779 },
  "players": { "max": 20, "online": 0, "sample": [] },
  "description": { "text": "Coagulate" },
  "enforcesSecureChat": false
}
```

`description` is a text component; older servers and plugins may send a plain string or legacy section-sign color codes inside text, so parse both. `favicon` is optional and must be a 64x64 PNG as a `data:image/png;base64,` string. `players.sample` entries need a name and a well-formed UUID on most clients. Newer 26.x status JSON can include extra fields such as `contact`, but the standard vanilla client only needs the core fields above.

Legacy Server List Ping uses packet ID `0xFE` in Handshaking with no length prefix. Modern vanilla clients may send it if the server does not answer within 30 seconds or closes the connection. It is not required for modern status; a server that ignores or closes it is acceptable for a first milestone.

## Resources

- https://minecraft.wiki/w/Java_Edition_protocol — Entry page and index for the current protocol documentation.
- https://minecraft.wiki/w/Java_Edition_protocol/Packets — Full packet reference; the 2026-11-20 capture documents 26.3, protocol 777.
- https://web.archive.org/web/20261120040241/https://minecraft.wiki/w/Java_Edition_protocol/Packets — Wayback copy of that Packets page used for this report.
- https://minecraft.wiki/w/Java_Edition_protocol/Data_types — Primitive types, VarInt, Position, arrays and composite types.
- https://web.archive.org/web/20261110202936/https://minecraft.wiki/w/Java_Edition_protocol/Data_types — Wayback copy of the Data types page.
- https://minecraft.wiki/w/Java_Edition_protocol/FAQ — Recommended login and status sequences, offline-mode notes and common failure causes.
- https://minecraft.wiki/w/Java_Edition_protocol/Server_List_Ping — Status ping flow, JSON fields and legacy ping.
- https://minecraft.wiki/w/Java_Edition_protocol/Registries — Registry data, known packs and registry synchronisation.
- https://minecraft.wiki/w/Java_Edition_protocol/Encryption — RSA key exchange, AES/CFB8 and session authentication; describes pre-26.4 crypto.
- https://minecraft.wiki/w/Java_Edition_protocol/Development_version — Protocol changes in development versions.
- https://minecraft.wiki/w/Protocol_version — Protocol and data version list for every Java release.
- https://minecraft.wiki/w/Minecraft_Wiki:Projects/wiki.vg_merge/Protocol_History — Changelog of protocol changes from 2010 onward.
- https://minecraft.wiki/w/Minecraft_Wiki:Projects/wiki.vg_merge/NBT — NBT format, network NBT rule and quota/depth accounting.
- https://minecraft.wiki/w/Minecraft_Wiki:Protocol_documentation — Former wiki.vg main page, now on minecraft.wiki.
- https://minecraft.wiki/w/Minecraft_Wiki:Projects/wiki.vg_merge — Merge project and wiki.vg sunset notice (2024-11-30).
- https://tkte.ch/articles/2024/11/11/sunsetting.html — wiki.vg owner's shutdown announcement.
- https://piston-meta.mojang.com/mc/game/version_manifest_v2.json — Official Mojang version manifest; latest release and JAR URLs.
- https://www.minecraft.net/en-us/article/minecraft-java-edition-26-4 — Official 26.4 release notes; login protocol, option packets and intention changes.
- https://www.minecraft.net/en-us/article/minecraft-java-edition-26-4-1 — Official 26.4.1 hotfix release notes.
- https://raw.githubusercontent.com/PrismarineJS/minecraft-data/master/data/pc/common/protocolVersions.json — Machine-readable release, protocol and data version table; includes 26.4.1 = 779.
- https://github.com/PrismarineJS/minecraft-data — Language-independent Minecraft data and protocol definitions; check per-version coverage before use.
- https://protocol.derklaro.dev/ — Third-party generated packet specification for 26.4.1, protocol 779 **[secondary]**.
- https://docs.rs/crate/ghast-protocol/latest — Rust protocol crate documentation with version-specific notes on 26.3, 26.4 and 26.4.1 **[secondary]**.
- https://docs.rs/crate/ghast-client/latest — Rust client crate documentation with detailed per-version login and Play behaviour **[secondary]**.
- https://www.minecraft.net/en-us/article/minecraft-java-edition-26-2 — Official 26.2 release notes, if Session ID or 26.2 changes need confirmation.

## Open questions

1. **What does the live wiki say today?** This report used captures because the live site blocks bots. Check the live Packets, Encryption and FAQ pages before coding; they may have been updated for 26.4 after the November captures.
2. **Exact 26.4.1 packet layouts.** The 26.4 and 26.4.1 login flow, option flags, and `set_game_rule` change are not in the 26.3 Packets capture. Which details can be extracted from the official 26.4.1 data generator reports, and which need decompilation or a third-party spec?
3. **Option negotiation order.** The official notes name the four option-carrying packets but do not spell out every allowable order. Confirm when encryption starts, when compression starts, and what happens if both are enabled, using the 26.4.1 client and server.
4. **Minimum Configuration for a vanilla 26.4.1 client.** Which packets can be omitted without a disconnect: Feature Flags, Known Packs, Update Tags, Code of Conduct, `minecraft:mod_list`, server links? The FAQ gives one sequence, but it predates 26.4.
5. **Session authentication details.** The online-mode join and `hasJoined` flow needs its own research note: Mojang endpoints, request bodies, hash construction and 26.4's HMAC/X25519 differences.
6. **Blood's transport and crypto surface.** Does the current Blood toolchain include TCP sockets, zlib, AES-128-CFB8, X25519, HKDF-SHA256, HMAC, RSA (for older versions) and SHA-1? Blood's crypto packages are marked unaudited, so the project may need audited C libraries through FFI for online mode.
7. **Version scope.** Should Coagulate support only 779, or also 777/778 through translation? Play packet IDs and some packet semantics differ, so multi-version support is more than a lookup table.
8. **Legacy ping.** Do real players or monitoring tools still rely on 0xFE ping? Decide whether to implement it or only close the connection.
9. **Compression strategy.** zlib compatibility is mandatory; throughput may need libdeflate or another implementation. Measure before choosing FFI.
10. **Next protocol bump.** Wiki navigation lists 27.1 after 26.4.1. When it lands, a second generated codec table and a short changelog pass will be needed.

## Recommendations for Coagulate

### Target version

**Target Minecraft Java Edition 26.4.1, protocol 779, first.**

Reasons:

- **It is what players run.** The official launcher installs 26.4.1 by default. Protocol numbers must match, so a 26.3 or 26.4 server shows an incompatible-version error for the default client.
- **The 26.4 login rewrite is not optional work later.** Moving from 26.3 to 26.4 means replacing RSA with X25519/HKDF, changing how encryption and compression switch on, and changing the handshake host field. Building the old flow first does not transfer.
- **The delta is bounded and documented enough to start.** Official 26.4 notes, a generated 26.4.1 spec and at least one maintained protocol implementation cover the gap. Packet IDs and layouts can be verified against the 26.4.1 JAR.
- **A 26.3 target would be a dead end.** If the project wants a fast documentation-only spike, use 26.3 offline mode as a throwaway lab test, not as the product target.

Do not target 26.4 (778): 26.4.1 clients reject it. Pin all packet tables and handshake numbers to 779 in a single version module.

### Suggested milestones

1. **M0 — Status responder, protocol 779.** Handshake intent 1, Status Request, Status Response with `version.protocol = 779`, Ping/Pong, close. No login, compression, encryption or NBT. Test with a real 26.4.1 client in the server list.
2. **M1 — Offline-mode join.** Handshake intent 2, Hello, skip X25519 (offline mode), complete Login Finished/Login Acknowledged, minimal Configuration, Finish Configuration, Play Login and Synchronize Player Position. Start with compression disabled, since it is optional. The goal is to see a player in a void/flat world.
3. **M2 — Compression and online mode.** Add zlib framing, X25519/HKDF, session authentication, `apply_options`/`options_applied` and per-direction AES-128-CFB8. Keep online mode off by default until this passes tests with a real account.
4. **M3 — Configuration completeness.** Generate registry data and tags from official reports for 779. Add Known Packs negotiation and resource packs as needed. Test reconfiguration from Play.
5. **M4 — Generated version tables and upgrade path.** Make packet IDs and codecs data-driven per protocol. Add 27.1 when it arrives, and only then consider translating older clients.

### Architecture and safety rules

- **Separate the four concerns:** primitive wire codec, frame layer (length, compression, encryption), versioned packet tables, and the connection state machine. Encryption and compression are stateful layers; keep them out of packet bodies.
- **Never share packet IDs across states or directions.** One numeric ID maps to different packets in Handshaking, Status, Login, Configuration and Play. Dispatch on `(version, state, direction, id)`.
- **Generate packet IDs from official reports.** Use the data generator output for 779. Keep a human-readable snapshot of the generated reports in the repository so packet tables are reviewable.
- **Bound everything before allocation.** Reject length VarInts longer than 3 bytes, packet lengths over 2^21 - 1, serverbound uncompressed packets over 2^23, strings over their limit, VarInts over 5 bytes, VarLongs over 10 bytes, and NBT beyond its quota or depth. Limit decompressed output to the declared Data Length and that hard cap.
- **Use two string codecs.** Protocol strings are VarInt-length UTF-8 with a UTF-16 code-unit limit. NBT strings are unsigned-short-length modified UTF-8. A single shared "read string" helper will be wrong somewhere.
- **Implement Position and UUID as raw helpers, not generic structs.** The packed Position order is x, z, y; UUIDs are two 64-bit halves, not text.
- **Treat all client bytes as hostile.** Every decode error should become a clean disconnect or connection close, never a trap. Fuzz the frame decoder, NBT parser and every packet decoder. Test that malformed input cannot cause unbounded allocation or deep recursion.
- **Use the correct disconnect packet per state.** Login, Configuration and Play each have their own Disconnect packet, and their text components are NBT, not JSON. Status simply closes the socket.
- **Handle Keep Alive and Ping in every state that defines them.** Configuration has its own Keep Alive and Ping/Pong; Play has Keep Alive. Missing replies cause timeouts.
- **Use audited crypto.** AES-128-CFB8, X25519, HKDF and zlib are outside what Blood's unaudited crypto packages should carry for a public server. Plan an FFI boundary to OpenSSL (or another audited library) if Blood does not expose tested implementations.
- **Keep the 26.3 wiki open as a reference, not as the target.** Use its packet descriptions and notes, then overlay the 26.4 login and 26.4.1 deltas. Mark every 26.4-specific behaviour in code comments with its source, and verify against the 26.4.1 client.
