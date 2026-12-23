"""`cq git worktree acquire --spec` refuses a spec whose `dependsOn` is not yet in `archive`, and
`--allow-open-deps --reason` lets it through with the reason in the payload."""
from __future__ import annotations

import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.git import slots

from test_git_worktree_slots import SlotRepo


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


if __name__ == "__main__":
    unittest.main()
