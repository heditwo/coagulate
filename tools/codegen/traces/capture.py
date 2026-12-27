#!/usr/bin/env python3
"""Join a vanilla server in offline mode and record every packet body to JSONL.

The output is Mojang-derived: it goes to ~/.cache/coagulate/traces/codegen/, never into Git.
Each line: {"state", "direction", "id", "name", "body"} where body is hex (no packet id, no frame).
"""

import argparse
import hashlib
import json
import os
import socket
import struct
import time
import zlib


def varint(n):
    n &= 0xFFFFFFFF
    out = bytearray()
    while True:
        if n < 0x80:
            out.append(n)
            return bytes(out)
        out.append((n & 0x7F) | 0x80)
        n >>= 7


def read_varint_from(data, pos):
    value, shift = 0, 0
    while True:
        b = data[pos]
        pos += 1
        value |= (b & 0x7F) << shift
        if b < 0x80:
            return value, pos
        shift += 7
        if shift > 28:
            raise ValueError("VarInt too long")


def string(s):
    b = s.encode("utf-8")
    return varint(len(b)) + b


def offline_uuid(name):
    h = bytearray(hashlib.md5(("OfflinePlayer:" + name).encode()).digest())
    h[6] = (h[6] & 0x0F) | 0x30
    h[8] = (h[8] & 0x3F) | 0x80
    return bytes(h)


class Conn:
    def __init__(self, host, port, ids):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.buf = bytearray()
        self.threshold = -1
        self.ids = ids

    def recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def read_frame(self):
        value, shift = 0, 0
        while True:
            b = self.recv_exact(1)[0]
            value |= (b & 0x7F) << shift
            if b < 0x80:
                break
            shift += 7
        data = self.recv_exact(value)
        if self.threshold >= 0:
            size, pos = read_varint_from(data, 0)
            data = zlib.decompress(data[pos:]) if size else data[pos:]
        pid, pos = read_varint_from(data, 0)
        return pid, data[pos:]

    def send(self, state, name, body):
        pid = self.ids[state]["serverbound"]["minecraft:" + name]
        data = varint(pid) + body
        if self.threshold >= 0:
            data = varint(0) + data
        self.sock.sendall(varint(len(data)) + data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=25599)
    ap.add_argument("--name", default="Codegen0")
    ap.add_argument("--known-packs", choices=["core", "empty"], default="core")
    ap.add_argument("--core-version", default="26.4.1")
    ap.add_argument("--play-seconds", type=float, default=3.0)
    ap.add_argument("--packets", default=os.path.expanduser(
        "~/.cache/coagulate/datagen/26.4.1/generated/reports/packets.json"))
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    report = json.load(open(args.packets))
    ids = {s: {d: {k: v["protocol_id"] for k, v in g.items()} for d, g in dirs.items()} for s, dirs in report.items()}
    names = {s: {d: {v: k for k, v in g.items()} for d, g in dirs.items()} for s, dirs in ids.items()}
    c = Conn(args.host, args.port, ids)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    log = open(args.out, "w")

    def record(state, direction, pid, body):
        log.write(json.dumps({"state": state, "direction": direction, "id": pid,
                              "name": names[state][direction].get(pid, "?"), "body": body.hex()}) + "\n")

    def send(state, name, body):
        record(state, "serverbound", ids[state]["serverbound"]["minecraft:" + name], body)
        c.send(state, name, body)

    send("handshake", "intention", varint(779) + string(args.host) + struct.pack(">H", args.port) + varint(2))
    send("login", "hello", string(args.name) + offline_uuid(args.name))
    state = "login"
    deadline = None
    while True:
        if deadline is not None and time.monotonic() > deadline:
            break
        try:
            pid, body = c.read_frame()
        except (socket.timeout, ConnectionError):
            break
        record(state, "clientbound", pid, body)
        name = names[state]["clientbound"].get(pid)
        if state == "login":
            if name == "minecraft:login_compression":
                c.threshold = read_varint_from(body, 0)[0]
            elif name == "minecraft:login_finished":
                send("login", "login_acknowledged", b"")
                state = "configuration"
            elif name == "minecraft:login_disconnect":
                break
        elif state == "configuration":
            if name == "minecraft:select_known_packs":
                packs = b"" if args.known_packs == "empty" else (
                    string("minecraft") + string("core") + string(args.core_version))
                send("configuration", "select_known_packs", varint(0 if args.known_packs == "empty" else 1) + packs)
            elif name == "minecraft:keep_alive":
                send("configuration", "keep_alive", body)
            elif name == "minecraft:ping":
                send("configuration", "pong", body)
            elif name == "minecraft:finish_configuration":
                send("configuration", "finish_configuration", b"")
                state = "play"
                deadline = time.monotonic() + args.play_seconds
            elif name == "minecraft:disconnect":
                break
        elif state == "play":
            if name == "minecraft:keep_alive":
                send("play", "keep_alive", body)
            elif name == "minecraft:disconnect":
                break
    log.close()
    c.sock.close()


if __name__ == "__main__":
    main()