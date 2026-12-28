"""A test client that other programs control: join, then act while a thread answers the server.

The scenario runner uses one Bot per player. Standard library only.
"""

import random
import socket
import struct
import threading
import time
from types import SimpleNamespace

from harness.joinkit.client import Client, Failure
from harness.joinkit.wire import DecodeError, barrier_marker, encode_string, encode_varint, read_raw_frame


def pack_position(x: int, y: int, z: int) -> bytes:
    return struct.pack(">Q", ((x & 0x3FFFFFF) << 38) | ((z & 0x3FFFFFF) << 12) | (y & 0xFFF))


class BotError(Exception):
    pass


class Bot(Client):
    def __init__(self, host: str, port: int, username: str, label: str = "", view_distance: int = 4,
                 timeout: float = 60.0, address: str | None = None, session_url: str | None = None,
                 chat_session: bool = True):
        # address: the server address in the handshake. The scenario runner sends the same one to every
        # server, so that the handshake does not differ only because the proxy host names differ.
        args = SimpleNamespace(host=host, port=port, username=username, stay=0.0, timeout=timeout, address=address,
                               view_distance=view_distance, label=label, mod_list=True, known_packs="echo",
                               sequence=False, session_url=session_url, chat_session=chat_session)
        super().__init__(args)
        self.world.keep_blocks = True
        self.send_lock = threading.Lock()
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None
        self.local_port: int | None = None
        self.pongs: set = set()
        self.markers: set = set()
        self.awaited: int | None = None
        self.stray_markers: list = []
        self.barrier_rcon = None
        self.pong_arrived = threading.Condition()

    def send_raw(self, packet_id: int, name: str, payload: bytes = b"") -> None:
        # Client.send goes through here too, so every packet takes the lock exactly once.
        with self.send_lock:
            super().send_raw(packet_id, name, payload)

    def join(self) -> None:
        """Connects and returns when the player has spawned. Raises BotError if it does not."""
        deadline = time.monotonic() + self.args.timeout
        try:
            self.connect()
            self.local_port = self.sock.getsockname()[1]
            self.handshake()
            while self.spawned_at is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise Failure(f"timeout: no spawn after {self.args.timeout} s (state {self.state})")
                self.sock.settimeout(min(remaining, 1.0))
                try:
                    _, frame = read_raw_frame(self.sock)
                except socket.timeout:
                    continue
                self.receive(frame)
        except EOFError:
            self.closed_by_server = True
            self.errors.append(f"server closed the connection in state {self.state}")
        except (Failure, DecodeError, OSError) as error:
            self.errors.append(f"{type(error).__name__}: {error}")
        if self.spawned_at is None or self.errors:
            self.close()
            raise BotError("; ".join(self.errors) or "no spawn")
        self.thread = threading.Thread(target=self._pump, daemon=True)
        self.thread.start()

    def _pump(self) -> None:
        assert self.sock is not None
        self.sock.settimeout(0.2)
        try:
            while not self.stopping.is_set():
                try:
                    _, frame = read_raw_frame(self.sock)
                except socket.timeout:
                    continue
                self.receive(frame)
        except EOFError:
            if not self.stopping.is_set():
                self.closed_by_server = True
                if self.disconnect_reason is None:
                    self.errors.append(f"server closed the connection in state {self.state}")
        except (Failure, DecodeError, OSError) as error:
            if not self.stopping.is_set():
                self.errors.append(f"{type(error).__name__}: {error}")

    def alive(self) -> bool:
        return self.thread is not None and self.thread.is_alive() and not self.errors

    def move(self, x: float, y: float, z: float, yaw: float | None = None, pitch: float | None = None,
             on_ground: bool = True) -> None:
        old = self.position or (0.0, 0.0, 0.0, 0.0, 0.0)
        yaw = old[3] if yaw is None else yaw
        pitch = old[4] if pitch is None else pitch
        self.send("move_player_pos_rot", struct.pack(">dddffB", x, y, z, yaw, pitch, 1 if on_ground else 0))
        # Vanilla 26.4.1 accepts one position per client tick and kicks for a second one
        # (invalid_player_movement) until Client Tick End arrives, as the vanilla client sends each tick.
        self.send("client_tick_end")
        self.position = (x, y, z, yaw, pitch)

    def next_sequence(self) -> int:
        self.sequence_number = getattr(self, "sequence_number", 0) + 1
        return self.sequence_number

    def dig(self, x: int, y: int, z: int, face: int = 1, action: int = 0) -> None:
        """Player Action (26.4.1 order): 0 start digging (breaks at once in creative), 1 change direction,
        2 abort, 3 stop (finish) digging."""
        self.send("player_action", encode_varint(action) + pack_position(x, y, z) + bytes([face])
                  + encode_varint(self.next_sequence()))
        self.send("client_tick_end")

    def hold(self, item_id: int, count: int = 1, slot: int = 0, name: str | None = None) -> None:
        """Creative mode: puts an item stack into a hotbar slot and selects it. name adds a
        minecraft:custom_name component (data component type 6, a text component as network NBT)."""
        if name is None:
            patch = encode_varint(0) + encode_varint(0)
        else:
            raw = name.encode()
            value = b"\x08" + struct.pack(">H", len(raw)) + raw
            patch = encode_varint(1) + encode_varint(0) + encode_varint(6) + encode_varint(len(value)) + value
        stack = encode_varint(count) + encode_varint(item_id) + patch
        self.send("set_creative_mode_slot", struct.pack(">h", 36 + slot) + stack)
        self.send("set_carried_item", struct.pack(">h", slot))

    def chat(self, text: str) -> None:
        """Unsigned chat (offline mode): no signature, no acknowledged messages, checksum 0."""
        # Timestamp and salt come from the text, so that both servers get exactly the same packet (the
        # server echoes the timestamp in player_chat).
        salt = random.Random(text).getrandbits(63)
        timestamp = 1798000000000 + random.Random(text + "t").randrange(10 ** 9)
        self.send("chat", encode_string(text) + struct.pack(">qq", timestamp, salt) + b"\x00"
                  + encode_varint(0) + bytes(3) + b"\x00")

    def command(self, text: str) -> None:
        """Unsigned chat command, without the slash."""
        self.send("chat_command", encode_string(text.lstrip("/")))

    def suggest(self, text: str, request_id: int = 1) -> None:
        self.send("command_suggestion", encode_varint(request_id) + encode_string(text))

    def use_item(self, hand: int = 0) -> None:
        old = self.position or (0, 0, 0, 0.0, 0.0)
        self.send("use_item", encode_varint(hand) + encode_varint(self.next_sequence()) + struct.pack(">ff", old[3], old[4]))
        self.send("client_tick_end")

    def close_container(self, container_id: int) -> None:
        self.send("container_close", encode_varint(container_id))

    def nearest_entity(self, type_id: int):
        x, y, z = (self.position or (0, 0, 0))[:3]
        found = [(sum((a - b) ** 2 for a, b in zip(pos, (x, y, z))), eid)
                 for eid, (kind, pos) in self.world.entities.items() if kind == type_id]
        return min(found)[1] if found else None

    def interact(self, entity_id: int, hand: int = 0) -> None:
        self.send("interact", encode_varint(entity_id) + encode_varint(hand) + b"\x00" + b"\x00")
        self.send("client_tick_end")

    def attack(self, entity_id: int) -> None:
        self.send("attack", encode_varint(entity_id))
        self.send("punch")
        self.send("client_tick_end")

    def sign(self, x: int, y: int, z: int, lines: list, front: bool = True) -> None:
        body = pack_position(x, y, z) + b"".join(encode_string(line) for line in (lines + ["", "", "", ""])[:4])
        self.send("sign_update", body + encode_varint(0 if front else 1))

    def respawn(self) -> None:
        self.send("client_command", encode_varint(0))

    def client_command(self, action: int) -> None:
        """Client Command: 0 perform respawn, 1 request statistics, 2 request game rule values."""
        self.send("client_command", encode_varint(action))

    def ping_request(self, value: int) -> None:
        self.send("ping_request", struct.pack(">q", value))

    def on_play_pong_response(self, value: int) -> None:
        with self.pong_arrived:
            self.pongs.add(value)
            self.pong_arrived.notify_all()

    def on_play_system_chat(self, _) -> None:
        marker = barrier_marker(self.last_body)
        if marker is None or marker[0] != "harness":
            return
        with self.pong_arrived:
            if marker[1] == self.awaited and marker[1] not in self.markers:
                self.markers.add(marker[1])
            else:
                self.stray_markers.append(marker[1])
            self.pong_arrived.notify_all()

    def sync(self, value: int, timeout: float) -> int | None:
        """Step barrier for this player. With a marker command (barrier_rcon), the server's main thread
        sends 'harness-barrier-<value>' to the player as a chat message in the order of its own work, and
        the bot waits for exactly that message: what the main thread sent to the player before the marker
        has arrived, and a packet of the same tick is on the same side of it in every run (a Pong Response
        comes from the network thread and can pass packets of a tick that ends meanwhile: testsuite #800).
        Only the awaited value counts, once; any other marker (stale, repeated, unasked) fails the step.
        Without a marker command, a Ping Request and its Pong Response. Return the time in nanoseconds
        for the tellraw command and its RCON reply, or None for Ping."""
        tellraw_ns = None
        if self.barrier_rcon is not None:
            with self.pong_arrived:
                self.awaited = value
                self.markers.discard(value)
            started = time.monotonic_ns()
            self.barrier_rcon.command(f'tellraw {self.args.username} "harness-barrier-{value}"')
            tellraw_ns = time.monotonic_ns() - started
            arrived, what = self.markers, "barrier message"
        else:
            self.ping_request(value)
            arrived, what = self.pongs, "Pong Response"
        deadline = time.monotonic() + timeout
        with self.pong_arrived:
            try:
                while value not in arrived:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not self.alive():
                        raise BotError(f"no {what} {value} within {timeout} s")
                    self.pong_arrived.wait(min(remaining, 0.2))
                if self.stray_markers:
                    raise BotError(f"unexpected barrier messages {self.stray_markers} while waiting for {value}")
            finally:
                self.awaited = None
                arrived.discard(value)
        return tellraw_ns

    def click(self, window: int, slot: int, button: int, mode: int) -> None:
        """Container Click with the state ID the server sent last. The client sends no predicted slots and no
        predicted cursor, so the server answers with the changed slots (the same input for both servers)."""
        state = self.world.containers.get(window, {}).get("state", 0)
        self.send("container_click", encode_varint(window) + encode_varint(state) + struct.pack(">hb", slot, button)
                  + encode_varint(mode) + encode_varint(0) + b"\x00")

    def player_action(self, action: int) -> None:
        """Player Action without a block: 4 drop all, 5 drop item, 6 release use item, 8 swap hands."""
        self.send("player_action", encode_varint(action) + pack_position(0, 0, 0) + bytes([0])
                  + encode_varint(0))
        self.send("client_tick_end")

    def fall(self, height: float) -> None:
        """Falls from the current position by height blocks with vanilla gravity, one position per tick."""
        x, y, z, yaw, pitch = self.position or (0, 0, 0, 0.0, 0.0)
        target, vy = y - height, 0.0
        while y > target:
            vy = (vy - 0.08) * 0.98
            y = max(target, y + vy)
            self.send("move_player_pos_rot", struct.pack(">dddffB", x, y, z, yaw, pitch, 1 if y <= target else 0))
            self.send("client_tick_end")
            time.sleep(0.05)
        self.position = (x, y, z, yaw, pitch)

    def select(self, slot: int) -> None:
        self.send("set_carried_item", struct.pack(">h", slot))

    def punch(self) -> None:
        """Punch (26.4.1 serverbound 0x2E, no fields): the arm swing of a left click."""
        self.send("punch")

    def use_on(self, x: int, y: int, z: int, face: int = 1, cursor=(0.5, 1.0, 0.5)) -> None:
        """Use Item On (for example place a block) against the face of the block at x, y, z."""
        self.send("use_item_on", encode_varint(0) + pack_position(x, y, z) + encode_varint(face)
                  + struct.pack(">fff??", *cursor, False, False) + encode_varint(self.next_sequence()))
        self.send("client_tick_end")

    def close(self) -> None:
        self.stopping.set()
        if self.thread is not None and self.thread is not threading.current_thread():
            self.thread.join(2)
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
