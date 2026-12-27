#!/usr/bin/env python3
"""Test client. It joins a Minecraft Java Edition 26.4.1 server (protocol 779), stays for some seconds,
and prints one JSON report. Standard library only.

The server selects the mode: offline mode, or online mode (Key packet, session join at the session
service, encryption). In online mode the access token is the player name (the lab's mock session
service accepts it) and the client sends a chat session with a key from the session service.

The client decodes every packet that matters for the join and checks that each decoder reads all
bytes. A decode error, an unknown packet ID or an unexpected disconnect makes the report fail.

Exit status: 0 if the player spawned and no error occurred, 1 if not.
"""

import argparse
import base64
import datetime
import json
import socket
import struct
import sys
import threading
import time
import uuid

from harness.joinkit import decoders
from harness.joinkit import online
from harness.joinkit.wire import (DecodeError, Reader, Unsupported, encode_string, encode_varint, pack_body,
                                  read_raw_frame, split_id, text_of, unpack_body)

decoders.DECODERS.setdefault(("login", "key"), online.decode_key_packet)
decoders.DECODERS.setdefault(("login", "apply_options"), online.decode_apply_options)

PROTOCOL = 779

# Serverbound IDs for protocol 779 (26.4.1). Checked against the vanilla packets report when it exists.
SB = {
    ("handshake", "intention"): 0x00,
    ("login", "hello"): 0x00,
    ("login", "key"): 0x01,
    ("login", "custom_query_answer"): 0x02,
    ("login", "login_acknowledged"): 0x03,
    ("login", "cookie_response"): 0x04,
    ("login", "options_applied"): 0x05,
    ("configuration", "client_information"): 0x00,
    ("configuration", "cookie_response"): 0x01,
    ("configuration", "custom_payload"): 0x02,
    ("configuration", "finish_configuration"): 0x03,
    ("configuration", "keep_alive"): 0x04,
    ("configuration", "pong"): 0x05,
    ("configuration", "resource_pack"): 0x06,
    ("configuration", "select_known_packs"): 0x07,
    ("configuration", "accept_code_of_conduct"): 0x09,
    ("play", "accept_teleportation"): 0x00,
    ("play", "attack"): 0x01,
    ("play", "change_difficulty"): 0x04,
    ("play", "chat_command"): 0x07,
    ("play", "chat"): 0x09,
    ("play", "client_command"): 0x0C,
    ("play", "command_suggestion"): 0x0F,
    ("play", "container_click"): 0x12,
    ("play", "container_close"): 0x13,
    ("play", "interact"): 0x1A,
    ("play", "seen_advancements"): 0x33,
    ("play", "select_trade"): 0x34,
    ("play", "sign_update"): 0x3E,
    ("play", "use_item"): 0x43,
    ("play", "chunk_batch_received"): 0x0B,
    ("play", "chat_session_update"): 0x0A,
    ("play", "client_tick_end"): 0x0D,
    ("play", "configuration_acknowledged"): 0x10,
    ("play", "cookie_response"): 0x15,
    ("play", "keep_alive"): 0x1C,
    ("play", "move_player_pos_rot"): 0x1F,
    ("play", "player_action"): 0x29,
    ("play", "set_carried_item"): 0x36,
    ("play", "set_creative_mode_slot"): 0x39,
    ("play", "use_item_on"): 0x42,
    ("play", "ping_request"): 0x26,
    ("play", "player_loaded"): 0x2C,
    ("play", "punch"): 0x2E,
    ("play", "pong"): 0x2D,
    ("play", "resource_pack"): 0x32,
}


class Failure(Exception):
    pass


class Client:
    def __init__(self, args):
        self.args = args
        self.names = decoders.clientbound_names()
        self.started = time.monotonic()
        self.sock: socket.socket | None = None
        self.threshold: int | None = None
        self.pending_threshold: int | None = None
        self.state = "handshake"
        self.errors: list[str] = []
        self.counts: dict[str, int] = {}
        self.sequence: list[str] = []
        self.undecoded: set[str] = set()
        self.decoded: set[str] = set()
        self.world = decoders.World()
        self.position = None
        self.teleports_accepted = 0
        self.spawned_at: float | None = None
        self.loaded_sent = False
        self.disconnect_reason: str | None = None
        self.closed_by_server = False
        self.first_bad = None
        self.frames_received = 0
        self.online = False
        self.authenticated = False
        self.exchange: online.ClientExchange | None = None
        self.certificate: dict | None = None
        self.certificate_error: str | None = None
        self.certificate_thread: threading.Thread | None = None
        self.chat_session_sent = False

    # Sending -----------------------------------------------------------------------------------

    def send(self, name: str, payload: bytes = b"") -> None:
        self.send_raw(SB[(self.state, name)], name, payload)

    def send_raw(self, packet_id: int, name: str, payload: bytes = b"") -> None:
        assert self.sock is not None
        self.sock.sendall(pack_body(encode_varint(packet_id) + payload, self.threshold))
        self.sequence.append(f"c2s {self.state} {name}")

    # Main flow ---------------------------------------------------------------------------------

    def run(self) -> dict:
        args = self.args
        deadline = self.started + args.timeout
        try:
            self.connect()
            self.handshake()
            stay_until = None
            while True:
                now = time.monotonic()
                if stay_until is None and self.spawned_at is not None:
                    stay_until = now + args.stay
                limit = stay_until if stay_until is not None else deadline
                if now >= limit:
                    if stay_until is None:
                        raise Failure(f"timeout: no spawn after {args.timeout} s (state {self.state})")
                    break
                self.sock.settimeout(max(0.05, limit - now))
                try:
                    prefix, frame = read_raw_frame(self.sock)
                except socket.timeout:
                    continue
                self.receive(frame)
        except EOFError:
            self.closed_by_server = True
            if self.disconnect_reason is None:
                self.errors.append(f"server closed the connection in state {self.state}")
        except (Failure, DecodeError, OSError) as error:
            self.errors.append(f"{type(error).__name__}: {error}")
        finally:
            if self.sock is not None:
                self.sock.close()
        return self.report()

    def connect(self) -> None:
        sock = socket.create_connection((self.args.host, self.args.port), timeout=10)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock = online.CipherSocket(sock)

    def player_uuid(self) -> uuid.UUID:
        return online.identity(self.args.username, getattr(self.args, "uuid", None))

    def handshake(self) -> None:
        args = self.args
        player = self.player_uuid()
        address = getattr(args, "address", None) or args.host
        self.send("intention", encode_varint(PROTOCOL) + encode_string(address) + struct.pack(">H", args.port) + encode_varint(2))
        self.state = "login"
        self.send("hello", encode_string(args.username) + player.bytes)

    def receive(self, frame: bytes) -> None:
        self.frames_received += 1
        body = unpack_body(frame, self.threshold)
        packet_id, r = split_id(body)
        name = self.names.get((self.state, packet_id))
        if name is None:
            raise Failure(f"unknown clientbound packet ID 0x{packet_id:02x} in state {self.state}")
        key = f"{self.state}/{name}"
        self.counts[key] = self.counts.get(key, 0) + 1
        if not self.sequence or self.sequence[-1] != f"s2c {self.state} {name}":
            self.sequence.append(f"s2c {self.state} {name}")
        decoder = decoders.DECODERS.get((self.state, name))
        if decoder is None:
            self.undecoded.add(key)
            if (self.state, name) in decoders.REQUIRED:
                raise Failure(f"no decoder for required packet {key}")
            value = None
        else:
            try:
                value = decoder(r, self.world)
                r.end(key)
            except Unsupported as error:
                self.undecoded.add(f"{key} ({error})")
                return
            except DecodeError as error:
                self.errors.append(f"decode {key}: {error}")
                if self.first_bad is None:
                    self.first_bad = bad_frame(self.frames_received, self.state, name, body, r.pos, error)
                return
            self.decoded.add(key)
        handler = getattr(self, f"on_{self.state}_{name}", None)
        if handler:
            self.last_body = body
            handler(value)

    # Login -------------------------------------------------------------------------------------

    def on_login_setup_compression(self, threshold: int) -> None:
        self.pending_threshold = threshold

    def on_login_login_finished(self, value: dict) -> None:
        self.world.profile = value
        self.apply_options(value["options"], "login_acknowledged")
        self.state = "configuration"
        self.world.compression_threshold = self.threshold
        self.send("custom_payload", encode_string("minecraft:brand") + encode_string("vanilla"))
        if self.args.mod_list:
            self.send("custom_payload", encode_string("minecraft:mod_list") + encode_varint(0))
        self.send("client_information", self.client_information())

    def apply_options(self, options: int, answer: str) -> None:
        """As the vanilla client: inbound settings first, then the answer under the old outbound
        settings, then the outbound settings."""
        encrypt = None
        if options & online.OPTION_ENCRYPTION:
            if self.exchange is None:
                raise Failure("server turns on encryption, but no key exchange came first")
            decryptor, encrypt = self.exchange.ciphers()
            self.sock.decryptor = decryptor
            self.exchange = None
        self.send(answer)
        if encrypt is not None:
            self.sock.encryptor = encrypt
        if options & online.OPTION_COMPRESSION:
            if self.pending_threshold is None:
                raise Failure("Login Finished enables compression, but no Setup Compression came first")
            self.threshold = self.pending_threshold if self.pending_threshold >= 0 else None

    def on_login_apply_options(self, options: int) -> None:
        self.apply_options(options, "options_applied")

    def on_login_login_disconnect(self, value) -> None:
        self.disconnect_reason = text_of(value)
        raise Failure(f"disconnected in login: {self.disconnect_reason}")

    def on_login_custom_query(self, value: dict) -> None:
        self.send("custom_query_answer", encode_varint(value["transaction"]) + b"\x00")

    def on_login_cookie_request(self, key: str) -> None:
        self.send("cookie_response", encode_string(key) + b"\x00")

    def on_login_key(self, value: dict) -> None:
        self.online = True
        self.exchange = online.ClientExchange(self.args.username, value)
        if value["authenticate"]:
            session = online.SessionClient(self.session_url())
            try:
                session.join(self.access_token(), self.player_uuid(), self.exchange.keys.server_id())
            except online.SessionError as error:
                raise Failure(f"session join failed: {error}") from None
            self.authenticated = True
            if getattr(self.args, "chat_session", True):
                self.certificate_thread = threading.Thread(target=self.fetch_certificate, args=(session,), daemon=True)
                self.certificate_thread.start()
        self.send("key", self.exchange.response())

    def session_url(self) -> str:
        return getattr(self.args, "session_url", None) or online.DEFAULT_SESSION_URL

    def access_token(self) -> str:
        return getattr(self.args, "access_token", None) or self.args.username

    def fetch_certificate(self, session: "online.SessionClient") -> None:
        try:
            self.certificate = session.certificate(self.access_token())
        except online.SessionError as error:
            self.certificate_error = str(error)

    def send_chat_session(self) -> None:
        """Chat Session Update with the key from the session service, as the vanilla client sends it
        after the play Login packet when it has a profile key pair."""
        if self.certificate_thread is None or self.chat_session_sent:
            return
        self.certificate_thread.join(30)
        cert = self.certificate
        if cert is None:
            raise Failure(f"no profile key from the session service: {self.certificate_error}")
        expires = datetime.datetime.fromisoformat(cert["expiresAt"].replace("Z", "+00:00"))
        expires_ms = int(expires.timestamp() * 1000)
        public = online.pem_body(cert["keyPair"]["publicKey"])
        signature = base64.b64decode(cert["publicKeySignatureV2"])
        self.send("chat_session_update", uuid.uuid4().bytes + struct.pack(">q", expires_ms)
                  + encode_varint(len(public)) + public + encode_varint(len(signature)) + signature)
        self.chat_session_sent = True

    def client_information(self) -> bytes:
        return (encode_string("en_us") + bytes([self.args.view_distance]) + encode_varint(0) + b"\x01"
                + bytes([0x7F]) + encode_varint(1) + b"\x00" + b"\x01" + encode_varint(0))

    # Configuration -----------------------------------------------------------------------------

    def on_configuration_select_known_packs(self, packs: list) -> None:
        if self.args.known_packs == "none":
            packs = []
        reply = encode_varint(len(packs))
        for namespace, pack_id, version in packs:
            reply += encode_string(namespace) + encode_string(pack_id) + encode_string(version)
        self.send("select_known_packs", reply)

    def on_configuration_keep_alive(self, value: int) -> None:
        self.send("keep_alive", struct.pack(">q", value))

    def on_configuration_ping(self, value: int) -> None:
        self.send("pong", struct.pack(">i", value))

    def on_configuration_finish_configuration(self, _) -> None:
        self.send("finish_configuration")
        self.state = "play"

    def on_configuration_disconnect(self, value) -> None:
        self.disconnect_reason = text_of(value)
        raise Failure(f"disconnected in configuration: {self.disconnect_reason}")

    def on_configuration_code_of_conduct(self, _) -> None:
        self.send("accept_code_of_conduct")

    def on_configuration_resource_pack_push(self, value: dict) -> None:
        self.send("resource_pack", value["id"].bytes + encode_varint(1))

    def on_configuration_cookie_request(self, key: str) -> None:
        self.send("cookie_response", encode_string(key) + b"\x00")

    # Play --------------------------------------------------------------------------------------

    def on_play_login(self, _) -> None:
        self.send_chat_session()

    def on_play_keep_alive(self, value: int) -> None:
        self.send("keep_alive", struct.pack(">q", value))

    def on_play_ping(self, value: int) -> None:
        self.send("pong", struct.pack(">i", value))

    def on_play_player_position(self, value: dict) -> None:
        self.position = self.world.apply_teleport(value)
        # 26.4.1 puts the resulting position into Accept Teleportation, so no Move Player follows.
        self.send("accept_teleportation", encode_varint(value["teleport_id"]) + struct.pack(">dddff", *self.position))
        self.teleports_accepted += 1
        self.check_loaded()

    def on_play_chunk_batch_finished(self, _) -> None:
        self.send("chunk_batch_received", struct.pack(">f", 25.0))
        self.check_loaded()

    def on_play_level_chunk_with_light(self, _) -> None:
        self.check_loaded()

    def on_play_start_configuration(self, _) -> None:
        self.send("configuration_acknowledged")
        self.state = "configuration"

    def on_play_disconnect(self, value) -> None:
        self.disconnect_reason = text_of(value)
        raise Failure(f"disconnected in play: {self.disconnect_reason}")

    def on_play_resource_pack_push(self, value: dict) -> None:
        self.send("resource_pack", value["id"].bytes + encode_varint(1))

    def on_play_cookie_request(self, key: str) -> None:
        self.send("cookie_response", encode_string(key) + b"\x00")

    def check_loaded(self) -> None:
        """Sends Player Loaded when the client has its position and the chunk under it, as the
        vanilla client does when the level loading screen closes."""
        if self.loaded_sent or self.position is None or self.world.login is None:
            return
        chunk = (int(self.position[0]) >> 4, int(self.position[2]) >> 4)
        if chunk not in self.world.chunks:
            return
        self.send("player_loaded")
        self.loaded_sent = True
        self.spawned_at = time.monotonic()

    # Report ------------------------------------------------------------------------------------

    def report(self) -> dict:
        w = self.world
        login = w.login or {}
        spawn = login.get("spawn", {})
        spawned = self.spawned_at is not None
        stayed = spawned and not self.errors and self.disconnect_reason is None and not self.closed_by_server
        report = {
            "client": "joinkit",
            "server": self.args.label or f"{self.args.host}:{self.args.port}",
            "ok": bool(stayed),
            "spawned": spawned,
            "time_to_spawn_ms": round((self.spawned_at - self.started) * 1000) if spawned else None,
            "spawn_position": list(self.position[:3]) if self.position else None,
            "rotation": list(self.position[3:]) if self.position else None,
            "default_spawn": w.default_spawn,
            "dimension": spawn.get("dimension"),
            "dimension_type": w.dimension_type_name(spawn.get("dimension_type")),
            "game_mode": spawn.get("game_mode_name"),
            "is_flat": spawn.get("is_flat"),
            "entity_id": login.get("entity_id"),
            "view_distance": login.get("chunk_radius"),
            "simulation_distance": login.get("simulation_distance"),
            "compression_threshold": w.compression_threshold,
            "online_mode": self.online,
            "authenticated": self.authenticated,
            "enforces_secure_chat": login.get("enforces_secure_chat"),
            "chat_session_sent": self.chat_session_sent,
            "profile": profile_summary(w.profile),
            "server_brand": w.brand,
            "enabled_features": w.features,
            "known_packs": w.known_packs,
            "registries_received": len(w.registries),
            "registry_entries": sum(len(v) for v in w.registries.values()),
            "registries_with_data": sorted(k for k, v in w.registries.items() if any(e[1] for e in v)),
            "tag_registries": len(w.tags),
            "tag_count": sum(len(v) for v in w.tags.values()),
            "chunks_received": w.chunks_received,
            "chunks_loaded": len(w.chunks),
            "chunk_batches": w.chunk_batches,
            "teleports_accepted": self.teleports_accepted,
            "keep_alives": self.counts.get("play/keep_alive", 0) + self.counts.get("configuration/keep_alive", 0),
            "game_events": w.game_events,
            "disconnect_reason": self.disconnect_reason,
            "errors": self.errors,
            "first_bad_frame": self.first_bad,
            "packet_counts": dict(sorted(self.counts.items())),
            "undecoded": sorted(self.undecoded),
            "sequence": self.sequence if self.args.sequence else None,
        }
        return report


def profile_summary(profile: dict | None) -> dict | None:
    if not profile:
        return None
    properties = []
    for name, value, signature in profile.get("properties", []):
        entry = {"name": name, "signed": signature is not None}
        if name == "textures":
            try:
                textures = json.loads(base64.b64decode(value))
                entry["skin"] = textures.get("textures", {}).get("SKIN", {}).get("url")
            except ValueError:
                entry["skin"] = "undecodable"
        properties.append(entry)
    return {"name": profile.get("name"), "uuid": str(profile.get("uuid")), "properties": properties}


def bad_frame(seq, state: str, name: str, body: bytes, offset: int, error: Exception) -> dict:
    """Where a decoder stopped. offset counts from the start of the packet ID, like the trace hex."""
    offset = getattr(error, "offset", offset)
    start = max(0, offset - 16)
    return {
        "seq": seq,
        "state": state,
        "name": name,
        "id": body[0] if body else None,
        "len": len(body),
        "offset": offset,
        "error": str(error),
        "context_start": start,
        "context_hex": body[start:offset + 16].hex(),
    }


def check_trace(path: str) -> dict:
    """Runs every clientbound frame of a proxy trace through the decoders."""
    world = decoders.World()
    counts: dict[str, int] = {}
    undecoded: set[str] = set()
    errors: list[str] = []
    first_bad = None
    with open(path) as handle:
        for line in handle:
            record = json.loads(line)
            if record.get("type") != "frame" or record["dir"] != "s2c":
                continue
            if "hex" not in record:
                errors.append(f"seq {record['seq']}: proxy could not decode the frame: {record.get('error')}")
                first_bad = first_bad or {"seq": record["seq"], "state": record["state"], "error": record.get("error"),
                                          "raw_prefix": record.get("raw", "")[:128]}
                continue
            state, name = record["state"], record["name"]
            key = f"{state}/{name}"
            counts[key] = counts.get(key, 0) + 1
            decoder = decoders.DECODERS.get((state, name))
            if decoder is None:
                undecoded.add(key)
                continue
            body = bytes.fromhex(record["hex"])
            r = Reader(body)
            try:
                r.varint()
                decoder(r, world)
                r.end(key)
            except Unsupported:
                undecoded.add(key)
                continue
            except DecodeError as error:
                errors.append(f"seq {record['seq']} {key}: {error}")
                first_bad = first_bad or bad_frame(record["seq"], state, name, body, r.pos, error)
    return {
        "trace": path,
        "ok": not errors,
        "errors": errors[:50],
        "error_count": len(errors),
        "first_bad_frame": first_bad,
        "registries_received": len(world.registries),
        "tag_count": sum(len(v) for v in world.tags.values()),
        "chunks_received": world.chunks_received,
        "packet_counts": dict(sorted(counts.items())),
        "undecoded": sorted(undecoded),
    }


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "--check-trace":
        report = check_trace(sys.argv[2])
        print(json.dumps(report, indent=2, default=str))
        sys.exit(0 if report["ok"] else 1)

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=25565)
    parser.add_argument("--username", default="Probe")
    parser.add_argument("--uuid", help="player UUID in Hello and in the session join (default: offline UUID of the name)")
    parser.add_argument("--access-token", help="token for the session service in online mode (default: the name)")
    parser.add_argument("--session-url", default=online.DEFAULT_SESSION_URL,
                        help="session service base URL for online mode (default: $JOINKIT_SESSION_URL or "
                             "http://mocksession:8080)")
    parser.add_argument("--no-chat-session", dest="chat_session", action="store_false",
                        help="online mode: do not get a profile key and do not send Chat Session Update")
    parser.add_argument("--stay", type=float, default=5.0, help="seconds to stay after spawn")
    parser.add_argument("--timeout", type=float, default=60.0, help="seconds to wait for spawn")
    parser.add_argument("--view-distance", type=int, default=4)
    parser.add_argument("--label", help="server name for the report")
    parser.add_argument("--no-mod-list", dest="mod_list", action="store_false",
                        help="do not send the empty minecraft:mod_list payload that the 26.4 client sends")
    parser.add_argument("--known-packs", choices=["echo", "none"], default="echo",
                        help="echo: confirm the packs that the server offers (vanilla client); "
                             "none: confirm no pack, so the server must send full registry NBT")
    parser.add_argument("--sequence", action="store_true", help="add the packet sequence to the report")
    args = parser.parse_args()
    report = Client(args).run()
    print(json.dumps(report, indent=2, default=str))
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
