"""`specs migrate` judges the specs once, for the dry run and the write alike: every spec that
cannot move is named with its id before anything is created (spec 2940)."""

import argparse
import contextlib
import io
import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
import test_specs_migrate_fresh as fresh
from test_specs_git_backend import GitStoreFixture
from test_specs_migrate_azure import AzureDouble, GitSource, doc, epic_doc
from test_specs_migrate_github import GitHubDouble
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.commands.output import Emitter

TOKEN = "ghp_" + "a1" * 18
UNTITLED = "---\ndate: 2026-01-01\n---\n\n## Problem\n\np\n"
UNCLOSED = "---\ntitle: Open\n\n## Problem\n\np\n"


def run(source, target, to, *, write, as_json=True):
    """`(exit code, answer)` of `cmd_migrate` over two stores already open."""
    args = argparse.Namespace(json=as_json, to=to, write=write, thin_open_cards=False,
                              accept_loss=False)
    git = target if to == "git" else source
    out = io.StringIO()
    with mock.patch.multiple(
            migrate_mod, load_config=lambda _r: {"backend": "github" if to == "git" else "git"},
            open_git_backend=lambda _r: (git, {}), open_backend=lambda _r: (source, {}),
            open_github_backend=lambda _r: (target, {}),
            open_azure_backend=lambda _r: (target, {})), \
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = migrate_mod.cmd_migrate(args, ".", Emitter())
    return code, json.loads(out.getvalue()) if as_json else out.getvalue()


def source_of(texts, store=GitSource):
    source = store()
    source.docs = {i: ("plans", text) for i, text in texts.items()}
    return source


class TowardsATracker(unittest.TestCase):
    BAD = {4: UNTITLED, 5: UNCLOSED, 6: doc("Six") + f"\n{TOKEN}\n", 7: doc("Seven", dependsOn="[99]")}

    def test_every_spec_that_cannot_move_is_named_before_anything_is_created(self):
        for to, double in (("github", GitHubDouble), ("azure", AzureDouble)):
            with self.subTest(to):
                target = double()
                source = source_of({1: doc("One"), **self.BAD})
                code, dry = run(source, target, to, write=False)
                self.assertEqual(1, code)
                refused, said = run(source, target, to, write=True)
                self.assertEqual((2, 0), (refused, target.created))
                self.assertEqual({4: "title", 5: "frontmatter", 6: "leak", 7: "reference"},
                                 {p["id"]: p["kind"] for p in dry["problems"]})
                self.assertEqual(dry["problems"], said["problems"])
                for spec_id in self.BAD:
                    self.assertIn(f"spec {spec_id}: ", said["message"])
                self.assertNotIn(TOKEN, json.dumps([dry, said]))

    def test_each_problem_alone_refuses_both(self):
        for spec_id, text in self.BAD.items():
            with self.subTest(spec_id):
                target = GitHubDouble()
                source = source_of({1: doc("One"), spec_id: text})
                codes = [run(source, target, "github", write=write)[0] for write in (False, True)]
                self.assertEqual(([1, 2], 0), (codes, target.created))

    def test_text_the_destination_converts_is_named_and_still_equal(self):
        here = os.path.join(os.path.expanduser("~"), "notes.md")
        source = source_of({1: doc("One").replace("\n", "\r\n"), 2: doc("Two") + f"\nsee {here}\n",
                            3: doc("Three")})
        wanted = [{"id": 1, "kinds": ["crlf"]}, {"id": 2, "kinds": ["local-path"]}]
        target = GitHubDouble()
        for write in (False, True):
            code, report = run(source, target, "github", write=write)
            self.assertEqual((0, wanted), (code, report["rewritten"]), report)
        self.assertTrue(report["identical"])
        self.assertNotIn("\r", target.docs[report["idMap"]["1"]][1])
        self.assertIn("see ~", target.docs[report["idMap"]["2"]][1])

    def test_the_text_answer_names_the_spec_and_the_reason(self):
        source = source_of({4: UNTITLED, 5: doc("Five").replace("\n", "\r\n")})
        _, said = run(source, GitHubDouble(), "github", write=False, as_json=False)
        self.assertIn("spec 4 cannot move: it has no `title:`", said)
        self.assertIn("spec 5: CRLF line endings become LF", said)


class SortedLabels(GitHubDouble):
    """Reads the tags back in the order of a tracker's labels."""

    def read_spec(self, spec_id):
        info, err = super().read_spec(spec_id)
        if info and info["frontmatter"].get("tags"):
            info["frontmatter"]["tags"] = sorted(info["frontmatter"]["tags"])
            info["text"] = migrate_mod.strip_frontmatter_keys(info["text"], ("tags",))
        return info, err


class Comparison(unittest.TestCase):
    def test_the_order_of_the_tags_is_not_a_difference(self):
        source = source_of({1: doc("One", tags="[zeta, alpha]")})
        code, report = run(source, SortedLabels(), "github", write=True)
        self.assertEqual((0, []), (code, report["mismatched"]), report)

    def test_another_tag_still_is(self):
        text = doc("One", tags="[zeta, alpha]")
        info = migrate_mod.derive_info({"id": 1, "phase": "plans"}, text)
        info["frontmatter"]["tags"] = ["alpha", "beta"]
        self.assertFalse(migrate_mod.document_matches(text, info))


class Examples(unittest.TestCase):
    EXAMPLE = ("\n```text\n- [ ] S1 Example — spec: #44\n```\n"
               "\n- item\n\n      ```\n      x — spec: #1\n      ```\n")

    def test_a_member_inside_a_code_block_neither_stops_the_move_nor_is_rewritten(self):
        epic = epic_doc(1).replace("## Tasks", self.EXAMPLE + "\n## Tasks")
        target = GitHubDouble()
        source = source_of({1: doc("One"), 2: epic})
        for write in (False, True):
            code, report = run(source, target, "github", write=write)
            self.assertEqual((0, []), (code, report["unresolved"]), report)
        text = target.docs[report["idMap"]["2"]][1]
        self.assertIn(self.EXAMPLE, text)
        self.assertIn(f"Member 1 — spec: #{report['idMap']['1']}", text)

    def test_a_fence_never_closed_hides_no_member(self):
        text = epic_doc(1).replace("## Tasks", "```\nopen\n\n## Tasks")
        self.assertIn("— spec: #101", migrate_mod.remap_text(text, {1: 101}))


class TowardsGit(GitStoreFixture):
    def store(self):
        return GitBackend(self.clone("target"), card=None)

    def tracker(self, texts):
        source = source_of(texts, MemoryBackend)
        source.name = "github"
        return source

    def both(self, source, target):
        """The dry run's answer and the write's, after both refused and nothing was written."""
        before = target.list_specs()
        code, dry = run(source, target, "git", write=False)
        refused, said = run(source, target, "git", write=True)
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
            code, report = run(source, target, "git", write=write)
            self.assertEqual((0, [{"id": 4, "kinds": ["local-path"]}]),
                             (code, report["rewritten"]), report)

    def test_a_spec_only_the_branch_holds_is_said_by_the_dry_run(self):
        target = self.store()
        target.import_specs([(9, "plans", canonical._case_doc("Nine"))])
        for write in (False, True):
            code, report = run(self.tracker({1: doc("One")}), target, "git", write=write)
            self.assertEqual((1, [{"id": 9, "kind": "extra-in-target"}]), (code, report["diffs"]))


class ElementsOfBothSides(fresh.Fixture):
    def rename(self, backend, name, sync):
        backend.update_element("milestone", "r1", lambda current, specs: (
            {**(current or {}), "id": "r1", "name": name}, specs), sync=sync)

    def test_a_value_the_unsent_write_replaces_is_said_by_both(self):
        self.build()
        self.rename(self.a, "first", True)
        other = self.other()
        self.rename(self.a, "mine", False)
        self.rename(other, "theirs", True)
        for write in (False, True):
            code, report = self.run_migrate(write=write)
            self.assertEqual((0, [{"path": "specs/artifacts/_milestones/r1.json", "field": "name",
                                   "kept": "mine", "replaced": "theirs"}]),
                             (code, report["elementConflicts"]), report)
        _, said = self.run_migrate(write=False, as_json=False)
        self.assertIn("name changed on both sides — kept 'mine', replaced 'theirs'", said)

    def test_no_conflict_says_nothing(self):
        self.build()
        self.rename(self.a, "mine", False)
        self.assertNotIn("elementConflicts", self.run_migrate(write=False)[1])


if __name__ == "__main__":
    unittest.main()
