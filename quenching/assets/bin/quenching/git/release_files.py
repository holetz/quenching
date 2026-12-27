"""`cq git release files` — does a version file lag the last version tag, and do the pull requests share the changelog?

Read from commits and trees of the remote, never from the working tree.

* **Versions** are read at the tip of the remote's primary, root only (`package.json`, `pyproject.toml`,
  `Cargo.toml`, `VERSION`), and compared by `X.Y.Z` with the version tag nearest to that tip.
  `behind` needs a lower file that carried a tag's own version at one of the last `FOLLOWED` tags, so
  a file that never followed the tags is `unknown`, like one that cannot be read.
* **A declined row**: `shared.align.declined` of the repository file holding `flow-changelog-shared`
  is the person's answer: `changelog.declined` says so, the state stays and it is no finding.
* **The changelog**: of the last `WINDOW` pull requests on the first-parent line of the base, how
  many edited the root `CHANGELOG.md`. `shared` is at least half of `MINIMUM` or more; it counts edits
  and knows nothing of conflicts. A fragment folder, or no changelog, is silent; a shallow clone or a
  shorter history is `unknown`.

It asks `ls-remote` once and fetches only when this clone's primary or base lags it, so it adds no
fetch after `release status`.

Exit 0 no finding (`unknown` included) · 1 a finding · 2 refusal."""
from __future__ import annotations

import json
import os
import re
import tomllib

from quenching.common.config import (GitFlowRefusal, check_flow_branches, load_config,
                                      repository_document)
from quenching.common.git import _git, _git_run
from quenching.common.output import FINDINGS, OK, REFUSAL, emit, emit_err
from quenching.git.base import branch_flow
from quenching.git.release import CHANGELOG, SYNC_RE, VERSION_RE, merge_line
from quenching.git.release_status import StatusRefusal, _last_tag, _version_key

FOLLOWED = 5
WINDOW, MINIMUM = 30, 10
READ = 1000   # commits of the base searched for the window
FRAGMENT_DIRS = ("changelog.d", ".changeset", "changes", "newsfragments", ".changes")
FILES = ("package.json", "pyproject.toml", "Cargo.toml", "VERSION")
# 18 digits per part: `int` refuses a few thousand, and a real version needs none of them.
_CORE_RE = re.compile(r"^v?(\d{1,18})\.(\d{1,18})\.(\d{1,18})(?:(?:[-+]|\.?(?:a|b|rc|post|dev))[0-9A-Za-z.+-]*)?$")


class Unreadable(Exception):
    """Why a version file says no version."""


def _core(text: str) -> tuple[int, int, int] | None:
    found = _CORE_RE.match(text.strip())
    return tuple(int(part) for part in found.groups()) if found else None


def _table(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _declared(name: str, text: str) -> str:
    """The version `text` declares; raises `Unreadable`."""
    if name == "VERSION":
        return text.strip()
    try:
        document = json.loads(text) if name == "package.json" else tomllib.loads(text)
    except (ValueError, RecursionError):   # both parsers' errors, and a nesting too deep for them
        raise Unreadable("the file does not parse") from None
    document = _table(document)
    if name == "package.json":
        if "workspaces" in document:
            raise Unreadable("a workspace root")
        version = document.get("version")
    elif name == "pyproject.toml":
        tool = _table(document.get("tool"))
        if "workspace" in _table(tool.get("uv")):
            raise Unreadable("a workspace root")
        project = _table(document.get("project"))
        dynamic = project.get("dynamic", [])
        if not isinstance(dynamic, list):
            raise Unreadable("`dynamic` is not a list")
        if "version" in dynamic:
            raise Unreadable("the version is computed (`dynamic`)")
        version = project.get("version", _table(tool.get("poetry")).get("version"))
    else:
        workspace = _table(document.get("workspace"))
        version = _table(document.get("package")).get("version")
        if isinstance(version, str) and workspace.get("members"):
            raise Unreadable("a workspace root")
        if not isinstance(version, str):
            shared = _table(workspace.get("package")).get("version")
            if shared is None and isinstance(version, dict):
                raise Unreadable("the version is inherited from another file")
            if shared is None and workspace:
                raise Unreadable("a workspace root")
            version = version if shared is None else shared
    if version is None:
        raise Unreadable("no version key")
    if not isinstance(version, str):
        raise Unreadable("the version is not a string")
    return version


def _show(repo: str, commit: str, path: str) -> str | None:
    code, out, _ = _git_run(repo, "cat-file", "blob", f"{commit}:{path}")
    return out if code == 0 else None


def _followed(repo: str, path: str, tags: list[tuple[str, str]]) -> bool:
    """Whether the file said a tag's own version at that tag, for any of `tags`."""
    for tag, commit in tags:
        text = _show(repo, commit, path)
        try:
            if text is not None and _core(_declared(path, text)) == _core(tag):
                return True
        except Unreadable:
            continue
    return False


def _judge(repo: str, tip: str, row: dict, tagged: bool, nearest: str | None,
           recent: list[tuple[str, str]]) -> None:
    """Fill `row`, born `unknown`, with what its file says against the tag `nearest`."""
    path = row["path"]
    if not tagged:
        row.update(state="not applicable", reason="no version tag")
        return
    if not nearest:
        row["reason"] = "no version tag of the remote is in the history of the primary this clone holds"
        return
    try:
        row["version"] = _declared(path, _show(repo, tip, path) or "")
    except Unreadable as exc:
        row["reason"] = str(exc)
        return
    core, released = _core(row["version"]), _core(nearest)
    if core is None:
        row["reason"] = "the version is not shaped X.Y.Z"
    elif core == (0, 0, 0):
        row["reason"] = "0.0.0 stands for a version set elsewhere"
    elif core >= released:
        row["state"] = "agrees" if core == released else "ahead"
    elif _followed(repo, path, recent):
        row.update(state="behind", reason=f"lower than the tag {nearest}")
    else:
        row["reason"] = f"lower than the tag {nearest}, and it never carried the version of a recent tag"


def versions(repo: str, tip: str, tags: dict[str, str]) -> dict:
    """`{tag, versions, versionsReason}` at `tip`, with the remote's version `tags`."""
    listed = _git(repo, "ls-tree", "--name-only", tip, "--", *FILES).split()
    present = [name for name in FILES if name in listed]
    nearest = _last_tag(repo, tip, tags)[0] if tags else None
    reached = set(_git(repo, "rev-list", tip).split()) if nearest else set()
    recent = sorted(((t, c) for t, c in tags.items() if c in reached),
                    key=lambda row: _version_key(row[0]))[-FOLLOWED:]
    rows = []
    for path in present:
        row = {"path": path, "state": "unknown", "version": None, "reason": None}
        rows.append(row)
        try:
            _judge(repo, tip, row, bool(tags), nearest, recent)
        except Exception as exc:   # one file never takes the other answers with it
            row.update(state="unknown", version=None, reason=f"reading it failed ({type(exc).__name__})")
    why = ("no version file" if not present else "no version tag" if not tags else None)
    return {"tag": nearest, "versions": rows, "versionsReason": why}


def _pulls(repo: str, tip: str, primary: str | None) -> list[str]:
    """The last `WINDOW` pull requests the first-parent line of `tip` received: a merge commit or a
    subject with its number, sync merges and merges of the primary back left out. `primary` is None
    where the base is the primary: nothing is merged back, and a fork's own `main` is a pull request."""
    back = re.compile(rf" from [^/\s]+/(?:{re.escape(primary or '')}$|back-merge/)|^(?:Merged PR \d+: )?Back-merge ")
    out = _git(repo, "log", "--first-parent", f"--max-count={READ}", "--format=%H%x1f%P%x1f%s%x1f%b%x1e", tip)
    found = []
    for record in out.split("\x1e"):
        fields = record.strip("\n").split("\x1f")
        if len(fields) < 4 or (primary and back.search(fields[2])) or SYNC_RE.match(fields[2]):
            continue
        if len(fields[1].split()) > 1 or merge_line(fields[2], fields[3])["pr"]:
            found.append(fields[0])
    return found[:WINDOW]


def changelog(repo: str, tip: str, primary: str | None) -> dict:
    """`{state, reason, edited, examined}` of the base at `tip`."""
    def said(state: str, reason: str, edited: int | None = None, examined: int | None = None) -> dict:
        return {"state": state, "reason": reason, "edited": edited, "examined": examined}

    if not _git(repo, "ls-tree", "--name-only", tip, "--", CHANGELOG).strip():
        return said("not applicable", f"no root {CHANGELOG}")
    if held := _git(repo, "ls-tree", "--name-only", tip, "--", *FRAGMENT_DIRS).split():
        return said("conformant", f"the base already holds fragments ({', '.join(held)})")
    if _git(repo, "rev-parse", "--is-shallow-repository").strip() != "false":
        return said("unknown", "this clone is shallow, so its history cannot be counted")
    pulls = _pulls(repo, tip, primary)
    if len(pulls) < MINIMUM:
        return said("unknown", f"the history shows {len(pulls)} pull requests, fewer than {MINIMUM}",
                    examined=len(pulls))
    code, out, err = _git_run(repo, "log", "--first-parent", f"--max-count={READ}", "--format=%H", tip,
                              "--", CHANGELOG)
    if code != 0:
        return said("unknown", f"the history of {CHANGELOG} could not be read: {err.strip()}")
    edited = len(set(pulls) & set(out.split()))
    return said("shared" if edited * 2 >= len(pulls) else "conformant",
                f"{edited} of {len(pulls)} pull requests edited {CHANGELOG}", edited, len(pulls))


def _refs(repo: str, remote: str) -> tuple[dict[str, str], dict[str, str]]:
    """`({branch: sha}, {version tag: commit})` as `remote` holds them now, in one `ls-remote`."""
    code, out, err = _git_run(repo, "ls-remote", "--heads", "--tags", "--", remote)
    if code != 0:
        raise StatusRefusal("git-release-remote-unreadable",
                            f"the refs of {remote} could not be read: {err.strip()}")
    heads, tags = {}, {}
    for line in out.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/heads/"):
            heads[ref[len("refs/heads/"):]] = sha
        elif ref.startswith("refs/tags/"):
            name = ref[len("refs/tags/"):].removesuffix("^{}")   # the peeled line comes second
            if VERSION_RE.match(name):
                tags[name] = sha
    return heads, tags


def _declined(repo: str, code: str) -> bool:
    """Whether the repository file's `shared.align.declined` answers the row `code`."""
    try:
        entries = repository_document(repo)[0]["shared"]["align"]["declined"]
        return any(str(entry).split("|")[0] == code for entry in entries)
    except (KeyError, TypeError):
        return False


def release_files(repo: str, remote: str) -> dict:
    """The payload; raises `StatusRefusal` or `GitFlowRefusal`."""
    if remote not in _git(repo, "remote").split():
        raise StatusRefusal("git-release-remote-unknown", f"no remote named {remote!r}")
    cfg = load_config(repo, detect_provider_info=False)
    check_flow_branches(cfg)
    flow = branch_flow(repo, cfg, remote=remote)
    heads, tags = _refs(repo, remote)
    wanted = {flow["releaseBranch"], flow["base"]}
    if missing := sorted(wanted - set(heads)):
        raise StatusRefusal("git-release-primary-missing", f"{remote} has no branch {', '.join(missing)}",
                            remedy="declare shared.git.releaseBranch")
    if any(_git(repo, "rev-parse", "--verify", "--quiet", f"refs/remotes/{remote}/{name}").strip()
           != heads[name] for name in wanted):
        code, _out, err = _git_run(repo, "fetch", "--quiet", "--no-tags", "--", remote)
        if code != 0:
            raise StatusRefusal("git-release-fetch-failed", f"could not fetch {remote}: {err.strip()}")
    if lacking := sorted(n for n in wanted if _git_run(repo, "cat-file", "-e", f"{heads[n]}^{{commit}}")[0]):
        raise StatusRefusal("git-release-fetch-failed",
                            f"this clone does not hold {', '.join(lacking)} of {remote}")
    found = versions(repo, heads[flow["releaseBranch"]], tags)
    merged_back = flow["releaseBranch"] if flow["base"] != flow["releaseBranch"] else None
    log = changelog(repo, heads[flow["base"]], merged_back)
    log["declined"] = _declined(repo, "flow-changelog-shared")
    shared = log["state"] == "shared" and not log["declined"]
    finding = shared or any(row["state"] == "behind" for row in found["versions"])
    return {"ok": not finding, "base": flow["base"], "releaseBranch": flow["releaseBranch"],
            "changelog": log, **found}


def _human(payload: dict) -> str:
    log = payload["changelog"]
    lines = [f"changelog: {log['state']}, {log['reason']}"]
    lines += [f"{row['path']}: {row['state']}"
             + (f" ({row['version']})" if row["version"] else "")
             + (f", {row['reason']}" if row["reason"] else "") for row in payload["versions"]]
    if payload["versionsReason"]:
        lines.append(f"versions: {payload['versionsReason']}")
    return "\n".join(lines)


def cmd_files(args) -> int:
    repo = _git(os.getcwd(), "rev-parse", "--show-toplevel").strip()
    if not repo:
        return emit_err(args.json, {"code": "git-release-no-repo", "exit": REFUSAL,
                                    "message": "not inside a git repository"})
    try:
        payload = release_files(repo, args.remote)
    except (StatusRefusal, GitFlowRefusal) as exc:
        return emit_err(args.json, exc.err)
    emit(args.json, payload, _human(payload))
    return OK if payload["ok"] else FINDINGS
