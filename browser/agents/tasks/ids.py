"""The ids agents give what they ask for (requests, submissions, widgets, fields)."""

import re


def stable_id(value, limit=64):
    """Whether value is 1 to limit letters, digits, "_" or "-"."""
    return (
        isinstance(value, str)
        and re.fullmatch(r"[A-Za-z0-9_-]{1," + str(limit) + r"}", value) is not None
    )
