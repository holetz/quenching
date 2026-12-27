"""The one process the quenching hooks of a `.claude/settings.json` handler run in.

The deploy wires one handler per `(event, matcher)` pair where it can, and passes the body names
as arguments:
`<python> -I -c "<import this file>" --deadline=25 --merged=PreToolUse deny-claude-coauthor guard-shell`.
This file reads stdin once, hands it to each body's `decide(raw) -> dict`, and prints one combined
answer, so a handler pays one interpreter start however many bodies it runs.

A body is loaded only where a cheap reading of the event says it may have something to say:
`guard-shell` when the command matches its own `FAST`, and a repository body of a shared handler
(`--merged=<event>`) unless the command surely matches none of the `if` rules it declared
(`rules.json`, `dispatch`). Any doubt loads the body. In a shared handler each body runs in a thread
of its own, so a slow one holds no other back.

A body is a quenching name (`[A-Za-z0-9_-]+`, looked up beside this file) or a `.py` path relative
to the project root that the repository declared in `shared.dispatch.bodies`; a path that resolves
outside the root is skipped.

Combining: the first `permissionDecision: deny` wins and every deny reason is kept; without one, an
`ask` is forwarded with every ask reason; the
`systemMessage` of each body is joined with "; " and its `additionalContext` with " ". A body that
answers `{"decision": "block", "reason": ...}` (`Stop`, `SubagentStop`, `PostToolUse`) blocks the
event, and the reasons of every blocking body are joined with " ". A body that
is not installed, has no `decide`, raises or calls `sys.exit` is skipped. Fails open: any error of
its own prints `{}`, and it always exits 0 — exit 2 is what Claude Code reads as a block.

`--deadline=<seconds>` bounds the whole run, the stdin read included: past it the process prints
the answers already in (`{}` when there is none) and ends itself with `os._exit(0)`, so it never
outlives the harness timeout as an orphan.
"""
import importlib.util
import json
import os
import re
import sys
import threading

NAME = re.compile(r"[A-Za-z0-9_-]+")
PATH = re.compile(r"[A-Za-z0-9_.][A-Za-z0-9_./-]*\.py")
DEADLINE = re.compile(r"--deadline=(\d+(?:\.\d+)?)")
MERGED = re.compile(r"--merged=([A-Za-z]+)")
HOOKS_DIR = os.path.join(".agents", "quenching", "assets", "hooks")
# `guard-shell.py`'s own `FAST`, so its 3000 lines are compiled only for a command it reads;
# `test_hook_dispatch.py` holds the two equal.
PRECHECKS = {"guard-shell": r"git|gh|az[\s\S]*repos|nohup|sleep|&|\.env"}
SHELL_TOOLS = ("Bash", "PowerShell")
# PowerShell resolves aliases, so a rule naming one of these says nothing about the text typed.
ALIASED = ("chdir", "copy", "echo", "erase", "kill", "mkdir", "move", "rmdir", "sleep", "sort",
           "start", "type", "where", "write")


def project_root(directory: str) -> str:
    """The repository this dispatcher is installed in: four levels above
    `.agents/quenching/assets/hooks/`, else the working directory."""
    if os.path.normcase(directory).endswith(os.path.normcase(HOOKS_DIR)):
        return os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(directory))))
    return os.getcwd()


def _body_path(directory: str, name: str) -> str | None:
    """The file a body argument names, or None when it is unsafe."""
    if NAME.fullmatch(name):
        return None if name == "dispatch" else os.path.join(directory, name + ".py")
    if not PATH.fullmatch(name) or ".." in name.split("/"):
        return None
    root = os.path.realpath(project_root(directory))
    path = os.path.realpath(os.path.join(root, *name.split("/")))
    return path if os.path.commonpath([root, path]) == root else None


def _decide(directory: str, name: str):
    """The body's `decide`, or None when it is not installed or has none."""
    path = _body_path(directory, name)
    if path is None or not os.path.isfile(path):
        return None
    module_name = "quenching_hook_" + re.sub(r"[^A-Za-z0-9_]", "_", name)
    spec = importlib.util.spec_from_file_location(module_name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, "decide", None)


def combine(outputs: list[dict]) -> dict:
    messages, contexts, denies, asks, blocks, specific = [], [], [], [], [], {}
    for out in outputs:
        if not isinstance(out, dict) or not out:
            continue
        if isinstance(out.get("systemMessage"), str):
            messages.append(out["systemMessage"])
        if out.get("decision") == "block":  # Stop, SubagentStop and PostToolUse
            blocks.append(out.get("reason") if isinstance(out.get("reason"), str) else "")
        inner = out.get("hookSpecificOutput")
        if not isinstance(inner, dict):
            continue
        specific.setdefault("hookEventName", inner.get("hookEventName"))
        if inner.get("permissionDecision") == "deny":
            denies.append(inner.get("permissionDecisionReason") or "")
        elif inner.get("permissionDecision") == "ask":
            asks.append(inner.get("permissionDecisionReason") or "")
        if isinstance(inner.get("additionalContext"), str):
            contexts.append(inner["additionalContext"])
    if not (messages or contexts or denies or asks or blocks):
        return {}
    result: dict = {}
    if messages:
        result["systemMessage"] = "; ".join(messages)
    if blocks:
        result["decision"] = "block"
        result["reason"] = " ".join(reason for reason in blocks if reason)
    if denies or asks:
        specific["permissionDecision"] = "deny" if denies else "ask"
        specific["permissionDecisionReason"] = " ".join(reason for reason in denies or asks if reason)
    if contexts:
        specific["additionalContext"] = " ".join(contexts)
    if denies or asks or contexts:
        result["hookSpecificOutput"] = {key: value for key, value in specific.items()
                                        if value is not None}
    return result


def _command(event) -> str | None:
    """The shell command of an event, from `tool_input` or Copilot's `toolArgs`; None in doubt."""
    try:
        args = event.get("tool_input")
        if args is None:
            args = event.get("toolArgs")
            if isinstance(args, str):
                args = json.loads(args)
        command = args.get("command")
        return command if isinstance(command, str) else None
    except (AttributeError, ValueError):
        return None


def surely_unmatched(rule: str, tool: str, command: str) -> bool:
    """Whether Claude Code would surely start no handler for `rule` on this call. A superset of its
    matching: every literal word of the pattern is looked for anywhere in the command."""
    found = re.fullmatch(r"(\w+)(?:\((.*)\))?", rule, re.S)
    if not found or tool not in SHELL_TOOLS or found.group(1) not in SHELL_TOOLS:
        return False
    named, pattern = found.groups()
    if named != tool:
        return True
    if pattern is None:
        return False
    program_only = re.fullmatch(r"[^\s*]+(?: \*|:\*)?", pattern)
    if pattern.endswith(":*"):
        pattern = pattern[:-2] + "*"
    plain = re.sub(r"""\\\r?\n|['"\\]""", "", command)
    words = [word for word in re.split(r"[*\s]+", re.sub(r"""['"\\]""", "", pattern)) if word]
    if tool == "PowerShell":
        plain, words = plain.lower(), [word.lower() for word in words]
        if words and not pattern.startswith("*") and (
                "-" in words[0] or len(words[0]) <= 3 or words[0] in ALIASED):
            return False
    # Claude Code runs the handler on what it cannot split, and a rule that names more than the
    # program on any substitution or variable.
    if any(mark in command for mark in ("<<", "<(", ">(", "$'")):
        return False
    if command.count("'") % 2 or command.count('"') % 2:
        return False
    if not program_only and ("$" in command or "`" in command):
        return False
    return any(word not in plain for word in words)


def _filters(directory: str, event_name: str) -> dict:
    try:
        with open(os.path.join(directory, "rules.json"), encoding="utf-8") as handle:
            found = json.load(handle)["dispatch"][event_name]
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def selected(raw: str, names: list[str], directory: str, merged: str | None) -> list[str]:
    """The bodies of `names` this event may concern, in the order given; all of them in doubt."""
    try:
        event = json.loads(raw)
        command = _command(event)
        tool = event.get("tool_name") or event.get("toolName")
    except (ValueError, AttributeError):
        return names
    if command is None:
        return names
    filters = _filters(directory, merged) if merged and any(n.endswith(".py") for n in names) else {}
    out = []
    for name in names:
        pattern = PRECHECKS.get(name)
        if pattern:
            readings = (re.sub(r"\\\r?\n", "", command), command, command.replace("\r", ""))
            if not any(re.search(pattern, text) for text in readings):
                continue
        rule = filters.get(name)
        if isinstance(rule, dict) and isinstance(tool, str):
            tools, rules = rule.get("tools"), rule.get("if")
            if tools and tool.lower() in ("bash", "powershell") and tool.lower() not in tools:
                continue
            # `if` is Claude Code's: another harness that ignores it keeps running the body.
            if rules and os.environ.get("CLAUDE_CODE_ENTRYPOINT") \
                    and all(surely_unmatched(r, tool, command) for r in rules):
                continue
        out.append(name)
    return out


def run(raw: str, names: list[str], directory: str, merged: str | None = None,
        outputs: dict | None = None) -> dict:
    """The combined answer of the bodies; `outputs` receives each one, by its place, as it comes."""
    outputs = {} if outputs is None else outputs
    try:
        names = selected(raw, names, directory, merged)
    except Exception:  # a selection that fails loads every body
        pass

    def one(place: int, name: str) -> None:
        try:
            decide = _decide(directory, name)
            if decide is not None:
                outputs[place] = decide(raw)
        except KeyboardInterrupt:
            raise
        except BaseException:  # a body's `sys.exit` skips that body, never the others
            return

    if merged and len(names) > 1:
        workers = [threading.Thread(target=one, args=pair, daemon=True) for pair in enumerate(names)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
    else:
        for place, name in enumerate(names):
            one(place, name)
    return combine([outputs[place] for place in sorted(outputs)])


def _split(argv: list[str]) -> tuple[float | None, str | None, list[str]]:
    deadline, merged, names = None, None, []
    for arg in argv:
        found, shared = DEADLINE.fullmatch(arg), MERGED.fullmatch(arg)
        if found:
            deadline = float(found.group(1))
        elif shared:
            merged = shared.group(1)
        else:
            names.append(arg)
    return deadline, merged, names


def main() -> None:
    deadline, merged, names = _split(sys.argv[1:])
    directory = os.path.dirname(os.path.abspath(__file__))
    answer: list[dict] = []
    outputs: dict = {}

    def work() -> None:
        try:
            answer.append(run(sys.stdin.read(), names, directory, merged, outputs))
        except BaseException:
            answer.append({})

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(deadline)
    out = answer[0] if answer else combine([out for _, out in sorted(list(outputs.items()))])
    sys.stdout.write(json.dumps(out) + "\n")
    sys.stdout.flush()
    if worker.is_alive():
        os._exit(0)  # past the deadline: a body or the stdin read is stuck, and nothing waits on it
    sys.exit(0)


if __name__ == "__main__":
    main()
