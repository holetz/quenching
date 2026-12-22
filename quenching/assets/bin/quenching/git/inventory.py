"""`cq git inventory` — the specs the integration branch carries and the primary does not yet
(spec 2696), read from git alone.

The range is `<remote>/<release>..<remote>/<integration>` on the integration's first parent. Each
merge there is one spec's entry, identified in a chain: the branch its subject names
(`Merge pull request [#]N from [owner/]<branch>[ into <target>]`, `Merge branch '<branch>'`), read by
`workref.branch_spec`; then `Related work items: #<id>` in its body (Azure DevOps); then the anchor
of its commits' subjects (`workref.is_own_subject`). A merge none of them names, and a commit of one
parent on the integration's own line, go to `unowned` — never dropped, never applied.

A commit is already on the primary when a commit there carries `(cherry picked from commit <sha>)`
with its sha (the trailer first: a resolved conflict or a regeneration changes the patch), else when
`git cherry` finds an equivalent patch.

A spec's pending commits, copied in order, give its net effect on the integration branch (spec 2729):
a `This reverts commit <sha>` belongs to the spec whose commit or merge it undoes, wherever it
entered. A spec with no live commit of its own goes to `reverted`. A revert that carries more than one
spec's effect, or came from outside the spec and is not an exact inverse, cannot be copied for it
alone: the specs it touches go to `blocked`, each with a remedy.

The store is never read: `dependsOn` and the recorded decisions are joined by whoever consumes the
payload. Nothing is fetched: the caller fetches `<remote>` first.

Exit 0 ok · 2 refusal (a flow that cannot resolve, a remote ref missing)."""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone

from quenching.common.config import GitFlowRefusal, load_config, resolve_promotion
from quenching.common.git import _git, _git_run
from quenching.common.output import OK, REFUSAL, emit, emit_err
from quenching.common.workref import branch_spec, is_own_subject

TRAILER_RE = re.compile(r"\(cherry picked from commit ([0-9a-f]{40})\)")
_REVERTS_RE = re.compile(r"^This reverts commit ([0-9a-f]{7,40})\b", re.M)   # `revert.reference` abbreviates
_PR_FROM_RE = re.compile(r"^Merge pull request #?(\d+) from (\S+?)(?: into \S+)?\s*$")
_MERGE_BRANCH_RE = re.compile(r"^Merge (?:remote-tracking )?branch '([^']+)'")
_AZURE_PR_RE = re.compile(r"^Merged PR (\d+):")
_WORK_ITEMS_RE = re.compile(r"Related work items:\s*#(\d+)")
_SQUASH_REMEDY = ("merge the spec's PR into the integration branch with a merge commit; "
                  "a commit of one parent is never promoted")
_UNKNOWN_REMEDY = ("name the spec in the merged branch (`plan/<id>-…`), in `Related work items: "
                   "#<id>` or in the commits' subjects")
_RETURN_REMEDY = "to bring it back, revert the revert commit on the integration branch"
_STILL_THERE = "; the primary still carries {}: remove them there by a PR of its own"
_CHANGED_REMEDY = ("this revert is not the exact inverse of what it undoes; land any content of its "
                   "own through a spec's branch")
_BLOCKED_REMEDY = ("copy the net change of {} by hand onto a branch cut from the primary, with one "
                   "`(cherry picked from commit <sha>)` line per sha in `commits`")


class InventoryRefusal(Exception):
    def __init__(self, err: dict) -> None:
        super().__init__(err["message"])
        self.err = err


def _refusal(code: str, message: str, **extra) -> InventoryRefusal:
    return InventoryRefusal({"code": code, "exit": REFUSAL, "message": message, **extra})


def _branch_of(subject: str) -> str | None:
    found = _PR_FROM_RE.match(subject)
    if found:
        return found[2]
    found = _MERGE_BRANCH_RE.match(subject)
    return found[1] if found else None


def _spec_of_branch(branch: str | None) -> str | None:
    if not branch:
        return None
    # GitHub writes `owner/branch`; a branch name may itself hold a slash.
    return branch_spec(branch) or branch_spec(branch.partition("/")[2])


def _spec_of_subjects(commits: list[dict]) -> str | None:
    for commit in commits:
        candidate = branch_spec(commit["subject"].partition(": ")[0])
        if candidate and is_own_subject(commit["subject"], candidate):
            return candidate
    return None


def identify(subject: str, body: str, commits: list[dict]) -> tuple[str | None, str | None]:
    """`(spec id, how)` of one merge, `how` in `branch`, `workItem`, `subject`; `(None, None)`."""
    spec = _spec_of_branch(_branch_of(subject))
    if spec:
        return spec, "branch"
    found = _WORK_ITEMS_RE.search(body or "")
    if found:
        return found[1], "workItem"
    spec = _spec_of_subjects(commits)
    return (spec, "subject") if spec else (None, None)


def _pr_number(subject: str) -> int | None:
    found = _PR_FROM_RE.match(subject) or _AZURE_PR_RE.match(subject)
    if found:
        return int(found[1])
    found = re.search(r"\(#(\d+)\)\s*$", subject)
    return int(found[1]) if found else None


def _commits(repo: str, *revs: str) -> tuple[list[dict], list[str]]:
    """`(non-merge commits, merge shas)` of `revs`, a parent before its child; each commit with its
    paths and body."""
    out = _git(repo, "log", "--reverse", "--topo-order", "--name-only",
               "--format=%x1e%H%x1f%P%x1f%s%x1f%b%x1d", *revs, "--")
    rows, merges = [], []
    for record in out.split("\x1e"):
        if not record.strip():
            continue
        head, _, names = record.partition("\x1d")
        fields = head.split("\x1f")
        if len(fields) < 4 or not fields[0]:
            continue
        if len(fields[1].split()) > 1:
            merges.append(fields[0])
            continue
        rows.append({"sha": fields[0], "subject": fields[2], "body": fields[3],
                     "paths": [n for n in names.splitlines() if n.strip()]})
    return rows, merges


def promoted_shas(repo: str, release: str, integration: str) -> tuple[set[str], set[str]]:
    """`(by trailer, by patch)`: the integration's commits the primary already carries."""
    trailers = set(TRAILER_RE.findall(
        _git(repo, "log", "--grep=cherry picked from commit", "--format=%B", release)))
    patch = set()
    for line in _git(repo, "cherry", release, integration).splitlines():
        sign, _, sha = line.partition(" ")
        if sign == "-" and sha.strip():
            patch.add(sha.strip())
    return trailers, patch


def _exact_inverse(repo: str, revert: str, targets: list[str]) -> bool:
    """Whether `revert` is what `git revert` makes of its one target, with nothing added: the same
    three-way merge gives the same tree. What git cannot redo cleanly is not proven, so False."""
    if len(targets) != 1:
        return False
    code, out, _err = _git_run(repo, "merge-tree", "--write-tree", f"--merge-base={targets[0]}",
                               f"{revert}^1", f"{targets[0]}^1")
    return code == 0 and out.strip() == _git(repo, "rev-parse", f"{revert}^{{tree}}").strip()


def _attribute(repo: str, entries: list[dict]) -> set[str]:
    """Give each commit its `targets` (the shas of the range it reverts), what it `undoes` and the
    `specs` whose effect it carries, None standing for no spec; returns the shas no longer in effect."""
    carried: dict[str, set] = {}
    brought: dict[str, list[str]] = {}
    for entry in entries:
        own = entry["spec"]
        for c in entry["commits"]:
            c["targets"] = [sha for name in _REVERTS_RE.findall(c["body"])
                            for sha in carried if sha.startswith(name)]
            c["undoes"] = {s for t in c["targets"] for s in (t, *brought.get(t, ()))}
            reached = {spec for t in c["targets"] for spec in carried[t]}
            if not reached - {None, own}:
                reached = {own}
            elif not _exact_inverse(repo, c["sha"], c["targets"]):
                reached.add(own)
            c["specs"] = carried[c["sha"]] = reached
        for merge in entry["inner"]:
            carried[merge] = {own, None}   # what it brought cannot be told apart from here
        if entry["merge"]:
            brought[entry["merge"]] = [c["sha"] for c in entry["commits"]]
            carried[entry["merge"]] = {s for c in entry["commits"] for s in c["specs"]} or {own}
    dead: set[str] = set()
    for entry in reversed(entries):
        for c in reversed(entry["commits"]):
            if c["sha"] not in dead:
                dead |= c["undoes"]
    return dead


def _split(commits: list[dict], by_trailer: set[str],
           by_patch: set[str]) -> tuple[list[dict], list[dict]]:
    """`(on the primary, pending)` of one spec. From its first revert on, a patch proves nothing (a
    returned commit has the patch of the original) and the first commit missing makes every later
    one pending: copying a revert again without what followed it would undo that."""
    first = next((i for i, c in enumerate(commits) if c["targets"]), len(commits))
    there = [c["sha"] in by_trailer or (i < first and c["sha"] in by_patch)
             for i, c in enumerate(commits)]
    if first < len(commits) and False in there:
        missing = there.index(False)
        there[missing:] = [False] * (len(there) - missing)
    return ([c for c, on in zip(commits, there) if on],
            [c for c, on in zip(commits, there) if not on])


def _age_days(iso: str, now: datetime) -> int | None:
    try:
        when = datetime.fromisoformat(iso)
    except ValueError:
        return None
    return max(0, (now - when).days)


def build_inventory(repo: str, cfg: dict, flow: dict, remote: str = "origin",
                    now: datetime | None = None) -> dict:
    """The payload of `cq git inventory`; raises `GitFlowRefusal` or `InventoryRefusal`."""
    promotion = resolve_promotion(cfg, flow)
    payload = {"promotion": promotion, "flow": flow["flow"], "remote": remote,
               "integrationBranch": flow["base"] if flow["flow"] == "integration" else None,
               "releaseBranch": flow["releaseBranch"], "range": None,
               "specs": [], "unowned": [], "reverted": [], "blocked": []}
    if flow["flow"] != "integration":
        return payload
    release, integration = f"{remote}/{flow['releaseBranch']}", f"{remote}/{flow['base']}"
    for ref in (release, integration):
        if not _git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{ref}").strip():
            raise _refusal("git-inventory-ref-missing", f"`{ref}` is not a fetched ref",
                           ref=ref, remedy=f"git fetch {remote}")
    now = now or datetime.now(timezone.utc)
    payload["range"] = f"{release}..{integration}"
    by_trailer, by_patch = promoted_shas(repo, release, integration)
    out = _git(repo, "log", "--first-parent", "--reverse", "--format=%x1e%H%x1f%P%x1f%cI%x1f%s%x1f%b",
               f"{release}..{integration}")
    entries: list[dict] = []
    for record in out.split("\x1e"):
        fields = record.strip("\n").split("\x1f")
        if len(fields) < 5 or not fields[0]:
            continue
        sha, parents, date, subject, body = fields[0], fields[1].split(), fields[2], fields[3], fields[4]
        merge = sha if len(parents) > 1 else None
        commits, inner = _commits(repo, *((parents[1], f"^{parents[0]}", f"^{release}") if merge
                                          else ("--no-walk", sha)))
        spec, how = identify(subject, body, commits) if merge else (None, None)
        entries.append({"merge": merge, "date": date, "subject": subject, "commits": commits,
                        "inner": inner, "spec": spec, "how": how})
    dead = _attribute(repo, entries)
    specs: dict[str, dict] = {}
    carries: dict[str, list[dict]] = {}
    for entry in entries:
        spec = entry["spec"]
        if spec and spec not in specs:
            carries[spec] = []
            specs[spec] = {"spec": spec, "identifiedBy": entry["how"], "merge": entry["merge"],
                           "merges": [], "entered": entry["date"],
                           "ageDays": _age_days(entry["date"], now), "commits": [],
                           "promotedCommits": [], "paths": [], "probableDependencies": []}
        if spec:
            specs[spec]["merge"] = entry["merge"]
            specs[spec]["merges"].append({"sha": entry["merge"], "pr": _pr_number(entry["subject"]),
                                          "subject": entry["subject"], "date": entry["date"]})
        for c in entry["commits"]:
            for owner in c["specs"] - {None}:
                carries[owner].append(c)
            if c["specs"] == {None} and c["sha"] not in by_trailer | by_patch:
                payload["unowned"].append({
                    "sha": c["sha"], "subject": c["subject"], "merge": entry["merge"],
                    "reason": "unidentified" if entry["merge"] else "single-parent",
                    "remedy": _UNKNOWN_REMEDY if entry["merge"] else _SQUASH_REMEDY})
    listed, waiting, changed = [], [], {}
    for spec, row in specs.items():
        there, pending = _split(carries[spec], by_trailer, by_patch)
        if not pending:
            continue
        row["promotedCommits"] = [c["sha"] for c in there]
        own = {c["sha"] for c in carries[spec] if not c["targets"]}
        if own and own <= dead:
            by = [c for c in carries[spec] if c["sha"] not in dead and c["undoes"] & own]
            payload["reverted"].append({
                "spec": spec, "merge": row["merge"], "revertedBy": [c["sha"] for c in by],
                "promotedCommits": row["promotedCommits"],
                "remedy": _RETURN_REMEDY + (_STILL_THERE.format(", ".join(row["promotedCommits"]))
                                            if there else "")})
            changed.update({c["sha"]: c for c in by
                            if not _exact_inverse(repo, c["sha"], c["targets"])})
            continue
        row["commits"] = [{"sha": c["sha"], "subject": c["subject"],
                           **({"reverts": c["targets"]} if c["targets"] else {})} for c in pending]
        row["paths"] = sorted({p for c in pending for p in c["paths"]})
        waiting.append(row)
        mixed = [c for c in pending if len(c["specs"]) > 1]
        if not mixed:
            listed.append(row)
            continue
        together = sorted({s for c in mixed for s in c["specs"] if s})
        payload["blocked"].append({
            "spec": spec, "reason": "mixed-revert", "reverts": [c["sha"] for c in mixed],
            "commits": row["commits"],
            "remedy": _BLOCKED_REMEDY.format("spec " + " and spec ".join(together))})
    held = {sha for row in payload["blocked"] for sha in row["reverts"]}
    payload["unowned"] += [{"sha": sha, "subject": c["subject"], "merge": None,
                            "reason": "revert-with-changes", "remedy": _CHANGED_REMEDY}
                           for sha, c in changed.items() if sha not in held | by_trailer]
    for i, row in enumerate(waiting):
        mine = set(row["paths"])
        for earlier in waiting[:i]:
            shared = sorted(mine & set(earlier["paths"]))
            if shared:
                row["probableDependencies"].append({"spec": earlier["spec"], "paths": shared})
    payload["specs"] = listed
    return payload


def _human(payload: dict) -> str:
    lines = [f"promotion: {payload['promotion']}", f"range: {payload['range'] or '-'}"]
    for row in payload["specs"]:
        deps = ", ".join(d["spec"] for d in row["probableDependencies"]) or "-"
        lines.append(f"spec {row['spec']}  entered {row['entered'][:10]}  age {row['ageDays']}d  "
                     f"commits {len(row['commits'])}  depends-on? {deps}")
    for row in payload["reverted"]:
        lines.append(f"reverted: spec {row['spec']} (merge {row['merge'][:7]})")
    for row in payload["blocked"]:
        lines.append(f"blocked: spec {row['spec']} ({row['reason']} "
                     f"{', '.join(s[:7] for s in row['reverts'])}): {row['remedy']}")
    for row in payload["unowned"]:
        lines.append(f"unowned: {row['sha'][:7]} {row['subject']} ({row['reason']})")
    if not payload["specs"] and not payload["unowned"] and not payload["blocked"]:
        lines.append("nothing on the integration branch is missing from the primary")
    return "\n".join(lines)


def cmd_inventory(args) -> int:
    from quenching.git.base import branch_flow
    cwd = os.getcwd()
    code, top, _err = _git_run(cwd, "rev-parse", "--show-toplevel")
    if code != 0 or not top.strip():
        return emit_err(args.json, {"code": "git-inventory-no-repo", "exit": REFUSAL,
                                    "message": "not inside a git repository"})
    repo = top.strip()
    cfg = load_config(repo, detect_provider_info=False)
    remote = getattr(args, "remote", None) or "origin"
    try:
        flow = branch_flow(repo, cfg, remote=remote)
        payload = build_inventory(repo, cfg, flow, remote)
    except (GitFlowRefusal, InventoryRefusal) as exc:
        return emit_err(args.json, exc.err)
    emit(args.json, {"ok": True, **payload}, _human(payload))
    return OK
