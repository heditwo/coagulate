"""Bind both parity result files to the regenerated probe roster."""

import re

from .parity_report import summarize
from .records import read_json, same_input


def check_roster(folder, rows, image):
    batch = read_json((folder / "batch.json").read_text())
    if image is not None and (not re.fullmatch(r"sha256:[0-9a-f]{64}", image) or batch.get("candidate_image_id") != image):
        raise ValueError("Wrong candidate image ID")
    path = folder / "parity.json"
    outcomes = read_json(path.read_text())
    if not same_input(batch["parity"], outcomes):
        raise ValueError("Batch and parity results disagree")
    if [row["id"] for row in outcomes] != [row["id"] for row in rows]:
        raise ValueError("Wrong probe roster")
    summarize(rows, [path])
