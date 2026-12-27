# 14 — Login, Authentication, and Encryption (Coagulate Research)

## Summary

Coagulate must handle four separate systems: **session authentication**, **transport encryption**, **player profiles/skins**, and **chat signing**. They are related, but they are independent. For example, an offline-mode server has no session authentication, but it still has profiles and may still use encryption.

The current Java release is **26.4.1 (protocol 779)**. Minecraft 26.4 replaced the long-standing RSA login handshake with an **X25519 key exchange plus HKDF-SHA256**, and it made encryption and compression activation explicit through **Apply Options / Options Applied** and **Login Success / Login Acknowledged**. The Minecraft Wiki protocol pages still describe 26.3 (protocol 777). The 26.4 details in this report come from the 26.4 release notes and from community implementations that state they tested against the vanilla 26.4 JAR and known-answer vectors. Treat those details as high-confidence, but verify them against the 26.4.1 server JAR before release.

For local testing, Coagulate does not need a real Microsoft account. The server only talks to a session server. Use offline mode for most development, a mock HTTP session server for automated tests, and Drasl for a full end-to-end login with a real client.

## Key findings

### 1. Version baseline

- **Current target:** Java Edition **26.4.1**, protocol **779**, released 17 December 2026 [6]. The 26.4.1 hotfix is not compatible with 26.4 servers [6].
- **Protocol 26.4 change:** Minecraft 26.4 (protocol 778) changed the login protocol [5]. The 26.4.1 wire layout and packet IDs are the same as 26.4, but the protocol number is 779 [16].
- **Important:** the 26.4 key-exchange signature includes the protocol version [13]. A 26.4 client and a 26.4.1 server must use their own protocol number, not the other version's number.
- **Documentation gap:** [2] currently documents 26.3 (protocol 777). Use [5] for the 26.4 changes, [13], [14], and [15] for wire details, and [16] for 26.4.1 inheritance.

### 2. Login flow (26.4+)

The diagram below shows the normal online flow, and the alternative offline flow.

```mermaid
sequenceDiagram
    autonumber
    participant C as Client
    participant S as Coagulate server
    participant SS as Session server

    C->>S: Handshake (intent 2 = login, 3 = transfer)
    C->>S: Login Start (name, client UUID)
    alt Online mode (26.4+ key exchange)
        S->>S: Make X25519 key pair and random salt
        S-->>C: Encryption Request (salt, "server", server public key DER, shouldAuthenticate = true)
        C->>C: Make X25519 key pair; get shared secret; derive keys with HKDF-SHA256
        C->>SS: POST /session/minecraft/join (accessToken, selectedProfile, serverId = authDigest)
        SS-->>C: 204 No Content
        C-->>S: Encryption Response (client public key DER, 32-byte HMAC signature)
        S->>S: Check signature; derive the same keys and IVs
        S->>SS: GET /session/minecraft/hasJoined?username=... and serverId=authDigest
        SS-->>S: 200 profile (id, name, properties including textures)
        S-->>C: Apply Options (encryption flag)
        C-->>S: Options Applied (plaintext, under old settings)
        Note over C,S: Encryption starts. AES-128-CFB8 with a separate key and IV per direction.
        S-->>C: Set Compression (threshold)
        S-->>C: Login Success (profile, sessionId, compression flag)
        C-->>S: Login Acknowledged
        Note over C,S: Compression starts after this packet.
    else Offline mode
        Note over C,S: No Encryption Request. No session-server calls.
        S->>S: UUID = UUIDv3("OfflinePlayer:" + name)
        S-->>C: Set Compression (optional)
        S-->>C: Login Success (profile with no properties, sessionId, options)
        C-->>S: Login Acknowledged
    end
    Note over C,S: Protocol state changes to Configuration.
```

The vanilla offline branch above does not use encryption. A custom server can use encryption without authentication by sending Encryption Request with `shouldAuthenticate = false`, then using Apply Options [13], [14]. Offline encryption has been part of the protocol since 1.20.5, but the vanilla server does not configure it [3].

#### 26.4 login packet IDs

The IDs below come from the 26.4 protocol data [15]. Official 26.4 packet names are not fully documented on the Wiki yet; the client error text uses `clientbound/minecraft:key` for the key packet.

| Direction | ID | Packet | Main fields / notes |
|---|---:|---|---|
| S→C | 0x00 | Disconnect (login) | JSON/NBT text component reason. |
| S→C | 0x01 | Encryption Request / Key | `salt` (i64), `serverId` string ("server" in vanilla), X25519 public key (X.509 DER), `shouldAuthenticate` bool. |
| S→C | 0x02 | Login Success (`login_finished`) | UUID, name, properties, session UUID, options byte. |
| S→C | 0x03 | Set Compression | VarInt threshold. |
| S→C | 0x04 | Login Plugin Request | Plugin handshake. |
| S→C | 0x05 | Cookie Request | Cookie request. |
| S→C | 0x06 | Apply Options | One options byte. Added in 26.4. |
| C→S | 0x00 | Login Start | Name (max 16 in vanilla), player UUID. Vanilla ignores the client UUID. |
| C→S | 0x01 | Encryption Response / Key | Client X25519 public key DER, 32-byte HMAC signature. |
| C→S | 0x02 | Login Plugin Response | Plugin handshake reply. |
| C→S | 0x03 | Login Acknowledged | No fields. Moves to Configuration. |
| C→S | 0x04 | Cookie Response | Cookie reply. |
| C→S | 0x05 | Options Applied | No fields. Added in 26.4. |

#### 26.4 X25519 key exchange

The exchange is not a plain Diffie-Hellman exchange. It uses the X25519 result as input to HKDF-SHA256, then uses HMAC-SHA256 for authentication. Both sides must derive the same keys and IVs.

1. **Server key and salt:** the server makes an X25519 key pair. The server can reuse the key for `key-rotation-period-seconds` (default 60 seconds in 26.4); 0 creates a new key for each connection [5], [13]. The server also makes a random per-connection 64-bit `salt` [13].
2. **Public key encoding:** both keys are 44-byte X.509 SubjectPublicKeyInfo DER values: a 12-byte X25519 SPKI prefix followed by the 32-byte raw public key [13]. Reject other key types and non-canonical encodings.
3. **Shared secret:** both sides compute the normal RFC 7748 X25519 shared secret [13], [33]. Reject a low-order peer key that gives an all-zero shared secret.
4. **HKDF salt:** concatenate the 8-byte big-endian per-connection salt with this fixed 24-byte salt (three signed 64-bit big-endian longs) [13]:
   - `3195254534265565831`
   - `8302438179253405948`
   - `6794457759077931664`
5. **HKDF-SHA256 outputs** (RFC 5869 [34]). Let `clientName` be the Login Start name, `protocol` the raw protocol integer, and `authParam` be byte `1` when `shouldAuthenticate` is true, otherwise byte `2` [13]:
   - 16-byte key `a_to_b`: info = `a_to_b;a=server;b=<clientName>;protocol=<protocol>` (server → client)
   - 16-byte key `b_to_a`: info = `b_to_a;a=server;b=<clientName>;protocol=<protocol>` (client → server)
   - 32-byte key `authenticate`: info = `authenticate;a=server;b=<clientName>`
   - 32-byte key `verify`: info = `verify;a=server;b=<clientName>`
6. **Client signature:** HMAC-SHA256 with `verify` over the concatenation of:
   - `protocol` as 4-byte big-endian integer
   - ASCII `+`
   - `salt` as 8-byte big-endian integer
   - ASCII `+`
   - one byte: `1` if `shouldAuthenticate`, else `2`
   - ASCII `+` + ASCII `server` + ASCII `+` + server public key DER
   - ASCII `+` + `clientName` + ASCII `+` + client public key DER

   The client sends this 32-byte value as the signature in Encryption Response. The server must compare it in constant time.
7. **Session server ID:** HMAC-SHA256 with `authenticate` over `serverPublicKeyDER + "+" + clientPublicKeyDER`. Take the first 25 bytes and encode them with RFC 4648 base32hex (uppercase alphabet `0-9A-V`, 40 characters) [13], [35]. This string is the `serverId` that the client posts to `/session/minecraft/join` and the server sends to `hasJoined`.
8. **AES IVs:** the vanilla implementation draws both IVs from one `java.util.Random` seeded with `java.util.Arrays.hashCode(signature32)` [13]. It takes the server-to-client IV first (16 bytes), then the client-to-server IV (16 bytes). This is unusual, but it is required for vanilla interop.
9. **Ciphers:** the server writes with the `a_to_b` key and server-to-client IV, and reads with the `b_to_a` key and client-to-server IV. The client does the opposite. Each direction is an independent, continuous **AES-128-CFB8** stream [13].

Passage's 26.4 implementation states that its known-answer tests match the vanilla 26.4 JAR [13]. The node-minecraft-protocol implementation uses the same derivation and was tested against a vanilla 26.4 server with a local session server [14].

#### Activation of encryption and compression

26.4 changed when new settings take effect [5]. The old immediate-switch behavior could lose packet boundaries.

- **Encryption:** the server sends `Apply Options` with bit 0 (value 1). The client switches its read side, receives the packet under the old settings, replies with `Options Applied` under the old settings, and then switches its write side. The server enables encryption after it receives `Options Applied`. The vanilla server sends `Apply Options` only after `hasJoined` succeeds [13], [14].
- **Compression:** the server sends `Set Compression` with the threshold. Compression does not start at once. It starts when the client processes `Login Acknowledged` after `Login Success` carried bit 1 (value 2) in its options byte [13], [14].
- **Login Success options:** the options byte is the set of options that start after `Login Acknowledged`. In the vanilla online flow, encryption is already active through `Apply Options`, so this byte contains only the compression flag (2), or 0 when compression is disabled [13], [14].
- **Apply Options bits:** 1 = encryption, 2 = compression [13].
- **Compression packet order:** in the online flow, the server sends `Set Compression` after encryption is active and before `Login Success`. In the offline flow, it sends `Set Compression` directly before `Login Success` [14].

#### Legacy login flow (26.3 and earlier)

Coagulate may want to support old clients through a compatibility layer or a proxy. The old handshake still appears in [1], [2], and older server implementations.

| Step | 26.3 and earlier |
|---|---|
| Key exchange | Server sends an RSA public key in X.509 SubjectPublicKeyInfo DER, a random verify token, and an empty server ID string. The vanilla key is 1024-bit; longer keys work with vanilla clients. |
| Client response | Client makes a random 16-byte AES secret, encrypts the secret and verify token with RSA PKCS#1 v1.5, and sends both. |
| Encryption | AES-128-CFB8; key = IV = shared secret; separate cipher objects for each direction; one continuous stream in each direction. The feedback size must be 8 bits. |
| Authentication | Server ID hash = `new BigInteger(SHA1(serverIdString + sharedSecret + serverPublicKeyDER)).toString(16)` [7]. Leading zeros are dropped. A negative value starts with `-`. For 1.7+, the base server ID string is empty. |
| Activation | Client turns on encryption after it sends Encryption Response. Server turns it on after it checks the token. `Set Compression` applies to the next packet, which is normally `Login Success`. |
| Offline encryption | 1.20.5 added `Should authenticate` to Encryption Request. If false, both sides use encryption without session authentication. Vanilla still does not enable this in offline mode [3]. |

**Legacy caveat:** some 1.19.x versions used an alternate Encryption Response form with a signed nonce instead of the verify token when the client had a profile key. The 1.20.5–26.3 schema has only `sharedSecret` and `verifyToken` [15]. Verify each legacy version separately if Coagulate supports old clients.

### 3. Session-server authentication

The Minecraft server never talks to Microsoft or Xbox Live. The launcher completes Microsoft OAuth, Xbox Live, XSTS, the Minecraft access token, the entitlement check, and the profile lookup [8]. The server only sees the result of the session-server check. This is the boundary that Coagulate can mock.

#### Client join request

The client sends an HTTP POST to `https://sessionserver.mojang.com/session/minecraft/join` [1], [7]:

- Header: `Content-Type: application/json`
- Body: `accessToken`, `selectedProfile` (UUID without hyphens), `serverId`
- Success: HTTP 204 No Content.
- A bad body, missing JSON body, or wrong content type can return 403 Forbidden [1].
- A player with multiplayer disabled can get 403 `InsufficientPrivilegesException`. A banned player can get `UserBannedException` [1].
- Mojang rate-limits this endpoint to about 6 joins per 30 seconds per account [7].

Only the last `serverId` sent for an account makes `hasJoined` succeed [1]. This prevents reuse of an old login proof.

#### Server verification request

The server sends an HTTP GET to `https://sessionserver.mojang.com/session/minecraft/hasJoined` [1], [7]:

`username=<name>&serverId=<hash>&ip=<client IP>`

- `username` is the name from Login Start. It is case-insensitive. Use the `name` field from the response as the profile name.
- `serverId` is the legacy SHA-1 hash on 26.3 and earlier, or the 26.4 base32hex auth digest on 26.4+ [7], [13].
- `ip` is optional. The vanilla server adds it only when `prevent-proxy-connections=true` [1], [4].
- Success: HTTP 200 with JSON: `id` (UUID without hyphens), `name`, and `properties` [1].
- Failure: 204 or 404 when the session is not valid. Treat a timeout, 5xx, malformed JSON, or missing `id` as a login failure. In online mode, fail closed.

The response `id` must be converted from `11111111222233334444555555555555` to the normal hyphenated UUID before login continues [1].

#### Authentication limits

- **Server never receives the access token.** Do not log it or ask clients to send it to Coagulate.
- **Offline mode is not authentication.** Anyone can claim any name.
- **Do not trust the Login Start UUID.** Vanilla ignores it [2]. In online mode, replace it with the UUID from `hasJoined`. In offline mode, derive it from the name.
- **Use a login timeout.** A client that sends Login Start and then stalls must be disconnected. The node-minecraft-protocol server uses a 30-second default login timeout [14]. It also has a slow-login timeout for the handshake.
- **Cache carefully.** Public keys and profiles change. Session checks must be per login. Do not cache a successful `hasJoined` result for other connections.

### 4. Offline mode and UUID derivation

Offline mode is selected by `online-mode=false` [4].

- The server skips Encryption Request and Encryption Response. It sends `Login Success` directly. A client can tell that a server is offline when it gets `Login Success` without Encryption Request [3].
- The vanilla server uses a **version 3 name-based UUID** from the UTF-8 bytes of `OfflinePlayer:<player name>` [2], [36]. Java's `UUID.nameUUIDFromBytes` uses MD5, sets the version to 3, and sets the RFC 4122 variant bits.
- The input is case-sensitive. Preserve the exact Login Start name.
- Example: `OfflinePlayer:Notch` gives `b50ad385-829d-3141-a216-7e7d7539ba7f`.

Java-equivalent algorithm:

1. Compute MD5 of UTF-8 `"OfflinePlayer:" + name`.
2. Set byte 6 high nibble to 3.
3. Set byte 8 high two bits to `10`.
4. Format the 16 bytes as a UUID.

Coagulate does not have to use this UUID, but using it keeps compatibility with vanilla offline worlds and with migration tools [19]. A different UUID changes player data. If Coagulate changes the rule, document it and provide a migration path.

Offline-mode limits:

- No encryption unless Coagulate implements the optional `shouldAuthenticate=false` key exchange.
- No Mojang profile. The vanilla server sends empty properties, so clients do not receive signed textures.
- Chat cannot be signed with a Mojang-trusted profile key.
- **Set `enforce-secure-profile=false`.** The default is true [4], [9]. With true, clients that do not have a Mojang-signed profile key are rejected. If false, unsigned chat is accepted, but it is marked as unsecured and cannot be reported [4].

For offline skins, use a client-side skin mod, a plugin that injects texture properties, or a tool such as Drasl's offline-skin lookup [19].

### 5. Player profiles and skins

A player profile contains a UUID, a name, and a list of properties. Login Success carries this profile. In 26.4, it also carries `sessionId` and the options byte [15].

#### GameProfile properties

Each property has `name`, `value`, and an optional `signature` [2], [15]. For skins and capes, the property name is `textures`:

- `value` is base64-encoded JSON [7].
- The JSON contains: `timestamp`, `profileId` (without hyphens), `profileName`, optional `signatureRequired`, and a `textures` object.
- `textures.SKIN.url` is the skin URL. Optional `textures.SKIN.metadata.model = "slim"` selects the Alex model; no metadata means classic.
- `textures.CAPE.url` is the cape URL when a cape exists.
- `signature` is a base64 signature over the property value. The client verifies it with Mojang's `profilePropertyKeys` from `GET https://api.minecraftservices.com/publickeys` [7].

Coagulate should treat profile properties as opaque strings. Do not decode and re-encode `value`, and do not recalculate the signature. Pass the exact strings from `hasJoined` to the client.

#### Where profiles are sent

- **Login Success:** the joining player's profile [2].
- **Player Info Update (Add Player):** each known player's UUID, name, and GameProfile properties, so clients can show skins and tab-list entries [2].
- **Player Info Update (Initialize Chat):** the player's chat session and public-key data [2]. See the next section.

Mojang's profile endpoint is rate-limited to about 200 requests per 2 minutes [7]. Coagulate should not fetch a profile per tick or per skin render.

#### What the server should store

Store the resolved profile from `hasJoined`, or the derived profile in offline mode. Do not store a "trusted" client-supplied name and UUID pair without resolving it.

A server can supply a customized texture property in offline mode, but vanilla clients verify the property signature against Mojang's keys. A custom key needs a client-side agent such as authlib-injector or Loki [17], [18], [21], [22]. In automated tests, the test client can accept a test key.

#### New session ID field

Since 26.2, Login Success has a `sessionId` UUID [12], [13]. This is a telemetry session identifier shared by players in one multiplayer session [12]. It is **not** the chat session UUID. Chat sessions still use the Player Session packet [2].

### 6. Chat signing and enforce-secure-profile

Chat signing is still present in 26.4. The 26.4 protocol data still has Player Session, Chat Message, Signed Chat Command, Acknowledge Message, Player Chat Message, and Player Info Update Initialize Chat [15]. The 26.4 change is in login; the secure-chat model remains the 1.19.3+ model with the 1.20.5 session-reset rules.

#### Player profile key

The launcher obtains a short-lived RSA key pair for the player from `POST https://api.minecraftservices.com/player/certificates` [7]. The response includes:

- `keyPair.privateKey` and `keyPair.publicKey` (PEM)
- `publicKeySignature` (1.19 format)
- `publicKeySignatureV2` (1.19.1+ format)
- `expiresAt` and `refreshedAfter`

The client sends its public key data in the serverbound **Player Session** packet during Play [2]:

- `sessionId`: a random UUID for this chat session.
- `expiresAt`: Unix epoch milliseconds.
- `publicKey`: X.509 DER bytes, maximum 512 bytes.
- `keySignature`: Mojang's signature, maximum 4096 bytes.

For the current V2 format, Mojang signs SHA-1 over the player UUID, the expiration timestamp, and the public-key DER bytes with its RSA key [14]. The server verifies the signature with Mojang's `playerCertificateKeys` from `/publickeys` [7]. Verify the key type, the expiry, and the signature before use [14].

The client can refresh its key without reconnecting and send a new Player Session packet [10].

#### Distributing keys and signing messages

- The server distributes each player's chat session ID, key expiry, public key, and key signature to other clients with **Player Info Update: Initialize Chat** [2].
- The client sends **Chat Message** with the message text, timestamp, salt, an optional 256-byte RSA signature, the last-seen message count, a 20-bit acknowledged bitset, and a checksum [2].
- The signed payload is SHA-256 with RSA over [2], [14]:
  1. format version `1` as a 4-byte integer
  2. sender UUID (16 bytes)
  3. chat session UUID (16 bytes)
  4. message index within the session (4-byte integer, starts at 0)
  5. salt (8-byte long)
  6. timestamp in seconds (8-byte long; packet timestamp is in milliseconds)
  7. message length in bytes (4-byte integer)
  8. message bytes
  9. last-seen count (4-byte integer, 0–20)
  10. each last-seen 256-byte signature, from oldest to newest
- Signed Chat Command carries a separate signed-argument list. Since 1.20.5, commands without signed arguments use the unsigned Chat Command packet [11].
- The server validates the message, keeps per-sender message order and index, and broadcasts **Player Chat Message** with the signature and the last-seen signature chain [2], [14].
- Clients acknowledge messages with **Acknowledge Message**. The server updates the player's last-seen set and checks the 20-bit acknowledgment and checksum [2], [14].
- Entering the Configuration state starts a new chat session [11]. A server can also send `Reset Chat` in Configuration [11].

This is a large subsystem. Coagulate can start with unsigned chat, but if it sends signed chat packets, it must validate them correctly. Do not pass through unverified signatures as trusted.

#### enforce-secure-profile

`enforce-secure-profile` in `server.properties` controls whether a player must have a Mojang-signed profile public key [4].

- **Default:** true. It became the dedicated-server default in 1.19.1 [9].
- **true:** only players with a Mojang-signed public key can join. A client with no key is rejected. A key with a bad or expired signature is rejected. The vanilla error keys include `multiplayer.disconnect.missing_public_key` and `multiplayer.disconnect.invalid_public_key_signature` [14].
- **false:** players without a signed key can join. Their chat messages stay unsigned. The client shows a warning when it joins such a server [4].
- **Offline mode:** there is no Mojang-signed key for offline accounts. Use `enforce-secure-profile=false` for local tests and offline servers [4].
- **Client notice:** the play-state Login packet has an `Enforces Secure Chat` boolean, and Login Success in 26.4 has options. The server tells the client whether it enforces secure chat [2].
- **Independence:** `online-mode` and `enforce-secure-profile` are different settings. Online mode controls session authentication. Secure profile controls possession of a Mojang-signed chat key.

Chat reporting is a client-to-Mojang service. Coagulate does not submit reports. Signed chat enables clients to make reports; unsigned chat does not [4].

### 7. Testing authentication locally without Microsoft accounts

#### A. Offline mode (fastest path)

1. Set `online-mode=false` and `enforce-secure-profile=false` in the test server configuration [4].
2. Use an offline launcher profile, such as an offline account in Fjord Launcher or Prism Launcher, or a custom protocol test client.
3. Join with any valid name. Coagulate derives the UUID v3 and sends an empty property list.
4. Test unsigned chat, profile display with default skins, and login state transitions. Encryption and secure chat are not exercised.

Offline mode is a test mode. Do not expose an offline server to the Internet.

#### B. Minimal mock session server (best for automated tests)

Coagulate should make the session-server base URL configurable. Then a test process can implement only two HTTP endpoints:

- `POST /session/minecraft/join`: accept a JSON body, check the access token and profile ID against fixtures, save the `serverId` keyed by account, and return 204. Test wrong content type, malformed JSON, and error statuses.
- `GET /session/minecraft/hasJoined`: read `username` and `serverId`, compare with the saved join, and return 200 with a fixture profile, or 204 when the session is unknown or stale.

The fixture profile should have an undashed UUID, a name, and a `textures` property. Use both a signed and an unsigned property to test pass-through.

Test both server ID forms:

- 26.3 and earlier: legacy SHA-1 `BigInteger.toString(16)` hash, including a negative hash case.
- 26.4+: 40-character base32hex auth digest.

A real vanilla client cannot trust a custom session-server key without a client-side agent. For protocol tests, use a test client that accepts the mock key. For real-client tests, use Drasl and an agent as described below.

#### C. Drasl (full local Yggdrasil / Mojang API emulator)

Drasl is a self-hosted alternative authentication server. It implements authentication, skins, and capes, and it supports authlib-injector and the Yggdrasil protocol [17].

Useful Drasl features for Coagulate tests [17], [18], [19]:

- **Accounts without Microsoft:** local username/password accounts and invite links.
- **Offline UUIDs:** `PlayerUUIDGeneration = "offline"` gives UUIDs that match an `online-mode=false` migration.
- **Skins and capes:** web UI and skin upload; `OfflineSkins` can resolve skins for offline UUIDs.
- **Public-key signing:** `SignPublicKeys = true` signs player public keys to support `enforce-secure-profile=true`.
- **Server redirect for vanilla 1.16+:** start the server with JVM properties such as [18]:
  - `-Dminecraft.api.env=custom`
  - `-Dminecraft.api.session.host=https://drasl.example.com/session`
  - `-Dminecraft.api.services.host=https://drasl.example.com/services`
  - and the related `auth`, `account`, `profiles`, and `discovery` hosts from the Drasl usage page.
- **Servers older than 1.16:** use Loki or authlib-injector as a Java agent [18], [21], [22].
- **Clients:** Fjord Launcher and HMCL support authlib-injector accounts [18], [23]. Vanilla clients need authlib-injector or Loki on the client side to trust Drasl's profile and public-key signatures [17], [18].
- **Bots:** node-minecraft-protocol supports `sessionServer` and `authServer` options [18]. Drasl's documentation says Mineflayer chat signing with third-party API servers is not supported. Set `enforce-secure-profile=false` and disable chat signing for such bots [18].
- **Fallback servers:** if Drasl falls back to Mojang or another API server, the server must set `enforce-secure-profile=false`. Drasl must set `SignPublicKeys=false` for 1.21+ fallback compatibility [19].

Drasl does not replace Coagulate's protocol code. It replaces the remote session server, so Coagulate still has to implement the client-side join/hasJoined exchange and the key exchange.

#### D. Real-client test configuration

- **Server:** Coagulate with `online-mode=true`, a custom session server URL pointing to Drasl or the mock, and a matching `enforce-secure-profile` setting.
- **Client:** Fjord Launcher or Prism with authlib-injector, or Loki as a Java agent [18], [21], [23].
- **For secure profile tests:** use `SignPublicKeys=true` in Drasl and the matching client agent. Verify that the client trusts Drasl's player certificate key.
- **For unsigned chat tests:** use `enforce-secure-profile=false`.

Drasl's 26.4.1 compatibility is not verified in this report. Drasl implements the session endpoints and key signing; it does not implement the login key exchange.

### 8. Blood language fit

Blood is pre-alpha. The official README and stdlib say cryptography and TLS are unaudited, and they warn against production use [24], [25]. As of the current `dev` branch, the standard library has useful building blocks:

- `std.crypto.x25519`: RFC 7748 X25519 with low-order-point rejection and secret wiping [26].
- `std.crypto.hkdf`: HKDF over SHA-256, SHA-384, and SHA-512 [27].
- `std.crypto.hmac`: HMAC-SHA1, HMAC-SHA256, HMAC-SHA384, and HMAC-SHA512 [25].
- `std.crypto.sha1`, `md5`, `sha256`, `sha512`: hash functions. The stdlib docs mark MD5 and SHA-1 as legacy-only [25].
- `std.enc.Base32.HexNoPad`: RFC 4648 base32hex without padding, useful for the 26.4 auth digest [29].
- `std.rand`: seeded deterministic generators for tests; `std.sys.Random` for OS entropy [30].

Gaps for this topic:

- **No RSA module in `std/crypto`.** No RSA key generation, PKCS#1 v1.5 encryption/decryption, or RSA-SHA256/RSA-SHA1 signature verification is visible in `std/crypto` [25].
- **No public AES-CFB8 stream API.** The AES implementation in [28] is package-internal and backs AES-GCM. CFB8 is not the same as GCM or CBC.
- **No Java-compatible `java.util.Random` or `Arrays.hashCode` helper** was found in the crypto files. The 26.4 IV derivation needs both.

Do not write ad hoc cryptography in Blood unless it is small, reviewed, and tested against vectors. Prefer an audited native library through Blood FFI, such as AWS-LC or OpenSSL, for RSA and AES-CFB8. The stdlib docs show the FFI pattern and state that std.crypto has no service indirection [25].

## Resources

### Minecraft protocol and authentication

1. https://minecraft.wiki/w/Java_Edition_protocol/Encryption — Legacy RSA/AES-CFB8 encryption, client join, server hasJoined, login hash, and profile response.
2. https://minecraft.wiki/w/Java_Edition_protocol/Packets — Current Wiki packet layouts (26.3): Login, Player Session, Player Chat Message, Player Info Update, Play Login.
3. https://minecraft.wiki/w/Java_Edition_protocol/FAQ — Normal login sequence, offline mode, and 1.20.5 offline-encryption note.
4. https://minecraft.wiki/w/Server.properties — online-mode, enforce-secure-profile, prevent-proxy-connections, compression, and related settings.
5. https://minecraft.wiki/w/Java_Edition_26.4 — 26.4 release notes: X25519 login rewrite, Apply Options, handshake properties, key rotation.
6. https://minecraft.wiki/w/Java_Edition_26.4.1 — 26.4.1 hotfix, protocol 779, incompatibility with 26.4.
7. https://minecraft.wiki/w/Mojang_API — join/hasJoined, server ID algorithm, textures/profile payload, public keys, player certificates.
8. https://minecraft.wiki/w/Microsoft_authentication — Launcher-side Microsoft, Xbox Live, XSTS, Minecraft token, entitlement, and profile flow.
9. https://minecraft.wiki/w/Java_Edition_1.19.1 — Secure-chat changes and enforce-secure-profile default.
10. https://minecraft.wiki/w/Java_Edition_1.19.3 — Chat session, profile-key refresh, and chat packet changes.
11. https://minecraft.wiki/w/Java_Edition_1.20.5 — Chat session reset on Configuration, split signed command packet, and other chat changes.
12. https://minecraft.wiki/w/Java_Edition_26.2 — server_session_id telemetry identifier.
16. https://github.com/minekube/gate/pull/1455 — 26.4.1 protocol 779 inherits 26.4 packet IDs and wire layouts.

### 26.4 implementation references

13. https://github.com/scrayosnet/passage/pull/211 — 26.4 X25519/HKDF handshake, Apply Options, Vanilla-matched known-answer tests, and packet field notes.
14. https://github.com/Crash-Testers-Anonymous/node-minecraft-protocol/pull/3 — 26.4 client/server login implementation, sessionKeys.js, and vanilla-server test notes.
15. https://github.com/MCCitiesNetwork/node-minecraft-data/pull/2 — 26.4 protocol.json: packet IDs, login fields, and options byte.
32. https://github.com/AuthMe/AuthMeReloaded/pull/3209 — Independent 26.4 X25519 login implementation and Vanilla-vector tests.

### Local authentication and mock servers

17. https://github.com/unmojang/drasl — Drasl alternative auth server: features, compatibility, offline UUIDs, SignPublicKeys.
18. https://github.com/unmojang/drasl/blob/master/doc/usage.md — Drasl client/server setup, Vanilla JVM properties, Velocity, and bot notes.
19. https://github.com/unmojang/drasl/blob/master/doc/configuration.md — SignPublicKeys, OfflineSkins, fallback, token, and player-name options.
20. https://github.com/unmojang/drasl/blob/master/doc/recipes.md — Example offline UUID, fallback, and enforce-secure-profile setups.
21. https://github.com/yushijinhun/authlib-injector — Client/server agent for custom Yggdrasil-compatible authentication.
22. https://github.com/unmojang/Loki — Yggdrasil agent for Minecraft servers.
23. https://github.com/unmojang/FjordLauncher — Launcher with authlib-injector account support.

### Blood language and cryptographic primitives

24. https://github.com/anomalyco/blood — Blood repository and README; points to the standard library and skill docs.
25. https://github.com/anomalyco/blood/blob/dev/std/crypto/README.md — std.crypto status: unaudited, legacy hashes, FFI guidance, and test limits.
26. https://github.com/anomalyco/blood/blob/dev/std/crypto/x25519.blood — X25519 public API and low-order-point handling.
27. https://github.com/anomalyco/blood/blob/dev/std/crypto/hkdf.blood — HKDF extract/expand APIs.
28. https://github.com/anomalyco/blood/blob/dev/std/crypto/aes.blood — Package-internal AES core used by AES-GCM.
29. https://github.com/anomalyco/blood/blob/dev/std/enc.blood — Base32 Standard/Hex, padding variants, Base64, and hex helpers.
30. https://github.com/anomalyco/blood/blob/dev/std/rand.blood — Seeded random streams and OS entropy.
31. https://blood-lang.org/llms.txt — Blood documentation index and pre-alpha crypto warning.

### Specifications

33. https://www.rfc-editor.org/rfc/rfc7748 — X25519 Diffie-Hellman and low-order-point rules.
34. https://www.rfc-editor.org/rfc/rfc5869 — HKDF extract/expand.
35. https://www.rfc-editor.org/rfc/rfc4648 — Base32 and base32hex alphabets.
36. https://docs.oracle.com/en/java/javase/25/docs/api/java.base/java/util/UUID.html — Java UUID.nameUUIDFromBytes behavior for offline UUIDs.

## Open questions

1. **Exact 26.4.1 constants:** Are the X25519 derivation labels, fixed salt, Java Random seeding, and server name "server" identical between 26.4 (778) and 26.4.1 (779) apart from the signed protocol number? [13], [16] imply yes for wire layout, but no source here tested 26.4.1 directly.
2. **Official 26.4 packet names:** The Wiki does not yet document 26.4. Confirm whether clientbound key is `minecraft:key` and whether serverbound key uses the same name.
3. **Vanilla 26.4.1 offline flow:** Does vanilla still skip encryption completely in offline mode and send Login Success with only the compression option? Verify against the 26.4.1 JAR.
4. **Server key rotation:** How does vanilla 26.4.1 behave when `key-rotation-period-seconds` expires during an active login? Does it apply only to new connections?
5. **Profile key cache policy:** How often does the vanilla server refresh `/publickeys` and player certificates? How should Coagulate handle key rotation and stale keys?
6. **Chat signing scope:** Does Coagulate need full signed chat and report compatibility, or is unsigned chat with `enforce-secure-profile=false` enough for the first release?
7. **Drasl and 26.4.1 secure profile:** Does Drasl's `SignPublicKeys` work end-to-end with a 26.4.1 client under `enforce-secure-profile=true`? This was not tested here.
8. **Proxies:** If Coagulate sits behind Velocity or BungeeCord, where do encryption, session checks, and profile keys terminate? This needs a separate proxy/threat-model decision.
9. **New profile data:** 26.x protocol data includes ResolvableProfile and PlayerSkinPatch fields in some packet types [15]. Decide whether Coagulate exposes those features or treats profiles as opaque.
10. **Legacy support:** Does Coagulate need 26.3 and earlier clients? If not, omit the RSA branch. If yes, the legacy branch needs its own vectors and tests.

## Recommendations for Coagulate

1. **Target 26.4.1 (protocol 779) first.** Build the new X25519 login path as the primary implementation. Keep the legacy RSA path behind a version switch only if old clients are a requirement.
2. **Isolate authentication from the rest of the server.** Put the login state machine, key exchange, session-server client, and profile resolution in one module with clear states: Handshake → Login Start → Key Exchange → Authenticate → Apply Encryption → Compression/Login Success → Login Acknowledged → Configuration.
3. **Make the session server configurable.**
   - `onlineMode: bool`
   - `sessionServerBaseUrl: str` (default Mojang; a mock or Drasl in tests)
   - `enforceSecureProfile: bool`
   - `preventProxyConnections: bool`
   - `compressionThreshold: i64`
   - `loginTimeoutSeconds`
   - `keyRotationPeriodSeconds`
   - `allowedConnectionIds` if the 26.4 handshake query filter is used [5]
4. **Use Blood primitives where they fit.** Use `std.crypto.x25519`, `std.crypto.hkdf`, `std.crypto.hmac`, `std.crypto.sha1`, `std.crypto.md5`, and `std.enc.Base32.HexNoPad` [26], [27], [29]. Add a small, reviewed implementation of Java's `Arrays.hashCode` and `java.util.Random` for the 26.4 IV derivation [13].
5. **Do not invent crypto for missing primitives.** Add a narrow FFI layer to an audited library for AES-128-CFB8 and RSA (PKCS#1 v1.5 encryption/decryption, RSA-SHA256 verify, RSA-SHA1 verify). Test the layer against RFC/RFC-like vectors and the Vanilla-known vectors from [13] and [32].
6. **Use constant-time comparisons** for verify tokens, HMAC signatures, and key signatures. Wipe shared secrets, derived keys, IVs, and RSA plaintext buffers. Do not log secrets or access tokens.
7. **Handle stream state correctly.** Enable AES-CFB8 only after the correct packet is acknowledged. Keep one continuous cipher state per direction across packet boundaries. Do not reset the cipher per packet. Enforce the same rule for compression.
8. **Validate every login input.**
   - Bound the username length and character set.
   - Ignore the client-supplied UUID for identity.
   - Reject malformed DER, wrong key type, low-order X25519 keys, and overlong properties.
   - Convert the hasJoined UUID correctly.
   - Use the response name, not the Login Start name, in online mode.
9. **Treat profiles as opaque data.** Copy the `properties` array exactly from `hasJoined`. Never re-sign or re-encode `value` or `signature`. Store the profile and send it in Login Success and Player Info Update.
10. **Implement offline UUIDs exactly.** Use UUID v3 over `OfflinePlayer:<name>` with UTF-8 bytes and the exact name casing [2], [36]. Document that offline mode is not authentication and never enable it on a public server.
11. **Default to safe settings.** For production defaults, use `onlineMode=true`, `enforceSecureProfile=true`, and `preventProxyConnections=false`. For local development profiles, use offline mode and `enforceSecureProfile=false`.
12. **Phase chat signing.**
    - **Phase 1:** Accept unsigned chat with `enforce-secure-profile=false`. Send the correct "secure chat not enforced" flag to clients.
    - **Phase 2:** Implement Player Session, Mojang public-key verification, Initialize Chat distribution, and signed-message validation.
    - **Phase 3:** Implement signed commands, acknowledgment/checksum handling, and session reset on Configuration.
    - If Phase 2 is incomplete, do not claim secure-chat support.
13. **Build the test matrix before the protocol code.**
    - Unit tests: legacy hash positive and negative; base32hex auth digest; HKDF labels; Java Random IVs; UUID v3; profile JSON pass-through.
    - Mock HTTP tests: join 204, hasJoined 200, 204, 404, timeout, 500, malformed JSON, wrong content type.
    - Stream tests: encryption and compression activation boundaries; multiple packets in one TCP read; packets split across TCP reads.
    - End-to-end tests: offline client, mock session server with a test client, Drasl with Fjord/Prism plus authlib-injector or Loki, and Drasl with `SignPublicKeys=true` for secure profile.
14. **Use services/effects for deterministic tests.** Blood's effects model lets tests replace the HTTP client, clock, and filesystem. Use that to test session-server errors, timeouts, and key-expiry handling without real network calls.
15. **Keep secrets linear and short-lived.** Store shared secrets and access tokens in linear/secret-capable values if Blood's API allows it. Prefer `std.sys.Random` for keys and salts, not the seeded test RNG [30].
16. **Re-check 26.4.1 before implementation.** Verify the derivation and packet layouts against the 26.4.1 server JAR and at least one real 26.4.1 client. Record any difference from [13], [14], and [15] in the protocol notes.

## Notes on source confidence

- **High confidence:** Minecraft Wiki pages for 26.3 and earlier; server.properties; Mojang API endpoints; release-note statements for 26.4 and 26.4.1.
- **Medium-high confidence, community-verified:** 26.4 packet IDs, X25519/HKDF constants, base32hex digest, option flags, and activation order. These come from implementations that state they tested against the vanilla 26.4 JAR [13], [14], [15], [32]. They were not independently verified in this research.
- **Unverified:** Drasl 26.4.1 compatibility; Drasl secure-profile flow with a 26.4.1 client; 26.4.1-specific behavior beyond packet inheritance.
