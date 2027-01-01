#!/usr/bin/env python3
"""Runs one scenario against one server and writes what it saw. Standard library only.

It runs in the lab (container "diff-runner"): players connect through the recording proxy of the
server, RCON goes to the server directly. Output: <out>/result.json with one record per step.
The comparison (compare_runs.py) reads the results of both servers.

Step kinds (one key per step, plus optional "expect", "settle" and "note"):
  {"rcon": "setblock 0 -60 0 minecraft:stone"}       RCON command; its output is an observation
  {"join": "Alice"}                                   a player joins and waits until it has spawned
  {"leave": "Alice"}                                  settles 3 s by default, for vanilla's unload saves
  {"move": ["Alice", x, y, z]} or ["Alice", x, y, z, yaw, pitch]
  {"sleep": 0.5}                                      wall-clock wait in seconds
  {"freeze_at": 1200}                                 freeze and sprint to an exact game time
  {"wait_until": ["execute if entity ...", "Test passed. Count: 1", 10]}
                                                      repeat an RCON command until it gives the reply or the
                                                      time in seconds ends; the output is the last reply
  {"wait_ticks": 20}                                  wait 20 ticks (50 ms each) of wall-clock time
  {"client_block": ["Alice", x, y, z]}                block state that the client of Alice sees
  {"dig": ["Alice", x, y, z]} or [..., action]        Player Action (0 start digging, instant in creative; 3 stop = finish)
  {"place": ["Alice", "minecraft:stone", x, y, z]}    creative: hold the item, then Use Item On the top face of x, y, z
  {"hold": ["Alice", "minecraft:diamond_sword", slot, "Name"]}  creative: item (optional custom name) in a hotbar slot
  {"punch": "Alice"}                                  arm swing (Punch)
  {"slot": ["Alice", 0..8]}                           Set Carried Item (select a hotbar slot)
  {"use_on": ["Alice", x, y, z]}                      Use Item On the top face of x, y, z with the held item
  {"chat": ["Alice", "hello"]}                        unsigned chat message
  {"command": ["Alice", "say hi"]}                    chat command (without slash)
  {"suggest": ["Alice", "/gamerule "]}                command suggestion request (tab completion)
  {"use_item": "Alice"}                               Use Item with the main hand (book, map, food, ...)
  {"close": ["Alice", container id]}                 Container Close
  {"interact": ["Alice", "minecraft:villager"]}       interact with the nearest entity of that type
  {"attack": ["Alice", "minecraft:pig"]}              attack the nearest entity of that type
  {"send": ["Alice", "entity_tag_query", [["varint", 7], ["varint", "$entity:minecraft:horse"]]]}
                                                      any serverbound packet of the current state, field by
                                                      field: varint bool byte ubyte short int long float double
                                                      string position ([x, y, z]) uuid hex; "$self" is the
                                                      player's entity id, "$entity:<type>" the nearest entity
  {"sign": ["Alice", x, y, z, ["line 1", ...]]}       Sign Update (front text)
  {"respawn": "Alice"}                                Client Command perform respawn
  {"client_command": ["Alice", 1]}                    Client Command (1 statistics, 2 game rule values)
  {"ping_request": ["Alice", 12345]}                  Ping Request (the server answers Pong Response)
  {"click": ["Alice", window, slot, button, mode]}    Container Click; window 0 = inventory, "open" = the open menu;
                                                      mode 0 pickup, 1 quick move (shift), 2 swap (button = hotbar key),
                                                      3 clone, 4 throw, 5 quick craft (drag), 6 pickup all
  {"drop": ["Alice", "item" | "all"]}                 drop the held item (Q) or the stack (Ctrl+Q)
  {"swap_hands": "Alice"} / {"release_use": "Alice"}  swap main and off hand (F) / release the use key
  {"fall": ["Alice", 5]}                              fall 5 blocks with vanilla gravity, one position per tick
  {"client": ["Alice", "position" | "game_mode" | "chunks" | "dimension"]}
  {"save": true}                                      save-all flush; the host copies the world after the run
"expect" is a string that the normalised output must be equal to, on every server.
"""

import argparse
import json
import os
import sys
import time

from harness.joinkit import decoders
from harness.joinkit.bot import Bot, BotError
from harness.diff import plan
from harness.diff.rcon import Rcon

DEFAULT_SETTLE = 0.3
STEP_MARGIN = 40
# After a join, the server keeps sending chunks; wait for them, so that the next step's window and
# the chunk count do not depend on load speed.
JOIN_SETTLE = 2.0
# Vanilla schedules the unload saves of a departed player's chunks within 0.3 to 1.3 s of the leave, also
# while frozen, and writes them until about 2.8 s; a save before that keeps the old copies (light #7101).
LEAVE_SETTLE = 3.0
BARRIER_PING = plan.BARRIER_PING
# A default-world join sends hundreds of chunks through the recording proxy first (about 5 s per batch of 25
# on the lab machine; run 20261227T150453Z default-join: no Pong within 15 s in all four vanilla lanes), and
# the Pong comes after them on the same connection.
BARRIER_TIMEOUT = 120.0

_REGISTRIES: dict | None = None


def registry_id(registry: str, name: str) -> int:
    global _REGISTRIES
    if _REGISTRIES is None:
        with open(os.environ.get("COAGULATE_REGISTRIES_JSON", "/reports/registries.json")) as handle:
            _REGISTRIES = json.load(handle)
    return _REGISTRIES[registry]["entries"][name]["protocol_id"]


_PACKETS: dict | None = None


def serverbound_id(state: str, name: str) -> int:
    """Packet id of a serverbound packet from vanilla's packets report (the reports folder of the lab)."""
    global _PACKETS
    if _PACKETS is None:
        folder = os.path.dirname(os.environ.get("COAGULATE_REGISTRIES_JSON", "/reports/registries.json"))
        with open(os.path.join(folder, "packets.json")) as handle:
            _PACKETS = json.load(handle)
    return _PACKETS[state]["serverbound"][f"minecraft:{name}"]["protocol_id"]


def encode_field(kind: str, value) -> bytes:
    """One field of a 'send' step (see the module docstring)."""
    import struct
    from harness.joinkit.bot import pack_position
    from harness.joinkit.wire import encode_string, encode_varint
    simple = {"bool": ">?", "byte": ">b", "ubyte": ">B", "short": ">h", "int": ">i", "long": ">q", "float": ">f",
              "double": ">d"}
    if kind in simple:
        return struct.pack(simple[kind], value)
    if kind == "varint":
        return encode_varint(value)
    if kind == "string":
        return encode_string(value)
    if kind == "position":
        return pack_position(*value)
    if kind == "uuid":
        import uuid
        return uuid.UUID(value).bytes
    if kind == "hex":
        return bytes.fromhex(value)
    raise ValueError(f"unknown field type {kind}")


def item_id(name: str) -> int:
    return registry_id("minecraft:item", name)


def register_player(name: str) -> None:
    import urllib.request
    url = os.environ.get("JOINKIT_SESSION_URL", "http://mocksession:8080") + "/mock/players"
    request = urllib.request.Request(url, data=json.dumps([name]).encode(), method="POST",
                                     headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=5).read()
    except OSError:
        pass  # offline profiles do not need the mock


def load_scenario(path: str) -> dict:
    with open(path) as handle:
        scenario = json.load(handle)
    plan.validate_scenario(scenario)
    directory, filename = os.path.split(path)
    default_name = os.path.splitext(filename)[0]
    if filename == "scenario.json" and os.path.dirname(directory) == "/out":
        default_name = os.path.basename(directory)
    scenario.setdefault("name", default_name)
    scenario.setdefault("prelude", plan.PRELUDE)
    return scenario


class Runner:
    def __init__(self, args):
        self.args = args
        with open(args.rcon_password_file) as handle:
            password = handle.read().strip()
        self.rcon = Rcon(args.server, args.rcon_port, password)
        self.bots: dict[str, Bot] = {}
        self.records: list[dict] = []
        self.view_distance = 4

    def run(self, scenario: dict) -> dict:
        self.view_distance = plan.view_distance(scenario)
        started = time.time()
        steps = plan.steps(scenario)
        error = None
        for index, step in enumerate(steps):
            record = {"step": index, "phase": step.get("phase", "steps"), "start": time.time()}
            kind = next(k for k in step if k not in plan.OPTIONS)
            record["kind"], record["input"] = kind, step[kind]
            action_start = time.monotonic_ns()
            try:
                record["output"] = self.do(kind, step[kind])
            except Exception as failure:  # one failing step must not hide the others
                record["output"] = None
                record["error"] = f"{type(failure).__name__}: {failure}"
            action_end = time.monotonic_ns()
            if "expect" in step:
                record["expect"] = step["expect"]
            settle = step.get("settle", JOIN_SETTLE if kind == "join" else LEAVE_SETTLE if kind == "leave"
                              else DEFAULT_SETTLE if self.bots else 0.0)
            if settle:
                time.sleep(settle)
            record["timing_ns"] = {"action": action_end - action_start, "settle": time.monotonic_ns() - action_end}
            if self.bots:
                self.barrier_timing = {}
                try:
                    record["end_game_time"] = self.barrier(index)
                except Exception as failure:  # a step without a known end makes the lane unusable
                    barrier_error = f"barrier: {type(failure).__name__}: {failure}"
                    error = f"{record['error']}; {barrier_error}" if "error" in record else barrier_error
                    record["error"] = error
                record["timing_ns"].update(self.barrier_timing)
            record["end"] = time.time()
            self.records.append(record)
            if "error" in record and (kind == "join" or error or self.rcon.broken):
                error = record["error"]
                break
        bots = {}
        for name, bot in self.bots.items():
            bots[name] = {"local_port": bot.local_port, "errors": bot.errors, "alive": bot.alive(),
                          "disconnect_reason": bot.disconnect_reason, "undecoded": sorted(bot.undecoded)}
            bot.close()
        return {"scenario": scenario["name"], "server": self.args.server, "started": started,
                "finished": time.time(), "steps": self.records, "bots": bots, "error": error}

    def barrier(self, step: int) -> str:
        """Read game time, then wait for each connected player's step marker.

        The reply records the clock at the query. A frozen clock can keep the same value across
        many server ticks. A marker can arrive before the server broadcasts pending changes.
        A failed query or sync leaves the step boundary unknown and raises an exception.
        """
        start = time.monotonic_ns()
        try:
            reply = self.rcon.command("time query gametime")
        finally:
            self.barrier_timing = {"gametime": time.monotonic_ns() - start, "sync": {}}
        if plan.game_time(reply) is None:
            raise ConnectionError(f"the game time query answered {reply!r}")
        for name, bot in sorted(self.bots.items()):
            if bot.alive():
                start = time.monotonic_ns()
                try:
                    tellraw_ns = bot.sync(BARRIER_PING + step, BARRIER_TIMEOUT)
                finally:
                    self.barrier_timing["sync"][name] = time.monotonic_ns() - start
                if tellraw_ns is not None:
                    self.barrier_timing.setdefault("tellraw", {})[name] = tellraw_ns
        return reply

    def bot(self, name: str) -> Bot:
        if name not in self.bots:
            raise KeyError(f"player {name} has not joined")
        return self.bots[name]

    def freeze_at(self, target):
        def require(command, expected):
            reply = self.rcon.command(command)
            if reply != expected:
                raise ValueError(f"{command} answered {reply!r}")

        def clock():
            reply = self.rcon.command("time query gametime")
            current = plan.game_time(reply)
            if current is None:
                raise ValueError(f"the game time query answered {reply!r}")
            if current > target:
                raise ValueError(f"game time {current} is past {target}")
            return current

        require("tick freeze", "The game is frozen")
        delta = target - clock()
        sprinted = 0
        if delta > STEP_MARGIN:
            sprinted = delta - STEP_MARGIN
            # A sprint runs most ticks at full speed; vanilla can run one tick more than asked, so the last
            # STEP_MARGIN ticks are stepped exactly.
            require(f"tick sprint {delta - STEP_MARGIN}", "The game is sprinting")
            deadline = time.monotonic() + 30 + delta * 0.1
            last = clock()
            while True:
                time.sleep(1)
                current = clock()
                if current == last:
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"timed out waiting for the sprint to game time {target}")
                last = current
            # Also a frozen Coagulate sprint whose ticks ran without the level (server #6619).
            stopped = self.rcon.command("tick sprint stop")
            if stopped not in ("Interrupted the current tick sprint", "No tick sprint in progress"):
                raise ValueError(f"tick sprint stop answered {stopped!r}")
            # A sprint restores the frozen state in vanilla; freezing again costs nothing there.
            require("tick freeze", "The game is frozen")
            delta = target - clock()
        if delta:
            require(f"tick step {delta}", f"Stepping {delta} tick(s)")
            # A Coagulate without the sprint deadline fix sleeps 50 ms per sprinted tick before its next tick
            # (#7222); the wait covers that, so the lane is slow but complete.
            deadline = time.monotonic() + 30 + delta * 0.1 + sprinted * 0.06
            while True:
                time.sleep(0.05)
                if clock() == target:
                    break
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"timed out waiting for game time {target}")
            time.sleep(0.2)
            if clock() != target:
                raise ValueError(f"the game did not stay frozen at {target}")
        return plan.frozen_reply(target)

    def wait_until(self, command, reply, seconds):
        # A state that the server reaches by its own wall-clock cadence (players tick while frozen).
        deadline = time.monotonic() + seconds
        while True:
            output = self.rcon.command(command)
            remaining = deadline - time.monotonic()
            if output == reply or remaining <= 0:
                return output
            time.sleep(min(0.05, remaining))
            if time.monotonic() >= deadline:
                return output

    def do(self, kind: str, value):
        if kind == "rcon":
            return self.rcon.command(value)
        if kind == "join":
            # The mock session service must know the name before the server looks it up, or the server
            # keeps a wrong UUID in usercache.json. Vanilla's default server.properties has white-list=true;
            # the whitelist reply is compared too.
            register_player(value)
            whitelist = self.rcon.command(f"whitelist add {value}")
            bot = Bot(self.args.via, self.args.port, value, label=self.args.server, address="localhost",
                      view_distance=self.view_distance)
            bot.barrier_rcon = self.rcon
            self.bots[value] = bot
            bot.join()
            return {"whitelist": whitelist, "spawned": True, "position": list(bot.position[:3]) if bot.position else None}
        if kind == "leave":
            self.bot(value).close()
            return "left"
        if kind == "move":
            self.bot(value[0]).move(*value[1:])
            return "moved"
        if kind == "sleep":
            time.sleep(float(value))
            return None
        if kind == "freeze_at":
            return self.freeze_at(value)
        if kind == "wait_until":
            return self.wait_until(*value)
        if kind == "wait_ticks":
            time.sleep(int(value) * 0.05)
            return None
        if kind == "dig":
            self.bot(value[0]).dig(*value[1:4], action=value[4] if len(value) > 4 else 0)
            return "dug"
        if kind == "place":
            name, item, x, y, z = value
            bot = self.bot(name)
            bot.hold(item_id(item))
            bot.use_on(x, y, z)
            return "placed"
        if kind == "hold":
            name, item, slot = value[:3]
            self.bot(name).hold(item_id(item), slot=slot, name=value[3] if len(value) > 3 else None)
            return "held"
        if kind == "slot":
            self.bot(value[0]).select(value[1])
            return "selected"
        if kind == "use_on":
            self.bot(value[0]).use_on(*value[1:4])
            return "used"
        if kind == "punch":
            self.bot(value).punch()
            return "punched"
        if kind == "chat":
            self.bot(value[0]).chat(value[1])
            return "sent"
        if kind == "command":
            self.bot(value[0]).command(value[1])
            return "sent"
        if kind == "suggest":
            self.bot(value[0]).suggest(value[1])
            return "sent"
        if kind == "use_item":
            self.bot(value).use_item()
            return "used"
        if kind == "close":
            self.bot(value[0]).close_container(value[1])
            return "closed"
        if kind == "send":
            name, packet, fields = value
            bot = self.bot(name)
            payload = b""
            for field_kind, field_value in fields:
                if field_value == "$self":
                    field_value = bot.world.login["entity_id"]
                elif isinstance(field_value, str) and field_value.startswith("$entity:"):
                    entity_type = field_value[len("$entity:"):]
                    field_value = bot.nearest_entity(registry_id("minecraft:entity_type", entity_type))
                    if field_value is None:
                        raise ValueError(f"no {entity_type} seen")
                payload += encode_field(field_kind, field_value)
            bot.send_raw(serverbound_id(bot.state, packet), packet, payload)
            return "sent"
        if kind in ("interact", "attack"):
            bot = self.bot(value[0])
            target = bot.nearest_entity(registry_id("minecraft:entity_type", value[1]))
            if target is None:
                return f"no {value[1]} seen"
            (bot.interact if kind == "interact" else bot.attack)(target)
            return "done"
        if kind == "sign":
            name, x, y, z, lines = value
            self.bot(name).sign(x, y, z, lines)
            return "sent"
        if kind == "click":
            name, window, slot, button, mode = value
            bot = self.bot(name)
            bot.click(bot.world.open_window if window == "open" else window, slot, button, mode)
            return "clicked"
        if kind == "drop":
            self.bot(value[0]).player_action(4 if value[1] == "all" else 5)
            return "dropped"
        if kind == "swap_hands":
            self.bot(value).player_action(8)
            return "swapped"
        if kind == "release_use":
            self.bot(value).player_action(6)
            return "released"
        if kind == "fall":
            self.bot(value[0]).fall(float(value[1]))
            return "fell"
        if kind == "client_command":
            self.bot(value[0]).client_command(value[1])
            return "sent"
        if kind == "ping_request":
            self.bot(value[0]).ping_request(value[1])
            return "sent"
        if kind == "respawn":
            self.bot(value).respawn()
            return "sent"
        if kind == "client_block":
            name, x, y, z = value
            return decoders.state_name(self.bot(name).world.block_at(x, y, z))
        if kind == "client":
            name, what = value
            bot = self.bot(name)
            login = bot.world.login or {}
            return {
                "position": list(bot.position[:3]) if bot.position else None,
                "game_mode": login.get("spawn", {}).get("game_mode_name"),
                "chunks": len(bot.world.chunks),
                "dimension": login.get("spawn", {}).get("dimension"),
                "alive": bot.alive(),
            }[what]
        if kind == "save":
            return self.rcon.command("save-all flush")
        raise ValueError(f"unknown step kind {kind}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--server", required=True, help="server host for RCON (java-ref or coagulate)")
    parser.add_argument("--via", required=True, help="host that players connect to (the proxy)")
    parser.add_argument("--port", type=int, default=25565)
    parser.add_argument("--rcon-port", type=int, default=25575)
    parser.add_argument("--rcon-password-file", default="/run/secrets/rcon_password")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    scenario = load_scenario(args.scenario)
    result = Runner(args).run(scenario)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "result.json"), "w") as handle:
        json.dump(result, handle, indent=1, default=str)
    print(json.dumps({"scenario": result["scenario"], "server": result["server"], "error": result["error"],
                      "steps": len(result["steps"])}))


if __name__ == "__main__":
    main()
