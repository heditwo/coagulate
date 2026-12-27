#!/usr/bin/env python3
"""Robustness probe for Coagulate: RCON quirks, bad input, legacy ping, wrong protocol refusal. Standard library only."""

import argparse
import json
import socket
import struct
import sys
import time

from harness.probe.probe import Rcon, decode_varint, encode_varint, frame, mc_string, read_frame, server_list_ping


def handshake(host: str, port: int, intent: int, protocol: int = 779) -> bytes:
    return frame(0x00, encode_varint(protocol) + mc_string(host) + struct.pack(">H", port) + encode_varint(intent))


def closed_by_server(sock: socket.socket) -> bool:
    try:
        return sock.recv(64) == b""
    except ConnectionResetError:
        return True


def check(host: str, port: int, rcon_port: int, password: str) -> dict:
    results: dict = {}

    rcon = Rcon(host, rcon_port)
    try:
        rcon.send(Rcon.LOGIN, "not-the-password")
        results["rcon_bad_password_id"] = rcon.receive()[0] == -1
        rcon.send(Rcon.COMMAND, "seed")
        results["rcon_command_before_login_id"] = rcon.receive()[0] == -1
        rcon.login(password)
        request_id = rcon.send(200, "")
        results["rcon_unknown_type"] = rcon.receive() == (request_id, 0, "Unknown request c8")
        first = rcon.send(Rcon.COMMAND, "seed")
        second = rcon.send(Rcon.COMMAND, "list")
        results["rcon_pipelined_order"] = [rcon.receive()[0], rcon.receive()[0]] == [first, second]
        results["rcon_unknown_command"] = rcon.command("foo") == "Unknown or incomplete command. See below for errorfoo<--[HERE]"
    finally:
        rcon.close()

    with socket.create_connection((host, port), timeout=5) as sock:
        sock.sendall(b"\xff\xff\xff\xff\xff")
        results["bad_length_prefix_closes"] = closed_by_server(sock)

    with socket.create_connection((host, port), timeout=5) as sock:
        sock.sendall(frame(0x05, b""))
        results["bad_handshake_closes"] = closed_by_server(sock)

    with socket.create_connection((host, port), timeout=5) as sock:
        sock.sendall(b"\xfe\x01\xfa")
        reply = sock.recv(4096)
        fields = reply[3:].decode("utf-16-be").split("\x00")
        results["legacy_ping"] = reply[:1] == b"\xff" and fields[:3] == ["\xa71", "127", "26.4.1"]

    with socket.create_connection((host, port), timeout=5) as sock:
        # Vanilla 26.4.1 refuses another protocol version with this exact reason.
        sock.sendall(handshake(host, port, 2, protocol=778) + frame(0x00, mc_string("Steve") + bytes(16)))
        packet_id, payload = read_frame(sock)
        length, offset = decode_varint(payload, 0)
        reason = json.loads(payload[offset:offset + length])
        results["login_wrong_protocol"] = packet_id == 0x00 and reason == {
            "translate": "multiplayer.disconnect.incompatible", "with": ["26.4.1"]}

    with socket.create_connection((host, port), timeout=5) as sock:
        data = handshake(host, port, 1) + frame(0x00, b"")
        for i in range(len(data)):
            sock.sendall(data[i:i + 1])
            time.sleep(0.002)
        packet_id, _ = read_frame(sock)
        results["fragmented_status"] = packet_id == 0x00

    results["status_after_abuse"] = server_list_ping(host, port, 779)["status"]["version"]["protocol"] == 779
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target")
    parser.add_argument("--port", type=int, default=25565)
    parser.add_argument("--rcon-port", type=int, default=25575)
    parser.add_argument("--rcon-password-file", required=True)
    args = parser.parse_args()
    with open(args.rcon_password_file) as secret:
        password = secret.read().strip()
    try:
        results = check(args.target, args.port, args.rcon_port, password)
        errors = [name for name, ok in results.items() if not ok]
    except Exception as error:
        results, errors = {}, [f"{type(error).__name__}: {error}"]
    print(json.dumps({"target": args.target, "edges": results, "errors": errors}, indent=2, sort_keys=True))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()