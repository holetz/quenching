"""`cq git worktree acquire --spec` refuses a spec whose `dependsOn` is not yet in `archive`, and
`--allow-open-deps --reason` lets it through with the reason in the payload."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import slots, worktree

from test_git_worktree_slots import SlotRepo, _git


class FakeBackend:
    def __init__(self, specs):
        self.specs = specs

    def read_specs(self, ids):
        return {str(i): self.specs.get(str(i)) for i in ids}


def _backend(deps, phases):
    specs = {"7": {"phase": "plans", "frontmatter": {"dependsOn": deps}}}
    specs.update({d: {"phase": p, "frontmatter": {}} for d, p in phases.items()})
    return FakeBackend(specs)


class OpenDependencies(unittest.TestCase):
    def _run(self, backend, err=None):
        with mock.patch("quenching.specs.backends.open_backend", return_value=(backend, err)), \
                mock.patch("quenching.specs.config.find_repo_root", return_value="."):
            return slots.open_dependencies(".", "7")

    def test_lists_each_dependency_outside_archive_with_its_phase(self):
        got = self._run(_backend(["1", "2", "3"], {"1": "archive", "2": "plans"}))
        self.assertEqual(got, [{"id": "2", "phase": "plans"}, {"id": "3", "phase": None}])

    def test_all_archived_gives_nothing(self):
        self.assertEqual(self._run(_backend(["1"], {"1": "archive"})), [])

    def test_spec_without_dependencies_gives_nothing(self):
        self.assertEqual(self._run(_backend([], {})), [])

    def test_a_backend_that_does_not_open_never_blocks(self):
        self.assertEqual(self._run(None, err={"message": "x"}), [])


class AcquireWithDependencies(SlotRepo):
    def acquire(self, deps, **kw):
        with mock.patch("quenching.git.pull._spec_vs_head", return_value=None), \
                mock.patch("quenching.git.worktree._stamp_branch", return_value={"ok": True}), \
                mock.patch.object(slots, "open_dependencies", return_value=deps):
            return self.run_verb("acquire", branch="plan/7-a", spec="7", **kw)

    def test_an_open_dependency_refuses_with_exit_2_and_lists_it(self):
        code, out = self.acquire([{"id": "5", "phase": "plans"}])
        self.assertEqual(code, 2, out)
        self.assertEqual(out["code"], "git-worktree-open-dependencies")
        self.assertEqual(out["dependencies"], [{"id": "5", "phase": "plans"}])
        self.assertIn("#5 (plans)", out["message"])

    def test_archived_dependencies_let_acquire_go_on(self):
        code, out = self.acquire([])
        self.assertEqual(code, 0, out)
        self.assertNotIn("openDependencies", out)

    def test_allow_open_deps_without_a_reason_is_a_usage_refusal(self):
        for reason in (None, "  "):
            code, out = self.acquire([{"id": "5", "phase": "plans"}],
                                     allow_open_deps=True, reason=reason)
            self.assertEqual(code, 2, out)
            self.assertEqual(out["code"], "git-worktree-acquire-args")

    def test_allow_open_deps_with_a_reason_goes_on_and_records_it(self):
        code, out = self.acquire([{"id": "5", "phase": "plans"}],
                                 allow_open_deps=True, reason="human cut it on purpose")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["openDependencies"],
                         {"allowed": True, "reason": "human cut it on purpose",
                          "dependencies": [{"id": "5", "phase": "plans"}]})

    def test_a_step_that_appears_later_does_not_refuse_the_slot_the_branch_holds(self):
        step = {"id": "s", "name": "n", "owner": None, "due": None, "state": "open"}
        with mock.patch.object(slots, "open_steps", return_value=[]):
            first = self.acquire([])[1]
        with mock.patch.object(slots, "open_steps", return_value=[step]):
            code, out = self.acquire([])
        self.assertEqual((0, first["path"]), (code, out.get("path")), out)

    def test_a_step_refuses_a_new_slot_and_the_message_takes_a_result(self):
        step = {"id": "s", "name": "n", "owner": None, "due": None, "state": "open"}
        with mock.patch.object(slots, "open_steps", return_value=[step]):
            code, out = self.acquire([])
        self.assertEqual((2, "git-worktree-open-steps"), (code, out["code"]), out)
        self.assertIn('--done "<result>"', out["message"])


class ResumeOfARegisteredSpec(SlotRepo):
    """Spec 7 already records `plan/7-a` from `main`, in a real git store, and depends on 5."""

    def setUp(self):
        super().setUp()
        _git(self.main, "config", "user.name", "t")
        _git(self.main, "config", "user.email", "t@example.invalid")
        with open(os.path.join(self.main, ".agents", "quenching.json"), "w") as fh:
            json.dump({"backend": "git", "shared": {"worktreeSlots": {"min": 1, "max": 3}}}, fh)
        _git(self.main, "branch", "release-x")
        _git(self.main, "push", "-q", "origin", "release-x")
        self.store(dependency_phase="archive")

    def store(self, dependency_phase, late=None):
        """`late` adds one more spec that records no branch."""
        work = tempfile.mkdtemp(dir=self.base)
        _git(self.base, "clone", "-q", self.origin, work)
        if _git(work, "ls-remote", "origin", "quenching"):
            _git(work, "checkout", "-q", "quenching")
            _git(work, "rm", "-q", "-r", "specs")
        else:
            _git(work, "checkout", "-q", "--orphan", "quenching")
            _git(work, "rm", "-q", "-rf", ".")
        dependency = "specs/archive" if dependency_phase == "archive" else "specs"
        for folder, name, extra in (
                ("specs", "7", 'dependsOn: ["5"]\nbranch: {base: main, work: plan/7-a}\n'),
                (dependency, "5", ""),
                *([("specs", late, "")] if late else [])):
            os.makedirs(os.path.join(work, folder), exist_ok=True)
            with open(os.path.join(work, folder, f"{name}.md"), "w") as fh:
                fh.write(f"---\ntitle: t\ndate: 2026-01-01\n{extra}---\n# t\n")
        _git(work, "add", "specs")
        _git(work, "commit", "-q", "-m", "s")
        _git(work, "push", "-q", "origin", "quenching")

    def resume(self, **kw):
        kw.setdefault("base", "main")
        return self.run_verb("acquire", branch="plan/7-a", spec="7", **kw)

    def test_an_open_dependency_refuses_a_branch_no_slot_holds(self):
        self.store(dependency_phase="plans")
        code, out = self.resume()
        self.assertEqual((2, "git-worktree-open-dependencies"), (code, out.get("code")), out)

    def test_an_open_dependency_does_not_refuse_the_slot_the_branch_holds(self):
        self.store(dependency_phase="plans")
        first = self.resume(allow_open_deps=True, reason="stacked on purpose")[1]
        code, out = self.resume()
        self.assertEqual((0, first["path"], True), (code, out.get("path"), out.get("reused")), out)

    def test_the_slot_lock_names_the_id_and_the_record_is_not_written(self):
        with mock.patch.object(worktree, "_stamp_branch") as stamp:
            code, out = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(slots.parse_reason(out["lock"])["spec"], "7")
        self.assertEqual(out["branchRecord"],
                         {"ok": True, "unchanged": True,
                          "value": {"base": "main", "work": "plan/7-a"}})
        stamp.assert_not_called()

    def test_a_slot_that_already_holds_the_branch_stamps_the_missing_record(self):
        # The branch was cut before the spec existed: a slot holds it, and nothing records it.
        first = self.run_verb("acquire", branch="fix/8-late", base="main")[1]
        self.store(dependency_phase="archive", late="8")
        code, out = self.run_verb("acquire", branch="fix/8-late", base="main", spec="8")
        self.assertEqual((0, first["path"], True), (code, out.get("path"), out.get("reused")), out)
        record = {"base": "main", "work": "fix/8-late"}
        self.assertEqual(out["branchRecord"], {"ok": True, "value": record})
        self.assertEqual(slots.recorded_branch(self.main, "8"), record)

    def test_another_base_is_why_the_stamp_could_not_take_a_recorded_spec(self):
        self.assertFalse(worktree._stamp_branch("7", "release-x", "plan/7-a")["ok"])
        code, out = self.resume(base="release-x")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["branchRecord"]["value"]["base"], "main")

    def test_a_read_only_store_does_not_refuse_a_resume_that_writes_nothing(self):
        with mock.patch("quenching.specs.backends.base.transport_read_only", return_value=True):
            code, out = self.resume()
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
