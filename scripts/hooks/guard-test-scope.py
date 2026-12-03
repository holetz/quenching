"""PreToolUse(Bash|PowerShell) warn for this repository's narrowest test range (`AGENTS.md`).

Warns, never blocks, on:

* `scripts/verify_repo.sh` run without a `QUENCHING_TEST_SCOPE` assignment in the command;
* `pytest` (or `-m pytest`) with no target: no path, `-k` or last-failed selection.

A repository body, declared in `shared.dispatch.bodies` and never shipped. The command is read by
the tokenizer of the shipped `guard-shell` body, so quoted text and heredocs stay silent. Fails
open: a command that does not tokenize or any crash prints `{}`.
"""
import importlib.util
import json
import os
import re
import sys

SHELL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "quenching",
                     "assets", "hooks", "guard-shell.py")
FAST = re.compile(r"verify_repo|pytest")
PYTHON = re.compile(r"(python[0-9.]*|py)(\.exe)?")
VALUE_OPTIONS = ("-m", "-p", "-n", "-c", "-o", "-W", "-r", "--rootdir", "--maxfail", "--tb",
                 "--durations", "--dist", "--junitxml", "--cov-report", "--deselect", "--ignore")
NARROWED = ("-k", "--lf", "--last-failed", "--co", "--collect-only", "--version", "--help", "-h")
VERIFY = ("`verify_repo.sh` without `QUENCHING_TEST_SCOPE` runs the full gate: use "
          "`QUENCHING_TEST_SCOPE=affected bash scripts/verify_repo.sh` (`AGENTS.md` §Operating).")
PYTEST = ("`pytest` without a target runs the whole suite: use "
          "`python3 -m scripts.toolchain.test --affected` or name the test file.")


def _shell():
    spec = importlib.util.spec_from_file_location("quenching_guard_shell", SHELL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def runs_full_gate(words: list[str]) -> bool:
    if os.path.basename(words[0]) in ("bash", "sh"):
        if "-n" in words:
            return False
        words = [word for word in words[1:] if not word.startswith("-")]
    return bool(words) and os.path.basename(words[0]) == "verify_repo.sh"


def runs_whole_suite(words: list[str]) -> bool:
    if words[:2] == ["uv", "run"]:
        words = words[2:]
    if words and PYTHON.fullmatch(os.path.basename(words[0])):
        if "-m" not in words:
            return False
        words = words[words.index("-m") + 1:]
    if not words or os.path.basename(words[0]) != "pytest":
        return False
    skip = False
    for arg in words[1:]:
        if skip:
            skip = False
        elif arg.startswith(NARROWED):
            return False
        elif arg.startswith("-"):
            skip = arg in VALUE_OPTIONS
        else:
            return False
    return True


def judge(command: str, shell) -> list[str]:
    found, exported = [], False
    for words in shell.segments(shell.tokens_of(command)):
        words = shell.without_redirects(words)
        program = shell.command_words(words)
        scoped = any(word.startswith("QUENCHING_TEST_SCOPE=")
                     for word in words[:len(words) - len(program)])
        if program[:1] == ["export"]:
            exported = exported or any(w.startswith("QUENCHING_TEST_SCOPE=") for w in program)
        elif program:
            if runs_full_gate(program) and not (scoped or exported):
                found.append(VERIFY)
            if runs_whole_suite(program):
                found.append(PYTEST)
    return list(dict.fromkeys(found))


def decide(raw: str) -> dict:
    if not FAST.search(raw):
        return {}
    try:
        shell = _shell()
        command, _ = shell.event_of(raw)
        warns = judge(command, shell) if command else []
    except (OSError, ValueError, AttributeError):
        return {}
    if not warns:
        return {}
    return {"systemMessage": "; ".join(warns),
            "hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "additionalContext": " ".join(warns)}}


def main() -> None:
    try:
        out = decide(sys.stdin.read())
    except Exception:
        out = {}
    print(json.dumps(out))


if __name__ == "__main__":
    main()
