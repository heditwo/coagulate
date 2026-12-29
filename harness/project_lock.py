"""Share machine-local Compose project locks across lab runners."""

from contextlib import ExitStack
import datetime
import fcntl
import os
import re
import sys


def lock_folder() -> str:
    # Machine-local and not synced between machines: flock only protects processes on one machine.
    return os.environ.get("COAGULATE_LOCK_DIR") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "coagulate", "locks")


def lock_project(project: str, lock_dir=None):
    """Takes the lock of one Compose project for the whole run, or returns None when another process has
    it. Every reset (rm, volume rm, --force-recreate) happens under this lock, so two runs can never reset
    each other's servers. The kernel releases it when the process ends, also after a crash."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise ValueError(f"Invalid Compose project name: {project!r}")
    if lock_dir is None:
        lock_dir = lock_folder()
    os.makedirs(lock_dir, exist_ok=True)
    with ExitStack() as cleanup:
        handle = cleanup.enter_context(open(os.path.join(lock_dir, f"compose-{project}.lock"), "a+"))
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.seek(0)
            owner = handle.read().strip()
            print(f"Compose project {project} is in use by another run ({owner or 'unknown'})",
                  file=sys.stderr)
            return None
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid {os.getpid()} since {datetime.datetime.now(datetime.timezone.utc).isoformat()}\n")
        handle.flush()
        cleanup.pop_all()
        return handle
