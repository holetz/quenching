"""The one process the quenching hooks of a `.claude/settings.json` handler run in.

The deploy wires one handler per `(event, matcher)` pair where it can, and passes the body names
as arguments:
`<python> -I -c "<import this file>" --deadline=25 --merged=PreToolUse deny-claude-coauthor guard-shell`.
This file reads stdin once, hands it to each body's `decide(raw) -> dict`, and prints one combined
answer, so a handler pays one interpreter start however many bodies it runs.

A body is loaded only where a cheap reading of the event says it may have something to say:
`guard-shell` when the command matches its own `FAST`, and a repository body of a shared handler
(`--merged=<event>`) unless the command is read as matching none of the `if` rules it declared
(`rules.json`, `dispatch`). Any doubt loads the body. In a shared handler each body runs in a thread
of its own, so a slow one holds no other back.

quenching's own bodies run first. When one of them denies, the answer is written and no repository
body is read or loaded: a repository body is meant to have no way to cancel that denial. stdout is the
dispatcher's: before any body loads, fd 1 and `sys.stdout` point at stderr, and the one answer goes
to a copy of the original.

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
PRECHECKS = {"guard-shell": r"git|gh|\A(?=([\s\S]*?az))\1[\s\S]*repos|nohup|sleep|&|\.env"}
SHELL_TOOLS = ("Bash", "PowerShell")
KEYWORDS = ("if", "then", "else", "elif", "fi", "for", "while", "until", "do", "done", "case", "esac",
            "select", "function", "coproc")
# `_plain`'s patterns are read on whatever a command holds, so none may backtrack over a long run:
# a quoted string with nothing to expand but plain variables, a `#` that opens a comment, a
# redirection to a variable or to nothing, and a `>&2`.
QUOTED = re.compile("""'[^']*'|"(?:[^"$`\\\\]|\\$(?=\\w))*\"""")
COMMENT = re.compile(r"(?<![^\s;&|])#")
LOOSE_REDIRECT = re.compile(r"[<>](?![<>])(?:&|(?!&))\s*(?:[$;&|<>\n]|\Z)")
DUPLICATE = re.compile(r"(?<!\d)\d+>&\d*|>&\d*|&>")
# A longer command is not read for `if` rules: every body of them is loaded.
READ_LIMIT = 4000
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


def _text(value) -> str:
    """A body's value as text: what is not a string is dropped, so no other answer is lost to it."""
    return value if isinstance(value, str) else ""


def _part(out: dict) -> tuple:
    """`(message, block reason, event, decision, decision reason, context)` of one answer."""
    blocked = out.get("decision") == "block"  # Stop, SubagentStop and PostToolUse
    inner = out.get("hookSpecificOutput")
    inner = inner if isinstance(inner, dict) else {}
    decision = inner.get("permissionDecision")
    return (_text(out.get("systemMessage")), _text(out.get("reason")) if blocked else None,
            _text(inner.get("hookEventName")), decision if decision in ("deny", "ask") else None,
            _text(inner.get("permissionDecisionReason")), _text(inner.get("additionalContext")))


def combine(outputs: list[dict]) -> dict:
    messages, contexts, denies, asks, blocks, specific = [], [], [], [], [], {}
    for out in outputs:
        if not isinstance(out, dict) or not out:
            continue
        try:
            message, block, event, decision, reason, context = _part(out)
        except Exception:  # an answer that cannot be read is dropped alone
            continue
        if message:
            messages.append(message)
        if block is not None:
            blocks.append(block)
        if event:
            specific.setdefault("hookEventName", event)
        if decision == "deny":
            denies.append(reason)
        elif decision == "ask":
            asks.append(reason)
        if context:
            contexts.append(context)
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
        result["hookSpecificOutput"] = specific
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


def _plain(command: str) -> bool:
    """Whether the command has a shape Claude Code is expected to split: programs written plainly,
    their words, quoted strings and `$(...)` of plain words, joined by operators. Anything else (a
    keyword, braces, a subshell, a trailing operator or redirection, a program that is a variable)
    is not."""
    if "$[" in command or '$"' in command or re.search(r"""\$\([^()$'"]*['"]""", command):
        return False
    for line in command.split("\n"):
        comment = COMMENT.search(line)
        if comment and re.search(r"""["']""", line[comment.end():]):
            return False  # a comment's quote would pair with a later one
    text = re.sub(r"\\\r?\n", " ", command)
    text = QUOTED.sub(lambda m: "$q" if "$" in m.group() else "q", text)
    text = re.sub(r"\$\([\w ./=:+,%-]*\)", "$q", text)
    if LOOSE_REDIRECT.search(text):
        return False
    text = DUPLICATE.sub(">", text)
    if re.search(r"""[{}()`\\"']""", text):
        return False
    for segment in re.split(r"&&|\|\||\|&|[;|&\n]", text.strip().rstrip(";")):
        words, first = segment.split(), 0
        while first < len(words) and re.match(r"\w+=", words[first]):
            first += 1
        if first == len(words) or words[first] in KEYWORDS \
                or not re.fullmatch(r"[\w./~:+-]+|#.*", words[first]):
            return False
    return True


def surely_unmatched(rule: str, tool: str, command: str) -> bool:
    """Whether Claude Code is expected to start no handler for `rule` on this call. It also starts
    the handler on a command it cannot split, so only a `_plain` command of `READ_LIMIT` characters
    at most is ruled out, and then when a literal word of the pattern is nowhere in it. False
    whenever in doubt."""
    found = re.fullmatch(r"(\w+)(?:\((.*)\))?", rule, re.S)
    if len(command) > READ_LIMIT:
        return False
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
    # A rule that names more than the program also runs on any substitution or variable.
    if any(mark in command for mark in ("<<", "<(", ">(", "$'")) or not _plain(command):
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

    def one(place: int, name: str) -> None:
        try:
            decide = _decide(directory, name)
            if decide is not None:
                outputs[place] = decide(raw)
        except KeyboardInterrupt:
            raise
        except BaseException:  # a body's `sys.exit` skips that body, never the others
            return

    def all_of(pairs: list) -> None:
        try:
            kept = set(selected(raw, [name for _, name in pairs], directory, merged))
            pairs = [pair for pair in pairs if pair[1] in kept]
        except Exception:  # a selection that fails loads every body
            pass
        if merged and len(pairs) > 1:
            workers = [threading.Thread(target=one, args=pair, daemon=True) for pair in pairs]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join()
        else:
            for pair in pairs:
                one(*pair)

    def answer() -> dict:
        return combine([outputs[place] for place in sorted(outputs)])

    # A repository body is a path. It shares this process, so nothing about it (its rules are not
    # even read) happens before quenching's own bodies answered, and nothing at all after a denial.
    pairs = list(enumerate(names))
    theirs = [pair for pair in pairs if pair[1].endswith(".py")]
    all_of([pair for pair in pairs if pair not in theirs])
    if theirs and answer().get("hookSpecificOutput", {}).get("permissionDecision") != "deny":
        all_of(theirs)
    return answer()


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


def _take_stdout() -> int:
    """A private copy of fd 1 for the answer; fd 1 and `sys.stdout` then go to stderr, so nothing a
    body or its child process writes or closes reaches the answer."""
    sys.stdout.flush()
    keep = os.dup(1)
    try:
        os.dup2(2, 1)
    except OSError:
        os.dup2(os.open(os.devnull, os.O_WRONLY), 1)
    sys.stdout = sys.stderr or open(os.devnull, "w")
    return keep


def _from_origin(entry: str) -> bool:
    """`common/tools.py` `_from_origin`: the entry begins with the loader's token `ORIGIN`."""
    after = entry[len("$ORIGIN"):][:1]
    return entry.startswith("${ORIGIN}") or (
        entry.startswith("$ORIGIN") and not (after == "_" or (after.isascii() and after.isalnum())))


def _has_loose_entry() -> bool:
    """`cq`'s own test of the three variables (`bin/cq`), held equal by `test_loose_entries.py`."""
    for name in ("PATH", "PYTHONPATH", "LD_LIBRARY_PATH"):
        value = os.environ.get(name)
        if value is None or not (value or name == "PATH"):
            continue
        if name == "LD_LIBRARY_PATH":       # the loader's: Linux alone, `;` too, and its own tokens
            if not sys.platform.startswith("linux"):
                continue
            if not all(os.path.isabs(entry) or _from_origin(entry)
                       for entry in value.replace(";", os.pathsep).split(os.pathsep)):
                return True
        elif not all(map(os.path.isabs, value.split(os.pathsep))):
            return True
    return False


def _anchor_loose_entries() -> None:
    """`common/tools.py` `anchor_loose_entries`, here too because a deploy with no `cq` package carries no
    such file; `test_loose_entries.py` holds the two equal. Each empty or relative entry becomes one of
    the folder this process started in, within the size one variable may take, and `QUENCHING_ANCHORED`
    keeps the values as given, for a `cq` that a hook starts."""
    most = 32767 if os.name == "nt" else 128 * 1024 - 4096

    def fits(name, value):
        return value is None or len(os.fsencode(f"{name}={value}")) < most

    def joined(entries):
        once = {}
        for entry in entries:
            parts = os.path.normcase(entry).split(os.sep)
            once.setdefault(tuple(part for part in parts if part not in ("", ".")), entry)
        return os.pathsep.join(once.values()) if once else None

    def given(pair, value):
        if pair is None:
            return value
        before, written = pair
        if value == written:
            return before
        if written and value and value.endswith(os.pathsep + written):
            return value[:-len(written)] + before
        return value

    def put(name, value):
        if value is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = value

    try:
        here = os.getcwd()
    except OSError:
        here = ""
    try:
        read = json.loads(os.environ.get("QUENCHING_ANCHORED") or "{}").items()
        record = {name: (before, written) for name, (before, written) in read
                  if isinstance(before, str) and (written is None or isinstance(written, str))}
    except (ValueError, TypeError, AttributeError):
        record = {}
    changed = False
    linux = sys.platform.startswith("linux")
    for name in ("PATH", "PYTHONPATH", "LD_LIBRARY_PATH")[:3 if linux else 2]:
        value = os.environ.get(name)
        if value is None or not (value or name == "PATH"):
            continue
        loader = name == "LD_LIBRARY_PATH"
        entries = (value.replace(";", os.pathsep) if loader else value).split(os.pathsep)
        stays = [os.path.isabs(entry) or (loader and _from_origin(entry))
                 or (os.name == "nt" and '"' in entry) for entry in entries]
        if all(stays):
            continue
        unusable = (os.pathsep, ";", "$") if loader else (os.pathsep,)
        folder = "" if any(mark in here for mark in unusable) else here
        made = []
        for entry, stay in zip(entries, stays):
            if stay:
                made.append(entry)
            elif folder and (entry or os.name != "nt" or name != "PATH"):
                made.append(os.path.join(folder, entry) if entry else folder)
        before = record.get(name)
        added = set()
        if before and before[1] is not None:
            added = set(before[1].split(os.pathsep)) - set(before[0].split(os.pathsep))
        written_in_full = joined([entry for entry, stay in zip(entries, stays) if stay and entry not in added])
        written = joined(made)
        if not fits(name, written):
            written = written_in_full
        kept = {**record, name: (given(before, value), written)}
        if fits("QUENCHING_ANCHORED", json.dumps(kept)):
            record = kept
        else:
            record.pop(name, None)
            written = written_in_full
        put(name, written)
        changed = True
    if changed:
        put("QUENCHING_ANCHORED", json.dumps(record) if record else None)


def _settle_search() -> None:
    """Before any body starts a program: an empty or relative entry of PATH, PYTHONPATH or
    LD_LIBRARY_PATH means the folder this process started in, not the one a body starts a program in,
    and on Windows no program of the current folder starts by a bare name, as `common/tools.py` says."""
    if _has_loose_entry():
        try:
            _anchor_loose_entries()
        except Exception:  # fails open, as the rest of the dispatcher
            pass
    if os.name != "nt":
        return
    os.environ.setdefault("NoDefaultCurrentDirectoryInExePath", "quenching")
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "bin", "quenching",
                        "common", "tools.py")
    try:
        spec = importlib.util.spec_from_file_location("quenching_tools", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.skip_current_folder()
    except Exception:  # fails open: the variable above is set
        return


def main() -> None:
    answered = _take_stdout()
    _settle_search()
    deadline, merged, names = _split(sys.argv[1:])
    directory = os.path.dirname(os.path.abspath(__file__))
    answer: list[dict] = []
    outputs: dict = {}

    def work() -> None:
        try:
            answer.append(run(sys.stdin.read(), names, directory, merged, outputs))
        except BaseException:
            return  # what the bodies answered so far is still printed

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(deadline)
    out = answer[0] if answer else combine([out for _, out in sorted(list(outputs.items()))])
    data = (json.dumps(out) + "\n").encode()
    while data:
        data = data[os.write(answered, data):]
    if worker.is_alive():
        os._exit(0)  # past the deadline: a body or the stdin read is stuck, and nothing waits on it
    sys.exit(0)


if __name__ == "__main__":
    main()
