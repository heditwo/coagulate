"""Difference records shared by the comparison modules."""

import hashlib
import json


def value_hash(value) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()[:16]


def cell(where, reference, candidate, show: bool = False) -> list:
    """One exact place of a difference and the two values there (hashed; with show, also as short text,
    for reports). Rule vanilla_unstable masks a cell only if a vanilla-vs-vanilla run shows the same place
    with the same two values."""
    out = [where, value_hash(reference), value_hash(candidate)]
    if show:
        out += [str(reference)[:200], str(candidate)[:200]]
    return out


def diff(scenario: str, kind: str, key: str, field: str = "", **detail) -> dict:
    return {"scenario": scenario, "kind": kind, "key": key, "field": field, **detail}