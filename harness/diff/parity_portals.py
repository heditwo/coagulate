"""Verify the suite's isolated End and Nether portal transfers at every frozen tick."""

from harness.diff import plan
from harness.diff.parity_map import PORTAL_VARIANT
from harness.suite import portals, results
from harness.suite.parity_map import probes as manifest_probes
from harness.suite.records import same_input
from harness.suite.scenario import CONTROL_REPLIES, authored, compile_case

SETUP = {
    "the_end": (
        "Marked 2 chunks in minecraft:the_end from [6, -1] to [6, 0] to be force loaded",
        "Successfully filled 25 block(s)", "No blocks were filled", "Successfully filled 25 block(s)",
        "Changed the block at 98, 110, -2", "Changed the block at 0, -59, 0", "Summoned new Pig"),
    "the_nether": (
        "Successfully filled 20 block(s)", "Successfully filled 6 block(s)",
        "Changed the block at 1, -58, 0", "Summoned new Pig"),
}


def scenario(probes):
    if len(probes) != 1 or not any(same_input(probes[0], row) for row in manifest_probes("portals", PORTAL_VARIANT)):
        raise ValueError("expected one portal probe from the generated manifest")
    probe, = probes
    details = probe["details"]
    key = details["case"]
    if key not in portals.DESTINATIONS or details["destination"] != "minecraft:" + portals.DESTINATIONS[key]:
        raise ValueError("wrong portal destination")
    area, name = key.split("--")
    case = next((case for a, n, case in authored("fast") if (a, n) == (area, name)), None)
    if case is None or details["ticks"] != list(range(case["ticks"] + 1)):
        raise ValueError("wrong portal tick plan")
    compiled = compile_case(area, name, case)
    if compiled["profile"] != "flat":
        raise ValueError("expected a flat portal world")
    plan.freeze_suite_case(compiled)
    indices = results.observation_indices(compiled)
    owners = {len(plan.PRELUDE) + i: (probe, *compiled["steps"][i]["note"]) for i in indices}
    return compiled, owners


def observations(case, owners, result):
    records = result["steps"]
    if (result.get("error") or result.get("errors") or result.get("bots") != {}
            or result.get("scenario") != case["name"] or plan.check(case, records)):
        raise ValueError("incomplete portal lane")
    plan.require_flat_prelude(case, records)
    setup = iter(SETUP[portals.DESTINATIONS[case["name"]]])
    offset = len(plan.PRELUDE)
    indices = {i - offset for i in owners}
    transfer = portals.transfer_steps(case, indices)
    reads = {}
    clock = None
    for i, record in enumerate(records):
        output = record.get("output")
        if record.get("error") or record.get("errors") or not isinstance(output, str):
            raise ValueError(f"failed portal step {i}")
        if i < offset:
            continue
        tick, field = case["steps"][i - offset]["note"]
        if field == "freeze":
            plan.require_probe_setup([record])
        elif field == "clock":
            clock = plan.game_time(output)
            if clock != plan.FREEZE_TIME + tick:
                raise ValueError(f"wrong portal clock at tick {tick}")
        elif i in owners:
            probe, planned, label = owners[i]
            if (clock != plan.FREEZE_TIME + tick or (tick, field) != (planned, label)
                    or field == "portal" and output != "Test passed"
                    or field == "dragon" and output != portals.ABSENT):
                raise ValueError(f"invalid portal observation at step {i}")
            reads.setdefault((probe["id"], "live", tick), {})[field] = output
        else:
            expected = next(setup, None) if field == "setup" else CONTROL_REPLIES.get(field)
            if output != expected:
                raise ValueError(f"invalid portal {field} reply at step {i}")
    if next(setup, None) is not None or len(reads) != len(transfer):
        raise ValueError("missing portal setup or observations")
    failure = portals.transfer_failure(transfer, records, offset, indices)
    if failure is not None:
        raise ValueError(f"invalid portal transfer at step {offset + failure}")
    return reads
