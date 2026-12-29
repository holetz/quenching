"""The PRs this machine already saw MERGED or CLOSED, kept across runs of the portal.

`MERGED` is the one state of a PR that never changes, so asking the provider again each time the
portal starts buys nothing. A `CLOSED` PR can be reopened: it is kept to answer meanwhile, and asked
again. The file sits under the user's cache root, one per repository that answers, never in the
tree. It only feeds `DeferredLookups`: nothing is written to the
store on its word, and a file that cannot be read or written is no cache at all."""
from __future__ import annotations

import hashlib
import json
import os

from quenching.common.cache import cache_path
from quenching.common.io import write_text

VERSION = 1


def _path(repository: str) -> str:
    return cache_path("pr", hashlib.sha256(repository.encode()).hexdigest()[:32] + ".json")


def load(repository: str) -> dict[str, tuple[str, str, str]]:
    """`{PR: (state, head branch, head commit)}` of `repository` (its URL or `owner/name`)."""
    try:
        with open(_path(repository), encoding="utf-8") as fh:
            held = json.load(fh)
        if held["version"] != VERSION:
            return {}
        return {pr: (state, str(head), str(commit))
                for state, name in (("CLOSED", "closed"), ("MERGED", "merged"))
                for pr, (head, commit) in held.get(name, {}).items()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def keep(repository: str, pr: str, answer: tuple[str, str, str]) -> None:
    """Keep one answer beside the ones held: a MERGED or CLOSED one is written, and any other drops
    the PR. Of two processes writing at once one may lose its line, and that PR is asked again."""
    held = load(repository)
    if answer[0] not in ("MERGED", "CLOSED") and pr not in held:
        return
    held[pr] = answer
    path = _path(repository)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_text(path, json.dumps({"version": VERSION, **{
            name: {k: v[1:] for k, v in held.items() if v[0] == state}
            for state, name in (("MERGED", "merged"), ("CLOSED", "closed"))}}))
    except OSError:
        pass
