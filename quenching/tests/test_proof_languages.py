"""The proof front in projects of other languages: what it recognises, and what it leaves alone."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import
from quenching.proof import inventory as proof_inventory
from quenching.proof.checks import conditional_status, run_checks
from quenching.proof.ci import discover_ci
from quenching.proof.cli import main
from quenching.proof.inventory import build_inventory

PYTHON_ONLY = {"pf-unmarked", "pf-empty-layer", "pf-skip-tool", "pf-untested-entrypoint"}


def _tree(root: Path, manifest: str, ci: str | None, proof: dict | None = None,
          files: dict | None = None) -> None:
    content = {
        manifest: "{}\n",
        ".agents/quenching.json": json.dumps({"proof": {
            "layers": {"unit": {"required": True}}, **(proof or {})}}),
        "tests/unit/.keep": "",
        **(files or {}),
    }
    if ci is not None:
        content[".github/workflows/ci.yml"] = f"jobs:\n  t:\n    steps:\n      - run: {ci}\n"
    for name, text in content.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")


def _read(manifest, ci, proof=None, files=None):
    with tempfile.TemporaryDirectory() as directory:
        _tree(Path(directory), manifest, ci, proof, files)
        inventory, error = build_inventory(directory)
        assert not error, error
        return inventory, {item.code for item in run_checks(inventory)}, conditional_status(inventory)


class ProjectsOfOtherLanguages(unittest.TestCase):
    CASES = (("package.json", "npm test"), ("package.json", "CI=true yarn run test:ci"),
             ("go.mod", "go test -race ./..."), ("pom.xml", "./mvnw -B verify"),
             ("build.gradle", "./gradlew check"), ("App.sln", "dotnet test --no-build"),
             ("Cargo.toml", "cargo nextest run"), ("Gemfile", "bundle exec rspec"),
             ("go.mod", "make test"))

    def test_the_ci_command_of_each_language_is_the_gate(self):
        for manifest, command in self.CASES:
            with self.subTest(command=command):
                inventory, codes, conditional = _read(manifest, command)
                self.assertTrue(inventory.ci[0].runs_gate)
                self.assertNotIn("pf-no-ci", codes)
                self.assertNotIn("pf-no-ci", conditional)

    def test_a_python_only_check_answers_not_applicable_once(self):
        inventory, codes, conditional = _read("go.mod", "go test ./...")
        self.assertEqual("other", inventory.runner)
        self.assertFalse(codes & PYTHON_ONLY)
        self.assertEqual(PYTHON_ONLY, {code for code, text in conditional.items()
                                       if text.startswith("not-applicable")})

    def test_order_is_read_from_a_flag_or_taken_from_a_declaration(self):
        for command in ("go test -shuffle=on ./...", "npx jest --randomize",
                        "bundle exec rspec --order random"):
            with self.subTest(command=command):
                self.assertNotIn("pf-order-unproven", _read("go.mod", command)[1])
        self.assertIn("pf-order-unproven", _read("package.json", "npm test")[1])
        self.assertNotIn("pf-order-unproven", _read(
            "package.json", "npm test", {"orderProof": "jest runs files in isolation"})[1])

    def test_an_unmeasured_floor_is_a_note_with_or_without_the_file(self):
        for files in ({"src/a.go": "package a\n"},
                      {"src/a.go": "package a\n", ".coverage-floor.json": "{}"},
                      {"src/a.go": "package a\n", ".agents/quenching/assets/bin/cq.py": ""}):
            with self.subTest(files=files):
                _, codes, conditional = _read("go.mod", "go test ./...",
                                              {"measuredRoots": ["src"]}, files)
                self.assertNotIn("pf-no-floor", codes)
                self.assertTrue(conditional["pf-no-floor"].startswith("undetermined"))

    def test_any_python_or_a_coverage_artifact_keeps_the_floor_an_error(self):
        for name, text in (("tools/gen.py", ""), ("web/notebook.ipynb", "{}"),
                           ("svc/pyproject.toml", ""), ("requirements-dev.txt", ""),
                           (".github/scripts/release.py", ""), ("vendor/lib.py", ""),
                           ("bin/tool", "#!/usr/bin/env python3\n"),
                           ("coverage.json", "{}"), ("coverage/coverage.json", "{}"),
                           ("SConstruct", ""), ("lib/SConscript", ""),
                           ("requirements/base.txt", ""),
                           ("environment.yml", "dependencies:\n  - python=3.12\n"),
                           ("env/environment.yaml", "dependencies: [Python]\n"),
                           ("bin/run", "#!/usr/bin/env pypy3\n")):
            with self.subTest(name=name):
                codes = _read("package.json", "npm test", {"measuredRoots": ["src"]},
                              {"src/a.js": "", name: text})[1]
                self.assertIn("pf-no-floor", codes)

    def test_a_tree_that_cannot_be_read_keeps_the_floor_an_error(self):
        for make in (lambda root: (root / "gone").symlink_to(root / "nowhere"),
                     lambda root: (root / "linked").symlink_to(root / "src")):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                _tree(root, "go.mod", "go test ./...", {"measuredRoots": ["src"]},
                      {"src/a.go": "package a\n"})
                make(root)
                self.assertIn("pf-no-floor", {item.code for item in
                                              run_checks(build_inventory(directory)[0])})

    def test_a_directory_named_like_a_manifest_keeps_the_floor_an_error(self):
        codes = _read("README.md", "make test", {"measuredRoots": ["src"]},
                      {"src/a.go": "", "go.mod/.keep": ""})[1]
        self.assertIn("pf-no-floor", codes)

    def test_a_floor_the_ratchet_measured_is_not_called_unmeasured(self):
        report = {"files": {"src/b.py": {"summary": {"covered_lines": 1, "num_statements": 2}}},
                  "totals": {"percent_covered": 50}}
        with tempfile.TemporaryDirectory() as directory:
            _tree(Path(directory), "go.mod", "go test ./...", {"measuredRoots": ["src"]},
                  {"src/b.py": "a = 1\nb = 2\n", "coverage.json": json.dumps(report),
                   ".coverage-floor.json": json.dumps({"floors": {"src": 90}})})
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(1, main(["--root", directory, "ratchet"]))
            self.assertIn("pf-floor-regressed", output.getvalue())
            conditional = conditional_status(build_inventory(directory)[0])
            self.assertNotIn("pf-no-floor", conditional)

    def test_an_artifact_the_ratchet_cannot_read_is_named_in_the_note(self):
        for text in ("", "broken", "{}"):
            with self.subTest(text=text):
                conditional = _read("go.mod", "go test ./...", {"measuredRoots": ["src"]},
                                    {"src/a.go": "package a\n", "coverage.json": text})[2]
                self.assertIn("refuses `coverage.json`", conditional["pf-no-floor"])

    def test_without_a_manifest_the_floor_stays_an_error(self):
        codes = _read("README.md", "make test", {"measuredRoots": ["src"]}, {"src/a.go": ""})[1]
        self.assertIn("pf-no-floor", codes)

    def test_doctor_and_status_pass_without_python_and_fail_with_it(self):
        proof = {"measuredRoots": ["src"], "layers": {}, "orderProof": "the runner isolates files",
                 "cost": {"tempRoot": "isolated", "workers": "auto", "rerun": "go test -run x",
                          "scopes": {"task": "go test <path>", "close": "go test -short ./...",
                                     "ci": "go test ./..."}}}
        for extra, expected in (({}, 0), ({"tools/gen.py": ""}, 1)):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                _tree(Path(directory), "go.mod", "go test ./...", proof,
                      {"src/a.go": "package a\n", **extra})
                with contextlib.redirect_stdout(io.StringIO()):
                    main(["--root", directory, "readme", "--write"])
                    for verb in ("doctor", "status"):
                        output = io.StringIO()
                        with contextlib.redirect_stdout(output):
                            code = main(["--root", directory, verb])
                        self.assertEqual(expected, code, output.getvalue())

    def test_one_command_scans_once_and_the_next_one_scans_again(self):
        with tempfile.TemporaryDirectory() as directory:
            _tree(Path(directory), "go.mod", "go test ./...", {"measuredRoots": ["src"]},
                  {"src/a.go": "package a\n"})

            def doctor() -> str:
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    main(["--root", directory, "doctor"])
                return output.getvalue()

            with mock.patch.object(proof_inventory, "python_free",
                                   wraps=proof_inventory.python_free) as scan:
                self.assertNotIn("(pf-no-floor)", doctor())
                self.assertEqual(1, scan.call_count)
                Path(directory, "gen.py").write_text("", encoding="utf-8")
                self.assertIn("(pf-no-floor)", doctor())
                self.assertEqual(2, scan.call_count)

    def test_the_gate_of_a_mixed_repository_is_undetermined(self):
        files = {"go.mod": "module a\n"}
        inventory, _, conditional = _read("package.json", "npm test", files=files)
        self.assertTrue(inventory.ci[0].runs_gate)
        self.assertIn("Go, Node", conditional["pf-no-ci"])
        declared = {"cost": {"scopes": {"ci": "npm test"}}}
        self.assertNotIn("pf-no-ci", _read("package.json", "npm test", declared, files)[2])

    def test_text_status_prints_the_conditional_notes_of_every_runner(self):
        for manifest, command, note in (("go.mod", "go test ./...", "pf-empty-layer"),
                                        ("pyproject.toml", "pytest", "pf-untested-entrypoint")):
            with self.subTest(manifest=manifest), tempfile.TemporaryDirectory() as directory:
                _tree(Path(directory), manifest, command)
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    main(["--root", directory, "status"])
                self.assertIn(f"[note ] {note}", output.getvalue())

    def test_an_unrecognised_ci_is_could_not_tell_and_not_an_error(self):
        for command in ("./build/verify.sh", "npm install jest", "mvn package -DskipTests",
                        "npm run test-data"):
            with self.subTest(command=command):
                _, codes, conditional = _read("package.json", command)
                self.assertNotIn("pf-no-ci", codes)
                self.assertTrue(conditional["pf-no-ci"].startswith("undetermined"))

    def test_no_ci_definition_at_all_stays_an_error(self):
        self.assertIn("pf-no-ci", _read("package.json", None)[1])

    def test_the_declared_ci_scope_is_the_gate_and_carries_its_order_flag(self):
        inventory, codes, _ = _read(
            "pyproject.toml", "bash ci/run-checks.sh --random-order",
            {"cost": {"scopes": {"ci": "bash ci/run-checks.sh"}}})
        self.assertTrue(inventory.ci[0].runs_gate)
        self.assertNotIn("pf-order-unproven", codes)


class PythonProjects(unittest.TestCase):
    def test_a_python_project_keeps_its_checks(self):
        inventory, codes, _ = _read("pyproject.toml", "pytest")
        self.assertEqual("pytest", inventory.runner)
        self.assertIn("pf-empty-layer", codes)

    def test_unittest_has_no_markers_to_enable(self):
        inventory, codes, conditional = _read(
            "pyproject.toml", "python -m unittest",
            files={"tests/unit/test_a.py": "import unittest\n"})
        self.assertEqual("unittest", inventory.runner)
        self.assertNotIn("pf-unmarked", codes)
        self.assertIn("pf-unmarked", conditional)

    def test_an_order_proof_that_is_not_a_sentence_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            _tree(Path(directory), "go.mod", None, {"orderProof": True})
            self.assertEqual("pf-config-invalid", build_inventory(directory)[1]["code"])


class AnotherLanguagesRunnerInAPythonProject(unittest.TestCase):
    """A JavaScript suite in CI says nothing about the Python one."""

    PYTHON = {"tests/unit/test_a.py": "import pytest\n"}

    def test_it_is_neither_the_gate_nor_the_order_proof(self):
        for command in ("cd web && npx jest --randomize", "npm test",
                        "go test -shuffle=on ./..."):
            with self.subTest(command=command):
                inventory, codes, conditional = _read("pyproject.toml", command, files=self.PYTHON)
                self.assertFalse(any(row.runs_gate for row in inventory.ci))
                self.assertIn("pf-order-unproven", codes)
                self.assertIn("another runner", conditional["pf-no-ci"])

    def test_its_order_flag_does_not_prove_the_python_gate(self):
        codes = _read("pyproject.toml", "pytest && npx jest --randomize", files=self.PYTHON)[1]
        self.assertIn("pf-order-unproven", codes)

    def test_python_tests_outside_the_proof_root_keep_the_project_python(self):
        for files in ({"src/app/test_a.py": "import pytest\n"}, {"src/conftest.py": ""}):
            with self.subTest(files=files):
                inventory, codes, _ = _read("package.json", "npm test", files=files)
                self.assertEqual("pytest", inventory.runner)
                self.assertIn("pf-order-unproven", codes)

    def test_a_dependency_folder_is_no_evidence_of_python(self):
        files = {"node_modules/x/conftest.py": "", ".tools/test_a.py": "import pytest\n"}
        self.assertEqual("other", _read("package.json", "npm test", files=files)[0].runner)


class OtherProviders(unittest.TestCase):
    def test_jenkins_is_read_and_its_comments_are_not(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "Jenkinsfile").write_text("// sh 'npm test'\nsh 'mvn verify'\n",
                                                      encoding="utf-8")
            [row] = discover_ci(directory)
            self.assertEqual("sh 'mvn verify'", row.command)


if __name__ == "__main__":
    unittest.main()
