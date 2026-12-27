"""Online-mode login helpers for the test client and the proxy (protocol 779). Standard library only.

The 26.4 login: the server sends Key (salt, server id, X25519 key, should-authenticate). The client
answers with its X25519 key and an HMAC signature, after the session join call when the server asks
for authentication. The server sends Apply Options (encryption); the client turns on decryption,
answers Options Applied without encryption, then turns on encryption. See logincrypto.py.
"""

import base64
import hmac
import json
import os
import socket
import struct
import threading
import urllib.error
import urllib.request
import uuid
from urllib.parse import urlencode

from harness.joinkit import logincrypto
from harness.joinkit.wire import DecodeError, Reader, encode_string, encode_varint, offline_uuid

PROTOCOL = 779
SERVER_NAME = "server"
DEFAULT_SESSION_URL = os.environ.get("JOINKIT_SESSION_URL", "http://mocksession:8080")
OPTION_ENCRYPTION = 0x01
OPTION_COMPRESSION = 0x02


class CipherSocket:
    """A socket with optional AES/CFB8 in each direction. The ciphers can be set at any time; they
    apply to the bytes read or written after that."""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.decryptor: logincrypto.CFB8 | None = None
        self.encryptor: logincrypto.CFB8 | None = None
        self.send_lock = threading.Lock()

    def recv(self, count: int) -> bytes:
        data = self.sock.recv(count)
        if data and self.decryptor is not None:
            data = self.decryptor.update(data)
        return data

    def sendall(self, data: bytes) -> None:
        with self.send_lock:
            if self.encryptor is not None:
                data = self.encryptor.update(data)
            self.sock.sendall(data)

    def __getattr__(self, name):
        return getattr(self.sock, name)


def decode_key_packet(r: Reader, w=None) -> dict:
    """Clientbound Key: salt (long), server id (string, at most 20), X.509 key (byte array, at most
    384), should authenticate (boolean)."""
    salt = r.long()
    server_id = r.string(20)
    public = r.bytes_prefixed(384)
    try:
        logincrypto.spki_decode(public)
    except ValueError as error:
        raise DecodeError(str(error)) from None
    return {"salt": salt, "server_id": server_id, "public_key": public, "authenticate": r.bool()}


def decode_serverbound_key(r: Reader) -> dict:
    public = r.bytes_prefixed(384)
    try:
        logincrypto.spki_decode(public)
    except ValueError as error:
        raise DecodeError(str(error)) from None
    return {"public_key": public, "signature": r.take(32)}


def decode_apply_options(r: Reader, w=None) -> int:
    return r.byte()


def encode_key_packet(salt: int, server_id: str, public: bytes, authenticate: bool) -> bytes:
    return struct.pack(">q", salt) + encode_string(server_id) + encode_varint(len(public)) + public + bytes([authenticate])


def encode_serverbound_key(public: bytes, signature: bytes) -> bytes:
    return encode_varint(len(public)) + public + signature


class SessionError(Exception):
    pass


class SessionClient:
    """Calls the session service (the mock in the lab) like authlib does."""

    def __init__(self, base_url: str = DEFAULT_SESSION_URL, timeout: float = 10.0):
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def _call(self, method: str, path: str, body=None, token: str | None = None):
        data = json.dumps(body).encode() if body is not None else (b"" if method == "POST" else None)
        request = urllib.request.Request(self.base + path, data=data, method=method)
        request.add_header("X-Client-Version", "26.4.1")
        if body is not None:
            request.add_header("Content-Type", "application/json; charset=utf-8")
        if token is not None:
            request.add_header("Authorization", "Bearer " + token)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                return response.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as error:
            raise SessionError(f"{method} {path}: HTTP {error.code} {error.read()[:200]!r}") from None
        except (urllib.error.URLError, OSError) as error:
            raise SessionError(f"{method} {path}: {error}") from None

    def join(self, token: str, profile, server_id: str) -> None:
        status, _ = self._call("POST", "/session/minecraft/join",
                               {"accessToken": token, "selectedProfile": profile.hex, "serverId": server_id})
        if status != 204:
            raise SessionError(f"join: HTTP {status}")

    def has_joined(self, name: str, server_id: str) -> dict | None:
        _, body = self._call("GET", "/session/minecraft/hasJoined?" + urlencode({"username": name, "serverId": server_id}))
        return body

    def certificate(self, token: str) -> dict:
        _, body = self._call("POST", "/player/certificates", token=token)
        if not isinstance(body, dict):
            raise SessionError("certificates: empty answer")
        return body


def pem_body(text: str) -> bytes:
    lines = [line for line in text.strip().splitlines() if not line.startswith("-----")]
    return base64.b64decode("".join(lines))


class ClientExchange:
    """The client side (peer B) of one login key exchange."""

    def __init__(self, name: str, key_packet: dict, protocol: int = PROTOCOL):
        self.name = name
        self.authenticate = key_packet["authenticate"]
        private = logincrypto.new_private_key()
        self.public = logincrypto.spki_encode(logincrypto.x25519_public(private))
        shared = logincrypto.x25519_shared(private, logincrypto.spki_decode(key_packet["public_key"]))
        self.keys = logincrypto.SessionKeys(shared, protocol, key_packet["salt"], self.authenticate,
                                            key_packet["server_id"], key_packet["public_key"], name, self.public)
        self.signature = self.keys.integrity_digest()

    def response(self) -> bytes:
        return encode_serverbound_key(self.public, self.signature)

    def ciphers(self) -> tuple[logincrypto.CFB8, logincrypto.CFB8]:
        return self.keys.ciphers("client")


class ServerExchange:
    """The server side (peer A) of one login key exchange, for the proxy."""

    def __init__(self, authenticate: bool, protocol: int = PROTOCOL):
        self.private = logincrypto.new_private_key()
        self.public = logincrypto.spki_encode(logincrypto.x25519_public(self.private))
        self.salt = struct.unpack(">q", os.urandom(8))[0]
        self.authenticate = authenticate
        self.protocol = protocol
        self.keys: logincrypto.SessionKeys | None = None

    def key_packet(self) -> bytes:
        return encode_key_packet(self.salt, SERVER_NAME, self.public, self.authenticate)

    def accept(self, client_name: str, packet: dict) -> None:
        """Derives the keys from the client's Key packet. Raises ValueError if the signature is wrong."""
        shared = logincrypto.x25519_shared(self.private, logincrypto.spki_decode(packet["public_key"]))
        keys = logincrypto.SessionKeys(shared, self.protocol, self.salt, self.authenticate,
                                       SERVER_NAME, self.public, client_name, packet["public_key"])
        if not hmac.compare_digest(keys.integrity_digest(), packet["signature"]):
            raise ValueError("client Key signature does not match")
        self.keys = keys

    def ciphers(self) -> tuple[logincrypto.CFB8, logincrypto.CFB8]:
        assert self.keys is not None
        return self.keys.ciphers("server")


def identity(name: str, uuid_text: str | None = None) -> uuid.UUID:
    return uuid.UUID(uuid_text) if uuid_text else offline_uuid(name)
