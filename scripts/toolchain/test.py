"""Run the tests a change reaches, or the whole suite when the selector cannot be sure.

This is the task lane's entry point: `/quenching-specs execute` runs a task's `verify:` many times
per spec, in several worktrees at once, and a whole suite each time is the load this spec exists to
remove. Three tiers, one script:

* a task names the test file or directory it touched, which keeps its heavy layer;
* the spec's close runs the whole gate with the suite in affected scope (``verify_repo.sh``);
* CI and ``/release`` run everything, and the heavy layer runs there.

``--affected`` is the branch's selection without the heavy layer, for a turn that edited many files.

``--affected`` and explicit paths also check the paths the changed files cite, before any test: the
gate's citation check would otherwise refuse a made-up path only at the close. An untracked file git
does not ignore is refused too in a linked worktree, where it is the build's own new file, and
anywhere when it is named as a target; any other one is only warned about, as a draft of the primary
checkout the gate does not read.

``--affected`` falls back to the whole suite whenever :mod:`scripts.toolchain.affected` cannot
answer, and says which reason it hit. The heavy (`integration`) layer is filtered unless
``--with-integration`` or an explicit path is given; the number deferred is printed, never silently
dropped. Explicit paths win over the diff — a caller who named a test meant it.

Usage::

    python -m scripts.toolchain.test --affected
    python -m scripts.toolchain.test --affected -- -q -k audit
    python -m scripts.toolchain.test quenching/tests/test_git.py -- -q

Arguments after `--` go to pytest untouched; without it, an option the runner does not know is an
error rather than a target it guesses.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys

from scripts.toolchain import affected, gate_lock

TESTS = "quenching/tests"
CITATION_CHECK = "quenching/assets/checks/citation-check.sh"
FALLBACK_BASE = "origin/main"
BASE_ENV = "QUENCHING_TEST_BASE"
WORKERS_ENV = "QUENCHING_TEST_WORKERS"
CITATION_EXAMPLES = 3
HAS_XDIST = importlib.util.find_spec("xdist") is not None
LOCK = "uv.lock"
SYNC = "uv sync --frozen"


def default_base(root: pathlib.Path) -> str:
    """`origin/<base>` as `cq git base` resolves it — the integration branch under the
    integration flow, the primary otherwise; `FALLBACK_BASE` when the resolver cannot answer."""
    bin_dir = str(root / "quenching" / "assets" / "bin")
    if bin_dir not in sys.path:
        sys.path.insert(0, bin_dir)
    try:
        from quenching.git.base import branch_flow
        return f"origin/{branch_flow(str(root))['base']}"
    except Exception:  # a refusal or an unreadable checkout keeps the historical default
        return FALLBACK_BASE


def _asks_for_workers(extra: list[str]) -> bool:
    """Whether the caller already chose xdist's worker count."""
    return any(arg == "--numprocesses" or arg.startswith("--numprocesses=")
               or arg == "-n" or (arg.startswith("-n") and arg[2:].isdigit())
               for arg in extra)


VENV_PYTHONS = (".venv/bin/python", ".venv/Scripts/python.exe")


def primary_checkout(root: pathlib.Path) -> pathlib.Path | None:
    """The repository's primary checkout, the first worktree git lists; None when git cannot say."""
    try:
        proc = subprocess.run(["git", "worktree", "list", "--porcelain"], cwd=root,
                              capture_output=True, text=True)
    except OSError:
        return None
    if proc.returncode:
        return None
    for line in proc.stdout.splitlines():
        if line.startswith("worktree "):
            return pathlib.Path(line[len("worktree "):])
    return None


def same_lock(root: pathlib.Path, other: pathlib.Path) -> bool:
    """Whether both checkouts hold a byte-identical `uv.lock`; a missing one is a difference."""
    try:
        return (root / LOCK).read_bytes() == (other / LOCK).read_bytes()
    except OSError:
        return False


def venv_with_xdist(checkout: pathlib.Path) -> str | None:
    """The python of this checkout's `.venv`, when it answers `import pytest, xdist`."""
    for rel in VENV_PYTHONS:
        candidate = checkout / rel
        if not candidate.is_file():
            continue
        probe = subprocess.run([str(candidate), "-c", "import pytest, xdist"], capture_output=True)
        if probe.returncode == 0:
            return str(candidate)
    return None


def interpreter(root: pathlib.Path) -> tuple[str, bool, str | None]:
    """The python that runs pytest, whether it has xdist, and the `[test]` note to print.

    The current one when it has xdist; else the worktree's `.venv`; else the primary checkout's,
    only under the same `uv.lock`; else the current one, serial, naming the command that makes a
    `.venv`."""
    if HAS_XDIST:
        return sys.executable, True, None
    python = venv_with_xdist(root)
    if not python:
        primary = primary_checkout(root)
        if primary and same_lock(root, primary):
            python = venv_with_xdist(primary)
    if python:
        return python, True, f"interpreter: {python} ({sys.executable} has no xdist)"
    return sys.executable, False, f"serial: {sys.executable} has no xdist; run `{SYNC}`"


def build(targets: list[str], with_integration: bool, extra: list[str],
          python: str | None = None, xdist: bool | None = None) -> list[str]:
    """The pytest argv for one run; `targets` is already the scoped set or the whole suite."""
    argv = [python or sys.executable, "-m", "pytest", "-p", "scripts.toolchain.layers",
            "-p", "scripts.toolchain.slots"]
    workers = os.environ.get(WORKERS_ENV, "auto")
    has_xdist = HAS_XDIST if xdist is None else xdist
    if has_xdist and workers not in ("", "0") and not _asks_for_workers(extra):
        argv += ["-n", workers]
    if not with_integration:
        argv += ["-m", "not integration"]
    return [*argv, *targets, *extra]


def count_integration(root: pathlib.Path, targets: list[str], python: str | None = None) -> int:
    """How many collected tests the run is deferring to the close."""
    proc = subprocess.run(
        [python or sys.executable, "-m", "pytest", "-p", "scripts.toolchain.layers", "-q", "--collect-only",
         "-m", "integration", *targets],
        cwd=root, capture_output=True, text=True)
    return sum(1 for line in proc.stdout.splitlines() if "::" in line)


def plan(root: pathlib.Path, base: str | None, use_affected: bool,
         explicit: list[str] | None = None) -> tuple[list[str], str | None]:
    """The targets for this run, and the reason when it had to become the whole suite."""
    if explicit:
        return list(explicit), None
    if not use_affected:
        return [TESTS], None
    selection = affected.select(root, base)
    if selection.complete:
        return [TESTS], selection.reasons[0]
    if not selection.tests:
        return [TESTS], "the selector found no test to run"
    return list(selection.tests), None


def bash() -> str:
    """On Windows a bare `bash` may be WSL's launcher: Git Bash, beside `git`, is taken instead."""
    git = shutil.which("git") if os.name == "nt" else None
    if git:
        here = pathlib.Path(git).resolve().parent
        for home in (here.parent, here.parent.parent):
            candidate = home / "bin" / "bash.exe"
            if candidate.is_file():
                return str(candidate)
    return "bash"


def check_citations(root: pathlib.Path, base: str | None, targets: list[str]) -> int:
    """The citation check over the diff's files; over the whole tree when the diff is unreadable.

    A committed or indexed file refuses the run, and so does an untracked one that will be committed:
    any in a linked worktree, elsewhere a named target. The rest is warned about, so a person's
    draft in the primary checkout stops nobody's tests."""
    untracked = untracked_paths(root)
    try:
        changed = affected.changed_paths(root, base)
    except ValueError:
        changed = sorted(untracked)
        tracked = citation_check(root, ["--half", "2"])
    else:
        tracked = citation_check(root, ["--paths-stdin"], [
            path for path in changed if path not in untracked and (root / path).is_file()])
    refused = refuse_citations(tracked)
    if refused:
        return refused
    # An untracked nested repository is listed as a directory: only regular files hold text.
    new = [path for path in changed if path in untracked and (root / path).is_file()]
    named = {(root / target.split("::")[0]).resolve() for target in targets}
    every = bool(new) and linked_worktree(root)
    judged = [path for path in new if every or (root / path).resolve() in named]
    if judged:
        proc = citation_check(root, ["--paths-stdin"], judged)
        refused = refuse_citations(proc)
        if refused:
            explain_untracked(proc, judged)
            return refused
    drafts = [path for path in new if path not in judged]
    if drafts:
        warn_citations(citation_check(root, ["--paths-stdin"], drafts))
    return 0


def linked_worktree(root: pathlib.Path) -> bool:
    """Whether `root` is in a linked worktree; yes when git cannot answer, so the file is judged."""
    proc = subprocess.run(["git", "rev-parse", "--git-dir", "--git-common-dir"],
                          cwd=root, capture_output=True, text=True)
    dirs = {(root / line).resolve() for line in proc.stdout.splitlines()}
    return bool(proc.returncode) or len(dirs) != 1


def explain_untracked(proc: subprocess.CompletedProcess[bytes], judged: list[str]) -> None:
    """Which untracked files refused the run, and how a draft leaves the check."""
    output = proc.stdout.decode("utf-8", "replace")
    for path in judged:
        if f" {path}: " in output:
            print(f"[test] untracked, judged: {path}", file=sys.stderr)
    print("[test] an untracked file that will be committed is judged; a draft leaves the check by "
          "moving it out of the checkout or listing it in the file that "
          "`git rev-parse --git-path info/exclude` names", file=sys.stderr)


def untracked_paths(root: pathlib.Path) -> set[str]:
    """The files outside the index; none when git cannot list them, so every file can refuse."""
    proc = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "-z"],
                          cwd=root, capture_output=True)
    if proc.returncode:
        return set()
    return set(proc.stdout.decode("utf-8", "surrogateescape").split("\0"))


def citation_check(root: pathlib.Path, argv: list[str],
                   paths: list[str] | None = None) -> subprocess.CompletedProcess[bytes]:
    stdin = "".join(path + "\0" for path in paths or [])
    return subprocess.run([bash(), str(root / CITATION_CHECK), *argv], cwd=root,
                          input=stdin.encode("utf-8", "surrogateescape"), capture_output=True)


def refuse_citations(proc: subprocess.CompletedProcess[bytes]) -> int:
    if proc.returncode:
        sys.stderr.write((proc.stdout + proc.stderr).decode("utf-8", "replace"))
        print(f"[test] citations: exit {proc.returncode}, no test ran", file=sys.stderr)
    return proc.returncode


def warn_citations(proc: subprocess.CompletedProcess[bytes]) -> None:
    """A count and a few examples: a stray folder can bring dozens of findings."""
    if not proc.returncode:
        return
    output = proc.stdout.decode("utf-8", "replace")
    total = sum(int(count) for count in re.findall(r"^  FAIL   .*?: (\d+) distinct", output, re.M))
    found = f"{total} finding(s)" if total else f"exit {proc.returncode}"
    print(f"[test] citations: {found} in untracked files, tests run; the gate reads them once "
          "committed", file=sys.stderr)
    examples = [line for line in output.splitlines() if line.startswith(" " * 9)]
    for line in examples[:CITATION_EXAMPLES]:
        print(line, file=sys.stderr)


def take_gate_lock(root: pathlib.Path, targets: list[str]) -> str | None:
    """An entry in the gate semaphore for a whole-suite run; a scoped run or a nested one takes none."""
    if targets != [TESTS] or os.environ.get(gate_lock.HELD_ENV):
        return None
    try:
        return gate_lock.acquire(gate_lock.lock_root(root), os.getpid(), "suite")
    except OSError:
        return None  # the count is information, never a reason to refuse the run


def split_forwarded(argv: list[str]) -> tuple[list[str], list[str]]:
    """The runner's own arguments, and the pytest ones after `--`."""
    if "--" not in argv:
        return argv, []
    split = argv.index("--")
    return argv[:split], argv[split + 1:]


def main(argv: list[str] | None = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    head, extra = split_forwarded(raw)
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--affected", action="store_true", help="scope the run to the diff")
    parser.add_argument("--with-integration", action="store_true", help="keep the heavy layer")
    parser.add_argument("--base", default=None,
                        help=f"merge-base reference (default: {BASE_ENV}, else origin/ "
                             f"plus the resolved base, else {FALLBACK_BASE})")
    parser.add_argument("--print-base", action="store_true",
                        help="print the default merge-base reference and exit")
    parser.add_argument("targets", nargs="*", help="explicit test paths; without them the diff decides")
    args = parser.parse_args(head)
    root = affected.import_root()
    if args.print_base:
        print(os.environ.get(BASE_ENV) or default_base(root))
        return 0
    base = args.base or os.environ.get(BASE_ENV) or default_base(root)
    if args.affected or args.targets:
        refused = check_citations(root, base, args.targets)
        if refused:
            return refused
    targets, fallback = plan(root, base, args.affected, args.targets)
    if fallback:
        print(f"[test] whole suite: {fallback}", file=sys.stderr)
    elif args.targets:
        print(f"[test] {len(targets)} target(s) given", file=sys.stderr)
    else:
        print(f"[test] {len(targets)} target(s) from the diff against {base}", file=sys.stderr)
    python, xdist, note = interpreter(root)
    if note:
        print(f"[test] {note}", file=sys.stderr)
    with_integration = args.with_integration or bool(args.targets)
    if not with_integration:
        deferred = count_integration(root, targets, python)
        print(f"[test] integration: {deferred} test(s) deferred to the close", file=sys.stderr)
    argv = build(targets, with_integration, extra, python, xdist)
    print("[test] " + " ".join(argv), file=sys.stderr)
    entry = take_gate_lock(root, targets)
    try:
        env = {**os.environ, gate_lock.HELD_ENV: entry} if entry else None
        code = subprocess.call(argv, cwd=root, env=env)
        if not xdist:
            print(f"[test] {note}", file=sys.stderr)  # a cut output keeps the last line
        return code
    finally:
        if entry:
            gate_lock.release(gate_lock.lock_root(root), entry)


if __name__ == "__main__":
    sys.exit(main())
