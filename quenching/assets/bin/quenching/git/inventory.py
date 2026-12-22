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
`git cherry` finds an equivalent patch. A spec whose merge a commit of the range reverts
(`This reverts commit <merge sha>`) leaves the list for `reverted`.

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
_REVERTS_RE = re.compile(r"This reverts commit ([0-9a-f]{40})")
_PR_FROM_RE = re.compile(r"^Merge pull request #?(\d+) from (\S+?)(?: into \S+)?\s*$")
_MERGE_BRANCH_RE = re.compile(r"^Merge (?:remote-tracking )?branch '([^']+)'")
_AZURE_PR_RE = re.compile(r"^Merged PR (\d+):")
_WORK_ITEMS_RE = re.compile(r"Related work items:\s*#(\d+)")
_SQUASH_REMEDY = ("merge the spec's PR into the integration branch with a merge commit; "
                  "a commit of one parent is never promoted")
_UNKNOWN_REMEDY = ("name the spec in the merged branch (`plan/<id>-…`), in `Related work items: "
                   "#<id>` or in the commits' subjects")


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


def _commits(repo: str, *revs: str) -> list[dict]:
    """The non-merge commits of `revs`, oldest first, each with its paths and body."""
    out = _git(repo, "log", "--reverse", "--no-merges", "--name-only",
               "--format=%x1e%H%x1f%s%x1f%b%x1d", *revs, "--")
    rows = []
    for record in out.split("\x1e"):
        if not record.strip():
            continue
        head, _, names = record.partition("\x1d")
        fields = head.split("\x1f")
        if len(fields) < 3 or not fields[0]:
            continue
        rows.append({"sha": fields[0], "subject": fields[1], "body": fields[2],
                     "paths": [n for n in names.splitlines() if n.strip()]})
    return rows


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
               "specs": [], "unowned": [], "reverted": []}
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
    reverts: dict[str, str] = {}
    for record in out.split("\x1e"):
        fields = record.strip("\n").split("\x1f")
        if len(fields) < 5 or not fields[0]:
            continue
        sha, parents, date, subject, body = fields[0], fields[1].split(), fields[2], fields[3], fields[4]
        if len(parents) < 2:
            commits = _commits(repo, "--no-walk", sha)
            entries.append({"merge": None, "date": date, "subject": subject, "commits": commits,
                            "body": body})
        else:
            commits = _commits(repo, parents[1], f"^{parents[0]}", f"^{release}")
            entries.append({"merge": sha, "date": date, "subject": subject, "commits": commits,
                            "body": body})
        for commit in commits:
            found = _REVERTS_RE.search(commit["body"])
            if found:
                reverts[found[1]] = commit["sha"]
    reverting = set(reverts.values())
    specs: dict[str, dict] = {}
    for entry in entries:
        pending = [c for c in entry["commits"]
                   if c["sha"] not in by_trailer and c["sha"] not in by_patch]
        if entry["merge"] is None:
            for c in pending:
                if c["sha"] in reverting:
                    continue
                payload["unowned"].append({"sha": c["sha"], "subject": c["subject"], "merge": None,
                                           "reason": "single-parent", "remedy": _SQUASH_REMEDY})
            continue
        spec, how = identify(entry["subject"], entry["body"], entry["commits"])
        if spec is None:
            for c in pending:
                if c["sha"] in reverting:
                    continue
                payload["unowned"].append({"sha": c["sha"], "subject": c["subject"],
                                           "merge": entry["merge"], "reason": "unidentified",
                                           "remedy": _UNKNOWN_REMEDY})
            continue
        row = specs.get(spec)
        if row is None:
            row = specs[spec] = {"spec": spec, "identifiedBy": how, "merge": entry["merge"],
                                 "merges": [], "entered": entry["date"],
                                 "ageDays": _age_days(entry["date"], now), "commits": [],
                                 "promotedCommits": [], "paths": [],
                                 "probableDependencies": []}
        row["merge"] = entry["merge"]
        row["merges"].append({"sha": entry["merge"], "pr": _pr_number(entry["subject"]),
                              "subject": entry["subject"], "date": entry["date"]})
        waiting = {c["sha"] for c in pending}
        for c in entry["commits"]:
            if c["sha"] in waiting:
                row["commits"].append({"sha": c["sha"], "subject": c["subject"]})
                row["paths"] += [p for p in c["paths"] if p not in row["paths"]]
            else:
                row["promotedCommits"].append(c["sha"])
    listed = []
    for row in specs.values():
        reverted_by = [reverts[m["sha"]] for m in row["merges"] if m["sha"] in reverts]
        if reverted_by:
            payload["reverted"].append({"spec": row["spec"], "merge": row["merge"],
                                        "revertedBy": reverted_by})
            continue
        if not row["commits"]:
            continue
        row["paths"].sort()
        listed.append(row)
    for i, row in enumerate(listed):
        mine = set(row["paths"])
        for earlier in listed[:i]:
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
    for row in payload["unowned"]:
        lines.append(f"unowned: {row['sha'][:7]} {row['subject']} ({row['reason']})")
    if not payload["specs"] and not payload["unowned"]:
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
