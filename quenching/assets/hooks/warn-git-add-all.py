"""PreToolUse(Bash|PowerShell) warn-level git hygiene guard for /quenching-git. Two rules, one
process, because every shell call pays one interpreter start per hook entry:

* staging is the caller's decision, so `git add -A`, `--all` and `.` are flagged;
* the leak and identity gates live in git hooks, so a command that skips them — `--no-verify`,
  `git commit -n`, or `git -c core.hooksPath=...` — is flagged too.

The file keeps the name of its first rule: the deploy's settings merge finds its own entry by it.
Warns (exit 0 + context); never blocks. It is not a security boundary: it reads the command text,
so a hook path set through a variable, an alias or `git config` before the call goes unseen.

Each regex is a fast path; a hit is confirmed on the parsed command, so text that only mentions
a blanket `git add` or a bypass flag (an echo, a quoted message, a heredoc line that is not `git`,
the source a `python3` or `node` here-document holds) stays silent. Lines are split on newlines when each parses alone, else the whole command is one
stream; input that is not JSON or does not tokenize keeps the regex's verdict.

Runs under Claude Code and the GitHub Copilot harness, from bash, PowerShell or cmd — the deploy
launches it through one polyglot `python -c` line. Fails open: any crash prints `{}`.
"""
import bisect
import io
import json
import re
import shlex
import sys

# The fast paths, read as `git` + anything but a separator (`BLANKET`) or a newline (`BYPASS`) + the
# rest. Searched as one regex they scan to the end of the text once per `git` on the raw event, where
# the whole command is one line: quadratic, 45 s on 10,000 lines. `_fast` answers the same in one
# pass, since a match from any `git` of a stretch is also a match from its first one.
BLANKET_REST = re.compile(r" add +(-A|--all|\.)([^A-Za-z0-9_./-]|$)")
BYPASS_REST = re.compile(r"(--no-verify|\s-[A-Za-z]*n|core\.hookspath=)", re.I)
BLANKET_STRETCH = re.compile(r"[^|;&\n]+")
BYPASS_STRETCH = re.compile(r"[^\n]+")
GIT = re.compile("git")
GIT_ANY_CASE = re.compile("git", re.I)
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# A here-document with a quoted delimiter that Python or Node reads: its lines are that program's
# source, which the shell never runs. Read line by line and segment by segment, so no pattern runs
# over more than one of them.
SOURCE_WORD = re.compile(r"(?:^|\()[ \t]*(?:[\w./-]*/)?(?:python[0-9.]*|node)(?=[ \t<])")
QUOTED_HEREDOC = re.compile(r"""<<-?[ \t]*(['"])(\w+)\1""")


def _quote_after(text: str, quote: str) -> str:
    """The quote open after `text`, given the one open before it; "#" inside a comment."""
    at = 0
    while at < len(text):
        char = text[at]
        if char == "\\" and quote != "'":
            at += 1
        elif quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "#" and (at == 0 or text[at - 1] in " \t;&|("):
            return "#"
        at += 1
    return quote


def _source_opening(line: str) -> tuple[int, str] | None:
    """Where in `line` a Python or Node here-document opens, and its delimiter."""
    offset = 0
    for segment in re.split(r"[;&|]", line):
        word = SOURCE_WORD.search(segment)
        found = None
        if word:
            for found in QUOTED_HEREDOC.finditer(segment, word.end()):
                pass
        if found:
            return offset + found.start(), found.group(2)
        offset += len(segment) + 1
    return None


def _without_sources(command: str) -> str:
    """The command less the bodies of those here-documents, only where the shell reads the opening
    as one: outside quotes and comments, with no `$'...'` (whose `\\'` does not close it) and no
    other here-document before it."""
    if "<<" not in command:
        return command
    lines = command.split("\n")
    closers: dict[str, list[int]] = {}
    for number, line in enumerate(lines):
        closers.setdefault(line.lstrip(" \t"), []).append(number)
    kept, quote, clean, at = [], "", True, 0
    while at < len(lines):
        line, end = lines[at], None
        kept.append(line)
        opening = _source_opening(line) if clean else None
        if opening:
            start, delimiter = opening
            before, later = line[:start], closers.get(delimiter, [])
            found = bisect.bisect_right(later, at)
            if found < len(later) and "<<" not in before and "$'" not in before \
                    and not _quote_after(before, quote):
                end = later[found]
        quote = _quote_after(line, quote)
        quote = "" if quote == "#" else quote
        clean = clean and "$'" not in line and line.count("<<") == (end is not None)
        at = at + 1 if end is None else end + 1
    return "\n".join(kept)


# git's global options that take their value as the next word; every other `-x`/`--x` is a flag.
GLOBAL_VALUE_OPTIONS = ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                        "--config-env")
# `git commit` short options that take a value: the rest of a cluster after one is that value.
COMMIT_VALUE_SHORT = "mCcFt"
# `-u[<mode>]` and `-S[<keyid>]` take their value attached only: the rest of the cluster is that value.
COMMIT_ATTACHED_SHORT = "uS"
COMMIT_VALUE_LONG = ("--message", "--file", "--reuse-message", "--reedit-message", "--template")
RULES = {
    "blanket": ("/quenching-git commit never stages with git add -A, --all or `.`",
                "Invariant of /quenching-git commit: do not run git add -A, git add --all or "
                "git add . ; commit only what is already staged."),
    "bypass": ("this command skips the repository's git hooks (--no-verify, commit -n or "
               "-c core.hooksPath=)",
               "The pre-commit and pre-push hooks run the leak and identity gates. Do not skip "
               "them: fix what the hook reports and run the command again without the bypass."),
}


# A line with no quote, backslash or comment reads the same by this pattern as by `shlex`, whose
# lexer costs more to build than such a line does to read.
PLAIN_TOKEN = re.compile(r"[();<>|&]+|[^ \t\r\n();<>|&]+")
NOT_PLAIN = re.compile(r"""['"\\#]""")


def _reader():
    """`text -> its tokens`, over one `shlex` lexer: building one costs more than a short line."""
    lexer = shlex.shlex("", posix=True, punctuation_chars=True)
    lexer.whitespace_split = True

    def tokens(text: str) -> list[str]:
        if not NOT_PLAIN.search(text):
            return [*PLAIN_TOKEN.findall(text), ";"]
        lexer.instream, lexer.state = io.StringIO(text), " "
        return [*lexer, ";"]

    return tokens


def _streams(command: str) -> list[list[str]]:
    tokens = _reader()
    try:
        return [tokens(line) for line in command.splitlines()]
    except ValueError:
        return [_reader()(command)]  # a new lexer: the failed one holds half a token


def _git_words(words: list[str]) -> tuple[list[str], list[str]] | None:
    """The config settings (`-c`, `--config-env`) and the subcommand words of one `git`
    invocation, else None. Any global option before the subcommand is skipped."""
    at = 0  # an index, not a slice per word: thousands of them would be quadratic
    while at < len(words) and ASSIGNMENT.match(words[at]):
        at += 1
    if at == len(words) or words[at] != "git":
        return None
    at, configs = at + 1, []
    while at < len(words) and words[at].startswith("-"):
        option = words[at]
        at += 1
        if option in GLOBAL_VALUE_OPTIONS:
            if option in ("-c", "--config-env") and at < len(words):
                configs.append(words[at])
            at += 1
        elif option.startswith("-c") and not option.startswith("--"):
            configs.append(option[2:])
        elif option.startswith("--config-env="):
            configs.append(option.split("=", 1)[1])
    return configs, words[at:]


def _blanket(words: list[str]) -> bool:
    parsed = _git_words(words)
    if not parsed:
        return False
    rest = parsed[1]
    return bool(rest) and rest[0] == "add" and any(arg in ("-A", "--all", ".") for arg in rest[1:])


def _commit_skips_hooks(args: list[str]) -> bool:
    """`-n` alone or inside a short cluster (`-nm`, `-anm`), never inside an option's value."""
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif arg == "--":
            return False
        elif arg == "--no-verify":
            return True
        elif arg.startswith("--"):
            skip = arg in COMMIT_VALUE_LONG
        elif arg.startswith("-") and len(arg) > 1:
            for index, letter in enumerate(arg[1:], 1):
                if letter == "n":
                    return True
                if letter in COMMIT_ATTACHED_SHORT:
                    break
                if letter in COMMIT_VALUE_SHORT:
                    skip = index == len(arg) - 1
                    break
    return False


def _bypass(words: list[str]) -> bool:
    parsed = _git_words(words)
    if not parsed:
        return False
    configs, rest = parsed
    if any(value.lower().startswith("core.hookspath=") for value in configs):
        return True
    if "--no-verify" in rest[1:]:
        return True
    return bool(rest) and rest[0] == "commit" and _commit_skips_hooks(rest[1:])


def _fast(raw: str, stretch: re.Pattern, rest: re.Pattern, git: re.Pattern) -> bool:
    """Whether some stretch of `raw` holds `git` followed by `rest`, which may run one character
    past the stretch (the separator that ends it) and reads `$` only at the end of `raw`."""
    match = None
    for found in stretch.finditer(raw):
        first = git.search(raw, found.start(), found.end())
        if first is None:
            continue
        if match is None or match.start() < first.end():  # else it is still the next one
            match = rest.search(raw, first.end())
            if match is None:
                return False
        if match.start() <= found.end():
            return True
    return False


def _hits(raw: str) -> set[str]:
    fast = {name for name, stretch, rest, git in (
        ("blanket", BLANKET_STRETCH, BLANKET_REST, GIT),
        ("bypass", BYPASS_STRETCH, BYPASS_REST, GIT_ANY_CASE)) if _fast(raw, stretch, rest, git)}
    if not fast:
        return set()
    try:
        command = json.loads(raw)["tool_input"]["command"]
        streams = _streams(_without_sources(command))
    except (ValueError, KeyError, TypeError):
        return fast
    confirmed: set[str] = set()
    checks = {"blanket": _blanket, "bypass": _bypass}
    for tokens in streams:
        words: list[str] = []
        for token in tokens:
            if set(token) <= set(";&|()"):
                confirmed |= {name for name in fast if checks[name](words)}
                words = []
            else:
                words.append(token)
    return confirmed


def stages_everything(raw: str) -> bool:
    return "blanket" in _hits(raw)


def decide(raw: str) -> dict:
    found = _hits(raw)
    hits = [RULES[name] for name in ("blanket", "bypass") if name in found]
    if not hits:
        return {}
    return {
        "systemMessage": "; ".join(message for message, _ in hits),
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "additionalContext": " ".join(context for _, context in hits),
        },
    }


def main() -> None:
    try:
        out = decide(sys.stdin.read())
    except Exception:
        out = {}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
