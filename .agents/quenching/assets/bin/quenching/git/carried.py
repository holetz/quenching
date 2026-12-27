"""Whether a long branch of the integration flow carries a spec's commits (spec 3201).

A promotion and a back-merge publish a head that is nobody's work branch. A pull request of one may
name a spec when the range it brings has a commit that names that spec. Only the integration branch
into the primary, the primary into the integration branch and `back-merge/<date>` into it are asked:
a topic branch never is, whatever its commits say. A range that cannot be read is a refusal, and
nothing is fetched here."""
from __future__ import annotations

import os
import re

from quenching.common.git import SAFE, _git_run
from quenching.common.workref import _MERGE_BRANCH_RE, PR_FROM_RE, branch_spec, merged_spec

_BACK_MERGE = re.compile(r"back-merge/\d{4}-\d{2}-\d{2}")
_REV = re.compile(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})(?:\^1)?")
_WORK_ITEMS = re.compile(r"^Related work items:(.*)$", re.M)


def eligible(cwd: str, base: str, head: str) -> bool:
    """Whether `head` into `base` is a promotion or a back-merge of the declared flow."""
    from quenching.git.base import GitFlowRefusal, branch_flow

    try:
        flow = branch_flow(cwd)
    except GitFlowRefusal:
        return False
    if flow["flow"] != "integration":
        return False
    integration, release = flow["base"], flow["releaseBranch"]
    if base == release:
        return head == integration
    return base == integration and (head == release or bool(_BACK_MERGE.fullmatch(head)))


def names(subject: str, body: str, sid: str) -> bool:
    """Whether a commit names the spec: its branch in a merge subject or as the `<branch>: `
    prefix, or its id on a `Related work items:` line. A bare semantic subject names no spec, and
    a revert, which takes the work out, is no proof."""
    if subject.startswith("Revert "):
        return False
    if PR_FROM_RE.match(subject) or _MERGE_BRANCH_RE.match(subject):
        named = merged_spec(subject)
    else:   # `merged_spec` also reads a subject with no `: `, which is prose here
        prefix, colon, _ = subject.partition(": ")
        named = branch_spec(prefix) if colon and not re.search(r"\s", prefix) else None
    return named == sid or any(
        sid in re.findall(r"#(\d+)", line) for line in _WORK_ITEMS.findall(body))


def carries(cwd: str, sid: str, base: str, head: str) -> tuple[bool, str]:
    """`(found, why)` of `base..head`; a non-empty `why` says the range could not be read."""
    for rev in (base, head):
        if not _REV.fullmatch(rev):
            return False, f"not a commit sha: {rev or '(none)'}"
    code, out, err = _git_run(cwd, *SAFE, "rev-parse", "--is-shallow-repository")
    if code != 0 or out.strip() != "false":
        return False, "this clone is shallow" if code == 0 else err.strip()
    code, out, err = _git_run(cwd, *SAFE, "--no-replace-objects", "log", "-z",
                              "--format=%s%x00%b", f"{base}..{head}", "--", raw=True)
    if code != 0:
        lines = err.strip().splitlines()
        return False, lines[0] if lines else f"git log exited {code}"
    fields = out.split("\0")
    return any(names(s, b, sid) for s, b in zip(fields[::2], fields[1::2])), ""


def how(sid: str) -> str:
    """The pull request a refused caller can open."""
    return (f"; open the pull request of the spec's own branch with spec={sid}, "
            "or this one without spec=")


def refusal(sid: str, base: str, head: str, ends, bad: dict) -> dict | None:
    """None when `head` carries the spec; else why its pull request may not name it. `bad` is the
    ownership refusal. `ends()` returns the `(base sha, head sha)` of the range, or why it cannot."""
    cwd = os.getcwd()
    if not eligible(cwd, base, head):
        return {**bad, "message": bad["message"] + how(sid)}
    read = ends()
    found, why = (False, read) if isinstance(read, str) else carries(cwd, sid, *read)
    if why:
        return {"code": "git-pr-spec-carry-unread",
                "message": f"spec {sid}: cannot read whether {head} carries its commits: {why}. "
                           f"Fetch `{base}` and `{head}` (unshallow a shallow clone) and repeat, "
                           "or open this pull request without spec="}
    if found:
        return None
    return {**bad, "message": f"spec {sid} does not own branch {head}, and no commit it brings "
                              f"into {base} names the spec{how(sid)}"}
