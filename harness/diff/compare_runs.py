#!/usr/bin/env python3
"""Compares the results of one or more scenarios on java-ref and coagulate by meaning.

Input: a run folder made by orchestrate.py:
  <run>/<scenario>/<server>/result.json     steps and observations (runner.py)
  <run>/<scenario>/<server>/traces/<player>.jsonl
  <run>/<scenario>/<server>/world/          saved world, if the scenario saves
Output: <run>/report.json and a short text summary. Every difference is "known" (matches an entry
in harness/known-differences.json) or "unknown". Unknown differences and stale known differences
fail the run. A scenario with "negative_control": true must fail its expectations.
Standard library only.
"""

import argparse
import collections
import fnmatch
from itertools import islice
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

from harness.diff import canon
from harness.diff import plan
from harness.diff.cell_counts import CellCounts
from harness.diff.records import cell, diff
from harness.suite.records import read_json

REFERENCE, CANDIDATE = "java-ref", "coagulate"
TICK_QUERY_TIMES = re.compile(r"\d+(?:\.\d+)?ms")


# Observations ----------------------------------------------------------------------------------

def normalize_output(step: dict, state: dict):
    """Applies the RCON rules (rcon_timing, game_time_base, unordered_rcon_attributes, entity_uuids) to a step
    output."""
    output = step.get("output")
    if step.get("kind") == "join" and isinstance(step.get("input"), str):
        state.setdefault("players", set()).add(step["input"])
    if step.get("kind") != "rcon" or not isinstance(output, str):
        return output
    value = plan.game_time(output)
    if value is not None and canon.on("game_time_base"):
        # The base is the first query of the scenario steps (the prelude query only if there is none),
        # so that a scenario can freeze the game first and then take its base.
        if "game_time_base" not in state or (step.get("phase") != "prelude" and state.get("base_phase") == "prelude"):
            state["game_time_base"] = value
            state["base_phase"] = step.get("phase", "steps")
        return f"The game time is base+{value - state['game_time_base']} tick(s)"
    if step["input"].strip().startswith("tick query") and canon.on("rcon_timing"):
        return TICK_QUERY_TIMES.sub("<time>", output).split("Percentiles")[0]
    output = canon.rcon_entity_data(step["input"], output)
    return canon.rcon_entity_uuids(output, state)


def lane_failures(scenario: str, definition: dict, results: dict, dirs: dict) -> list:
    """Failures of one lane on its own. They fail the scenario even when both lanes fail the same way,
    because then nothing was compared: a runner error, or step records that are not exactly the plan
    (harness.diff.plan: prelude and steps, step numbers, kinds, inputs, expectations, length)."""
    out = []
    for server in (REFERENCE, CANDIDATE):
        result = results[server]
        if result.get("error"):
            out.append(diff(scenario, "run", f"{dirs[server]}/error", server=dirs[server], detail=result["error"]))
        problems = plan.check(definition, result.get("steps", []))
        if not problems and not result.get("error"):
            joined = {step["input"] for step in result["steps"] if step["kind"] == "join"}
            if joined != result["bots"].keys():
                problems.append("recorded bots do not match the join steps")
        for problem in problems:
            out.append(diff(scenario, "run", f"{dirs[server]}/plan", server=dirs[server], detail=problem))
    return out


STEP_PLAN = ("step", "phase", "kind", "input")


def _same_value(a, b):
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def compare_steps(scenario: str, results: dict, *, counts=None) -> list:
    diffs = []
    states = {server: {} for server in results}
    ref_steps, cand_steps = results[REFERENCE]["steps"], results[CANDIDATE]["steps"]
    if counts is not None:
        counts.outputs += max(len(ref_steps), len(cand_steps))
    # Client errors and disconnects (for example a kick) are compared between the servers, not failed on
    # their own: vanilla kicks too.
    errors = {server: (result.get("error"), {name: (bot.get("errors", []), bot.get("disconnect_reason"))
                                            for name, bot in result.get("bots", {}).items()})
              for server, result in results.items()}
    for name in sorted(set(errors[REFERENCE][1]) | set(errors[CANDIDATE][1])):
        a, b = errors[REFERENCE][1].get(name), errors[CANDIDATE][1].get(name)
        if not _same_value(a, b):
            diffs.append(diff(scenario, "client", name, field="errors", java=a, coagulate=b, cells=[cell("", a, b)]))
    for index in range(max(len(ref_steps), len(cand_steps))):
        if index >= len(ref_steps) or index >= len(cand_steps):
            diffs.append(diff(scenario, "observation", f"step {index}", field="missing",
                              detail="one server did not run this step"))
            continue
        a, b = ref_steps[index], cand_steps[index]
        label = f"step {index} {a['kind']}: {json.dumps(a['input'])[:80]}"
        plan_a = [a.get(k) for k in STEP_PLAN]
        plan_b = [b.get(k) for k in STEP_PLAN]
        if not _same_value(plan_a, plan_b):
            if counts is not None:
                counts.outputs -= 1
            # The two results did not run the same step here: nothing at this index can be compared.
            diffs.append(diff(scenario, "run", f"step {index}", field="misaligned",
                              detail=f"{dict(zip(STEP_PLAN, plan_a))} vs {dict(zip(STEP_PLAN, plan_b))}"))
            continue
        na, nb = normalize_output(a, states[REFERENCE]), normalize_output(b, states[CANDIDATE])
        for server, step, value in ((REFERENCE, a, na), (CANDIDATE, b, nb)):
            if step.get("error"):
                diffs.append(diff(scenario, "observation", label, field="error", server=server, detail=step["error"]))
            if (step["kind"] == "rcon" and step["input"] == "time query gametime"
                    and plan.game_time(step.get("output")) is None):
                diffs.append(diff(scenario, "run", label, server=server, detail="invalid game time reply"))
            if "expect" in step and not _same_value(value, step["expect"]):
                diffs.append(diff(scenario, "expect", label, server=server, step=index, expected=step["expect"], got=value))
        if not _same_value(na, nb):
            diffs.append(diff(scenario, "observation", label, field="output", java=na, coagulate=nb,
                              cells=[cell("", na, nb)]))
    return diffs


# Packets ---------------------------------------------------------------------------------------

def _fields(a, b) -> list:
    if isinstance(a, dict) and isinstance(b, dict):
        return sorted(k for k in a.keys() | b.keys() if k not in a or k not in b or not _same_value(a[k], b[k]))
    return ["value"]


def _maybe_json(value):
    if isinstance(value, str) and value[:1] in "[{":
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def paths(a, b, prefix: str = "", limit: int = 3) -> list:
    """Up to limit (path, reference value, candidate value) where two decoded values differ."""
    a, b = _maybe_json(a), _maybe_json(b)
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for key in _fields(a, b):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in a or key not in b:
                out.append((path, a.get(key, "<missing>"), b.get(key, "<missing>")))
            else:
                out += paths(a[key], b[key], path, limit - len(out))
            if len(out) >= limit:
                break
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        out = []
        for index, (x, y) in enumerate(zip(a, b)):
            if not _same_value(x, y):
                out += paths(x, y, f"{prefix}[{index}]", limit - len(out))
                if len(out) >= limit:
                    break
        return out
    if isinstance(a, str) and isinstance(b, str) and prefix.endswith(("hex", "rest")) and len(a) > 40:
        offset = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b))) // 2
        return [(f"{prefix}@byte {offset}", a[max(0, offset * 2 - 16):offset * 2 + 32], b[max(0, offset * 2 - 16):offset * 2 + 32])]
    return [(prefix or "value", a, b)]


READ_ONLY_COMMANDS = ("data get ", "time query ", "list", "seed", "tick query", "scoreboard players get ")
TRACKER_PACKETS = {"move_entity_pos", "move_entity_pos_rot", "move_entity_rot", "rotate_head", "entity_position_sync",
                   "set_entity_motion"}


def _quiet_boundary(steps: list, k: int) -> bool:
    """The boundary after step k is between two RCON steps that only read (no execute chain: 'execute ...
    run' can change the world) and no game tick passed from the end of step k - 1 to the end of step k + 1
    (the game is frozen or no time passed)."""
    if k < 1 or k + 1 >= len(steps):
        return False
    pair = steps[k:k + 2]
    if any(s.get("kind") != "rcon" or " run " in str(s.get("input", ""))
           or not str(s.get("input", "")).strip().startswith(READ_ONLY_COMMANDS) for s in pair):
        return False
    times = [s.get("end_game_time") for s in steps[k - 1:k + 2]]
    return all(plan.game_time(t) is not None for t in times) and len(set(times)) == 1


def shift_tracker_events(ref: canon.Canonical, cand: canon.Canonical, ref_steps: list, cand_steps: list) -> None:
    """Rule step_boundary_shift: while the game is frozen the server still ticks, and the entity tracker
    sends position updates on its own tick cadence by the wall clock, so between two read-only steps an
    update falls on either side of the barrier (testsuite #800: the same move_entity_pos 1.2 ms before the
    marker in one vanilla run and 18.8 ms after it in the other). An entity tracker packet that one lane has
    one more time in step k and the other lane one more time in step k + 1, with the same payload, is moved
    into step k on the candidate side, only at a quiet boundary in both lanes (_quiet_boundary)."""
    if not canon.on("step_boundary_shift"):
        return
    def counts(canonical, step):
        out = collections.Counter()
        for event in canonical.events:
            if event.step == step and event.name in TRACKER_PACKETS and event.dir == "s2c":
                out[(event.key(), event.text())] += 1
        return out
    last = max([e.step for e in ref.events + cand.events], default=0)
    for k in range(last):
        if not (_quiet_boundary(ref_steps, k) and _quiet_boundary(cand_steps, k)):
            continue
        ra, rb, ca, cb = counts(ref, k), counts(ref, k + 1), counts(cand, k), counts(cand, k + 1)
        for packet in set(ra) | set(rb) | set(ca) | set(cb):
            # Moving one copy in either direction must make both steps equal.
            if ra[packet] == ca[packet] + 1 and rb[packet] + 1 == cb[packet]:
                move, source, target = 1, k + 1, k
            elif ca[packet] == ra[packet] + 1 and cb[packet] + 1 == rb[packet]:
                move, source, target = 1, k, k + 1
            else:
                continue
            for event in cand.events:
                if move and event.step == source and (event.key(), event.text()) == packet:
                    event.step = target
                    move = 0


def compare_traces(scenario: str, player: str, ref: canon.Canonical, cand: canon.Canonical, steps: list,
                   labels: dict | None = None, cand_steps: list | None = None, *, counts=None) -> list:
    """labels: the lane folder of each side (the candidate side is java-ref-N for the vanilla mask).
    cand_steps: the candidate lane's step records (for the rules that need both lanes' step data)."""
    diffs = []
    if cand_steps is not None:
        shift_tracker_events(ref, cand, steps, cand_steps)
    labels = labels or {REFERENCE: REFERENCE, CANDIDATE: CANDIDATE}
    for server, canonical in ((REFERENCE, ref), (CANDIDATE, cand)):
        for problem in canonical.problems:
            diffs.append(diff(scenario, "trace-check", f"{labels[server]}/{player}", server=labels[server], detail=problem))
    by_step = collections.defaultdict(lambda: ([], []))
    for side, canonical in enumerate((ref, cand)):
        for event in canonical.events:
            by_step[event.step][side].append(event)
    for step in sorted(by_step):
        label = _step_label(steps, step)
        ref_events, cand_events = by_step[step]
        give = (0 <= step < len(steps) and steps[step].get("kind") == "rcon"
                and re.match(r"/?(?:minecraft:)?give\s", str(steps[step].get("input")).lstrip()) is not None)
        groups = collections.defaultdict(lambda: ([], []))
        for side, events in enumerate((ref_events, cand_events)):
            for event in events:
                groups[event.key()][side].append(event)
        for key, (ea, eb) in sorted(groups.items()):
            name = key.rsplit("/", 1)[1]
            if name in ("level_chunk_with_light", "light_update"):
                diffs += _keyed_chunks(scenario, player, label, key, ea, eb, counts=counts)
                if name == "light_update":
                    oa, ob = _light_groups(ref_events), _light_groups(cand_events)
                elif not canon.on("chunk_order"):
                    oa = [(e.payload.get("x"), e.payload.get("z")) for e in ea]
                    ob = [(e.payload.get("x"), e.payload.get("z")) for e in eb]
                else:
                    continue
                if oa != ob:
                    diffs.append(diff(scenario, "order", key, field="chunk order", player=player, step=label,
                                      cells=[cell("", oa, ob)]))
                continue
            left, right = [e.text() for e in ea], [e.text() for e in eb]
            if name in canon.PERIODIC and canon.on("timestamps"):
                ta, tb = sorted(set(left)), sorted(set(right))
            elif name == "player_info_update" and step == -1 and canon.on("latency_timing"):
                # The 600-tick latency broadcast runs on the wall clock while frozen: a run near that length
                # ends just before or after the first one (vanilla self runs: one update against none).
                # One run can have one more broadcast than the other (self runs: 1 vs 0, 22 vs 23).
                ta, tb = sorted(left), sorted(right)
                short, long = sorted((left, right), key=len)
                extra = collections.Counter(long) - collections.Counter(short)
                if (extra.total() == 1 and not collections.Counter(short) - collections.Counter(long)
                        and (not short or set(short) == set(long))):
                    ta = tb = []
            else:
                ta, tb = sorted(left), sorted(right)
            if counts is not None:
                counts.events(player, label, key, ta, tb)
            if ta == tb:
                if give and left != right and name not in canon.PERIODIC and ea[0].dir == "s2c":
                    cells = [cell(i, x, y, show=True) for i, (x, y) in enumerate(zip(left, right)) if x != y]
                    sequences = [[i, ea[i].seq, eb[i].seq] for i, *_ in cells]
                    diffs.append(diff(scenario, "order", key, field="give packet order", player=player, step=label,
                                      cells=cells, **_order_sequences(sequences)))
                continue
            first = (ea or eb)[0]
            if len(ta) != len(tb):
                missing = list((collections.Counter(ta) - collections.Counter(tb)).elements())
                extra = list((collections.Counter(tb) - collections.Counter(ta)).elements())
                diffs.append(diff(scenario, "packet", key, field="count", player=player, step=label,
                                  java=len(ta), coagulate=len(tb), first_seq=first.seq,
                                  only_java=[m[:300] for m in missing[:3]], only_coagulate=[m[:300] for m in extra[:3]],
                                  cells=[cell("", ta, tb)]))
                continue
            changed = set()
            sample = None
            for xa, xb in zip(ta, tb):
                if xa != xb:
                    pa, pb = json.loads(xa), json.loads(xb)
                    changed.update(_fields(pa, pb))
                    sample = sample or ((None, xa), (None, xb))
            detail = [f"{p}: {json.dumps(x, default=str)[:120]} vs {json.dumps(y, default=str)[:120]}"
                      for p, x, y in paths(json.loads(sample[0][1]), json.loads(sample[1][1]))]
            for field_name in sorted(changed):
                diffs.append(diff(scenario, "packet", key, field=field_name, player=player, step=label,
                                  first_seq=first.seq, where=detail, cells=[cell("", ta, tb)]))
        if not canon.on("step_order"):
            sa = [e.key() for e in ref_events if e.name not in canon.PERIODIC]
            sb = [e.key() for e in cand_events if e.name not in canon.PERIODIC]
            if sa != sb and sorted(sa) == sorted(sb):
                index = next(i for i, (x, y) in enumerate(zip(sa, sb)) if x != y)
                diffs.append(diff(scenario, "order", "event order", player=player, step=label, field=sa[index],
                                  java=sa[max(0, index - 1):index + 3], coagulate=sb[max(0, index - 1):index + 3],
                                  cells=[cell("", sa, sb)]))
        order_a, seq_a = _client_order(ref_events)
        order_b, seq_b = _client_order(cand_events)
        repeated = give and order_a == order_b
        if repeated:
            order_a, seq_a = _client_order(ref_events, repeated=True)
            order_b, seq_b = _client_order(cand_events, repeated=True)
        if order_a != order_b and sorted(order_a) == sorted(order_b):
            index = next(i for i, (x, y) in enumerate(zip(order_a, order_b)) if x != y)
            key = "s2c give order" if repeated else "s2c first-occurrence order"
            diffs.append(diff(scenario, "order", key, player=player, step=label,
                              java_seq=seq_a[index], coagulate_seq=seq_b[index],
                              field=order_a[index], java=order_a[max(0, index - 1):index + 3],
                              coagulate=order_b[max(0, index - 1):index + 3], cells=[cell("", order_a, order_b)]))
    return diffs


BROADCAST = ("light_update", "block_update", "section_blocks_update")


def _change_chunk(event):
    payload = event.payload
    if event.name == "light_update":
        return payload.get("x"), payload.get("z")
    try:
        first = payload[0] if event.name == "block_update" else payload[0][0]
        return first[0] >> 4, first[2] >> 4
    except (IndexError, KeyError, TypeError):
        return None


def _broadcast_units(events):
    """Rule chunk_broadcast_units: each run of consecutive light and block change packets in a step as the sorted
    list of its packets (kind and chunk); the contents are compared by the per-key comparison. Only a kept packet
    of another kind ends a run: frames that the rules drop or move to another step (item motion, set_time) fall at
    other places in each run (reviewer #7666, #7752)."""
    groups, inside = [], False
    for index, event in enumerate(events):
        if event.name not in BROADCAST:
            inside = False
            continue
        if not inside:
            groups.append((index, []))
            inside = True
        chunk = _change_chunk(event)
        groups[-1][1].append([event.name, list(chunk) if chunk else None])
    return [(start, sorted(packets, key=json.dumps)) for start, packets in groups
            if any(name == "light_update" for name, _ in packets)]


def _light_groups(events):
    """Keep the offset in this step. A dropped or periodic frame also breaks adjacency."""
    if canon.on("chunk_broadcast_units"):
        return _broadcast_units(events)
    groups = []
    previous = None
    for index, event in enumerate(events):
        if event.name != "light_update":
            previous = None
            continue
        if previous is None or event.seq != previous + 1:
            groups.append((index, []))
        groups[-1][1].append((event.payload.get("x"), event.payload.get("z")))
        previous = event.seq
    if canon.on("light_update_order"):
        for _, coords in groups:
            if len(set(coords)) == len(coords) and all(None not in pair for pair in coords):
                coords.sort()
    return groups


def _section_examples(ea, eb):
    for left, right in zip(ea, eb):
        if not left.sections or not right.sections:
            continue
        for y in sorted(left.sections.keys() | right.sections.keys()):
            a, b = left.sections.get(y), right.sections.get(y)
            if a == b:
                continue
            detail = {"section_y": y, "java_seq": left.seq, "coagulate_seq": right.seq}
            if a is None or b is None:
                detail["missing"] = "java" if a is None else "coagulate"
            else:
                if a.block_count != b.block_count:
                    detail["block_count"] = {"java": a.block_count, "coagulate": b.block_count}
                if a.fluid_count != b.fluid_count:
                    detail["fluid_count"] = {"java": a.fluid_count, "coagulate": b.fluid_count}
                if a.blocks != b.blocks:
                    detail["blocks"] = "values"
                elif a.block_encoding != b.block_encoding:
                    detail["blocks"] = "encoding"
                if a.biomes != b.biomes:
                    detail["biomes"] = "values"
                elif a.biome_encoding != b.biome_encoding:
                    detail["biomes"] = "encoding"
            yield detail


def _light_examples(ea, eb):
    def states(event):
        bottom, sky, block, empty_sky, empty_block = event.light_masks
        for kind, data, empty in (("sky", sky, empty_sky), ("block", block, empty_block)):
            for bit in range((data | empty).bit_length()):
                if (data | empty) >> bit & 1:
                    yield (bottom + bit, kind), "array" if data >> bit & 1 else "empty"

    for left, right in zip(ea, eb):
        if not left.light_masks or not right.light_masks or left.light_masks == right.light_masks:
            continue
        a, b = dict(states(left)), dict(states(right))
        for section, kind in sorted(a.keys() | b.keys()):
            reference = a.get((section, kind), "absent")
            candidate = b.get((section, kind), "absent")
            if reference != candidate:
                yield {"section_y": section, "light": kind, "java": reference, "coagulate": candidate,
                       "java_seq": left.seq, "coagulate_seq": right.seq}


def _keyed_chunks(scenario: str, player: str, label: str, key: str, ea: list, eb: list, *, counts=None) -> list:
    """Rule chunk_order: chunks are keyed by coordinates; report missing, extra and changed chunks."""
    def by_coords(events):
        out = collections.defaultdict(list)
        lighting = collections.defaultdict(list)
        for event in events:
            payload = event.payload
            if "x" not in payload:
                payload = {"x": "?", "z": f"seq {event.seq}", "sha1": json.dumps(payload)}
            coord = payload["x"], payload["z"]
            out[coord].append(payload)
            lighting[coord].append(event)
        return out, lighting
    (a, left), (b, right) = by_coords(ea), by_coords(eb)
    groups = {"missing in coagulate": [], "only in coagulate": [], "count": []}
    for coords in sorted(set(a) | set(b), key=lambda c: (c[0] == "?", c)):
        if counts is not None:
            left_values, right_values = ([json.dumps(p.get("parts", p.get("sha1")), sort_keys=True)
                                          for p in side.get(coords, ())] for side in (a, b))
            counts.events(player, label, key, left_values, right_values, coords)
        if coords not in b:
            groups["missing in coagulate"].append(coords)
        elif coords not in a:
            groups["only in coagulate"].append(coords)
        elif len(a[coords]) != len(b[coords]):
            groups["count"].append(coords)
        else:
            changed = set()
            for pa, pb in zip(a[coords], b[coords]):
                if "parts" in pa and "parts" in pb:
                    changed.update(_fields(pa["parts"], pb["parts"]))
                elif "parts" in pa or "parts" in pb or pa["sha1"] != pb["sha1"]:
                    changed.add("bytes")
            for part in sorted(changed):
                groups.setdefault(f"bytes:{part}", []).append(coords)
    differences = []
    for field_name, items in groups.items():
        if not items:
            continue
        difference = diff(scenario, "packet", key, field=field_name, player=player, step=label, count=len(items),
                          examples=[f"{x},{z}" for x, z in items[:5]], coords=[list(c) for c in items],
                          cells=[cell(list(c), a.get(c), b.get(c)) for c in items])
        if field_name in ("bytes:light", "bytes:bytes", "bytes:sections"):
            sections = field_name == "bytes:sections"
            describe = _section_examples if sections else _light_examples
            details = ({"chunk": list(c), **detail} for c in items for detail in describe(left[c], right[c]))
            examples = list(islice(details, 5))
            if examples:
                difference["sections" if sections else "light_masks"] = examples
        differences.append(difference)
    return differences


def _client_order(events: list, *, repeated: bool = False) -> tuple:
    seen, order, sequences = set(), [], []
    for event in events:
        if event.dir != "s2c" or event.name in canon.PERIODIC or event.name in ("level_chunk_with_light", "light_update"):
            continue
        if repeated or event.key() not in seen:
            seen.add(event.key())
            order.append(event.key())
            sequences.append(event.seq)
    return order, sequences


def _step_label(steps: list, index: int) -> str:
    if 0 <= index < len(steps):
        step = steps[index]
        return f"step {index} {step['kind']}: {json.dumps(step['input'])[:60]}"
    return f"step {index}"


# Known differences -----------------------------------------------------------------------------

def load_known(path: str) -> list:
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        return []
    with open(path) as handle:
        entries = json.load(handle)["differences"]
    required = {"id", "scenario", "kind", "key", "field", "first", "cause", "owner"}
    for entry in entries:
        missing = required - set(entry)
        if missing:
            raise ValueError(f"known difference {entry.get('id')} misses {sorted(missing)}")
    return entries


def _match(value: str, patterns) -> bool:
    """patterns: one glob or a list of globs."""
    return any(fnmatch.fnmatchcase(value, p) for p in ([patterns] if isinstance(patterns, str) else patterns))


def classify(diffs: list, known: list, scenarios_run: set) -> tuple[list, list, list]:
    used = set()
    unknown = []
    for d in diffs:
        for entry in known:
            if (_match(d["scenario"], entry["scenario"]) and _match(d["kind"], entry["kind"])
                    and _match(d["key"], entry["key"]) and _match(d["field"], entry["field"])
                    and ("server" not in entry or entry["server"] == d.get("server"))):
                d["known"] = entry["id"]
                used.add(entry["id"])
                break
        else:
            unknown.append(d)
    stale = [e for e in known if e["id"] not in used and any(_match(s, e["scenario"]) for s in scenarios_run)]
    return [d for d in diffs if "known" in d], unknown, stale


# Run -------------------------------------------------------------------------------------------

def read_result(path, scenario, server):
    with open(path) as handle:
        result = read_json(handle.read())
    if not isinstance(result, dict) or result.get("scenario") != scenario or result.get("server") != server:
        raise ValueError(f"expected {scenario} on {server}")
    steps, bots = result.get("steps"), result.get("bots")
    if not isinstance(steps, list) or not isinstance(bots, dict) or result.get("errors"):
        raise ValueError("invalid runner steps, bots or errors")
    started, finished = result.get("started"), result.get("finished")
    if "started" in result or "finished" in result:
        if type(started) not in (int, float) or type(finished) not in (int, float) or started > finished:
            raise ValueError("invalid runner time window")
    previous = started
    for step in steps:
        if (not isinstance(step, dict) or not isinstance(step.get("kind"), str)
                or "input" not in step or "output" not in step or type(step.get("start")) not in (int, float)
                or step["kind"] in ("rcon", "join") and not isinstance(step["input"], str)
                or step["kind"] in ("rcon", "freeze_at", "wait_until") and not step.get("error") and not isinstance(step["output"], str)):
            raise ValueError("invalid runner step")
        start = step["start"]
        end = step.get("end", start)
        if (type(end) not in (int, float) or end < start or previous is not None and start < previous
                or finished is not None and end > finished):
            raise ValueError("invalid runner step time")
        previous = end
    for name, bot in bots.items():
        if (not re.fullmatch(r"[A-Za-z0-9_]{1,16}", name) or not isinstance(bot, dict)
                or not isinstance(bot.get("errors"), list)):
            raise ValueError("invalid runner bot")
        if bot.get("local_port") and (type(bot["local_port"]) is not int or not 1 <= bot["local_port"] <= 65535
                                      or started is None):
            raise ValueError("invalid trace port or time window")
    return result


def read_definition(folder):
    with open(os.path.join(folder, "scenario.json")) as handle:
        definition = read_json(handle.read())
    return validate_definition(definition, os.path.basename(os.path.normpath(folder)))


def validate_definition(definition, name):
    if (not isinstance(definition, dict) or definition.get("name", name) != name
            or any(type(definition.get(key, False)) is not bool for key in ("negative_control", "capture_only"))
            or type(definition.get("reference_runs", 1)) is not int or definition.get("reference_runs", 1) < 1
            or not isinstance(definition.get("strict_rules", []), list)
            or not all(isinstance(rule, str) for rule in definition.get("strict_rules", []))):
        raise ValueError("invalid scenario definition")
    plan.validate_scenario(definition)
    return definition


def compare_scenario(folder: str, candidate_dir: str = CANDIDATE, *, self_test=False, skip_capture=False) -> dict:
    """candidate_dir: the folder compared with java-ref (coagulate, or java-ref-2 for the vanilla mask)."""
    try:
        definition = read_definition(folder)
    except (OSError, ValueError, RecursionError) as error:
        name = os.path.basename(os.path.normpath(folder))
        return {"scenario": name, "diffs": [diff(name, "run", "scenario.json", detail=str(error))],
                "unstable": [], "negative_control": False}
    if skip_capture and definition.get("capture_only"):
        return {"scenario": os.path.basename(folder), "ok": True, "capture_only": True}
    previous = set(canon.SCENARIO_DISABLED)
    canon.SCENARIO_DISABLED.clear()
    canon.SCENARIO_DISABLED.update(definition.get("strict_rules", []))
    try:
        return _compare_scenario(folder, candidate_dir, self_test, definition)
    finally:
        canon.SCENARIO_DISABLED.clear()
        canon.SCENARIO_DISABLED.update(previous)


def _compare_scenario(folder: str, candidate_dir: str, self_test: bool, definition: dict) -> dict:
    scenario = os.path.basename(folder.rstrip("/"))
    results, canonicals = {}, {}
    dirs = {REFERENCE: REFERENCE, CANDIDATE: candidate_dir}
    for server in (REFERENCE, CANDIDATE):
        path = os.path.join(folder, dirs[server], "result.json")
        if not os.path.isfile(path):
            return {"scenario": scenario, "diffs": [diff(scenario, "run", f"{dirs[server]}/missing", detail=f"no {path}")],
                    "unstable": [], "negative_control": False}
        label = dirs[server]
        expected = REFERENCE if self_test or label.startswith("java-ref-") else label
        try:
            results[server] = read_result(path, scenario, expected)
        except (OSError, ValueError, RecursionError) as error:
            return {"scenario": scenario, "diffs": [diff(scenario, "run", f"{label}/result",
                    server=label, detail=str(error))], "unstable": [], "negative_control": False}
    diffs = lane_failures(scenario, definition, results, dirs)
    # Traces are paired by step: with a lane that is not the plan (or has a runner error) the pairing
    # means nothing, so the traces are not compared; the lane failure already fails the scenario.
    pair_traces = not diffs
    counts = CellCounts()
    diffs += compare_steps(scenario, results, counts=counts)
    players = sorted(set(results[REFERENCE].get("bots", {})) | set(results[CANDIDATE].get("bots", {})))
    for server in (REFERENCE, CANDIDATE):
        starts = [s["start"] for s in results[server]["steps"]]
        commands = step_commands(results[server]["steps"])
        for player in players:
            path = os.path.join(folder, dirs[server], "traces", f"{player}.jsonl")
            if os.path.isfile(path):
                canonicals[(server, player)] = canon.canonicalize(path, players, starts, commands,
                                                                  real_client=definition.get("client") == "vanilla")
    for server in (REFERENCE, CANDIDATE):
        lane = {p: c for (s, p), c in canonicals.items() if s == server}
        for problem in canon.chat_time_problems(lane) + canon.chat_session_problems(lane):
            diffs.append(diff(scenario, "trace-check", f"{dirs[server]}/chat", server=dirs[server], detail=problem))
    for player in players if pair_traces else []:
        if (REFERENCE, player) in canonicals and (CANDIDATE, player) in canonicals:
            diffs += compare_traces(scenario, player, canonicals[(REFERENCE, player)], canonicals[(CANDIDATE, player)],
                                    results[REFERENCE]["steps"], dirs, results[CANDIDATE]["steps"], counts=counts)
        else:
            lanes = [dirs[s] for s in (REFERENCE, CANDIDATE) if (s, player) not in canonicals]
            diffs.append(diff(scenario, "run", f"traces/{player}", detail=f"no trace in {', '.join(lanes)}"))
    worlds = [os.path.join(folder, dirs[s], "world") for s in (REFERENCE, CANDIDATE)]
    saves = any("save" in step for step in definition.get("steps", []))
    if all(os.path.isdir(w) for w in worlds):
        from harness.diff import worlddiff
        diffs += worlddiff.compare_worlds(scenario, *worlds, counts=counts)
    elif saves:
        for server, world in zip((REFERENCE, CANDIDATE), worlds):
            if not os.path.isdir(world):
                diffs.append(diff(scenario, "run", f"{dirs[server]}/world", server=dirs[server],
                                  detail="the scenario saves, but there is no saved world"))
    elif any(os.path.isdir(w) for w in worlds):
        diffs.append(diff(scenario, "world", "world folder", field="missing",
                          detail="only one server produced a saved world"))
    unstable = []
    before = None
    if candidate_dir == CANDIDATE:
        evidence = []
        for lane, lane_diffs in reference_lane_diffs(folder, definition):
            failures = [d for d in lane_diffs if _is_failure(d)]
            if failures:
                # A failed vanilla lane is no evidence for the mask, and its failure fails the scenario.
                diffs += [dict(d, key=f"{lane}: {d['key']}") for d in failures]
            else:
                evidence += [dict(d, lane=lane) for d in lane_diffs]
        if evidence:
            before = counts.differing(diffs)
            diffs, unstable = mask_vanilla_unstable(diffs, evidence)
    if definition.get("negative_control"):
        required = {(server, index) for index, step in enumerate(plan.steps(definition)) if "expect" in step
                    for server in (REFERENCE, CANDIDATE)}
        detected = {(d.get("server"), d.get("step")) for d in diffs if d["kind"] == "expect"}
        if not required or required != detected:
            diffs.append(diff(scenario, "run", "negative control", detail="expected every assertion to fail on both lanes"))
    return {"scenario": scenario, "diffs": diffs, "unstable": unstable, "cells": counts.report(diffs, before),
            "negative_control": bool(definition.get("negative_control"))}


SECOND_REFERENCE = "java-ref-2"


def reference_lane_diffs(folder: str, definition: dict) -> list:
    """(lane, diffs of java-ref against that lane) for exactly the extra vanilla lanes that the scenario
    declares ("reference_runs": N gives java-ref-2 ... java-ref-N). A declared lane without a result and
    an extra lane that the scenario does not declare are run failures."""
    declared = [f"java-ref-{index}" for index in range(2, int(definition.get("reference_runs", 1)) + 1)]
    out = []
    for lane in declared:
        out.append((lane, compare_scenario(folder, lane)["diffs"]))
    present = sorted(d for d in os.listdir(folder) if d.startswith("java-ref-") and os.path.isdir(os.path.join(folder, d)))
    for lane in present:
        if lane not in declared:
            out.append((lane, [diff(os.path.basename(folder.rstrip("/")), "run", f"{lane}/undeclared",
                                    detail="a vanilla lane that the scenario does not declare (reference_runs)")]))
    return out


def _is_failure(d: dict) -> bool:
    return d["kind"] in NEVER_MASKED or d.get("field") == "error"


def step_commands(steps: list) -> list:
    return [s["input"] if s.get("kind") == "rcon" else None for s in steps]


def _mask_key(d: dict) -> tuple:
    return (d["kind"], d["key"], d["field"], d.get("player"), d.get("step"))


# Differences that a vanilla-vs-vanilla difference can never mask: harness and decode failures and
# wrong expectations are failures on their own.
NEVER_MASKED = {"run", "expect", "trace-check"}


def _order_sequences(sequences):
    _, java, candidate = sequences[0]
    return {"first_seq": java, "java_seq": java, "coagulate_seq": candidate, "order_sequences": sequences}


def _world_chunk(place):
    if _is_block(place):
        return [place[0] >> 4, place[2] >> 4]
    return [place[0], place[1]]


def _cell_example(difference, item):
    place = item[0]
    if difference.get("key") == "chunk typed value":
        return f"chunk {place[0]},{place[1]} {json.dumps(place[2])}: {item[3]} vs {item[4]}"[:300]
    if difference.get("field") == "content" and str(difference.get("key", "")).startswith("file "):
        return f"{json.dumps(place[1])}: {item[3][:80]} vs {item[4][:80]}"
    if len(item) <= 3:
        return f"{place[0]},{place[1]}"
    if _is_block(place):
        return f"{place[0]},{place[1]},{place[2]}: {item[3]} vs {item[4]}"
    return f"chunk {place[0]},{place[1]}: {item[3][:150]} vs {item[4][:150]}"


def _cell_subset(difference, cells):
    out = dict(difference, cells=cells)
    if "count" in difference:
        out["count"] = len(cells)
    if "order_sequences" in difference:
        indices = {item[0] for item in cells}
        out.update(_order_sequences([row for row in difference["order_sequences"] if row[0] in indices]))
    if "coords" in difference:
        coords = [cell[0] for cell in cells]
        out.update(coords=coords, examples=[f"{x},{z}" for x, z in coords[:5]])
        if "count" in difference:
            out["count"] = len(coords)
        for field in ("sections", "light_masks"):
            if field in difference:
                out[field] = [example for example in difference[field] if example["chunk"] in coords]
        return out
    if "chunks" in difference and difference.get("key") == "chunk typed value":
        out.update(chunks=[[cell[0][0], cell[0][1]] for cell in cells],
                   examples=[_cell_example(difference, cell) for cell in cells[:3]])
        return out
    if "chunks" in difference:
        chunks = sorted({tuple(_world_chunk(cell[0])) for cell in cells})
        examples, seen = [], set()
        for cell in cells:
            chunk = tuple(_world_chunk(cell[0]))
            if chunk in seen:
                continue
            seen.add(chunk)
            examples.append(_cell_example(difference, cell))
            if len(examples) == 3:
                break
        out.update(chunks=[list(chunk) for chunk in chunks], examples=examples)
        if "count" in difference:
            out["count"] = len(chunks)
        return out
    if "examples" in difference:
        out["examples"] = [_cell_example(difference, cell) for cell in cells[:3]]
    return out


def mask_vanilla_unstable(diffs: list, vanilla_diffs: list) -> tuple[list, list]:
    """Rule vanilla_unstable: vanilla_diffs are the comparisons of java-ref with each extra vanilla run
    (java-ref-2, java-ref-3, ...). A cell of a difference (kind, key, field, player, step) is masked only
    when one of those comparisons has the same cell: the same place, the same java-ref value, and the
    Coagulate value equal to that vanilla run's value. Other cells stay. A remaining cell at a place where
    vanilla varies is a "third value": the difference lists it with the vanilla values."""
    if not canon.on("vanilla_unstable"):
        return diffs, []
    allowed = collections.defaultdict(dict)
    varying = collections.defaultdict(dict)
    for v in vanilla_diffs:
        if v["kind"] not in NEVER_MASKED and v.get("field") != "error":
            for item in v.get("cells", []):
                allowed[_mask_key(v)].setdefault(_cell_key(item), v.get("lane", "java-ref-2"))
                values = varying[_mask_key(v)].setdefault(json.dumps(item[0]), set())
                values.update(_shown(item))
    kept, masked = [], []
    for d in diffs:
        cells = d.get("cells") or []
        if d["kind"] in NEVER_MASKED or d.get("field") == "error" or not cells:
            kept.append(d)
            continue
        key = _mask_key(d)
        # One pass with a flag per cell: a run where Coagulate differs everywhere has millions of cells, and a
        # list membership test per cell made this quadratic (runs that never finished).
        is_allowed = [_cell_key(c) in allowed[key] for c in cells]
        remaining = [c for c, hide in zip(cells, is_allowed) if not hide]
        hidden = [c for c, hide in zip(cells, is_allowed) if hide]
        third = [dict({"place": c[0], "coagulate": _shown(c)[-1], "vanilla": sorted(varying[key][json.dumps(c[0])])},
                      **({"chunk": [c[0][0] >> 4, c[0][2] >> 4]} if _is_block(c[0]) else {}))
                 for c in remaining if json.dumps(c[0]) in varying[key]]
        evidence = [{"place": c[0], "values": _shown(c), "vanilla_lane": allowed[key][_cell_key(c)]} for c in hidden]
        if not remaining:
            masked.append(dict(d, evidence=evidence))
            continue
        out = dict(d)
        if len(remaining) < len(cells):
            out = _cell_subset(d, remaining)
            out["masked_cells"] = len(hidden)
            masked.append(dict(_cell_subset(d, hidden), evidence=evidence))
        if third:
            out["third_values"] = third
        kept.append(out)
    return kept, masked


def _is_block(place) -> bool:
    return isinstance(place, list) and len(place) == 3 and all(isinstance(v, int) for v in place)


def _shown(item: list) -> list:
    """The readable values of a cell (java-ref value, other value) if it has them, else the hashes."""
    return [str(v) for v in (item[3:5] if len(item) >= 5 else item[1:3])]


def _masked_entry(d: dict) -> dict:
    """A masked difference for the report: where it is and which vanilla run shows the same value there."""
    evidence = d.get("evidence", [])
    out = {k: d.get(k) for k in ("kind", "key", "field", "player", "step")}
    out.update(cells=len(evidence), evidence=evidence)
    return out


def _brief(d: dict) -> dict:
    """A difference for report.json: complete, with the number of cells. Only the terminal summary is
    short."""
    return dict(d, cell_count=len(d["cells"])) if d.get("cells") else d


def _cell_key(item: list) -> str:
    return json.dumps(item[:3], sort_keys=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run", help="run folder")
    parser.add_argument("--known", default=os.path.join(HERE, "..", "known-differences.json"))
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--self", action="store_true", help="expect vanilla in both lanes")
    args = parser.parse_args()

    known = load_known(args.known)
    folders = sorted(os.path.join(args.run, d) for d in os.listdir(args.run)
                     if os.path.isfile(os.path.join(args.run, d, "scenario.json")))
    report = {"run": args.run, "self_test": args.self, "scenarios": [], "stale_known": []}
    # A run folder without scenarios compared nothing: that is a failure, not a pass.
    all_ok = bool(folders)
    if not folders:
        print(f"FAIL: no scenario folders in {args.run}")
    positive = set()
    used = set()
    for folder in folders:
        result = compare_scenario(folder, self_test=args.self, skip_capture=True)
        result.setdefault("cells", CellCounts().report([]))
        if result.get("capture_only"):
            report["scenarios"].append(result)
            continue
        diffs = result["diffs"]
        if result["negative_control"]:
            detected = {d.get("server") for d in diffs if d["kind"] == "expect"}
            ok = detected >= {REFERENCE, CANDIDATE} and all(d["kind"] == "expect" for d in diffs)
            entry = {"scenario": result["scenario"], "negative_control": True, "ok": ok,
                     "detected_on": sorted(s for s in detected if s), "diffs": len(diffs)}
        else:
            known_diffs, unknown, _ = classify(diffs, known, {result["scenario"]})
            positive.add(result["scenario"])
            used.update(d["known"] for d in known_diffs)
            ok = not unknown
            unknown = [_brief(d) for d in unknown]
            entry = {"scenario": result["scenario"], "ok": ok, "known": len(known_diffs), "unknown": unknown,
                     "known_ids": sorted({d["known"] for d in known_diffs}), "unstable_in_vanilla": len(result.get("unstable", [])),
                     "masked_in_vanilla": [_masked_entry(d) for d in result.get("unstable", [])]}
            if args.verbose:
                entry["known_diffs"] = known_diffs
        entry["cells"] = result["cells"]
        all_ok = all_ok and ok
        report["scenarios"].append(entry)
    _, _, stale = classify([], [entry for entry in known if entry["id"] not in used], positive)
    report["stale_known"] = [e["id"] for e in stale]
    all_ok = all_ok and not stale
    report["ok"] = all_ok
    with open(os.path.join(args.run, "report.json"), "w") as handle:
        json.dump(report, handle, indent=1, default=str)
    print_summary(report)
    sys.exit(0 if all_ok else 1)


def print_summary(report: dict) -> None:
    label = "Reference self-test" if report["self_test"] else "Differential run"
    print(f"== {label}: {report['run']}")
    for entry in report["scenarios"]:
        state = "PASS" if entry["ok"] else "FAIL"
        if entry.get("negative_control"):
            print(f"{state} {entry['scenario']}: negative control, detected on {', '.join(entry['detected_on']) or 'nothing'}")
            continue
        if entry.get("capture_only"):
            print(f"---- {entry['scenario']}: capture only (not compared)")
            continue
        unstable = f", {entry['unstable_in_vanilla']} unstable in vanilla" if entry.get("unstable_in_vanilla") else ""
        print(f"{state} {entry['scenario']}: {entry['known']} known ({', '.join(entry['known_ids']) or '-'}), "
              f"{len(entry['unknown'])} unknown{unstable}")
        for d in entry["unknown"][:10]:
            extra = {k: v for k, v in d.items() if k not in ("scenario", "kind", "key", "field")}
            print(f"    unknown {d['kind']} {d['key']} [{d['field']}] {json.dumps(extra, default=str)[:400]}")
        if len(entry["unknown"]) > 10:
            print(f"    ... {len(entry['unknown']) - 10} more in report.json")
    if report["stale_known"]:
        print(f"FAIL stale known differences (no longer seen): {', '.join(report['stale_known'])}")
    print("RESULT:", "PASS" if report["ok"] else "FAIL")


if __name__ == "__main__":
    main()
