#!/usr/bin/env python3
"""Recording proxy. It forwards every frame unchanged between a client and a server and writes
each decoded frame to a JSON Lines trace file. Standard library only.

It follows the connection state (handshake, status, login, configuration, play) and the
26.4 compression switch: Setup Compression only announces the threshold, and both directions
start to use it after the client sends Login Acknowledged.

Online mode: when the server sends Key, the proxy ends the encryption on both sides. Towards the
client it acts as a server with its own X25519 key; towards the server it acts as a client and
does the session join for the same player (the mock session service accepts the player name as the
access token). The trace keeps the frames that the server sent and received, decrypted: the Key and
Options Applied frames in direction c2s are the ones that the proxy sent to the server.

Trace format: one JSON object per line. The first line has "type": "header". Each frame line has
"type": "frame", "seq", "t" (seconds from connection start), "dir" ("c2s" or "s2c"), "state",
"id", "name", "len" (bytes of packet ID + data), "wire" (frame bytes on the wire, with the length
prefix) and "hex" (packet ID + data, decompressed). The last line has "type": "end".
"""

import argparse
import datetime
import json
import os
import socket
import sys
import threading
import time

from harness.joinkit import online
from harness.joinkit.wire import (DecodeError, Reader, encode_varint, load_packet_names, offline_uuid, pack_body,
                                  read_raw_frame, split_id, unpack_body)

# Packets that change the state of one direction. Values: (state, direction, name) -> new state.
TERMINAL = {
    ("login", "s2c", "login_finished"): "configuration",
    ("login", "c2s", "login_acknowledged"): "configuration",
    ("configuration", "s2c", "finish_configuration"): "play",
    ("configuration", "c2s", "finish_configuration"): "play",
    ("play", "s2c", "start_configuration"): "configuration",
    ("play", "c2s", "configuration_acknowledged"): "configuration",
}


class ProxyError(Exception):
    pass


class Session:
    def __init__(self, client: socket.socket, server: socket.socket, path: str, label: str, names: dict, peer,
                 session_url: str = online.DEFAULT_SESSION_URL):
        self.client = online.CipherSocket(client)
        self.server = online.CipherSocket(server)
        self.session_url = session_url
        self.player_name: str | None = None
        self.upstream_key: dict | None = None
        self.upstream_exchange: online.ClientExchange | None = None
        self.downstream: online.ServerExchange | None = None
        self.downstream_ready = threading.Event()
        self.downstream_ready.set()
        self.encryption = {"upstream": False, "downstream": False, "authenticated": False}
        self.names = names
        self.state = {"c2s": "handshake", "s2c": "handshake"}
        self.threshold: int | None = None
        self.announced_threshold: int | None = None
        self.lock = threading.Lock()
        self.seq = 0
        # One wall-clock stamp for the monotonic origin, so that frame times line up with the runner's
        # step times (time.time()) to the microsecond.
        started_wall, self.started = time.time(), time.monotonic()
        self.out = open(path, "w", buffering=1)
        self.path = path
        self.closed_by: str | None = None
        self.errors: list[str] = []
        self.write({
            "type": "header",
            "server": label,
            "peer": f"{peer[0]}:{peer[1]}",
            "started": datetime.datetime.fromtimestamp(started_wall, datetime.timezone.utc).isoformat(),
            "protocol": 779,
            "version": "26.4.1",
            "format": 1,
        })

    def write(self, record: dict) -> None:
        with self.lock:
            self.out.write(json.dumps(record, separators=(",", ":")) + "\n")

    def name_of(self, state: str, direction: str, packet_id: int) -> str:
        return self.names.get((state, direction, packet_id), f"unknown_0x{packet_id:02x}")

    def handle(self, direction: str, prefix: bytes, frame: bytes) -> None:
        state = self.state[direction]
        record = {"type": "frame", "t": round(time.monotonic() - self.started, 6), "dir": direction, "state": state}
        try:
            body = unpack_body(frame, self.threshold)
            packet_id, r = split_id(body)
        except DecodeError as error:
            record.update({"error": str(error), "wire": len(prefix) + len(frame), "raw": frame[:4096].hex()})
            self.errors.append(f"{direction} {state}: {error}")
            with self.lock:
                record["seq"] = self.seq
                self.seq += 1
            self.write(record)
            return
        name = self.name_of(state, direction, packet_id)
        record.update({"id": packet_id, "name": name, "len": len(body), "wire": len(prefix) + len(frame), "hex": body.hex()})
        with self.lock:
            record["seq"] = self.seq
            self.seq += 1
        self.write(record)
        self.advance(direction, state, name, r)

    def advance(self, direction: str, state: str, name: str, r: Reader) -> None:
        try:
            if state == "handshake" and name == "intention":
                r.varint()
                r.string(1024)
                r.ushort()
                intent = r.varint()
                next_state = {1: "status", 2: "login", 3: "login"}.get(intent, "unknown")
                self.state = {"c2s": next_state, "s2c": next_state}
                return
            if state == "login" and name == "setup_compression":
                self.announced_threshold = r.varint()
            if state == "login" and name == "login_acknowledged" and self.announced_threshold is not None:
                if self.announced_threshold >= 0:
                    self.threshold = self.announced_threshold
        except DecodeError as error:
            self.errors.append(f"{direction} {state} {name}: {error}")
        new_state = TERMINAL.get((state, direction, name))
        if new_state:
            self.state[direction] = new_state

    # Online mode -------------------------------------------------------------------------------

    def record_sent(self, direction: str, body: bytes) -> None:
        frame = pack_body(body, None)
        prefix_length = len(encode_varint(len(body)))
        self.handle(direction, frame[:prefix_length], frame[prefix_length:])

    def login_step(self, direction: str, prefix: bytes, frame: bytes) -> bool:
        """Login packets that the proxy handles itself in online mode. Returns True if the frame
        must not be forwarded."""
        if self.state[direction] != "login" or not frame:
            return False
        packet_id, r = split_id(frame)
        try:
            if direction == "c2s" and packet_id == 0x00:
                self.player_name = r.string(16)
                return False
            if direction == "s2c" and packet_id == 0x01:
                self.handle(direction, prefix, frame)
                self.upstream_key = online.decode_key_packet(r)
                self.downstream = online.ServerExchange(self.upstream_key["authenticate"])
                self.client.sendall(pack_body(b"\x01" + self.downstream.key_packet(), None))
                return True
            if direction == "c2s" and packet_id == 0x01:
                self.client_key(online.decode_serverbound_key(r))
                return True
            if direction == "s2c" and packet_id == 0x06:
                self.handle(direction, prefix, frame)
                self.apply_options(r.byte())
                return True
            if direction == "c2s" and packet_id == 0x05 and not self.downstream_ready.is_set():
                assert self.downstream is not None
                self.client.decryptor, self.client.encryptor = self.downstream.ciphers()
                self.encryption["downstream"] = True
                self.downstream_ready.set()
                return True
        except (DecodeError, ValueError, online.SessionError) as error:
            raise ProxyError(f"{direction} login packet 0x{packet_id:02x}: {error}") from None
        return False

    def client_key(self, packet: dict) -> None:
        if self.downstream is None or self.upstream_key is None or self.player_name is None:
            raise ValueError("client sent Key before the server did")
        name = self.player_name
        self.downstream.accept(name, packet)
        session = online.SessionClient(self.session_url)
        if self.downstream.authenticate:
            if session.has_joined(name, self.downstream.keys.server_id()) is None:
                raise ValueError(f"client {name} did not join the session service")
        upstream = online.ClientExchange(name, self.upstream_key)
        if self.upstream_key["authenticate"]:
            session.join(name, offline_uuid(name), upstream.keys.server_id())
            self.encryption["authenticated"] = True
        self.upstream_exchange = upstream
        body = b"\x01" + upstream.response()
        self.server.sendall(pack_body(body, None))
        self.record_sent("c2s", body)

    def apply_options(self, options: int) -> None:
        if options & ~online.OPTION_ENCRYPTION:
            raise ValueError(f"Apply Options {options}: the proxy supports only the encryption option")
        if options & online.OPTION_ENCRYPTION:
            decryptor, encryptor = self.upstream_exchange.ciphers()
            self.server.decryptor = decryptor
            self.server.sendall(pack_body(b"\x05", None))
            self.record_sent("c2s", b"\x05")
            self.server.encryptor = encryptor
            self.encryption["upstream"] = True
            self.downstream_ready.clear()
        self.client.sendall(pack_body(b"\x06" + bytes([options]), None))

    def pump(self, direction: str, source, sink) -> None:
        try:
            while True:
                prefix, frame = read_raw_frame(source)
                if self.login_step(direction, prefix, frame):
                    continue
                # Update the state before forwarding: the peer's answer must be read in the new state.
                self.handle(direction, prefix, frame)
                if direction == "s2c" and not self.downstream_ready.is_set():
                    # The client turns on its encryption only after Options Applied.
                    if not self.downstream_ready.wait(30):
                        raise ProxyError("client did not send Options Applied")
                sink.sendall(prefix + frame)
        except (EOFError, OSError, DecodeError, ProxyError) as error:
            with self.lock:
                if isinstance(error, ProxyError):
                    self.errors.append(str(error))
                if self.closed_by is None:
                    self.closed_by = "client" if direction == "c2s" else "server"
                    if not isinstance(error, EOFError):
                        self.closed_by += f" ({type(error).__name__}: {error})"
        finally:
            for sock in (source, sink):
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def run(self) -> None:
        threads = [
            threading.Thread(target=self.pump, args=("c2s", self.client, self.server), daemon=True),
            threading.Thread(target=self.pump, args=("s2c", self.server, self.client), daemon=True),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.write({"type": "end", "t": round(time.monotonic() - self.started, 6), "frames": self.seq,
                    "closed_by": self.closed_by, "errors": self.errors, "encryption": self.encryption})
        self.out.close()
        self.client.close()
        self.server.close()
        if self.seq == 0:
            os.remove(self.path)
            return
        print(f"proxy: wrote {self.seq} frames to {self.path}", file=sys.stderr, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--listen", default="0.0.0.0:25565")
    parser.add_argument("--upstream", required=True, help="host:port of the server")
    parser.add_argument("--label", required=True, help="server name, used as the trace folder name")
    parser.add_argument("--trace-dir", default=os.path.expanduser("~/.cache/coagulate/traces"))
    parser.add_argument("--packets-json")
    parser.add_argument("--session-url", default=online.DEFAULT_SESSION_URL,
                        help="session service for online mode (default: $JOINKIT_SESSION_URL or http://mocksession:8080)")
    args = parser.parse_args()

    names = load_packet_names(args.packets_json)
    if not names:
        print("proxy: packets.json not found; packet names will be unknown", file=sys.stderr)
    folder = os.path.join(args.trace_dir, args.label)
    os.makedirs(folder, exist_ok=True)
    host, _, port = args.listen.rpartition(":")
    up_host, _, up_port = args.upstream.rpartition(":")

    listener = socket.create_server((host, int(port)), reuse_port=False)
    print(f"proxy: {args.listen} -> {args.upstream}, traces in {folder}", file=sys.stderr, flush=True)
    counter = 0
    while True:
        client, peer = listener.accept()
        counter += 1
        try:
            server = socket.create_connection((up_host, int(up_port)), timeout=10)
            server.settimeout(None)
        except OSError as error:
            print(f"proxy: upstream connection failed: {error}", file=sys.stderr, flush=True)
            client.close()
            continue
        for sock in (client, server):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        path = os.path.join(folder, f"{stamp}-{counter}.jsonl")
        session = Session(client, server, path, args.label, names, peer, args.session_url)
        threading.Thread(target=session.run, daemon=True).start()


if __name__ == "__main__":
    main()
