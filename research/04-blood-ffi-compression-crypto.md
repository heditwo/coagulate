# Blood FFI, Compression, and Cryptography for Coagulate

*Research note. Blood state checked: release v0.0.24 (2026-12-26), `dev` branch. Blood labels itself early pre-alpha, and all of `std.crypto` and `pkg/tls` are unaudited. APIs will change.*

## Summary

- **Yes, Blood can call C libraries.** "Zero unsafe" means safe Blood code has no unsafe blocks; it does not mean no FFI. A package declares C symbols in its manifest (`ffi: Ffi { symbols: [...], common: Link { libs: [...] } }`) and calls them through a typed `extern service`. Raw pointer operations need the `std.Unsafe` capability, which only `std`, the compiler, and **local packages that declare `ffi`** may hold. Native code you link is explicitly trusted and outside Blood's memory-safety guarantee. External FFI dependencies need `allow_ffi: true` (or a root `Grant`), and that is not a sandbox.
- **Three of the five needs are already met in pure Blood:** `std.compress.deflate` (zlib/DEFLATE, RFC 1950/1951), `std.crypto.sha1` (SHA-1), and `std.json` (JSON).
- **Two are not exposed:**
  - **AES-128-CFB8.** `std.crypto.aes` is a package-internal constant-time AES-128/256 core; it is only exposed through AES-GCM (`aes_gcm_seal` / `aes_gcm_open`). No CFB8, no public single-block AES API.
  - **RSA-1024 with PKCS#1 v1.5.** `pkg/tls` has RSA **verification** (PKCS#1 v1.5 for certificates only) and **PSS signing**, both requiring at least 2048-bit keys. It has no RSA private-key decryption, no PKCS#1 v1.5 signing, no RSA-1024, and no key generation in its public API.
- **Recommendation:** use pure-Blood `std` for DEFLATE/zlib, SHA-1, and JSON. For AES-128-CFB8 and RSA PKCS#1 v1.5, either bind one audited native crypto library (OpenSSL, BoringSSL, or mbedTLS) through a narrow `ffi` package, or port/implement small pure-Blood versions. Binding one library (for example OpenSSL) covers both gaps, including hardware AES acceleration; the pure-Blood path avoids a native dependency but needs careful constant-time work and a throughput check.

## Key findings

### 1. FFI in Blood: opt-in, typed, and outside the safety guarantee

| Piece | What it provides |
| --- | --- |
| `ffi: Ffi { symbols: [...] }` in `package.blood` | Allowlists the C symbols a package may call; entries are exact or end in `*`. Required by `extern service`, `@export`/`@c_fn`, and `std.os.Libc`. |
| `Ffi.{common,macos,linux,windows}: Link { ... }` | Link settings: `libs`, `lib_dirs`, `c_sources`, `include_dirs`, `c_flags`, `frameworks`, `ld_flags`. Use `libs` to link system libraries, or `c_sources` to compile vendored C. |
| `extern service Name { fn op(...) -> R = "c_symbol"; }` | Typed Blood declaration of C functions. `shareable` marks it safe to call concurrently. Declared functions can be `priv` inside the service. |
| `std.ffi` | `CStr` (NUL-terminated strings, `c"..."`), `Ptr<T>` / `MutPtr<T>` (typed C pointers), `CFn<F>` (C function pointers), `CSize`, `CLong`, `CULong`, and the opaque-handle pattern (`@repr(transparent) struct H { priv raw: u64 }`; `NULL` traps, so use `Option<H>`). |
| `std.Unsafe` | Capability needed for raw pointer `read`/`write`/`from_raw`/`add`/`byte_add`. Only `std`, the compiler, and local packages declaring `ffi` may hold it. Ordinary slice-based C calls do not need it. |
| `allow_ffi: true` / `Grant { via, allow_ffi: true }` | Consumer opt-in for a **downloaded/external** package that uses FFI. Per SECURITY.md it runs native code with all program privileges and is not a sandbox. |

Other facts that matter for Coagulate:

- ABI mapping is documented: `[T]` / `mut [T]` become `(ptr, size_t)`; `@ptr [T]` / `@ptr mut [T]` become `const T *` / `T *`; flat `@repr(C)` structs cross as pointers unless `move`; `fails { std.os.Errno }` maps negative C results to errno.
- **Buffers are freed after their last use even if C still holds their address.** Use `defer keep(v)` when C keeps a pointer to Blood memory. This matters for any C API that retains buffers.
- Build requirements: Clang 16+, Linux glibc 2.27+, or macOS 15+ on Apple Silicon; Windows support is experimental. Linking libraries uses standard linker paths or `lib_dirs` (with the stated restrictions on allowed `ld_flags`).
- On WebAssembly, `extern service` imports are allowed (with `--allow-undefined` in the package's wasm link flags), but the imports must be provided by the JS host. There are no automatic system C libraries on wasm32. Native server targets are the straightforward FFI case.
- The `std.crypto` README explicitly names FFI as the route to audited cryptography: "To use an audited library such as AWS-LC or libsodium, bind it in your own package with an `extern service` and an `ffi` block." Its examples are `pkg/bls` (`libblst`) and `pkg/secp256k1` (`libsecp256k1`).

Sketch of what a Coagulate crypto binding package would look like (pattern copied from `pkg/bls`; not compiled here):

```blood
Package {
    name: "coagulate.nativecrypto"
    caps: []
    ffi: Ffi {
        symbols: [
            "EVP_CIPHER_CTX_new",
            "EVP_aes_128_cfb8",
            "EVP_EncryptInit_ex",
            "EVP_EncryptUpdate",
            "RSA_private_decrypt",
            "RSA_sign",
        ]
        common: Link { libs: ["crypto"] }
    }
}

pub shareable extern service NativeCrypto {
    priv fn rsa_private_decrypt(flen: i32, @ptr from: [u8], @ptr mut to: [u8], rsa: RsaHandle, padding: i32) -> i32 = "RSA_private_decrypt";
}
```

OpenSSL 3 is Apache-2.0; BoringSSL and mbedTLS are also permissively licensed; Blood itself is MIT. Check each library's redistribution terms against Coagulate's distribution model.

```mermaid
flowchart TD
    N[Coagulate primitive need] --> Q{Public pure-Blood API in std or pkg?}
    Q -- zlib / DEFLATE --> D["std.compress.deflate<br/>deflate_zlib_level / inflate_zlib"]
    Q -- SHA-1 --> S["std.crypto.sha1<br/>+ Minecraft hexdigest wrapper"]
    Q -- JSON --> J["std.json<br/>decode / encode / derive"]
    Q -- AES-128-CFB8 --> A{Choose}
    Q -- RSA-1024 PKCS#1 v1.5 --> R{Choose}
    A -- native / throughput --> AF["FFI: OpenSSL or BoringSSL<br/>EVP_aes_128_cfb8"]
    A -- pure Blood --> AP["Port or write AES-128 + CFB8<br/>FIPS 197 / SP 800-38A"]
    R -- short term --> RF["FFI: OpenSSL / BoringSSL / mbedTLS<br/>keygen, decrypt, sign"]
    R -- pure Blood, harder --> RP["Port and adapt pkg/tls<br/>constant-time RSA to 1024-bit PKCS#1 v1.5"]
```

### 2. Coverage at a glance (Blood v0.0.24)

| Need | What Blood has | Public entry points | Gap | Suggested path |
| --- | --- | --- | --- | --- |
| zlib / DEFLATE | `std.compress.deflate`, pure Blood, RFC 1950/1951; encoder and decoder | `deflate_zlib_level`, `deflate_zlib`, `deflate_zlib_into`, `inflate_zlib`, `inflate_zlib_into`, `Options` | None for Minecraft. No preset dictionary (Minecraft does not use one). | Use `std`; cap `max_out` at 2^23. |
| RSA-1024, PKCS#1 v1.5 decrypt + sign | `pkg/tls/rsa.blood` (verify, >=2048), `pkg/tls/rsa_sign.blood` (PSS sign, >=2048). Internal constant-time Montgomery code is not public. | `rsa_key_ok`, `rsa_modpow`, `rsa_pkcs1_verify`, `rsa_pss_verify`; `rsa_pss_sign` | No 1024-bit support, no private-key decrypt, no PKCS#1 v1.5 sign, no DER public-key encoder for the packet, no keygen. | FFI to OpenSSL/BoringSSL/mbedTLS; or port `pkg/tls` RSA internals. |
| AES-128-CFB8 | `std.crypto.aes` is package-internal core; only `std.crypto.AesGcmKey` and `aes_gcm_*` are public. No CFB8 anywhere in the repo. | none for raw AES or CFB8 | No public block encrypt, no CFB8 mode. | FFI `EVP_aes_128_cfb8` / mbedTLS CFB8; or write/port AES-128 + CFB8 in Blood. |
| SHA-1 | `std.crypto.sha1`, pure Blood with optional hardware-SHA intrinsic path. | `sha1`, `sha1_into`, `Sha1.new/update/finish` | Only the non-standard Minecraft hex encoding wrapper is missing. | Use `std` + small hexdigest adapter. |
| JSON | `std.json`, pure Blood parser/emitter/derive. | `std.json.decode<T>`, `decode_bytes<T>`, `encode<T>`, `@derive(std.Json)` | Verify dialect and size/depth limits against Minecraft data. | Use `std`; run JSONTestSuite. |

### 3. zlib / DEFLATE (Minecraft packet compression and region files)

**What Blood provides.** `std.compress.deflate` is a pure-Blood RFC 1950/1951 implementation. It has a decoder shared by raw DEFLATE, zlib, gzip, and PNG paths, and an LZ77 hash-chain encoder with fixed, dynamic, or stored blocks. The encoder accepts levels 0–9 (above 9 clamps to 9; default 6), and `deflate_zlib_*` adds the RFC 1950 header/trailer with big-endian Adler-32. The decoder takes `Options { max_out, max_blocks, size_hint }`; `max_out` is a hard bound, and errors include `Malformed`, `Truncated`, `OutputTooLarge`, `ChecksumMismatch`, `BlockLimit`, and `UnsupportedDictionary`. No FFI or C code is involved.

**Minecraft specifics (Java protocol, compression enabled via Set Compression during login):**

- Packet layout before encryption: `Packet Length (VarInt)` then `Data Length (VarInt)` then payload. The payload is `Packet ID (VarInt) + data`. Without compression, `Data Length = 0` and the payload follows directly.
- With compression enabled: if the uncompressed payload length is at least the threshold (vanilla default 256, configurable with `network-compression-threshold`), `Data Length` is the true uncompressed payload length and the payload is an independent **zlib (RFC 1950) stream**, not raw DEFLATE or gzip. Below the threshold, `Data Length = 0` and the payload is uncompressed.
- Each packet is compressed independently; do not reuse a deflate stream across packets.
- Protocol bounds: the uncompressed payload size must not exceed 2^23 bytes (8,388,608). Reject a declared `Data Length` over that bound *before* inflating, and check that the inflated length equals the declared length. `node-minecraft-protocol` also treats this as a decompression-bomb defense.

**How to use it:** call `std.compress.deflate.deflate_zlib_level(payload, 6)` (or `deflate_zlib`) when `payload.len() >= threshold`; call `inflate_zlib(compressed, Options { max_out: 8_388_608, ... })` when `Data Length > 0`, then verify the output length. Consider reusing `deflate_zlib_level_with_scratch_into` / `inflate_zlib_into` with per-connection scratch buffers to avoid repeated allocation on hot packet paths.

**References and test vectors:**

- RFC 1950 (zlib format) and RFC 1951 (DEFLATE). The zlib project (`madler/zlib`) is the canonical implementation; `contrib/puff/puff.c` is a compact reference inflater; miniz and libdeflate are portable alternatives. All are C references if a speed comparison is needed.
- Blood's own `std/compress/deflate_tests.blood`.
- Non-normative cross-checks generated with stock zlib (default level): `compress("hello") = 78 9c cb 48 cd c9 c9 07 00 06 2c 02 15`; `compress("abc") = 78 9c 4b 4c 4a 06 00 02 4d 01 27`; `compress("A"*20) = 78 9c 73 74 c4 04 00 35 66 05 15`. Any encoder output is valid if a zlib decoder restores the exact input; do not assert byte-for-byte equality against zlib unless the encoder is meant to match.

### 4. RSA-1024, PKCS#1 v1.5 (encryption key exchange and sessionserver auth)

**What the Minecraft Java protocol needs:**

1. **Key generation on server start:** a 1024-bit RSA keypair (vanilla uses exponent 65537). The public key is sent in Encryption Request as ASN.1 DER **SubjectPublicKeyInfo** (an `AlgorithmIdentifier` for `rsaEncryption` plus a BIT STRING containing the `RSAPublicKey` SEQUENCE of modulus and exponent), along with a server ID (empty string since 1.7) and a 4-byte verify token.
2. **RSAES-PKCS1-v1_5 private-key decryption** of the two 128-byte fields in Encryption Response: the client encrypts the 16-byte shared secret and the verify token separately with the server's public key using PKCS#1 v1.5 padding (type 2). The server decrypts both with its private key, checks the verify token equals the one it sent, and checks the shared secret is 16 bytes. Java calls this `RSA/ECB/PKCS1Padding`.
3. **RSASSA-PKCS1-v1_5 with SHA-1** is not strictly required for the login exchange, but the protocol's server hash uses SHA-1 (see the next section). Modern versions add a client profile-key signature: in 1.19+ the client may send a salt and `messageSignature = SHA256withRSAEncryption(verifyToken || salt)` using a 2048-bit profile key (see `node-minecraft-protocol/src/client/encrypt.js`). Confirm the target version range with the protocol work; verification of that signature is public-key PKCS#1 v1.5 with SHA-256.
4. **Key encoding:** the DER public key sent in Encryption Request is also hashed as raw bytes for the server hash; the exact bytes sent must be the bytes hashed.

**What Blood provides (and does not):**

- `pkg/tls/rsa.blood` is public-key verification: `rsa_key_ok` accepts moduli from 2048 to 8192 bits; `rsa_pkcs1_verify` is for certificates only; `rsa_pss_verify` handles PSS. Its constant-time Montgomery arithmetic and the `rsa_modpow` implementation are either private or explicitly variable-time on public bases.
- `pkg/tls/rsa_sign.blood` exposes only `rsa_pss_sign` / `rsa_pss_sign_message` through `ServerKey`, requires private keys of at least 256 bytes (2048 bits, max 512 bytes), and does not implement PKCS#1 v1.5 signing or raw private-key decryption.
- No RSA key generation was found in `std` or `pkg/tls`; `pkg/tls` loads PEM keys.
- `std.bigint` could prototype RSA, but big-integer exponentiation there is not constant-time and should not handle a private key on a network-facing server.

**Options:**

1. **FFI (recommended short term):**
   - OpenSSL 3 `libcrypto` (Apache-2.0): generate or load the private key with EVP/`RSA_generate_key_ex`; decrypt with `RSA_private_decrypt(..., RSA_PKCS1_PADDING)` or the EVP API; sign with `RSA_sign(NID_sha1, ...)` / `EVP_PKEY_sign`; produce DER SubjectPublicKeyInfo with `i2d_PUBKEY` (not `i2d_RSAPublicKey`, which omits the SPKI wrapper). Set the raw DER bytes from that encoder as the public key.
   - BoringSSL or mbedTLS are alternatives with equivalent primitives (`mbedtls_rsa_pkcs1_decrypt`, `mbedtls_rsa_pkcs1_sign`, `mbedtls_rsa_gen_key`; mbedTLS also has `mbedtls_aes_crypt_cfb8`, so one library could cover both gaps).
   - BearSSL has compact, constant-time RSA code (`br_rsa_pkcs1_decrypt`, `br_rsa_pkcs1_sign`) and is easy to vendor via `c_sources`, but it does not implement AES-CFB8; use it only if RSA alone is bound in C.
   - Use opaque handle types for `RSA*`/`EVP_PKEY*`/`EVP_CIPHER_CTX*`; keep C symbols allowlisted and few. Check thread-safety for concurrent logins (OpenSSL keeps per-thread error state; avoid shared mutable contexts).
2. **Pure-Blood port (longer term):** adapt the constant-time Montgomery/CRT machinery in `pkg/tls/rsa_sign.blood` (about 46 KB) and `pkg/tls/rsa.blood` (about 18 KB) to 1024-bit keys and PKCS#1 v1.5 decrypt/sign, or write a smaller Montgomery implementation with blinding. This is the most security-sensitive code in the project; plan for independent review and Wycheproof/NIST-vector testing. Both files are MIT-licensed, so copying with attribution is possible, but upstream APIs are pre-1.0 and moving.
3. **Hybrid:** put RSA behind an internal Blood service interface so the FFI backend can later be replaced by a pure-Blood backend without touching protocol code.

**References and test vectors:**

- RFC 8017: RSAES-PKCS1-v1_5 (§7.2), RSASSA-PKCS1-v1_5 (§8.2), EMSA-PKCS1-v1_5 (§9.2). DigestInfo prefixes: SHA-1 `3021300906052b0e03021a05000414` + 20-byte hash; SHA-256 `3031300d060960864801650304020105000420` + 32-byte hash.
- NIST CAVP RSA2VS `SigGen15` / `SigVer15` vectors include 1024-bit moduli with SHA-1.
- Wycheproof: `rsa_pkcs1_1024_sig_gen_test.json` (PKCS#1 v1.5 signing with 1024-bit keys; check the per-group hash and weak-parameter flags) and `rsa_pkcs1_2048_test.json` (PKCS#1 v1.5 decryption; 2048 bits and up, still exercises the same padding/decrypt code).
- `pyca/cryptography` vector file `pkcs1v15sign-vectors.txt` has 1024-bit keys with SHA-1 signatures over 20 messages per key (explicitly derived for PKCS#1 v1.5 signing).
- Reference implementations to port or consult: OpenSSL `crypto/rsa/rsa_ossl.c`; BearSSL `src/rsa`; mbedTLS `library/rsa.c`; Go `crypto/rsa` (PKCS1v15 decrypt/sign); RustCrypto `rsa`; PyCryptodome `Crypto.Cipher.PKCS1_v1_5`.

**Security notes:** a PKCS#1 v1.5 decryption failure must not become a Bleichenbacher padding oracle. Use a constant-time implementation that validates padding uniformly and return the same observable failure (message, timing, connection behavior) whether padding is malformed, the token mismatches, or the shared-secret length is wrong. Do not use variable-time `rsa_modpow` on private-key input. Keep the 1024-bit server key exclusively for this protocol exchange; it is below modern key-size guidance but is what vanilla clients expect.

### 5. AES-128-CFB8 (all post-encryption traffic)

**What Minecraft does:** after the server decrypts the shared secret, both sides enable AES-128-CFB8 with **key = shared secret and IV = shared secret**. Each side keeps two independent cipher instances (one encrypt, one decrypt), initialized once; the cipher state runs continuously across packets, including every length VarInt, packet ID, and compressed payload byte. CFB8 means CFB with an 8-bit segment (one byte at a time):

- Encrypt byte `P[i]`: `O = E_K(register)`; `C[i] = P[i] XOR O[0]`; shift `register` left by one byte and append `C[i]`.
- Decrypt byte `C[i]`: `O = E_K(register)`; `P[i] = C[i] XOR O[0]`; shift `register` left by one byte and append `C[i]` (ciphertext feedback). For both directions, the feedback byte is the ciphertext byte.

**What Blood provides:** `std.crypto.aes.blood` says it is the package-internal constant-time bit-plane AES-128/256 core backing `aes_gcm.blood`; only constants are `pub`. The public AES API is AES-GCM (`AesGcmKey.new`, `seal`/`open`, `aes_gcm_seal`/`aes_gcm_open`), and `std.crypto` has no CFB code. `pkg/tls` is TLS 1.3 only and does not supply CFB8 or a public block cipher.

**Options:**

1. **FFI to OpenSSL or BoringSSL:** use `EVP_aes_128_cfb8` with `EVP_CIPHER_CTX` per direction per connection (key and IV set to the 16-byte shared secret), or the lower-level `AES_set_encrypt_key` + `AES_cfb8_encrypt` / `AES_cfb8_decrypt`. This gets hardware AES (AES-NI / ARMv8 AES) and avoids writing crypto. mbedTLS's `mbedtls_aes_crypt_cfb8` also works and can share the same native library with RSA.
2. **Pure Blood:** write an AES-128 block encryptor (FIPS 197) with a constant-time S-box implementation (for example the Boyar-Peralta depth-16 circuit used by `std.crypto.aes`) and a roughly 20-line CFB8 wrapper. `std.crypto.aes` is bit-sliced across eight lanes for GCM throughput, so it is not a drop-in single-block API and copying it gives a bitsliced core that does one block per call only after filling all lanes; a small single-block constant-time AES is probably better for CFB8 unless you can use hardware intrinsics. Blood's internal hardware AES intrinsic (`try_crypto_aes_ctr_xor`) is private to `std.crypto`; check whether Blood exposes a public target intrinsic or `std.simd` path for AES before planning a fast pure-Blood CFB8.
3. **Performance note:** CFB8 needs one AES block computation per transmitted byte. Java/OpenSSL handles this with AES-NI; a table-based or bitsliced pure-Blood implementation may be a bottleneck on the packet hot path. Benchmark before selecting the pure-Blood route.

**Test vectors:**

- Standard AES-128 block vector (FIPS 197 Appendix C.1): key `000102030405060708090a0b0c0d0e0f`, plaintext `00112233445566778899aabbccddeeff`, ciphertext `69c4e0d86a7b0430d8cdb78070b4c55a`.
- CFB8 vector (OpenSSL `evpciph_aes_common.txt`, "AES-128-CFB8"; also the NIST SP 800-38A key/IV/plaintext with s=8): key `2b7e151628aed2a6abf7158809cf4f3c`, IV `000102030405060708090a0b0c0d0e0f`, plaintext `6bc1bee22e409f96e93d7e117393172a`, ciphertext `3b79424c9c0dd436bace9e0ed4586a4f`. This output was confirmed locally with OpenSSL 3.6.5 (`openssl enc -aes-128-cfb8`).
- NIST CAVP AES known-answer tests (`KAT_AES`, CFB8 files) and additional SP 800-38A CFB examples converted to s=8.
- Streaming tests: encrypting in chunks must equal encrypting the concatenation; state must persist across packets.
- Reference implementations: OpenSSL `crypto/modes/cfb128.c` and EVP; `node-minecraft-protocol/src/transforms/encryption.js` (uses `aes-128-cfb8` or `aes-js` with segment size 1); RustCrypto `cfb8` crate; `aes-js` `ModeOfOperation.cfb` with `segmentSize = 1`.

```mermaid
sequenceDiagram
    participant C as Minecraft client
    participant S as Coagulate server
    C->>S: Encryption Request: serverId, DER SPKI public key, verifyToken
    C->>S: Encryption Response: RSAES-PKCS1-v1_5(sharedSecret), RSAES-PKCS1-v1_5(verifyToken)
    S->>S: RSA private decrypt (constant time) + check verifyToken
    Note over C,S: AES-128-CFB8, key = IV = sharedSecret, continuous stream
    S-->>C: Login Success (encrypted)
    loop Each packet
        C->>S: [encrypted] length || Data Length || zlib(packetId + data)
        S->>S: CFB8 decrypt -> frame -> zlib inflate (max 2^23)
    end
    S->>S: serverHash = SHA1(serverId || sharedSecret || publicKeyDER), Minecraft hexdigest
```

### 6. SHA-1 and the Minecraft hex digest

**What Blood provides:** `std.crypto.sha1` is public and pure Blood: `sha1(data: [u8]) -> [u8; 20]`, `sha1_into(data, mut out)`, and streaming `Sha1` with `update`, `finish`, `finish_into`, and `wipe`. It uses SHA-NI on x86-64 or ARMv8 SHA1 instructions through a compiler intrinsic when available, with a pure-Blood fallback, and its tests include FIPS 180-4 and RFC 6455 vectors.

**Minecraft server hash:**

```text
hash = SHA1(ASCII(serverId) || sharedSecret[16] || publicKeyDER)
```

For Java 1.7+ `serverId` is the empty string. Then encode the 20-byte digest using Minecraft's non-standard hex encoding: treat the digest as a big-endian two's-complement integer, print it in base 16 in lowercase with no leading zeros, and prepend `-` if the high bit of the first byte is set (equivalent to Java `new BigInteger(digest).toString(16)`). Standard hex differs only for digests with the high bit set, where it prints the unsigned magnitude instead of the negative two's-complement value.

Verified examples (Minecraft wiki; rechecked with Python's `hashlib` + two's-complement conversion):

| Input | SHA-1 bytes (hex) | Minecraft hexdigest |
| --- | --- | --- |
| `Notch` | `4ed1f46bbe04bc756bcb17c0c7ce3e4632f06a48` | `4ed1f46bbe04bc756bcb17c0c7ce3e4632f06a48` |
| `jeb_` | `8362a4ffbb3ecfef65a284a04a3ce83fd4b1d73f` | `-7c9d5b0044c130109a5d7b5fb5c317c02b4e28c1` |
| `simon` | `088e16a1019277b15d58faf0541e11910eb756f6` | `88e16a1019277b15d58faf0541e11910eb756f6` |

The server then calls `GET https://sessionserver.mojang.com/session/minecraft/hasJoined?username=<name>&serverId=<hash>` (and optionally `&ip=<ip>`). This is separate from rendering the hash; the raw bytes of the shared secret and DER public key are hashed, not their hex or base64 forms.

**Test vectors and references:** FIPS 180-4 test messages (`""` → `da39a3ee5e6b4b0d3255bfef95601890afd80709`; `"abc"` → `a9993e364706816aba3e25717850c26c9cd0d89d`; the 56-byte `abcdbcde...` message → `84983e441c3bd26ebaae4aa1f95129e5e54670f1`), RFC 3174, NIST CAVP SHA vectors, and Blood's `std/crypto/sha1_tests.blood`. The Minecraft wiki (or its archived wiki.vg copy) lists sample implementations for the hexdigest, and the hex above provides Java-compatible fixtures.

### 7. JSON

**What Blood provides:** `std.json` is pure Blood and includes `decode<T: std.Json>`, `decode_bytes<T>`, `encode<T>`, and `@derive(std.Json)`; submodules include parsing, emitting, DOM/value handling, schema, and patch support. It is the natural choice for server status JSON, login/disconnect JSON, configuration files, and resource-pack/advancement/recipe JSON. In 1.20.5+ many network-facing data components are NBT rather than JSON, so the protocol work should define exactly which packets need JSON; this note only covers availability.

**Test vectors and references:** RFC 8259 and ECMA-404 for the grammar; the `nst/JSONTestSuite` corpus (required-valid, required-invalid, implementation-defined cases) for parser behavior; Blood's `std/json_tests.blood` and related files. Decide and test policy for: duplicate object keys, maximum nesting depth, maximum input size, unpaired UTF-16 surrogates and `\u` escapes, integer/double precision and range, and any Minecraft/Gson leniencies (for example unquoted strings or comments) that might appear in user-supplied files. On the wire, reject malformed JSON early and cap JSON size with the same packet-length limits as any other packet.

### 8. Consolidated reference-implementation and test-vector map

| Algorithm | Standards | Reference implementations to port/consult | Test vectors |
| --- | --- | --- | --- |
| DEFLATE / zlib | RFC 1950, RFC 1951 | zlib (`madler/zlib`), `puff.c`, miniz, libdeflate; Blood `std.compress.deflate` | RFC 1950/1951 examples, zlib test suite, Blood `deflate_tests.blood`; non-normative zlib cross-checks above |
| RSA PKCS#1 v1.5 | RFC 8017, FIPS 186-4 | OpenSSL `rsa_ossl.c`, BearSSL `src/rsa`, mbedTLS `rsa.c`, Go `crypto/rsa`, RustCrypto `rsa`, PyCryptodome `PKCS1_v1_5` | NIST CAVP RSA2VS SigGen15/SigVer15 (1024/SHA-1), Wycheproof `rsa_pkcs1_1024_sig_gen_test.json` and `rsa_pkcs1_2048_test.json`, `pyca` `pkcs1v15sign-vectors.txt` |
| AES-128-CFB8 | FIPS 197 (AES-128), NIST SP 800-38A §6.3 (CFB) | OpenSSL `cfb128.c` / EVP, BoringSSL, mbedTLS `aes.c`, RustCrypto `cfb8`, `aes-js`, `node-minecraft-protocol`; Blood `std.crypto.aes` (private) | FIPS 197 AES-128 block vector; OpenSSL CFB8 vector above; NIST CAVP `KAT_AES` CFB8 files; streaming/chunking tests |
| SHA-1 | FIPS 180-4, RFC 3174 | RFC 3174 C code, Go `crypto/sha1`, RustCrypto `sha1`, OpenSSL; Blood `std.crypto.sha1` | FIPS 180-4 / RFC 3174 vectors, NIST CAVP SHA, Blood `sha1_tests.blood`, Minecraft hexdigest fixtures |
| JSON | RFC 8259, ECMA-404 | Blood `std.json`; JSONTestSuite | JSONTestSuite, Blood `std/json_tests.blood` |

## Resources

### Blood primary sources

- https://github.com/anomalyco/blood — Blood compiler, standard library, first-party packages, and guides (MIT; currently v0.0.24).
- https://github.com/anomalyco/blood/blob/dev/docs/guide/ffi.md — Official FFI/C ABI guide: `extern service`, `ffi: Ffi` symbols/Links, `std.ffi` types, exports, wasm imports.
- https://github.com/anomalyco/blood/blob/dev/docs/guide/packages.md — `package.blood` manifest, `allow_ffi`/`grants`, Git-based packages, no central registry.
- https://github.com/anomalyco/blood/blob/dev/.github/SECURITY.md — What Blood's "zero unsafe" covers; `std.Unsafe` restriction; native code is trusted; cryptography unaudited.
- https://github.com/anomalyco/blood/blob/dev/std/crypto/README.md — `std.crypto` status, legacy warning for MD5/SHA-1, and recommendation to bind audited native libraries with `extern service` + `ffi`.
- https://github.com/anomalyco/blood/blob/dev/std/ffi — `std.ffi` modules: `CStr`, `Ptr`/`MutPtr`, `CFn`, C scalar types, sink/context helpers.
- https://github.com/anomalyco/blood/blob/dev/pkg/bls/package.blood — Working manifest example with `ffi: Ffi { symbols: [...] common: Link { libs: [...] } }`.
- https://github.com/anomalyco/blood/blob/dev/pkg/bls/sys.blood — Working `@repr(C)` + `extern service` binding pattern for a native library.
- https://github.com/anomalyco/blood/blob/dev/std/compress/deflate.blood — Pure-Blood RFC 1950/1951 raw DEFLATE, zlib, and gzip implementation; encoder/decoder APIs and bounds.
- https://github.com/anomalyco/blood/blob/dev/std/compress/deflate_tests.blood — High-level deflate/zlib tests.
- https://github.com/anomalyco/blood/blob/dev/std/crypto/sha1.blood — Pure-Blood SHA-1 implementation with streaming API.
- https://github.com/anomalyco/blood/blob/dev/std/crypto/sha1_tests.blood — FIPS 180-4, boundary-length, and RFC 6455 SHA-1 tests.
- https://github.com/anomalyco/blood/blob/dev/std/crypto/aes.blood — Package-internal constant-time bit-plane AES-128/256 core (no public block API).
- https://github.com/anomalyco/blood/blob/dev/std/crypto/aes_gcm.blood — Public AES-GCM API and the hardware AES/CLMUL intrinsic use.
- https://github.com/anomalyco/blood/blob/dev/pkg/tls/rsa.blood — RSA verification helpers (>=2048 bits), `rsa_modpow`, PKCS#1 v1.5 verify for certificates, PSS verify.
- https://github.com/anomalyco/blood/blob/dev/pkg/tls/rsa_sign.blood — RSA-PSS signing, constant-time CRT/Montgomery internals, >=2048-bit private keys.
- https://github.com/anomalyco/blood/blob/dev/pkg/tls/README.md — TLS package limits; PKCS#1 v1.5 is certificate-only; no public-key decrypt or PKCS#1 signing API.
- https://github.com/anomalyco/blood/blob/dev/pkg/tls/rsa_tests.blood — Wycheproof and Python-`pow` RSA tests.
- https://github.com/anomalyco/blood/blob/dev/std/json.blood — Pure-Blood JSON entry points (`decode`, `encode`, `@derive(std.Json)`).
- https://github.com/anomalyco/blood/blob/dev/std/json — JSON parser, emitter, DOM, schema, and writer modules.
- https://github.com/anomalyco/blood/releases/tag/v0.0.24 — Latest release used for this research (2026-12-26).

### Minecraft protocol and reference implementations

- https://minecraft.wiki/w/Java_Edition_protocol/Encryption — Protocol encryption: 1024-bit RSA key, DER SPKI key, PKCS#1 v1.5 padding, AES/CFB8, Minecraft hexdigest examples, sessionserver flow.
- https://web.archive.org/web/20241129111525/https://wiki.vg/Protocol_Encryption — Archived wiki.vg copy of the same page (useful if the live wiki blocks automated fetches).
- https://github.com/PrismarineJS/node-minecraft-protocol/blob/master/src/transforms/encryption.js — Reference AES-128-CFB8 transform (OpenSSL cipher or `aes-js` segment size 1).
- https://github.com/PrismarineJS/node-minecraft-protocol/blob/master/src/transforms/compression.js — Reference zlib packet compression/decompression with 2^23 uncompressed bound.
- https://github.com/PrismarineJS/node-minecraft-protocol/blob/master/src/client/encrypt.js — Reference client RSA_PKCS1_PADDING encryption and 1.19+ `sha256WithRSAEncryption` signature flow.
- https://github.com/PrismarineJS/node-minecraft-protocol/blob/master/test/compressionTest.js — Reference tests for compression framing, threshold behavior, and decompression bombs.

### Standards, test vectors, and reference code

- https://www.rfc-editor.org/rfc/rfc1950 — RFC 1950: zlib compressed-data format (CMF/FLG header, Adler-32 trailer).
- https://www.rfc-editor.org/rfc/rfc1951 — RFC 1951: raw DEFLATE format.
- https://github.com/madler/zlib — Canonical zlib C implementation and test suite.
- https://github.com/madler/zlib/blob/develop/contrib/puff/puff.c — Minimal reference DEFLATE inflater by Mark Adler.
- https://github.com/richgel999/miniz — Single-file MIT-licensed zlib-compatible/deflate implementation.
- https://github.com/ebiggers/libdeflate — Fast alternative DEFLATE/zlib implementation for performance comparison.
- https://www.rfc-editor.org/rfc/rfc8017 — RFC 8017: PKCS#1 v2.2 (RSAES-PKCS1-v1_5, RSASSA-PKCS1-v1_5, EMSA-PKCS1-v1_5).
- https://csrc.nist.gov/projects/cryptographic-algorithm-validation-program/digital-signatures — NIST CAVP RSA signature-generation/verification vectors (RSA2VS, including 1024-bit SHA-1).
- https://github.com/C2SP/wycheproof — Wycheproof test vectors (RSA PKCS#1 signing/decryption, PSS, etc.).
- https://github.com/C2SP/wycheproof/blob/main/testvectors_v1/rsa_pkcs1_1024_sig_gen_test.json — Wycheproof 1024-bit RSA PKCS#1 v1.5 signature-generation vectors.
- https://github.com/C2SP/wycheproof/blob/main/testvectors_v1/rsa_pkcs1_2048_test.json — Wycheproof RSAES-PKCS1-v1_5 decryption vectors (2048-bit).
- https://github.com/pyca/cryptography/blob/main/vectors/cryptography_vectors/asymmetric/RSA/pkcs1v15sign-vectors.txt — 1024-bit RSA PKCS#1 v1.5 SHA-1 signature vectors (20 messages per key).
- https://github.com/openssl/openssl/blob/master/crypto/rsa/rsa_ossl.c — OpenSSL RSA private-key implementation (padding, blinding, CRT).
- https://www.bearssl.org/ — BearSSL, compact constant-time cryptographic library (RSA, AES; no CFB8).
- https://www.bearssl.org/gitweb/?p=BearSSL;a=tree;f=src/rsa;hb=HEAD — BearSSL RSA source directory (`br_rsa_pkcs1_decrypt`, `br_rsa_pkcs1_sign`).
- https://github.com/Mbed-TLS/mbedtls — mbedTLS (RSA keygen/decrypt/sign and `mbedtls_aes_crypt_cfb8`).
- https://github.com/golang/go/tree/master/src/crypto/rsa — Go standard-library RSA implementation (PKCS#1 v1.5 decrypt/sign) to consult.
- https://github.com/RustCrypto/RSA — RustCrypto RSA crate (PKCS#1 v1.5, PSS, OAEP).
- https://github.com/Legrandin/pycryptodome — PyCryptodome, with a readable `Crypto.Cipher.PKCS1_v1_5` implementation.
- https://www.rfc-editor.org/rfc/rfc3174 — RFC 3174: SHA-1 specification with C reference code and test vectors.
- https://csrc.nist.gov/pubs/fips/180-4/upd1/final — FIPS 180-4: Secure Hash Standard (SHA-1 and SHA-2).
- https://csrc.nist.gov/projects/cryptographic-algorithm-validation-program/secure-hashing — NIST CAVP SHA test vectors.
- https://csrc.nist.gov/pubs/sp/800/38/a/final — NIST SP 800-38A: block cipher modes, including CFB (s=8 is the CFB8 case).
- https://csrc.nist.gov/projects/cryptographic-algorithm-validation-program/block-ciphers — NIST CAVP AES known-answer test vectors (including CFB8).
- https://github.com/openssl/openssl/blob/master/test/recipes/30-test_evp_data/evpciph_aes_common.txt — OpenSSL AES test data containing the AES-128-CFB8 vector used above.
- https://github.com/openssl/openssl/blob/master/crypto/modes/cfb128.c — OpenSSL CFB implementation (includes CFB8 paths).
- https://crates.io/crates/cfb8 — RustCrypto `cfb8` crate (CFB with 8-bit feedback).
- https://github.com/RustCrypto/block-modes — RustCrypto block cipher modes repository (cfb8/cfb-mode source).
- https://github.com/ricmoo/aes-js — Pure-JS AES library whose `ModeOfOperation.cfb` with segment size 1 implements CFB8.
- https://www.rfc-editor.org/rfc/rfc8259 — RFC 8259: JSON data interchange format.
- https://github.com/nst/JSONTestSuite — Comprehensive JSON parser conformance corpus.

## Open questions

1. **Local package FFI permissions.** The docs say a local package declaring `ffi` may hold `std.Unsafe`, and external FFI dependencies need `Dep { allow_ffi: true }` / `Grant`. Does Coagulate's own workspace package need any `allow_ffi` or `provide { std.Unsafe }` wiring for straightforward `extern service` calls (handles + slices, no raw pointer math)? Verify with a minimal build on the pinned Blood version.
2. **Deployment targets and build portability.** Is Coagulate Linux x86-64 only, or also macOS/Windows/arm64/WASM? System OpenSSL/zlib versus vendored C (`c_sources`) is a different tradeoff on each. Windows support is experimental in Blood. Confirm target matrix before choosing FFI.
3. **Minecraft version range.** Do we support only modern Java versions, or 1.7–1.12 too? The 1.19+ profile-key `SHA256withRSA` signature path and 1.20.5 offline-mode encryption change what RSA operations are needed. Does the targeted client version accept a 2048-bit server key, or must it be 1024 bits (vanilla generates 1024)?
4. **Upstream roadmap for `std.crypto`.** Will Blood expose a public AES block/CFB8 API or RSA PKCS#1 v1.5 sign/decrypt (or accept a package for it)? Blood says it is not taking outside pull requests, so a missing API means a Coagulate-local module or FFI. Track v0.0.x releases, since APIs are explicitly unstable.
5. **Native dependency choice and trust.** If FFI is used for crypto, which library (OpenSSL 3, BoringSSL, mbedTLS) and how is it provisioned (system package, vendored source, static link)? This becomes part of Coagulate's trusted computing base for every login. Thread-safety of concurrent RSA/AES operations on the chosen library also needs a decision.
6. **Constant-time and padding-oracle behavior.** How will Coagulate ensure PKCS#1 v1.5 decrypt failures (padding invalid, wrong token, wrong length) are indistinguishable to a network peer? This needs both a constant-time primitive and protocol-level failure handling; review against Bleichenbacher-style attacks is needed even with a C library.
7. **AES-CFB8 pure-Blood performance.** Can a pure-Blood single-block AES-128 + CFB8 sustain expected login/play packet throughput on the target CPU? Is there a public Blood path to AES-NI/ARMv8 AES intrinsics outside `std.crypto`, or would we have to request/maintain one? Benchmark before ruling out FFI.
8. **Vendoring `std.crypto`/`pkg/tls` code.** Copying their AES or constant-time RSA internals (MIT) into Coagulate creates a maintained fork. Is that acceptable, and who owns keeping it in sync with upstream? Is changing `RSA_PRIVATE_MIN_LEN` from 256 to 128 bytes in a copied RSA path sufficient for 1024-bit correctness and side-channel safety?
9. **JSON dialect details.** Does any Minecraft data Coagulate handles rely on Gson leniency (comments, unquoted keys, single quotes, duplicate keys, lenient NaN/Infinity, large integer precision)? What depth/size limits should the packet JSON parser enforce? Resolve with the protocol work and JSONTestSuite.
10. **Third-party ecosystem.** A web-search result listed `sanguinemc/blood-minecraft-protocol` ("Original Blood library for Minecraft: Java Edition ... encryption ... aes-cfb8"), but the GitHub API and web pages returned 404 on 2026-12-26, so it is unverified and currently unavailable. Blood's package guide says there is no central registry; packages are Git-addressed. If such a package appears, inspect how it handles AES-CFB8/RSA and whether it uses FFI instead of copying it blindly.

## Recommendations for Coagulate

1. **Use pure-Blood `std` for zlib, SHA-1, and JSON now.** No FFI is needed for three of the five needs. Call `std.compress.deflate.deflate_zlib_level(payload, 6)` for packets at or above the threshold and `inflate_zlib` with `max_out = 8_388_608` (and a sane `max_blocks`) for compressed packets; verify the inflated length equals the declared `Data Length`. Use `std.crypto.sha1` and `std.json`.
2. **Add a small Minecraft crypto adapter module** with (a) the two's-complement base-16 SHA-1 hexdigest and (b) the server-hash input builder (`serverId || sharedSecret || publicKeyDER`). Unit-test the hexdigest against `Notch`, `jeb_`, and `simon`, and the full hash against a captured/known login transcript. Keep it pure Blood and free of FFI.
3. **Put both crypto gaps behind one internal interface.** Define Blood-shaped types/functions for `rsa_decrypt_pkcs1v15`, `rsa_sign_sha1` (and SHA-256 if needed), `rsa_public_spki_der`, `rsa_generate_1024`, and an AES-128-CFB8 stream cipher state. This lets a native backend and a pure-Blood backend be swapped without touching packet/login code, and lets tests run deterministic vectors against either.
4. **For the first working server, bind native crypto through a narrow FFI package (recommended).** Use one library that covers both gaps (OpenSSL 3 `libcrypto` or mbedTLS; BoringSSL if its build is acceptable) and call only: key generation (once at startup), PKCS#1 v1.5 decrypt, PKCS#1 v1.5 sign with SHA-1 (and SHA-256 if the 1.19+ path is in scope), DER SPKI export, and AES-128-CFB8 init/encrypt/decrypt. Declare exact symbols in `ffi: Ffi { symbols: [...] }`, link with `common: Link { libs: [...] }` or compile vendored C with `c_sources`, and use opaque handle wrapper structs (`Option<H>`) for C pointers. Keep the binding layer small, review every call for NULL/error handling, and document that it is trusted native code outside Blood's safety guarantee.
5. **Validate the native backend against independent vectors before integrating.** At minimum: FIPS 197 AES block vector; the OpenSSL AES-128-CFB8 vector above; chunked-stream equivalence; NIST CAVP RSA2VS SigGen15/SigVer15 1024-bit SHA-1 cases; the `pyca` `pkcs1v15sign-vectors.txt` 1024-bit cases; Wycheproof `rsa_pkcs1_1024_sig_gen_test.json`; a Wycheproof or OpenSSL-generated PKCS#1 v1.5 decryption suite; and round-trip tests with a real vanilla client and/or `node-minecraft-protocol`.
6. **If the project insists on zero native dependencies for crypto, port AES first and RSA second.** AES-128 + CFB8 is small and self-contained (FIPS 197 + a CFB8 wrapper, around 13 KB if approached like `std.crypto.aes`). RSA-1024 PKCS#1 v1.5 is larger and security-critical; adapt the MIT-licensed constant-time Montgomery/CRT code from `pkg/tls/rsa_sign.blood` and `pkg/tls/rsa.blood`, reduce the minimum key size to 128 bytes for this protocol path, add PKCS#1 v1.5 encrypt/decrypt and signing, and review thoroughly. Treat this as a later optimization, not the first deliverable.
7. **Benchmark before committing to pure-Blood CFB8.** Measure packets-per-second and bytes-per-second through `AES-128-CFB8` encrypt+decrypt and through `std.compress.deflate` at level 6 (sizes 16 B to 2 MiB) against stock zlib/OpenSSL on the deployment hardware. CFB8 does one block operation per byte; if pure-Blood AES is too slow, keep FFI for AES even if RSA is later ported (or vice versa).
8. **Apply protocol-layer hardening regardless of crypto backend.** Reject declared uncompressed lengths over 2^23 before inflating; bound compressed size; use constant-time comparisons for the verify token and decrypted shared secret; do not distinguish PKCS#1 v1.5 padding failures from token mismatches in responses or timing; never log shared secrets, decrypted tokens, or RSA private-key material; wipe key buffers where Blood's `Secret`/`wipe` facilities allow.
9. **Pin the Blood toolchain and re-check FFI/APIs at each release.** The FFI manifest shape, `std.compress.deflate`/`std.json`/`std.crypto` APIs, and package rules are pre-1.0 and may change. Record the tested Blood version (currently v0.0.24) in the workspace, and add a small compile/test smoke check for the FFI package so a Blood update cannot silently break the native boundary.
10. **Revisit pure Blood and upstream exposure at 1.0.** Once Blood's crypto stabilizes, ask upstream (or maintain a local package) for public AES-128 block/CFB8 and RSA PKCS#1 v1.5 decrypt/sign APIs. If those land, delete the native backend and the associated trusted-code dependency; until then, keep the FFI boundary explicit and auditable.
