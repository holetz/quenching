"""Every command a message suggests is pasted by someone: what the store or the repository put in it
stays one word (spec 2878). Each producer is walked with hostile text."""
from __future__ import annotations

import json
import os
import re
import shlex
import unittest
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401

from quenching.git import backmerge, pull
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

    def test_the_mcp_push_keeps_the_root_it_was_called_with(self):
        got = pull._head_missing('a"b', "origin", "/x y")["remedy"]
        self.assertEqual(f'git_external(verb="push", branch={json.dumps("a" + chr(34) + "b")}, '
                         'root="/x y")', got)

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


if __name__ == "__main__":
    unittest.main()
