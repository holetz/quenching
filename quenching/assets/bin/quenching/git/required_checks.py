"""Which checks GitHub requires before a PR merges into a branch.

Two reads that need no admin right, because a branch can be held by either: the rulesets that apply
to it (`GET /repos/{owner}/{repo}/rules/branches/<branch>`) and the classic protection summarized in
`GET /repos/{owner}/{repo}/branches/<branch>`.
https://docs.github.com/en/rest/repos/rules#get-rules-for-a-branch
https://docs.github.com/en/rest/branches/branches#get-a-branch

`present`: at least one check is required, named in `contexts` · `absent`: both reads answered and
none is · `unreadable`: nothing is claimed, and `why` says what the host answered. A ruleset may let
somebody bypass it; these reads do not say who, so `present` never means "nobody can".

With `mark_partial`, a `present` row carries `partial`, the why, when `contexts` may not be every
required check: a full page of rules, a read that did not answer, a required check with no name, or a
part of the classic protection that was not understood.
"""
from __future__ import annotations

import json
from typing import Callable
from urllib.parse import quote

Tool = Callable[..., "tuple[int, str, str]"]

PAGE = 100


def _get(tool: Tool, cwd: str, gh: str, path: str) -> tuple[object, str]:
    code, out, err = tool(cwd, gh, "api", f"repos/{{owner}}/{{repo}}/{path}")
    if code != 0:
        said = (err or out).strip().splitlines()
        return None, said[-1] if said else f"no message, exit {code}"
    try:
        return json.loads(out), ""
    except json.JSONDecodeError:
        return None, "gh api returned an unreadable payload"


def _names(checks: object) -> list[str]:
    return [c["context"] for c in checks if isinstance(c, dict) and c.get("context")] \
        if isinstance(checks, list) else []


def _by_ruleset(rules: list) -> list[str]:
    return [name for rule in rules
            if isinstance(rule, dict) and rule.get("type") == "required_status_checks"
            for name in _names((rule.get("parameters") or {}).get("required_status_checks"))]


def _unnamed(rules: list) -> bool:
    """Whether an entry of the rules may require a check that `_by_ruleset` cannot name."""
    for rule in rules:
        if not isinstance(rule, dict):
            return True
        if rule.get("type") == "required_status_checks":
            checks = (rule.get("parameters") or {}).get("required_status_checks")
            if not isinstance(checks, list) or len(_names(checks)) != len(checks):
                return True
    return False


def _by_protection(branch: dict) -> list[str] | None:
    """The classic checks; None when GitHub says the branch is protected and leaves the block out."""
    protection = branch.get("protection")
    if not isinstance(protection, dict):
        return None if branch.get("protected") is not False else []
    required = protection.get("required_status_checks")
    if not isinstance(required, dict) or required.get("enforcement_level") == "off":
        return []
    return [*(required.get("contexts") or []), *_names(required.get("checks"))]


def _is_name(value: object) -> bool:
    return isinstance(value, str) and value != ""


def _is_check(value: object) -> bool:
    return isinstance(value, dict) and _is_name(value.get("context"))


def _understood(branch: dict) -> tuple[dict, bool]:
    """The classic answer without what was not understood in it, and whether anything was not. A
    protection or a block that is absent or null is understood."""
    protection = branch.get("protection")
    if not isinstance(protection, dict):
        return branch, protection is not None
    required = protection.get("required_status_checks")
    if not isinstance(required, dict):
        return branch, required is not None
    kept, odd = dict(required), False
    for key, known in (("contexts", _is_name), ("checks", _is_check)):
        if key in required:
            entries = required[key] if isinstance(required[key], list) else None
            kept[key] = [entry for entry in entries or [] if known(entry)]
            odd = odd or entries is None or len(kept[key]) != len(entries)
    return {**branch, "protection": {**protection, "required_status_checks": kept}}, odd


def read(tool: Tool, cwd: str, gh: str, branch: str, *, mark_partial: bool = False) -> dict:
    """`{branch, state, contexts}` plus `why` when unreadable or `partial` when maybe not whole.
    `tool` is preflight's runner."""
    ref = quote(branch, safe="")
    rules, rules_why = _get(tool, cwd, gh, f"rules/branches/{ref}?per_page={PAGE}")
    if not rules_why and not isinstance(rules, list):
        rules, rules_why = None, "the rules of the branch came back in an unknown shape"
    summary, summary_why = _get(tool, cwd, gh, f"branches/{ref}")
    odd = False
    if mark_partial and isinstance(summary, dict):
        summary, odd = _understood(summary)
    classic = _by_protection(summary) if isinstance(summary, dict) else None
    if classic is None and not summary_why:
        summary_why = "GitHub did not say what the branch protection requires"
    contexts = sorted({*(_by_ruleset(rules) if rules else []), *(classic or [])})
    if rules and len(rules) >= PAGE:
        rules_why = "the list of rules may be incomplete"
    why = "; ".join(dict.fromkeys(w for w in (rules_why, summary_why) if w))
    if contexts:
        partial = mark_partial and (
            why or ("a rule may require a check it does not name" if _unnamed(rules or []) else "")
            or ("a part of the classic protection was not understood" if odd else ""))
        return {"branch": branch, "state": "present", "contexts": contexts,
                **({"partial": partial} if partial else {})}
    if why:
        return {"branch": branch, "state": "unreadable", "contexts": [], "why": why}
    return {"branch": branch, "state": "absent", "contexts": []}


def describe(row: dict) -> str:
    said = {"present": ", ".join(row["contexts"]), "absent": "none",
            "unreadable": f"could not be read ({row.get('why')})"}[row["state"]]
    return f"required checks on {row['branch']}: {said}"
