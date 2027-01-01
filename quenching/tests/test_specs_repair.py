"""`repair-set --cases` and `--review` through the real `cq`: what is refused, the one commit of the
artifact and the record, and the stamp of a clean review. Every finding and spec here is invented."""

import json
import os
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as findings_test
import test_specs_repair_rules as rules
from test_specs_git_backend import _sh
from quenching.specs import repair as model
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import artifacts
from _bare_store import BareStore

WORK = "feat/2-repair"
REPRO = ("--repro-command", "run it", "--repro-output", "it broke")


class Repair(findings_test.Verbs):
    """Spec 2 repairs the one finding of a review of spec 1; its branch has a base and a fix."""

    def setUp(self):
        super().setUp()
        self.base = self.commit()
        _sh(self.path, "checkout", "--quiet", "-b", WORK)
        self.head = self.commit()
        self.ok("record", "2", "branch", "--set", "base=main", "--set", f"work={WORK}")
        self.finding = self.new("a defect", "high", "review", "1", "--where", "src/guard.py:3",
                                *REPRO)
        self.ok("push")

    def opened(self):
        self.ok("repair-set", "2", "--open", self.finding)
        return self.with_cases()

    def listed(self, *extra):
        doc = rules.whole(self.finding)
        doc["cases"] += [rules.case(self.finding, "sibling", text=text) for text in extra]
        return {**{k: v for k, v in doc.items() if k != "rounds"}, "base": self.base}

    def file(self, content, name="given.json"):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(content if isinstance(content, str) else json.dumps(content))
        return path

    def with_cases(self, *extra):
        return self.ok("repair-set", "2", "--cases", self.file(self.listed(*extra)))

    def reviewed(self, *inputs, head=None, **more):
        return self.file(rules.review(self.listed(), *inputs, head=head or self.head, **more),
                         "review.json")

    def review(self, *inputs, root=None, **more):
        return self.ok("repair-set", "2", "--review", self.reviewed(*inputs, **more), root=root)

    def held(self, spec=2):
        backend = GitBackend(self.path)
        text = backend.read_spec_artifacts(model.ARTIFACT).get(spec)
        return backend.read_spec(spec)[0]["frontmatter"], model.read(text)


class Writing(Repair):
    def test_the_cases_and_the_record_go_in_one_commit(self):
        self.ok("repair-set", "2", "--open", self.finding)
        with mock.patch.object(GitBackend, "_push", autospec=True, side_effect=GitBackend._push) as push:
            said = self.with_cases()
        self.assertEqual((1, "open", False),
                         (push.call_count, said["repair"]["state"], said["already"]))
        front, doc = self.held()
        self.assertEqual((self.base, 3, "open"),
                         (doc["base"], len(doc["cases"]), front["repair"]["state"]))
        self.assertTrue(self.with_cases()["already"])

    def test_a_list_that_lacks_a_side_names_the_finding_and_writes_nothing(self):
        self.ok("repair-set", "2", "--open", self.finding)
        doc = self.listed()
        del doc["cases"][2]
        tip = self.remote_tip()
        said = self.refused("sp-repair-incomplete", "repair-set", "2", "--cases", self.file(doc))
        self.assertIn(f"{self.finding}: no sibling on the pass side", said["message"])
        self.assertEqual(self.finding, said["problems"][0]["finding"])
        self.assertEqual(tip, self.remote_tip())

    def test_the_base_is_an_ancestor_of_the_branch(self):
        self.ok("repair-set", "2", "--open", self.finding)
        _sh(self.path, "checkout", "--quiet", "--detach", self.base)
        _sh(self.path, "commit", "--quiet", "--allow-empty", "-m", "beside the branch")
        beside = _sh(self.path, "rev-parse", "HEAD").strip()
        for base in (beside, "0" * 40):
            with self.subTest(base=base):
                said = self.refused("sp-repair-incomplete", "repair-set", "2", "--cases",
                                    self.file({**self.listed(), "base": base}))
                self.assertIn("no ancestor", said["message"])

    def test_the_rounds_are_kept_by_another_list_and_refused_in_a_file(self):
        self.opened()
        self.review(rules.named("x"))
        self.refused("sp-repair-invalid", "repair-set", "2", "--cases",
                     self.file({**self.listed("x"), "rounds": []}))
        self.assertEqual("1", self.with_cases("x")["repair"]["round"])
        self.assertEqual(1, len(self.held()[1]["rounds"]))

    def test_the_generic_verbs_refuse_the_artifact(self):
        self.opened()
        self.assertEqual({"okr.json", model.ARTIFACT}, set(artifacts.RESERVED))
        for argv in (("write", "2", "--name", model.ARTIFACT, "--from", self.file("{}")),
                     ("rm", "2", "--name", model.ARTIFACT)):
            said = self.refused("sp-artifact-reserved", "artifact", *argv)
            self.assertIn("repair-set", said["message"])
        said = self.refused("sp-record-not-writable", "record", "2", "repair", "--set", "round=0")
        self.assertIn("repair-set", said["message"])

    def test_what_is_no_call(self):
        for argv in ((), ("--cases", "a", "--review", "b"), ("--open", "x", "--cases", "a")):
            with self.subTest(argv=argv):
                self.refused("sp-scope-conflict", "repair-set", "2", *argv)
        self.refused("sp-repair-none", "repair-set", "2", "--cases", self.file(self.listed()))
        self.ok("repair-set", "2", "--open", self.finding)
        self.refused("sp-repair-invalid", "repair-set", "2", "--cases",
                     os.path.join(self.tmp, "absent.json"))

    def test_a_store_that_is_not_git_holds_no_repair(self):
        with mock.patch("quenching.specs.commands.repair.open_backend",
                        return_value=(BareStore(), {})):
            self.refused("sp-artifact-unsupported", "repair-set", "2", "--open", self.finding)

    def test_the_mcp_answers_the_same(self):
        failed, said = self.mcp("specs_write", "repair_set", spec=2, open=[self.finding])
        self.assertEqual((False, [self.finding]), (failed, said["repair"]["findings"]), said)
        failed, said = self.mcp("specs_write", "repair_set", spec=2, cases=self.file(self.listed()))
        self.assertFalse(failed, said)

    def test_the_mcp_writes_the_list_again_on_an_empty_open(self):
        self.opened()
        failed, said = self.mcp("specs_write", "repair_set", spec=2, open=[])
        self.assertEqual((False, [self.finding]), (failed, said["repair"]["findings"]), said)
        failed, said = self.mcp("specs_write", "repair_set", spec=2)
        self.assertEqual((True, "sp-scope-conflict"), (failed, said["code"]), said)
        failed, said = self.mcp("specs_write", "record", spec=2, name="run", fields=[])
        self.assertEqual((True, "mcp-bad-arguments"), (failed, said["code"]), said)

    def test_with_no_network_nothing_is_saved(self):
        self.opened()
        path, before = self.reviewed(), self.held()
        _sh(self.path, "remote", "set-url", "--push", "origin", os.path.join(self.tmp, "gone.git"))
        self.assertEqual(2, self.fresh("repair-set", "2", "--review", path)[0])
        self.assertEqual(before, self.held())
        self.assertIsNone(GitBackend(self.path).pending_state())


class Reviewing(Repair):
    def setUp(self):
        super().setUp()
        self.opened()

    def test_a_clean_one_stamps_the_whole_record_in_the_same_commit(self):
        self.new("a later defect", "low", "session", None, "--spec", "2")
        self.ok("push")
        with mock.patch.object(GitBackend, "_push", autospec=True, side_effect=GitBackend._push) as push:
            said = self.review()
        self.assertEqual((1, "clean"), (push.call_count, said["repair"]["state"]))
        stamp = self.held()[0]["reviewed"]
        self.assertEqual({"by": "reviewer", "commit": self.head, "fixed": "0", "open": "1",
                          "repair": "0", "spec": "0", "question": "0", "dismissed": "0"},
                         {k: v for k, v in stamp.items() if k != "date"})

    def test_a_defect_then_a_fix_then_clean(self):
        said = self.review(rules.named("x"))
        self.assertEqual(("defect", "1", ["src/guard.py"]), (
            said["repair"]["state"], said["repair"]["round"], said["defects"][0]["files"]))
        self.assertNotIn("reviewed", self.held()[0])
        self.head = self.commit()
        self.refused("sp-repair-incomplete", "repair-set", "2", "--review", self.reviewed())
        self.with_cases("x")
        self.assertEqual(("clean", "1"), tuple(self.review()["repair"][k] for k in ("state", "round")))
        self.assertEqual("1", self.held()[0]["reviewed"]["fixed"])

    def test_one_head_spends_one_round(self):
        # The session that ended after the review does not find its defect again.
        given = self.reviewed(rules.named("x"))
        self.ok("repair-set", "2", "--review", given)
        self.assertTrue(self.ok("repair-set", "2", "--review", given)["already"])
        self.refused("sp-repair-unfixed", "repair-set", "2", "--review",
                     self.reviewed(rules.named("x"), rules.named("y")))
        self.assertEqual(1, len(self.held()[1]["rounds"]))

    def test_the_second_defect_stops_and_nothing_is_written_after_it(self):
        self.review(rules.named("x"))
        self.head = self.commit()
        self.with_cases("x")
        self.assertEqual("stopped", self.review(rules.named("y"))["repair"]["state"])
        self.head = self.commit()
        for argv in (("--review", self.reviewed()), ("--cases", self.file(self.listed("x", "y"))),
                     ("--open",)):
            with self.subTest(argv=argv[0]):
                self.refused("sp-repair-state", "repair-set", "2", *argv)

    def test_an_input_nobody_ran_is_named(self):
        said = self.refused("sp-repair-not-run", "repair-set", "2", "--review",
                            self.reviewed({**rules.named("the odd one"), "tip": ""}))
        self.assertIn("the odd one", said["message"])
        self.refused("sp-repair-not-run", "repair-set", "2", "--review", self.reviewed(none=False))
        unrun = {"input": "x", "notRun": "it needs a credential", "answer": "accept"}
        self.refused("sp-repair-not-run", "repair-set", "2", "--review", self.reviewed(unrun))
        said = self.review({**unrun, "by": "human-in-context"})
        self.assertEqual("clean", said["repair"]["state"])

    def test_only_the_tip_of_the_branch_is_reviewed(self):
        self.commit()
        self.refused("sp-repair-head", "repair-set", "2", "--review", self.reviewed())

    def test_a_list_that_got_short_is_not_reviewed(self):
        given = self.reviewed()
        with mock.patch.object(model, "refuse_incomplete"):
            self.ok("repair-set", "2", "--cases", self.file(
                {**self.listed(), "cases": self.listed()["cases"][:2]}))
        self.refused("sp-repair-incomplete", "repair-set", "2", "--review", given)

    def test_other_cases_after_clean_take_the_stamp_and_ask_again(self):
        self.review()
        self.assertTrue(self.review(rules.named("z", tip="deny"))["known"])
        self.assertEqual("open", self.with_cases("one more")["repair"]["state"])
        self.assertNotIn("reviewed", self.held()[0])
        self.assertEqual("clean", self.review()["repair"]["state"])
        self.assertEqual(2, len(self.held()[1]["rounds"]))

    def test_an_archived_spec_repairs_nothing_more(self):
        given = self.reviewed()
        self.archive("2")
        self.refused("sp-repair-state", "repair-set", "2", "--review", given)


class Together(Repair):
    """Two writers of one repair: the second runs again over what the first wrote."""

    def setUp(self):
        super().setUp()
        self.opened()

    def race(self, root):
        first, second = self.reviewed(), self.file(rules.review(
            self.listed(), rules.named("x"), head=self.head), "second.json")
        real, seen, codes = GitBackend._push, [], []

        def push(this, *args, **kw):
            if not seen:
                seen.append(1)
                with mock.patch.object(GitBackend, "_push", real):
                    codes.append(self.fresh("repair-set", "2", "--review", first, root=root))
            return real(this, *args, **kw)
        with mock.patch.object(GitBackend, "_push", push):
            codes.append(self.fresh("repair-set", "2", "--review", second))
        self.assertEqual([0, 0], [code for code, _ in codes], codes)
        self.assertEqual(["clean", "defect"], [said["repair"]["state"] for _, said in codes])
        self.assertEqual(2, len(self.held()[1]["rounds"]))
        self.assertNotIn("reviewed", self.held()[0])

    def test_two_sessions_of_one_clone_keep_both_rounds(self):
        self.race(self.path)

    def test_two_clones_keep_both_rounds(self):
        other = self.clone("b")
        _sh(self.path, "push", "--quiet", "origin", WORK)
        _sh(other, "fetch", "--quiet", "origin")
        os.makedirs(os.path.join(other, ".agents"))
        with open(os.path.join(self.path, ".agents", "quenching.json"), encoding="utf-8") as src, \
                open(os.path.join(other, ".agents", "quenching.json"), "w", encoding="utf-8") as dst:
            dst.write(src.read())
        self.race(other)

    def test_a_refusal_on_a_cached_view_is_judged_again(self):
        with mock.patch.object(git_mod, "FETCH_TTL_S", 3600):
            backend = GitBackend(self.path)
            backend.read_spec(2)
            judged = []

            def change(document, artifact, *_):
                judged.append(1)
                return None
            backend.update_spec_artifact(2, model.ARTIFACT, change, what="a repair",
                                         judged="sp-repair-")
        self.assertEqual(2, len(judged))


if __name__ == "__main__":
    unittest.main()
