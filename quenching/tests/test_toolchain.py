"""Executable proofs for the toolchain probe, inventory and C1 finding vocabulary."""
from __future__ import annotations

import json
import contextlib
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.toolchain.cli import main
from quenching.toolchain.doctor import doctor


HERE = pathlib.Path(__file__).resolve().parent
GOLDEN = HERE / "fixtures" / "golden" / "toolchain-results.json"
CQ = HERE.parent / "assets" / "bin" / "cq"


class ToolchainResults(unittest.TestCase):
    def _run(self, files: dict[str, str]) -> tuple[dict, int]:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            for name, content in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
            payload, err, code = doctor(str(root))
            self.assertEqual({}, err)
            assert payload is not None
            return payload, code

    def test_absent_is_explicit_not_applicable(self):
        payload, code = self._run({})
        self.assertEqual(0, code)
        self.assertEqual("not-applicable", payload["applicability"]["state"])
        self.assertIsNone(payload["inventory"])
        self.assertEqual([], payload["findings"])

    def test_conformant_inventory_is_stable_and_read_only(self):
        payload, code = self._run({
            "pyproject.toml": (
                "[project]\nname = 'demo'\nversion = '1.0'\nrequires-python = '>=3.11'\n"
                "[build-system]\nbuild-backend = 'setuptools.build_meta'\n"
                "[tool.ruff]\nline-length = 88\n"),
            "uv.lock": "version = 1\n[[package]]\nname = 'demo'\nversion = '1.0'\n",
            ".python-version": "3.11\n",
        })
        self.assertEqual(0, code)
        self.assertTrue(payload["ok"])
        self.assertEqual(["pyproject.toml"],
                         [item["path"] for item in payload["inventory"]["manifests"]])
        self.assertEqual(["uv.lock"],
                         [item["path"] for item in payload["inventory"]["locks"]])
        self.assertEqual([".python-version"],
                         [item["path"] for item in payload["inventory"]["languagePins"]])
        self.assertEqual([], payload["findings"])

    def test_mechanical_results_cover_lock_duplicate_and_generated_drift(self):
        payload, code = self._run({
            "pyproject.toml": (
                "# quenching-arbiters-sha256 " + "0" * 64 + "\n"
                "# quenching-arbiters-data {\"artifact\":\"pyproject.toml\",\"entries\":[]}\n"
                "[project]\nname = 'demo'\n[tool.uv]\npackage = false\n"
                "[tool.prettier]\nsemi = false\n"),
            "package.json": '{"name":"demo","prettier":{"semi":true}}\n',
            "package-lock.json": '{\n',
            "uv.lock": "version = 1\n",
        })
        self.assertEqual(1, code)
        self.assertEqual({"tc-lock-stale", "tc-config-duplicate", "tc-generated-stale"},
                         {item["code"] for item in payload["findings"]})
        self.assertTrue(all(item["band"] == "Mechanical" for item in payload["findings"]))

    def test_structural_results_cover_runtime_pin_backend_and_arbiter(self):
        payload, code = self._run({
            "pyproject.toml": (
                "[project]\nname = 'demo'\nrequires-python = '>=3.11'\n"
                "[dependency-groups]\ndev = ['ruff>=1.0']\n"
                "[tool.pytest]\naddopts = ''\n"),
            ".python-version": "3.10\n",
        })
        self.assertEqual(1, code)
        codes = {item["code"] for item in payload["findings"]}
        self.assertEqual({"tc-runtime-drift", "tc-tool-unpinned", "tc-build-backend-missing",
                          "tc-key-unarbitered"}, codes)
        self.assertTrue(all(item["band"] == "Structural" for item in payload["findings"]))

    def test_a_pin_above_a_floor_is_not_runtime_drift(self):
        for floor, pin in ((">=3.11", "3.13\n"), (">=3.11", "3.11.9\n"), ("> 3.10", "3.12\n")):
            with self.subTest(floor=floor, pin=pin):
                payload, _ = self._run({
                    "pyproject.toml": (
                        f"[project]\nname = 'demo'\nrequires-python = '{floor}'\n"
                        "[tool.uv]\npackage = false\n"),
                    ".python-version": pin,
                })
                self.assertNotIn("tc-runtime-drift",
                                 {item["code"] for item in payload["findings"]})

    def test_exact_declarations_that_differ_are_still_runtime_drift(self):
        payload, _ = self._run({
            "package.json": '{"name":"demo","engines":{"node":"18"}}\n',
            ".nvmrc": "20\n",
        })
        drift = [item for item in payload["findings"] if item["code"] == "tc-runtime-drift"]
        self.assertEqual(1, len(drift))
        self.assertIn("package.json=18", drift[0]["message"])

    def test_a_pin_below_the_floor_names_the_floor(self):
        payload, _ = self._run({
            "pyproject.toml": (
                "[project]\nname = 'demo'\nrequires-python = '>=3.11'\n[tool.uv]\npackage = false\n"),
            ".python-version": "3.10\n",
        })
        drift = [item for item in payload["findings"] if item["code"] == "tc-runtime-drift"]
        self.assertEqual(1, len(drift))
        self.assertIn("pyproject.toml=>=3.11", drift[0]["message"])

    def _drift(self, declared: str, pin: str) -> list[str]:
        """The drift messages of a Node (`node `-prefixed) or Python declaration beside its pin."""
        if declared.startswith("node "):
            files = {"package.json": json.dumps({"name": "demo", "engines": {"node": declared[5:]}}),
                     ".nvmrc": pin + "\n"}
        else:
            files = {"pyproject.toml": f"[project]\nname = 'demo'\nrequires-python = '{declared}'\n",
                     ".python-version": pin + "\n"}
        payload, _ = self._run(files)
        return [item["message"] for item in payload["findings"] if item["code"] == "tc-runtime-drift"]

    def test_a_pin_the_declaration_accepts_is_not_runtime_drift(self):
        for declared, pin in (
                ("node 20.x", "v20.11.0"), ("node 20", "20.11.0"), ("node 20.11.0", "20"),
                ("node ^20.0.0", "20.11.0"), ("node ~20.1", "20.1.4"), ("node >=20.10", "20"),
                ("node >=18 <21", "20.11.0"), ("node 18 - 20", "20.11.0"),
                ("node ^18 || ^20", "20.11.0"), ("node 18.x || 20.x", "20"), ("node *", "20"),
                ("node >=20", "lts/-1"), ("node <21", "20"),
                ("<4,>=3.10", "3.12.4"), (">=3.10,<4", "3.12.4"), ("~=3.10", "3.12"),
                ("==3.12.*", "3.12.4"), ("!=3.11.0,>=3.10", "3.12"), (">=3.10", "cpython-3.12.4")):
            with self.subTest(declared=declared, pin=pin):
                self.assertEqual([], self._drift(declared, pin))

    def test_a_pin_the_declaration_surely_refuses_is_still_runtime_drift(self):
        for declared, pin in (
                ("node 20.x", "v18.19.0"), ("node 18", "20.11.0"), ("node 20.10.0", "20.11.0"),
                ("node ^20.0.0", "18.19.0"), ("node >=18 <21", "16"), ("node >=20", "v18"),
                ("<4,>=3.10", "3.9.18"), (">=3.10,<4", "3.9"), ("~=3.10", "3.9"),
                ("==3.12.*", "3.11.2"), (">=3.10", "pypy3.9-7.3.16"), (">=3.14", "3.13.0rc1")):
            with self.subTest(declared=declared, pin=pin):
                self.assertEqual(1, len(self._drift(declared, pin)))

    def test_a_single_major_range_is_compared_by_its_major_only(self):
        for declared, pin, drifts in (
                ("^18", "20", 1), ("^18.17.0", "v20.11.0", 1), ("~18.17", "20.11.0", 1),
                ("~18", "20", 1), ("18.x", "20.11.0", 1), ("^20", "18", 1), ("~20.1", "18", 1),
                ("^20", "20.11", 0), ("^20.5.0", "20.3.0", 0), ("~20.1", "20.4", 0),
                ("20.x", "20", 0), ("^18 || ^20", "22", 0), ("18 - 20", "22", 0), ("<18", "20", 0)):
            with self.subTest(declared=declared, pin=pin):
                self.assertEqual(drifts, len(self._drift("node " + declared, pin)))

    def test_a_comment_or_virtualenv_suffix_does_not_hide_the_pin(self):
        for declared, pin, drifts in (
                ("node >=20", "v18.19.0 # lts", 1), ("node ^20", "18 # a || b", 1),
                (">=3.10", "3.9.18 # x", 1), (">=3.10", "3.9.18/envs/app", 1),
                ("node >=20", "v20.11.0 # lts", 0), (">=3.10", "3.12.4/envs/app", 0),
                ("node >=20", "lts/iron # 18", 0), ("node >=20", "^18 # x", 0), (">=3.10", "app", 0)):
            with self.subTest(declared=declared, pin=pin):
                self.assertEqual(drifts, len(self._drift(declared, pin)))

    def test_the_drift_message_quotes_both_declarations_as_written(self):
        self.assertEqual(["runtime declarations disagree: package.json=^20.0.0, .nvmrc=v18.19.0"],
                         self._drift("node ^20.0.0", "v18.19.0"))

    def test_two_manifest_floors_that_differ_are_still_runtime_drift(self):
        for other, expected in ((">=3.8", True), (">=3", True), (">=3.10", False), (">=3.10,<4", False)):
            with self.subTest(other=other):
                codes = self._codes({
                    "pyproject.toml": "[project]\nname = 'demo'\nrequires-python = '>=3.10'\n",
                    "setup.cfg": f"[options]\npython_requires = {other}\n",
                })
                self.assertEqual(expected, "tc-runtime-drift" in codes)

    def test_the_command_says_ok_on_a_correct_project(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / "pyproject.toml").write_text("[tool.ruff]\nline-length = 88\n", encoding="utf-8")
            (root / "package.json").write_text(
                '{"name":"demo","engines":{"node":"^20.0.0"}}\n', encoding="utf-8")
            (root / ".nvmrc").write_text("20.11.0\n", encoding="utf-8")
            run = subprocess.run(
                [sys.executable, str(CQ), "--root", raw, "toolchain", "doctor"],
                capture_output=True, text=True, check=False)
            self.assertEqual(0, run.returncode, run.stdout + run.stderr)
            self.assertIn("OK — no findings", run.stdout)

    def _codes(self, files: dict[str, str]) -> set[str]:
        payload, _ = self._run(files)
        return {item["code"] for item in payload["findings"]}

    def test_a_tool_only_pyproject_needs_no_build_backend(self):
        payload, code = self._run({"pyproject.toml": "[tool.ruff]\nline-length = 88\n"})
        self.assertEqual((0, []), (code, payload["findings"]))

    def test_a_project_without_backend_or_an_unreadable_manifest_is_still_accused(self):
        for text in ("[project]\nname = 'demo'\n", "[project]\n", "[project\n"):
            with self.subTest(text=text):
                self.assertIn("tc-build-backend-missing", self._codes({"pyproject.toml": text}))

    def test_exact_pinned_python_dev_dependency_is_not_unpinned(self):
        payload, _ = self._run({
            "pyproject.toml": (
                "[project]\nname = 'demo'\n[tool.uv]\npackage = false\n"
                "[dependency-groups]\ndev = ['pytest==8.0.0', 'httpx[cli]==0.27.0']\n"),
        })
        self.assertNotIn("tc-tool-unpinned", {item["code"] for item in payload["findings"]})

    def test_loose_python_dev_dependency_stays_unpinned_by_name(self):
        payload, _ = self._run({
            "pyproject.toml": (
                "[project]\nname = 'demo'\n[tool.uv]\npackage = false\n"
                "[dependency-groups]\ndev = ['pytest==8.0.0', 'ruff>=1.0']\n"),
        })
        messages = [item["message"] for item in payload["findings"]
                    if item["code"] == "tc-tool-unpinned"]
        self.assertEqual(1, len(messages))
        self.assertTrue(messages[0].endswith("exact pins: ruff"), messages[0])

    def test_npm_bare_exact_dev_dependency_is_pinned_but_ranges_are_not(self):
        pinned, _ = self._run({
            "package.json": '{"name":"demo","devDependencies":{"eslint":"8.0.0"}}\n'})
        self.assertNotIn("tc-tool-unpinned", {item["code"] for item in pinned["findings"]})
        ranged, _ = self._run({
            "package.json": '{"name":"demo","devDependencies":{"eslint":"^8.0.0"}}\n'})
        self.assertIn("tc-tool-unpinned", {item["code"] for item in ranged["findings"]})

    def test_yarn_and_pnpm_locks_cover_ranged_node_dev_dependencies(self):
        manifest = '{"name":"demo","devDependencies":{"eslint":"^9.0.0"}}\n'
        cases = {
            "yarn.lock": ("# THIS IS AN AUTOGENERATED FILE.\n# yarn lockfile v1\n\n"
                          'eslint@^9.0.0:\n  version "9.0.0"\n', "v1"),
            "pnpm-lock.yaml": ("lockfileVersion: '9.0'\n\nimporters:\n  .:\n"
                               "    devDependencies:\n      eslint:\n"
                               "        specifier: ^9.0.0\n        version: 9.0.0\n", "9.0"),
        }
        for name, (content, version) in cases.items():
            with self.subTest(lock=name):
                payload, code = self._run({"package.json": manifest, name: content})
                self.assertEqual(0, code, payload["findings"])
                self.assertEqual([], payload["findings"])
                self.assertEqual([(name, "ok", version)],
                                 [(item["path"], item["parse"], item["lockfileVersion"])
                                  for item in payload["inventory"]["locks"]])

    def test_empty_yarn_lock_is_stale_not_parsed_as_json_or_toml(self):
        payload, _ = self._run({
            "package.json": '{"name":"demo","devDependencies":{"eslint":"^9.0.0"}}\n',
            "yarn.lock": "\n",
        })
        stale = [item for item in payload["findings"] if item["code"] == "tc-lock-stale"]
        self.assertEqual(["yarn.lock"], [item["path"] for item in stale])
        self.assertEqual("empty", payload["inventory"]["locks"][0]["parse"])

    def test_judgement_boundary_has_no_initial_tc_code(self):
        payload, code = self._run({
            "package.json": '{"name":"demo","version":"1.0.0"}\n',
        })
        self.assertEqual(0, code)
        self.assertEqual([], payload["findings"])
        self.assertEqual(["tc-slots-packaged"],
                         json.loads(GOLDEN.read_text(encoding="utf-8"))["judgement"]["codes"])

    def test_second_repository_uses_node_manifest_and_npm_lock(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / "package.json").write_text(json.dumps({
                "name": "second-target",
                "version": "1.0.0",
                "engines": {"node": ">=20"},
                "devDependencies": {"vitest": "1.0.0"},
            }), encoding="utf-8")
            (root / "package-lock.json").write_text(json.dumps({
                "name": "second-target",
                "lockfileVersion": 3,
                "packages": {"": {"name": "second-target"}},
            }), encoding="utf-8")
            (root / ".nvmrc").write_text("20\n", encoding="utf-8")

            run = subprocess.run(
                [sys.executable, str(CQ), "--root", str(root), "toolchain", "doctor", "--json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(0, run.returncode, run.stderr)
            payload = json.loads(run.stdout)
            self.assertEqual("applicable", payload["applicability"]["state"])
            self.assertEqual("package-json", payload["inventory"]["manifests"][0]["kind"])
            self.assertEqual("package-lock.json", payload["inventory"]["locks"][0]["path"])
            self.assertEqual(".nvmrc", payload["inventory"]["languagePins"][0]["path"])
            self.assertEqual([], payload["findings"])


class SlotsPackaged(unittest.TestCase):
    PYPROJECT = ("[project]\nname = 'demo'\n[build-system]\nrequires = ['hatchling']\n"
                 "build-backend = 'hatchling.build'\n")
    INSIDE = json.dumps({"shared": {"worktreeSlots": {"location": "inside"}}})

    def _paths(self, files: dict[str, str], config: str | None = INSIDE) -> list[str]:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            files = {"pyproject.toml": self.PYPROJECT, **files}
            if config:
                files[".agents/quenching.json"] = config
            for name, content in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(content, encoding="utf-8")
            with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(root / "no-user.json")}):
                payload, err, _ = doctor(str(root))
            self.assertEqual({}, err)
            found = [item for item in payload["findings"] if item["code"] == "tc-slots-packaged"]
            self.assertTrue(all((item["severity"], item["band"]) == ("warn", "Judgement")
                                for item in found))
            return [item["path"] for item in found]

    def test_sdist_and_root_context_without_the_rule_are_named(self):
        self.assertEqual(["pyproject.toml"], self._paths({}))
        self.assertEqual(["pyproject.toml", ".dockerignore"], self._paths({"Dockerfile": ""}))
        self.assertEqual(["pyproject.toml"], self._paths({
            "pyproject.toml": self.PYPROJECT
            + "[tool.hatch.build.targets.sdist]\nexclude = ['/.worktrees']\n"}))

    def test_the_anchored_rules_close_it(self):
        excluded = (self.PYPROJECT
                    + "[tool.hatch.build.targets.sdist]\nexclude = ['/.worktrees/**']\n")
        self.assertEqual([], self._paths({"pyproject.toml": excluded, "Dockerfile": "",
                                          ".dockerignore": "/.worktrees/\n"}))
        self.assertEqual([], self._paths({
            "pyproject.toml": self.PYPROJECT
            + "[tool.hatch.build.targets.sdist]\nonly-include = ['src']\n"}))

    def _sdist(self, table: str, gitignore: str = "") -> list[str]:
        return self._paths({
            "pyproject.toml": self.PYPROJECT + f"[tool.hatch.build.targets.sdist]\n{table}\n",
            ".gitignore": gitignore})

    def test_include_counts_only_with_a_literal_first_segment_outside_the_slots(self):
        for pattern in ("/*", "/**/*.example", "/.w*", "/?worktrees", "/[.]worktrees",
                        "/.worktrees", "src"):
            with self.subTest(pattern=pattern):
                self.assertEqual(["pyproject.toml"], self._sdist(f"include = ['/src', '{pattern}']"))
        self.assertEqual([], self._sdist("include = ['/src/**/*.py', '/.worktrees-docs']"))

    def test_a_listed_root_or_slot_path_does_not_count(self):
        for key in ("only-include", "packages"):
            for path in (".", "./", "/", ".worktrees", "./.worktrees/x", "src/.."):
                with self.subTest(key=key, path=path):
                    self.assertEqual(["pyproject.toml"],
                                     self._sdist(f"{key} = ['src', '{path}']\ninclude = ['/src']"))
            self.assertEqual([], self._sdist(f"{key} = ['src']"))
        self.assertEqual([], self._sdist("only-include = ['.']\nexclude = ['/.worktrees/**']"))

    def test_an_anchored_gitignore_rule_counts_unless_vcs_is_ignored(self):
        for rule in ("/.worktrees/", "/.worktrees", "/.worktrees/**"):
            with self.subTest(rule=rule):
                self.assertEqual([], self._sdist("only-include = ['.']", f"dist\n{rule}\n"))
                self.assertEqual(["pyproject.toml"],
                                 self._sdist("ignore-vcs = true", f"{rule}\n"))
        for rule in (".worktrees/", "# /.worktrees/", "!/.worktrees/"):
            with self.subTest(rule=rule):
                self.assertEqual(["pyproject.toml"], self._sdist("", f"{rule}\n"))

    def test_a_wrong_value_type_reads_as_absent(self):
        for value in ("exclude = 5", "include = 5", "exclude = [['a']]", "include = [5]",
                      "only-include = 5", "only-include = {'.' = 'x'}", "packages = [['a']]",
                      "ignore-vcs = 'yes'"):
            with self.subTest(value=value):
                self.assertEqual(["pyproject.toml"], self._paths({
                    "pyproject.toml": self.PYPROJECT
                    + f"[tool.hatch.build.targets.sdist]\n{value}\n"}))

    def test_slots_outside_the_checkout_are_not_looked_at(self):
        self.assertEqual([], self._paths({"Dockerfile": ""}, config=None))


class UnreadManifest(unittest.TestCase):
    def _run(self, files):
        with tempfile.TemporaryDirectory() as raw:
            for name, data in files.items():
                (pathlib.Path(raw) / name).write_bytes(data)
            payload, error, code = doctor(raw)
        self.assertEqual({}, error)
        return payload, code

    def test_a_bom_keeps_the_findings_of_the_content(self):
        for name, text in (
            ("package.json", b'{"devDependencies": {"jest": "^1"}}\n'),
            ("pyproject.toml", b"[project]\nname = 'demo'\n"),
            ("setup.cfg", b"[metadata]\nname = demo\n[options]\npython_requires = >=3.11\n"),
        ):
            with self.subTest(name=name):
                plain, code = self._run({name: text})
                marked, marked_code = self._run({name: b"\xef\xbb\xbf" + text})
                extra = [item for item in marked["findings"]
                         if item["code"] == "tc-manifest-unreadable"]
                self.assertEqual(plain["findings"],
                                 [item for item in marked["findings"] if item not in extra])
                if name == "pyproject.toml":
                    self.assertEqual(1, marked_code)
                    self.assertIn("byte-order mark", extra[0]["message"])
                else:
                    self.assertEqual((code, []), (marked_code, extra))
                    self.assertEqual(plain["inventory"]["manifests"],
                                     marked["inventory"]["manifests"])

    def test_a_bom_lock_stays_accused(self):
        payload, _ = self._run({"pyproject.toml": b"[tool.poetry]\n",
                                "poetry.lock": b"\xef\xbb\xbf[metadata]\n"})
        self.assertIn("tc-lock-stale", {item["code"] for item in payload["findings"]})

    def test_an_invalid_manifest_is_a_finding(self):
        for name, data, reason in (
            ("package.json", b"{,,", "invalid-json"),
            ("package.json", b"[]", "not-object"),
            ("package.json", b"\xff\xfe{}", "unreadable"),
            ("Cargo.toml", b"[package\n", "invalid-toml"),
            ("pyproject.toml", b"[project\n", "invalid-toml"),
            ("setup.cfg", b"name = demo\n", "invalid-ini"),
        ):
            with self.subTest(name=name, reason=reason):
                payload, code = self._run({name: data})
                self.assertEqual(1, code)
                found = [item for item in payload["findings"]
                         if item["code"] == "tc-manifest-unreadable"]
                self.assertEqual([name], [item["path"] for item in found])
                self.assertIn(f"`{name}` could not be read: {reason}", found[0]["message"])


class FrozenToolchainResults(unittest.TestCase):
    def test_golden_declares_all_result_classes(self):
        payload = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual({"absent", "conformant", "mechanical", "structural", "judgement"},
                         set(payload))
        self.assertEqual({"tc-lock-stale", "tc-config-duplicate", "tc-generated-stale"},
                         set(payload["mechanical"]["codes"]))
        self.assertEqual({"tc-runtime-drift", "tc-tool-unpinned", "tc-build-backend-missing",
                          "tc-key-unarbitered"}, set(payload["structural"]["codes"]))


class ToolchainCli(unittest.TestCase):
    def test_cli_routes_no_command_and_status(self):
        with tempfile.TemporaryDirectory() as raw:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(2, main(["--root", raw]))

            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(0, main(["--root", raw, "status", "--json"]))
            payload = json.loads(output.getvalue())
            self.assertEqual("not-applicable", payload["applicability"]["state"])
            self.assertTrue(payload["ok"])

    def test_status_reports_findings_and_exits_one(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / "pyproject.toml").write_text("[project]\nname = 'demo'\n", encoding="utf-8")
            (root / "package.json").write_text('{"name":"demo"}\n', encoding="utf-8")
            (root / "package-lock.json").write_text("{\n", encoding="utf-8")
            (root / "uv.lock").write_text("version = 1\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = main(["--root", raw, "status", "--json"])
            payload = json.loads(output.getvalue())
            self.assertEqual(1, code)
            self.assertFalse(payload["ok"])
            self.assertIn("tc-lock-stale", {item["code"] for item in payload["findings"]})

    def test_human_output_names_every_finding(self):
        with tempfile.TemporaryDirectory() as raw:
            (pathlib.Path(raw) / "package.json").write_text(
                '{"name":"demo","devDependencies":{"eslint":"^9.0.0"}}\n', encoding="utf-8")
            for verb in ("doctor", "status"):
                with self.subTest(verb=verb):
                    output = io.StringIO()
                    with contextlib.redirect_stdout(output):
                        code = main(["--root", raw, verb])
                    self.assertEqual(1, code)
                    line = next((row for row in output.getvalue().splitlines()
                                 if "tc-tool-unpinned" in row), "")
                    self.assertIn("package.json", line)
                    self.assertIn("1 finding(s)", output.getvalue())

    def test_human_output_says_ok_without_findings(self):
        with tempfile.TemporaryDirectory() as raw:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(0, main(["--root", raw, "doctor"]))
            self.assertIn("OK — no findings", output.getvalue())

    def test_cli_version_is_stable(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(0, main(["--version"]))
        self.assertRegex(output.getvalue().strip(), r"^cq toolchain \d+\.\d+\.\d+$")


if __name__ == "__main__":
    unittest.main()
