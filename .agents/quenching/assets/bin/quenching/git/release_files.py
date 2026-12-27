"""`cq git release files` — does a version file of the primary lag the last version tag?

Read from commits and trees of the remote, never from the working tree.

* **Versions** are read at the tip of the remote's primary, root only (`package.json`, `pyproject.toml`,
  `Cargo.toml`, `VERSION`), and compared by `X.Y.Z` with the version tag nearest to that tip.
  `behind` needs a lower file that carried a tag's own version at one of the last `FOLLOWED` tags, so
  a file that never followed the tags is `unknown`, like one that cannot be read.

It asks `ls-remote` once and fetches only when this clone's primary or base lags it, so it adds no
fetch after `release status`.

Exit 0 no finding (`unknown` included) · 1 a finding · 2 refusal."""
from __future__ import annotations

import json
import os
import re
import tomllib

from quenching.common.config import GitFlowRefusal, check_flow_branches, load_config
from quenching.common.git import _git, _git_run
from quenching.common.output import FINDINGS, OK, REFUSAL, emit, emit_err
from quenching.git.base import branch_flow
from quenching.git.release import VERSION_RE
from quenching.git.release_status import StatusRefusal, _last_tag, _version_key

FOLLOWED = 5
FILES = ("package.json", "pyproject.toml", "Cargo.toml", "VERSION")
_CORE_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:(?:[-+]|\.?(?:a|b|rc|post|dev))[0-9A-Za-z.+-]*)?$")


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
    except ValueError:   # both parsers' errors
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
        if "version" in (project.get("dynamic") or []):
            raise Unreadable("the version is computed (`dynamic`)")
        version = project.get("version", _table(tool.get("poetry")).get("version"))
    else:
        workspace = _table(document.get("workspace"))
        version = _table(document.get("package")).get("version")
        if isinstance(version, str) and workspace.get("members"):
            raise Unreadable("a workspace root")
        if not isinstance(version, str):
            shared = _table(workspace.get("package")).get("version")
            if shared is None and version is not None:
                raise Unreadable("the version is inherited from another file")
            if shared is None and workspace:
                raise Unreadable("a workspace root")
            version = shared
    if not isinstance(version, str):
        raise Unreadable("no version key")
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
        if not tags:
            row.update(state="not applicable", reason="no version tag")
            continue
        if not nearest:
            row["reason"] = "no version tag of the remote is in the history of the primary this clone holds"
            continue
        try:
            row["version"] = _declared(path, _show(repo, tip, path) or "")
        except Unreadable as exc:
            row["reason"] = str(exc)
            continue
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
    why = ("no version file" if not present else "no version tag" if not tags else None)
    return {"tag": nearest, "versions": rows, "versionsReason": why}


def _refs(repo: str, remote: str) -> tuple[dict[str, str], dict[str, str]]:
    """`({branch: sha}, {version tag: commit})` as `remote` holds them now, in one `ls-remote`."""
    code, out, err = _git_run(repo, "ls-remote", "--heads", "--tags", "--", remote)
    if code != 0:
        raise StatusRefusal("git-release-remote-unreadable",
                            f"git could not read the refs of {remote}: {err.strip()}")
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
    return {"ok": not any(row["state"] == "behind" for row in found["versions"]),
            "base": flow["base"], "releaseBranch": flow["releaseBranch"], **found}


def _human(payload: dict) -> str:
    lines = [f"{row['path']}: {row['state']}"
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
