"""The branch flow a repository declares under `shared.git`: trunk (no key, base and primary are one
branch) or integration (`integrationBranch` is the base, `releaseBranch` the primary).

Pure resolution first, from git facts already read; the command cases run `cq git base` against a
throwaway repository and a bare `origin`.
"""
from __future__ import annotations

import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.config import (GitFlowRefusal, declared_flow, infer_base_branch,
                                     infer_release_branch, resolve_flow)


def _cfg(**git) -> dict:
    return {"shared": {"git": git}}


class ResolveFlow(unittest.TestCase):
    def test_no_key_is_trunk_and_base_equals_primary(self):
        for origin_head, init_default, want in (("master", "x", "master"),
                                                (None, "trunk", "trunk"), (None, None, "main")):
            with self.subTest(origin_head=origin_head, init_default=init_default):
                self.assertEqual(resolve_flow({}, origin_head, init_default),
                                 {"flow": "trunk", "base": want, "releaseBranch": want})

    def test_release_branch_alone_pins_the_trunk(self):
        self.assertEqual(resolve_flow(_cfg(releaseBranch="main"), "develop", None),
                         {"flow": "trunk", "base": "main", "releaseBranch": "main"})

    def test_integration_is_the_base_ahead_of_origin_head(self):
        self.assertEqual(resolve_flow(_cfg(integrationBranch="develop"), "main", None),
                         {"flow": "integration", "base": "develop", "releaseBranch": "main"})

    def test_declared_release_is_never_inferred_from_origin_head(self):
        cfg = _cfg(integrationBranch="develop", releaseBranch="main")
        self.assertEqual(resolve_flow(cfg, "develop", "develop", integration_exists=True),
                         {"flow": "integration", "base": "develop", "releaseBranch": "main"})

    def test_primary_equal_to_integration_is_a_collision(self):
        for cfg, origin_head in ((_cfg(integrationBranch="develop"), "develop"),
                                 (_cfg(integrationBranch="main", releaseBranch="main"), None)):
            with self.subTest(cfg=cfg), self.assertRaises(GitFlowRefusal) as caught:
                resolve_flow(cfg, origin_head, None)
            self.assertEqual(caught.exception.err["code"], "git-flow-collision")
            self.assertEqual(caught.exception.err["exit"], 2)

    def test_integration_missing_on_origin_refuses_with_a_remedy(self):
        with self.assertRaises(GitFlowRefusal) as caught:
            resolve_flow(_cfg(integrationBranch="develop"), "main", None, integration_exists=False)
        err = caught.exception.err
        self.assertEqual((err["code"], err["exit"]), ("git-flow-branch-missing", 2))
        self.assertIn("origin/main:refs/heads/develop", err["remedy"])

    def test_unknown_existence_refuses_nothing(self):
        self.assertEqual(resolve_flow(_cfg(integrationBranch="develop"), "main", None, None)["base"],
                         "develop")

    def test_blank_or_non_string_values_are_undeclared(self):
        self.assertEqual(declared_flow(_cfg(integrationBranch="  ", releaseBranch=7)), (None, None))
        self.assertEqual(declared_flow({"shared": {"git": "develop"}}), (None, None))
        self.assertEqual(declared_flow({}), (None, None))

    def test_infer_helpers_read_the_same_resolution(self):
        cfg = _cfg(integrationBranch="develop", releaseBranch="main")
        self.assertEqual(infer_base_branch(cfg, None, None), "develop")
        self.assertEqual(infer_release_branch(cfg, None, None), "main")
        self.assertEqual(infer_release_branch({}, "master", None), "master")


if __name__ == "__main__":
    unittest.main()
