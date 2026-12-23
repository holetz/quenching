"""The branch flow a repository declares under `shared.git`: trunk (no key, base and primary are one
branch) or integration (`integrationBranch` is the base, `releaseBranch` the primary).

Pure resolution first, from git facts already read; the command cases run `cq git base` against a
throwaway repository and a bare `origin`.
"""
from __future__ import annotations

import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.config import (GitFlowRefusal, declared_flow, declared_generated,
                                     declared_promotion, infer_base_branch,
                                     infer_release_branch, resolve_flow, resolve_promotion)
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import fields
from quenching.specs.commands.output import Emitter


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


class ResolvePromotion(unittest.TestCase):
    """`shared.git.promotion`: `merge` unless declared `selective`, which needs the integration flow."""

    def test_absent_or_null_is_merge(self):
        for cfg in ({}, _cfg(), _cfg(promotion=None), _cfg(promotion=" merge ")):
            with self.subTest(cfg=cfg):
                self.assertEqual(declared_promotion(cfg), "merge")

    def test_selective_under_integration_resolves(self):
        cfg = _cfg(integrationBranch="develop", releaseBranch="main", promotion="selective")
        self.assertEqual(resolve_promotion(cfg, resolve_flow(cfg, None, None)), "selective")

    def test_selective_under_trunk_refuses(self):
        cfg = _cfg(promotion="selective")
        with self.assertRaises(GitFlowRefusal) as ctx:
            resolve_promotion(cfg, resolve_flow(cfg, "main", None))
        self.assertEqual(ctx.exception.err["code"], "git-promotion-needs-integration")
        self.assertEqual(ctx.exception.err["exit"], 2)

    def test_generated_and_regenerate(self):
        self.assertEqual(declared_generated({}), ([], None))
        self.assertEqual(declared_generated(_cfg(generated=["a/**", " ", 4], regenerate=" make ")),
                         (["a/**"], "make"))


CQ = str(pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq")


def _git(cwd: str, *argv: str) -> None:
    subprocess.run(["git", *argv], cwd=cwd, check=True, capture_output=True, text=True)


class GitBaseCommand(unittest.TestCase):
    """`cq git base --json` and the slot default, over a clone of a bare `origin`."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bare = os.path.join(tmp.name, "origin.git")
        seed = os.path.join(tmp.name, "seed")
        self.repo = os.path.join(tmp.name, "repo")
        _git(tmp.name, "init", "-q", "--bare", "-b", "main", bare)
        _git(tmp.name, "init", "-q", "-b", "main", seed)
        for key, value in (("user.email", "t@example.com"), ("user.name", "T")):
            _git(seed, "config", key, value)
        pathlib.Path(seed, "a.txt").write_text("x\n", encoding="utf-8")
        _git(seed, "add", "a.txt")
        _git(seed, "commit", "-q", "-m", "init")
        _git(seed, "push", "-q", bare, "main")
        _git(tmp.name, "clone", "-q", bare, self.repo)

    def _declare(self, **git) -> None:
        path = pathlib.Path(self.repo, ".agents", "quenching.json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"backend": "git", "shared": {"git": git}}), encoding="utf-8")

    def _base(self) -> tuple[int, dict]:
        proc = subprocess.run([sys.executable, CQ, "git", "base", "--json"], cwd=self.repo,
                              capture_output=True, text=True, encoding="utf-8")
        return proc.returncode, json.loads(proc.stdout)

    def test_trunk_reports_one_branch(self):
        code, out = self._base()
        self.assertEqual(code, 0)
        self.assertEqual((out["flow"], out["base"], out["releaseBranch"]), ("trunk", "main", "main"))

    def test_integration_reports_develop_and_the_primary(self):
        _git(self.repo, "push", "-q", "origin", "main:develop")
        _git(self.repo, "fetch", "-q", "origin")
        self._declare(integrationBranch="develop", releaseBranch="main")
        code, out = self._base()
        self.assertEqual(code, 0)
        self.assertEqual((out["flow"], out["base"], out["releaseBranch"]),
                         ("integration", "develop", "main"))
        from quenching.git.slots import _default_base
        self.assertEqual(_default_base(self.repo, "origin"), "develop")

    def test_integration_origin_lacks_is_exit_2(self):
        self._declare(integrationBranch="develop")
        code, out = self._base()
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-flow-branch-missing")

    def test_collision_is_exit_2(self):
        self._declare(integrationBranch="main")
        code, out = self._base()
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-flow-collision")

    def test_promotion_is_reported_merge_by_default(self):
        code, out = self._base()
        self.assertEqual((code, out["promotion"]), (0, "merge"))

    def test_selective_under_integration_is_reported(self):
        _git(self.repo, "push", "-q", "origin", "main:develop")
        _git(self.repo, "fetch", "-q", "origin")
        self._declare(integrationBranch="develop", releaseBranch="main", promotion="selective")
        code, out = self._base()
        self.assertEqual((code, out["promotion"]), (0, "selective"))

    def test_selective_under_trunk_is_exit_2(self):
        self._declare(promotion="selective")
        code, out = self._base()
        self.assertEqual(code, 2)
        self.assertEqual(out["code"], "git-promotion-needs-integration")

    def _record_work(self, work: str) -> tuple[int, dict]:
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: t\n---\n\n## Problem\n\nP.\n")
        args = SimpleNamespace(json=True, spec=str(max(backend.docs)), name="branch",
                               set=["base=develop", f"work={work}"], supersede=None)
        buf = io.StringIO()
        with mock.patch.object(fields, "open_backend", lambda _root: (backend, {})), \
                redirect_stdout(buf):
            code = fields.cmd_record(args, self.repo, Emitter())
        return code, json.loads(buf.getvalue())

    def test_record_branch_refuses_the_release_branch_as_work(self):
        _git(self.repo, "push", "-q", "origin", "main:develop")
        _git(self.repo, "fetch", "-q", "origin")
        self._declare(integrationBranch="develop", releaseBranch="main")
        code, out = self._record_work("main")
        self.assertEqual((code, out["code"], out["base"]),
                         (2, "sp-record-branch-release", "develop"))
        self.assertEqual(self._record_work("plan/1-x")[0], 0)

    def test_record_branch_on_the_trunk_accepts_main(self):
        self.assertEqual(self._record_work("main")[0], 0)


if __name__ == "__main__":
    unittest.main()
