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


def same_input(actual, planned):
    if type(actual) is not type(planned):
        return False
    if isinstance(planned, float) and planned == 0.0:
        return actual == 0.0 and math.copysign(1, actual) == math.copysign(1, planned)
    if isinstance(planned, list):
        return len(actual) == len(planned) and all(same_input(a, b) for a, b in zip(actual, planned))
    if isinstance(planned, dict):
        return actual.keys() == planned.keys() and all(same_input(actual[k], v) for k, v in planned.items())
    return actual == planned
