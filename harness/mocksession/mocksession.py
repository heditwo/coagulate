#!/usr/bin/env python3
"""Mock of the Minecraft services (discovery, session, player, profiles) for the isolated lab.

The vanilla 26.4.1 server and client (authlib 13) find all service URLs in one discovery document.
Start them with -Dminecraft.api.discovery.host=<base>/minecraft/client and they use this mock for
online-mode logins, skins and secure chat keys. Standard library only. See README.md.

Identities: the access token is the player name. The UUID of a name is the offline UUID
(UUID v3 of "OfflinePlayer:" + name), so online and offline runs give the same UUIDs.
"""

import argparse
import base64
import datetime
import hashlib
import json
import os
import re
import struct
import sys
import threading
import time
import urllib.parse
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from harness.mocksession import rsa

NAME = re.compile(r"^[A-Za-z0-9_]{1,16}$")
JOIN_LIFETIME_S = 60
CERTIFICATE_LIFETIME_S = 48 * 3600
CERTIFICATE_REFRESH_S = 40 * 3600
# A fixed timestamp keeps the textures property (and so its signature) the same in every run with
# the same key, so that two servers in one differential run get byte-identical profiles.
TEXTURES_TIMESTAMP_MS = 1767225600000


def offline_uuid(name: str) -> uuid.UUID:
    raw = bytearray(hashlib.md5(("OfflinePlayer:" + name).encode()).digest())
    raw[6] = (raw[6] & 0x0F) | 0x30
    raw[8] = (raw[8] & 0x3F) | 0x80
    return uuid.UUID(bytes=bytes(raw))


def pem(label: str, der: bytes) -> str:
    body = base64.encodebytes(der).decode().replace("\n", "")
    lines = [body[i:i + 76] for i in range(0, len(body), 76)]
    return f"-----BEGIN {label}-----\n" + "\n".join(lines) + f"\n-----END {label}-----\n"


def iso_millis(ms: int) -> str:
    stamp = datetime.datetime.fromtimestamp(ms // 1000, datetime.timezone.utc)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S") + f".{ms % 1000:03d}Z"


def skin_png(name: str) -> bytes:
    """A 64x64 classic skin in one colour from the name, so that each player looks different."""
    r, g, b = hashlib.sha256(name.encode()).digest()[:3]
    row = b"\x00" + bytes([r, g, b, 255]) * 64
    raw = row * 64

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 64, 64, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


class Mock:
    def __init__(self, key: rsa.PrivateKey, public_url: str | None, players: list[str]):
        self.key = key
        self.public_url = public_url.rstrip("/") if public_url else None
        self.lock = threading.Lock()
        self.joins: dict[str, tuple[uuid.UUID, float]] = {}
        self.names: dict[str, str] = {}
        self.by_uuid: dict[uuid.UUID, str] = {}
        self.certificates: dict[str, rsa.PrivateKey] = {}
        for name in players:
            self.remember(name)

    def remember(self, name: str) -> None:
        with self.lock:
            self.names.setdefault(name.lower(), name)
            self.by_uuid[offline_uuid(name)] = name

    def canonical(self, name: str) -> str:
        with self.lock:
            return self.names.get(name.lower(), name)

    def name_of_token(self, token: str | None) -> str | None:
        if token and NAME.match(token):
            self.remember(token)
            return token
        return None

    def textures(self, base: str, name: str, signed: bool) -> dict:
        texture_id = hashlib.sha256(("mock-skin:" + name).encode()).hexdigest()
        payload = {"timestamp": TEXTURES_TIMESTAMP_MS, "profileId": offline_uuid(name).hex, "profileName": name}
        if signed:
            payload["signatureRequired"] = True
        payload["textures"] = {"SKIN": {"url": f"{self.public_url or base}/textures/{texture_id}"}}
        value = base64.b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()
        prop = {"name": "textures", "value": value}
        if signed:
            prop["signature"] = base64.b64encode(self.key.sign(value.encode(), "sha1")).decode()
        return prop

    def profile(self, base: str, name: str, signed: bool = True) -> dict:
        return {"id": offline_uuid(name).hex, "name": name, "properties": [self.textures(base, name, signed)],
                "profileActions": []}

    def certificate(self, name: str) -> dict:
        with self.lock:
            player_key = self.certificates.get(name)
        if player_key is None:
            player_key = rsa.PrivateKey.generate(2048)
            with self.lock:
                player_key = self.certificates.setdefault(name, player_key)
        now = int(time.time() * 1000)
        expires = now + CERTIFICATE_LIFETIME_S * 1000
        public_der = player_key.public_der()
        player = offline_uuid(name)
        signed = player.bytes + struct.pack(">q", expires) + public_der
        return {
            "keyPair": {"privateKey": pem("RSA PRIVATE KEY", player_key.private_der()),
                        "publicKey": pem("RSA PUBLIC KEY", public_der)},
            "publicKeySignatureV2": base64.b64encode(self.key.sign(signed, "sha1")).decode(),
            "expiresAt": iso_millis(expires),
            "refreshedAfter": iso_millis(now + CERTIFICATE_REFRESH_S * 1000),
        }

    def discovery(self, base: str) -> dict:
        base = self.public_url or base

        def endpoints(**paths) -> dict:
            return {"endpoints": {key: ({"uri": base + path} if isinstance(path, str) else path)
                                  for key, path in paths.items()}}

        return {
            "environment": "mock",
            "product": "minecraft",
            "discovery": {
                "product": "minecraft",
                "authentication": endpoints(getPublicKeys="/publickeys"),
                "session": endpoints(join="/session/minecraft/join", verify="/session/minecraft/hasJoined",
                                     getProfileById="/session/minecraft/profile/{profileId}"),
                "player": endpoints(getCertificates="/player/certificates", getAttributes="/player/attributes",
                                    updateAttributes="/player/attributes", getBlocklist="/privacy/blocklist",
                                    sendReport="/player/report", getFriends="/player/friends",
                                    updateFriends="/player/friends", updatePresence="/player/presence"),
                "profiles": endpoints(getManyByName="/profiles/minecraft",
                                      getByName="/users/profiles/minecraft/{name}",
                                      getTexture={"uri": base + "/textures/{textureId}",
                                                  "validUris": [base + "/textures/{textureId}"]}),
                "telemetry": endpoints(sendEvents="/events"),
                "signaling": endpoints(getConfiguration="/signaling/configuration",
                                       connect="wss://{signalingUri}"),
            },
        }

    def public_keys(self) -> dict:
        entry = {"publicKey": base64.b64encode(self.key.public_der()).decode()}
        return {"profilePropertyKeys": [entry], "playerCertificateKeys": [entry]}

    def join(self, token: str, profile_hex: str, server_id: str) -> bool:
        name = self.name_of_token(token)
        try:
            profile = uuid.UUID(profile_hex)
        except (ValueError, TypeError, AttributeError):
            return False
        if name is None or profile != offline_uuid(name) or not isinstance(server_id, str) or not server_id:
            return False
        with self.lock:
            now = time.monotonic()
            self.joins = {k: v for k, v in self.joins.items() if now - v[1] < JOIN_LIFETIME_S}
            self.joins[server_id] = (profile, now)
        return True

    def has_joined(self, name: str, server_id: str) -> bool:
        with self.lock:
            entry = self.joins.get(server_id)
        return bool(entry and NAME.match(name) and entry[0] == offline_uuid(name)
                    and time.monotonic() - entry[1] < JOIN_LIFETIME_S)


ATTRIBUTES = {
    "privileges": {"onlineChat": {"enabled": True}, "multiplayerServer": {"enabled": True},
                   "multiplayerRealms": {"enabled": False}, "telemetry": {"enabled": False},
                   "optionalTelemetry": {"enabled": False}},
    "profanityFilterPreferences": {"profanityFilterOn": False},
    "chatPreferences": {"textCommunication": "ENABLED"},
}


class Handler(BaseHTTPRequestHandler):
    server_version = "coagulate-mocksession"
    mock: Mock

    def base(self) -> str:
        return "http://" + (self.headers.get("Host") or f"{self.server.server_address[0]}:{self.server.server_address[1]}")

    def token(self) -> str | None:
        value = self.headers.get("Authorization", "")
        return value[7:].strip() if value.startswith("Bearer ") else None

    def reply(self, status: int, body=None, content_type: str = "application/json") -> None:
        data = b""
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        if data:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data and self.command != "HEAD":
            self.wfile.write(data)

    def error(self, status: int, error: str, message: str) -> None:
        self.reply(status, {"path": urllib.parse.urlsplit(self.path).path, "error": error, "errorMessage": message})

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1 << 20:
            raise ValueError("body too large")
        raw = self.rfile.read(length) if length else b""
        return json.loads(raw) if raw else None

    def do_GET(self) -> None:
        url = urllib.parse.urlsplit(self.path)
        query = dict(urllib.parse.parse_qsl(url.query))
        path, mock = url.path, self.mock
        if path in ("/minecraft/client", "/minecraft/client/"):
            return self.reply(200, mock.discovery(self.base()))
        if path == "/publickeys":
            return self.reply(200, mock.public_keys())
        if path == "/session/minecraft/hasJoined":
            name, server_id = query.get("username", ""), query.get("serverId", "")
            if mock.has_joined(name, server_id):
                mock.remember(name)
                return self.reply(200, mock.profile(self.base(), name))
            return self.reply(204)
        if path.startswith("/session/minecraft/profile/"):
            try:
                profile = uuid.UUID(path.rsplit("/", 1)[1])
            except ValueError:
                return self.error(400, "IllegalArgumentException", "Invalid UUID string")
            name = mock.by_uuid.get(profile)
            if name is None:
                return self.reply(204)
            return self.reply(200, mock.profile(self.base(), name, signed=query.get("unsigned") == "false"))
        if path.startswith("/users/profiles/minecraft/"):
            name = urllib.parse.unquote(path.rsplit("/", 1)[1])
            if not NAME.match(name):
                return self.error(404, "NOT_FOUND", "Not Found")
            name = mock.canonical(name)
            return self.reply(200, {"id": offline_uuid(name).hex, "name": name})
        if path.startswith("/textures/"):
            texture_id = path.rsplit("/", 1)[1]
            with mock.lock:
                names = list(mock.by_uuid.values())
            for name in names:
                if hashlib.sha256(("mock-skin:" + name).encode()).hexdigest() == texture_id:
                    return self.reply(200, skin_png(name), "image/png")
            return self.error(404, "NOT_FOUND", "Not Found")
        if path == "/player/attributes":
            mock.name_of_token(self.token())
            return self.reply(200, ATTRIBUTES)
        if path == "/privacy/blocklist":
            return self.reply(200, {"blockedProfiles": []})
        if path == "/player/friends":
            return self.error(404, "NOT_FOUND", "Friends are not available in the mock")
        if path == "/signaling/configuration":
            return self.error(503, "SERVICE_UNAVAILABLE", "Signaling is not available in the mock")
        if path == "/mock/health":
            return self.reply(200, {"ok": True})
        return self.error(404, "NOT_FOUND", "Not Found")

    def do_POST(self) -> None:
        path, mock = urllib.parse.urlsplit(self.path).path, self.mock
        try:
            body = self.body()
        except ValueError:
            return self.error(400, "JsonParseException", "Bad JSON")
        if path == "/session/minecraft/join":
            if not isinstance(body, dict):
                return self.error(400, "IllegalArgumentException", "Bad request")
            if mock.join(body.get("accessToken"), body.get("selectedProfile"), body.get("serverId")):
                return self.reply(204)
            return self.error(403, "ForbiddenOperationException", "Invalid token")
        if path == "/player/certificates":
            name = mock.name_of_token(self.token())
            if name is None:
                return self.error(401, "UNAUTHORIZED", "The access token must be a player name")
            return self.reply(200, mock.certificate(name))
        if path == "/profiles/minecraft":
            if not isinstance(body, list):
                return self.error(400, "IllegalArgumentException", "Bad request")
            found = [mock.canonical(n) for n in body if isinstance(n, str) and NAME.match(n)]
            return self.reply(200, [{"id": offline_uuid(n).hex, "name": n} for n in found])
        if path == "/player/attributes":
            return self.reply(200, ATTRIBUTES)
        if path == "/mock/players":
            if not isinstance(body, list) or not all(isinstance(n, str) and NAME.match(n) for n in body):
                return self.error(400, "IllegalArgumentException", "Send a JSON list of player names")
            for name in body:
                mock.remember(name)
            return self.reply(204)
        if path in ("/events", "/player/report", "/player/presence"):
            return self.reply(204)
        return self.error(404, "NOT_FOUND", "Not Found")

    def do_PUT(self) -> None:
        self.error(404, "NOT_FOUND", "Not Found")

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("mocksession: %s %s\n" % (self.address_string(), fmt % args))


def load_key(state_dir: str | None, bits: int) -> rsa.PrivateKey:
    path = os.path.join(state_dir, "services-key.json") if state_dir else None
    if path and os.path.isfile(path):
        with open(path) as handle:
            key = rsa.PrivateKey.from_json(json.load(handle))
        if key.n.bit_length() == bits:
            return key
    key = rsa.PrivateKey.generate(bits)
    if path:
        os.makedirs(state_dir, exist_ok=True)
        fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as handle:
            json.dump(key.to_json(), handle)
        os.replace(path + ".tmp", path)
    return key


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--listen", default="0.0.0.0:8080")
    parser.add_argument("--state-dir", help="folder for the services key (made at the first start)")
    parser.add_argument("--public-url", help="base URL in the discovery document (default: from the Host header)")
    parser.add_argument("--key-bits", type=int, default=4096, help="size of the services key (Mojang: 4096)")
    parser.add_argument("--players", default=os.environ.get("MOCKSESSION_PLAYERS", ""),
                        help="comma-separated names that profile lookups know before they join")
    args = parser.parse_args()
    key = load_key(args.state_dir, args.key_bits)
    Handler.mock = Mock(key, args.public_url, [n for n in args.players.split(",") if NAME.match(n)])
    host, _, port = args.listen.rpartition(":")
    server = ThreadingHTTPServer((host, int(port)), Handler)
    print(f"mocksession: listening on {args.listen}, services key "
          f"{hashlib.sha256(key.public_der()).hexdigest()[:16]}", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
