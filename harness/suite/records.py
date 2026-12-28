"""Read unambiguous suite records and reject non-finite JSON numbers."""

import json
import math


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate field in JSON")
    return fields


def finite_number(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("Non-finite number in JSON")
    return value


def read_json(text):
    return json.loads(text, object_pairs_hook=unique_fields, parse_float=finite_number, parse_constant=finite_number)