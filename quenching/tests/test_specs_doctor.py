"""`cmd_doctor`'s `github` block — the diagnostic half of "an empty listing is two states".

THE ONE THING THIS FILE EXISTS TO PROVE is that `doctor` keeps completing. Its whole contract
is to reach the end and report; a listing that refuses at the read choke point must arrive
here as a finding, and the suspicion that cannot be proved must arrive as `warn` and never as
an error. Both ways of getting that wrong are invisible in ordinary use — the first turns
`doctor` itself into an exit-2 exactly when a human is asking what is wrong, and the second
fails conformant repositories over a state that is legitimate.

Self-contained: `open_github_backend` is patched to a stub, so no network, no `gh`, no
repository. The config is a real file in a temp directory, because the block is gated on the
declared backend and a stubbed `load_config` would stop proving that gate.
"""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import config as common_config
from quenching.specs import forecast, iterations
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.memory import MemoryBackend
from quenching.common.config import load_config as load_envelope, namespace
from quenching.specs.commands import doctor as doctor_mod
from quenching.specs.commands.doctor import cmd_doctor
from quenching.specs.commands.output import Emitter
from quenching.specs.config import load_config as load_specs_config
from quenching.ops import config as ops_config_module
from quenching.ops.config import load_ops_config
from quenching.proof import config as proof_config_module
from quenching.proof.config import load_proof_config
from quenching.git import base as git_config_module


class _StubBackend:
    """What `cmd_doctor` asks of the github backend, and nothing else: the specs it lists, the
    open-issue count that corroborates a zero, and the repository it names in the message."""

    repo = "owner/repo"

    def __init__(self, rows: list | None = None, raises: dict | None = None,
                 open_issues: int | None = None) -> None:
        self._rows = rows or []
        self._raises = raises
        self.open_issues = open_issues

    def list_specs(self, phase: str | None = None) -> list:
        if self._raises:
            raise BackendRefusal(self._raises)
        return self._rows


class GithubDoctorFindings(unittest.TestCase):

    def _findings(self, backend: _StubBackend, **cfg_overrides) -> tuple[list[dict], int]:
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".claude"))
            with open(os.path.join(tmp, ".claude", "quenching.json"), "w") as fh:
                json.dump({"backend": "github"}, fh)
            # The SPECS root, which under an external backend is a path that does not exist —
            # `find_repo_root` then resolves `.claude/` from its parent, exactly as it does
            # in a real repository on this backend.
            root = os.path.join(tmp, ".specs")
            buf = io.StringIO()
            cfg = {"backend": "github", "backendDeclared": True, "unknownBackend": None, "unknownKeys": [],
                   "legacyPath": None,
                   "unparseable": None, "unknownGitConventions": [],
                   "badGitConventions": [], **cfg_overrides}
            with mock.patch.object(doctor_mod, "open_github_backend",
                                   lambda _root: (backend, {})), \
                    mock.patch.object(doctor_mod, "load_config", return_value=cfg), \
                    contextlib.redirect_stdout(buf):
                code = cmd_doctor(argparse.Namespace(json=True), root, Emitter())
        self.deprecation = [f for f in json.loads(buf.getvalue())["findings"]
                            if f["code"] == "sp-backend-deprecated"]
        return [f for f in json.loads(buf.getvalue())["findings"]
                if f["code"] != "sp-backend-deprecated"], code

    def test_a_tracker_backend_is_flagged_deprecated_with_the_migration_remedy(self):
        self._findings(_StubBackend(rows=[], open_issues=0))
        self.assertEqual(1, len(self.deprecation))
        self.assertEqual("warn", self.deprecation[0]["severity"])
        self.assertIn("migrate --to git", self.deprecation[0]["remedy"])

    def test_a_backend_inferred_from_the_remote_says_so_and_asks_for_a_declaration(self):
        self._findings(_StubBackend(rows=[], open_issues=0), present=False,
                        backendDeclared=False)
        self.assertEqual(1, len(self.deprecation))
        self.assertIn("inferred", self.deprecation[0]["message"])
        self.assertIn("no config declares it", self.deprecation[0]["message"])
        self.assertIn("backend: git", self.deprecation[0]["remedy"])
        self.assertIn("migrate --to git", self.deprecation[0]["remedy"])

    def test_a_declared_tracker_backend_is_not_called_inferred(self):
        self._findings(_StubBackend(rows=[], open_issues=0), present=True)
        self.assertNotIn("inferred", self.deprecation[0]["message"])

    def test_zero_specs_with_open_issues_is_a_warn_and_names_the_number(self):
        findings, code = self._findings(_StubBackend(rows=[], open_issues=38))
        suspect = [f for f in findings if f["code"] == "sp-gh-listing-suspect"]
        self.assertEqual(len(suspect), 1)
        self.assertEqual(suspect[0]["severity"], "warn")
        self.assertIn("38 open issue(s)", suspect[0]["message"])
        self.assertTrue(suspect[0]["remedy"])
        self.assertEqual(code, 0, "a suspicion that cannot be proved must not fail the "
                                  "diagnostic — warn is the whole severity decision")

    def test_zero_specs_with_no_open_issues_is_not_a_finding(self):
        # Nothing corroborates the zero, so there is nothing to say. A finding here would
        # fire on every repository that has not adopted the front yet.
        findings, _ = self._findings(_StubBackend(rows=[], open_issues=0))
        self.assertEqual([f["code"] for f in findings], [])

    def test_a_front_that_read_specs_is_never_reported_suspect(self):
        findings, _ = self._findings(_StubBackend(rows=[{"slug": "alpha"}], open_issues=38))
        self.assertEqual([f["code"] for f in findings], [])

    def test_a_refusing_listing_becomes_a_finding_and_the_diagnostic_still_completes(self):
        # The exact evidence that is an exit-2 at the read choke point. Here it is a `warn`
        # and `cmd_doctor` returns, which is the difference between a diagnostic and a read.
        refusal = {"code": "sp-gh-empty-listing", "exit": 2,
                   "message": "the listing came back with zero pages",
                   "remedy": "re-run the command"}
        findings, code = self._findings(_StubBackend(raises=refusal))
        self.assertEqual([f["code"] for f in findings], ["sp-gh-empty-listing"])
        self.assertEqual(findings[0]["severity"], "warn")
        self.assertEqual(code, 0)

    def test_a_refusal_with_no_remedy_of_its_own_still_gets_one(self):
        # `gh_refusal`'s three classifications carry no `remedy` key, and they reach this
        # block too — a KeyError here would crash the command it is meant to keep alive.
        findings, code = self._findings(_StubBackend(
            raises={"code": "sp-gh-api-error", "exit": 2, "message": "gh said: HTTP 503"}))
        self.assertTrue(findings[0]["remedy"])
        self.assertEqual(code, 0)


class ConfigMigrationMatrix(unittest.TestCase):
    """Every pre-envelope shape refuses before a front can interpret a flat declaration."""

    def _write(self, document: dict) -> str:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = directory.name
        os.makedirs(os.path.join(root, ".claude"))
        with open(os.path.join(root, ".claude", "quenching.json"), "w") as handle:
            json.dump(document, handle)
        return root

    def test_pure_flat_configuration_names_every_key_and_destination(self):
        root = self._write({"opsRoot": "scripts", "proofRoot": "tests"})
        envelope = load_envelope(root, detect_provider_info=False)

        refusal = envelope["migrationRefusal"]
        self.assertEqual(refusal["code"], "sp-config-unscoped")
        self.assertEqual(refusal["exit"], 2)
        self.assertEqual(refusal["shape"], "flat")
        self.assertEqual(refusal["keys"], ["opsRoot", "proofRoot"])
        self.assertEqual(refusal["destinations"], [
            {"key": "opsRoot", "namespace": "ops"},
            {"key": "proofRoot", "namespace": "proof"},
        ])
        self.assertIn("`opsRoot` → `ops`", refusal["message"])
        self.assertIn("`proofRoot` → `proof`", refusal["message"])
        self.assertIn("move every listed key", refusal["remedy"])

    def test_mixed_configuration_refuses_and_does_not_merge_the_two_shapes(self):
        root = self._write({
            "ops": {"opsRoot": "scripts", "router": "pyproject.toml"},
            "opsRoot": "old-scripts",
        })
        envelope = load_envelope(root, detect_provider_info=False)
        self.assertEqual(envelope["migrationRefusal"]["shape"], "mixed")
        self.assertEqual(envelope["migrationRefusal"]["keys"], ["opsRoot"])
        self.assertEqual(envelope["ops"]["opsRoot"], "scripts")

        config, error = load_ops_config(root)
        self.assertIsNone(config)
        self.assertEqual(error["code"], "sp-config-unscoped")
        self.assertEqual(error["exit"], 2)

    def test_retired_fanout_key_is_ignored_without_cross_front_leakage(self):
        root = self._write({
            "backend": "github",
            "shared": {"worktreeSetup": "make setup"},
            "specs": {"fanoutMinComplexity": "low"},
            "ops": {"opsRoot": "scripts", "router": "pyproject.toml"},
            "proof": {"proofRoot": "tests", "measuredRoots": ["src"]},
        })
        envelope = load_envelope(root, detect_provider_info=False)
        self.assertIsNone(envelope["migrationRefusal"])
        self.assertEqual(envelope["unknownNamespaces"], [])

        specs = load_specs_config(root, detect_provider_info=False)
        # Retired: no executor selection consumes this declaration, so it must not become a
        # silently active specs setting merely because it remains in an old target config.
        self.assertNotIn("fanoutMinComplexity", specs)
        self.assertEqual(specs["worktreeSetup"], "make setup")
        self.assertNotIn("opsRoot", specs)
        self.assertNotIn("proofRoot", specs)
        self.assertNotIn("gitConventions", specs)

        ops, ops_error = load_ops_config(root)
        self.assertEqual(ops_error, {})
        self.assertEqual(ops["declaredOpsRoot"], "scripts")

        proof, proof_error = load_proof_config(root)
        self.assertEqual(proof_error, {})
        self.assertEqual(proof["declaredProofRoot"], "tests")

    def test_specs_adapter_carries_flat_migration_refusal_without_using_the_legacy_value(self):
        root = self._write({"specsBranch": "legacy"})
        specs = load_specs_config(root, detect_provider_info=False)
        self.assertNotIn("specsBranch", specs)
        self.assertEqual(specs["migrationRefusal"]["code"], "sp-config-unscoped")
        self.assertEqual(specs["migrationRefusal"]["exit"], 2)

    def test_ops_proof_and_git_import_common_configuration_not_specs_configuration(self):
        for module in (ops_config_module, proof_config_module, git_config_module):
            with self.subTest(module=module.__name__):
                source = Path(module.__file__).read_text(encoding="utf-8")
                self.assertIn("quenching.common.config", source)
                self.assertNotIn("quenching.specs.config", source)

    def test_unknown_namespace_is_reported_without_being_treated_as_a_front_declaration(self):
        root = self._write({"experimental": {"opsRoot": "scripts"}})
        envelope = load_envelope(root, detect_provider_info=False)
        self.assertEqual(envelope["unknownNamespaces"], ["experimental"])
        self.assertEqual(envelope["migrationRefusal"], None)
        config, error = load_ops_config(root)
        self.assertIsNone(config)
        self.assertEqual(error["code"], "op-config-missing")

    def test_invalid_namespace_shape_is_not_a_flat_fallback(self):
        root = self._write({"ops": ["scripts", "pyproject.toml"]})
        envelope = load_envelope(root, detect_provider_info=False)
        self.assertEqual(envelope["invalidNamespaces"], ["ops"])
        self.assertEqual(envelope["migrationRefusal"], None)
        config, error = load_ops_config(root)
        self.assertIsNone(config)
        self.assertEqual(error["code"], "op-config-missing")

    def test_non_text_registry_is_refused_and_absent_keeps_the_default(self):
        ops = {"opsRoot": "scripts", "router": "pyproject.toml"}
        config, error = load_ops_config(self._write({"ops": {**ops, "registry": ["a.md"]}}))
        self.assertIsNone(config)
        self.assertEqual((error["code"], error["exit"], error["invalid"]),
                         ("op-config-invalid", 2, ["registry"]))

        for extra in ({}, {"registry": None}):
            with self.subTest(extra=extra):
                config, error = load_ops_config(self._write({"ops": {**ops, **extra}}))
                self.assertEqual(error, {})
                self.assertEqual(Path(config["registry"]), Path(config["opsRoot"]) / "README.md")

    def test_proof_adapter_returns_the_same_exit_two_migration_refusal(self):
        root = self._write({"proofRoot": "tests"})
        config, error = load_proof_config(root)
        self.assertIsNone(config)
        self.assertEqual(error["code"], "sp-config-unscoped")
        self.assertEqual(error["exit"], 2)

    def test_namespace_accessor_never_falls_back_to_a_flat_key(self):
        self.assertEqual(namespace({"proofRoot": "tests"}, "proof"), {})
        self.assertEqual(namespace({"namespaces": {"proof": {"proofRoot": "tests"}}},
                                   "proof"), {"proofRoot": "tests"})


class FirstUseConfig(unittest.TestCase):
    def _root(self) -> str:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = directory.name
        os.makedirs(os.path.join(root, "docs"))
        os.makedirs(os.path.join(root, ".claude", "commands"))
        Path(root, ".claude", "commands", "example.md").write_text("# command\n", encoding="utf-8")
        Path(root, "pyproject.toml").write_text("[project]\nname = 'target'\n", encoding="utf-8")
        return root

    def test_setup_preview_detects_backend_and_only_signalled_fronts(self):
        root = self._root()
        with mock.patch.object(common_config, "find_repo_root", return_value=root), \
                mock.patch.object(common_config, "detect_provider",
                                  return_value=("github", "github.com")):
            plan, error = common_config.prepare_minimal_config(root)
        self.assertEqual({}, error)
        self.assertEqual("github", plan["backend"])
        self.assertEqual(["knowledge", "specs", "components", "toolchain"], plan["profile"])
        self.assertFalse(os.path.exists(os.path.join(root, ".claude", "quenching.json")))

    def test_confirmed_setup_writes_namespaced_json_and_second_setup_refuses(self):
        root = self._root()
        with mock.patch.object(common_config, "find_repo_root", return_value=root), \
                mock.patch.object(common_config, "detect_provider",
                                  return_value=("github", "github.com")):
            written, error = common_config.write_minimal_config(root)
            again, refusal = common_config.write_minimal_config(root)
        self.assertEqual({}, error)
        self.assertTrue(written["written"])
        self.assertIsNone(again)
        self.assertEqual("cq-config-present", refusal["code"])
        document = json.loads(Path(written["path"]).read_text(encoding="utf-8"))
        self.assertEqual("github", document["backend"])
        self.assertEqual(written["profile"], document["shared"]["profiles"]["installed"])

    def test_setup_refuses_without_a_detectable_provider(self):
        root = self._root()
        with mock.patch.object(common_config, "find_repo_root", return_value=root), \
                mock.patch.object(common_config, "detect_provider", return_value=(None, None)):
            plan, error = common_config.prepare_minimal_config(root)
        self.assertIsNone(plan)
        self.assertEqual("cq-setup-provider-missing", error["code"])


class InferredBackendWarning(unittest.TestCase):
    """The real `load_config`, not a mock: the warning must say `inferred` whenever the file
    does not declare `backend`, not only when the file is missing."""

    def _deprecated(self, document: dict) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".claude"))
            Path(tmp, ".claude", "quenching.json").write_text(json.dumps(document),
                                                              encoding="utf-8")
            buf = io.StringIO()
            with mock.patch.object(common_config, "detect_provider",
                                   return_value=("github", "github.com")), \
                    mock.patch.object(doctor_mod, "open_github_backend",
                                      lambda _root: (_StubBackend(rows=[], open_issues=0), {})), \
                    contextlib.redirect_stdout(buf):
                cmd_doctor(argparse.Namespace(json=True), os.path.join(tmp, ".specs"), Emitter())
        found = [f for f in json.loads(buf.getvalue())["findings"]
                 if f["code"] == "sp-backend-deprecated"]
        self.assertEqual(1, len(found))
        return found[0]

    def test_a_config_without_the_backend_key_is_flagged_as_inferred(self):
        finding = self._deprecated({"specs": {}})
        self.assertIn("inferred", finding["message"])
        self.assertIn("backend: git", finding["remedy"])

    def test_a_config_declaring_the_backend_is_not_flagged_as_inferred(self):
        finding = self._deprecated({"backend": "github"})
        self.assertNotIn("inferred", finding["message"])


class UnknownLeafWarning(unittest.TestCase):
    """A leaf inside a known namespace that nothing reads is a warning, never silence."""

    def test_a_backend_under_specs_is_named_and_the_workspace_no_longer_conforms(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".claude"))
            Path(tmp, ".claude", "quenching.json").write_text(
                json.dumps({"specs": {"backend": "git"}}), encoding="utf-8")
            buf = io.StringIO()
            with mock.patch.object(common_config, "detect_provider",
                                   return_value=("github", "github.com")), \
                    mock.patch.object(doctor_mod, "open_github_backend",
                                      lambda _root: (_StubBackend(rows=[], open_issues=0), {})), \
                    contextlib.redirect_stdout(buf):
                cmd_doctor(argparse.Namespace(json=True), os.path.join(tmp, ".specs"), Emitter())
        found = [f for f in json.loads(buf.getvalue())["findings"]
                 if f["code"] == "sp-config-unknown-leaf"]
        self.assertEqual([("warn", "specs.backend")],
                         [(f["severity"], f["key"]) for f in found])


class IntegrationOverAge(unittest.TestCase):
    """Spec 2700: the doctor warns per spec past `specs.release.maxAgeDays`, reads the store only
    when the key is declared, and never turns a bad shape into an exit."""

    def findings(self, release: dict, backend=None) -> list[dict]:
        cfg = {"unparseable": None, "flow": dict(forecast.FLOW)}
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, ".agents"))
            with open(os.path.join(tmp, ".agents", "quenching.json"), "w") as fh:
                json.dump({"backend": "git", "specs": {"release": release}}, fh)
            with mock.patch.object(doctor_mod, "open_backend",
                                   return_value=(backend, {})) as opened, \
                    mock.patch.object(iterations, "today", return_value="2026-12-22"):
                found = doctor_mod._integration_findings(tmp, cfg)
        self.opened = opened.called
        return found

    @staticmethod
    def doc(title: str, day: str, extra: str = "") -> str:
        return (f"---\ntitle: {title}\ndate: 2026-09-01\noutcome: done\n"
                f"reviewed: {{date: {day}}}\n{extra}---\n\n# {title}\n\n## Problem\n\nx\n")

    def test_one_warning_per_spec_with_the_three_ways_out(self):
        backend = MemoryBackend()
        backend.create_spec("archive", self.doc("base", "2026-10-01",
                                                "released: {date: 2026-10-02}\n"))
        backend.create_spec("archive", self.doc("old", "2026-11-02"))
        old = max(backend.docs)
        backend.create_spec("archive", self.doc("new", "2026-12-20"))
        found = self.findings({"maxAgeDays": 45}, backend)
        self.assertEqual([("sp-integration-over-age", "warn", str(old), 50)],
                         [(f["code"], f["severity"], f["path"], f["waitDays"]) for f in found])
        for way in ("decision=include", f"/quenching-git revert spec:{old}", "decision=defer",
                    "until="):
            self.assertIn(way, found[0]["remedy"])

    def test_undeclared_opens_no_store(self):
        self.assertEqual([], self.findings({"cadence": {"days": 7, "anchor": "2026-12-01"}}))
        self.assertFalse(self.opened)

    def test_a_bad_shape_is_a_warning(self):
        self.assertEqual([("sp-selective-config-invalid", "warn")],
                         [(f["code"], f["severity"]) for f in self.findings({"maxAgeDays": 0})])

    def test_a_store_that_cannot_be_read_is_a_warning(self):
        broken = _StubBackend(raises={"code": "sp-x", "message": "no store", "exit": 2})
        self.assertEqual(["sp-x"], [f["code"] for f in self.findings({"maxAgeDays": 9}, broken)])


if __name__ == "__main__":
    unittest.main()
