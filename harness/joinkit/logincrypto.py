"""Cryptography for the 26.4 login (protocol 778 and later). Standard library only.

X25519 (RFC 7748), HKDF-SHA256 (RFC 5869), AES-128 encryption (FIPS-197) and AES/CFB8 (NIST SP 800-38A),
java.util.Random and Arrays.hashCode(byte[]) for the IVs, and the vanilla 26.4 session key schedule.

This code is for the test harness only. It is not constant time and it does not wipe secrets.
"""

import base64
import hashlib
import hmac
import os
import struct

# X25519 -------------------------------------------------------------------------------------------

_P = 2 ** 255 - 19
_A24 = 121665
X25519_SPKI_PREFIX = bytes.fromhex("302a300506032b656e032100")


def _clamp(scalar: bytes) -> int:
    k = bytearray(scalar)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return int.from_bytes(k, "little")


def x25519(scalar: bytes, u_bytes: bytes) -> bytes:
    if len(scalar) != 32 or len(u_bytes) != 32:
        raise ValueError("X25519 needs 32-byte inputs")
    k = _clamp(scalar)
    u = int.from_bytes(u_bytes, "little") & ((1 << 255) - 1)
    x1, x2, z2, x3, z3, swap = u, 1, 0, u, 1, 0
    for t in range(254, -1, -1):
        bit = (k >> t) & 1
        swap ^= bit
        if swap:
            x2, x3, z2, z3 = x3, x2, z3, z2
        swap = bit
        a = (x2 + z2) % _P
        aa = a * a % _P
        b = (x2 - z2) % _P
        bb = b * b % _P
        e = (aa - bb) % _P
        c = (x3 + z3) % _P
        d = (x3 - z3) % _P
        da = d * a % _P
        cb = c * b % _P
        x3 = (da + cb) % _P
        x3 = x3 * x3 % _P
        z3 = (da - cb) % _P
        z3 = x1 * (z3 * z3 % _P) % _P
        x2 = aa * bb % _P
        z2 = e * ((aa + _A24 * e) % _P) % _P
    if swap:
        x2, x3, z2, z3 = x3, x2, z3, z2
    return (x2 * pow(z2, _P - 2, _P) % _P).to_bytes(32, "little")


def x25519_public(private: bytes) -> bytes:
    return x25519(private, (9).to_bytes(32, "little"))


def x25519_shared(private: bytes, peer_public: bytes) -> bytes:
    shared = x25519(private, peer_public)
    if not any(shared):
        raise ValueError("X25519 peer key has low order")
    return shared


def spki_encode(raw_public: bytes) -> bytes:
    return X25519_SPKI_PREFIX + raw_public


def spki_decode(der: bytes) -> bytes:
    """The raw 32-byte key from an X.509 SubjectPublicKeyInfo of an X25519 key (what Java's
    PublicKey.getEncoded() gives for XDH)."""
    if len(der) != 44 or not der.startswith(X25519_SPKI_PREFIX):
        raise ValueError(f"not an X25519 SubjectPublicKeyInfo ({len(der)} bytes)")
    return der[12:]


# HKDF ---------------------------------------------------------------------------------------------

def hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    if length > 255 * 32:
        raise ValueError("HKDF output too long")
    out, block, counter = b"", b"", 1
    while len(out) < length:
        block = hmac.new(prk, block + info + bytes([counter]), hashlib.sha256).digest()
        out += block
        counter += 1
    return out[:length]


def hmac_sha256(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha256).digest()


# AES-128 (encryption only: CFB8 uses the forward cipher in both directions) ------------------------

def _xtime(b: int) -> int:
    b <<= 1
    return (b ^ 0x11B) if b & 0x100 else b


def _make_sbox() -> list[int]:
    sbox = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ (((q << 1) | (q >> 7)) & 0xFF) ^ (((q << 2) | (q >> 6)) & 0xFF) \
            ^ (((q << 3) | (q >> 5)) & 0xFF) ^ (((q << 4) | (q >> 4)) & 0xFF)
        sbox[p] = x ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


SBOX = _make_sbox()
_TE0 = []
for _s in SBOX:
    _s2 = _xtime(_s)
    _TE0.append((_s2 << 24) | (_s << 16) | (_s << 8) | (_s2 ^ _s))
_TE1 = [((t >> 8) | (t << 24)) & 0xFFFFFFFF for t in _TE0]
_TE2 = [((t >> 16) | (t << 16)) & 0xFFFFFFFF for t in _TE0]
_TE3 = [((t >> 24) | (t << 8)) & 0xFFFFFFFF for t in _TE0]
_SBOX_TOP = [s << 24 for s in SBOX]


def aes128_key_schedule(key: bytes) -> tuple[int, ...]:
    if len(key) != 16:
        raise ValueError("AES-128 needs a 16-byte key")
    w = list(struct.unpack(">4I", key))
    rcon = 1
    for i in range(4, 44):
        t = w[i - 1]
        if i % 4 == 0:
            t = ((t << 8) | (t >> 24)) & 0xFFFFFFFF
            t = (SBOX[t >> 24] << 24) | (SBOX[(t >> 16) & 255] << 16) | (SBOX[(t >> 8) & 255] << 8) | SBOX[t & 255]
            t ^= rcon << 24
            rcon = _xtime(rcon)
        w.append(w[i - 4] ^ t)
    return tuple(w)


def aes128_encrypt_block(rk: tuple[int, ...], block: bytes) -> bytes:
    te0, te1, te2, te3, sbox = _TE0, _TE1, _TE2, _TE3, SBOX
    s0, s1, s2, s3 = struct.unpack(">4I", block)
    s0 ^= rk[0]
    s1 ^= rk[1]
    s2 ^= rk[2]
    s3 ^= rk[3]
    for r in range(4, 40, 4):
        s0, s1, s2, s3 = (
            te0[s0 >> 24] ^ te1[(s1 >> 16) & 255] ^ te2[(s2 >> 8) & 255] ^ te3[s3 & 255] ^ rk[r],
            te0[s1 >> 24] ^ te1[(s2 >> 16) & 255] ^ te2[(s3 >> 8) & 255] ^ te3[s0 & 255] ^ rk[r + 1],
            te0[s2 >> 24] ^ te1[(s3 >> 16) & 255] ^ te2[(s0 >> 8) & 255] ^ te3[s1 & 255] ^ rk[r + 2],
            te0[s3 >> 24] ^ te1[(s0 >> 16) & 255] ^ te2[(s1 >> 8) & 255] ^ te3[s2 & 255] ^ rk[r + 3],
        )

    def last(a, b, c, d, k):
        return ((sbox[a >> 24] << 24) | (sbox[(b >> 16) & 255] << 16) | (sbox[(c >> 8) & 255] << 8)
                | sbox[d & 255]) ^ k

    return struct.pack(">4I", last(s0, s1, s2, s3, rk[40]), last(s1, s2, s3, s0, rk[41]),
                       last(s2, s3, s0, s1, rk[42]), last(s3, s0, s1, s2, rk[43]))


class CFB8:
    """One direction of AES-128/CFB8/NoPadding, as one continuous stream (javax.crypto Cipher.update)."""

    def __init__(self, key: bytes, iv: bytes, decrypt: bool):
        if len(iv) != 16:
            raise ValueError("CFB8 needs a 16-byte IV")
        self.rk = aes128_key_schedule(key)
        self.register = int.from_bytes(iv, "big")
        self.decrypt = decrypt

    def update(self, data: bytes) -> bytes:
        # Each byte needs one block encryption, and only the first output byte of it. The rounds are
        # written out here because this loop carries every byte of an encrypted connection.
        te0, te1, te2, te3, top = _TE0, _TE1, _TE2, _TE3, _SBOX_TOP
        (k0, k1, k2, k3, k4, k5, k6, k7, k8, k9, k10, k11, k12, k13, k14, k15, k16, k17, k18, k19,
         k20, k21, k22, k23, k24, k25, k26, k27, k28, k29, k30, k31, k32, k33, k34, k35, k36, _, _, _,
         k40, _, _, _) = self.rk
        reg = self.register
        decrypt = self.decrypt
        mask = (1 << 128) - 1
        out = bytearray(len(data))
        for i, byte in enumerate(data):
            s0 = (reg >> 96) ^ k0
            s1 = ((reg >> 64) & 0xFFFFFFFF) ^ k1
            s2 = ((reg >> 32) & 0xFFFFFFFF) ^ k2
            s3 = (reg & 0xFFFFFFFF) ^ k3
            t0 = te0[s0 >> 24] ^ te1[(s1 >> 16) & 255] ^ te2[(s2 >> 8) & 255] ^ te3[s3 & 255] ^ k4
            t1 = te0[s1 >> 24] ^ te1[(s2 >> 16) & 255] ^ te2[(s3 >> 8) & 255] ^ te3[s0 & 255] ^ k5
            t2 = te0[s2 >> 24] ^ te1[(s3 >> 16) & 255] ^ te2[(s0 >> 8) & 255] ^ te3[s1 & 255] ^ k6
            t3 = te0[s3 >> 24] ^ te1[(s0 >> 16) & 255] ^ te2[(s1 >> 8) & 255] ^ te3[s2 & 255] ^ k7
            s0 = te0[t0 >> 24] ^ te1[(t1 >> 16) & 255] ^ te2[(t2 >> 8) & 255] ^ te3[t3 & 255] ^ k8
            s1 = te0[t1 >> 24] ^ te1[(t2 >> 16) & 255] ^ te2[(t3 >> 8) & 255] ^ te3[t0 & 255] ^ k9
            s2 = te0[t2 >> 24] ^ te1[(t3 >> 16) & 255] ^ te2[(t0 >> 8) & 255] ^ te3[t1 & 255] ^ k10
            s3 = te0[t3 >> 24] ^ te1[(t0 >> 16) & 255] ^ te2[(t1 >> 8) & 255] ^ te3[t2 & 255] ^ k11
            t0 = te0[s0 >> 24] ^ te1[(s1 >> 16) & 255] ^ te2[(s2 >> 8) & 255] ^ te3[s3 & 255] ^ k12
            t1 = te0[s1 >> 24] ^ te1[(s2 >> 16) & 255] ^ te2[(s3 >> 8) & 255] ^ te3[s0 & 255] ^ k13
            t2 = te0[s2 >> 24] ^ te1[(s3 >> 16) & 255] ^ te2[(s0 >> 8) & 255] ^ te3[s1 & 255] ^ k14
            t3 = te0[s3 >> 24] ^ te1[(s0 >> 16) & 255] ^ te2[(s1 >> 8) & 255] ^ te3[s2 & 255] ^ k15
            s0 = te0[t0 >> 24] ^ te1[(t1 >> 16) & 255] ^ te2[(t2 >> 8) & 255] ^ te3[t3 & 255] ^ k16
            s1 = te0[t1 >> 24] ^ te1[(t2 >> 16) & 255] ^ te2[(t3 >> 8) & 255] ^ te3[t0 & 255] ^ k17
            s2 = te0[t2 >> 24] ^ te1[(t3 >> 16) & 255] ^ te2[(t0 >> 8) & 255] ^ te3[t1 & 255] ^ k18
            s3 = te0[t3 >> 24] ^ te1[(t0 >> 16) & 255] ^ te2[(t1 >> 8) & 255] ^ te3[t2 & 255] ^ k19
            t0 = te0[s0 >> 24] ^ te1[(s1 >> 16) & 255] ^ te2[(s2 >> 8) & 255] ^ te3[s3 & 255] ^ k20
            t1 = te0[s1 >> 24] ^ te1[(s2 >> 16) & 255] ^ te2[(s3 >> 8) & 255] ^ te3[s0 & 255] ^ k21
            t2 = te0[s2 >> 24] ^ te1[(s3 >> 16) & 255] ^ te2[(s0 >> 8) & 255] ^ te3[s1 & 255] ^ k22
            t3 = te0[s3 >> 24] ^ te1[(s0 >> 16) & 255] ^ te2[(s1 >> 8) & 255] ^ te3[s2 & 255] ^ k23
            s0 = te0[t0 >> 24] ^ te1[(t1 >> 16) & 255] ^ te2[(t2 >> 8) & 255] ^ te3[t3 & 255] ^ k24
            s1 = te0[t1 >> 24] ^ te1[(t2 >> 16) & 255] ^ te2[(t3 >> 8) & 255] ^ te3[t0 & 255] ^ k25
            s2 = te0[t2 >> 24] ^ te1[(t3 >> 16) & 255] ^ te2[(t0 >> 8) & 255] ^ te3[t1 & 255] ^ k26
            s3 = te0[t3 >> 24] ^ te1[(t0 >> 16) & 255] ^ te2[(t1 >> 8) & 255] ^ te3[t2 & 255] ^ k27
            t0 = te0[s0 >> 24] ^ te1[(s1 >> 16) & 255] ^ te2[(s2 >> 8) & 255] ^ te3[s3 & 255] ^ k28
            t1 = te0[s1 >> 24] ^ te1[(s2 >> 16) & 255] ^ te2[(s3 >> 8) & 255] ^ te3[s0 & 255] ^ k29
            t2 = te0[s2 >> 24] ^ te1[(s3 >> 16) & 255] ^ te2[(s0 >> 8) & 255] ^ te3[s1 & 255] ^ k30
            t3 = te0[s3 >> 24] ^ te1[(s0 >> 16) & 255] ^ te2[(s1 >> 8) & 255] ^ te3[s2 & 255] ^ k31
            s0 = te0[t0 >> 24] ^ te1[(t1 >> 16) & 255] ^ te2[(t2 >> 8) & 255] ^ te3[t3 & 255] ^ k32
            s1 = te0[t1 >> 24] ^ te1[(t2 >> 16) & 255] ^ te2[(t3 >> 8) & 255] ^ te3[t0 & 255] ^ k33
            s2 = te0[t2 >> 24] ^ te1[(t3 >> 16) & 255] ^ te2[(t0 >> 8) & 255] ^ te3[t1 & 255] ^ k34
            s3 = te0[t3 >> 24] ^ te1[(t0 >> 16) & 255] ^ te2[(t1 >> 8) & 255] ^ te3[t2 & 255] ^ k35
            t0 = te0[s0 >> 24] ^ te1[(s1 >> 16) & 255] ^ te2[(s2 >> 8) & 255] ^ te3[s3 & 255] ^ k36
            result = byte ^ ((top[t0 >> 24] ^ k40) >> 24)
            out[i] = result
            reg = ((reg << 8) & mask) | (byte if decrypt else result)
        self.register = reg
        return bytes(out)


# Java compatibility -------------------------------------------------------------------------------

def java_hash_code(data: bytes) -> int:
    """java.util.Arrays.hashCode(byte[]): bytes are signed."""
    h = 1
    for b in data:
        h = (31 * h + (b - 256 if b > 127 else b)) & 0xFFFFFFFF
    return h - (1 << 32) if h & 0x80000000 else h


class JavaRandom:
    """java.util.Random (48-bit linear congruential generator)."""

    _MULT = 0x5DEECE66D
    _MASK = (1 << 48) - 1

    def __init__(self, seed: int):
        self.seed = (seed ^ self._MULT) & self._MASK

    def next(self, bits: int) -> int:
        self.seed = (self.seed * self._MULT + 0xB) & self._MASK
        value = self.seed >> (48 - bits)
        return value - (1 << bits) if value & (1 << (bits - 1)) else value

    def next_int(self) -> int:
        return self.next(32)

    def next_bytes(self, count: int) -> bytes:
        out = bytearray()
        while len(out) < count:
            value = self.next_int()
            for _ in range(min(4, count - len(out))):
                out.append(value & 0xFF)
                value >>= 8
        return bytes(out)


# 26.4 session keys --------------------------------------------------------------------------------

# Three signed longs from net.minecraft.util.crypto.SessionKeyExchange.
FIXED_SALT = struct.pack(">qqq", 3195254534265565831, 8302438179253405948, 6794457759077931664)
SEPARATOR = b"+"


class SessionKeys:
    """Keys of one 26.4 login. Peer A is the server (name "server" in vanilla), peer B is the client
    (name = the name in Hello). Public keys are the 44-byte X.509 encodings."""

    def __init__(self, shared: bytes, protocol: int, salt: int, authenticate: bool,
                 a_name: str, a_public: bytes, b_name: str, b_public: bytes):
        self.protocol, self.salt, self.authenticate = protocol, salt, authenticate
        self.a_name, self.a_public, self.b_name, self.b_public = a_name, a_public, b_name, b_public
        prk = hkdf_extract(struct.pack(">q", salt) + FIXED_SALT, shared)
        connection = f"a={a_name};b={b_name};protocol={protocol}"
        auth = f"a={a_name};b={b_name}"
        self.a_to_b = hkdf_expand(prk, ("a_to_b;" + connection).encode(), 16)
        self.b_to_a = hkdf_expand(prk, ("b_to_a;" + connection).encode(), 16)
        self.auth_key = hkdf_expand(prk, ("authenticate;" + auth).encode(), 32)
        self.verify_key = hkdf_expand(prk, ("verify;" + auth).encode(), 32)

    def integrity_digest(self) -> bytes:
        """The 32-byte signature of the serverbound Key packet."""
        data = (struct.pack(">i", self.protocol) + SEPARATOR + struct.pack(">q", self.salt) + SEPARATOR
                + bytes([1 if self.authenticate else 2]) + SEPARATOR
                + self.a_name.encode() + SEPARATOR + self.a_public + SEPARATOR
                + self.b_name.encode() + SEPARATOR + self.b_public)
        return hmac_sha256(self.verify_key, data)

    def server_id(self) -> str:
        """The serverId for the session join and hasJoined calls: base32hex of 25 HMAC bytes."""
        digest = hmac_sha256(self.auth_key, self.a_public + SEPARATOR + self.b_public)
        return base64.b32hexencode(digest[:25]).decode()

    def ivs(self) -> tuple[bytes, bytes]:
        """(server-to-client IV, client-to-server IV), from java.util.Random seeded with the hash
        code of the integrity digest."""
        rng = JavaRandom(java_hash_code(self.integrity_digest()))
        return rng.next_bytes(16), rng.next_bytes(16)

    def ciphers(self, side: str) -> tuple[CFB8, CFB8]:
        """(inbound decryptor, outbound encryptor) for side "server" (peer A) or "client" (peer B)."""
        s2c_iv, c2s_iv = self.ivs()
        if side == "server":
            return CFB8(self.b_to_a, c2s_iv, decrypt=True), CFB8(self.a_to_b, s2c_iv, decrypt=False)
        return CFB8(self.a_to_b, s2c_iv, decrypt=True), CFB8(self.b_to_a, c2s_iv, decrypt=False)


def new_private_key() -> bytes:
    return os.urandom(32)
