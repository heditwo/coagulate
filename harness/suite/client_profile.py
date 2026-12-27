"""Select the real client's session service from the lab profile."""

import re

from harness.config.render import read_overrides


def online(profile):
    if not re.fullmatch("[a-z0-9-]+", profile):
        raise ValueError("Invalid client profile")
    try:
        mode = read_overrides(profile).get("online-mode", "true").lower()
    except SystemExit as error:
        raise ValueError(str(error)) from error
    if mode not in ("true", "false"):
        raise ValueError("Invalid online-mode in client profile")
    return mode == "true"
