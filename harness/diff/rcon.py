"""RCON command channel for the differential runner and real client."""

import socket
import struct
import time

RCON_CONNECT_WAIT = 60.0
SAVE_REPLY_TIMEOUT = 120.0
# forceload add generates the chunks before it replies; a loaded lab took more than 15 s (#7073).
FORCELOAD_REPLY_TIMEOUT = 60.0
# Vanilla splits replies at 4096 Java UTF-16 code units. Each unit needs at most three UTF-8 bytes.
CHUNK_UNITS = 4096
MAX_REPLY_LENGTH = 10 + CHUNK_UNITS * 3
MAX_REPLY_UNITS = 1 << 20


class Rcon:
    def __init__(self, host: str, port: int, password: str, *, timeout=15):
        deadline = time.monotonic() + RCON_CONNECT_WAIT
        while True:
            try:
                self.sock = socket.create_connection((host, port), timeout=timeout)
                break
            except ConnectionRefusedError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1)
        self.next_id = 1
        self.broken = ""
        try:
            sent = self._send(3, password)
            reply, message = self._receive(2)
            if reply == -1:
                raise PermissionError("RCON authentication failed")
            if reply != sent or message:
                raise ConnectionError("invalid RCON login response")
        except OSError:
            self.sock.close()
            raise

    def _send(self, kind: int, text: str) -> int:
        request_id = self.next_id
        self.next_id += 1
        body = struct.pack("<ii", request_id, kind) + text.encode() + b"\x00\x00"
        self.sock.sendall(struct.pack("<i", len(body)) + body)
        return request_id

    def _read(self, count: int) -> bytes:
        data = bytearray()
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
            if not chunk:
                raise ConnectionError("RCON connection closed")
            data.extend(chunk)
        return bytes(data)

    def _receive(self, expected_kind=0) -> tuple[int, str]:
        length, = struct.unpack("<i", self._read(4))
        if not 10 <= length <= MAX_REPLY_LENGTH:
            raise ConnectionError(f"invalid RCON length {length}")
        body = self._read(length)
        request_id, kind = struct.unpack_from("<ii", body)
        if kind != expected_kind or body[-2:] != b"\x00\x00":
            raise ConnectionError("invalid RCON reply type or terminator")
        try:
            return request_id, body[8:-2].decode("utf-8")
        except UnicodeDecodeError as error:
            raise ConnectionError("invalid RCON reply text") from error

    def _reply(self, request_id):
        marker = None
        parts = []
        total = 0
        while True:
            reply_id, body = self._receive()
            if reply_id == marker:
                if body != "Unknown request c8":
                    raise ConnectionError("invalid RCON end marker")
                return "".join(parts)
            if reply_id != request_id:
                raise ConnectionError(f"RCON reply {reply_id} does not answer request {request_id}")
            units = len(body.encode("utf-16-le")) // 2
            total += units
            if (units > CHUNK_UNITS or total > MAX_REPLY_UNITS
                    or parts and (not units or (total - units) % CHUNK_UNITS)):
                raise ConnectionError("invalid RCON response chunk")
            if marker is None:
                if units < CHUNK_UNITS:
                    return body
                # A full frame can be the last one. A distinct reply marks the end without running a game command.
                marker = self._send(200, "")
            parts.append(body)

    def command(self, text: str) -> str:
        if self.broken:
            raise ConnectionError(f"RCON connection unusable: {self.broken}")
        try:
            request_id = self._send(2, text)
            slow = (SAVE_REPLY_TIMEOUT if text == "save-all flush"
                    else FORCELOAD_REPLY_TIMEOUT if "forceload add " in text else None)
            if slow is not None:
                timeout = self.sock.gettimeout()
                self.sock.settimeout(slow)
                try:
                    return self._reply(request_id)
                finally:
                    self.sock.settimeout(timeout)
            return self._reply(request_id)
        except OSError as error:
            # A timeout may leave a partial frame or an unread reply in the stream.
            self.broken = f"{type(error).__name__}: {error}"
            raise
