#!/usr/bin/env python3
"""Read vanilla health after known hits. Starts one private server, then stops it."""

import os
import re
import socket
import struct
import subprocess
import time
from pathlib import Path

LAB = Path.home() / ".cache/coagulate/scratch/combat/lab"
JAR = Path.home() / ".cache/coagulate/jars/26.4.1/server.jar"
PORT = 25570
RCON_PORT = 25585
PASSWORD = "combat"


def read_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        chunk = sock.recv(count - len(data))
        if not chunk:
            raise ConnectionError("rcon closed")
        data.extend(chunk)
    return bytes(data)


class Rcon:
    def __init__(self, host, port):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.next_id = 1

    def close(self):
        self.sock.close()

    def send(self, kind, payload):
        request_id = self.next_id
        self.next_id += 1
        body = struct.pack("<ii", request_id, kind) + payload.encode() + b"\x00\x00"
        self.sock.sendall(struct.pack("<i", len(body)) + body)
        return request_id

    def receive(self):
        (length,) = struct.unpack("<i", read_exact(self.sock, 4))
        body = read_exact(self.sock, length)
        request_id, kind = struct.unpack("<ii", body[:8])
        return request_id, kind, body[8:-2].decode()

    def login(self, password):
        self.send(3, password)
        request_id, _, _ = self.receive()
        if request_id == -1:
            raise PermissionError("rcon refused")

    def command(self, text):
        self.send(2, text)
        _, _, payload = self.receive()
        return payload


def java_bin():
    found = subprocess.check_output(["mise", "which", "java"], text=True).strip()
    return found


def start_server():
    if LAB.exists():
        subprocess.run(["rm", "-rf", str(LAB)], check=True)
    LAB.mkdir(parents=True)
    (LAB / "eula.txt").write_text("eula=true\n")
    (LAB / "server.properties").write_text(
        "\n".join([
            "online-mode=false",
            "enforce-secure-profile=false",
            "enable-rcon=true",
            f"rcon.password={PASSWORD}",
            f"rcon.port={RCON_PORT}",
            f"server-port={PORT}",
            "server-ip=127.0.0.1",
            "white-list=false",
            "spawn-protection=0",
            f"gamemode={os.environ.get('COMBAT_GAMEMODE', 'creative')}",
            "difficulty=normal",
            "view-distance=2",
            "simulation-distance=2",
            "generate-structures=false",
            "spawn-monsters=false",
            "motd=combat-probe",
            "pause-when-empty-seconds=0",
            *([f"level-type={os.environ['COMBAT_LEVEL_TYPE']}"] if os.environ.get("COMBAT_LEVEL_TYPE") else []),
            "",
        ])
    )
    log = open(LAB / "server.log", "w")
    # COMBAT_SERVER=coagulate runs the Coagulate binary with the same properties.
    binary = os.environ.get("COMBAT_SERVER_BIN")
    command = [binary] if binary else [java_bin(), "-Xmx1G", "-Xms256M", "-jar", str(JAR), "nogui"]
    proc = subprocess.Popen(
        command,
        cwd=LAB,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    (LAB / "server.pid").write_text(str(proc.pid))
    deadline = time.time() + 180
    while time.time() < deadline:
        text = (LAB / "server.log").read_text(errors="replace")
        if "Done (" in text:
            return proc
        if proc.poll() is not None:
            raise RuntimeError("server exited before ready\n" + text[-2000:])
        time.sleep(2)
    raise TimeoutError((LAB / "server.log").read_text(errors="replace")[-2000:])


def health_of(reply):
    match = re.search(r"(-?\d+(?:\.\d+)?)f", reply)
    if not match:
        raise ValueError(reply)
    return float(match.group(1))


def run_one(rcon, lines, text):
    reply = rcon.command(text)
    lines.append(f"$ {text}\n{reply}")
    print(f"$ {text}\n{reply}", flush=True)
    return reply


def run_cases(rcon):
    lines = []

    def cmd(text):
        return run_one(rcon, lines, text)

    cmd("forceload add 0 0")
    for _ in range(30):
        if "is force loaded" in cmd("forceload query 0 0"):
            break
        time.sleep(1)
    time.sleep(3)
    cmd("summon minecraft:armor_stand 0 100 0 {NoGravity:1b,Tags:[\"probe\"]}")
    for _ in range(30):
        if "No entity" not in cmd("data get entity @e[tag=probe,limit=1] Pos"):
            break
        time.sleep(1)
    cmd("time set night")
    cmd("kill @e[type=!player,tag=!probe]")
    cmd("summon minecraft:husk 0 100 0 {NoAI:1b,NoGravity:1b,PersistenceRequired:1b}")
    cmd("attribute @e[type=minecraft:husk,limit=1] minecraft:armor base set 20")
    cmd("attribute @e[type=minecraft:husk,limit=1] minecraft:armor_toughness base set 8")
    before = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    cmd("damage @e[type=minecraft:husk,limit=1] 10 minecraft:player_attack")
    after = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    lines.append(f"CASE diamond-like 10: {before} -> {after} loss={before - after}")

    cmd("kill @e[type=minecraft:husk]")
    cmd("summon minecraft:husk 0 100 0 {NoAI:1b,NoGravity:1b,PersistenceRequired:1b}")
    before = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    cmd("damage @e[type=minecraft:husk,limit=1] 10 minecraft:player_attack")
    after = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    lines.append(f"CASE bare 10: {before} -> {after} loss={before - after}")

    time.sleep(2)
    cmd("effect give @e[type=minecraft:husk,limit=1] minecraft:resistance 30 1")
    cmd("data get entity @e[type=minecraft:husk,limit=1] active_effects")
    before = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    cmd("damage @e[type=minecraft:husk,limit=1] 10 minecraft:generic")
    after = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    lines.append(f"CASE resistance-ii 10: {before} -> {after} loss={before - after}")

    cmd("effect clear @e[type=minecraft:husk]")
    time.sleep(2)
    cmd("effect give @e[type=minecraft:husk,limit=1] minecraft:absorption 30 0")
    cmd("effect give @e[type=minecraft:husk,limit=1] minecraft:haste 30 200 true")
    cmd("data get entity @e[type=minecraft:husk,limit=1] active_effects")
    before = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    absorption = cmd("data get entity @e[type=minecraft:husk,limit=1] AbsorptionAmount")
    cmd("damage @e[type=minecraft:husk,limit=1] 6 minecraft:generic")
    after = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    lines.append(f"CASE absorption-6: health {before} -> {after} absorption_before={absorption!r}")

    cmd("difficulty easy")
    cmd("kill @e[type=minecraft:husk]")
    cmd("summon minecraft:husk 0 100 0 {NoAI:1b,NoGravity:1b,PersistenceRequired:1b}")
    before = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    cmd("damage @e[type=minecraft:husk,limit=1] 4 minecraft:mob_attack")
    after = health_of(cmd("data get entity @e[type=minecraft:husk,limit=1] Health"))
    lines.append(f"CASE easy-mob 4: {before} -> {after} loss={before - after}")

    cmd("difficulty normal")
    cmd("kill @e[type=minecraft:husk]")
    cmd("summon minecraft:husk 0 100 0 {NoAI:1b,NoGravity:1b,PersistenceRequired:1b,Tags:[\"gate\"]}")
    cmd("attribute @e[tag=gate,limit=1] minecraft:armor base set 0")
    gate = []
    for amount in (4, 3, 6):
        cmd(f"damage @e[tag=gate,limit=1] {amount} minecraft:generic")
        gate.append(health_of(cmd("data get entity @e[tag=gate,limit=1] Health")))
    lines.append(f"CASE gate 4,3,6: {gate}")
    time.sleep(2)
    cmd("effect give @e[tag=gate,limit=1] minecraft:instant_damage 1 0")
    time.sleep(1)
    lines.append(f"CASE husk instant_damage I heals: {health_of(cmd('data get entity @e[tag=gate,limit=1] Health'))}")
    cmd("kill @e[tag=gate]")
    cmd("summon minecraft:pig 0 100 0 {NoAI:1b,NoGravity:1b,PersistenceRequired:1b,Tags:[\"pig\"],Health:2.0f}")
    cmd("effect give @e[tag=pig,limit=1] minecraft:poison 10 3")
    time.sleep(6)
    lines.append(f"CASE pig poison IV from 2 for 6 s: {health_of(cmd('data get entity @e[tag=pig,limit=1] Health'))}")
    cmd("effect give @e[tag=pig,limit=1] minecraft:instant_damage 1 0")
    time.sleep(1)
    lines.append(f"CASE pig instant_damage I: {cmd('data get entity @e[tag=pig,limit=1] Health')}")
    for label, effect, seconds, amp in (("regen I 5s", "regeneration", 5, 0), ("regen amp 32 5s", "regeneration", 5, 32), ("wither I 4s", "wither", 4, 0)):
        cmd("kill @e[tag=tick]")
        cmd("summon minecraft:pig 2 100 2 {NoAI:1b,NoGravity:1b,PersistenceRequired:1b,Tags:[\"tick\"],Health:2.0f}")
        if effect == "wither":
            cmd("data merge entity @e[tag=tick,limit=1] {Health:10.0f}")
        cmd(f"effect give @e[tag=tick,limit=1] minecraft:{effect} {seconds} {amp}")
        cmd("data get entity @e[tag=tick,limit=1] active_effects")
        time.sleep(1)
        cmd("data get entity @e[tag=tick,limit=1] Health")
        cmd("data get entity @e[tag=tick,limit=1] active_effects")
        time.sleep(seconds + 1)
        lines.append(f"CASE pig {label}: {cmd('data get entity @e[tag=tick,limit=1] Health')}")
    cmd("kill @e[tag=tick]")
    cmd("summon minecraft:husk 0 100 0 {NoAI:1b,NoGravity:1b,PersistenceRequired:1b,Tags:[\"prot\"]}")
    cmd("item replace entity @e[tag=prot,limit=1] armor.chest with minecraft:diamond_chestplate[enchantments={\"minecraft:protection\":4}]")
    before = health_of(cmd("data get entity @e[tag=prot,limit=1] Health"))
    cmd("damage @e[tag=prot,limit=1] 10 minecraft:mob_attack")
    after = health_of(cmd("data get entity @e[tag=prot,limit=1] Health"))
    lines.append(f"CASE protection IV chestplate 10: {before} -> {after} loss={before - after}")
    time.sleep(2)
    cmd("item replace entity @e[tag=prot,limit=1] armor.chest with minecraft:diamond_chestplate[enchantments={\"minecraft:fire_protection\":4}]")
    before = health_of(cmd("data get entity @e[tag=prot,limit=1] Health"))
    cmd("damage @e[tag=prot,limit=1] 5 minecraft:in_fire")
    after = health_of(cmd("data get entity @e[tag=prot,limit=1] Health"))
    lines.append(f"CASE fire protection IV chestplate in_fire 5: {before} -> {after} loss={before - after}")
    cmd("kill @e[tag=prot]")
    cmd("summon minecraft:zombie 4 100 4 {NoAI:1b,NoGravity:1b,PersistenceRequired:1b}")
    deaths = [
        ("generic", "minecraft:generic", ""),
        ("fall", "minecraft:fall", ""),
        ("mob", "minecraft:mob_attack", " by @e[type=minecraft:zombie,limit=1]"),
        ("bed", "minecraft:bad_respawn_point", ""),
        ("fire", "minecraft:on_fire", ""),
        ("magic", "minecraft:magic", ""),
        ("starve", "minecraft:starve", ""),
    ]
    for label, kind, by in deaths:
        cmd("kill @e[type=minecraft:husk]")
        cmd(f"summon minecraft:husk 0 100 0 {{NoAI:1b,NoGravity:1b,CustomName:\"Bob{label}\"}}")
        cmd(f"damage @e[type=minecraft:husk,limit=1] 1000 {kind}{by}")
    return "\n".join(lines) + "\n"


def main():
    proc = start_server()
    out = LAB / "readings.txt"
    try:
        rcon = Rcon("127.0.0.1", RCON_PORT)
        rcon.login(PASSWORD)
        text = run_cases(rcon)
        try:
            rcon.command("stop")
        except OSError:
            pass
        rcon.close()
        out.write_text(text)
        print(text)
        log = (LAB / "server.log").read_text(errors="replace")
        for line in log.splitlines():
            if "Named entity" in line:
                print("DEATH", line.split("died: ", 1)[-1])
    finally:
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)


if __name__ == "__main__":
    main()
