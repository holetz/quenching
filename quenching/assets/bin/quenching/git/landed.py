"""Whether the primary of a remote other than `origin` holds a whole spec: what the `released` stamp
asks there (spec 3316). The inventory alone proves nothing, since it lists only what a merge names and
a remote that never heard of the spec lists nothing either.

Every known commit of the spec must be there: itself, or a copy still standing that brought it whole
under a `(cherry picked from commit <sha>)` line. The known ones are those of the merges that name the
spec, those whose subject does on an integration branch (a fast-forward leaves no merge), those of its
work branch, and the shas its tasks record. The recorded shas only add: a conclude's commit is in no
task, so they never say that the set is whole, and without a branch that does nothing is proved."""
from __future__ import annotations

from quenching.common.workref import branch_spec
from quenching.git.inventory import (TRAILER_RE, _bodies, _commits, _declare, _in_clone_commit,
                                     _partial, _patches, _read, _reverts, copied_from, identify)


def _named_by(subject: str) -> str | None:
    return branch_spec(subject.partition(": ")[0])


def _merged(repo: str, ref: str, spec: str) -> dict[str, list[str]]:
    """`{merge: commits it brought}` of the merges `ref` reaches whose message names `spec`."""
    return {sha: [commit["sha"] for commit in _commits(repo, sha, f"^{sha}^1")[0]]
            for sha, body in _bodies(repo, "--merges", ref)
            if identify(body.partition("\n")[0], body, [])[0] == spec}


def _work_refs(repo: str, spec: str, work: str, merged: set[str]) -> list[str]:
    """The refs of the recorded branch `work` and of every branch named after the spec. Once an
    integration branch `merged` its commits, a branch that holds none of them is left out: it is one
    that was rewritten since."""
    found = []
    for ref in _read(repo, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes").split():
        name = ref.removeprefix("refs/heads/")
        if name == ref:
            name = ref.removeprefix("refs/remotes/").partition("/")[2]
        if (work and name == work) or (
                branch_spec(name) == spec
                and (not merged or merged & set(_read(repo, "rev-list", ref, "--").split()))):
            found.append(ref)
    return found


def _branch_commits(repo: str, ref: str, spec: str, outside: list[str]) -> list[tuple[str, str]]:
    """`(sha, message)` of the commits of the work branch `ref`: those in none of `outside`, and its
    own line down to the first one that names the spec. Another spec's are left out."""
    line = _bodies(repo, "--first-parent", "--no-merges", ref)
    last = max((at for at, (_, body) in enumerate(line) if _named_by(body) == spec), default=-1)
    rows = dict(_bodies(repo, "--no-merges", ref, *(f"^{other}" for other in outside)))
    rows.update(line[:last + 1])
    return [(sha, body) for sha, body in rows.items() if _named_by(body) in (None, spec)]


def missing(repo: str, release: str, integrations: list[str], spec: str, work: str,
            recorded: list[str], globs: list[str]) -> list[str] | None:
    """The known commits of `spec` that `release` lacks, or `None` when nothing here says which commits
    the spec has. `integrations` are the integration branches that say it, `work` the recorded branch,
    `recorded` the shas of the tasks."""
    merges = {ref: _merged(repo, ref, spec) for ref in (*integrations, release)}
    known = dict.fromkeys(sha for found in merges.values() for shas in found.values() for sha in shas)
    whole = bool(known)
    # what the spec itself is made of; a merge on the primary may be the one that reverts it
    own = {sha for ref in integrations for shas in merges[ref].values() for sha in shas}

    def add(rows: list[tuple[str, str]]) -> bool:
        """Take `rows` in; whether one is an original. A copy stands for the commits it names."""
        original = False
        for sha, body in rows:
            sources = copied_from(repo, body) if sha not in own and TRAILER_RE.search(body) else set()
            known.update(dict.fromkeys(sources or [sha]))
            own.update(sources or [sha])
            original |= not sources
        return original

    refs = _work_refs(repo, spec, work, set(own))
    for ref in integrations:
        whole |= add([row for row in _bodies(repo, "--no-merges", ref) if _named_by(row[1]) == spec])
    for ref in refs:
        whole |= add(_branch_commits(repo, ref, spec, [release, *integrations]))
    if not whole:
        return None
    known.update(dict.fromkeys(recorded))
    own.update(recorded)

    standing, reverts = _reverts(repo, release, integrations[0], True)
    for brought in merges.values():   # a trailer that names a merge stands for what it brought
        for merge, shas in brought.items():
            if merge in standing and not _partial(repo, (release, merge), standing, {merge}, globs):
                for sha in shas:
                    standing[sha] = standing.get(sha, []) + standing[merge]
    gone: set[str] = set()
    for revert in reverts:   # a child before its parent, so a reverted revert takes nothing out
        if revert["on"] == release and revert["sha"] not in gone | own:
            gone |= revert["hits"]
    there = set(_read(repo, "rev-list", release, "--").split()) - gone
    reach = {ref: set(_read(repo, "rev-list", ref, "--").split()) for ref in integrations}

    def held(sha: str) -> bool:
        if sha in there:
            return True
        if sha not in standing or not _in_clone_commit(repo, sha):
            return sha in standing
        tip = next((ref for ref in integrations if sha in reach[ref]), sha)
        return not _partial(repo, (release, tip), standing, {sha}, globs)

    lacking = [sha for sha in known if not held(sha)]
    if not lacking:
        return []
    # a rebase leaves the old sha in a task or in another remote: the same subject and patch under a
    # sha that is there is that commit
    mine = [sha for sha in known if _in_clone_commit(repo, sha)]
    listed = _read(repo, "log", "--no-walk", "--format=%H %s", *mine, "--") if mine else ""
    subjects = dict(line.partition(" ")[::2] for line in listed.splitlines())
    same = {sha: (patch, subjects[sha]) for patch, sha in _patches(repo, "--no-walk", *mine)} if mine else {}
    present = {same[sha] for sha in known if sha in same and sha not in lacking}
    return [sha for sha in lacking if same.get(sha) not in present]


def way_out(repo: str, spec: str, shas: list[str]) -> str:
    """How a person brings `shas` to the primary, or says there that it has them."""
    here = [sha for sha in shas if _in_clone_commit(repo, sha)]
    groups = [here] if here else []
    said = " then ".join(_declare(repo, f"spec {spec}", group)
                         for group in [*groups, *([sha] for sha in shas if sha not in here)])
    return ("bring each one with its `(cherry picked from commit <sha>)` line, or, if the primary has "
            f"it some other way, on a branch cut from it run {said} and open its PR")
