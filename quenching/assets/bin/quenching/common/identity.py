"""The identity allowlist: which emails may sign a commit in this repository.

`shared.gitIdentity.allowedEmails` in `.agents/quenching.json` is a non-empty list of exact
addresses or `fnmatch` patterns (`*@users.noreply.github.com`), matched case-insensitively. Absent,
nothing is judged; malformed, the caller fails closed (`AllowlistInvalid`), so a typo never turns
the check off in silence. A denylist cannot enumerate every address that must not appear; an
allowlist names the few that may.

The findings reuse the leak gate's `Finding`, labelled `email-not-allowed`, and — unlike a leak
excerpt — carry the email itself: the person refused needs to see which identity to fix. Two verbs
answer with them: `cq security leak` beside its content patterns, and `cq git identity` alone —
the one the hooks `cq deploy` ships call, because the `git` package is in every deployed target.
"""
from __future__ import annotations

import os
import subprocess
from fnmatch import fnmatchcase

from quenching.common.config import (UNREADABLE, config_name, find_repo_root, hidden_config,
                                     load_config, lost_config, namespace,
                                     passed_over_config, repeated_key)
from quenching.common.leak import Finding, _commits_to_push, _git

KEY = "shared.gitIdentity.allowedEmails"
LABEL = "email-not-allowed"
STAGED_REMEDY = "set an allowed identity: git config user.email <an allowed address>"
PUSH_REMEDY = ("re-sign the commit: git commit --amend --reset-author (or rebase the older "
               "commits) with an allowed user.email")
# A spec's build lease (`specs/claims.py`) is a parentless commit signed with this synthetic
# identity, never the owner's; it is exempt only on its way to the claims namespace.
CLAIM_REFS = "refs/quenching/claims/"
LEASE_EMAIL = "quenching@localhost"


class AllowlistInvalid(Exception):
    """The declaration exists but is not a non-empty list of non-blank strings."""

    def __init__(self, value: object) -> None:
        super().__init__(f"{KEY} must be a non-empty list of email addresses or patterns; "
                         f"found {value!r}")
        self.value = value


class ConfigUnreadable(AllowlistInvalid):
    """Something is where the configuration goes and does not tell what is declared. The message is
    one line, because it is all a hook prints: the file, the reason and what to fix."""

    def __init__(self, path: str | None, reason: str, fix: str, *, name: str | None = None,
                 after: str = "") -> None:
        Exception.__init__(self, f"{name or config_name(path)} cannot be checked for {KEY}: "
                                 f"{reason}; {fix} and run it again{after}")


def _hidden(path: str, **said) -> ConfigUnreadable:
    """The refusal for what sits at `path` and is no file to read; it is never opened."""
    try:
        os.stat(path)
    except PermissionError as denied:
        return ConfigUnreadable(path, denied.strerror, "restore read permission", **said)
    except OSError:
        pass
    return ConfigUnreadable(path, UNREADABLE, "put a regular file there", **said)


def _unread_user_layer(path: str, reason: str) -> ConfigUnreadable:
    """The refusal over the user's file, where the repository has no list to judge by instead."""
    said = {"name": path, "after": " (a commit in a repository with its own list still passes)"}
    if not os.path.isfile(path):
        return _hidden(path, **said)
    if not os.access(path, os.R_OK):
        return ConfigUnreadable(path, "permission denied", "restore read permission", **said)
    return ConfigUnreadable(path, reason, "repair the JSON (an object, UTF-8 without a BOM)", **said)


def _lost_block(root: str) -> tuple[dict, str] | None:
    """`(shared, warning)` when the file is gone and the version `HEAD` tracks declares a list: it
    goes on judging. A refusal instead would also stop the commit that deletes the file on purpose."""
    held = lost_config(root)
    if not held:
        return None
    name, document, restore = held
    shared = document.get("shared")
    block = shared.get("gitIdentity") if isinstance(shared, dict) else None
    try:
        if _patterns(block) is None:
            return None
    except AllowlistInvalid:
        # A malformed list refuses every commit, the one that deletes the file included.
        if _git(root, "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=D", "--",
                f":(top){name}"):
            return None
    return shared, (f"{name} is gone from the working tree and HEAD still declares {KEY}, so that "
                    f"list is judged; run `{restore}`, or commit the deletion if it was meant")


def lost_warning(root: str) -> str | None:
    """What to say when the list judged is the one `HEAD` holds."""
    config = load_config(root, detect_provider_info=False)
    if config["present"] or config["source"] != "file" or hidden_config(find_repo_root(root)):
        return None
    lost = _lost_block(root)
    return lost[1] if lost else None


def _declared(root: str) -> dict:
    """The `shared` namespace, once the repository's own file is known to say what it declares.
    What is absent declares nothing; what is there and cannot be read raises `ConfigUnreadable`."""
    config = load_config(root, detect_provider_info=False)
    path = config["path"]
    if reason := config["unparseable"]:
        readable = not os.path.exists(path or "") or os.access(path, os.R_OK)
        raise ConfigUnreadable(path, reason, "repair the JSON (an object, UTF-8 without a BOM)"
                               if readable else "restore read permission")
    if not config["present"] and config["source"] == "file":
        if hidden := hidden_config(find_repo_root(root)):
            raise _hidden(hidden)
        if lost := _lost_block(root):
            return lost[0]
    elif config["source"] == "file":
        if passed := passed_over_config(root):
            raise _hidden(passed[0], name=passed[1])
    document = config["document"] or {}
    if "shared" in document and not isinstance(document["shared"], dict):
        raise ConfigUnreadable(path, "`shared` is not an object", "make it an object")
    if twice := repeated_key(config["duplicateKeys"], KEY):
        raise ConfigUnreadable(path, f"`{twice}` is declared more than once",
                               "join the declarations")
    own = document.get("shared") or {}
    if "gitIdentity" in own and own["gitIdentity"] is None:
        raise ConfigUnreadable(path, "`shared.gitIdentity` is null", "make it an object")
    user = config["userConfig"]
    if user["unparseable"] and "gitIdentity" not in own:
        raise _unread_user_layer(user["path"], user["unparseable"])
    return namespace(config, "shared")


def load_allowlist(root: str) -> list[str] | None:
    """The declared patterns, or `None` when the repository declares none."""
    return _patterns(_declared(root).get("gitIdentity"))


def _patterns(block: object) -> list[str] | None:
    """The patterns a `gitIdentity` block declares, `None` where it declares none."""
    if block is None:
        return None
    if not isinstance(block, dict):
        raise AllowlistInvalid(block)
    if "allowedEmails" not in block:
        return None
    value = block["allowedEmails"]
    if (not isinstance(value, list) or not value
            or not all(isinstance(item, str) and item.strip() for item in value)):
        raise AllowlistInvalid(value)
    return [item.strip() for item in value]


def allowed(email: str, patterns: list[str]) -> bool:
    address = email.strip().lower()
    return any(fnmatchcase(address, pattern.lower()) for pattern in patterns)


def _finding(where: str, email: str) -> Finding:
    return Finding(where, 1, LABEL, email)


def ident_email(raw: str) -> str:
    """The address inside a `Name <email> timestamp tz` ident line."""
    return raw.partition("<")[2].partition(">")[0]


def staged_findings(root: str, patterns: list[str]) -> list[Finding]:
    """The author and committer the next commit will carry, as git reports them to the hook."""
    findings: list[Finding] = []
    for var in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        done = subprocess.run(["git", "var", var], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
        email = ident_email(done.stdout) if done.returncode == 0 else ""
        if email and not allowed(email, patterns):
            findings.append(_finding(f"git var {var}", email))
    return findings


def push_findings(root: str, hook_input: str, patterns: list[str],
                  remote: str | None = None) -> list[Finding]:
    """The author and committer of every commit the `pre-push` stdin lines publish; the lease
    identity is exempt only on a line whose remote ref is in the claims namespace."""
    findings: list[Finding] = []
    seen: set[tuple[str, bool]] = set()
    for line in hook_input.splitlines():
        fields = line.split()
        if len(fields) != 4:
            continue
        lease = fields[2].startswith(CLAIM_REFS)
        for sha in _commits_to_push(root, fields[1], fields[3], remote):
            if (sha, lease) in seen:
                continue
            seen.add((sha, lease))
            author, committer = _git(root, "show", "-s", "--format=%ae%n%ce", sha).splitlines()[:2]
            for role, email in (("author", author), ("committer", committer)):
                if lease and email.strip().lower() == LEASE_EMAIL:
                    continue
                if not allowed(email, patterns):
                    findings.append(_finding(f"commit {sha[:12]} ({role})", email))
    return findings


def refusal(invalid: AllowlistInvalid) -> dict:
    """The exit-2 payload a verb emits for a malformed declaration or an unreadable file."""
    if isinstance(invalid, ConfigUnreadable):
        return {"code": "identity-config-unreadable", "key": KEY, "message": str(invalid)}
    return {"code": "identity-allowlist-invalid", "key": KEY, "message": str(invalid),
            "remedy": f"declare {KEY} as a list such as "
                      '["you@example.org", "*@users.noreply.github.com"], or remove it'}


def findings(mode: str, root: str, patterns: list[str] | None, hook_input: str = "",
             remote: str | None = None) -> list[Finding]:
    """The findings of one hook mode (`staged` or `pre-push`); none without a declaration."""
    if not patterns:
        return []
    if mode == "staged":
        return staged_findings(root, patterns)
    if mode == "pre-push":
        return push_findings(root, hook_input, patterns, remote)
    return []


def render(gate: str, mode: str, found: list[Finding]) -> str:
    """The human report: one line per finding, the remedy when an identity was refused, a total."""
    lines = [f.render() for f in found]
    if any(f.label == LABEL for f in found):
        lines.append(STAGED_REMEDY if mode == "staged" else PUSH_REMEDY)
    lines.append(f"{gate} ({mode}): {len(found)} finding(s)" if found else f"{gate} ({mode}): clean")
    return "\n".join(lines)


# The session a slot lock or a build reservation names: an explicit id, else the first set of these.
# OpenCode exports the first, Claude Code the second; the third is kept for compatibility.
SESSION_ENVS = ("OPENCODE_SESSION_ID", "CLAUDE_CODE_SESSION_ID", "CLAUDE_SESSION_ID")
NONE = "-"


def current_session(explicit: str | None = None) -> str | None:
    """`explicit`, else the first non-empty of `SESSION_ENVS`, else `None` (the caller writes `-`
    and says the protection that needs the id is inert)."""
    if explicit:
        return explicit
    for name in SESSION_ENVS:
        value = os.environ.get(name)
        if value:
            return value
    return None
