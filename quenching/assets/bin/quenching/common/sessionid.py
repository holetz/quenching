"""The session id a lock or a reservation names, read from the environment in one place.

OpenCode exports `OPENCODE_SESSION_ID`, Claude Code `CLAUDE_CODE_SESSION_ID`; `CLAUDE_SESSION_ID` is
kept for compatibility. An explicit id wins, then the three in that order. No id is `None`, never
a guess: the caller writes `-` and says the protection that needs the id is inert.
"""
from __future__ import annotations

import os

SESSION_ENVS = ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID")
NONE = "-"


def current_session(explicit: str | None = None) -> str | None:
    """`explicit`, else the first non-empty of `SESSION_ENVS`, else `None`."""
    if explicit:
        return explicit
    for name in SESSION_ENVS:
        value = os.environ.get(name)
        if value:
            return value
    return None
