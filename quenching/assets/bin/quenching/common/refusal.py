"""What kind of refusal a code of a spec store is, for the stores, the verbs and the portal alike."""
from __future__ import annotations

#: What happened to the call a store refused, by code; any other code is `refused`, which wrote nothing and
#: will refuse again. `stale`: what it read moved, so reading again may be enough. `unanswered`: nobody knows
#: whether it was written. `unreachable`: the store did not answer, and nothing was written.
_KINDS = {"sp-git-stale-write": "stale", "sp-pg-stale-write": "stale",
          "sp-git-push-unanswered": "unanswered", "sp-pg-unanswered": "unanswered",
          "sp-git-fetch-failed": "unreachable", "sp-pg-unreachable": "unreachable"}


def refusal_kind(err: dict | None) -> str:
    """The kind of a refusal, or of the payload a verb answered with its code. Who acts on one asks this,
    and never the codes of a store."""
    return _KINDS.get(str((err or {}).get("code")), "refused")
