"""The merge of quenching's own hooks and `attribution` into a target's `.claude/settings.json`.

Pure: it takes the current text (or None) and the wanted entries and returns the new text, or
refuses. The file belongs to the user; only the entries whose command points under
`.agents/quenching/assets/hooks/` are quenching's, and that path is the marker that identifies them
even when no deploy manifest exists.

The GitHub Copilot harness reads this same file, and on Windows it runs the command through
PowerShell or cmd, not bash. So the command is one polyglot line — a Python prefix and `-I -c "…"`
whose code holds no `$`, no backtick and no double quote — that every one of those shells hands to
Python unchanged. The hooks declared on one `(event, matcher)` pair share one group and one handler
where they can: a shell pair that would need two or more handlers (several `if` rules) gets one with
no `if`, so one process runs whatever the command, and its dispatcher reads stdin once and picks the
bodies to load (`body_filters` carries the rules of the repository's own bodies to it).
"""
from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field

from quenching.common import access

MARKER = ".agents/quenching/assets/hooks/"
_NAME = re.compile(re.escape(MARKER) + r"([A-Za-z0-9_-]+)\.(?:sh|py)\b")
PYTHON = ("python3",)  # the prefix when the repository declares no `shared.mcp.command`
ATTRIBUTION = {"commit": "", "pr": ""}
DISPATCH = "dispatch"  # the body every entry runs; the declared bodies are its arguments
SHELL_TOOLS = {"Bash", "PowerShell", "bash", "powershell"}  # a matcher of these alone is a shell's
SHELL_EVENTS = ("PreToolUse", "PostToolUse")
# The keys of a handler that change whether it runs or blocks: one shared handler takes them only
# where every handler it replaces had them.
_ALL_OR_NONE = ("async", "asyncRewake", "once")
_SAFE = re.compile(r"[A-Za-z0-9_-]+")
# A body the repository declares in `shared.dispatch.bodies`: a path relative to its root, in
# characters bash, PowerShell and cmd all pass unchanged.
_PROJECT = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_./-]*\.py")
# The dispatcher's own deadline sits this far below the harness timeout, so it exits first.
DEADLINE_MARGIN = 5


def project_body(path: str) -> bool:
    """`path` is a body the repository may declare: relative, inside the root, shell-neutral."""
    return bool(_PROJECT.fullmatch(path)) and ".." not in path.split("/")


def deadline_for(timeout: int) -> int:
    """The dispatcher's deadline for an entry the harness kills at `timeout` seconds."""
    return max(1, int(timeout) - DEADLINE_MARGIN)


class SettingsRefusal(ValueError):
    """The existing file cannot be merged safely; nothing is written."""


@dataclass
class Merged:
    text: str | None
    attribution: list[str] = field(default_factory=list)   # keys the deploy owns, still ""
    mcpjson: bool = False  # the deploy wrote `quenching` into `enabledMcpjsonServers`
    permissions: list[str] = field(default_factory=list)  # rules this deploy added to `allow`
    ask: list[str] = field(default_factory=list)  # rules this deploy added to `ask`
    warnings: list[str] = field(default_factory=list)


_DRIVE = re.compile(r"[A-Za-z]:\\")


def _word(part: str) -> str:
    if any(c.isspace() for c in part):
        return f'"{part}"'
    # Bash drops the backslashes of an unquoted drive path, and PowerShell reads a quoted first word
    # as text: forward slashes run unquoted in bash, PowerShell and cmd.
    return part.replace("\\", "/") if _DRIVE.match(part) else part


def dispatch_command(names: list[str], prefix: list[str] | tuple[str, ...] = PYTHON,
                     deadline: int | None = None, merged: str | None = None) -> str:
    """The one line bash, PowerShell and cmd all read the same way: the project root from
    `CLAUDE_PROJECT_DIR`, then `COPILOT_PROJECT_DIR`, then the first ancestor of the working
    directory carrying `.git`; `{}` when the dispatcher is not installed, else the dispatcher's
    `main` with the body names as its arguments — every body of one matcher in one
    interpreter. The walk stops at the worktree root, so a `.agents` above the project never
    answers for it, and an event keeps the same answer from any directory of the project.
    `deadline` becomes `--deadline=<s>`, the dispatcher's own exit before the harness timeout.
    `merged`, the event of the one shell handler of a pair, becomes `--merged=<event>`. The
    dispatcher is imported, not run as a path, so its cached bytecode is used."""
    for name in names:
        if not (_SAFE.fullmatch(name) or project_body(name)) or name == DISPATCH:
            raise ValueError(f"hook name {name!r} must match [A-Za-z0-9_-]+ or be a relative "
                             f"`.py` path inside the repository, and not be {DISPATCH!r}")
    code = ("import os,sys;"
            "r=os.path.abspath(os.environ.get('CLAUDE_PROJECT_DIR') or "
            "os.environ.get('COPILOT_PROJECT_DIR') or os.getcwd());"
            "c=[r];"
            "[c.append(os.path.dirname(c[-1])) for _ in range(r.count(os.sep))];"
            "g=next((i for i,x in enumerate(c) if os.path.exists(os.path.join(x,'.git'))),-1);"
            "c=c[:g+1] if g>=0 else [r];"
            f"m='{MARKER}{DISPATCH}.py';"
            "p=next((os.path.join(x,m) for x in c if os.path.isfile(os.path.join(x,m))),'');"
            "p or (print('{}'),sys.exit(0));"
            "sys.path.insert(0,os.path.dirname(p));"
            "import dispatch;dispatch.main()")
    head = [f"--deadline={deadline}"] if deadline is not None else []
    head += [f"--merged={merged}"] if merged else []
    return " ".join(_word(part) for part in prefix) + f' -I -c "{code}" ' + " ".join([*head, *names])


def _shell_matcher(event: str, matcher: str) -> frozenset | None:
    """The tools a shell pair's matcher names, else None."""
    tools = frozenset(matcher.split("|"))
    return tools if event in SHELL_EVENTS and tools <= SHELL_TOOLS else None


def _handlers(hooks: list[dict]) -> dict[str | None, list[dict]]:
    """The bodies of a pair per `if` rule, None for those with none."""
    handlers: dict[str | None, list[dict]] = {}
    unfiltered = [h for h in hooks if not h.get("if")]
    if unfiltered:
        handlers[None] = unfiltered
    for hook in hooks:
        for rule in dict.fromkeys(hook.get("if") or ()):
            handlers.setdefault(rule, []).append(hook)
    return handlers


def _pairs(declared: list[dict]) -> dict[tuple[str, str], tuple[list[dict], bool]]:
    """`(event, matcher)` -> its bodies and whether they share one handler with no `if`: every shell
    pair but the one whose bodies all declare the same single rule. A pair whose shell tools are all
    named by a wider pair of the same event joins it, so one call never starts two."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for hook in declared:
        groups.setdefault((hook["event"], hook["matcher"]), []).append(hook)
    out = {pair: (hooks, False) for pair, hooks in groups.items()}
    tools = {pair: _shell_matcher(*pair) for pair in out}
    for pair in sorted((p for p in out if tools[p]), key=lambda p: -len(tools[p])):
        if pair not in out:
            continue
        hooks, _ = out[pair]
        inside = [p for p in out if p != pair and p[0] == pair[0] and tools[p]
                  and tools[p] <= tools[pair]]
        hooks = [*hooks, *(h for p in inside for h in out.pop(p)[0])]
        handlers = _handlers(hooks)
        out[pair] = (hooks, bool(inside) or len(handlers) > 1 or None in handlers)
    return out


def desired_entries(declared: list[dict], prefix: list[str] | tuple[str, ...] = PYTHON) -> list[dict]:
    """The wanted handlers, from `owned.hooks` declarations. A shell pair gets one handler with no
    `if` over every body in declaration order, unless its bodies all declare the same single rule,
    which it then keeps; any other `(event, matcher)` gets one handler without `if` over the bodies that declare none, then one per distinct rule. A
    handler takes the widest timeout of its bodies and the dispatcher's deadline under it. A
    repository body (`shared.dispatch.bodies`, named by its path) joins its pair the same way."""
    out = []
    for (event, matcher), (hooks, merged) in _pairs(declared).items():
        for rule, bodies in ({None: hooks} if merged else _handlers(hooks)).items():
            names = list(dict.fromkeys(h["name"] for h in bodies))
            timeout = max(h["timeout"] for h in bodies)
            entry = {"name": DISPATCH, "event": event, "matcher": matcher, "hooks": names,
                     "timeout": timeout, "merged": merged,
                     "command": dispatch_command(names, prefix, deadline_for(timeout),
                                                 event if merged else None)}
            if rule is not None:
                entry["if"] = rule
            out.append(entry)
    return out


def body_filters(declared: list[dict]) -> dict:
    """`{event: {body: {"if": [...], "tools": [...]}}}` for the repository bodies of a shared
    handler: what their own handler used to filter. `if` only where every declaration of the body
    has one, `tools` only where its matchers name fewer shells than the shared handler's."""
    out: dict = {}
    for (event, matcher), (hooks, merged) in _pairs(declared).items():
        if not merged:
            continue
        for name in dict.fromkeys(h["name"] for h in hooks if project_body(h["name"])):
            own = [h for h in hooks if h["name"] == name]
            found = {}
            if all(h.get("if") for h in own):
                found["if"] = list(dict.fromkeys(rule for h in own for rule in h["if"]))
            tools = {tool.lower() for h in own for tool in h["matcher"].split("|")}
            if tools < {tool.lower() for tool in matcher.split("|")}:
                found["tools"] = sorted(tools)
            if found:
                out.setdefault(event, {})[name] = found
    return out


def _own_name(hook) -> str | None:
    if not isinstance(hook, dict) or hook.get("type") != "command":
        return None
    found = _NAME.search(str(hook.get("command", "")))
    return found.group(1) if found else None


def _refuse(why: str):
    raise SettingsRefusal(why)


def _handler(want: dict, base: dict) -> dict:
    """`want` as a settings handler, keeping the keys the user added to the entry it replaces."""
    hook = {key: value for key, value in base.items() if key != "if"}
    hook.update(type="command", command=want["command"], timeout=want["timeout"])
    if "if" in want:
        hook["if"] = want["if"]
    return hook


def _own_handlers(hooks: dict) -> dict[tuple[str, str], list[dict]]:
    """quenching's handlers already in the file, per `(event, matcher)`, in file order."""
    found: dict[tuple[str, str], list[dict]] = {}
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            _refuse(f"`hooks.{event}` must be a list")
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            for hook in inner if isinstance(inner, list) else ():
                if _own_name(hook):
                    found.setdefault((event, group.get("matcher", "")), []).append(hook)
    return found


def _shared_base(current: list[dict]) -> dict:
    """The keys of every handler of ours a pair had, for the one handler that replaces them."""
    base: dict = {}
    for hook in current:
        for key, value in hook.items():
            if key not in _ALL_OR_NONE or all(key in other for other in current):
                base.setdefault(key, value)
    return base


def _merge_hooks(doc: dict, wanted: list[dict]) -> None:
    """The `(event, matcher)` pair is the unit: the first handler of ours found in the file is
    replaced by every wanted handler of the pair, so the user's ordering survives, and the other
    handlers of ours (an older layout, a rule that left) go. A pair nothing wants any more loses
    ours."""
    hooks = doc.get("hooks")
    if hooks is None:
        hooks = {}
    elif not isinstance(hooks, dict):
        _refuse("`hooks` must be an object")
    pending: dict[tuple[str, str], list[dict]] = {}
    for want in wanted:
        pending.setdefault((want["event"], want["matcher"]), []).append(want)
    current = _own_handlers(hooks)
    emptied_events = []
    for event, groups in hooks.items():
        kept = []
        for group in groups:
            inner = group.get("hooks") if isinstance(group, dict) else None
            if not isinstance(inner, list) or not any(_own_name(h) for h in inner):
                kept.append(group)
                continue
            pair = (event, group.get("matcher", ""))
            rest = []
            for hook in inner:
                if _own_name(hook) is None:
                    rest.append(hook)
                    continue
                by_rule = {h.get("if"): h for h in current[pair]}
                rest.extend(_handler(want, _shared_base(current[pair]) if want.get("merged")
                                     else by_rule.get(want.get("if"), hook))
                            for want in pending.pop(pair, ()))
            if rest:
                kept.append({**group, "hooks": rest})
        if kept:
            hooks[event] = kept
        else:
            emptied_events.append(event)
    for event in emptied_events:
        del hooks[event]
    for (event, matcher), wants in pending.items():
        hooks.setdefault(event, []).append(
            {"matcher": matcher, "hooks": [_handler(want, {}) for want in wants]})
    if hooks:
        doc["hooks"] = hooks
    else:
        doc.pop("hooks", None)


def _merge_attribution(doc: dict, wanted: dict | None, recorded: list[str], out: Merged) -> None:
    current = doc.get("attribution")
    if current is None:
        current = {}
    elif not isinstance(current, dict):
        _refuse("`attribution` must be an object")
    if wanted is None:
        for key in recorded:
            if current.get(key) == "":
                del current[key]
        if current:
            doc["attribution"] = current
        else:
            doc.pop("attribution", None)
        return
    for key, value in wanted.items():
        if key not in current:
            current[key] = value
            out.attribution.append(key)
        elif current[key] == value:
            if key in recorded:
                out.attribution.append(key)
        else:
            out.warnings.append(f"attribution.{key} is {current[key]!r} in .claude/settings.json; "
                                "left as the user wrote it")
    doc["attribution"] = current


SERVER = "quenching"  # the `.mcp.json` server the deploy registers, approved by name


def _names(doc: dict, key: str) -> list:
    names = doc.get(key)
    if names is None:
        return []
    if not isinstance(names, list):
        _refuse(f"`{key}` must be a list")
    return names


def _merge_mcpjson(doc: dict, wanted: bool, recorded: bool, out: Merged) -> None:
    """Approve the registered server in `enabledMcpjsonServers`, unless the user disabled it;
    take it out again only when the deploy wrote it."""
    enabled = _names(doc, "enabledMcpjsonServers")
    if wanted:
        if SERVER in _names(doc, "disabledMcpjsonServers"):
            out.warnings.append(f"disabledMcpjsonServers names {SERVER} in .claude/settings.json; "
                                "left as the user wrote it, so the server stays off")
            out.mcpjson = recorded and SERVER in enabled
            return
        if SERVER not in enabled:
            doc["enabledMcpjsonServers"] = [*enabled, SERVER]
            out.mcpjson = True
        else:
            out.mcpjson = recorded
    elif recorded and SERVER in enabled:
        rest = [name for name in enabled if name != SERVER]
        if rest:
            doc["enabledMcpjsonServers"] = rest
        else:
            doc.pop("enabledMcpjsonServers", None)


def _merge_permissions(doc: dict, wanted: list[str] | None, recorded: list[str],
                       out: Merged) -> None:
    """Append the access rules to `permissions.allow`, and take out only the ones a past deploy
    wrote and this one no longer wants: the list is the user's, the deny/ask entries are never
    touched, and a rule already there is theirs unless an earlier deploy recorded it."""
    current = doc.get("permissions")
    if current is None:
        current = {}
    elif not isinstance(current, dict):
        _refuse("`permissions` must be an object")
    allow = current.get("allow")
    if allow is None:
        allow = []
    elif not isinstance(allow, list):
        _refuse("`permissions.allow` must be a list")
    if not wanted:
        rest = [rule for rule in allow if rule not in recorded]
        if len(rest) != len(allow):
            if rest:
                current["allow"] = rest
            else:
                current.pop("allow", None)
    else:
        allow = [rule for rule in allow if rule in wanted or rule not in recorded]
        for rule in wanted:
            if rule not in allow:
                allow.append(rule)
                out.permissions.append(rule)
            elif rule in recorded:
                out.permissions.append(rule)
        if allow:
            current["allow"] = allow
        else:
            current.pop("allow", None)
    if current:
        doc["permissions"] = current
    else:
        doc.pop("permissions", None)


def _merge_ask(doc: dict, wanted: list[str] | None, recorded: list[str], out: Merged) -> None:
    """Append the `permissions.ask` rules, and take out only the recorded ones no longer wanted.
    What a rule of the user's settles is their choice, and nothing is added for it: one in any list that
    names `finding-return`, only an `allow` that covers the write for `cq bootstrap` (`access.ASKS`). A
    recorded `ask` is the deploy's, so an older pattern gives way to the new one."""
    if not wanted and not recorded:
        return
    current = doc.get("permissions")
    if current is None:
        current = {}
    elif not isinstance(current, dict):
        _refuse("`permissions` must be an object")
    ask = current.get("ask")
    if ask is None:
        ask = []
    elif not isinstance(ask, list):
        _refuse("`permissions.ask` must be a list")
    wanted = list(wanted or [])
    rules = [(name, rule) for name in ("allow", "ask", "deny")
             for rule in (current.get(name) if isinstance(current.get(name), list) else [])]
    settled = {f"Bash({pattern})" for pattern in access.settled(
        [(name, rule) for name, rule in rules if isinstance(rule, str)
         and not (name == "ask" and (rule in wanted or rule in recorded))])}
    kept = [rule for rule in ask if rule in wanted or rule not in recorded]
    changed = len(kept) != len(ask)
    for rule in wanted:
        if rule in kept:
            if rule in recorded:
                out.ask.append(rule)
        elif rule not in settled:
            kept.append(rule)
            out.ask.append(rule)
            changed = True
    if not changed:
        return
    if kept:
        current["ask"] = kept
    else:
        current.pop("ask", None)
    if current:
        doc["permissions"] = current
    else:
        doc.pop("permissions", None)


def merge(text: str | None, wanted: list[dict], attribution: dict | None = None,
          recorded: list[str] | None = None, mcpjson: bool = False,
          mcpjson_recorded: bool = False, permissions: list[str] | None = None,
          permissions_recorded: list[str] | None = None, ask: list[str] | None = None,
          ask_recorded: list[str] | None = None) -> Merged:
    """The settings text after the merge. `text` None means the file does not exist. `mcpjson`
    asks for the registered server's approval; `mcpjson_recorded` says a past deploy wrote it."""
    out = Merged(text=text)
    if text is None:
        original: dict = {}
    else:
        try:
            original = json.loads(text)
        except ValueError as exc:
            raise SettingsRefusal(f"not valid JSON: {exc}") from exc
        if not isinstance(original, dict):
            _refuse("the root must be an object")
    doc = copy.deepcopy(original)
    _merge_hooks(doc, wanted)
    _merge_attribution(doc, attribution, list(recorded or []), out)
    _merge_mcpjson(doc, mcpjson, mcpjson_recorded, out)
    _merge_permissions(doc, permissions, list(permissions_recorded or []), out)
    _merge_ask(doc, ask, list(ask_recorded or []), out)
    if doc == original:
        return out
    out.text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    return out
