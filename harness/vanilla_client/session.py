#!/usr/bin/env python3
"""Smoke session for an unmodified vanilla client in the lab.

Starts Xvfb, starts the client with --quickPlayMultiplayer, waits until the server lists the
player, fixes time, weather and camera with RCON, takes a comparison screenshot, then sends real
X11 input (XTEST, through xdotool) and checks the effect through RCON and the client log.
Writes report.json, client.log and screenshots to --out.
"""

import argparse
import json
import math
import os
import re
import shutil
import signal
import socket
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Lines that the client writes because the lab has no internet. They are expected in offline mode.
OFFLINE_NOISE = (
    "Services are unavailable",
    "Failed to connect",
    "discovery.minecraftservices.com",
    "Signaling",
    "Failed to fetch user properties",
    "Couldn't look up profile properties",
    "Failed to create backend Vulkan",
    "Failed to fetch Realms",
    "Realms",
    "UnknownHostException",
)
# A two-layer platform high above the terrain gives the same scene for every world type and seed.
# The camera then sees the platform and the generated terrain around spawn.
PLATFORM_TOP = 239
FEET = PLATFORM_TOP + 1
# Seconds after the teleport before a fixed-view screenshot: the hand and the view stop moving.
FIXED_VIEW_WAIT = 3
DISCONNECT_MARKERS = ("Disconnected", "Lost connection", "Connection lost", "disconnect.", "Kicked")


class Rcon:
    def __init__(self, host: str, port: int, password: str):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.next_id = 1
        self._send(3, password)
        request_id, _ = self._receive()
        if request_id == -1:
            raise RuntimeError("RCON login refused")

    def _send(self, kind: int, payload: str) -> int:
        request_id = self.next_id
        self.next_id += 1
        body = struct.pack("<ii", request_id, kind) + payload.encode() + b"\0\0"
        self.sock.sendall(struct.pack("<i", len(body)) + body)
        return request_id

    def _read(self, count: int) -> bytes:
        data = b""
        while len(data) < count:
            chunk = self.sock.recv(count - len(data))
            if not chunk:
                raise ConnectionError("RCON closed")
            data += chunk
        return data

    def _receive(self) -> tuple[int, str]:
        (length,) = struct.unpack("<i", self._read(4))
        if not 10 <= length <= 1 << 20:
            raise ConnectionError(f"bad RCON length {length}")
        body = self._read(length)
        request_id, _kind = struct.unpack("<ii", body[:8])
        return request_id, body[8:-2].decode(errors="replace")

    def command(self, text: str) -> str:
        self._send(2, text)
        return self._receive()[1]


class Monitor(threading.Thread):
    """Samples RSS and CPU time of the client process from /proc."""

    def __init__(self, pid: int):
        super().__init__(daemon=True)
        self.pid = pid
        self.max_rss_kib = 0
        self.cpu_seconds = 0.0
        self.started = time.monotonic()
        self.stop = threading.Event()
        self.tick = os.sysconf("SC_CLK_TCK")

    def run(self) -> None:
        while not self.stop.wait(1.0):
            try:
                status = Path(f"/proc/{self.pid}/status").read_text()
                stat = Path(f"/proc/{self.pid}/stat").read_text().rsplit(")", 1)[1].split()
            except OSError:
                return
            match = re.search(r"VmRSS:\s+(\d+)", status)
            if match:
                self.max_rss_kib = max(self.max_rss_kib, int(match.group(1)))
            self.cpu_seconds = (int(stat[11]) + int(stat[12])) / self.tick

    def summary(self) -> dict:
        wall = time.monotonic() - self.started
        return {
            "max_rss_mib": round(self.max_rss_kib / 1024),
            "cpu_seconds": round(self.cpu_seconds, 1),
            "wall_seconds": round(wall, 1),
            "average_cores": round(self.cpu_seconds / wall, 2) if wall else 0,
        }


def test_passed(reply: str) -> bool:
    """True only for vanilla's success reply of 'execute if block' ('Test passed', maybe with a count)."""
    return isinstance(reply, str) and reply.startswith("Test passed")


class Session:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.out = Path(args.out)
        self.game = self.out / "game"
        self.shots = self.out / "screenshots"
        self.log_path = self.out / "client.log"
        self.report: dict = {
            "server": args.label,
            "address": args.server,
            "online_mode": bool(args.discovery_url),
            "username": args.username,
            "ok": False,
            "steps": [],
            "errors": [],
        }
        self.processes: list[subprocess.Popen] = []
        self.rcon: Rcon | None = None
        self.window = ""

    def step(self, step_name: str, ok: bool, **details) -> bool:
        entry = {"step": step_name, "ok": ok, **details}
        self.report["steps"].append(entry)
        print(json.dumps(entry), flush=True)
        return ok

    def rcon_command(self, text: str) -> str:
        assert self.rcon is not None
        try:
            return self.rcon.command(text)
        except (OSError, ConnectionError) as error:
            return f"<rcon error: {error}>"

    def xdo(self, *argv: str) -> str:
        result = subprocess.run(["xdotool", *argv], capture_output=True, text=True, timeout=30)
        return result.stdout.strip()

    def screenshot(self, name: str) -> str:
        path = self.shots / f"{name}.png"
        subprocess.run(["import", "-display", os.environ.get("DISPLAY", ":99"), "-window", "root", str(path)],
                       capture_output=True, timeout=30)
        return str(path.relative_to(self.out))

    def log_text(self) -> str:
        try:
            return self.log_path.read_text(errors="replace")
        except OSError:
            return ""

    def wait_log(self, pattern: str, timeout: float, start: int = 0) -> bool:
        deadline = time.monotonic() + timeout
        regex = re.compile(pattern)
        while time.monotonic() < deadline:
            if regex.search(self.log_text()[start:]):
                return True
            time.sleep(0.25)
        return False

    def client_alive(self) -> bool:
        return self.client.poll() is None

    def position(self) -> list[float] | None:
        text = self.rcon_command(f"data get entity {self.args.username} Pos")
        values = re.findall(r"(-?\d+(?:\.\d+)?(?:E-?\d+)?)d", text)
        return [float(v) for v in values] if len(values) == 3 else None

    def rotation(self) -> list[float] | None:
        text = self.rcon_command(f"data get entity {self.args.username} Rotation")
        values = re.findall(r"(-?\d+(?:\.\d+)?(?:E-?\d+)?)f", text)
        return [float(v) for v in values] if len(values) == 2 else None

    def prepare_game_dir(self) -> None:
        self.game.mkdir(parents=True, exist_ok=True)
        self.shots.mkdir(parents=True, exist_ok=True)
        shutil.copy(HERE / "options.txt", self.game / "options.txt")

    def start_display(self) -> None:
        display = os.environ.get("DISPLAY", ":99")
        xvfb = subprocess.Popen(
            ["Xvfb", display, "-screen", "0", f"{self.args.width}x{self.args.height}x24", "-nolisten", "tcp"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.processes.append(xvfb)
        for _ in range(50):
            if subprocess.run(["xdpyinfo"], capture_output=True).returncode == 0:
                return
            time.sleep(0.1)
        raise RuntimeError("Xvfb did not start")

    def start_client(self) -> None:
        command = [
            sys.executable, "-m", "harness.vanilla_client.launch",
            "--game-dir", str(self.game),
            "--username", self.args.username,
            "--server", self.args.server,
            "--width", str(self.args.width), "--height", str(self.args.height),
            "--heap", self.args.heap, "--cpus", str(self.args.cpus),
        ]
        for extra in self.args.jvm_arg:
            command += ["--jvm-arg", extra]
        if self.args.discovery_url:
            # The mock services accept the player name as the access token.
            command += ["--discovery-url", self.args.discovery_url, "--access-token", self.args.username]
        self.report["launch_command"] = subprocess.run(
            [*command, "--print"], capture_output=True, text=True).stdout.strip()
        log = self.log_path.open("w")
        self.client = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.processes.append(self.client)
        self.monitor = Monitor(self.client.pid)
        self.monitor.start()

    def connect_rcon(self) -> None:
        host, port = self.args.rcon.rsplit(":", 1)
        password = Path(self.args.rcon_password_file).read_text().strip()
        deadline = time.monotonic() + 60
        while True:
            try:
                self.rcon = Rcon(host, int(port), password)
                return
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(1)

    def wait_join(self) -> bool:
        started = time.monotonic()
        deadline = started + self.args.join_timeout
        while time.monotonic() < deadline:
            if not self.client_alive():
                return self.step("join", False, reason=f"client exited with {self.client.returncode}")
            listing = self.rcon_command("list")
            if re.search(rf"\b{re.escape(self.args.username)}\b", listing.split(":", 1)[-1]):
                return self.step("join", True, seconds=round(time.monotonic() - started, 1), list=listing)
            time.sleep(1)
        return self.step("join", False, reason="player not in list before timeout",
                         screenshot=self.screenshot("join-timeout"))

    def find_window(self) -> bool:
        # xdotool --name does not see the SDL window title; xwininfo does. The client also has a
        # hidden "RenderPearl OpenGL Hidden Utility Window" that must not get the input focus.
        pattern = re.compile(r'^\s+(0x[0-9a-f]+) "Minecraft[^"]*": \("java" "com\.mojang\.minecraft"\)\s+(\d+)x(\d+)')
        tree = ""
        for _ in range(60):
            tree = subprocess.run(["xwininfo", "-root", "-tree"], capture_output=True, text=True).stdout
            ids = [m.group(1) for line in tree.splitlines() if (m := pattern.match(line)) and "Hidden" not in line]
            if ids:
                self.window = str(int(ids[0], 16))
                self.xdo("windowfocus", "--sync", self.window)
                self.xdo("mousemove", str(self.args.width // 2), str(self.args.height // 2))
                return self.step("window", True, id=self.window)
            time.sleep(1)
        return self.step("window", False, tree=tree[-2000:])

    def register_player(self) -> None:
        # The server keeps the first name lookup in usercache.json, so the mock must know the
        # name with its case before "whitelist add".
        url = self.args.discovery_url.split("/minecraft/", 1)[0] + "/mock/players"
        request = urllib.request.Request(url, data=json.dumps([self.args.username]).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request, timeout=10) as response:
            self.step("register_player", response.status in (200, 204), url=url, status=response.status)

    def allow_player(self) -> None:
        # Vanilla 26.4.1 defaults to white-list=true, so the player must be on the list first.
        output = self.rcon_command(f"whitelist add {self.args.username}")
        accepted = output.startswith("Added ") or output == "Player is already whitelisted"
        self.step("allow_player", accepted, rcon={"whitelist add": output})

    def fix_world(self) -> None:
        name = self.args.username
        outputs = {}
        for command in (
            "forceload add -16 -16 15 15",
            f"fill -8 {PLATFORM_TOP - 1} -8 8 {PLATFORM_TOP - 1} 8 minecraft:stone",
            f"fill -8 {PLATFORM_TOP} -8 8 {PLATFORM_TOP} 8 minecraft:grass_block",
            "gamerule advance_time false",
            "gamerule advance_weather false",
            "gamerule random_tick_speed 0",
            "gamerule spawn_mobs false",
            "time set 6000",
            "weather clear",
            f"gamemode survival {name}",
            f"clear {name}",
            f"effect clear {name}",
            f"tp {name} 0.5 {FEET} 0.5 0 30",
        ):
            outputs[command] = self.rcon_command(command)
        self.step("fix_world", True, rcon=outputs)

    def comparison_view(self) -> None:
        time.sleep(self.args.settle)
        self.xdo("mousemove", str(self.args.width // 2), str(self.args.height // 2))
        self.step("view", self.client_alive(), screenshot=self.screenshot("view"),
                  position=self.position(), rotation=self.rotation())
        self.xdo("key", "F1")
        time.sleep(1)
        self.step("view_no_hud", self.client_alive(), screenshot=self.screenshot("view-no-hud"))
        self.xdo("key", "F1")
        self.fixed_view("start")

    def fixed_view(self, name: str) -> None:
        """Screenshots for the server comparison: always the same position, rotation and wait, with
        and without the HUD, so that only what the server sent can change the picture."""
        # Dropped items get a random start in vanilla, so two vanilla runs show them at other places
        # (client vanilla-vs-vanilla run 20261227T072929Z). Item drops are compared in the packet scenarios.
        self.rcon_command("kill @e[type=minecraft:item]")
        self.rcon_command(f"tp {self.args.username} 0.5 {FEET} 0.5 0 30")
        time.sleep(FIXED_VIEW_WAIT)
        shots = {"hud": self.screenshot(f"fixed-{name}")}
        self.xdo("key", "F1")
        time.sleep(1)
        shots["no_hud"] = self.screenshot(f"fixed-{name}-no-hud")
        self.xdo("key", "F1")
        time.sleep(0.5)
        self.report.setdefault("fixed_views", {})[name] = shots

    def smoke_walk(self) -> None:
        before = self.position()
        self.xdo("keydown", "w")
        time.sleep(1.0)
        self.xdo("keyup", "w")
        time.sleep(1)
        after = self.position()
        moved = math.dist(before[::2], after[::2]) if before and after else None
        self.step("walk_forward", bool(moved and moved > 1.0), before=before, after=after,
                  distance=None if moved is None else round(moved, 2), screenshot=self.screenshot("walk"))

    def smoke_look(self) -> None:
        before = self.rotation()
        # The client drops the first relative motion after it captures the mouse, so send steps.
        for _ in range(6):
            self.xdo("mousemove_relative", "--", "30", "0")
            time.sleep(0.15)
        for _ in range(4):
            self.xdo("mousemove_relative", "--", "0", "15")
            time.sleep(0.15)
        time.sleep(1)
        after = self.rotation()
        changed = bool(before and after and abs(before[0] - after[0]) > 1 and abs(before[1] - after[1]) > 1)
        self.step("look_around", changed, before=before, after=after, screenshot=self.screenshot("look"))

    def smoke_inventory(self) -> None:
        self.xdo("key", "e")
        time.sleep(1.5)
        shot = self.screenshot("inventory")
        self.xdo("key", "Escape")
        time.sleep(1)
        self.step("inventory", self.client_alive(), screenshot=shot,
                  note="check the screenshot: the inventory screen must show")

    def smoke_chat(self) -> None:
        message = "hello from the vanilla client"
        start = len(self.log_text())
        self.xdo("key", "t")
        time.sleep(1)
        self.xdo("type", "--delay", "40", message)
        time.sleep(0.5)
        shot = self.screenshot("chat-typing")
        self.xdo("key", "Return")
        echoed = self.wait_log(rf"\[CHAT\] <{re.escape(self.args.username)}> {re.escape(message)}", 8, start)
        self.step("chat", echoed, screenshot=shot, after=self.screenshot("chat-sent"))

        player = re.escape(self.args.username)
        for name, message, pattern in [
            ("emote", "/me waves", rf"\[CHAT\] .*{player} waves"),
            ("msg", f"/msg {self.args.username} hello again", r"\[CHAT\].*hello again"),
            ("chain", "after commands", rf"\[CHAT\] <{player}> after commands"),
        ]:
            start = len(self.log_text())
            self.xdo("key", "t")
            time.sleep(1)
            self.xdo("type", "--delay", "40", message)
            time.sleep(0.5)
            self.xdo("key", "Return")
            self.step(name, self.wait_log(pattern, 6, start))

    def smoke_break_and_place(self) -> None:
        name = self.args.username
        # Looking south at pitch 60 from (0.5, FEET, 0.5), the crosshair is on the top of grass
        # block (0, PLATFORM_TOP, 1). After it is broken, the ray hits the far wall of the hole, so a
        # placed block fills the same position.
        self.rcon_command(f"tp {name} 0.5 {FEET} 0.5 0 60")
        given = self.rcon_command(f"give {name} minecraft:dirt 4")
        time.sleep(1.5)
        held_after_give = self.rcon_command(f"data get entity {name} SelectedItem")
        target = f"0 {PLATFORM_TOP} 1"
        before = self.rcon_command(f"execute if block {target} minecraft:grass_block")
        self.xdo("mousedown", "1")
        time.sleep(self.args.break_seconds)
        self.xdo("mouseup", "1")
        time.sleep(1)
        broken = self.rcon_command(f"execute if block {target} minecraft:air")
        # The grass check matters: a target that is already air would pass the air check without a break.
        broke = test_passed(before) and test_passed(broken)
        self.step("break_block", broke, target=target, before=before, after=broken, give=given,
                  held_after_give=held_after_give, screenshot=self.screenshot("break"))
        self.xdo("click", "3")
        time.sleep(1)
        placed = self.rcon_command(f"execute if block {target} minecraft:dirt")
        held = self.rcon_command(f"data get entity {name} SelectedItem")
        self.step("place_block", broke and test_passed(placed), target=target, after=placed, held_after=held,
                  screenshot=self.screenshot("place"))

    def analyse_log(self) -> None:
        errors, noise, disconnects = [], 0, []
        for line in self.log_text().splitlines():
            if any(marker in line for marker in DISCONNECT_MARKERS):
                disconnects.append(line[:300])
            if "/ERROR]" in line or "/WARN]" in line or "Exception" in line:
                if any(marker in line for marker in OFFLINE_NOISE):
                    noise += 1
                elif not line.startswith("\t") and not line.startswith("Caused by"):
                    errors.append(line[:300])
        self.report["log"] = {
            "warnings_and_errors": errors,
            "offline_noise_lines": noise,
            "disconnect_lines": disconnects,
            "renderer": next((l[:200] for l in self.log_text().splitlines() if "Backend library" in l
                              or "OpenGL" in l and "INFO" in l), None),
        }

    def stop(self) -> None:
        if getattr(self, "client", None) and self.client_alive():
            self.report["client_alive_at_end"] = True
            os.killpg(self.client.pid, signal.SIGTERM)
            try:
                self.client.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(self.client.pid, signal.SIGKILL)
        elif getattr(self, "client", None):
            self.report["client_alive_at_end"] = False
            self.report["client_exit_code"] = self.client.returncode
        for process in self.processes:
            if process.poll() is None:
                process.terminate()

    def run(self) -> int:
        try:
            self.prepare_game_dir()
            self.connect_rcon()
            if self.args.discovery_url:
                self.register_player()
            self.allow_player()
            self.start_display()
            self.start_client()
            if self.wait_join() and self.find_window():
                self.fix_world()
                self.comparison_view()
                for action in (self.smoke_walk, self.smoke_look, self.smoke_inventory, self.smoke_chat,
                               self.smoke_break_and_place):
                    if not self.client_alive():
                        self.step(action.__name__, False, reason="client exited")
                        break
                    action()
                    self.fixed_view(action.__name__.removeprefix("smoke_"))
                self.step("final", self.client_alive(), screenshot=self.screenshot("final"),
                          list=self.rcon_command("list"))
        except Exception as error:  # noqa: BLE001 - the report must be written for every failure
            self.report["errors"].append(f"{type(error).__name__}: {error}")
        finally:
            if hasattr(self, "monitor"):
                self.report["resources"] = self.monitor.summary()
                self.monitor.stop.set()
            self.stop()
            self.analyse_log()
        steps = self.report["steps"]
        self.report["ok"] = bool(steps) and all(s["ok"] for s in steps) and not self.report["errors"] \
            and not self.report["log"]["disconnect_lines"]
        (self.out / "report.json").write_text(json.dumps(self.report, indent=2) + "\n")
        return 0 if self.report["ok"] else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", required=True, help="host:port that the client joins")
    parser.add_argument("--rcon", required=True, help="host:port of the server RCON")
    parser.add_argument("--rcon-password-file", default="/run/secrets/rcon_password")
    parser.add_argument("--label", default="")
    parser.add_argument("--out", default="/out")
    # Lower case: in offline mode, vanilla "whitelist add" makes the offline UUID from the lower-case
    # name, so a mixed-case name gets a different UUID and the join is refused.
    parser.add_argument("--username", default="smoke")
    parser.add_argument("--width", type=int, default=854)
    parser.add_argument("--height", type=int, default=480)
    parser.add_argument("--heap", default="1G")
    parser.add_argument("--cpus", type=int, default=4)
    # Vanilla joins in 15 to 25 s here. A refused login shows only on the screen (the client does
    # not log the reason), so a short limit stops the run early; the screenshot shows the reason.
    parser.add_argument("--join-timeout", type=float, default=60)
    parser.add_argument("--settle", type=float, default=8)
    # Long enough to break grass by hand (0.9 s), short enough not to break the block behind it.
    parser.add_argument("--break-seconds", type=float, default=1.3)
    parser.add_argument("--jvm-arg", action="append", default=[])
    parser.add_argument("--discovery-url", default="",
                        help="online mode: discovery document of the mock services, "
                             "for example http://mocksession:8080/minecraft/client")
    args = parser.parse_args()
    sys.exit(Session(args).run())


if __name__ == "__main__":
    main()
