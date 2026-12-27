#!/usr/bin/env python3
"""Black-box probe: Server List Ping (status) and RCON. Standard library only."""

import argparse
import json
import socket
import struct
import sys
import time

SEGMENT_BITS = 0x7F
CONTINUE_BIT = 0x80


def encode_varint(value: int) -> bytes:
    value &= 0xFFFFFFFF
    out = bytearray()
    while True:
        if value & ~SEGMENT_BITS == 0:
            out.append(value)
            return bytes(out)
        out.append((value & SEGMENT_BITS) | CONTINUE_BIT)
        value >>= 7


def read_exact(sock: socket.socket, count: int) -> bytes:
    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("connection closed early")
        data.extend(chunk)
    return bytes(data)


def read_varint(sock: socket.socket) -> int:
    value = 0
    for position in range(5):
        byte = read_exact(sock, 1)[0]
        value |= (byte & SEGMENT_BITS) << (7 * position)
        if not byte & CONTINUE_BIT:
            return value - (1 << 32) if value & 0x80000000 else value
    raise ValueError("VarInt is too big")


def decode_varint(data: bytes, offset: int) -> tuple[int, int]:
    value = 0
    for position in range(5):
        byte = data[offset]
        offset += 1
        value |= (byte & SEGMENT_BITS) << (7 * position)
        if not byte & CONTINUE_BIT:
            return value, offset
    raise ValueError("VarInt is too big")


def frame(packet_id: int, payload: bytes) -> bytes:
    body = encode_varint(packet_id) + payload
    return encode_varint(len(body)) + body


def read_frame(sock: socket.socket) -> tuple[int, bytes]:
    length = read_varint(sock)
    body = read_exact(sock, length)
    packet_id, offset = decode_varint(body, 0)
    return packet_id, body[offset:]


def mc_string(text: str) -> bytes:
    raw = text.encode()
    return encode_varint(len(raw)) + raw


def server_list_ping(host: str, port: int, protocol: int) -> dict:
    with socket.create_connection((host, port), timeout=10) as sock:
        handshake = encode_varint(protocol) + mc_string(host) + struct.pack(">H", port) + encode_varint(1)
        sock.sendall(frame(0x00, handshake) + frame(0x00, b""))
        packet_id, payload = read_frame(sock)
        if packet_id != 0x00:
            raise ValueError(f"expected status response 0x00, got {packet_id:#x}")
        length, offset = decode_varint(payload, 0)
        status = json.loads(payload[offset:offset + length])

        token = int(time.time() * 1000)
        started = time.perf_counter()
        sock.sendall(frame(0x01, struct.pack(">q", token)))
        packet_id, payload = read_frame(sock)
        rtt_ms = (time.perf_counter() - started) * 1000
        if packet_id != 0x01 or struct.unpack(">q", payload)[0] != token:
            raise ValueError("pong does not match ping")
        return {"status": status, "ping_rtt_ms": round(rtt_ms, 2)}


class Rcon:
    LOGIN, COMMAND, RESPONSE = 3, 2, 0

    def __init__(self, host: str, port: int):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.next_id = 1

    def close(self) -> None:
        self.sock.close()

    def send(self, kind: int, payload: str) -> int:
        request_id = self.next_id
        self.next_id += 1
        body = struct.pack("<ii", request_id, kind) + payload.encode() + b"\x00\x00"
        self.sock.sendall(struct.pack("<i", len(body)) + body)
        return request_id

    def receive(self) -> tuple[int, int, str]:
        (length,) = struct.unpack("<i", read_exact(self.sock, 4))
        body = read_exact(self.sock, length)
        request_id, kind = struct.unpack("<ii", body[:8])
        return request_id, kind, body[8:-2].decode()

    def login(self, password: str) -> None:
        self.send(self.LOGIN, password)
        request_id, _, _ = self.receive()
        if request_id == -1:
            raise PermissionError("RCON authentication failed")

    def command(self, text: str) -> str:
        self.send(self.COMMAND, text)
        _, _, payload = self.receive()
        return payload


def probe(host: str, args: argparse.Namespace, password: str) -> tuple[dict, list[str]]:
    errors: list[str] = []
    report: dict = {"target": host}

    slp = server_list_ping(host, args.port, args.expect_protocol)
    report["slp"] = slp
    version = slp["status"].get("version", {})
    if args.expect_version and version.get("name") != args.expect_version:
        errors.append(f"version name {version.get('name')!r} != {args.expect_version!r}")
    if args.expect_protocol and version.get("protocol") != args.expect_protocol:
        errors.append(f"protocol {version.get('protocol')!r} != {args.expect_protocol!r}")

    rcon = Rcon(host, args.rcon_port)
    try:
        rcon.login(password)
        report["rcon"] = {command: rcon.command(command) for command in args.commands}
    finally:
        rcon.close()
    return report, errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets", nargs="+")
    parser.add_argument("--port", type=int, default=25565)
    parser.add_argument("--rcon-port", type=int, default=25575)
    parser.add_argument("--rcon-password-file", required=True)
    parser.add_argument("--expect-version")
    parser.add_argument("--expect-protocol", type=int, default=779)
    parser.add_argument("--command", dest="commands", action="append", default=None)
    args = parser.parse_args()
    args.commands = args.commands or ["seed", "list", "time query gametime"]

    with open(args.rcon_password_file) as secret:
        password = secret.read().strip()

    failed = False
    for target in args.targets:
        try:
            report, errors = probe(target, args, password)
        except Exception as error:
            report, errors = {"target": target}, [f"{type(error).__name__}: {error}"]
        report["errors"] = errors
        failed = failed or bool(errors)
        print(json.dumps(report, indent=2, sort_keys=True))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()