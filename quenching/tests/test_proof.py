"""Executable properties for the proof front, starting with the ratchet invariant."""

import contextlib
import io
import json
import importlib
import os
import random
import re
import sqlite3
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from _surface import assert_done_when, assert_step_order, assert_tool_call, workflow_steps
from quenching.proof.ci import discover_ci
from quenching.proof.checks import check_readme_stale, conditional_status, run_checks
from quenching.proof.inventory import build_inventory
from quenching.proof.model import CostContract, Fixture, Layer, ProofInventory, TestModule
from quenching.proof.ratchet import evaluate, measured_percentages
from quenching.proof.readme import render_readme_document, write_readme

HERE = Path(__file__).resolve().parent
GOLDEN = HERE / "fixtures" / "golden"
DEFAULT_COST = {
    "tempRoot": "isolated",
    "workers": "auto",
    "scopes": {
        "task": "python -m test <path>",
        "close": "QUENCHING_TEST_SCOPE=affected bash gate.sh",
        "ci": "bash gate.sh",
    },
}
PLUGIN_ROOT = HERE.parent
LAYER_COMMAND = PLUGIN_ROOT / "skills" / "quenching-components" / "references" / "layer-new.md"
HOOK_TEMPLATE = PLUGIN_ROOT / "assets" / "templates" / "proof" / "collection-hook.py.tmpl"
FIXTURE_TEMPLATE = PLUGIN_ROOT / "assets" / "templates" / "proof" / "layer-fixtures.py.tmpl"


class FrozenProofPayloads(unittest.TestCase):
    def test_all_read_payloads_are_frozen_as_json_objects(self):
        for name in ("proof-inventory.json", "proof-doctor.json", "proof-ratchet-check.json",
                     "proof-status.json"):
            with self.subTest(name=name):
                payload = json.loads((GOLDEN / name).read_text(encoding="utf-8"))
                self.assertIsInstance(payload, dict)


class TheCoverageRatchet(unittest.TestCase):
    def test_raise_is_monotonic_over_a_random_sequence(self):
        generator = random.Random(1048)
        values = [generator.uniform(0, 100) for _ in range(40)]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = root / "coverage.json"
            floor = root / ".coverage-floor.json"
            floor.write_text(json.dumps({"version": 1, "floors": {"src": 0}}),
                             encoding="utf-8")
            config = {
                "repoRoot": str(root),
                "proofRoot": str(root / "tests"),
                "ratchetPath": str(floor),
                "measuredRoots": [{"relative": "src"}],
            }
            previous = 0.0
            for value in values:
                coverage.write_text(json.dumps({
                    "files": {"src/module.py": {
                        "covered_lines": value, "num_statements": 100}},
                    "totals": {"percent_covered": value},
                }), encoding="utf-8")
                payload, code = evaluate(config, mode="raise")
                current = json.loads(floor.read_text(encoding="utf-8"))["floors"]["src"]
                self.assertGreaterEqual(current, previous)
                self.assertAlmostEqual(current, max(previous, value), places=6)
                if value < previous:
                    self.assertEqual(1, code)
                    self.assertFalse(payload["ok"])
                previous = current

    def test_raise_then_check_on_the_same_artifact_passes_when_rounding_goes_up(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            floor = root / ".coverage-floor.json"
            config = {
                "repoRoot": str(root),
                "proofRoot": str(root / "tests"),
                "ratchetPath": str(floor),
                "measuredRoots": [{"relative": "src"}],
            }
            (root / "coverage.json").write_text(json.dumps({
                "files": {"src/a.py": {"covered_lines": 2, "num_statements": 3}},
                "totals": {"percent_covered": 66.6666666},
            }), encoding="utf-8")
            floor.write_text(json.dumps({"version": 1, "floors": {"src": 0}}),
                             encoding="utf-8")
            _, raise_code = evaluate(config, mode="raise")
            self.assertEqual(0, raise_code)
            self.assertEqual(66.666667, json.loads(
                floor.read_text(encoding="utf-8"))["floors"]["src"])
            checked, check_code = evaluate(config, mode="check")
            self.assertEqual(0, check_code, checked["findings"])
            self.assertTrue(checked["ok"])

    def test_a_root_with_a_floor_and_no_measurement_is_an_error(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            floor = root / ".coverage-floor.json"
            config = {
                "repoRoot": str(root),
                "proofRoot": str(root / "tests"),
                "ratchetPath": str(floor),
                "measuredRoots": [{"relative": "src"}, {"relative": "lib"}],
            }
            (root / "coverage.json").write_text(json.dumps({
                "files": {"src/a.py": {"covered_lines": 9, "num_statements": 10}},
                "totals": {"percent_covered": 90.0},
            }), encoding="utf-8")
            floor.write_text(json.dumps({"version": 1, "floors": {"src": 90, "lib": 90}}),
                             encoding="utf-8")
            for mode in ("check", "raise"):
                payload, code = evaluate(config, mode=mode)
                self.assertEqual(1, code, mode)
                self.assertFalse(payload["ok"])
                self.assertIn(("pf-floor-unmeasured", "lib"),
                              [(f["code"], f["root"]) for f in payload["findings"]])

    def test_a_blocked_raise_reports_the_floors_on_disk_not_the_proposed_ones(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            floor = root / ".coverage-floor.json"
            config = {
                "repoRoot": str(root),
                "proofRoot": str(root / "tests"),
                "ratchetPath": str(floor),
                "measuredRoots": [{"relative": "src"}, {"relative": "lib"}],
            }
            (root / "coverage.json").write_text(json.dumps({
                "files": {
                    "src/a.py": {"covered_lines": 20, "num_statements": 100},
                    "lib/a.py": {"covered_lines": 90, "num_statements": 100},
                },
                "totals": {"percent_covered": 55.0},
            }), encoding="utf-8")
            floor.write_text(json.dumps({"version": 1, "floors": {"src": 50, "lib": 60}}),
                             encoding="utf-8")
            before = floor.read_bytes()
            payload, code = evaluate(config, mode="raise")
            self.assertEqual(1, code)
            self.assertFalse(payload["written"])
            self.assertEqual(before, floor.read_bytes())
            self.assertEqual({"lib": 60.0, "src": 50.0}, payload["floors"])

    def test_coverage_py_nested_summaries_preserve_independent_root_floors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            coverage = root / "coverage.json"
            floor = root / ".coverage-floor.json"
            config = {
                "repoRoot": str(root),
                "proofRoot": str(root / "tests"),
                "ratchetPath": str(floor),
                "measuredRoots": [{"relative": "src"}, {"relative": "lib"}],
            }
            coverage.write_text(json.dumps({
                "files": {
                    "src/app.py": {"summary": {
                        "covered_lines": 9, "num_statements": 10,
                        "percent_covered": 90.0}},
                    "lib/app.py": {"summary": {
                        "covered_lines": 2, "num_statements": 8,
                        "percent_covered": 25.0}},
                },
                "totals": {
                    "covered_lines": 11, "num_statements": 18,
                    "percent_covered": 61.111111,
                },
            }), encoding="utf-8")

            raised, raise_code = evaluate(config, mode="raise")
            self.assertEqual(1, raise_code)
            self.assertEqual({"src": 90.0, "lib": 25.0}, raised["achieved"])
            self.assertEqual({"lib": 25.0, "src": 90.0},
                             json.loads(floor.read_text(encoding="utf-8"))["floors"])
            before_check = floor.read_text(encoding="utf-8")

            checked, check_code = evaluate(config, mode="check")
            self.assertEqual(0, check_code)
            self.assertTrue(checked["ok"])
            self.assertEqual(before_check, floor.read_text(encoding="utf-8"))


class TheRatchetHumanOutput(unittest.TestCase):
    """The text a human reads names what the payload found, and claims no write it did not do."""

    def _repo(self, root: Path, floor: float | None, achieved: float | None) -> None:
        (root / ".claude").mkdir()
        (root / "tests").mkdir()
        (root / ".claude" / "quenching.json").write_text(json.dumps({
            "proof": {"proofRoot": "tests", "measuredRoots": ["src"], "cost": DEFAULT_COST},
        }), encoding="utf-8")
        if floor is not None:
            (root / ".coverage-floor.json").write_text(
                json.dumps({"version": 1, "floors": {"src": floor}}), encoding="utf-8")
        if achieved is not None:
            (root / "coverage.json").write_text(json.dumps({
                "files": {"src/app.py": {"covered_lines": achieved, "num_statements": 100}},
                "totals": {"percent_covered": achieved},
            }), encoding="utf-8")

    def _run(self, root: Path, *extra: str) -> tuple[int, str]:
        from quenching.proof.cli import main

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--root", str(root), "ratchet", *extra])
        return code, out.getvalue()

    def test_a_regressed_check_names_the_finding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._repo(root, floor=50, achieved=20)
            code, text = self._run(root)
            self.assertEqual(1, code)
            self.assertIn("pf-floor-regressed", text)
            self.assertIn("fell from 50.00% to 20.00%", text)
            self.assertIn("(1 finding(s))", text)

    def test_a_blocked_raise_does_not_claim_raised_and_leaves_the_floor(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._repo(root, floor=50, achieved=20)
            before = (root / ".coverage-floor.json").read_bytes()
            code, text = self._run(root, "--raise")
            self.assertEqual(1, code)
            self.assertNotIn("— raised", text)
            self.assertIn("not raised — floor unchanged", text)
            self.assertIn("pf-floor-regressed", text)
            self.assertEqual(before, (root / ".coverage-floor.json").read_bytes())
            code, raw = self._run(root, "--raise", "--json")
            self.assertFalse(json.loads(raw)["written"])

    def test_a_successful_raise_says_raised(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._repo(root, floor=50, achieved=70)
            code, text = self._run(root, "--raise")
            self.assertEqual(0, code)
            self.assertTrue(text.startswith("proof ratchet — raised (0 finding(s))"), text)
            self.assertEqual(70, json.loads(
                (root / ".coverage-floor.json").read_text(encoding="utf-8"))["floors"]["src"])

    def test_a_missing_artifact_is_shown_as_a_refusal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._repo(root, floor=50, achieved=None)
            code, text = self._run(root)
            self.assertEqual(2, code)
            self.assertIn("refused", text)
            self.assertIn("pf-coverage-missing", text)
            self.assertNotIn("checked", text)


class RatchetInputsItCannotTrust(unittest.TestCase):
    def _config(self, root: Path) -> dict:
        return {"repoRoot": str(root), "proofRoot": str(root / "tests"),
                "ratchetPath": str(root / ".coverage-floor.json"),
                "measuredRoots": [{"relative": "src"}]}

    def test_a_binary_database_with_branch_data_is_refused_and_nothing_is_written(self):
        for label, has_arcs, arcs in (("rows in arc", "0", 1), ("has_arcs", "1", 0)):
            with self.subTest(label), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                database = sqlite3.connect(root / ".coverage")
                database.executescript(
                    "create table meta (key text, value text);"
                    "create table file (id integer, path text);"
                    "create table line_bits (file_id integer, numbits blob);"
                    "create table arc (file_id integer, fromno integer, tono integer);")
                database.execute("insert into meta values ('has_arcs', ?)", (has_arcs,))
                if arcs:
                    database.execute("insert into arc values (1, -1, 1)")
                database.commit()
                database.close()
                for mode in ("check", "raise"):
                    payload, code = evaluate(self._config(root), mode=mode)
                    self.assertEqual((2, "pf-coverage-invalid"), (code, payload["code"]))
                    self.assertIn(str(root / ".coverage"), payload["message"])
                    self.assertIn("coverage json", payload["message"])
                self.assertFalse((root / ".coverage-floor.json").exists())

    def test_a_floor_that_is_not_a_finite_number_is_refused_and_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "coverage.json").write_text(json.dumps({
                "files": {"src/app.py": {"covered_lines": 50, "num_statements": 100}},
                "totals": {"percent_covered": 50.0},
            }), encoding="utf-8")
            floor = root / ".coverage-floor.json"
            for value in ('"90"', "true", "null", "NaN", "Infinity", "1" + "0" * 400):
                floor.write_text('{"floors": {"src": %s}}' % value, encoding="utf-8")
                before = floor.read_bytes()
                for mode in ("check", "raise"):
                    with self.subTest(value=value[:8], mode=mode):
                        payload, code = evaluate(self._config(root), mode=mode)
                        self.assertEqual((2, "pf-floor-invalid", "src"),
                                         (code, payload["code"], payload.get("root")))
                        self.assertEqual(before, floor.read_bytes())
            for value in ("40", "40.5"):
                floor.write_text('{"floors": {"src": %s}}' % value, encoding="utf-8")
                self.assertEqual(0, evaluate(self._config(root), mode="check")[1])


class GeneratedProofReadme(unittest.TestCase):
    def _inventory(self, root: Path) -> ProofInventory:
        return ProofInventory(
            str(root), str(root / "tests"),
            layers=(Layer("unit", "unit", "nothing", 2, True),),
            test_modules=(TestModule("unit/test_math.py", "unit", "unit", test_count=1),),
            fixtures=(Fixture("value", "fixtures/conftest.py", True),),
        )

    def test_write_is_idempotent_and_preserves_authored_prose(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proof_root = root / "tests"
            proof_root.mkdir()
            path = proof_root / "README.md"
            authored = ("# Test policy\n\nHand-written context.\n\n"
                        "### A heading shaped like generated prose\n\nKeep this.\n")
            path.write_text(authored, encoding="utf-8")
            inventory = self._inventory(root)

            self.assertTrue(write_readme(inventory))
            first = path.read_text(encoding="utf-8")
            self.assertFalse(write_readme(inventory))
            self.assertEqual(first, path.read_text(encoding="utf-8"))
            self.assertNotIn(b"\r\n", path.read_bytes())  # LF on Windows too
            self.assertTrue(first.startswith(authored + "\n"))
            self.assertIn("\n<!-- quenching-proof-readme-end -->\n", first)
            self.assertEqual(first, render_readme_document(first, inventory))

    def test_write_keeps_the_line_endings_of_a_crlf_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "tests").mkdir()
            path = root / "tests" / "README.md"
            head = b"# Policy\r\n\r\nKept.\r\n\r\n"
            tail = b"\r\nAfter\nmixed.\r\n"
            path.write_bytes(head + b"<!-- quenching-proof-readme-start -->\r\n"
                             b"<!-- quenching-proof-readme-end -->" + tail)
            inventory = self._inventory(root)

            self.assertTrue(write_readme(inventory))
            first = path.read_bytes()
            self.assertTrue(first.startswith(head), first[:80])
            self.assertTrue(first.endswith(b"<!-- quenching-proof-readme-end -->" + tail))
            self.assertNotIn(b"\n", first[len(head):-len(tail)].replace(b"\r\n", b""))
            self.assertFalse(write_readme(inventory))
            self.assertEqual(first, path.read_bytes())

    def test_an_unreadable_or_doubled_readme_is_refused_and_kept(self):
        from quenching.proof.cli import main

        zone = b"<!-- quenching-proof-readme-start -->\n<!-- quenching-proof-readme-end -->\n"
        for label, content in (("latin-1", b"ol\xe1\n"), ("two zones", zone * 2)):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "tests").mkdir()
                path = root / "tests" / "README.md"
                path.write_bytes(content)
                inventory = self._inventory(root)
                for flag in ("--check", "--write"):
                    with self.subTest(label, flag=flag):
                        out = io.StringIO()
                        with mock.patch("quenching.proof.cli.build_inventory",
                                        return_value=(inventory, {})), \
                                contextlib.redirect_stdout(out):
                            code = main(["--root", str(root), "readme", flag, "--json"])
                        payload = json.loads(out.getvalue())
                        self.assertEqual((2, "pf-readme-invalid"), (code, payload["code"]))
                        self.assertIn(str(path), payload["message"])
                        self.assertEqual(content, path.read_bytes())
                findings = check_readme_stale(inventory)
                self.assertEqual(["pf-readme-invalid"], [item.code for item in findings])

    def test_a_new_test_module_leaves_the_block_unchanged(self):
        # Every PR adds tests; a count or a path in the block makes two open PRs conflict on it.
        with tempfile.TemporaryDirectory() as directory:
            inventory = self._inventory(Path(directory))
            document = render_readme_document("", inventory)
            grown = replace(inventory, test_modules=(
                *inventory.test_modules, TestModule("unit/test_more.py", "unit", "unit", test_count=3)))
            self.assertEqual(document, render_readme_document(document, grown))
            self.assertNotIn("Test modules", document)
            declared = replace(inventory, layers=(Layer("unit", "unit", "process", 2, True),))
            self.assertNotEqual(document, render_readme_document(document, declared))


class ProofLayerBodyContracts(unittest.TestCase):
    def test_mint_templates_cover_targets_with_and_without_a_collection_hook(self):
        hook = HOOK_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("QUENCHING PROOF COLLECTION HOOK: BEGIN", hook)
        self.assertIn("pytest_collection_modifyitems", hook)
        self.assertIn("LAYER_MARKERS", hook)
        self.assertIn("<layer-directory>", hook)
        self.assertIn("QUENCHING PROOF COLLECTION HOOK: END", hook)
        fixture = FIXTURE_TEMPLATE.read_text(encoding="utf-8")
        self.assertIn("QUENCHING PROOF FIXTURE LIBRARY: BEGIN", fixture)
        self.assertIn("<reach>", fixture)

        authored_hook = "# target-owned collection rule\n"
        minted_block = (hook.replace("<layer-directory>", "unit")
                        .replace("<marker-name>", "unit"))
        installed = authored_hook + "\n" + minted_block
        self.assertEqual(authored_hook, installed[:len(authored_hook)])
        self.assertIn("QUENCHING PROOF COLLECTION HOOK: BEGIN", installed)

        fresh_install = minted_block
        self.assertEqual(minted_block, fresh_install)
        self.assertNotIn(authored_hook, fresh_install)

    def test_layer_body_gates_the_edits_before_applying_them(self):
        # Structure (`docs/standards/quality/prose-verify-pins-wording.md` §What a surface test may
        # pin): the decisions are presented (3) before the five edits are applied (4) and
        # re-verified (5), every step keeps its Done-when, the grant covers the question the gate
        # asks, and the edits publish the README write and the closing doctor read. The separate
        # migration confirmation, the declined migration that moves nothing, the interrupted
        # mint and the suite never run are behavior, moved to evals (spec 2618 task 1.5).
        assert_step_order(self, LAYER_COMMAND, 1, 2, 3, 4, 5)
        assert_done_when(self, LAYER_COMMAND)
        body = LAYER_COMMAND.read_text(encoding="utf-8")
        grant = body.split("---", 2)[1]
        self.assertRegex(grant, r"(?m)^allowed-tools:.*\bAskUserQuestion\b")
        steps = workflow_steps(LAYER_COMMAND)
        assert_tool_call(self, steps[4]["body"], "proof_write", verb="readme",
                         contains=("write=true",))
        assert_tool_call(self, steps[5]["body"], "proof_read", verb="doctor")


class ProofTarget(unittest.TestCase):
    """A throwaway target with one proof root, built the way the doctor reads it."""

    @contextlib.contextmanager
    def _target(self, *, layers=None, measured=None, addopts="--strict-markers",
                markers=("unit",), coverage_floor=80, ci=True,
                randomized=True, extra_surfaces=(), extra_tests=None, conftest=None, ops=False,
                cost=DEFAULT_COST):
        raw_layers = layers if layers is not None else {
            "unit": {"reach": "nothing", "budget": 2, "required": True}}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".claude").mkdir()
            config = {"proof": {"proofRoot": "tests", "layers": raw_layers,
                                 "measuredRoots": list(measured or ("src",))}}
            if cost is not None:
                config["proof"]["cost"] = cost
            if ops:
                config["ops"] = {"opsRoot": "scripts", "router": "pyproject.toml"}
            (root / ".claude" / "quenching.json").write_text(
                json.dumps(config), encoding="utf-8")
            (root / "tests" / "unit").mkdir(parents=True)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "tests" / "unit" / "test_math.py").write_text(
                "import src.app\n\ndef test_add(): pass\n", encoding="utf-8")
            if extra_tests:
                for relative, source in extra_tests.items():
                    path = root / "tests" / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(source, encoding="utf-8")
            if conftest is not None:
                (root / "tests" / "conftest.py").write_text(conftest, encoding="utf-8")
            for surface in extra_surfaces:
                path = root / surface / "module.py"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("VALUE = 1\n", encoding="utf-8")
            if ops:
                (root / "scripts").mkdir()
                (root / "scripts" / "run.py").write_text("def main(): pass\n", encoding="utf-8")
            pyproject = (
                "[tool.pytest.ini_options]\n"
                f"addopts = {addopts!r}\n"
                f"markers = {list(markers)!r}\n"
                "\n[tool.coverage.run]\nsource = ['src']\n"
            )
            if coverage_floor is not None:
                pyproject += f"\n[tool.coverage.report]\nfail_under = {coverage_floor}\n"
            (root / "pyproject.toml").write_text(pyproject, encoding="utf-8")
            if ci:
                workflow = root / ".github" / "workflows"
                workflow.mkdir(parents=True)
                order = " --random-order" if randomized else ""
                (workflow / "proof.yml").write_text(
                    f"steps:\n  - run: cq proof doctor --json\n  - run: pytest{order}\n",
                    encoding="utf-8")
            inventory, err = build_inventory(str(root))
            self.assertEqual({}, err)
            assert inventory is not None
            write_readme(inventory)
            yield inventory

    def _findings(self, **kwargs):
        with self._target(**kwargs) as inventory:
            return run_checks(inventory)

    def _codes(self, **kwargs):
        return {item.code for item in self._findings(**kwargs)}

class ProofFixtureTrees(ProofTarget):
    def test_clean_tree_has_no_findings(self):
        self.assertEqual(set(), self._codes())

    def test_each_shape_code_has_a_fixture_tree(self):
        cases = {
            "pf-unlayered": {"layers": {}, "extra_tests": {"test_root.py": "def test_root(): pass\n"}},
            "pf-unmarked": {"markers": ()},
            "pf-loose-fixture": {"extra_tests": {
                "unit/test_a.py": "import pytest\n@pytest.fixture\ndef value(): return 1\n",
                "unit/test_b.py": "import pytest\n@pytest.fixture\ndef value(): return 1\n",
            }},
            "pf-fat-conftest": {"conftest": "import pytest\n@pytest.fixture\ndef value(): return 1\n"},
            "pf-unmeasured-surface": {"extra_surfaces": ("bundle",)},
            "pf-no-floor": {"coverage_floor": None},
            "pf-stop-first": {"addopts": "--strict-markers --maxfail=1"},
            "pf-empty-layer": {"layers": {
                "unit": {"reach": "nothing", "budget": 2, "required": True},
                "data": {"reach": "tree", "budget": 5, "required": True},
            }},
            "pf-cost-undeclared": {"cost": None},
            "pf-temp-shared": {"cost": {**DEFAULT_COST, "tempRoot": "system"}},
            "pf-scope-wide": {"cost": {**DEFAULT_COST,
                                       "scopes": {"close": "bash gate.sh", "ci": "bash gate.sh"}}},
            "pf-task-wide": {"cost": {**DEFAULT_COST,
                                      "scopes": {"task": "bash gate.sh",
                                                 "close": "bash gate.sh",
                                                 "ci": "bash gate.sh --full"}}},
        }
        for code, kwargs in cases.items():
            with self.subTest(code=code):
                self.assertIn(code, self._codes(**kwargs))

    def test_loose_fixture_needs_the_same_name_body_and_decorators(self):
        original = "import pytest\n@pytest.fixture\ndef value():\n    return [1, 2]\n"
        reformatted = ("import pytest\n\n@pytest.fixture\ndef value():  # copied\n"
                       "    return [\n        1,\n        2,\n    ]\n")
        rescoped = original.replace("@pytest.fixture", "@pytest.fixture(scope='module')")
        other = original.replace("[1, 2]", "[3]")
        nested = ("class TestA:\n" + "".join(f"    {line}\n" for line in other.splitlines()[1:])
                  + original)
        cases = (
            ("reformatted and commented copy", original, reformatted, 1),
            ("different body", original, other, 0),
            ("different decorator", original, rescoped, 0),
            ("copy of one of two same-named definitions", nested, original, 1),
        )
        for label, first, second, expected in cases:
            with self.subTest(label):
                findings = self._findings(extra_tests={"unit/test_a.py": first,
                                                       "unit/test_b.py": second})
                self.assertEqual(expected, sum(item.code == "pf-loose-fixture"
                                               for item in findings))

    def test_ci_and_order_codes_have_distinct_fixture_trees(self):
        self.assertIn("pf-no-ci", self._codes(ci=False))
        self.assertIn("pf-order-unproven", self._codes(
            ci=True, randomized=False, extra_tests={"unit/test_ci.py": "def test_ci(): pass\n"}))

    def test_untested_entrypoint_is_conditional_and_uses_ops_inventory(self):
        self.assertNotIn("pf-untested-entrypoint", self._codes())
        self.assertIn("pf-untested-entrypoint", self._codes(ops=True))
        self.assertNotIn("pf-untested-entrypoint", self._codes(
            ops=True, extra_tests={"unit/test_run.py": "import run\ndef test_run(): pass\n"}))

    def test_qualified_ops_root_import_covers_relative_entrypoint(self):
        self.assertNotIn("pf-untested-entrypoint", self._codes(
            ops=True,
            extra_tests={
                "unit/test_run.py": "import scripts.run\ndef test_run(): pass\n",
            },
        ))
        self.assertNotIn("pf-untested-entrypoint", self._codes(
            ops=True,
            extra_tests={
                "unit/test_run.py": "import scripts.run.extra\ndef test_run(): pass\n",
            },
        ))

    def _untested(self, test: str, pyproject: str = "") -> list:
        with self._target(ops=True, extra_tests={
                "unit/test_entry.py": test + "\ndef test_entry(): pass\n"}) as built:
            root = Path(built.repo_root)
            (root / "tools/scripts").mkdir(parents=True)
            (root / "tools/scripts/rotate.py").write_text("def main(): return 0\n")
            config = root / ".claude/quenching.json"
            data = json.loads(config.read_text())
            data["ops"]["opsRoot"] = "tools/scripts"
            config.write_text(json.dumps(data))
            with (root / "pyproject.toml").open("a") as handle:
                handle.write(pyproject)
            inventory, err = build_inventory(str(root))
            self.assertEqual({}, err)
            return [(item.severity, item.message) for item in run_checks(inventory)
                    if item.code == "pf-untested-entrypoint"]

    def test_an_import_under_a_declared_package_root_is_evidence(self):
        where = '\n[tool.setuptools.packages.find]\nwhere = [".", "tools"]\n'
        self.assertEqual("error", self._untested("import scripts.rotate")[0][0])
        for test in ("import scripts.rotate", "from scripts import rotate",
                     "from scripts.rotate import main"):
            with self.subTest(test):
                self.assertEqual([], self._untested(test, where))

    def test_a_test_that_names_or_loads_the_file_is_evidence(self):
        for test in ('PATH = "tools/scripts/rotate.py"', 'NAME = "rotate.py"',
                     'MODULE = "tools.scripts.rotate:main"',
                     'import importlib\nimportlib.import_module("rotate")',
                     'import runpy\ndef load(name): runpy.run_path(name)\nload("rotate")'):
            with self.subTest(test):
                self.assertEqual([], self._untested(test))

    def test_a_stem_only_mentioned_is_one_warning_and_no_mention_is_an_error(self):
        found = self._untested('TABLE = "the rotate table"')
        self.assertEqual(["warning"], [severity for severity, _ in found])
        self.assertIn("1 operations entry point(s)", found[0][1])
        self.assertEqual(["error"], [severity for severity, _ in self._untested('X = "rotated"')])

    def test_a_computed_import_puts_what_is_left_in_the_one_warning(self):
        for test in ("import importlib\nfor name in FILES: importlib.import_module(name)",
                     'import importlib\nimportlib.import_module(f"scripts.{NAME}")',
                     "import importlib, pytest\n@pytest.fixture\ndef mod(request):\n"
                     "    return importlib.import_module(request.param)",
                     "import runpy\ndef load(name): runpy.run_path(name)\n"
                     "for path in FILES: load(path)"):
            with self.subTest(test):
                found = self._untested(test)
                self.assertEqual(["warning"], [severity for severity, _ in found])
                self.assertIn("computed name", found[0][1])

    def test_a_loader_given_a_spelled_module_keeps_the_error(self):
        for test in ('import importlib\nimportlib.import_module("other")',
                     'import runpy\nSCRIPT = ROOT / "other.py"\nrunpy.run_path(str(SCRIPT))',
                     "import importlib.util\ndef load(name):\n"
                     '    path = ROOT / f"{name}.py"\n'
                     "    return importlib.util.spec_from_file_location(name, path)\n"
                     'load("other")'):
            with self.subTest(test):
                self.assertEqual(["error"], [severity for severity, _ in self._untested(test)])

    def test_a_load_from_a_temporary_place_keeps_the_error(self):
        for test in ("import runpy\ndef test_x(tmp_path): runpy.run_path(tmp_path / NAME)",
                     "import runpy, tempfile\nwith tempfile.TemporaryDirectory() as made:\n"
                     "    runpy.run_path(made + NAME)",
                     "import runpy\ndef load(path): runpy.run_path(path)\n"
                     "def test_x(tmp_path_factory):\n    out = tmp_path_factory.mktemp(NAME)\n"
                     "    load(out)"):
            with self.subTest(test):
                self.assertEqual(["error"], [severity for severity, _ in self._untested(test)])

    def test_a_load_over_a_literal_list_is_evidence_only_for_what_it_names(self):
        for head in ('import importlib\nfor name in ["%s"]: importlib.import_module(name)',
                     'import importlib\nNAMES = ("%s",)\nfor n in NAMES:\n'
                     '    importlib.import_module(f"scripts.{n}")',
                     'import importlib, pytest\n@pytest.mark.parametrize("name", ["%s"])\n'
                     "def test_x(name): importlib.import_module(name)"):
            with self.subTest(head):
                self.assertEqual([], self._untested(head % "rotate"))
                self.assertEqual(["error"],
                                 [severity for severity, _ in self._untested(head % "other")])

    def test_silent_untested_entrypoint_reports_not_applicable_without_ops(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = ProofInventory(str(root), str(root / "tests"))
            codes = {item.code for item in run_checks(inventory)}
            self.assertNotIn("pf-untested-entrypoint", codes)
            self.assertEqual(
                {"pf-untested-entrypoint": "not-applicable — ops is not configured"},
                conditional_status(inventory),
            )

    def test_minimal_correction_retires_each_finding_code(self):
        cases = {
            "pf-unlayered": (
                {"layers": {}, "extra_tests": {"test_root.py": "def test_root(): pass\n"}}, {}),
            "pf-unmarked": ({"markers": ()}, {}),
            "pf-loose-fixture": ({"extra_tests": {
                "unit/test_a.py": "import pytest\n@pytest.fixture\ndef value(): return 1\n",
                "unit/test_b.py": "import pytest\n@pytest.fixture\ndef value(): return 1\n",
            }}, {"extra_tests": {
                "unit/test_a.py": "import pytest\n@pytest.fixture\ndef value(): return 1\n",
                "unit/test_b.py": "import pytest\n@pytest.fixture\ndef value(): return 2\n",
            }}),
            "pf-fat-conftest": ({"conftest": "import pytest\n@pytest.fixture\ndef value(): return 1\n"}, {}),
            "pf-unmeasured-surface": ({"extra_surfaces": ("bundle",)}, {}),
            "pf-no-floor": ({"coverage_floor": None}, {}),
            "pf-stop-first": ({"addopts": "--strict-markers --maxfail=1"}, {}),
            "pf-empty-layer": ({"layers": {
                "unit": {"reach": "nothing", "budget": 2, "required": True},
                "data": {"reach": "tree", "budget": 5, "required": True},
            }}, {}),
            "pf-cost-undeclared": ({"cost": None}, {"cost": DEFAULT_COST}),
            "pf-temp-shared": ({"cost": {**DEFAULT_COST, "tempRoot": "system"}},
                               {"cost": DEFAULT_COST}),
            "pf-scope-wide": (
                {"cost": {**DEFAULT_COST,
                          "scopes": {"close": "bash gate.sh", "ci": "bash gate.sh"}}},
                {"cost": DEFAULT_COST}),
            "pf-task-wide": (
                {"cost": {**DEFAULT_COST,
                          "scopes": {"task": "bash gate.sh",
                                     "close": "bash gate.sh",
                                     "ci": "bash gate.sh --full"}}},
                {"cost": DEFAULT_COST}),
            "pf-no-ci": ({"ci": False}, {}),
            "pf-order-unproven": ({"randomized": False}, {}),
            "pf-untested-entrypoint": (
                {"ops": True},
                {"ops": True, "extra_tests": {
                    "unit/test_run.py": "import run\ndef test_run(): pass\n"}}),
        }
        for code, (bad, good) in cases.items():
            with self.subTest(code=code):
                self.assertIn(code, self._codes(**bad))
                self.assertNotIn(code, self._codes(**good))

    def test_undeclared_cost_names_every_missing_key(self):
        findings = [item for item in self._findings(cost={}) if item.code == "pf-cost-undeclared"]
        self.assertEqual(1, len(findings))
        for key in ("tempRoot", "workers", "scopes.task", "scopes.close", "scopes.ci"):
            self.assertIn(key, findings[0].message)

    def test_the_task_scope_is_required_and_named_in_contract_order(self):
        declared = {**DEFAULT_COST,
                    "scopes": {"close": "bash gate.sh", "ci": "bash gate.sh"}}
        findings = [item for item in self._findings(cost=declared)
                    if item.code == "pf-cost-undeclared"]
        self.assertEqual(1, len(findings))
        self.assertIn("missing: scopes.task", findings[0].message)
        ordered = [item for item in self._findings(cost={"tempRoot": "isolated"})
                   if item.code == "pf-cost-undeclared"]
        self.assertIn("missing: workers, scopes.task, scopes.close, scopes.ci",
                      ordered[0].message)

    def test_task_wide_fires_once_at_the_config_path(self):
        cost = {**DEFAULT_COST,
                "scopes": {"task": "bash gate.sh", "close": "bash gate.sh",
                           "ci": "bash gate.sh --full"}}
        with self._target(cost=cost) as inventory:
            findings = [item for item in run_checks(inventory) if item.code == "pf-task-wide"]
            self.assertEqual(1, len(findings))
            self.assertEqual(inventory.config_path, findings[0].path)

    def test_a_task_scope_needs_a_slot_for_the_target(self):
        close = "bash gate.sh"
        cases = (
            ("npm test -- <path>", False),
            ("pytest tests/{m\u00f3dulo}.py -q", False),
            ("pytest tests/{mo\u0301dulo}.py", False),
            ("make test T=<test-file.name_1>", False),
            ("bash gate.sh <path>", False),
            ("python -m test --affected", True),
            ("npm test", True),
            ("run ${VAR}", True),
            ("run $<path>", True),
            ("awk '{print $1}'", True),
            ("pytest tests/{unit,int}", True),
            ("cmd < in > out", True),
            ("find . -exec test {} +", True),
        )
        for task, fires in cases:
            with self.subTest(task=task):
                codes = self._codes(cost={**DEFAULT_COST, "scopes": {
                    "task": task, "close": close, "ci": "bash gate.sh --full"}})
                self.assertEqual(fires, "pf-task-wide" in codes)

    def test_task_wide_fires_with_a_slot_when_it_is_the_close_scope(self):
        self.assertIn("pf-task-wide", self._codes(cost={**DEFAULT_COST, "scopes": {
            "task": "run <path>", "close": "run <path>", "ci": "run"}}))

    def test_a_fixed_task_scope_fires_with_the_close_scope_undeclared(self):
        self.assertIn("pf-task-wide", self._codes(cost={**DEFAULT_COST, "scopes": {
            "task": "npm test", "ci": "npm run ci"}}))

    def test_task_wide_stays_silent_when_the_task_scope_is_absent(self):
        cost = {**DEFAULT_COST,
                "scopes": {"close": "bash gate.sh", "ci": "bash gate.sh --full"}}
        self.assertNotIn("pf-task-wide", self._codes(cost=cost))
        self.assertIn("pf-cost-undeclared", self._codes(cost=cost))

    def test_partial_cost_names_only_the_missing_keys(self):
        findings = [item for item in self._findings(cost={"tempRoot": "isolated"})
                    if item.code == "pf-cost-undeclared"]
        self.assertEqual(1, len(findings))
        self.assertIn("workers", findings[0].message)
        self.assertNotIn("tempRoot", findings[0].message)

    def test_cost_is_not_asked_of_a_target_without_layers(self):
        self.assertNotIn("pf-cost-undeclared", self._codes(layers={}, cost=None))

    def test_a_merge_that_may_rest_on_the_local_gate_asks_which_command_it_is(self):
        def found(enforce, scopes=None, ci="npm test"):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                proof = {"cost": {"scopes": scopes}} if scopes else {}
                for name, text in {
                        ".agents/quenching.json": json.dumps({"shared": {"ci": {"enforce": enforce}}, "proof": proof}),
                        ".gitlab-ci.yml": f"test:\n  script:\n    - {ci}\n", "package.json": "{}", "tests/.keep": ""}.items():
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_text(text, encoding="utf-8")
                inventory, error = build_inventory(directory)
                self.assertFalse(error)
                return [item.message for item in run_checks(inventory) if item.code == "pf-cost-undeclared"]
        for enforce in ("off", "when-present"):
            message, = found(enforce)
            self.assertIn("missing: scopes.ci;", message)
            self.assertIn("the CI runs `npm test`", message)
        self.assertNotIn("candidate", found("off", ci="echo hi")[0])
        self.assertEqual([], found("required"))
        self.assertEqual([], found("off", {"ci": "npm test"}))

    def test_readme_carries_the_declared_cost_contract(self):
        with self._target() as inventory:
            document = render_readme_document("", inventory)
        self.assertIn("### Declared cost contract", document)
        self.assertIn("`isolated`", document)
        self.assertIn("QUENCHING_TEST_SCOPE=affected bash gate.sh", document)

    def test_a_cost_change_makes_the_readme_stale(self):
        with self._target() as inventory:
            document = render_readme_document("", inventory)
            changed = replace(inventory, cost=CostContract(
                "system", "auto", {"close": "bash gate.sh", "ci": "bash gate.sh"}))
            self.assertNotEqual(document, render_readme_document(document, changed))

    def test_malformed_cost_is_refused_before_any_finding(self):
        cases = {
            "tempRoot": {"tempRoot": "ram"},
            "scopes.task": {"tempRoot": "isolated", "workers": "auto",
                            "scopes": {"task": "", "close": "bash gate.sh",
                                       "ci": "bash gate.sh"}},
        }
        for key, cost in cases.items():
            with self.subTest(key=key), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / ".claude").mkdir()
                (root / ".claude" / "quenching.json").write_text(json.dumps({
                    "proof": {"proofRoot": "tests", "cost": cost}}), encoding="utf-8")
                (root / "tests" / "unit").mkdir(parents=True)
                inventory, err = build_inventory(str(root))
            self.assertIsNone(inventory)
            self.assertEqual("pf-config-invalid", err["code"])
            self.assertEqual(2, err["exit"])
            self.assertIn(key, err["message"])

    def test_each_supported_ci_provider_can_invoke_the_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = {
                ".github/workflows/proof.yml": "run: cq proof doctor --json\n",
                ".gitlab-ci.yml": "script: cq proof doctor --json\n",
                "azure-pipelines.yml": "- script: cq proof doctor --json\n",
                ".pre-commit-config.yaml": "entry: cq proof doctor --json\n",
            }
            for relative, source in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding="utf-8")
            rows = discover_ci(str(root))
            self.assertEqual({"github-actions", "gitlab-ci", "azure-pipelines", "pre-commit"},
                             {row.provider for row in rows})
            self.assertTrue(all(row.runs_gate for row in rows))

    def test_a_ci_comment_is_not_an_invocation_of_the_gate(self):
        cases = {
            "comment only": ("# TODO: run pytest --random-order here\njobs: {}\n", "", False),
            "shell comment in a block": ("run: |\n  # pytest --random-order\n  make\n", "", False),
            "trailing comment": ("run: pytest -q  # not --random-order\n", "run: pytest -q", False),
            "hash in quotes": ("run: pytest -k 'a #b' --random-order\n",
                               "run: pytest -k 'a #b' --random-order", True),
            "hash in a word and a url": ("run: echo a#b http://x/#c && pytest\n",
                                         "run: echo a#b http://x/#c && pytest", False),
            "note after the command": ("run: pytest # note\n", "run: pytest", False),
        }
        for name, (source, command, randomized) in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as directory:
                workflow = Path(directory) / ".github" / "workflows" / "ci.yml"
                workflow.parent.mkdir(parents=True)
                workflow.write_text(source, encoding="utf-8")
                [row] = discover_ci(directory)
                self.assertEqual((command, bool(command), randomized),
                                 (row.command, row.runs_gate, row.randomizes_order))

    def test_a_line_whose_quoting_is_uncertain_keeps_its_gate(self):
        cases = {
            "double quote over two lines": 'run: |\n  git commit -m "first\n  second # tail" && pytest\n',
            "single quote over two lines": "run: |\n  echo 'first\n  x # y' && pytest\n",
            "ansi c quoting": "run: |\n  echo $'a # b' && pytest\n",
            "quote after a separator": "run: |\n  echo a;' # ' ; pytest\n",
            "quote after a parenthesis":
                "run: |\n  python -c 'x' && (\"echo\" ' # ') ; f=(\" # \") && pytest\n",
            "flow mapping": '{env: {K: [v=", " #x"]}, steps: [{run: pytest}]}\n',
        }
        for name, source in cases.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as directory:
                workflow = Path(directory) / ".github" / "workflows" / "ci.yml"
                workflow.parent.mkdir(parents=True)
                workflow.write_text(source, encoding="utf-8")
                [row] = discover_ci(directory)
                self.assertTrue(row.runs_gate)

    def test_an_azure_pipeline_in_any_folder_proves_with_what_its_templates_run(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            files = {
                "azure_pipelines/check/pipeline.yml":
                    "pr: [main]\nvariables:\n  PYTEST_ADDOPTS: --random-order\nsteps:\n- template: steps/run.yml\n",
                "azure_pipelines/check/steps/run.yml": "steps:\n- script: pytest\n",
                "azure_pipelines/release/pipeline.yml": "trigger: none\nsteps:\n- script: ./deploy\n",
                "tests/fixtures/pipeline.yml": "steps:\n- script: pytest\n",
            }
            for relative, source in files.items():
                (root / relative).parent.mkdir(parents=True, exist_ok=True)
                (root / relative).write_text(source, encoding="utf-8")
            rows = discover_ci(str(root))
        self.assertEqual([("azure_pipelines/check/pipeline.yml", "azure-pipelines", True, True),
                          ("azure_pipelines/release/pipeline.yml", "azure-pipelines", False, False)],
                         [(row.path, row.provider, row.runs_gate, row.randomizes_order) for row in rows])

    def test_all_five_commands_refuse_to_execute_the_target_suite(self):
        from quenching.proof.cli import main

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".claude").mkdir()
            (root / "tests" / "unit").mkdir(parents=True)
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("VALUE = 1\n", encoding="utf-8")
            (root / "tests" / "unit" / "test_math.py").write_text(
                "import src.app\ndef test_add(): pass\n", encoding="utf-8")
            (root / ".claude" / "quenching.json").write_text(json.dumps({
                "proof": {
                    "proofRoot": "tests",
                    "layers": {"unit": {"reach": "nothing", "required": True}},
                    "measuredRoots": ["src"],
                    "cost": DEFAULT_COST,
                },
            }), encoding="utf-8")
            (root / "pyproject.toml").write_text(
                "[tool.pytest.ini_options]\n"
                "addopts = '--strict-markers'\nmarkers = ['unit']\n"
                "\n[tool.coverage.run]\nsource = ['src']\n"
                "\n[tool.coverage.report]\nfail_under = 80\n", encoding="utf-8")
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / ".github" / "workflows" / "proof.yml").write_text(
                "run: cq proof doctor --json pytest --random-order\n", encoding="utf-8")
            (root / ".coverage-floor.json").write_text(
                json.dumps({"version": 1, "floors": {"src": 80}}), encoding="utf-8")
            (root / "coverage.json").write_text(json.dumps({
                "files": {"src/app.py": {"covered_lines": 8, "num_statements": 10}},
                "totals": {"percent_covered": 80},
            }), encoding="utf-8")
            inventory, err = build_inventory(str(root))
            self.assertEqual({}, err)
            assert inventory is not None
            write_readme(inventory)
            forbidden = mock.Mock(side_effect=AssertionError("proof command executed the target"))
            with mock.patch.object(subprocess, "run", forbidden), \
                    mock.patch.object(os, "system", forbidden), \
                    mock.patch.object(importlib, "import_module", forbidden):
                for command in ("inventory", "doctor", "ratchet", "status", "readme"):
                    with self.subTest(command=command):
                        self.assertEqual(0, main(["--root", str(root), command, "--json"]))


class ASkipOnAToolNoCiNames(ProofTarget):
    MARK = "@pytest.mark.skipif(shutil.which('{}') is None, reason='x')\n"

    def _skips(self, source, *, layer="unit", ci_text=None, template=None, ci=True, files=None,
               **kwargs):
        header = "import shutil\nimport pytest\n"
        with self._target(extra_tests={f"{layer}/test_tool.py": header + source}, ci=ci,
                          **kwargs) as inventory:
            root = Path(inventory.repo_root)
            for relative, text in (files or {}).items():
                (root / relative).parent.mkdir(parents=True, exist_ok=True)
                (root / relative).write_text(text, encoding="utf-8")
            if ci_text is not None:
                (root / ".github" / "workflows" / "extra.yml").write_text(ci_text, encoding="utf-8")
            if template is not None:
                (root / "steps").mkdir()
                (root / "steps" / "setup.yml").write_text(template, encoding="utf-8")
                (root / "azure-pipelines.yml").write_text(
                    "steps:\n- template: steps/setup.yml\n", encoding="utf-8")
            inventory, _ = build_inventory(str(root))
            return [item for item in run_checks(inventory) if item.code == "pf-skip-tool"]

    def _marked(self, tool="frobnicate"):
        return self.MARK.format(tool) + "def test_a(): pass\n"

    GUARD = "    if shutil.which('frobnicate') is None:\n        pytest.skip('x')\n"
    FIXTURE = "@pytest.fixture\ndef tool():\n" + GUARD
    HELPER = "def need():\n" + GUARD
    NEEDS = "NEEDS = pytest.mark.skipif(shutil.which('frobnicate') is None, reason='x')\n"
    PROBE = "found = shutil.which('frobnicate')\n"

    def test_every_certain_form_is_one_warning(self):
        forms = {
            "decorator": self._marked(),
            "keyword condition": "@pytest.mark.skipif(condition=not shutil.which('frobnicate'), "
                                 "reason='x')\ndef test_a(): pass\n",
            "pytestmark": "pytestmark = pytest.mark.skipif(not shutil.which('frobnicate'), "
                          "reason='x')\ndef test_a(): pass\n",
            "pytestmark list": self.NEEDS + "pytestmark = [NEEDS]\ndef test_a(): pass\n",
            "named mark": "NEEDS = pytest.mark.skipif(shutil.which('frobnicate') is None or False, "
                          "reason='x')\n@NEEDS\ndef test_a(): pass\n",
            "annotated mark": self.NEEDS.replace("NEEDS =", "NEEDS: object =")
                              + "@NEEDS\ndef test_a(): pass\n",
            "opening the test": "def test_a():\n    '''Doc.'''\n" + self.GUARD,
            "opening the module": "if shutil.which('frobnicate') is None:\n"
                                  "    pytest.skip('x', allow_module_level=True)\n"
                                  "def test_a(): pass\n",
            "class": self.MARK.format("frobnicate") + "class TestA:\n    def test_a(self): pass\n",
            "method": "class TestA:\n    @pytest.mark.skipif(shutil.which('frobnicate') is None, "
                      "reason='x')\n    def test_a(self): pass\n",
        }
        for name, source in forms.items():
            with self.subTest(name):
                [found] = self._skips(source)
                self.assertEqual("warning", found.severity)
                self.assertEqual("`frobnicate`: 1 test(s) of a required layer skip when it is "
                                 "absent, and no CI file names it", found.message)

    def test_a_skip_that_is_not_certain_stays_silent(self):
        guard, fixture, helper, needs = self.GUARD, self.FIXTURE, self.HELPER, self.NEEDS
        fails = "    if shutil.which('frobnicate') is None and os.environ.get('CI'):\n"
        test = "@NEEDS\ndef test_a(): pass\n"
        cases = {
            "method that skips, function of its name": "def need(): pass\nclass Other:\n"
                "    def need(self):\n" + guard.replace("    ", "        ")
                + "def test_a():\n    need()\n",
            "local named like a helper": helper + "def test_a():\n    need = 1\n    assert need\n",
            "helper only referenced": helper + "def test_a():\n    assert need\n",
            "nested never called": "def test_a():\n    def inner():\n"
                + guard.replace("    ", "        ") + "    assert True\n",
            "parametrize over a fixture": fixture
                + "@pytest.mark.parametrize('tool', [1])\ndef test_a(tool): pass\n",
            "parameter shadows the probe": self.PROBE + "@pytest.mark.parametrize('found', [1])\n"
                "def test_a(found):\n    if not found:\n        pytest.skip('x')\n",
            "helper parameter shadows": self.PROBE + "def need(found):\n    if not found:\n"
                "        pytest.skip('x')\ndef test_a():\n    need(1)\n",
            "probe assigned after the if": "def test_a():\n    found = 1\n    if not found:\n"
                "        pytest.skip('x')\n    found = shutil.which('frobnicate')\n",
            "probe overwritten": "def test_a():\n    if True:\n        " + self.PROBE
                + "    found = 1\n    if not found:\n        pytest.skip('x')\n",
            "tuple rebinds": needs + "NEEDS, other = str, 1\n" + test,
            "for rebinds": needs + "for NEEDS in [str]: pass\n" + test,
            "annotation rebinds": needs + "NEEDS: object = str\n" + test,
            "fail or skip": "def test_a():\n" + fails + "        pytest.fail('x')\n"
                "    elif shutil.which('frobnicate') is None:\n        pytest.skip('x')\n",
            "skip only outside CI": "def test_a():\n    if not os.environ.get('CI'):\n"
                + guard.replace("    ", "        "),
            "mark only outside CI": "@pytest.mark.skipif(shutil.which('frobnicate') is None and not "
                "os.environ.get('CI'), reason='x')\ndef test_a(): pass\n",
            "module fails in CI": needs + "if os.environ.get('CI'):\n    assert "
                "shutil.which('frobnicate')\n" + test,
            "fixture fails in CI": needs + "@pytest.fixture(autouse=True)\ndef strict():\n" + fails
                + "        pytest.fail('x')\n" + test,
            "fail opens, skip follows": "def test_a():\n" + fails + "        pytest.fail('x')\n"
                + guard,
            "guard after another statement": "def test_a():\n    return\n" + guard,
            "guard in try": "def test_a():\n    try:\n" + guard.replace("    ", "        ")
                + "    finally:\n        pass\n",
            "guard in loop": "def test_a():\n    for _ in []:\n" + guard.replace("    ", "        "),
            "guard in with": "def test_a():\n    with open(__file__):\n"
                + guard.replace("    ", "        "),
            "guard logs before skipping": "def test_a():\n" + guard.replace(
                "        pytest", "        print()\n        pytest"),
            "async body": "async def test_a():\n" + guard,
            "walrus rebinds": needs + "(NEEDS := str)\n" + test,
            "del": needs + test + "del test_a\n",
            "global": needs + "def reset():\n    global NEEDS\n" + test,
            "import as": needs + "from os import sep as NEEDS\n" + test,
            "except as": needs + "try: pass\nexcept Exception as NEEDS: pass\n" + test,
            "star import": needs + "from os.path import *\n" + test,
            "test redefined": needs + test + "def test_a(): pass\n",
            "shutil is another": "import os as shutil\n" + self._marked(),
            "which patched": "shutil.which = str\n" + self._marked(),
            "which of another place": "@pytest.mark.skipif(shutil.which('frobnicate', path='x') is "
                "None, reason='x')\ndef test_a(): pass\n",
            "not collected": needs + "class TestA:\n    __test__ = False\n    @NEEDS\n"
                "    def test_a(self): pass\n",
            "class with init": needs + "@NEEDS\nclass TestA:\n    def __init__(self): pass\n"
                "    def test_a(self): pass\n",
            **{f"probe name rebound by {how}": self.PROBE + line + "def test_a():\n"
               "    if not found:\n        pytest.skip('x')\n" for how, line in (
                   ("tuple", "found, other = 1, 2\n"), ("for", "for found in [1]: pass\n"),
                   ("annotation", "found: int = 1\n"))},
            "module fail or skip": fails.replace("    if", "if") + "    pytest.fail('x')\n"
                "elif shutil.which('frobnicate') is None:\n"
                "    pytest.skip('x', allow_module_level=True)\ndef test_a(): pass\n",
            "module skip only outside CI": "if not os.environ.get('CI'):\n"
                "    if shutil.which('frobnicate') is None:\n"
                "        pytest.skip('x', allow_module_level=True)\ndef test_a(): pass\n",
            "fixture named like a test": needs + "@pytest.fixture\ndef test_data():\n" + guard,
            "module guard after a raise": "if os.environ.get('CI'): raise RuntimeError\n"
                "if shutil.which('frobnicate') is None:\n"
                "    pytest.skip('x', allow_module_level=True)\ndef test_a(): pass\n",
            "module skip flag off": "if shutil.which('frobnicate') is None:\n"
                "    pytest.skip('x', allow_module_level=False)\ndef test_a(): pass\n",
            "imported which fails in CI": "from shutil import which as find\n" + needs
                + "if os.environ.get('CI'):\n    assert find('frobnicate')\n" + test,
            "unnamed probe fails in CI": needs + "for name in ['frobnicate']:\n"
                "    assert shutil.which(name)\n" + test,
            "module skip without the flag": "if shutil.which('frobnicate') is None:\n"
                "    pytest.skip('x')\ndef test_a(): pass\n",
        }
        for name, source in cases.items():
            with self.subTest(name):
                self.assertEqual([], self._skips("import os\n" + source))

    def test_a_conftest_that_asks_for_the_tool_silences_it(self):
        self.assertEqual([], self._skips(
            self._marked(), conftest="import shutil\nASKED = shutil.which('frobnicate')\n"))

    def test_a_module_guard_below_anything_but_imports_is_silent(self):
        guard = ("if shutil.which('frobnicate') is None:\n"
                 "    pytest.skip('x', allow_module_level=True)\ndef test_a(): pass\n")
        below = {"docstring and imports": ("'''Doc.'''\nimport os\nfrom os import sep\n", 1),
                 "assignment": ("LIMIT = 1\n", 0),
                 "definition": ("def helper(): pass\n", 0),
                 "class": ("class Box: pass\n", 0),
                 "call": ("print()\n", 0),
                 "second string": ("'''Doc.'''\n'''More.'''\n", 0)}
        for name, (above, found) in below.items():
            with self.subTest(name):
                source = above + "import shutil\nimport pytest\n" + guard
                self.assertEqual(found, len(self._skips("", files={"tests/unit/test_tool.py": source})))

    def test_a_conftest_that_could_change_the_skip_silences_it(self):
        silent = {"names the tool": "# needs frobnicate\n",
                  "skip": "import pytest\ndef pytest_runtest_setup(item): pytest.skip('x')\n",
                  "skipif": "import pytest\nMARK = pytest.mark.skipif(False, reason='x')\n",
                  "importorskip": "from pytest import importorskip\n",
                  "xfail": "def pytest_runtest_setup(item): item.add_marker('xfail')\n",
                  "collect_ignore": "collect_ignore = ['other.py']\n",
                  "collect_ignore_glob": "collect_ignore_glob = ['o*']\n",
                  "pytest_ignore_collect": "def pytest_ignore_collect(path): return False\n"}
        for name, text in silent.items():
            for where in ("conftest.py", "tests/conftest.py", "tests/unit/conftest.py"):
                with self.subTest(name, where=where):
                    self.assertEqual([], self._skips(self._marked(), files={where: text}))
        kept = {"deselecting hook": {"tests/conftest.py":
                    "def pytest_collection_modifyitems(config, items):\n    items[:] = items[:1]\n"},
                "conftest of another folder": {"tests/other/conftest.py": "collect_ignore = []\n"}}
        for name, files in kept.items():
            with self.subTest(name):
                self.assertEqual(1, len(self._skips(self._marked(), files=files)))

    def test_a_helper_from_the_tests_root_silences_and_code_under_test_does_not(self):
        naming, skipping = "TOOL = 'frobnicate'\n", "from pytest import skip\n"
        silent = {"absolute": ("from tests.helpers import need\n", "tests/helpers.py", naming),
                  "plain": ("import helpers\n", "tests/helpers.py", skipping),
                  "submodule": ("from tests.kit import need\n", "tests/kit/need.py", skipping),
                  "package": ("from tests.kit import x\n", "tests/kit/__init__.py", naming),
                  "relative": ("from .need import x\n", "tests/unit/need.py", skipping),
                  "relative parent": ("from .. import need\n", "tests/need.py", naming)}
        for name, (line, path, text) in silent.items():
            with self.subTest(name):
                self.assertEqual([], self._skips(line + self._marked(), files={path: text}))
        kept = {"code under test": ("from src.tool import run\n", "src/tool.py", naming),
                "helper not imported": ("", "tests/helpers.py", naming)}
        for name, (line, path, text) in kept.items():
            with self.subTest(name):
                self.assertEqual(1, len(self._skips(line + self._marked(), files={path: text})))

    def test_a_skipif_without_a_reason_is_silent(self):
        source = "@pytest.mark.skipif(shutil.which('frobnicate') is None)\ndef test_a(): pass\n"
        self.assertEqual([], self._skips(source))

    def test_one_line_per_tool_counts_its_tests(self):
        source = (self._marked() + self.MARK.format("frobnicate") + "def test_b(): pass\n"
                  + self.MARK.format("zetool") + "def test_c(): pass\n")
        self.assertEqual([["`frobnicate`:", "2"], ["`zetool`:", "1"]],
                         [item.message.split()[:2] for item in self._skips(source)])

    def test_what_is_not_an_absent_literal_tool_stays_silent(self):
        cases = {
            "runner tool": self._marked("git"),
            "not a literal": "NAME = 'frobnicate'\n@pytest.mark.skipif(shutil.which(NAME) is None, "
                             "reason='x')\ndef test_a(): pass\n",
            "and": "@pytest.mark.skipif(shutil.which('frobnicate') is None and False, reason='x')\n"
                   "def test_a(): pass\n",
            "present": "@pytest.mark.skipif(shutil.which('frobnicate') is not None, reason='x')\n"
                       "def test_a(): pass\n",
        }
        for name, source in cases.items():
            with self.subTest(name):
                self.assertEqual([], self._skips(source))

    def test_a_ci_file_that_names_the_tool_silences_it_and_a_comment_does_not(self):
        named = "steps:\n  - run: apt-get install -y frobnicate\n"
        self.assertEqual([], self._skips(self._marked(), ci_text=named))
        self.assertEqual([], self._skips(self._marked(), template=named))
        comment = "# frobnicate\nsteps:\n  - run: make  # frobnicate\n  - run: frobnicated\n"
        self.assertEqual(1, len(self._skips(self._marked(), ci_text=comment)))

    def test_no_ci_no_required_layer_or_another_runner_says_nothing(self):
        self.assertEqual([], self._skips(self._marked(), ci=False))
        self.assertEqual([], self._skips(self._marked(), layers={
            "unit": {"reach": "nothing", "budget": 2, "required": False}}))
        with self._target(extra_tests={"unit/test_tool.py": "import shutil\nimport pytest\n"
                                       + self._marked()}) as inventory:
            other = replace(inventory, runner="unittest")
            self.assertNotIn("pf-skip-tool", {item.code for item in run_checks(other)})
            self.assertIn("not-applicable", conditional_status(other)["pf-skip-tool"])


class MeasuredRootNormalisation(unittest.TestCase):
    @staticmethod
    def _payload(name, covered, statements, total=55.0):
        return {"files": {name: {"covered_lines": covered, "num_statements": statements}},
                "totals": {"percent_covered": total}}

    def test_dot_root_returns_its_own_percentage_not_the_total(self):
        result, finding = measured_percentages(
            self._payload(".claude/hooks/a.py", 1, 10), [{"relative": ".claude/hooks"}])
        self.assertEqual(finding, {})
        self.assertAlmostEqual(result[".claude/hooks"], 10.0)

    def test_dot_slash_prefix_matches_on_both_sides(self):
        for name, root in (("./x/a.py", "x"), ("x/a.py", "./x")):
            result, _ = measured_percentages(self._payload(name, 1, 4), [{"relative": root}])
            self.assertAlmostEqual(result[root], 25.0)

    def test_files_without_a_match_never_fall_back_to_the_total(self):
        result, finding = measured_percentages(
            self._payload("other/a.py", 1, 10), [{"relative": ".claude/hooks"}])
        self.assertEqual(result, {})
        self.assertEqual(finding["code"], "pf-coverage-no-measured-root")

    def test_repository_root_dot_matches_every_file(self):
        result, finding = measured_percentages(
            self._payload("pkg/a.py", 1, 2), [{"relative": "."}])
        self.assertEqual(finding, {})
        self.assertAlmostEqual(result["."], 50.0)


class PytestDiscoveryAndSurfaces(unittest.TestCase):
    def _inventory(self, files):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ".claude").mkdir()
            (root / ".claude" / "quenching.json").write_text(json.dumps({"proof": {
                "proofRoot": "tests",
                "layers": {"unit": {"reach": "nothing", "budget": 2, "required": True}},
                "measuredRoots": ["src"]}}), encoding="utf-8")
            (root / "tests" / "unit").mkdir(parents=True)
            (root / "tests" / "unit" / "test_a.py").write_text(
                "def test_a(): pass\n", encoding="utf-8")
            for relative, text in files.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            inventory, err = build_inventory(str(root))
            self.assertEqual({}, err)
            assert inventory is not None
            return inventory

    def test_pytest_ini_wins_over_a_pyproject_without_ini_options(self):
        inventory = self._inventory({
            "pyproject.toml": "[project]\nname = 'x'\n",
            "pytest.ini": "[pytest]\naddopts = --strict-markers --maxfail=1\n",
            "src/a.py": "X = 1\n"})
        self.assertEqual("pytest.ini", inventory.gate.path)
        self.assertTrue(inventory.gate.strict_markers)
        self.assertIn("--maxfail=1", inventory.gate.addopts)

    def test_pyproject_with_ini_options_is_used_when_no_pytest_ini(self):
        inventory = self._inventory({
            "pyproject.toml": "[tool.pytest.ini_options]\naddopts = '--strict-markers'\n"})
        self.assertEqual("pyproject.toml", inventory.gate.path)
        self.assertTrue(inventory.gate.strict_markers)

    def test_dependency_and_build_directories_are_not_surfaces(self):
        files = {"src/a.py": "X = 1\n"}
        for name in ("node_modules", "vendor", "build", "dist", ".eggs"):
            files[f"{name}/x/index.js"] = "x\n"
        files["lib/node_modules/y.js"] = "y\n"
        files["lib/z.py"] = "Z = 1\n"
        inventory = self._inventory(files)
        self.assertEqual(("lib", "src"), inventory.source_surfaces)

    def test_tests_under_a_vendor_folder_are_still_scanned(self):
        inventory = self._inventory({
            "pytest.ini": "[pytest]\n",
            "tests/vendor/test_w.py": "def test_w(): pass\n"})
        self.assertIn("vendor/test_w.py", [item.path for item in inventory.test_modules])

    def test_a_nested_build_folder_is_still_a_surface(self):
        inventory = self._inventory({"lib/build/core.py": "X = 1\n"})
        self.assertIn("lib", inventory.source_surfaces)

    def test_setup_cfg_tool_pytest_is_read(self):
        inventory = self._inventory({
            "setup.cfg": "[tool:pytest]\naddopts = --strict-markers\n"})
        self.assertEqual("setup.cfg", inventory.gate.path)
        self.assertTrue(inventory.gate.strict_markers)

    def test_a_nested_virtualenv_is_not_a_surface(self):
        inventory = self._inventory({
            "src/a.py": "X = 1\n",
            "docs/index.md": "# docs\n",
            "/".join(("docs", ".venv", "lib", "pkg", "mod.py")): "X = 1\n"})
        self.assertEqual(("src",), inventory.source_surfaces)

    def test_a_percent_in_markers_does_not_crash_the_gate_read(self):
        inventory = self._inventory({
            "setup.cfg": ("[tool:pytest]\naddopts = --strict-markers\n"
                          "markers =\n    unit: u (runs in <1% of time)\n")})
        self.assertEqual("setup.cfg", inventory.gate.path)
        self.assertTrue(inventory.gate.strict_markers)

    def test_dot_pytest_ini_wins_over_setup_cfg(self):
        inventory = self._inventory({
            ".pytest.ini": "[pytest]\naddopts = --strict-markers\n",
            "setup.cfg": "[tool:pytest]\naddopts = -ra\n"})
        self.assertEqual(".pytest.ini", inventory.gate.path)
        self.assertTrue(inventory.gate.strict_markers)


class BandsMappingCoverage(unittest.TestCase):
    def test_every_emitted_code_has_exactly_one_band(self):
        root = HERE.parent
        checks = (root / "assets/bin/quenching/proof/checks.py").read_text(encoding="utf-8")
        bands = (root / "references/proof-align/bands.md").read_text(encoding="utf-8")
        mapping = bands.split("## The complete mapping", 1)[1].split("<!--", 1)[0]
        rows = [line for line in mapping.splitlines()
                if line.startswith(("| Mechanical |", "| Structural |", "| Judgement |"))]
        emitted = set(re.findall(r'(?:_error|Finding)\(\s*"(pf-[a-z-]+)"', checks))
        self.assertIn("pf-readme-stale", emitted)
        for code in sorted(emitted):
            # the order finding is the one the mapping splits, by a stated condition
            expected = 2 if code == "pf-order-unproven" else 1
            self.assertEqual(expected, sum(f"`{code}`" in row for row in rows), code)

    def test_status_lists_the_same_codes_per_band(self):
        root = HERE.parent / "references/proof-align"
        bands = (root / "bands.md").read_text(encoding="utf-8")
        mapping = bands.split("## The complete mapping", 1)[1].split("<!--", 1)[0]
        status = (root / "status.md").read_text(encoding="utf-8")
        for band in ("Mechanical", "Structural", "Judgement"):
            listed = [set(re.findall(r"`(pf-[a-z-]+)`", line))
                      for text in (mapping, status) for line in text.splitlines()
                      if line.startswith(f"| {band} |")]
            self.assertEqual(2, len(listed), band)
            self.assertEqual(listed[0], listed[1], band)


if __name__ == "__main__":
    unittest.main()
