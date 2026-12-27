"""PreToolUse(Bash|PowerShell) warn for this repository's narrowest test range (`AGENTS.md`).

Warns, never blocks, on `pytest` (or `-m pytest`) with no target: no path, `-k` or last-failed
selection. A declared scope cannot say that; the wider `verify_repo.sh` runs are warned by the
shipped `test-required` hook, from `proof.cost.scopes`.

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
FAST = re.compile(r"pytest")
PYTHON = re.compile(r"(python[0-9.]*|py)(\.exe)?")
VALUE_OPTIONS = ("-m", "-p", "-n", "-c", "-o", "-W", "-r", "--rootdir", "--maxfail", "--tb",
                 "--durations", "--dist", "--junitxml", "--cov-report", "--deselect", "--ignore")
NARROWED = ("-k", "--lf", "--last-failed", "--co", "--collect-only", "--version", "--help", "-h")
PYTEST = ("`pytest` without a target runs the whole suite: use "
          "`python3 -m scripts.toolchain.test --affected` or name the test file.")


def _shell():
    spec = importlib.util.spec_from_file_location("quenching_guard_shell", SHELL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
    for words in shell.segments(shell.tokens_of(command)):
        program = shell.command_words(shell.without_redirects(words))
        if program and runs_whole_suite(program):
            return [PYTEST]
    return []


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
