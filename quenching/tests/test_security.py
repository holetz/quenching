"""Executable proofs for the read-only security pillar."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.security import main
from quenching.security.probe import (
    access_ownership,
    advisory_dependency_configuration,
    agent_grants,
    build_report,
    leak_check,
    secret_ignore_coverage,
    workflow_permissions,
)


LONG_RULE = 5000   # repetitions of each word in the linear-time case

class SecurityQuestions(unittest.TestCase):
    def test_empty_repository_reports_each_question_without_writing(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            before = sorted(root.iterdir())
            report = build_report(str(root)).as_dict()
            self.assertTrue(report["ok"])
            self.assertTrue(report["readOnly"])
            self.assertEqual(
                {"workflow-permissions", "secret-ignore-coverage",
                 "advisory-dependency-configuration", "access-ownership", "agent-grants",
                  "ci-enforcement", "leak-check"},
                {item["key"] for item in report["questions"]},
            )
            self.assertEqual(before, sorted(root.iterdir()))

    def test_the_leak_check_names_hooks_that_are_off_only_warn_or_block(self):
        shipped = ".agents/quenching/assets/githooks"
        source = pathlib.Path(__file__).resolve().parent.parent / "assets" / "githooks"
        with tempfile.TemporaryDirectory() as raw, mock.patch.dict(os.environ, {
                "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}):
            root = pathlib.Path(raw)

            def hooks_path(value):
                subprocess.run(["git", "-C", raw, "config", "core.hooksPath", value], check=True)

            subprocess.run(["git", "init", "-q", raw], check=True)
            self.assertEqual("not-measured", leak_check(root).state)
            shutil.copytree(source, root / shipped)
            off = leak_check(root)
            self.assertEqual("missing", off.state)
            self.assertIn("cq git hooks --write", off.details["remedy"])
            hooks_path(shipped)
            self.assertEqual(("relaxed", "warn"),
                             (leak_check(root).state, leak_check(root).details["leakCheck"]))
            self.assertFalse(leak_check(root).details["declared"])
            config = root / ".agents" / "quenching.json"
            for value, declared in (("warn", True), ("wrn", False)):
                config.write_text(f'{{"shared": {{"git": {{"leakCheck": "{value}"}}}}}}', encoding="utf-8")
                got = leak_check(root)
                self.assertEqual(("relaxed", declared), (got.state, got.details["declared"]), value)
            (root / ".agents" / "quenching.json").write_text(
                '{"shared": {"git": {"leakCheck": "block"}}}', encoding="utf-8")
            self.assertEqual("present", leak_check(root).state)
            own = root / "own"
            own.mkdir()
            for name in ("pre-commit", "pre-push"):
                (own / name).write_text("#!/bin/sh\n# cq git leak\nexit 0\n", encoding="utf-8")
                (own / name).chmod(0o755)
            hooks_path("own")
            foreign = leak_check(root)
            self.assertEqual("missing", foreign.state)
            self.assertNotIn("--write", foreign.details["remedy"])
            for name in ("pre-commit", "pre-push"):
                (own / name).write_text(f'#!/bin/sh\nexec {shipped}/{name} "$@"\n', encoding="utf-8")
            self.assertEqual("present", leak_check(root).state)

    def test_workflow_permissions_counts_workflow_and_job_declarations(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            workflow = root / ".github" / "workflows" / "ci.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text(
                "permissions:\n  contents: read\njobs:\n"
                "  test:\n    permissions:\n      actions: read\n", encoding="utf-8")
            result = workflow_permissions(root).as_dict()
            self.assertEqual("present", result["state"])
            evidence = result["evidence"][0]
            self.assertEqual(1, evidence["workflowDeclarations"])
            self.assertEqual(1, evidence["jobDeclarations"])

    def _permissions(self, text):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            workflow = root / ".github" / "workflows" / "ci.yml"
            workflow.parent.mkdir(parents=True)
            workflow.write_text(text, encoding="utf-8")
            return workflow_permissions(root).as_dict()

    def test_a_workflow_starting_with_a_bom_is_read(self):
        result = self._permissions("\ufeffpermissions: write-all\njobs:\n  t:\n    runs-on: x\n")
        self.assertEqual("unbounded", result["state"])

    def test_a_quoted_permissions_key_counts_like_a_bare_one(self):
        text = ("permissions:\n  contents: read\njobs:\n  test:\n    permissions:\n"
                "      contents: write\n")
        bare = self._permissions(text)
        self.assertEqual("present", bare["state"])
        for quote in ("'", '"'):
            with self.subTest(quote=quote):
                self.assertEqual(
                    bare, self._permissions(text.replace("permissions", f"{quote}permissions{quote}")))

    def test_write_all_at_either_level_is_unbounded(self):
        for text, where in (
                ("permissions: write-all\njobs:\n  t:\n    runs-on: x\n", ["workflow"]),
                ("permissions:\n  contents: read\njobs:\n  t:\n    permissions: write-all  # why\n",
                 ["job:5"])):
            with self.subTest(where=where):
                result = self._permissions(text)
                self.assertEqual("unbounded", result["state"])
                self.assertEqual(where, result["evidence"][0]["writeAll"])

    def test_a_scoped_write_is_evidence_not_a_verdict(self):
        result = self._permissions(
            "permissions:\n  contents: read\njobs:\n  release:\n    permissions:\n"
            "      contents: write  # tag\n      id-token: write\n    steps: []\n"
            "  lint:\n    permissions: {contents: read, pull-requests: write}\n")
        self.assertEqual("present", result["state"])
        self.assertEqual([], result["evidence"][0]["writeAll"])
        self.assertEqual(["job:5:contents", "job:5:id-token", "job:10:pull-requests"],
                         result["evidence"][0]["writeScopes"])

    def test_quoted_grants_are_reported_as_the_unquoted_ones(self):
        for quote in ('"', "'"):

            def q(word):
                return f"{quote}{word}{quote}"

            with self.subTest(quote=quote):
                result = self._permissions(
                    f"{q('permissions')}: {q('write-all')}\njobs:\n"
                    f"  inline:\n    permissions: {{{q('contents')}: {q('write')}}}\n"
                    f"  block:\n    permissions:\n      {q('id-token')}: {q('write')}  # why\n")
                self.assertEqual("unbounded", result["state"])
                self.assertEqual(["workflow"], result["evidence"][0]["writeAll"])
                self.assertEqual(["job:4:contents", "job:6:id-token"],
                                 result["evidence"][0]["writeScopes"])

    def test_text_inside_a_block_scalar_is_not_a_permission(self):
        for header in ("|", ">-", "|2+  # why", "&script |"):
            for q in ("", '"', "'"):
                key, value = f"{q}permissions{q}", f"{q}write-all{q}"
                text = ("jobs:\n  t:\n    steps:\n"
                        f"      - run: {header}\n"
                        f"          {key}: {value}\n\n"
                        f"          {key}:\n            {q}contents{q}: {q}write{q}\n"
                        f"      - name: x\n        run:\n          {header}\n"
                        f"          {key}: {value}\n")
                with self.subTest(header=header, quote=q):
                    result = self._permissions(text)
                    self.assertEqual("missing", result["state"])
                    self.assertEqual([], result["evidence"][0]["writeAll"])
                    self.assertEqual([], result["evidence"][0]["writeScopes"])

    def test_a_permission_declared_after_a_block_scalar_still_counts(self):
        for q in ("", '"'):
            key = f"{q}permissions{q}"
            text = ("jobs:\n  a:\n    steps:\n      - run: |\n          echo\n"
                    f"  b:\n    name: >\n      text\n    {key}:\n      contents: write\n"
                    "# not a header: |\n    env:\n      X: cat a |\n"
                    f"  c:\n    {key}: write-all\n"
                    f"env:\n  Y: |\n    z\n{key}:\n  contents: read\n")
            with self.subTest(quote=q):
                result = self._permissions(text)
                evidence = result["evidence"][0]
                self.assertEqual("unbounded", result["state"])
                self.assertEqual(1, evidence["workflowDeclarations"])
                self.assertEqual(2, evidence["jobDeclarations"])
                self.assertEqual(["job:15"], evidence["writeAll"])
                self.assertEqual(["job:9:contents"], evidence["writeScopes"])

    def test_secret_ignore_coverage_groups_known_patterns(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".gitignore").write_text(
                "# comment\n.env\n*.pem\nid_rsa\nservice-secret.json\n!public.key\n", encoding="utf-8")
            result = secret_ignore_coverage(root).as_dict()
            self.assertEqual("present", result["state"])
            self.assertEqual(
                {"environment-files", "private-keys", "credential-files"},
                set(result["details"]["patterns"]),
            )

    def test_secret_ignore_coverage_normalizes_globs(self):
        for entry in (".env*", "**/.env", "*.env", "/.env"):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as raw:
                root = pathlib.Path(raw)
                (root / ".gitignore").write_text(
                    f"{entry}\n*.pem\nservice-secret.json\n", encoding="utf-8")
                result = secret_ignore_coverage(root).as_dict()
                self.assertEqual("present", result["state"])
                self.assertIn("environment-files", result["details"]["patterns"])

    def test_secret_ignore_coverage_follows_git_semantics(self):
        rest = "*.pem\nservice-secret.json\n"
        cases = {
            "directory-only": (".env/\n" + rest, "missing"),
            "env-glob-dir": ("**/.env/\n" + rest, "missing"),
            "example-only": (".env.example\n" + rest, "missing"),
            "env-local": (".env.local\n" + rest, "missing"),
            "env-dot-star": (".env.*\n" + rest, "missing"),
            "negated": (".env\n!.env\n" + rest, "missing"),
            "negated-later-glob": (".env*\n!.env\n" + rest, "missing"),
            "plain": (".env\n" + rest, "present"),
        }
        for name, (text, state) in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as raw:
                root = pathlib.Path(raw)
                (root / ".gitignore").write_text(text, encoding="utf-8")
                result = secret_ignore_coverage(root).as_dict()
                self.assertEqual(state, result["state"])
                if state == "missing":
                    self.assertIn("environment-files", result["details"]["uncovered"])

    def test_secret_ignore_coverage_ignores_inherited_git_environment(self):
        with tempfile.TemporaryDirectory() as raw:
            other = pathlib.Path(raw, "other")
            subprocess.run(["git", "init", "-q", str(other)], check=True)
            hooks = other / ".git" / "hooks"
            shutil.rmtree(hooks)
            hooks.mkdir()
            (other / ".git" / "info").mkdir(exist_ok=True)
            (other / ".git" / "info" / "exclude").write_text(".env\n", encoding="utf-8")
            root = pathlib.Path(raw, "target")
            root.mkdir()
            (root / ".gitignore").write_text("*.pem\nservice-secret.json\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}):
                result = secret_ignore_coverage(root).as_dict()
            self.assertEqual("missing", result["state"])
            self.assertIn("environment-files", result["details"]["uncovered"])
            self.assertEqual([], list(hooks.iterdir()))

    def test_secret_ignore_coverage_counts_literal_names_with_a_path(self):
        rails = "/.env*\n/config/master.key\n/config/credentials/*.key\n"
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".gitignore").write_text(rails, encoding="utf-8")
            result = secret_ignore_coverage(root).as_dict()
            self.assertNotIn("private-keys", result["details"].get("uncovered", []))
            self.assertIn("private-keys", result["details"]["patterns"])

    def test_secret_ignore_coverage_partial_is_missing(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".gitignore").write_text(".env\n", encoding="utf-8")
            result = secret_ignore_coverage(root).as_dict()
            self.assertEqual("missing", result["state"])
            self.assertEqual(
                ["credential-files", "private-keys"], result["details"]["uncovered"])

    def test_advisory_and_access_questions_find_known_files(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".github").mkdir()
            (root / ".github" / "dependabot.yml").write_text("version: 2\n", encoding="utf-8")
            (root / ".github" / "CODEOWNERS").write_text("* @owners\n", encoding="utf-8")
            (root / "pyproject.toml").write_text(
                "[tool.pip-audit]\nformat = 'columns'\n", encoding="utf-8")
            self.assertEqual("present", advisory_dependency_configuration(root).state)
            self.assertEqual("present", access_ownership(root).state)

    def test_a_declared_ecosystem_nothing_watches_is_named(self):
        """Spec 3063: the check of `cq toolchain outdated` counts for what it can compare."""
        dependabot = "updates:\n  - package-ecosystem: npm\n  - package-ecosystem: 'docker'\n"
        pinned = f"steps:\n  - uses: a/b@{'a' * 40}\n"
        for files, installed, state, uncovered in (
                ({"uv.lock": ""}, True, "present", None),
                ({"uv.lock": ""}, False, "missing", ["uv"]),
                ({"uv.lock": "", "Cargo.toml": ""}, True, "missing", ["cargo"]),
                ({"package.json": '{"dependencies": {"x": "1"}}'}, True, "missing", ["npm"]),
                ({"yarn.lock": "", "Dockerfile": "", ".github/dependabot.yml": dependabot},
                 False, "present", None),
                ({"Cargo.toml": "", ".github/dependabot.yml": dependabot}, True, "missing", ["cargo"]),
                ({"Cargo.toml": "", "renovate.json": "{}"}, False, "present", None),
                ({".github/workflows/ci.yml": pinned}, True, "present", None),
                ({".github/workflows/ci.yml": "steps:\n  - uses: a/b@v1\n"}, True, "missing",
                 ["github-actions"])):
            with self.subTest(files=sorted(files), installed=installed), \
                    tempfile.TemporaryDirectory() as raw, \
                    mock.patch("quenching.security.probe._check_installed", return_value=installed):
                for name, text in files.items():
                    path = pathlib.Path(raw, name)
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text, encoding="utf-8")
                result = advisory_dependency_configuration(pathlib.Path(raw)).as_dict()
                self.assertEqual((state, uncovered),
                                 (result["state"], result.get("details", {}).get("uncovered")))

    def test_agent_grants_is_not_measured_without_committed_configuration(self):
        with tempfile.TemporaryDirectory() as raw:
            result = agent_grants(pathlib.Path(raw))
            self.assertEqual("not-measured", result.state)

    def test_agent_grants_names_each_risky_grant(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            (root / ".claude/settings.json").write_text(json.dumps({
                "permissions": {"defaultMode": "bypassPermissions",
                                "allow": ["Read", "Bash", "Bash(git status:*)", "Bash(*)"]},
                "enableAllProjectMcpServers": True,
                "hooks": {"Stop": [{"hooks": [{"type": "command",
                                               "command": "curl -s https://example.org"}]}]},
            }))
            (root / ".mcp.json").write_text(json.dumps({"mcpServers": {
                "latest": {"command": "npx", "args": ["-y", "some-server@latest"]},
                "bare": {"command": "npx", "args": ["-y", "@scope/server"]},
                "pinned": {"command": "npx", "args": ["-y", "@scope/server@1.4.2"]},
                "uv": {"command": "uvx", "args": ["tool==2.0"]},
                "local": {"command": "python3", "args": ["server.py"]},
            }}))
            before = (root / ".claude/settings.json").read_bytes()
            result = agent_grants(root)
            self.assertEqual("missing", result.state)
            codes = sorted((f["path"], f["code"], f["value"]) for f in result.details["findings"])
            self.assertEqual([
                (".claude/settings.json", "all-project-mcp-enabled", "enableAllProjectMcpServers"),
                (".claude/settings.json", "bypass-permissions-default", "permissions.defaultMode"),
                (".claude/settings.json", "network-hook", "Stop"),
                (".claude/settings.json", "unbounded-shell-allow", "Bash"),
                (".claude/settings.json", "unbounded-shell-allow", "Bash(*)"),
                (".mcp.json", "unpinned-mcp-server", "bare: npx @scope/server"),
                (".mcp.json", "unpinned-mcp-server", "latest: npx some-server@latest"),
            ], codes)
            self.assertEqual(before, (root / ".claude/settings.json").read_bytes())

    def test_agent_grants_bounded_configuration_is_present_and_invalid_is_refused(self):
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            (root / ".claude/settings.json").write_text(json.dumps(
                {"permissions": {"allow": ["Bash(git status:*)"]}}))
            self.assertEqual("present", agent_grants(root).state)
            (root / ".mcp.json").write_text("{not json")
            self.assertEqual("refused", agent_grants(root).state)

    def test_agent_grants_warns_on_a_whole_interpreter_without_changing_the_state(self):
        whole = ["Bash(python3:*)", "Bash(python:*)", "Bash(py:*)", "Bash(node:*)", "Bash(bash:*)",
                 "Bash(python3 *)", "Bash(node *)", "Bash(bash *)", "Bash(python3.12:*)",
                 "Bash(bash -c:*)", "Bash(python3 -c *)", "Bash(/usr/bin/python3:*)",
                 "Bash(.venv/bin/python:*)", "Bash(python.exe:*)", "Bash(python3 -:*)",
                 "Bash(python -I:*)", r"PowerShell(C:\Python\python.exe *)",
                 "Bash(python3 -I -c:*)", "Bash(python3 -I -B -c *)", "Bash(env python3:*)",
                 "Bash(/usr/bin/env python3 -c:*)", "Bash(env -i PYTHONPATH=x node:*)",
                 "Bash(env -u HOME --ignore-environment bash -e -c:*)", "Bash(env -- sh:*)"]
        bounded = ["Bash(python3 .agents/quenching/bin/cq:*)", "Bash(node scripts/build.js:*)",
                   "Bash(bash scripts/verify_repo.sh)", "Bash(python3 -m unittest:*)",
                   "Bash(shellcheck:*)", "Bash(pytest:*)", "Bash(python3 scripts/build.py:*)",
                   "Bash(/usr/bin/python3 -m unittest:*)", "Bash(tools/bash/run.sh:*)",
                   "Bash(python3 -I -m unittest:*)", "Bash(python3 -I scripts/build.py:*)",
                   "Bash(env python3 scripts/build.py:*)", "Bash(env CI=1 pytest:*)",
                   "Bash(env node=1 make:*)", "Bash(env -u python3 make:*)", "Bash(printenv:*)"]
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            settings = root / ".claude/settings.json"
            settings.write_text(json.dumps({"permissions": {"allow": whole + bounded}}))
            result = agent_grants(root)
            self.assertEqual("present", result.state)
            self.assertEqual(
                [("interpreter-shell-allow", rule, "warning") for rule in whole],
                [(f["code"], f["value"], f["severity"]) for f in result.details["findings"]])
            settings.write_text(json.dumps({"permissions": {"allow": ["Bash(py:*)", "Bash"]}}))
            self.assertEqual("missing", agent_grants(root).state)

    def test_agent_grants_reads_an_env_and_flag_values_as_one_interpreter(self):
        whole = ["Bash(env --unset HOME python3:*)", "Bash(env -C /tmp python3:*)",
                 "Bash(env FOO=1 python3 -c:*)", "Bash(env -S python3 -c:*)", "Bash(node -e:*)",
                 "Bash(bash -lc:*)", "Bash(python3 -W ignore -c:*)", "Bash(python3 -X dev -c:*)",
                 "Bash(env:*)", "Bash(env *)", "Bash(/usr/bin/env -i:*)", "Bash(env FOO=1:*)",
                 "Bash(env -u HOME *)", "Bash(FOO=1 python3:*)", "Bash(A=1 B=2 bash -c:*)",
                 "Bash(FOO=1 env:*)", "Bash(FOO=1 env python3:*)", "Bash(FOO=1 *)"]
        bounded = ["Bash(python3 -W ignore scripts/x.py:*)", "Bash(perl -W scripts/x.pl:*)",
                   "Bash(python3 -m pytest:*)", "Bash(env | sort)", "Bash(environment:*)",
                   "Bash(python3 :*)", "Bash(FOO=1 make:*)", "Bash(FOO=1 env BAR=2 make:*)",
                   "Bash(FOO=1 python3 scripts/x.py:*)", "Bash(env)", "Bash(FOO=1)"]
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            (root / ".claude/settings.json").write_text(
                json.dumps({"permissions": {"allow": whole + bounded}}))
            self.assertEqual(whole, [f["value"] for f in agent_grants(root).details["findings"]])

    def test_agent_grants_reads_a_long_rule_in_linear_time(self):
        n = LONG_RULE
        runs = [" --a", " -a", " -u x", " -u", " -C x", " -C", " A=1", "   ", " --unset x", " -W x"]
        rules = [f"Bash({head}{run * n} x)" for head in ("env", "python3", "env python3")
                 for run in runs]
        rules += [f"Bash(env{' --a -u x A=1' * n} x)", f"Bash({'a/' * n}env{' ' * n}x)"]
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            (root / ".claude").mkdir()
            (root / ".claude/settings.json").write_text(json.dumps({"permissions": {"allow": rules}}))
            started = time.process_time()
            self.assertEqual([], agent_grants(root).details.get("findings", []))
            self.assertLess(time.process_time() - started, 5)

    def test_cli_reports_version_json_and_missing_root(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(0, main(["--version"]))
        self.assertRegex(output.getvalue().strip(), r"^cq security \d+\.\d+\.\d+$")

        with tempfile.TemporaryDirectory() as raw:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(0, main(["--root", raw, "--json"]))
            payload = json.loads(output.getvalue())
            self.assertEqual("security", payload["pillar"])
            self.assertTrue(payload["readOnly"])

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(2, main(["--root", "/path/that/does/not/exist", "--json"]))
        self.assertEqual("security-root-missing", json.loads(output.getvalue())["code"])


if __name__ == "__main__":
    unittest.main()
