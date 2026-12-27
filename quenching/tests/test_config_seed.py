"""Executable proofs for the `.claude/quenching.json` seed, `cq config init|check` and the doctor."""
from __future__ import annotations

import contextlib
import copy
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common import doctor
from quenching.config import main as config_main
from quenching.config import autonomy, host, schema, seed
from quenching.knowledge import config as knowledge_config
from quenching.session.commands import context as context_mod


class SeedDocument(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def test_seed_covers_every_default_tree(self):
        doc = seed.seed_document(str(self.repo))
        shared = doc["shared"]
        self.assertNotIn("codex", shared)
        self.assertEqual(autonomy.DEFAULTS, shared["autonomy"])
        self.assertEqual(context_mod.BUDGETS, shared["contextBudgets"])
        self.assertEqual({"warnAsError", "ignoreGlobs"}, set(shared["okfValidate"]))
        self.assertEqual({k for k, v in host.DEFAULTS.items() if v is not None},
                         set(shared["workHost"]))
        self.assertNotIn("chat", doc["specs"])   # the old portal's chat left (spec 2695)
        self.assertNotIn("backend", doc)         # the store is not a choice (spec 3131)
        self.assertIn("installed", shared["profiles"])

    def test_restated_defaults_equal_their_owners(self):
        self.assertEqual(knowledge_config.DEFAULTS, seed.OKF_VALIDATE)
        self.assertFalse(hasattr(seed, "CHAT"))

    def test_seed_loads_without_a_single_warning(self):
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "quenching.json").write_text(
            json.dumps(seed.seed_document(str(self.repo))))
        root = str(self.repo)
        self.assertEqual([], autonomy.coerce(seed.seed_document(root)["shared"]["autonomy"])[1])
        self.assertEqual([], host.load_settings(root)[1])
        for role in context_mod.BUDGETS:
            self.assertEqual(context_mod.BUDGETS[role], context_mod.effective_budgets(root)[role])

    def test_seed_is_a_copy_not_the_owner_dict(self):
        seed.seed_document(str(self.repo))["shared"]["autonomy"]["merge"] = "changed"
        self.assertNotEqual("changed", autonomy.DEFAULTS["merge"])

    def test_missing_keys_lists_exactly_the_deleted_leaves(self):
        doc = seed.seed_document(str(self.repo))
        self.assertEqual([], seed.missing_keys(doc, str(self.repo)))
        cut = copy.deepcopy(doc)
        del cut["shared"]["autonomy"]["merge"]
        del cut["specs"]["estimate"]
        self.assertEqual(["shared.autonomy.merge", "specs.estimate.writeOnly"],
                         seed.missing_keys(cut, str(self.repo)))

    def test_extra_keys_are_not_reported(self):
        doc = seed.seed_document(str(self.repo))
        doc["shared"]["autonomy"]["unknown"] = 1
        self.assertEqual([], seed.missing_keys(doc, str(self.repo)))


class InitAndCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.file = self.repo / ".agents" / "quenching.json"

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = config_main(["--root", str(self.repo), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_preview_writes_nothing(self):
        code, out, _ = self.run_cli("init", "--json")
        self.assertEqual(0, code)
        self.assertFalse(self.file.exists())
        self.assertFalse(json.loads(out)["written"])

    def test_write_creates_the_seed_and_check_is_clean(self):
        self.assertEqual(0, self.run_cli("init", "--write")[0])
        self.assertEqual(seed.seed_document(str(self.repo)), json.loads(self.file.read_text()))
        code, out, _ = self.run_cli("check", "--json")
        payload = json.loads(out)
        self.assertEqual((0, []), (code, payload["missing"]))
        self.assertEqual([], [r for r in payload["review"] if "proposal" in r])

    def test_init_refuses_an_existing_file(self):
        self.file.parent.mkdir()
        self.file.write_text("{}")
        code, _, err = self.run_cli("init", "--write")
        self.assertEqual(2, code)
        self.assertIn("already exists", err)
        self.assertEqual("{}", self.file.read_text())

    def test_init_refuses_when_the_legacy_file_exists(self):
        legacy = self.repo / ".claude" / "quenching.json"
        legacy.parent.mkdir()
        legacy.write_text("{}")
        code, _, err = self.run_cli("init", "--write")
        self.assertEqual(2, code)
        self.assertIn("already exists", err)
        self.assertFalse(self.file.exists())

    def test_check_names_the_deleted_leaf_with_exit_1(self):
        self.run_cli("init", "--write")
        doc = json.loads(self.file.read_text())
        del doc["shared"]["autonomy"]["maxLaunches"]
        self.file.write_text(json.dumps(doc))
        code, out, _ = self.run_cli("check", "--json")
        self.assertEqual((1, ["shared.autonomy.maxLaunches"]), (code, json.loads(out)["missing"]))

    def test_check_names_a_leaf_nothing_reads_with_exit_1(self):
        self.file.parent.mkdir()
        self.file.write_text(json.dumps({"backend": "git",
                                         "shared": {"autonomy": {"maxWorker": 8}}}))
        code, out, _ = self.run_cli("check", "--json")
        payload = json.loads(out)
        self.assertEqual((1, False, ["shared.autonomy.maxWorker"]),
                         (code, payload["ok"], payload["unknown"]))
        _, text, _ = self.run_cli("check")
        self.assertIn("shared.autonomy.maxWorker", text)

    def test_check_names_the_known_key_an_unknown_one_is_close_to(self):
        self.file.parent.mkdir()
        self.file.write_text(json.dumps({"backend": "git", "shared": {
            "autonomy": {"maxWorker": 8}, "worktreeSlot": {"max": 3}, "zzz": 1,
            "worktreeGuard": True, "git": {"integrationbranch": "develop"}}}))
        code, out, _ = self.run_cli("check", "--json")
        payload = json.loads(out)
        self.assertEqual(1, code)
        self.assertEqual({"shared.autonomy.maxWorker": "shared.autonomy.maxWorkers",
                          "shared.worktreeSlot.max": "shared.worktreeSlots.max",
                          "shared.git.integrationbranch": "shared.git.integrationBranch",
                          "shared.worktreeGuard": "shared.git.worktreeGuard"}, payload["near"])
        self.assertIn("shared.zzz", payload["unknown"])
        _, text, _ = self.run_cli("check")
        self.assertIn("shared.autonomy.maxWorkers?", text)

    def test_a_typo_in_two_segments_is_still_near(self):
        self.assertEqual({"shared.gti.protectBranchs": "shared.git.protectBranches"},
                         schema.near_keys(["shared.gti.protectBranchs", "shared.zzz.protectBranchs"]))

    def test_every_known_key_is_found_from_a_one_letter_typo(self):
        for key in schema.REGISTRY:
            head, _, last = key.rpartition(".")
            if head and len(last) > 3:
                typo = f"{head}.{last[:-1]}"
                if schema.scope_of(typo) is None:
                    self.assertIn(typo, schema.near_keys([typo]), key)

    def test_check_says_that_the_store_key_is_ignored_and_does_not_fail_over_it(self):
        self.run_cli("init", "--write")
        self.assertNotIn("ignored", json.loads(self.run_cli("check", "--json")[1]))
        self.file.write_text(json.dumps({"backend": "git", **json.loads(self.file.read_text())}))
        code, out, _ = self.run_cli("check", "--json")
        self.assertEqual((0, ["backend"]), (code, json.loads(out)["ignored"]))
        self.assertIn("changes nothing", self.run_cli("check")[1])

    def test_review_rows_leave_the_exit_code_alone(self):
        self.run_cli("init", "--write")
        document = json.loads(self.file.read_text())
        document["shared"]["portal"] = {"language": "pt-BR"}
        self.file.write_text(json.dumps(document))
        code, out, _ = self.run_cli("check", "--json")
        self.assertEqual((0, True), (code, json.loads(out)["ok"]))
        self.assertEqual(["shared.portal.language"],
                         [r["key"] for r in json.loads(out)["review"] if "proposal" in r])
        self.assertIn("shared.portal.language", self.run_cli("check")[1])

    def test_check_refuses_when_the_file_is_absent(self):
        self.assertEqual(2, self.run_cli("check")[0])


class DoctorReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name) / "repo"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def test_absent_file_is_reported_not_missing_keys(self):
        self.assertEqual({"present": False, "missing": []}, doctor.config_report(str(self.repo)))

    def test_missing_keys_are_named(self):
        (self.repo / ".claude").mkdir()
        (self.repo / ".claude" / "quenching.json").write_text(json.dumps({"shared": {}}))
        report = doctor.config_report(str(self.repo))
        self.assertTrue(report["present"])
        self.assertIn("shared.autonomy.merge", report["missing"])
        self.assertIn("missing", doctor._config_line(report))

    def test_a_module_without_the_seed_reports_nothing(self):
        with mock.patch.dict(sys.modules, {"quenching.config.seed": None}):
            self.assertIsNone(doctor.config_report(str(self.repo)))
        self.assertIsNone(doctor._config_line(None))

    def test_run_adds_the_block_to_the_json(self):
        out = io.StringIO()
        with mock.patch.object(doctor, "inspect_environment", return_value={
                "root": str(self.repo), "python": {"available": True, "version": "3.12.0",
                                                    "required": ">=3.11"},
                "backend": None, "profile": {"effective": []}, "requirements": [],
                "missing": []}), contextlib.redirect_stdout(out):
            self.assertEqual(0, doctor.run(True, str(self.repo)))
        self.assertEqual({"present": False, "missing": []}, json.loads(out.getvalue())["config"])


if __name__ == "__main__":
    unittest.main()
