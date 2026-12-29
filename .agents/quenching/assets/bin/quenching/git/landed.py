"""Whether the primary of a remote other than `origin` holds a whole spec: what the `released` stamp
asks there (spec 3316). The inventory alone proves nothing, since a remote that never heard of the spec
lists nothing either.

The commits of the spec are those brought by the merges that name it, on the integration branch of that
remote or of `origin`; with no such merge nothing is proved, a fast-forward included. Each must be on the
primary by its own sha or by a standing `-x` copy that brought it whole, and not reverted since."""
from __future__ import annotations

import re

from quenching.common.workref import branch_spec
from quenching.git.inventory import _bodies, _commits, _partial, _read, _reverts, identify

_INTO_RE = re.compile(r"^Merge .* into (\S+)$")


def _names(message: str, spec: str, base: str) -> bool:
    """Whether a merge's `message` names `spec` as what it brought to `base`. One made into the work
    branch names it too (a pull, `<branch>: sync`), and a fast-forward leaves it on the line."""
    subject = message.partition("\n")[0]
    into = _INTO_RE.match(subject)
    prefix, _, text = subject.partition(": ")
    return (identify(subject, message, [])[0] == spec and (not into or into[1] == base)
            and (not branch_spec(prefix) or text.startswith("merge (")))


def missing(repo: str, release: str, integrations: list[str], spec: str,
            globs: list[str]) -> list[str] | None:
    """The commits of `spec` that `release` lacks, or `None` when no merge of `integrations`
    (`<remote>/<branch>`) that names it brought one."""
    merges = {ref: {sha: [c["sha"] for c in _commits(repo, sha, f"^{sha}^1")[0]]
                    for sha, body in _bodies(repo, "--merges", ref)
                    if _names(body, spec, ref.partition("/")[2])} for ref in integrations}
    line = set(_read(repo, "rev-list", "--first-parent", *integrations, "--").split())
    if not any(shas and sha in line for found in merges.values() for sha, shas in found.items()):
        return None
    groups = [set(shas) for found in merges.values() for shas in found.values()]
    standing, reverts = _reverts(repo, release, integrations[0], True)
    at = {sha: n for n, sha in enumerate(   # 0 is the newest
        _read(repo, "rev-list", "--topo-order", release, "--").split())}
    never = len(at)

    # the newest revert of each commit. One that came in the same merge as what it undoes is the spec's
    # own work, the first time it is on the primary: a second copy of it undoes what followed
    first = {sha: max([at.get(sha, -1), *(at[copy] for copy in standing.get(sha, []))])
             for group in groups for sha in group}
    undone: dict[str, int] = {}
    for revert in reverts:   # a child before its parent, so a reverted revert takes nothing out
        if revert["on"] != release or revert["sha"] in undone:
            continue
        when = at[revert["sha"]]
        own = set().union(*(group for group in groups if any(first[sha] == when for sha in group)))
        for sha in revert["hits"] - own:
            undone.setdefault(sha, when)

    lacking = []
    for ref, found in merges.items():
        live = {sha: kept for sha, copies in standing.items()
                if (kept := [copy for copy in copies if at[copy] < undone.get(sha, never)])}
        partial = _partial(repo, (release, ref), live, {*found, *(s for c in found.values() for s in c)}, globs)
        for merge, shas in found.items():
            # a trailer that names the merge stands for what it brought, as in the inventory
            whole = [at[copy] for copy in live.get(merge, []) if merge not in partial]
            lacking += [sha for sha in shas
                        if not at.get(sha, never) < undone.get(sha, never)
                        and (sha not in live or sha in partial)
                        and not any(when < undone.get(sha, never) for when in whole)]
    return list(dict.fromkeys(lacking))
