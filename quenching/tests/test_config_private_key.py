"""The `private` scope of the key registry: `shared.denylistFile` lives in the local and user layers, the
versioned file refuses it, and no answer about that refusal repeats the path."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.doctor import config_report
from quenching.config import main

KEY = "shared.denylistFile"
TERM = "acme-corp"


class PrivateKey(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = pathlib.Path(os.path.realpath(tmp.name))
        self.repo = base / "repo"
        self.terms = base / "secret-place.txt"
        self.terms.write_text(f"{TERM}\n", encoding="utf-8")
        self.user = base / "user.json"
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.project = self.repo / ".agents" / "quenching.json"
        self.local = self.repo / ".agents" / "quenching.local.json"
        self.write(self.project, {"backend": "git"})
        patch = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.user)})
        patch.start()
        self.addCleanup(patch.stop)

    @staticmethod
    def write(path, document):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")

    def cq(self, *argv, root=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--root", str(root or self.repo), *argv, "--json"])
        return code, json.loads(out.getvalue()), out.getvalue() + err.getvalue()

    def shown(self, root=None):
        body = self.cq("show", "--effective", root=root)[1]
        return next((row for row in body["values"] if row["key"] == KEY), None), body["warnings"]

    def test_set_takes_the_local_layer_and_refuses_the_project(self):
        code, body, said = self.cq("set", KEY, str(self.terms), "--layer", "project")
        self.assertEqual((code, body["code"]), (2, "cq-config-scope-private"))
        self.assertNotIn(self.terms.name, said)
        self.assertEqual(json.loads(self.project.read_text()), {"backend": "git"})
        self.assertEqual(self.cq("set", KEY, "terms.txt", "--layer", "local")[1]["code"],
                         "cq-config-value-invalid")
        self.assertEqual(self.cq("set", KEY, str(self.terms), "--layer", "local")[0], 0)
        self.assertEqual(self.shown()[0]["source"], "local")

    def test_a_versioned_declaration_is_named_without_its_value_and_can_be_removed(self):
        self.write(self.user, {"shared": {"denylistFile": "~/mine.txt"}})
        self.write(self.project, {"backend": "git", "shared": {"denylistFile": str(self.terms)}})
        code, body, said = self.cq("check")
        self.assertEqual((code, body["code"]), (2, "cq-config-scope-private"))
        self.assertNotIn(self.terms.name, said)
        row, warnings = self.shown()
        self.assertEqual((row["value"], row["source"]), ("~/mine.txt", "user"))
        self.assertTrue(any(KEY in warning for warning in warnings))
        for argv in (("show", "--effective"), ("schema", "--values")):
            self.assertNotIn(self.terms.name, self.cq(*argv)[2])
        self.assertNotIn(self.terms.name, json.dumps(config_report(str(self.repo))))
        code, body, said = self.cq("unset", KEY, "--layer", "project")
        self.assertEqual((code, body["changed"]), (0, True))
        self.assertNotIn(self.terms.name, said)
        self.assertEqual(json.loads(self.project.read_text()), {"backend": "git"})

    def test_export_hides_the_path_a_versioned_declaration_holds(self):
        self.write(self.project, {"backend": "git", "shared": {"denylistFile": str(self.terms)}})
        for flags in ((), ("--json",)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                self.assertEqual(0, main(["--root", str(self.repo), "export", *flags]))
            self.assertNotIn("secret-place", out.getvalue())
            self.assertIn("(private)", out.getvalue())

    def test_show_names_the_primary_checkouts_layer_from_a_linked_worktree(self):
        env = {**os.environ, "GIT_AUTHOR_NAME": "f", "GIT_AUTHOR_EMAIL": "f@example.test",
               "GIT_COMMITTER_NAME": "f", "GIT_COMMITTER_EMAIL": "f@example.test"}
        tree = self.repo.parent / "tree"
        for argv in (("add", ".agents/quenching.json"), ("commit", "-qm", "config"),
                     ("worktree", "add", "-q", "--detach", str(tree))):
            subprocess.run(["git", *argv], cwd=self.repo, env=env, check=True, capture_output=True)
        self.write(self.local, {"shared": {"denylistFile": str(self.terms)}})
        self.assertEqual(self.shown(tree)[0], self.shown()[0])
        value = self.cq("schema", "--values", "--key", KEY, root=tree)[1]["values"][KEY]
        self.assertEqual((value["value"], value["path"]), (str(self.terms), self.local.as_posix()))

    def test_no_view_prints_a_term_and_doctor_says_when_the_list_is_gone(self):
        self.write(self.local, {"shared": {"denylistFile": str(self.terms)}})
        os.environ.pop("QUENCHING_DENYLIST_FILE")       # the patch in `setUp` restores it
        for argv in (("show", "--effective"), ("check",), ("schema", "--values"), ("export",)):
            self.assertNotIn(TERM, self.cq(*argv)[2])
        self.assertNotIn("warnings", config_report(str(self.repo)))
        self.terms.unlink()
        self.assertIn("denylist not found", config_report(str(self.repo))["warnings"][0])


if __name__ == "__main__":
    unittest.main()
