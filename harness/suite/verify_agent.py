"""Use the harness self-test with a stock first JVM and a seeded second JVM."""

import json
from pathlib import Path
import sys

from harness.diff import orchestrate


def start_lanes(start, folder):
    lanes = iter(("stock", "seeded"))

    def fresh(server, env):
        lane = next(lanes)
        if server != "java-ref":
            raise ValueError("Agent verification requires two vanilla lanes")
        opts = env["COAGULATE_JAVA_EXTRA_OPTS"].split()
        if lane == "stock":
            opts = [opt for opt in opts if not opt.startswith("-javaagent:")]
        start(server, dict(env, COAGULATE_JAVA_EXTRA_OPTS=" ".join(opts)))
        (folder / f"{lane}.json").write_text(json.dumps(opts))

    return fresh


if __name__ == "__main__":
    folder = Path(sys.argv[sys.argv.index("--out") + 1])
    orchestrate.fresh_server = start_lanes(orchestrate.fresh_server, folder)
    orchestrate.main()
