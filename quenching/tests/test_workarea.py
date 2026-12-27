"""The work area (`shared.workArea`): resolution in the primary checkout, the layout by subject, the
shared link, the handoff fallback and the harness line — against real throwaway repositories."""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from datetime import datetime
from types import SimpleNamespace

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.links import _exclude_link
from quenching.common.workarea import WorkAreaRefusal, declared, ensure, slug, subject_parts
from quenching.components.harness import workarea_findings
from quenching.git.workarea import cmd_workarea
from quenching.git.worktree import _declared_paths, _link


def _git(cwd, *args):
    subprocess.run(["git", "-C", cwd, "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True)


def _config(repo: str, shared: dict) -> None:
    os.makedirs(os.path.join(repo, ".agents"), exist_ok=True)
    with open(os.path.join(repo, ".agents", "quenching.json"), "w", encoding="utf-8") as stream:
        json.dump({"backend": "git", "shared": shared}, stream)


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.main = os.path.join(self.base, "repo")
        os.mkdir(self.main)
        _git(self.main, "init", "-q", "-b", "main")
        with open(os.path.join(self.main, ".gitignore"), "w", encoding="utf-8") as stream:
            stream.write("/.tmp\n.quenching/\n")

    def commit(self):
        _git(self.main, "add", "-A")
        _git(self.main, "commit", "-q", "-m", "init")

    def worktree(self, name="wt"):
        path = os.path.join(self.base, name)
        _git(self.main, "worktree", "add", "-q", "-b", name, path)
        return path


class TheLayout(unittest.TestCase):
    NOW = datetime(2026, 1, 1, 14, 5, 5)

    def test_each_subject_has_its_folder(self):
        self.assertEqual(subject_parts("specs", spec="123"), ["specs", "123"])
        self.assertEqual(subject_parts("handoffs"), ["handoffs"])
        self.assertEqual(subject_parts("improve", now=self.NOW), ["improve", "2026-01-01"])
        self.assertEqual(subject_parts("etc", slug_text="Estudo da Ção rápida", now=self.NOW),
                         ["etc", "20260101_140505_estudo-da-cao-rapida"])
        self.assertEqual(subject_parts("gestao-plataforma"), ["gestao-plataforma"])

    def test_undeclared_keeps_the_legacy_names(self):
        self.assertEqual(subject_parts("handoffs", is_declared=False), ["handoff"])
        self.assertEqual(subject_parts("specs", spec="9", is_declared=False), ["specs", "9"])

    def test_refusals(self):
        for subject, kwargs, code in (("specs", {}, "git-workarea-spec-required"),
                                      ("specs", {"spec": "../x"}, "git-workarea-spec-required"),
                                      ("etc", {}, "git-workarea-slug-required"),
                                      ("etc", {"slug_text": "!!!"}, "git-workarea-slug-required"),
                                      ("Bad/Subject", {}, "git-workarea-subject"),
                                      ("..", {}, "git-workarea-subject")):
            with self.subTest(subject=subject, kwargs=kwargs):
                with self.assertRaises(WorkAreaRefusal) as caught:
                    subject_parts(subject, **kwargs)
                self.assertEqual(caught.exception.err["code"], code)

    def test_slug_is_short_ascii_kebab(self):
        self.assertEqual(slug("  Descrição   Curta!  "), "descricao-curta")
        self.assertLessEqual(len(slug("palavra " * 30)), 48)

    def test_declared_refuses_paths_outside_the_root(self):
        self.assertEqual(declared({"workArea": ".tmp/"}), ".tmp")
        for value in ("", "/abs", "..", "../x", ".", 3, None):
            with self.subTest(value=value):
                self.assertIsNone(declared({"workArea": value}))


class Undeclared(Repo):
    def test_the_legacy_area_of_the_checkout(self):
        _config(self.main, {})
        self.commit()
        payload = ensure(self.main, "handoffs")
        self.assertFalse(payload["declared"])
        self.assertEqual(payload["path"], os.path.join(self.main, ".quenching", "handoff"))
        self.assertTrue(os.path.isdir(payload["path"]))
        self.assertIsNone(payload["link"])

    def test_no_shared_path_is_added(self):
        _config(self.main, {"sharedPaths": [".cache"]})
        self.commit()
        from quenching.common.config import load_config
        self.assertEqual(_declared_paths(load_config(self.main)), [".cache"])


class Declared(Repo):
    def setUp(self):
        super().setUp()
        _config(self.main, {"workArea": ".tmp"})
        self.commit()

    def test_a_worktree_resolves_to_the_primary_and_links_the_area(self):
        wt = self.worktree()
        payload = ensure(wt, "specs", spec="123")
        self.assertTrue(payload["declared"])
        self.assertEqual(payload["path"], os.path.join(self.main, ".tmp", "specs", "123"))
        self.assertEqual(payload["link"], "created")
        self.assertTrue(os.path.islink(os.path.join(self.main, ".tmp")))
        self.assertEqual(os.path.realpath(os.path.join(self.main, ".tmp")),
                         os.path.join(self.base, "repo.tmp"))
        self.assertTrue(os.path.isdir(os.path.join(self.base, "repo.tmp", "specs", "123")))
        self.assertNotIn("warning", payload)
        self.assertEqual(ensure(self.main, "handoffs")["link"], "linked")

    def test_the_area_counts_as_a_shared_path_once(self):
        from quenching.common.config import load_config
        self.assertEqual(_declared_paths(load_config(self.main)), [".tmp"])
        _config(self.main, {"workArea": ".tmp", "sharedPaths": [".tmp", ".cache"]})
        self.assertEqual(_declared_paths(load_config(self.main)), [".tmp", ".cache"])

    def test_worktree_link_links_it_into_the_worktree(self):
        wt = self.worktree()
        ensure(self.main, "handoffs")
        results, refusal = _link(wt)
        self.assertIsNone(refusal)
        self.assertEqual([r["path"] for r in results], [".tmp"])
        self.assertTrue(os.path.isdir(os.path.join(wt, ".tmp", "handoffs")))

    def test_a_real_directory_is_used_with_a_warning(self):
        os.makedirs(os.path.join(self.main, ".tmp", "old"))
        payload = ensure(self.main, "etc", slug_text="x")
        self.assertEqual(payload["link"], "real-directory")
        self.assertIn("real directory", payload["warning"])
        self.assertTrue(os.path.isdir(os.path.join(self.main, ".tmp", "old")))
        self.assertTrue(payload["path"].startswith(os.path.join(self.main, ".tmp", "etc", "")))

    def test_an_unignored_area_is_warned(self):
        with open(os.path.join(self.main, ".gitignore"), "w", encoding="utf-8") as stream:
            stream.write("")
        payload = ensure(self.main)
        self.assertIn("check-ignore", payload["warning"])
        self.assertIn("etc", payload["layout"])

    def test_the_verb_prints_the_path_and_refuses_a_missing_key(self):
        cwd = os.getcwd()
        os.chdir(self.main)
        self.addCleanup(os.chdir, cwd)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cmd_workarea(SimpleNamespace(subject="specs", spec="7", slug=None, json=True))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["path"],
                         os.path.join(self.main, ".tmp", "specs", "7"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cmd_workarea(SimpleNamespace(subject="specs", spec=None, slug=None, json=True))
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out.getvalue())["code"], "git-workarea-spec-required")


class AnOldCheckout(Repo):
    """A checkout without the key and the ignore rule that holds the area's link."""

    def setUp(self):
        super().setUp()
        with open(os.path.join(self.main, ".gitignore"), "w", encoding="utf-8") as stream:
            stream.write(".quenching/\n")
        _config(self.main, {})
        self.commit()
        self.old = self.worktree("old")
        _config(self.main, {"workArea": ".tmp"})
        with open(os.path.join(self.main, ".gitignore"), "a", encoding="utf-8") as stream:
            stream.write("/.tmp\n")
        self.commit()

    def status(self, path):
        return subprocess.run(["git", "-C", path, "status", "--porcelain"], check=True,
                              capture_output=True, text=True).stdout

    def exclude(self):
        with open(os.path.join(self.main, ".git", "info", "exclude"), encoding="utf-8") as stream:
            return stream.read().splitlines()

    def hold_the_link(self):
        os.symlink(os.path.join(self.base, "repo.tmp"), os.path.join(self.old, ".tmp"))

    def test_it_stays_clean_once_the_primary_links_the_area(self):
        self.hold_the_link()
        self.assertEqual(self.status(self.old), "?? .tmp\n")
        ensure(self.main, "handoffs")
        self.assertEqual(self.status(self.old), "")

    def test_it_stays_clean_once_a_worktree_links_the_area(self):
        new = self.worktree("new")
        self.assertIsNone(_link(new)[1])
        self.hold_the_link()
        self.assertEqual(self.status(self.old), "")

    def test_the_line_is_written_once(self):
        ensure(self.main, "handoffs")
        ensure(self.main, "handoffs")
        self.assertIsNone(_link(self.worktree("new"))[1])
        self.assertEqual(self.exclude().count("/.tmp"), 1)

    def test_a_name_with_glob_characters_ignores_only_itself(self):
        self.assertIsNone(_exclude_link(self.main, "[a] *"))
        for name, code in (("[a] *", 0), ("a b", 1)):
            with self.subTest(name=name):
                done = subprocess.run(["git", "-C", self.main, "check-ignore", "-q", "--", name])
                self.assertEqual(done.returncode, code)

    def test_only_the_area_is_excluded(self):
        _config(self.main, {"workArea": ".tmp", "sharedPaths": [".cache"]})
        self.assertIsNone(_link(self.main)[1])
        self.assertIn("/.tmp", self.exclude())
        self.assertNotIn("/.cache", self.exclude())


class LegacyFolders(Repo):
    def setUp(self):
        super().setUp()
        _config(self.main, {"workArea": ".tmp"})
        self.commit()

    def keep(self, checkout, *parts):
        path = os.path.join(checkout, ".quenching", *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as stream:
            stream.write("kept")
        return path

    def test_the_subject_folder_is_named_and_its_files_stay(self):
        kept = self.keep(self.main, "specs", "7", "draft.md")
        self.keep(self.main, "specs", "8", "other.md")
        payload = ensure(self.main, "specs", spec="7")
        self.assertEqual(payload["legacy"], [os.path.dirname(kept)])
        self.assertTrue(os.path.isfile(kept))
        self.assertEqual(os.listdir(payload["path"]), [])

    def test_the_checkout_and_the_primary_are_both_read(self):
        wt = self.worktree()
        mine = self.keep(wt, "handoff", "a.md")
        primary = self.keep(self.main, "handoff", "b.md")
        self.assertEqual(ensure(wt, "handoffs")["legacy"],
                         [os.path.dirname(mine), os.path.dirname(primary)])

    def test_a_dated_subject_is_named_whole(self):
        kept = self.keep(self.main, "improve", "2020-01-01", "map.md")
        self.assertEqual(ensure(self.main, "improve")["legacy"],
                         [os.path.dirname(os.path.dirname(kept))])

    def test_nothing_left_or_no_subject_names_nothing(self):
        self.keep(self.main, "gate", "log")
        self.assertEqual(ensure(self.main, "handoffs")["legacy"], [])
        self.assertEqual(ensure(self.main)["legacy"], [])

    def test_undeclared_names_nothing(self):
        _config(self.main, {})
        self.keep(self.main, "handoff", "a.md")
        self.assertEqual(ensure(self.main, "handoffs")["legacy"], [])

    def test_the_verb_says_the_files_were_not_moved(self):
        kept = self.keep(self.main, "handoff", "a.md")
        cwd = os.getcwd()
        os.chdir(self.main)
        self.addCleanup(os.chdir, cwd)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cmd_workarea(SimpleNamespace(subject="handoffs", spec=None, slug=None, json=False))
        self.assertIn(f"not moved: {os.path.dirname(kept)}", out.getvalue())


class HandoffFallback(Repo):
    def _write(self, root):
        from quenching.specs.commands.handoff import _write_local
        return _write_local(root, "handoff-2026-01-01-x.md", "## Last Request\n")

    def test_declared_lands_in_the_shared_handoffs(self):
        _config(self.main, {"workArea": ".tmp"})
        self.commit()
        wt = self.worktree()
        self.assertEqual(self._write(wt), ".tmp/handoffs/handoff-2026-01-01-x.md")
        self.assertTrue(os.path.isfile(os.path.join(self.main, ".tmp", "handoffs",
                                                    "handoff-2026-01-01-x.md")))

    def test_undeclared_keeps_the_legacy_folder(self):
        _config(self.main, {})
        self.commit()
        self.assertEqual(self._write(self.main), ".quenching/handoff/handoff-2026-01-01-x.md")
        self.assertTrue(os.path.isfile(os.path.join(self.main, ".quenching", "handoff",
                                                    "handoff-2026-01-01-x.md")))


class HarnessLine(Repo):
    def _agents(self, text):
        with open(os.path.join(self.main, "AGENTS.md"), "w", encoding="utf-8") as stream:
            stream.write(text)

    def codes(self):
        return [f["code"] for f in workarea_findings(self.main)]

    def test_missing_or_other_path_warns(self):
        _config(self.main, {"workArea": ".tmp"})
        self._agents("# AGENTS\n")
        self.assertEqual(self.codes(), ["sk-harness-workarea-line"])
        self._agents("Ephemeral writes: .quenching/ — the contract is "
                     "/docs/standards/agents/ephemeral-writes.md\n")
        finding = workarea_findings(self.main)[0]
        self.assertIn("Ephemeral writes: .tmp/", finding["remedy"])

    def test_the_matching_line_is_quiet(self):
        _config(self.main, {"workArea": ".tmp"})
        for line in ("Ephemeral writes: .tmp/ — the contract is x", "Ephemeral writes: `.tmp`"):
            with self.subTest(line=line):
                self._agents(f"# AGENTS\n\n{line}\n")
                self.assertEqual(self.codes(), [])

    def test_undeclared_is_quiet(self):
        _config(self.main, {})
        self._agents("# AGENTS\n")
        self.assertEqual(self.codes(), [])


if __name__ == "__main__":
    unittest.main()
