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
required check: a full page of rules or a read that did not answer. And an answer that is not wholly a
shape known here puts `unclear`, the why, on the row, which is `unreadable` when it names no check.
"""
from __future__ import annotations

import json
from typing import Callable
from urllib.parse import quote

Tool = Callable[..., "tuple[int, str, str]"]

PAGE = 100

# The keys of the answers `mark_partial` knows, optional ones included; any other is not understood.
# Rules ("Get rules for a branch"): a rule has `type`, `ruleset_source_type`, `ruleset_source`,
# `ruleset_id`, `parameters`; those of `required_status_checks` are `required_status_checks` (required),
# `strict_required_status_checks_policy` (required) and `do_not_enforce_on_create` (optional), and each
# check is `context` (required) and `integration_id` (optional). Source: the docs of the rules endpoints.
# Branch ("Get a branch"): the `required_status_checks` block is `url`, `enforcement_level`, `contexts`,
# `checks`, `contexts_url`, `strict`, and each check is `context` and `app_id`. Source: GitHub's docs
# example and real answers for `enforcement_level`, `contexts`, `checks`; `url`, `contexts_url`, `strict`
# and `app_id` are from the schema `protected-branch-required-status-check`, recalled, not read.
# Only `contexts` is demanded: the docs example of a branch answers without `checks`.
RULE_KEYS = {"type", "ruleset_source_type", "ruleset_source", "ruleset_id", "parameters"}
PARAMETER_KEYS = {"required_status_checks", "strict_required_status_checks_policy", "do_not_enforce_on_create"}
RULE_CHECK_KEYS = {"context", "integration_id"}
BLOCK_KEYS = {"url", "enforcement_level", "contexts", "checks", "contexts_url", "strict"}
BLOCK_CHECK_KEYS = {"context", "app_id"}
LEVELS = ("off", "non_admins", "everyone")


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


def _is_check(value: object, keys: set[str]) -> bool:
    return isinstance(value, dict) and set(value) <= keys and _is_name(value.get("context"))


def _known(entries: object, known: Callable[[object], bool]) -> tuple[list, bool]:
    """The entries of a list that are understood, and whether it is no list or left one out."""
    if not isinstance(entries, list):
        return [], True
    kept = [entry for entry in entries if known(entry)]
    return kept, len(kept) != len(entries)


def _understood_rules(rules: list) -> tuple[list, bool]:
    """The rules without what was not understood in them, and whether anything was not."""
    kept, odd = [], False
    for rule in rules:
        if not isinstance(rule, dict) or not _is_name(rule.get("type")):
            odd = True
            continue
        if rule["type"] == "required_status_checks":
            parameters = rule.get("parameters")
            checks, bad = _known(parameters.get("required_status_checks") if isinstance(parameters, dict) else None,
                                 lambda check: _is_check(check, RULE_CHECK_KEYS))
            odd = odd or bad or not set(rule) <= RULE_KEYS or not set(parameters) <= PARAMETER_KEYS
            rule = {**rule, "parameters": {"required_status_checks": checks}}
        kept.append(rule)
    return kept, odd


def _understood_branch(branch: dict) -> tuple[dict, bool]:
    """The same for the classic answer. A protection or a block that is absent or null is understood."""
    protection = branch.get("protection")
    if not isinstance(protection, dict):
        return branch, protection is not None
    required = protection.get("required_status_checks")
    if not isinstance(required, dict):
        return branch, required is not None
    odd = (not set(required) <= BLOCK_KEYS or "contexts" not in required
           or required.get("enforcement_level", "everyone") not in LEVELS)
    kept = dict(required)
    for key, known in (("contexts", _is_name), ("checks", lambda check: _is_check(check, BLOCK_CHECK_KEYS))):
        if key in required:
            kept[key], bad = _known(required[key], known)
            odd = odd or bad
    return {**branch, "protection": {**protection, "required_status_checks": kept}}, odd


def read(tool: Tool, cwd: str, gh: str, branch: str, *, mark_partial: bool = False) -> dict:
    """`{branch, state, contexts}` plus `why` when unreadable, `partial` or `unclear` when maybe not whole.
    `tool` is preflight's runner."""
    ref = quote(branch, safe="")
    rules, rules_why = _get(tool, cwd, gh, f"rules/branches/{ref}?per_page={PAGE}")
    unclear = mark_partial and not rules_why and not isinstance(rules, list)
    if not rules_why and not isinstance(rules, list):
        rules, rules_why = None, "the rules of the branch came back in an unknown shape"
    summary, summary_why = _get(tool, cwd, gh, f"branches/{ref}")
    cut = bool(rules) and len(rules) >= PAGE
    if mark_partial:
        unclear = unclear or (not summary_why and not isinstance(summary, dict))
        if rules:
            rules, odd = _understood_rules(rules)
            unclear = unclear or odd
        if isinstance(summary, dict):
            summary, odd = _understood_branch(summary)
            unclear = unclear or odd
    classic = _by_protection(summary) if isinstance(summary, dict) else None
    if classic is None and not summary_why:
        summary_why = "GitHub did not say what the branch protection requires"
    contexts = sorted({*(_by_ruleset(rules) if rules else []), *(classic or [])})
    if cut:
        rules_why = "the list of rules may be incomplete"
    why = "; ".join(dict.fromkeys(w for w in (rules_why, summary_why) if w))
    doubt = {"unclear": f"the protection of {branch} was not understood"} if unclear else {}
    if contexts:
        partial = {"partial": why} if mark_partial and why else {}
        return {"branch": branch, "state": "present", "contexts": contexts, **partial, **doubt}
    if doubt:
        return {"branch": branch, "state": "unreadable", "contexts": [], "why": doubt["unclear"], **doubt}
    if why:
        return {"branch": branch, "state": "unreadable", "contexts": [], "why": why}
    return {"branch": branch, "state": "absent", "contexts": []}


def describe(row: dict) -> str:
    said = {"present": ", ".join(row["contexts"]), "absent": "none",
            "unreadable": f"could not be read ({row.get('why')})"}[row["state"]]
    return f"required checks on {row['branch']}: {said}"
