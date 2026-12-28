"""Verify the frozen recipe-book round trip against vanilla display bytes."""

import ast
import re

from harness.joinkit.decoders import CLIENTBOUND
from harness.joinkit.wire import encode_varint
from . import matrix
from .recipe_map import recipe_displays
from .trace import step_frames


def _book_entries():
    filename = "recipe_data.blood"
    starts, = matrix.generated_tables(filename, "ENTRY_START")
    source = (matrix.HARNESS.parent / "pkg/vanilla" / filename).read_text()
    entries = ast.literal_eval(re.search(r'^const ENTRY: .*? = (b".*")$', source, re.M)[1])
    displays = dict(recipe_displays())
    first, = displays["minecraft:crafting_table"]
    count = sum(map(len, displays.values()))
    if len(starts) != count + 1 or starts[0] != 0 or starts[-1] != len(entries):
        raise ValueError("Invalid recipe display boundaries")
    bodies = []
    for index, (start, end) in enumerate(zip(starts, starts[1:])):
        body = entries[start:end]
        if not body.startswith(encode_varint(index)):
            raise ValueError("Wrong recipe display ID")
        bodies.append(body + (b"\x02" if index == first else b"\x03"))
    return first, bodies


def display_entries():
    """Return the encoded entries, including the ID and trailing flags, indexed by display ID."""
    return _book_entries()[1]


def book_packets():
    first, bodies = _book_entries()
    count = len(bodies)
    add = encode_varint(CLIENTBOUND["play"].index("recipe_book_add"))
    remove = encode_varint(CLIENTBOUND["play"].index("recipe_book_remove"))
    ids = [encode_varint(index) for index in range(count)]
    return count, [
        [add + b"\x00\x01", add + b"\x01" + bodies[first] + b"\x00"],
        [remove + b"\x01" + ids[first]],
        [add + encode_varint(count) + b"".join(bodies) + b"\x00"],
        [],
        [remove + encode_varint(count) + b"".join(ids)],
    ]


def book_failure(trace, records, join):
    count, packets = book_packets()
    replies = [
        ("take", "Took 1 recipe(s) from Probe"),
        ("give", f"Unlocked {count} recipe(s) for Probe"),
        ("give", "No new recipes were learned"),
        ("take", f"Took {count} recipe(s) from Probe"),
    ]
    for index, (verb, reply) in enumerate(replies, join + 1):
        row = records[index]
        if (row["kind"], row["input"], row["output"]) != ("rcon", f"recipe {verb} Probe *", reply):
            return index
    received = [[] for _ in packets]
    for index, frame in step_frames(trace, records, "s2c", {"recipe_book_add", "recipe_book_remove"}):
        if not join <= index < join + len(packets):
            return index
        received[index - join].append(bytes.fromhex(frame["hex"]))
    return next((i for i, pair in enumerate(zip(received, packets), join) if pair[0] != pair[1]), None)
