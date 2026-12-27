"""Cache files that several worktrees share: locks, and files that are replaced in one step."""

import contextlib
import fcntl
import os
import tempfile


@contextlib.contextmanager
def locked(path):
    """Holds an exclusive lock on the file at path (made when missing) until the block ends."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def replace_file(path, write):
    """Calls write(file) on a new temporary file next to path, then renames it to path. Each call
    has its own temporary file, so a reader sees the old or the new file, never a part of one."""
    folder, name = os.path.split(path)
    fd, tmp = tempfile.mkstemp(prefix=".%s." % name, suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "wb") as f:
            write(f)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.remove(tmp)
        raise
