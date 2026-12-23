"""Every command a message suggests is pasted by someone: what the store or the repository put in it
stays one word (spec 2878). Each producer is walked with hostile text."""
from __future__ import annotations

import ast
import os
import pathlib
import re
import shlex
import subprocess
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401

from quenching.git import backmerge, build_policy, pull, window
from quenching.mcp import cli as mcp_cli
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import doctor, runset

EVIL = "a;touch${IFS}PWNED"


def words(command: str) -> list[str]:
    """The words a shell reads; a `;` outside quotes comes out as a word of its own."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    return list(lexer)


class SuggestedCommands(unittest.TestCase):
    def one_word(self, command: str, *values: str):
        got = words(command)
        self.assertNotIn(";", got, command)
        for value in values:
            self.assertTrue(any(value in w for w in got), (value, command))

    def milestone_remedy(self, ident: str) -> str:
        backend = SimpleNamespace(list_specs=lambda phase: [{"id": 1}],
                                  read_specs=lambda ids: {"1": {"id": 1, "frontmatter":
                                                                {"milestones": [ident]}}})
        cfg = {"milestones": [], "classesOfService": {"expedite": {"wipLimit": 1},
                                                      "fixed-date": {"leadDays": 1}}}
        service = {"classOfService": "standard", "due": None, "dueVia": None, "dueState": None}
        with mock.patch.object(doctor, "open_backend", return_value=(backend, None)), \
                mock.patch.object(doctor, "load_scope"), \
                mock.patch.object(doctor, "unread_milestone", return_value=False), \
                mock.patch.object(doctor, "spec_service", return_value=service):
            found = doctor._service_findings(".", cfg)
        return next(f["remedy"] for f in found if f["code"] == "sp-milestone-unknown")

    def test_doctor_milestone(self):
        for command in re.findall(r"`(cq [^`]*)`", self.milestone_remedy(EVIL)):
            self.one_word(command)
        self.assertIn("--remove=-x", words(self.milestone_remedy("-x").split("`")[1]))

    def test_doctor_okr_and_project(self):
        issue = {"code": "x", "message": "m", "id": EVIL}
        with mock.patch.object(doctor, "issues", return_value=[issue]), \
                mock.patch.object(doctor.projects, "issues", return_value=[issue]):
            found = doctor._okr_findings(".", {"backend": "files"}) \
                + doctor._project_findings(".", {"backend": "files"})
        self.assertEqual(2, len(found))
        for finding in found:
            self.one_word(finding["remedy"].split("`")[1], EVIL)

    def test_push_before_the_pr(self):
        self.one_word(pull._head_missing(EVIL, "up;id")["remedy"], EVIL, "up;id")

    def test_the_az_remedy(self):
        verdict = {"state": "absent", "repositoryId": "r"}
        url = "https://dev.azure.com/o/$(touch%20B)/_git/r"
        warning = build_policy.describe(verdict, url, "$(touch B2)")[1]
        got = shlex.split(warning[warning.index("az repos"):])
        self.assertIn("--branch=$(touch B2)", got)
        self.assertIn("'--branch=$(touch B2)'", warning)

    def test_the_window_close_hint(self):
        held = {"spec": "1;touch W", "members": [], "openedAt": "t", "openedBy": "a"}
        hint = window._close_command(held["spec"])
        self.one_word(hint, "1;touch W")

    def test_back_merge_recipe(self):
        for command in backmerge.recipe("o;id", "r;id", "i;id"):
            if command.startswith(("git ", "cq ")):
                command = command.replace("<title>", "t").replace("<body>", "b")
                got = words(command.replace("git add them, git commit", ""))
                self.assertNotIn(";", got, command)

    def test_store_recovery(self):
        fake = SimpleNamespace(mirror_dir=None, remote="o;id", branch="b;id",
                               _git=lambda *a: (0, b"git version 2.40.0"))
        self.one_word(GitBackend._recovery(fake).split("`")[1], "o;id", "b;id")

    def test_abandoned_dependency_exit(self):
        dep = {"phase": "archive", "frontmatter": {"outcome": "abandoned"}}
        index = SimpleNamespace(infos={EVIL: dep, "2": {"frontmatter": {"dependsOn": [EVIL]}}})
        row = {"spec": "2", "waitingOn": [EVIL]}
        with mock.patch.object(runset, "deps_of", return_value=[EVIL]):
            runset._say_abandoned(index, {}, row)
        self.one_word(row["exit"].split("`")[1], EVIL)


class McpPushRoot(unittest.TestCase):
    """The call a refusal of `pr_create` suggests, asked for through the MCP surface."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1",
                                           "GIT_CONFIG_GLOBAL": os.devnull})
        env.start()
        self.addCleanup(env.stop)
        self.repo, bare = os.path.join(tmp.name, "repo"), os.path.join(tmp.name, "origin.git")
        self.git(tmp.name, "init", "-q", "-b", "main", self.repo)
        self.git(tmp.name, "init", "-q", "--bare", bare)
        self.git(self.repo, "remote", "add", "origin", bare)
        self.git(self.repo, "commit", "-q", "--allow-empty", "-m", "first")
        self.git(self.repo, "push", "-q", "origin", "main")
        self.git(self.repo, "checkout", "-q", "-b", "feat")
        self.workspace = tmp.name

    def git(self, cwd, *argv):
        subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c",
                        "user.email=t@example.invalid", *argv], check=True, capture_output=True)

    def remedy(self, workspace, **extra) -> str:
        args = {"verb": "pr_create", "base": "main", "head": "feat", "title": "t", "body": "b",
                **extra}
        with mock.patch.object(pull, "_provider", return_value="github"), \
                mock.patch.object(pull, "boards_gate", return_value={}), \
                mock.patch.object(pull, "_gh", side_effect=AssertionError("never opened")):
            got, _ = mcp_cli.surface().call_tool("git_external", args, workspace, None)
        self.assertEqual("git-pr-head-not-on-remote", got.get("code"), got)
        return got["remedy"]

    def test_the_root_of_the_call_is_kept(self):
        self.assertEqual('git_external(verb="push", branch="feat", root="repo")',
                         self.remedy(self.workspace, root="repo"))

    def test_a_call_without_root_gains_none(self):
        self.remedy(self.workspace, root="repo")
        self.assertEqual('git_external(verb="push", branch="feat")', self.remedy(self.repo))


# A command word followed only by what a command line holds, up to an interpolated value.
_SUGGESTED = re.compile(r"(?<![\w./-])(?:cq|git|gh|az) (?:(?:[a-z][\w-]*|--?[A-Za-z][\w-]*|--|<[^<>]*>|\x00)"
                        r"(?:[ =/]|$)[\"']?)*[\"']?\x00")
_HELPERS = ("shell_line", "quote", "join", "mcp_call")
_INTEGER = "a spec number"
_OWN = "a name from cq's own tables"
_SAID = "says what happened: nothing to paste"
# why -> file -> the expressions that need no quoting. An UPPER_CASE constant needs no entry.
_WHY = {
    _INTEGER: {"specs/commands/doctor.py": ["sid"], "specs/commands/granular.py": ["obj['id']"],
               "specs/commands/next.py": ["info['id']"], "specs/commands/read.py": ["obj['id']"],
               "specs/commands/promote.py": ["info['id']", "sid"],
               "specs/commands/task.py": ["info['id']"],
               "specs/commands/validate.py": ["spec_id"],
               "specs/commands/create.py": ["target"]},        # `--spec N` or `--spec <id>`
    "a spec number or full shas, both matched by a regex":
        {"git/inventory.py": ["who", "lines", "mainline"]},
    "a constant of the deploy, or a count of its files":
        {"deploy/cli.py": ["folder", "specs", "len(tracked)"]},
    _OWN: {"common/output.py": ["command"], "components/cq_calls.py": ["tokens[0]"],
           "config/__init__.py": ["verb"], "deploy/citations.py": ["row.pillar"],
           "mcp/catalog.py": ["row.pillar"], "mcp/grouped.py": ["pillar"],
           "session/commands/digest.py": ["verb"], "specs/commands/doctor.py": ["verb"],
           "specs/commands/fields.py": ["verb"]},
    _SAID: {"common/identity.py": ["var"], "common/worktree_list.py": ["row['path']"],
            "components/bench_cycle.py": ["without_credentials(result.stderr).strip()[:300]"],
            "config/__init__.py": ["config_name_for(resolve_root(args.root))", "provider.name"],
            "git/commit.py": ["done.returncode", "detail"], "git/pull.py": ["code", "at"],
            "git/refresh.py": ["holder", "err.strip()"],
            "git/release_status.py": ["remote", "err.strip()"],
            "git/release.py": ["args.remote", "err.strip()"], "git/window.py": ["(err or out).strip()"],
            "specs/backends/git.py": ["err.strip() or code", "self.tracking_ref", "ref", "var",
                                      "self.pending_ref", "normalize_paths(repo)"],
            "specs/claims.py": ["ref", "code", "pre_push", "named",
                                "said or f'git push exited {code}'"]},
    "already built by the helper, a line above": {"specs/claims.py": ["again"]},
}
_EXCEPTIONS = {(name, value) for files in _WHY.values()
               for name, values in files.items() for value in values}


def suggested_values(tree) -> list[str]:
    """The source of each value a command interpolates without a helper."""
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text, values = "", []
            for part in node.values:
                if isinstance(part, ast.Constant):
                    text += part.value
                else:
                    text += "\0"
                    values.append(part.value)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "format" and isinstance(node.func.value, ast.Constant)
                and isinstance(node.func.value.value, str)):
            text = re.sub(r"\{[^{}]*\}", "\0", node.func.value.value)
            values = [*node.args, *(k.value for k in node.keywords)]
        else:
            continue
        for match in _SUGGESTED.finditer(text):
            said = match[0] + text[match.end():match.end() + 60].split("`")[0]
            if not text[:match.start()].endswith("`") and re.search(r"\b(?:failed|timed out)\b", said):
                continue        # unquoted and says what ran: it suggests nothing
            start = text[:match.start()].count("\0")
            inside = text[match.start():].split("`")[0].split("\n")[0].count("\0")
            for value in values[start:start + inside]:
                if getattr(value, "id", "").isupper():
                    continue
                call = value.func if isinstance(value, ast.Call) else None
                if getattr(call, "id", getattr(call, "attr", None)) not in _HELPERS:
                    found.append(ast.unparse(value))
    return found


class NoCommandIsBuiltByHand(unittest.TestCase):
    def test_the_scan_sees_both_forms(self):
        code = 'f"run `git push {a}` then {b}"; "cq x --y={}".format(c); f"git {d} failed: {e}"'
        self.assertEqual(["a", "c"], sorted(suggested_values(ast.parse(code))))

    def test_the_source(self):
        root = pathlib.Path(pull.__file__).parents[1]
        found = {(path.relative_to(root).as_posix(), value)
                 for path in sorted(root.rglob("*.py"))
                 for value in suggested_values(ast.parse(path.read_text(encoding="utf-8")))}
        self.assertEqual(set(), found - _EXCEPTIONS)
        self.assertEqual(set(), _EXCEPTIONS - found, "an exception nothing needs")


if __name__ == "__main__":
    unittest.main()
