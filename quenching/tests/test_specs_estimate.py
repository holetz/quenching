"""Reading estimates retain repetition boundaries, coverage gaps and budget uncertainty."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import _paths  # noqa: F401
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.cli import build_parser
from quenching.specs.commands.estimate import (EXECUTE_BODY, EXECUTOR_FIXED_TOKENS,
                                               SMALL_TIER_CEILING, _shipped_execute_body,
                                               cmd_estimate, estimate_build, estimate_task)
from quenching.specs.commands.output import Emitter


def link_dir(link, target):
    """A directory link the test may create: a junction on Windows, where a symlink needs a
    privilege an ordinary account lacks; `realpath` resolves both."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


class DeclaredReading(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.preamble = self.root / "execute.md"
        self.preamble.write_bytes(b"p" * 20)
        (self.root / "a.py").write_bytes(b"a" * 400)
        standard = self.root / "docs/standards/agents/communication.md"
        standard.parent.mkdir(parents=True)
        standard.write_bytes(b"s" * 80)

    def info(self, tasks, impact=""):
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: Estimate\ndate: 2026-10-14\n---\n"
                            f"\n## Impact\n{impact}\n\n## Tasks\n{tasks}\n")
        return backend.read_spec(1)[0]

    def estimate(self, tasks, impact="", **kwargs):
        return estimate_build(self.info(tasks, impact), self.root, preamble=self.preamble, **kwargs)

    def test_deduplicates_in_a_section_but_counts_each_new_section(self):
        one = self.estimate("### 1. One\n- [ ] 1.1 First\n      files: a.py\n")
        many = self.estimate("### 1. One\n- [ ] 1.1 First\n      files: a.py, ./a.py\n"
                             "- [ ] 1.2 Second\n      files: a.py\n"
                             "### 2. Two\n- [ ] 2.1 Third\n      files: a.py\n")
        self.assertEqual(2, len(many["sections"]))
        self.assertEqual([1, 1], [len(s["files"]) for s in many["sections"]])
        self.assertEqual([2, 1], [s["taskCount"] for s in many["sections"]])
        self.assertEqual(many["maxSectionTokens"] * 2, many["totalReadTokens"])
        self.assertGreater(many["maxSectionTokens"], one["maxSectionTokens"])

    def test_charges_each_declared_impact_standard_and_no_other_section_path(self):
        result = self.estimate("- [ ] 1.1 Task\n      files: a.py\n",
                               "- /docs/standards/agents/communication.md §Only a slice\n"
                               "- /docs/standards/agents/communication.md\n"
                               "<!-- /docs/standards/agents/ephemeral-writes.md -->")
        self.assertEqual(["/docs/standards/agents/communication.md"], result["standards"])
        self.assertEqual(["a.py", "docs/standards/agents/communication.md"],
                         [r["path"] for r in result["sections"][0]["files"]])
        self.assertTrue(result["complete"])

    def test_names_the_three_largest_contributors_of_a_section(self):
        (self.root / "b.py").write_bytes(b"b" * 800)
        result = self.estimate("- [ ] 1.1 Task\n      files: a.py, b.py\n")
        top = result["sections"][0]["topContributors"]
        self.assertEqual(3, len(top))
        self.assertEqual(["b.py", "a.py"], [c["source"] for c in top[:2]])
        self.assertEqual([200, 100], [c["tokens"] for c in top[:2]])

    def test_deploy_manifests_do_not_weigh_in_the_estimate(self):
        (self.root / ".agents").mkdir()
        (self.root / ".agents/.quenching-deploy.json").write_bytes(b"d" * 4000)
        (self.root / ".claude/skills").mkdir(parents=True)
        (self.root / ".claude/skills/.generated-files.json").write_bytes(b"{}" + b" " * 4000)
        result = self.estimate("- [ ] 1.1 Task\n      files: a.py, .agents/.quenching-deploy.json, "
                               ".claude/skills/.generated-files.json\n")
        rows = {r["path"]: r for r in result["sections"][0]["files"]}
        self.assertEqual("generated mirror", rows[".agents/.quenching-deploy.json"]["writeOnly"])
        self.assertEqual("generated mirror", rows[".claude/skills/.generated-files.json"]["writeOnly"])
        self.assertEqual(["a.py"], [c["source"] for c in result["sections"][0]["topContributors"]
                                    if c["source"].endswith(".json") or c["source"] == "a.py"])

    def test_missing_new_files_and_undeclared_tasks_are_never_free_evidence(self):
        result = self.estimate("- [ ] 1.1 Task\n      files: missing.py (new)\n- [ ] 1.2 No files\n")
        row = result["sections"][0]
        self.assertFalse(result["complete"])
        self.assertEqual(2, len(row["unresolved"]))
        self.assertIsNone(row["files"][0]["bytes"])
        self.assertGreater(row["estimatedTokens"], 0)

    def test_generated_mirror_keeps_size_but_adds_no_reading_tokens(self):
        mirror = self.root / "integrations/quenching-specs/big.py"
        mirror.parent.mkdir(parents=True)
        mirror.write_bytes(b"x" * 4000)
        (mirror.parent / ".generated-from.json").write_text("{}")
        task = "- [ ] 1.1 Task\n      files: a.py\n"
        baseline = self.estimate(task)["sections"][0]
        info = self.info(task)
        info["tasks"][0]["files"].append("integrations/quenching-specs/big.py")
        row = estimate_build(info, self.root, preamble=self.preamble)["sections"][0]
        self.assertEqual(baseline["estimatedTokens"], row["estimatedTokens"])
        self.assertEqual(baseline["bytes"], row["bytes"])
        self.assertEqual({"path": "integrations/quenching-specs/big.py", "bytes": 4000,
                          "writeOnly": "generated mirror"}, row["files"][1])
        self.assertEqual([], row["unresolved"])

    def test_missing_generated_mirror_is_not_unresolved(self):
        generated = self.root / "integrations/quenching-specs"
        generated.mkdir(parents=True)
        (generated / ".generated-files.json").write_text("{}")
        for suffix in ("", " (new)"):
            with self.subTest(suffix=suffix):
                row = self.estimate("- [ ] 1.1 Task\n      files: "
                                    f"integrations/quenching-specs/nested/missing.py{suffix}\n")["sections"][0]
                self.assertEqual("generated mirror", row["files"][0]["writeOnly"])
                self.assertIsNone(row["files"][0]["bytes"])
                self.assertEqual([], row["unresolved"])
                self.assertTrue(row["complete"])

    def test_authored_file_under_generated_directory_is_counted(self):
        authored = self.root / "integrations/quenching-specs/big.py"
        authored.parent.mkdir(parents=True)
        authored.write_bytes(b"x" * 4000)
        (authored.parent / ".generated-from.json").write_text("{}")
        manifest = self.root / "quenching/assets/modules.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"modules": [{"path": "integrations/quenching-specs",
                                                     "authored": ["big.py"]}]}))
        result = self.estimate("- [ ] 1.1 Task\n      files: integrations/quenching-specs/big.py\n")
        row = result["sections"][0]
        self.assertEqual([{"path": "integrations/quenching-specs/big.py", "bytes": 4000}], row["files"])
        self.assertEqual(20 + result["specBuildBytes"] + 4000, row["bytes"])
        self.assertEqual([], row["unresolved"])

    def test_normal_file_is_counted(self):
        result = self.estimate("- [ ] 1.1 Task\n      files: a.py\n")
        row = result["sections"][0]
        self.assertEqual([{"path": "a.py", "bytes": 400}], row["files"])
        self.assertEqual(20 + result["specBuildBytes"] + 400, row["bytes"])
        self.assertEqual([], row["unresolved"])

    def test_impact_standard_is_counted_even_when_also_declared_under_generated_dir(self):
        (self.root / "docs" / ".generated-from.json").write_text("{}")
        standard = "docs/standards/agents/communication.md"
        result = self.estimate(f"- [ ] 1.1 Task\n      files: {standard}\n", f"- /{standard}\n")
        row = result["sections"][0]
        self.assertEqual([{"path": standard, "bytes": 80}], row["files"])
        self.assertEqual(20 + result["specBuildBytes"] + 80, row["bytes"])

    def test_invalid_module_manifest_does_not_prevent_mirror_detection(self):
        generated = self.root / "integrations/quenching-specs"
        generated.mkdir(parents=True)
        (generated / ".generated-from.json").write_text("{}")
        manifest = self.root / "quenching/assets/modules.json"
        manifest.parent.mkdir(parents=True)
        for contents in ("{invalid", "[]", '{"modules": null}'):
            with self.subTest(contents=contents):
                manifest.write_text(contents)
                row = self.estimate("- [ ] 1.1 Task\n      files: "
                                    "integrations/quenching-specs/missing.py\n")["sections"][0]
                self.assertEqual("generated mirror", row["files"][0]["writeOnly"])
                self.assertEqual([], row["unresolved"])

    def test_root_marker_and_invalid_paths_do_not_make_mirrors(self):
        (self.root / ".generated-from.json").write_text("{}")
        link_dir(self.root / "escape", self.root.parent)
        result = self.estimate("- [ ] 1.1 Task\n      files: a.py, ../outside, /absolute, "
                               "escape/outside, a.py (comment)\n")
        row = result["sections"][0]
        self.assertEqual(4, len(row["unresolved"]))
        self.assertTrue(all("writeOnly" not in file for file in row["files"]))

    def test_nearest_generated_directory_controls_authored_exception(self):
        nested = self.root / "integrations/quenching-specs/nested"
        nested.mkdir(parents=True)
        (nested / ".generated-files.json").write_text("{}")
        (nested.parent / ".generated-from.json").write_text("{}")
        (nested / "big.py").write_bytes(b"x" * 4000)
        manifest = self.root / "quenching/assets/modules.json"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({"modules": [{"path": "integrations/quenching-specs",
                                                     "authored": ["nested/big.py"]}]}))
        row = self.estimate("- [ ] 1.1 Task\n      files: "
                            "integrations/quenching-specs/nested/big.py\n")["sections"][0]
        self.assertEqual("generated mirror", row["files"][0]["writeOnly"])

    def test_declared_exact_and_glob_paths_keep_size_but_add_no_reading_tokens(self):
        (self.root / "bundle/catalogs").mkdir(parents=True)
        (self.root / "bundle/catalogs/tasks_manifest.json").write_bytes(b"m" * 4000)
        (self.root / "bundle/registry").mkdir(parents=True)
        (self.root / "bundle/registry/columns.yml").write_bytes(b"c" * 3000)
        task = ("- [ ] 1.1 Task\n      files: a.py, bundle/catalogs/tasks_manifest.json, "
                "bundle/registry/columns.yml\n")
        result = self.estimate(task, write_only=["bundle/catalogs/tasks_manifest.json",
                                                 "bundle/registry/*.yml"])
        row = result["sections"][0]
        self.assertEqual(20 + result["specBuildBytes"] + 400, row["bytes"])
        self.assertEqual([{"path": "a.py", "bytes": 400},
                          {"path": "bundle/catalogs/tasks_manifest.json", "bytes": 4000,
                           "writeOnly": "declared by repo"},
                          {"path": "bundle/registry/columns.yml", "bytes": 3000,
                           "writeOnly": "declared by repo"}], row["files"])
        self.assertEqual([], row["unresolved"])

    def test_declared_missing_path_is_not_unresolved(self):
        for suffix in ("", " (new)"):
            with self.subTest(suffix=suffix):
                row = self.estimate(f"- [ ] 1.1 Task\n      files: out/gen.json{suffix}\n",
                                    write_only=["out/*"])["sections"][0]
                self.assertEqual("declared by repo", row["files"][0]["writeOnly"])
                self.assertEqual([], row["unresolved"])
                self.assertTrue(row["complete"])

    def test_declared_path_wins_over_generated_mirror(self):
        generated = self.root / "integrations/quenching-specs"
        generated.mkdir(parents=True)
        (generated / ".generated-from.json").write_text("{}")
        row = self.estimate("- [ ] 1.1 Task\n      files: integrations/quenching-specs/x.py\n",
                            write_only=["integrations/**"])["sections"][0]
        self.assertEqual("declared by repo", row["files"][0]["writeOnly"])

    def test_impact_standard_is_counted_even_when_declared(self):
        standard = "docs/standards/agents/communication.md"
        result = self.estimate(f"- [ ] 1.1 Task\n      files: {standard}\n", f"- /{standard}\n",
                               write_only=["docs/*"])
        row = result["sections"][0]
        self.assertEqual([{"path": standard, "bytes": 80}], row["files"])
        self.assertEqual(20 + result["specBuildBytes"] + 80, row["bytes"])

    def test_without_declaration_the_result_is_unchanged(self):
        task = "- [ ] 1.1 Task\n      files: a.py, missing.py\n"
        self.assertEqual(self.estimate(task), self.estimate(task, write_only=[]))

    def test_cli_reads_the_declaration_and_warns_on_an_invalid_value(self):
        (self.root / "big.json").write_bytes(b"b" * 4000)
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: Estimate\ndate: 2026-10-14\n---\n"
                            "\n## Tasks\n- [ ] 1.1 Task\n      files: big.json\n")
        config = self.root / ".agents/quenching.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        args = argparse.Namespace(spec="1", json=True, worker_budget=100000, task=None)
        for value, expected in ((["big.json"], "declared by repo"), ("big.json", None)):
            with self.subTest(value=value):
                config.write_text(json.dumps({"specs": {"estimate": {"writeOnly": value}}}))
                stdout, stderr = io.StringIO(), io.StringIO()
                with patch("quenching.specs.commands.estimate.open_backend",
                           return_value=(backend, None)), \
                        contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                    self.assertEqual(0, cmd_estimate(args, str(self.root), Emitter()))
                files = json.loads(stdout.getvalue())["sections"][0]["files"]
                self.assertEqual(expected, files[0].get("writeOnly"))
                self.assertEqual(expected is None, "specs.estimate.writeOnly" in stderr.getvalue())

    def test_empty_spec_and_unavailable_preamble_are_incomplete(self):
        self.assertFalse(self.estimate("- none — no tasks")["complete"])
        self.preamble.unlink()
        result = self.estimate("- [ ] 1.1 Task\n      files: a.py\n")
        self.assertFalse(result["complete"])
        self.assertFalse(result["preamble"]["available"])

    def test_escape_absolute_path_directory_annotation_and_symlink_are_unresolved(self):
        link_dir(self.root / "escape", self.root.parent)
        result = self.estimate("- [ ] 1.1 Task\n      files: ../outside, /absolute, escape/outside, "
                               "docs, a.py (comment)\n")
        self.assertEqual(5, len(result["sections"][0]["unresolved"]))
        self.assertFalse(result["complete"])

    def test_unicode_size_uses_utf8_bytes_and_rounds_up(self):
        (self.root / "a.py").write_text("ééé", encoding="utf-8")
        result = self.estimate("- [ ] 1.1 Task\n      files: a.py\n")
        self.assertEqual(6, result["sections"][0]["files"][0]["bytes"])
        row = result["sections"][0]
        self.assertEqual((row["bytes"] + 3) // 4, row["estimatedTokens"])

    def test_budget_boundary_is_a_known_reading_signal_never_a_fit_verdict(self):
        task = "- [ ] 1.1 Task\n      files: a.py\n"
        count = self.estimate(task)["maxSectionTokens"]
        self.assertFalse(self.estimate(task, budget=count)["overBudget"])
        self.assertTrue(self.estimate(task, budget=count - 1)["overBudget"])
        result = self.estimate(task)
        self.assertEqual(200000, result["workerBudgetTokens"])
        self.assertNotIn("fits", result)
        self.assertIn("never proves", result["uncertainty"])
        self.assertIn("iteration count", result["excluded"])

    def test_task_states_do_not_change_the_original_loading_estimate(self):
        open_task = self.estimate("- [ ] 1.1 Task\n      files: a.py\n")
        done_task = self.estimate("- [x] 1.1 Task\n      files: a.py\n")
        self.assertEqual(open_task["maxSectionTokens"], done_task["maxSectionTokens"])


class SmallTierProjection(unittest.TestCase):
    setUp = DeclaredReading.setUp
    info = DeclaredReading.info
    VERIFY = "      verify: python3 -m unittest discover -s tests -p test_a.py\n"

    def project(self, tasks, task_id="1.1", **kwargs):
        return estimate_task(self.info(tasks), task_id, self.root, **kwargs)

    def mirror(self, size):
        path = self.root / "integrations/quenching-specs/big.py"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"x" * size)
        (path.parent / ".generated-from.json").write_text("{}")
        return "integrations/quenching-specs/big.py"

    def command(self, tasks, write_only, json_output=True):
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: Estimate\ndate: 2026-10-14\n---\n"
                            f"\n## Tasks\n{tasks}\n")
        config = self.root / ".agents/quenching.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text(json.dumps({"specs": {"estimate": {"writeOnly": write_only}}}))
        args = argparse.Namespace(spec="1", json=json_output, worker_budget=100000, task="1.1")
        stream = io.StringIO()
        with patch("quenching.specs.commands.estimate.open_backend",
                   return_value=(backend, None)), contextlib.redirect_stdout(stream):
            self.assertEqual(0, cmd_estimate(args, str(self.root), Emitter()))
        return json.loads(stream.getvalue()) if json_output else stream.getvalue()

    def test_a_generated_mirror_adds_nothing_and_is_named_as_left_out(self):
        mirror = self.mirror(400000)
        row = self.project(f"- [ ] 1.1 Task\n      files: {mirror}\n" + self.VERIFY)
        self.assertEqual(EXECUTOR_FIXED_TOKENS, row["projectedTokens"])
        self.assertTrue(row["smallTierEligible"])
        self.assertEqual([{"path": mirror, "bytes": 400000, "writeOnly": "generated mirror"}],
                         row["files"])
        self.assertEqual([{"path": mirror, "reason": "generated mirror"}], row["leftOut"])

    def test_the_command_reads_the_declaration_and_names_the_glob_in_json_and_text(self):
        (self.root / "big.json").write_bytes(b"b" * 400000)
        task = "- [ ] 1.1 Task\n      files: a.py, big.json, out/gone.json\n" + self.VERIFY
        payload = self.command(task, ["*.json"])
        self.assertEqual(130 + EXECUTOR_FIXED_TOKENS, payload["projectedTokens"])
        self.assertTrue(payload["smallTierEligible"])
        self.assertEqual([], payload["unresolved"])
        self.assertEqual([{"path": "big.json", "reason": "specs.estimate.writeOnly: *.json"},
                          {"path": "out/gone.json", "reason": "specs.estimate.writeOnly: *.json"}],
                         payload["leftOut"])
        text = self.command(task, ["*.json"], json_output=False)
        self.assertIn("left out: big.json — specs.estimate.writeOnly: *.json", text)
        self.assertIn("left out: out/gone.json — specs.estimate.writeOnly: *.json", text)

    def test_the_pattern_counts_even_when_declared_mirrored_or_also_in_files(self):
        mirror = self.mirror(400)
        for files, write_only in ((mirror, []), ("a.py", ["a.py", "integrations/*"]),
                                  (mirror, ["integrations/*"])):
            with self.subTest(files=files, write_only=write_only):
                row = self.project(f"- [ ] 1.1 Task\n      files: {files}\n"
                                   f"      pattern: {mirror}\n" + self.VERIFY,
                                   write_only=write_only)
                self.assertEqual(400, row["bytes"])
                self.assertNotIn(mirror, [f["path"] for f in row.get("leftOut", [])])

    def test_nothing_is_reported_left_out_without_a_mirror_or_a_matching_declaration(self):
        task = "- [ ] 1.1 Task\n      files: a.py\n" + self.VERIFY
        row = self.project(task, write_only=["out/*"])
        self.assertEqual(self.project(task), row)
        self.assertNotIn("leftOut", row)
        self.assertNotIn("left out", self.command(task, ["out/*"], json_output=False))

    def test_projects_files_and_pattern_with_tokenizer_factor_and_fixed_prompt(self):
        (self.root / "b.py").write_bytes(b"b" * 400)
        row = self.project("- [ ] 1.1 Task\n      files: a.py\n      pattern: b.py\n" + self.VERIFY)
        self.assertEqual(200, row["readTokens"])
        self.assertEqual(260 + EXECUTOR_FIXED_TOKENS, row["projectedTokens"])
        self.assertTrue(row["oracleProtected"])
        self.assertTrue(row["smallTierEligible"])

    def test_oracle_inside_files_or_missing_verify_is_not_protected(self):
        inside = self.project("- [ ] 1.1 Task\n      files: a.py, tests/test_a.py\n" + self.VERIFY)
        self.assertFalse(inside["oracleProtected"])
        self.assertEqual(["tests/test_a.py"], inside["oracleInFiles"])
        self.assertFalse(inside["smallTierEligible"])
        named = self.project("- [ ] 1.1 Task\n      files: a.py, check.sh\n      verify: bash check.sh\n")
        self.assertFalse(named["oracleProtected"])
        bare = self.project("- [ ] 1.1 Task\n      files: a.py\n")
        self.assertFalse(bare["oracleProtected"])
        self.assertIn("no verify: oracle", bare["reasons"])

    def test_docs_writes_and_projection_above_the_ceiling_are_not_eligible(self):
        docs = self.project("- [ ] 1.1 Task\n      files: a.py, docs/standards/agents/communication.md\n"
                            + self.VERIFY)
        self.assertTrue(docs["oracleProtected"])
        self.assertFalse(docs["smallTierEligible"])
        room = SMALL_TIER_CEILING - EXECUTOR_FIXED_TOKENS
        (self.root / "big.py").write_bytes(b"x" * (int(room / 1.3) * 4 + 8))
        big = self.project("- [ ] 1.1 Task\n      files: big.py\n" + self.VERIFY)
        self.assertGreater(big["projectedTokens"], SMALL_TIER_CEILING)
        self.assertTrue(big["oracleProtected"])
        self.assertFalse(big["smallTierEligible"])

    def test_new_file_is_free_but_a_missing_one_blocks_and_unknown_task_is_none(self):
        new = self.project("- [ ] 1.1 Task\n      files: fresh.py (new)\n" + self.VERIFY)
        self.assertTrue(new["smallTierEligible"])
        missing = self.project("- [ ] 1.1 Task\n      files: gone.py\n" + self.VERIFY)
        self.assertFalse(missing["smallTierEligible"])
        self.assertIsNone(self.project("- [ ] 1.1 Task\n      files: a.py\n", "9.9"))


class ShippedExecuteBody(unittest.TestCase):
    def test_installed_layout_is_found_and_the_source_wins_when_both_exist(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            module = root / ".agents/quenching/assets/bin/quenching/specs/commands/estimate.py"
            rel = "skills/quenching-specs/references/execute.md"
            self.assertEqual(root / ".agents/quenching" / rel, _shipped_execute_body(module))
            installed = root / ".agents" / rel
            installed.parent.mkdir(parents=True)
            installed.write_text("installed")
            self.assertEqual(installed, _shipped_execute_body(module))
            source = root / ".agents/quenching" / rel
            source.parent.mkdir(parents=True)
            source.write_text("source")
            self.assertEqual(source, _shipped_execute_body(module))


class EstimatorCommand(unittest.TestCase):
    def test_default_preamble_is_the_shipped_execute_body(self):
        shipped = Path(__file__).resolve().parents[1] / "skills/quenching-specs/references/execute.md"
        self.assertEqual(shipped, EXECUTE_BODY)
        self.assertTrue(EXECUTE_BODY.is_file())
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: Estimate\ndate: 2026-10-14\n---\n"
                            "## Tasks\n- [ ] 1.1 Task\n      files: skills/quenching-specs/references/execute.md\n")
        result = estimate_build(backend.read_spec(1)[0], Path(__file__).resolve().parents[1])
        self.assertTrue(result["preamble"]["available"])
        self.assertEqual(shipped.stat().st_size, result["preamble"]["bytes"])
        self.assertTrue(result["complete"])

    def test_cli_accepts_both_identity_forms_and_explicit_budget(self):
        parser, _ = build_parser()
        self.assertEqual("42", parser.parse_args(["estimate", "42"]).spec_id)
        args = parser.parse_args(["estimate", "--spec", "42", "--worker-budget", "50000"])
        self.assertEqual(("42", 50000), (args.spec, args.worker_budget))
        self.assertEqual("2.1", parser.parse_args(["estimate", "42", "--task", "2.1"]).task)

    def run_cmd(self, backend, budget=100000, json_output=True, task=None):
        args = argparse.Namespace(spec=1, worker_budget=budget, json=json_output, task=task)
        stream = io.StringIO()
        with patch("quenching.specs.commands.estimate.open_backend", return_value=(backend, {})), \
                contextlib.redirect_stdout(stream):
            code = cmd_estimate(args, ".", Emitter())
        return code, stream.getvalue()

    def test_reads_provider_document_and_never_writes_it(self):
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: Estimate\ndate: 2026-10-14\n---\n## Problem\nx\n")
        original = dict(backend.docs)
        code, body = self.run_cmd(backend)
        self.assertEqual(0, code)
        self.assertEqual("estimated-declared-reading", json.loads(body)["kind"])
        self.assertEqual(original, backend.docs)
        self.assertIn("NOT a build-fit verdict", self.run_cmd(backend, json_output=False)[1])

    def test_task_flag_emits_the_projection_and_refuses_an_unknown_task(self):
        backend = MemoryBackend()
        backend.create_spec("plans", "---\ntitle: Estimate\ndate: 2026-10-14\n---\n"
                            "## Tasks\n- [ ] 1.1 Task\n      files: x.py (new)\n"
                            "      verify: python3 -m unittest\n")
        code, body = self.run_cmd(backend, task="1.1")
        payload = json.loads(body)
        self.assertEqual((0, "small-tier-projection"), (code, payload["kind"]))
        self.assertIn("smallTierEligible", payload)
        code, body = self.run_cmd(backend, task="7.7")
        self.assertEqual((2, "sp-unknown-task"), (code, json.loads(body)["code"]))

    def test_refuses_invalid_budget_and_propagates_provider_refusal(self):
        code, body = self.run_cmd(MemoryBackend(), budget=0)
        self.assertEqual(2, code)
        self.assertEqual("sp-bad-worker-budget", json.loads(body)["code"])
        code, body = self.run_cmd(MemoryBackend())
        self.assertEqual(1, code)
        self.assertEqual("sp-unknown-id", json.loads(body)["code"])
        args = argparse.Namespace(spec=1, worker_budget=100000, json=True)
        with patch("quenching.specs.commands.estimate.open_backend",
                   return_value=(None, {"code": "provider-refusal", "exit": 2, "message": "no"})), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(2, cmd_estimate(args, ".", Emitter()))


if __name__ == "__main__":
    unittest.main()
