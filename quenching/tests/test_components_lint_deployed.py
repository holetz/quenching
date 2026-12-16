"""`cq components lint` inside a repository a real `cq deploy` installed, run by the installed copy.

The source carries every pillar, so only a deployed target shows what the lint does with a `cq`
call whose module was never installed."""

import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.deploy.cli import main as deploy_main

ABSENT = {"design": "quenching-design", "ops": "quenching-ops", "proof": "quenching-proof",
          "delivery": "quenching-delivery", "toolchain": "quenching-toolchain",
          "security": "quenching-security", "opensource": "quenching-opensource"}
INSTALLED = ("specs", "git", "knowledge", "components", "config", "portal", "app", "mcp")


class DeployedLint(unittest.TestCase):
    modules: tuple[str, ...] = ()

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = pathlib.Path(tmp.name)
        cls.pristine = cls.base / "pristine"
        cls.pristine.mkdir()
        subprocess.run(["git", "-C", str(cls.pristine), "init", "-q"], check=True, capture_output=True)
        cls.env = {**os.environ, "XDG_CONFIG_HOME": str(cls.base / "xdg"), "OPENCODE_CONFIG": ""}
        cls.env.pop("PYTHONPATH", None)  # or the installed copy imports this checkout's packages
        with mock.patch.dict(os.environ, cls.env), \
                mock.patch("quenching.deploy.cli._precompile", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(cls.pristine), *cls.modules, "--write"])
        if code != 0:
            raise AssertionError(f"the deploy failed: {code}")

    def setUp(self):
        self.target = self.base / self.id().rsplit(".", 1)[-1]
        shutil.copytree(self.pristine, self.target, symlinks=True)

    def skill(self, body: str, name: str = "minha") -> None:
        for surface in (".agents", ".claude"):
            path = self.target / surface / "skills" / name / "SKILL.md"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"---\nname: {name}\ndescription: faz uma coisa\n---\n\n{body}\n",
                            encoding="utf-8")

    def lint(self, *argv: str) -> tuple[int, list[dict]]:
        done = subprocess.run(
            [sys.executable, str(self.target / ".agents/quenching/assets/bin/cq"),
             "components", "lint", *argv, "--json"],
            cwd=self.target, env=self.env, capture_output=True, text=True, encoding="utf-8")
        self.assertNotIn("Traceback", done.stderr)
        return done.returncode, json.loads(done.stdout)["findings"]


class DefaultDeploy(DeployedLint):
    def test_each_call_to_a_pillar_not_installed_is_one_warning_and_keeps_the_exit(self):
        for pillar in ABSENT:
            self.skill("Nada a rodar.", f"minha-{pillar}")
        before, clean = self.lint()
        for pillar in ABSENT:
            self.skill(f"Rode `cq {pillar} doctor --json`.", f"minha-{pillar}")
        code, found = self.lint()
        new = [f for f in found if f["code"] == "sk-cq-module-absent"]
        self.assertEqual(before, code)
        self.assertEqual(sorted(("warn", p, m, f"/minha-{p}") for p, m in ABSENT.items()),
                         sorted((f["severity"], f["pillar"], f["module"], f["command"]) for f in new))
        for f in new:
            self.assertIn(f["module"], f["message"])
        self.assertEqual(clean, [f for f in found if f not in new])

    def test_many_calls_to_one_pillar_are_one_warning_that_counts_them(self):
        self.skill("Rode `cq proof doctor` e `cq proof status`.")
        self.skill("Rode `cq --root . proof doctor` e `cq ops doctor`.", "outra")
        code, found = self.lint()
        new = {f["pillar"]: f["citations"] for f in found if f["code"] == "sk-cq-module-absent"}
        self.assertEqual((0, {"proof": 3, "ops": 1}), (code, new))

    def agent(self, tools: str, body: str) -> None:
        (self.target / ".claude/agents/meu.md").write_text(
            f"---\nname: meu\ndescription: d\ntools: {tools}\n---\n{body}\n", encoding="utf-8")

    def gaps(self, agent: str) -> tuple[int, list[tuple[str, str]]]:
        code, found = self.lint(".claude")
        return code, [(f["severity"], f["message"]) for f in found
                      if f["code"] == "sk-agent-grant-gap" and f["command"] == f"agent:{agent}"]

    def test_the_shipped_orchestrator_is_warned_and_the_lint_exits_0(self):
        code, found = self.lint(".claude")
        self.assertEqual((0, [("sk-agent-grant-gap", "warn", "agent:quenching-spec-orchestrator")]),
                         (code, [(f["code"], f["severity"], f["command"]) for f in found]))
        self.assertIn("type `.agents/quenching/bin/cq git worktree adopt", found[0]["message"])
        self.assertEqual((0, []), self.lint(".agents"))

    def warned(self, launcher: str, verb: str) -> None:
        self.agent(f"Bash({launcher} {verb}:*)", f"Rode `cq {verb} --json`.")
        code, gaps = self.gaps("meu")
        self.assertEqual((0, ["warn"]), (code, [severity for severity, _ in gaps]))
        self.assertIn(f"type `{launcher} {verb} --json`", gaps[0][1])

    def test_a_user_agent_granted_worktree_adopt_by_the_launcher_path_is_warned(self):
        self.warned(".agents/quenching/bin/cq", "git worktree adopt")

    def test_a_user_agent_granted_git_hooks_by_the_launcher_path_is_warned(self):
        self.warned(".agents/quenching/bin/cq", "git hooks")

    def test_a_user_agent_granted_worktree_adopt_by_cq_cmd_is_warned(self):
        self.warned(".agents/quenching/bin/cq.cmd", "git worktree adopt")

    def test_a_user_agent_granted_git_hooks_by_cq_cmd_is_warned(self):
        self.warned(".agents/quenching/bin/cq.cmd", "git hooks")

    def refused(self, typed: str, launcher: str = ".agents/quenching/bin/cq") -> None:
        self.agent(f"Bash({launcher} git worktree adopt:*)", f"Rode `{typed} git worktree adopt --json`.")
        code, gaps = self.gaps("meu")
        self.assertEqual((1, ["error"]), (code, [severity for severity, _ in gaps]))

    def test_another_path_to_cq_is_an_error(self):
        self.refused("tools/cq")

    def test_an_absolute_path_that_ends_like_the_launcher_is_an_error(self):
        self.refused("/opt/.agents/quenching/bin/cq")

    def test_the_launcher_path_behind_dot_slash_is_an_error(self):
        self.refused("./.agents/quenching/bin/cq")

    def test_python3_before_the_source_cq_is_an_error(self):
        self.refused("python3 quenching/assets/bin/cq")

    def test_python3_before_the_launcher_is_an_error(self):
        self.refused("python3 .agents/quenching/bin/cq")

    def test_sudo_before_cq_is_an_error(self):
        self.refused("sudo cq")

    def test_the_launcher_typed_under_a_cq_cmd_grant_is_an_error(self):
        self.refused(".agents/quenching/bin/cq", ".agents/quenching/bin/cq.cmd")

    def test_a_user_agent_with_no_grant_for_the_command_is_still_an_error(self):
        for tools in ("Read", "Bash(.agents/quenching/bin/cq git hooks:*)"):
            with self.subTest(tools=tools):
                self.agent(tools, "Rode `cq git worktree adopt --json`.")
                code, gaps = self.gaps("meu")
                self.assertEqual((1, ["error"]), (code, [severity for severity, _ in gaps]))

    def test_an_agent_is_warned_of_an_absent_module_too(self):
        self.agent("Bash", "Rode `cq proof doctor`.")
        _code, found = self.lint(".claude")
        self.assertEqual(["agent:meu"],
                         [f["command"] for f in found if f["code"] == "sk-cq-module-absent"])

    def test_the_other_findings_of_the_same_body_survive(self):
        self.skill("Rode `cq proof doctor`, `cq nope doctor` e `cq specs bogus`.")
        code, found = self.lint()
        self.assertEqual(1, code)
        self.assertEqual(["cq nope doctor", "cq specs bogus"],
                         [f["invocation"] for f in found if f["code"] == "sk-cq-unknown-verb"])

    def test_an_installed_pillar_is_still_checked(self):
        for pillar in INSTALLED:
            self.skill(f"Rode `cq {pillar} --flag-que-nao-existe`.", f"minha-{pillar}")
        code, found = self.lint()
        self.assertEqual(1, code)
        self.assertEqual(sorted(f"/minha-{p}" for p in INSTALLED),
                         sorted(f["command"] for f in found if f["code"] == "sk-cq-flag"))

    def test_an_installed_pillar_that_fails_to_import_is_not_swallowed(self):
        cli = self.target / ".agents/quenching/assets/bin/quenching/knowledge/cli.py"
        cli.write_text("import modulo_que_nao_existe\n", encoding="utf-8")
        self.skill("Rode `cq knowledge validate`.")
        done = subprocess.run(
            [sys.executable, str(self.target / ".agents/quenching/assets/bin/cq"), "components",
             "lint"], cwd=self.target, env=self.env, capture_output=True, text=True)
        self.assertEqual(1, done.returncode)
        self.assertIn("modulo_que_nao_existe", done.stderr)


class EveryModule(DeployedLint):
    modules = ("--modules", "all")

    def test_with_the_module_installed_the_arguments_are_checked(self):
        for pillar in ABSENT:
            self.skill(f"Rode `cq {pillar} --flag-que-nao-existe`.", f"minha-{pillar}")
        _code, found = self.lint()
        self.assertEqual(sorted(f"/minha-{p}" for p in ABSENT),
                         sorted(f["command"] for f in found if f["code"] == "sk-cq-flag"))
        self.assertNotIn("sk-cq-module-absent", [f["code"] for f in found])


if __name__ == "__main__":
    unittest.main()
