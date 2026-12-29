"""Whether a primary shows a spec: the positive evidence the `released` stamp asks of a remote other
than `origin` (spec 3316). The inventory alone is none there, since a remote that never heard of the
spec lists nothing either.

Evidence is a commit of the spec on the primary, by its own subject or by the merge that names it,
or a copy still standing with the `(cherry picked from commit <sha>)` line of one of its commits.
What a revert on the primary took out is none, and neither is the revert of the spec's own."""
from __future__ import annotations

from quenching.common.workref import branch_spec
from quenching.git.inventory import (_bodies, _bringers, _commits, _in_clone_commit, _read, _reverts,
                                     identify)


def _merges_of(repo: str, ref: str, spec: str) -> list[str]:
    """The merges `ref` reaches whose message names `spec`."""
    return [sha for sha, body in _bodies(repo, "--merges", ref)
            if identify(body.partition("\n")[0], body, [])[0] == spec]


def knows(repo: str, integration: str, spec: str) -> bool:
    """Whether a merge on `integration` names `spec`, so that branch says what the spec is."""
    return bool(_merges_of(repo, integration, spec))


def _named_by(subject: str) -> str | None:
    return branch_spec(subject.partition(": ")[0])


def shows(repo: str, release: str, integrations: list[str], spec: str) -> bool:
    """Whether `release` holds something of `spec`. `integrations` are the branches whose merges say
    which spec a copied commit is of, the remote's own first."""
    standing, reverts = _reverts(repo, release, integrations[0], True)
    gone: set[str] = set()
    for revert in reverts:   # a child before its parent, so a reverted revert takes nothing out
        if revert["on"] == release and revert["sha"] not in gone:
            gone |= revert["hits"]

    log = _read(repo, "log", "--no-merges", "--format=%H %s", release, "--").splitlines()
    own = {sha for sha, _, subject in (line.partition(" ") for line in log) if _named_by(subject) == spec}
    for merge in _merges_of(repo, release, spec):
        own |= {commit["sha"] for commit in _commits(repo, merge, f"^{merge}^1")[0]}
    if own - gone - {revert["sha"] for revert in reverts if revert["hits"] & own}:
        return True
    sources = {sha for sha in standing if _in_clone_commit(repo, sha)}
    if not sources:
        return False
    if any(_named_by(_read(repo, "log", "-1", "--format=%s", sha, "--")) == spec for sha in sources):
        return True
    return any(spec in named for named in _bringers(repo, (release, *integrations), sources).values())
