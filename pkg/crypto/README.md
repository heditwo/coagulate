# crypto

Cryptography for the Minecraft 26.4 login and for chat signatures. Pure Blood, no IO, `caps: []`. Layer L0: depends on `std` only.

## Contents

| File | Contents |
|---|---|
| `aes.blood` | AES-128 forward cipher (FIPS-197), no secret-dependent lookups or branches |
| `cfb8.blood` | `Cfb8`: AES-128-CFB8 stream cipher, state kept between calls |
| `x25519.blood` | `X25519KeyPair`, X.509 SubjectPublicKeyInfo encoding of X25519 keys |
| `hkdf.blood` | Wrappers for HKDF-SHA256, HMAC-SHA256, constant-time compare |
| `login.blood` | 26.4 login key schedule: `LoginKeys`, client signature, session server id, IVs from `java.util.Random` |
| `rsa.blood` | `RsaPublicKey`: X.509 RSA key parsing, RSASSA-PKCS1-v1_5 verification (SHA-1, SHA-256) |
| `errors.blood` | `Error` |
| `bench.blood` | Benchmarks for `blood bench` |

## Login (26.4)

1. Server and client exchange X25519 keys in the Key packets (44-byte SPKI each).
2. `LoginKeys.derive(shared, salt, name, protocol)` gives the two 16-byte session keys and the `authenticate` and `verify` keys (HKDF-SHA256, salt = connection salt + three fixed longs).
3. `check_signature` checks the client's 32-byte HMAC signature in constant time.
4. `server_hash` gives the 40-character base32hex id for the session server.
5. `server_ciphers(signature)` gives the outbound and inbound `Cfb8` ciphers. The IVs come from `java.util.Random` seeded with the Java hash code of the signature.

`login_tests.blood` checks every step against two known answers from the vanilla 26.4 client and server.

## Chat

`RsaPublicKey.verify(.Sha1, ...)` checks a profile key against the services server keys. `verify(.Sha256, ...)` checks a chat message signature. Only public data goes through RSA, so plain big-integer arithmetic is used.

## Decisions and known gaps

- No hardware AES: only `std` can use the compiler's AES intrinsic. CFB8 runs at about 16 MB/s.
- Key material is zeroed with `wipe()` (best effort; copies in registers or on the stack can remain).
- `X25519KeyPair` is not `Copy`, so a private key is never copied by accident.
- There is no RSA signing or decryption: the 26.4 login does not use RSA.
- `std.crypto` is unaudited (Blood pre-alpha).
