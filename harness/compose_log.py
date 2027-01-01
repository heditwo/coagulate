"""Identify container output in a merged docker compose logs --no-color capture."""

from pathlib import Path
import re
import sys


def has_output(path: Path, service: str) -> bool:
    prefix = re.compile(re.escape(service.encode()) + rb"-[1-9][0-9]*[ \t]*[|]\s*\S")
    with path.open("rb") as lines:
        return any(prefix.match(line) for line in lines)


if __name__ == "__main__":
    sys.exit(int(not has_output(Path(sys.argv[1]), sys.argv[2])))
