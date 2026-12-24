"""Which OpenCode permission rule answers: the order the config is read in, and wildcard overlap.

Standard library only and with no import from `quenching`: the deploy also embeds this source in the
per-user bootstrap, which runs alone.
"""
from functools import lru_cache

# OpenCode (v2.4.5) reads `tools`, then `permission` in the order of its keys, then
# `permissions`, and the last rule whose action and resource match decides (`findLast`).
_ACTIONS = {"bash": "shell", "write": "edit", "patch": "edit", "apply_patch": "edit",
            "task": "subagent"}


def _forms(pattern: str) -> tuple[str, ...]:
    """The wildcard shapes `pattern` stands for: a final ` *` is optional."""
    pattern = pattern.replace("\\", "/").casefold()
    return (pattern, pattern[:-2]) if pattern.endswith(" *") else (pattern,)


def _meet(left: str, right: str) -> bool:
    """Some text matches both wildcard patterns (`*` any run, `?` one character)."""
    @lru_cache(maxsize=None)
    def at(i: int, j: int) -> bool:
        if i == len(left) and j == len(right):
            return True
        if i < len(left) and left[i] == "*":
            return at(i + 1, j) or (j < len(right) and at(i, j + 1))
        if j < len(right) and right[j] == "*":
            return at(i, j + 1) or (i < len(left) and at(i + 1, j))
        return (i < len(left) and j < len(right)
                and (left[i] == right[j] or "?" in (left[i], right[j])) and at(i + 1, j + 1))
    return at(0, 0)


def _overlap(left: str, right: str) -> bool:
    return any(_meet(one, other) for one in _forms(left) for other in _forms(right))


def _key_rules(key: str, value) -> list[tuple]:
    action = _ACTIONS.get(key, key)
    if isinstance(value, dict):
        return [(key, action, resource, effect) for resource, effect in value.items()]
    return [(key, action, "*", value)]


def _rules(document: dict, before: str | None = None) -> list[tuple]:
    """`(permission key, action, resource, effect)` in the order OpenCode reads them; with
    `before`, only what precedes that key of `permission` (an absent key will be put first)."""
    tools = document.get("tools")
    found = [(None, _ACTIONS.get(name, name), "*", "allow" if on else "deny")
             for name, on in (tools.items() if isinstance(tools, dict) else ())]
    permission = document.get("permission")
    if isinstance(permission, str):
        permission = {"*": permission}
    permission = permission if isinstance(permission, dict) else {}
    keys = list(permission)
    if before is not None:
        keys = keys[:keys.index(before)] if before in keys else []
    for key in keys:
        found += _key_rules(key, permission[key])
    if before is None and isinstance(document.get("permissions"), list):
        found += [(None, _ACTIONS.get(str(rule.get("action")), str(rule.get("action"))),
                   str(rule.get("resource", "*")), rule.get("effect"))
                  for rule in document["permissions"] if isinstance(rule, dict)]
    return found


def _refusals(rules: list[tuple], key: str, pattern: str) -> list[tuple]:
    """The `deny` and `ask` rules of `rules` that answer a command `pattern` also matches."""
    action = _ACTIONS.get(key, key)
    return [rule for rule in rules
            if rule[3] in ("deny", "ask") and _meet(rule[1], action) and _overlap(rule[2], pattern)]
