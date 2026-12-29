"""Dump JaCoCo before the scenario releases its Compose project."""

import os
from pathlib import Path

from harness.diff import orchestrate


def with_recording(run):
    def record(args, out, env):
        result = run(args, out, env)
        name = Path(out).name
        orchestrate.compose("exec", "-T", "-u", str(os.getuid()), "java-ref", "java", "-Xmx64m",
                            "-jar", "/suite/cli.jar", "dump", "--address", "127.0.0.1",
                            "--destfile", f"/record/{name}.exec", env=env)
        return result

    return record


if __name__ == "__main__":
    orchestrate.run_locked = with_recording(orchestrate.run_locked)
    orchestrate.main()
