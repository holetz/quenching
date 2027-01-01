"""The shared conformance corpus: every case of `fixtures/hooks/cases.json` (an input event and the
`rules.json` it runs under, the files it finds already written, then the expected decision) runs through the Python hook body. The
TypeScript engine runs the same file, so the two cannot diverge. A case with a `history` gets a real repository in
the Python run (`write_history`), so the hook decides by the command and not because git cannot answer; the
TypeScript engine runs no git and ignores the key. A case with a `worktree` runs both engines in a linked
worktree made by `git worktree add` (`linked_worktree`): `$ROOT` is it, `$PRIMARY` its primary checkout.
A case with a `layout` shapes the plain checkout (`plain_layout`); `links` makes symlinks under `$ROOT`
after its `files`, and `env` sets variables, `$ROOT` replaced, in both runs. `fill` maps a token of the event to
`[unit, times]`: the long run of text both runs put in its place."""

import importlib.util
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from _hook_rules import install, rules
import _paths  # noqa: F401  (temp root and git isolation)

TESTS = pathlib.Path(__file__).resolve().parent
HOOKS = TESTS.parent / "assets" / "hooks"
CORPUS = TESTS / "fixtures" / "hooks" / "cases.json"
DECISIONS = ("allow", "warn", "ask", "deny")
# A session where a person can answer: the only one in which the guard asks instead of denying.
ANSWERED = {"CLAUDE_CODE_ENTRYPOINT": "cli"}
OPT_OUTS = {name: "" for name in (*rules.CONSTANTS["optOuts"], rules.CONSTANTS["releaseExempt"])}


def load(name: str):
    spec = importlib.util.spec_from_file_location("corpus_" + name.replace("-", "_"),
                                                  HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def of_output(out: dict) -> tuple[str, str]:
    """The decision of a PreToolUse body's answer and the text it carries."""
    inner = out.get("hookSpecificOutput") or {}
    if inner.get("permissionDecision") == "deny":
        return "deny", inner.get("permissionDecisionReason", "")
    if inner.get("permissionDecision") == "ask":
        return "ask", inner.get("permissionDecisionReason", "")
    if out.get("systemMessage"):
        return "warn", out["systemMessage"]
    if inner.get("additionalContext"):
        return "warn", inner["additionalContext"]
    return "allow", ""


def of_refusals(found: list[str]) -> tuple[str, str]:
    return ("deny", " ".join(found)) if found else ("allow", "")


def linked_worktree(tmp: pathlib.Path, branch: str, shape: dict) -> tuple[pathlib.Path, pathlib.Path]:
    """`(primary, worktree)`. `shape`: `pointer` (`relative` or `crlf`, else as git writes it), `dir` (the
    worktree's name), `marker` (the `quenching-primary` file), `originHead` (where `origin/HEAD` points),
    `primaryLink` (the primary is reached through a symlink), `links` (symlinks in the worktree, by name),
    `primaryDirs` and `primaryLinks` (the same inside the primary)."""
    primary, linked = tmp / "primary", tmp / shape.get("dir", "linked")
    if shape.get("primaryLink"):
        (tmp / "primary-real").mkdir()
        primary.symlink_to(tmp / "primary-real", target_is_directory=True)
    else:
        primary.mkdir()

    def git(where, *args):
        return subprocess.run(["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@example.com",
                               *args], check=True, capture_output=True, text=True).stdout.strip()

    git(primary, "init", "-q", "-b", "primary-checkout")
    git(primary, "commit", "-q", "--allow-empty", "-m", "init")
    git(primary, "worktree", "add", "-q", "-b", branch, str(linked))
    gitdir = pathlib.Path(git(linked, "rev-parse", "--absolute-git-dir"))
    if shape.get("pointer") == "relative":
        (linked / ".git").write_bytes(f"gitdir: {os.path.relpath(gitdir, linked)}\n".encode())
    elif shape.get("pointer") == "crlf":
        (linked / ".git").write_bytes(f"gitdir: {gitdir}\r\n".encode())
    if shape.get("marker"):
        (gitdir / "quenching-primary").write_text(f"{primary}\n", encoding="utf-8")
    for name in shape.get("primaryDirs", []):
        (primary / name).mkdir(parents=True, exist_ok=True)
    for name, target in shape.get("primaryLinks", {}).items():
        (primary / name).symlink_to(target)
    for name, target in shape.get("links", {}).items():
        (linked / name).symlink_to(target.replace("$PRIMARY", str(primary)).replace("$ROOT", str(linked)))
    if "originHead" in shape:
        git(primary, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{shape['originHead']}")
    return primary, linked


def plain_layout(tmp: pathlib.Path, branch: str, shape: dict) -> pathlib.Path:
    """A checkout `primary`. `shape`: `gitStore` (`.git` is a symlink to a directory of another name),
    `gitPointer` (`.git` is a file naming a git directory with no `commondir`, as `--separate-git-dir`
    leaves it), `submodule` (the same, in the `modules/` of the git directory above), `bare`
    (no `.git`), `alias` (the checkout is reached, and `$ROOT` is, through a symlink of that name) and
    `registered` (the worktrees `.git/worktrees/` lists, by path from the checkout; no folder is made)."""
    root = tmp / "primary"
    root.mkdir()
    head = f"ref: refs/heads/{branch}\n"
    if shape.get("bare"):
        (root / "HEAD").write_text(head)
    elif shape.get("submodule"):
        store = tmp / ".git" / "modules" / "sub"
        store.mkdir(parents=True)
        for git_dir in (tmp / ".git", store):
            (git_dir / "HEAD").write_text(head)
        (root / ".git").write_text("gitdir: ../.git/modules/sub\n")
    elif shape.get("gitStore") or shape.get("gitPointer"):
        (tmp / "store").mkdir()
        (tmp / "store" / "HEAD").write_text(head)
        if shape.get("gitStore"):
            (root / ".git").symlink_to(tmp / "store", target_is_directory=True)
        else:
            (root / ".git").write_text("gitdir: ../store\n")
    else:
        (root / ".git").mkdir()
        (root / ".git" / "HEAD").write_text(head)
    for name in shape.get("registered", []):
        entry = root / ".git" / "worktrees" / pathlib.PurePath(name).name
        entry.mkdir(parents=True)
        (entry / "gitdir").write_text(f"{os.path.normpath(root / name / '.git')}\n", encoding="utf-8")
    if "alias" in shape:
        (tmp / shape["alias"]).symlink_to(root, target_is_directory=True)
        return tmp / shape["alias"]
    return root


def run(case: dict, root: pathlib.Path, primary: pathlib.Path) -> tuple[str, str]:
    raw = json.dumps(case["event"]).replace("$ROOT", root.as_posix()).replace("$PRIMARY", primary.as_posix())
    for token, (unit, times) in case.get("fill", {}).items():
        raw = raw.replace(token, json.dumps(unit * times)[1:-1])
    event, body = json.loads(raw), case["body"]
    if body == "commit-msg":
        return of_refusals(load(body).judge(str(root), event["message"]))
    if body == "protect-branches":
        return of_refusals(load(body).judge(str(root), event["mode"], event.get("lines", "")))
    return of_output(load(body).decide(json.dumps({"permission_mode": "default", **event})))


def write_history(root: pathlib.Path, branch: str, history: str) -> None:
    """`branch` checked out over an `origin/main` and a `develop` one commit ahead of it. `clean`:
    cut from `origin/main`; `promoted`: the same, with `origin/main` already at `develop`;
    `unfetched`: cut from `develop`, whose `origin/develop` is still at `origin/main`."""
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       cwd=root, check=True, capture_output=True)

    git("init", "-q", "-b", "develop")
    git("commit", "-q", "--allow-empty", "-m", "init")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("update-ref", "refs/remotes/origin/develop", "HEAD")
    git("commit", "-q", "--allow-empty", "-m", "work")
    if history != "unfetched":
        git("update-ref", "refs/remotes/origin/develop", "HEAD")
    if history == "promoted":
        git("update-ref", "refs/remotes/origin/main", "HEAD")
    git("switch", "-q", "-c", branch, "develop" if history == "unfetched" else "origin/main")


class Corpus(unittest.TestCase):
    def test_the_corpus_is_well_formed(self):
        document = json.loads(CORPUS.read_text(encoding="utf-8"))
        self.assertEqual(1, document["version"])
        names = [case["name"] for case in document["cases"]]
        self.assertEqual(len(names), len(set(names)))
        for case in document["cases"]:
            with self.subTest(case=case["name"]):
                self.assertIn(case["expect"]["decision"], DECISIONS)
                self.assertTrue((HOOKS / f"{case['body']}.py").is_file())
                self.assertIn(case.get("history", "clean"), ("clean", "promoted", "unfetched"))

    def test_every_case_decides_as_expected(self):
        cases = json.loads(CORPUS.read_text(encoding="utf-8"))["cases"]
        for case in cases:
            with self.subTest(case=case["name"]):
                with tempfile.TemporaryDirectory() as tmp:
                    root = primary = pathlib.Path(tmp).resolve()
                    if "worktree" in case:
                        primary, root = linked_worktree(root, case["branch"], case["worktree"])
                    if "layout" in case:
                        root = primary = plain_layout(root, case["branch"], case["layout"])
                    env = {key: value.replace("$ROOT", str(root))
                           for key, value in case.get("env", {}).items()}
                    if "worktree" in case or "layout" in case:
                        pass
                    elif "history" in case:
                        write_history(root, case["branch"], case["history"])
                    else:
                        (root / ".git").mkdir()
                        (root / ".git" / "HEAD").write_text(f"ref: refs/heads/{case['branch']}\n")
                    install(root, git=case.get("git"), tests=case.get("tests"))
                    for rel, content in case.get("files", {}).items():
                        (root / rel).parent.mkdir(parents=True, exist_ok=True)
                        (root / rel).write_text(content, encoding="utf-8")
                    for name, target in case.get("links", {}).items():
                        (root / name).parent.mkdir(parents=True, exist_ok=True)
                        (root / name).symlink_to(target.replace("$ROOT", str(root)))
                    for rel in case.get("executable", []):
                        (root / rel).chmod(0o755)
                    with mock.patch.dict(os.environ, {**OPT_OUTS, **ANSWERED, **env}):
                        decision, text = run(case, root, primary)
                expected = case["expect"]
                self.assertEqual(expected["decision"], decision, text)
                self.assertIn(expected.get("contains", ""), text)


if __name__ == "__main__":
    unittest.main()
