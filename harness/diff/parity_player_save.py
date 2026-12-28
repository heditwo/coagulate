"""Read the player record that belongs to the authenticated probe."""

import struct
import zlib

from harness.diff import anvil
from harness.joinkit.wire import DecodeError, Tag


def player_data(folder, profile):
    path = folder / "world/players/data" / f"{profile}.dat"
    try:
        root = anvil.read_nbt_file(path, typed=True)
    except (OSError, EOFError, DecodeError, anvil.AnvilError, zlib.error, struct.error) as error:
        raise ValueError("invalid saved player data") from error
    expected_uuid = Tag("int_array", list(struct.unpack(">4i", profile.bytes)))
    if root.type != "compound" or root.value.get("UUID") != expected_uuid:
        raise ValueError("saved player UUID differs from login")
    if root.value.get("DataVersion") != Tag("int", 5141):
        raise ValueError("invalid saved player DataVersion")
    return root.value
