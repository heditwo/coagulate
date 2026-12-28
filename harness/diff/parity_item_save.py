"""Compare Probe's saved inventory with the final item observation."""

import struct
import zlib

from harness.diff import anvil
from harness.diff.parity_client_entities import login_identity
from harness.joinkit.wire import DecodeError, Tag
from harness.suite.results import player_inventory
from harness.suite.saved import stacks
from harness.suite.trace import complete_trace


def verify_inventory(folder, probe, reads):
    trace = folder / "traces/Probe.jsonl"
    try:
        if not complete_trace(trace, authenticated=True):
            raise ValueError("incomplete authenticated item trace")
        profile, _ = login_identity(trace)
        path = folder / "world/players/data" / f"{profile}.dat"
        root = anvil.read_nbt_file(path, typed=True)
        expected_uuid = Tag("int_array", list(struct.unpack(">4i", profile.bytes)))
        if root.type != "compound" or root.value.get("UUID") != expected_uuid:
            raise ValueError("saved player UUID differs from login")
        if root.value.get("DataVersion") != Tag("int", 5141):
            raise ValueError("invalid saved player DataVersion")
        inventory = root.value.get("Inventory")
        if inventory != Tag("list", [], "end") and (
                inventory is None or inventory.type != "list" or not inventory.value or inventory.element != "compound"):
            raise ValueError("missing or invalid saved inventory")
        tick = probe["details"]["ticks"][-1]
        final = reads[probe["id"], "live", tick]
        live = player_inventory("Probe", final["inventory"])
        if live is None or stacks(inventory.value) != live:
            raise ValueError("saved inventory differs from final item read")
    except (OSError, EOFError, DecodeError, anvil.AnvilError, zlib.error, KeyError, IndexError,
            TypeError, AttributeError, OverflowError, struct.error) as error:
        raise ValueError("invalid item inventory evidence") from error
