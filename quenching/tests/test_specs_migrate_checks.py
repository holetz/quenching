"""`specs migrate` judges the specs once, for the dry run and the write alike: every spec that
cannot move is named with its id before anything is written (spec 2940)."""

import argparse
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.parse.fields import set_frontmatter_key

TOKEN = "ghp_" + "a1" * 18
UNCLOSED = "---\ntitle: Open\n\n## Problem\n\np\n"


def doc(title, **keys):
    text = canonical._case_doc(title)
    for key, value in keys.items():
        text = set_frontmatter_key(text, key, value)
    return text


def run(source, target, *, write):
    """`(exit code, answer)` of `cmd_migrate` over two stores already open."""
    args = argparse.Namespace(json=True, to="git", write=write, accept_loss=False)
    out = io.StringIO()
    with mock.patch.multiple(
            migrate_mod, load_config=lambda _r: {"provider": "github"},
            open_git_backend=lambda _r: (target, {}), open_source=lambda _r, _n: (source, {})), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
            tempfile.TemporaryDirectory() as root:
        os.mkdir(os.path.join(root, ".agents"))
        with open(os.path.join(root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"backend": "github"}, handle)
        code = migrate_mod.cmd_migrate(args, root, Emitter())
    return code, json.loads(out.getvalue())


class TowardsGit(GitStoreFixture):
    def store(self):
        return GitBackend(self.clone("target"), card=None)

    def tracker(self, texts):
        source = MemoryBackend()
        source.docs = {i: ("plans", text) for i, text in texts.items()}
        source.name = "github"
        return source

    def both(self, source, target):
        """The dry run's answer and the write's, after both refused and nothing was written."""
        before = target.list_specs()
        code, dry = run(source, target, write=False)
        refused, said = run(source, target, write=True)
        self.assertEqual((1, 2), (code, refused), (dry, said))
        self.assertEqual(before, target.list_specs())
        self.assertEqual(dry["problems"], said["problems"])
        return dry, said

    def test_an_id_already_taken_and_a_token_refuse_the_dry_run_too(self):
        target = self.store()
        target.import_specs([(2, "plans", canonical._case_doc("Other"))])
        dry, said = self.both(self.tracker({1: doc("One"), 2: doc("Two"),
                                            3: doc("Three") + f"\n{TOKEN}\n"}), target)
        self.assertEqual({2: "taken", 3: "leak"}, {p["id"]: p["kind"] for p in dry["problems"]})
        self.assertNotIn(TOKEN, json.dumps([dry, said]))

    def test_a_frontmatter_that_never_closes_is_named_with_its_id(self):
        source = self.tracker({3: UNCLOSED})
        read = source.read_spec

        def with_native_tags(spec_id):
            info, err = read(spec_id)
            info["frontmatter"] = {**info["frontmatter"], "tags": ["a"]}
            return info, err
        source.read_spec = with_native_tags
        dry, _ = self.both(source, self.store())
        self.assertEqual([(3, "frontmatter")], [(p["id"], p["kind"]) for p in dry["problems"]])

    def test_an_unreadable_spec_stops_the_write_before_the_others_land(self):
        source = self.tracker({1: doc("One"), 2: doc("Two")})
        read = source.read_spec
        source.read_spec = lambda i: (None, {"code": "sp-x"}) if i == 2 else read(i)
        dry, _ = self.both(source, self.store())
        self.assertEqual([(2, "unreadable")], [(p["id"], p["kind"]) for p in dry["problems"]])

    def test_a_shortened_path_is_named_and_a_rerun_changes_nothing(self):
        here = os.path.join(os.path.expanduser("~"), "notes.md")
        target, source = self.store(), self.tracker({4: doc("Four") + f"\nsee {here}\n"})
        for write in (False, True, True, False):
            code, report = run(source, target, write=write)
            self.assertEqual((0, [{"id": 4, "kinds": ["local-path"]}]),
                             (code, report["rewritten"]), report)

    def test_a_spec_only_the_branch_holds_is_listed_and_stops_nothing(self):
        target = self.store()
        target.import_specs([(9, "plans", canonical._case_doc("Nine"))])
        for write in (False, True):
            code, report = run(self.tracker({1: doc("One")}), target, write=write)
            self.assertEqual((0, [], [9]), (code, report["diffs"], report["onlyOnBranch"]), report)


if __name__ == "__main__":
    unittest.main()
