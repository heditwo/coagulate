"""RSA for the mock session server: key generation, PKCS#1 v1.5 signatures (SHA1withRSA and
SHA256withRSA, as Java's Signature class makes them) and DER encodings. Standard library only.

This code is for the test lab only. It is not constant time.
"""

import hashlib
import math
import secrets

_SMALL_PRIMES = [p for p in range(3, 2000) if all(p % q for q in range(2, int(p ** 0.5) + 1))]
_DIGEST_INFO = {
    "sha1": bytes.fromhex("3021300906052b0e03021a05000414"),
    "sha256": bytes.fromhex("3031300d060960864801650304020105000420"),
}
_RSA_ALGORITHM = bytes.fromhex("300d06092a864886f70d0101010500")


def _probable_prime(n: int, rounds: int = 40) -> bool:
    if n < 2:
        return False
    for p in _SMALL_PRIMES:
        if n % p == 0:
            return n == p
    d, s = n - 1, 0
    while d % 2 == 0:
        d //= 2
        s += 1
    for _ in range(rounds):
        a = secrets.randbelow(n - 3) + 2
        x = pow(a, d, n)
        if x in (1, n - 1):
            continue
        for _ in range(s - 1):
            x = x * x % n
            if x == n - 1:
                break
        else:
            return False
    return True


def _prime(bits: int, e: int) -> int:
    while True:
        candidate = secrets.randbits(bits) | (3 << (bits - 2)) | 1
        if math.gcd(candidate - 1, e) == 1 and _probable_prime(candidate):
            return candidate


class PrivateKey:
    def __init__(self, n: int, e: int, d: int, p: int, q: int):
        self.n, self.e, self.d, self.p, self.q = n, e, d, p, q
        self.dp, self.dq, self.qinv = d % (p - 1), d % (q - 1), pow(q, -1, p)
        self.size = (n.bit_length() + 7) // 8

    @classmethod
    def generate(cls, bits: int, e: int = 65537) -> "PrivateKey":
        while True:
            p, q = _prime(bits // 2, e), _prime(bits - bits // 2, e)
            n = p * q
            if p != q and n.bit_length() == bits:
                break
        if p < q:
            p, q = q, p
        return cls(n, e, pow(e, -1, (p - 1) * (q - 1)), p, q)

    def to_json(self) -> dict:
        return {"n": hex(self.n), "e": self.e, "d": hex(self.d), "p": hex(self.p), "q": hex(self.q)}

    @classmethod
    def from_json(cls, data: dict) -> "PrivateKey":
        key = cls(int(data["n"], 16), int(data["e"]), int(data["d"], 16), int(data["p"], 16), int(data["q"], 16))
        if key.p * key.q != key.n or pow(pow(2, key.e, key.n), key.d, key.n) != 2:
            raise ValueError("stored RSA key is not consistent")
        return key

    def sign(self, data: bytes, digest: str = "sha1") -> bytes:
        hashed = _DIGEST_INFO[digest] + hashlib.new(digest, data).digest()
        if len(hashed) + 11 > self.size:
            raise ValueError("RSA key too small")
        block = b"\x00\x01" + b"\xff" * (self.size - len(hashed) - 3) + b"\x00" + hashed
        m = int.from_bytes(block, "big")
        m1, m2 = pow(m, self.dp, self.p), pow(m, self.dq, self.q)
        s = m2 + self.q * ((self.qinv * (m1 - m2)) % self.p)
        return s.to_bytes(self.size, "big")

    def public_der(self) -> bytes:
        """X.509 SubjectPublicKeyInfo (Java PublicKey.getEncoded())."""
        rsa_public = _seq(_int(self.n) + _int(self.e))
        return _seq(_RSA_ALGORITHM + _tlv(0x03, b"\x00" + rsa_public))

    def private_der(self) -> bytes:
        """PKCS#8 PrivateKeyInfo (Java PrivateKey.getEncoded())."""
        rsa_private = _seq(b"".join(_int(v) for v in (0, self.n, self.e, self.d, self.p, self.q,
                                                       self.dp, self.dq, self.qinv)))
        return _seq(_int(0) + _RSA_ALGORITHM + _tlv(0x04, rsa_private))


def verify(n: int, e: int, data: bytes, signature: bytes, digest: str = "sha1") -> bool:
    size = (n.bit_length() + 7) // 8
    if len(signature) != size:
        return False
    block = pow(int.from_bytes(signature, "big"), e, n).to_bytes(size, "big")
    hashed = _DIGEST_INFO[digest] + hashlib.new(digest, data).digest()
    return block == b"\x00\x01" + b"\xff" * (size - len(hashed) - 3) + b"\x00" + hashed


def _tlv(tag: int, body: bytes) -> bytes:
    length = len(body)
    if length < 0x80:
        return bytes([tag, length]) + body
    raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(raw)]) + raw + body


def _seq(body: bytes) -> bytes:
    return _tlv(0x30, body)


def _int(value: int) -> bytes:
    raw = value.to_bytes(value.bit_length() // 8 + 1, "big")
    return _tlv(0x02, raw)
