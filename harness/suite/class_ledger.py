"""Resolve parity map classes against a read-only local port ledger."""

from collections import defaultdict
from contextlib import closing
import sqlite3

DISPLAY = "net.minecraft.world.entity.Display"
DECLARATIONS = {
    "BlockDisplay": DISPLAY,
    "ItemDisplay": DISPLAY,
    "TextDisplay": DISPLAY,
    "ExecuteCommand": "net.minecraft.server.commands.ExecuteCommand",
}


def resolve_classes(path, labels):
    classes = {}
    candidates = defaultdict(list)
    try:
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            for name, owner, status in db.execute("SELECT name, owner, status FROM classes"):
                if (not all(isinstance(x, str) and x.strip() for x in (name, owner, status))
                        or name in classes):
                    raise ValueError(f"Invalid ledger class: {name}")
                classes[name] = {"owner": owner, "port_status": status}
                candidates[name.rsplit(".", 1)[-1]].append(name)
    except sqlite3.Error as error:
        raise ValueError(f"Cannot read class ledger: {error}") from error
    resolved = {}
    for label in labels:
        if label in DECLARATIONS:
            name = DECLARATIONS[label]
            if name not in classes:
                raise ValueError(f"Missing ledger declaration for {label}: {name}")
        else:
            matches = candidates[label]
            if len(matches) != 1:
                raise ValueError(f"Expected one ledger declaration for {label}, found {len(matches)}")
            name, = matches
        resolved[label] = {"declaration": name, **classes[name]}
    return resolved
