"""Check the saved inventory and interaction target against the final item observation."""

import struct

from harness.diff import parity_summon_save
from harness.diff.parity_client_entities import login_identity
from harness.diff.parity_player_save import player_data
from harness.joinkit.wire import DecodeError, Tag
from harness.suite.results import player_inventory
from harness.suite.saved import stacks
from harness.suite.trace import complete_trace


def verify_target(folder, probe, server, reads, diffs):
    tick = probe["details"]["ticks"][-1]
    key = probe["id"], "live", tick
    target = probe | {"entry": probe["details"]["target"]}
    parity_summon_save.verify_save(folder, [target], server, {key: reads[key]["pig"]}, diffs)


def verify_inventory(folder, probe, reads):
    trace = folder / "traces/Probe.jsonl"
    try:
        if not complete_trace(trace, authenticated=True):
            raise ValueError("incomplete authenticated item trace")
        profile, _ = login_identity(trace)
        inventory = player_data(folder, profile).get("Inventory")
        if inventory != Tag("list", [], "end") and (
                inventory is None or inventory.type != "list" or not inventory.value or inventory.element != "compound"):
            raise ValueError("missing or invalid saved inventory")
        tick = probe["details"]["ticks"][-1]
        final = reads[probe["id"], "live", tick]
        live = player_inventory("Probe", final["inventory"])
        if live is None or stacks(inventory.value) != live:
            raise ValueError("saved inventory differs from final item read")
    except (OSError, EOFError, DecodeError, KeyError, IndexError,
            TypeError, AttributeError, OverflowError, struct.error) as error:
        raise ValueError("invalid item inventory evidence") from error
