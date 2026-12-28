"""Require a matching Sound packet for each explicit playsound target."""

import re
import struct

from harness.diff import canon
from harness.diff.compare_runs import step_commands
from harness.joinkit.decoders import CLIENTBOUND
from harness.joinkit.extra import sound
from harness.joinkit.wire import DecodeError, Reader
from .trace import step_frames

PLAYER = re.compile(r"\s+\S+\s+(\w+)(?:\s|$)")
SOUND_ID = CLIENTBOUND["play"].index("sound")
SADDLE_CASES = {"gameplay--saddle-pig", "gameplay--saddle-pig-audible", "gameplay--saddle-pig-delayed"}


def sound_event(frame, step):
    reader = Reader(bytes.fromhex(frame["hex"]))
    try:
        if reader.varint() != SOUND_ID:
            raise DecodeError("Wrong sound packet ID")
        event = sound(reader)
        reader.end("sound")
    except DecodeError as error:
        raise ValueError(f"Invalid sound at step {step}: {error}") from error
    return event


def saddle_sounds(path, records, name):
    interaction, = (i for i, row in enumerate(records) if row["kind"] == "interact")
    seeds = []
    for step, frame in step_frames(path, records, "s2c", {"sound"}, verify_clientbound=True):
        event = sound_event(frame, step)
        if canon.sound_name(event["sound"]) != "minecraft:entity.pig.saddle":
            continue
        if (step != interaction or frame["id"] != SOUND_ID or event["source"] != 6
                or (event["x"], event["y"], event["z"]) != (44, 520, 44)
                or event["volume"] != 1.0 or event["pitch"] != 1.0):
            raise ValueError("Incorrect pig saddle sound")
        seeds.append(event["seed"])
    if len(seeds) != int(name == "gameplay--saddle-pig-delayed"):
        raise ValueError("Incorrect pig saddle sound count")
    return interaction, seeds


def command_pitch(command):
    match = canon.PLAYSOUND.search(command)
    args = command[match.end():].split()
    if len(args) not in (2, 5, 6, 7, 8):
        raise ValueError("Invalid playsound arguments")
    value = float(args[6]) if len(args) >= 7 else 1.0
    if not 0 <= value <= 2:
        raise ValueError("Invalid playsound pitch")
    return struct.unpack(">f", struct.pack(">f", value))[0]


def pitches(folder, records, *, seeds=None):
    commands = step_commands(records)
    targets = {}
    for index, command in enumerate(commands):
        if command and (match := canon.PLAYSOUND.search(command)):
            if player := PLAYER.match(command, match.end()):
                name = match[1] if ":" in match[1] else "minecraft:" + match[1]
                targets[index] = (name, player[1])
    if not targets:
        return {}
    found = {i: [] for i in targets}
    if seeds is not None:
        seeds.update({i: [] for i in targets})
    for player in {name for _, name in targets.values()}:
        path = folder / "traces" / f"{player}.jsonl"
        if not path.exists():
            continue
        for step, frame in step_frames(path, records, "s2c", {"sound"}):
            if step not in targets:
                continue
            event = sound_event(frame, step)
            if targets[step] == (canon.sound_name(event["sound"]), player):
                found[step].append(event["pitch"])
                if seeds is not None:
                    seeds[step].append(event["seed"])
    return found
