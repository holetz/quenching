"""The advice `cq deploy` prints can be followed: doing what it says makes the warning go away."""
from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.components.commands.migrate import build_plan
from quenching.deploy.cli import main as deploy_main

PLUGIN = pathlib.Path(__file__).resolve().parent.parent
# A flow is cited as `/<router> <flow>`; the hyphenated spelling is the surface that was retired.
FLOW = re.compile(r"/quenching-(align|components|git|knowledge|specs) ([a-z][a-z-]*)")
HYPHENATED = re.compile(r"[`/]quenching-(?:align|components|git|knowledge|specs)-[a-z][a-z-]*")


def dead_flows(text: str) -> list[str]:
    """The skills and flows `text` cites that no router carries."""
    dead = [match.group(0)[1:] for match in HYPHENATED.finditer(text)]
    for router, flow in FLOW.findall(text):
        known = ({path.name.removesuffix("-align") for path in (PLUGIN / "references").glob("*-align")}
                 | {"status"} if router == "align" else
                 {path.stem for path in (PLUGIN / f"skills/quenching-{router}/references").glob("*.md")})
        if flow not in known:
            dead.append(f"/quenching-{router} {flow}")
    return dead


class Advice(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name)
        self.config = pathlib.Path(tmp.name) / "xdg" / "opencode"
        self.config.mkdir(parents=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.config.parent),
                                           "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        self.fresh_target()

    def fresh_target(self) -> None:
        self.target = pathlib.Path(tempfile.mkdtemp(dir=self.home, prefix="target-"))
        subprocess.run(["git", "init", "-q", str(self.target)], check=True)

    def warnings(self, modules: str = "specs") -> list[str]:
        out = io.StringIO()
        with mock.patch("quenching.deploy.cli._precompile", return_value=None), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, deploy_main(["--target", str(self.target), "--modules", modules,
                                             "--write", "--json"]))
        return json.loads(out.getvalue())["warnings"]


class TheGlobalDepth(Advice):
    def depth(self, **files: dict) -> list[str]:
        for name, experimental in files.items():
            (self.config / f"opencode.{name}").write_text(
                json.dumps({"experimental": experimental}), encoding="utf-8")
        # A second deploy reuses the depth the first one recorded and derives no warning.
        self.fresh_target()
        found = [w for w in self.warnings() if "subagent_depth" in w]
        self.assertNotIn("experimental", json.loads((self.target / "opencode.json").read_text()))
        return found

    def test_following_the_advice_removes_the_warning(self):
        [warning] = self.depth(json={"todo": True})
        self.assertIn('add "subagent_depth": 4', warning)
        self.assertEqual([], self.depth(json={"todo": True, "subagent_depth": 4}))

    def test_a_higher_depth_is_enough(self):
        self.assertEqual([], self.depth(json={"todo": True, "subagent_depth": 6}))

    def test_a_lower_depth_is_named(self):
        [warning] = self.depth(json={"todo": True, "subagent_depth": 2})
        self.assertIn('"subagent_depth": 2; raise it to 4', warning)

    def test_only_the_file_that_still_needs_the_edit_is_named(self):
        [warning] = self.depth(json={"todo": True, "subagent_depth": 4},
                               jsonc={"subagent_depth": 1})
        self.assertIn("opencode.jsonc sets", warning)
        self.assertIn('"subagent_depth": 1; raise it to 4', warning)


class TheClaudeMd(Advice):
    def advice(self, modules: str) -> str:
        self.target.joinpath("CLAUDE.md").write_text("# Mine\n", encoding="utf-8")
        [warning] = [w for w in self.warnings(modules) if w.startswith("CLAUDE.md")]
        return warning

    def test_the_flow_it_names_is_installed(self):
        self.assertIn("`/quenching-align components`", self.advice("core"))
        self.assertTrue((self.target / ".agents/skills/quenching-align/SKILL.md").is_file())
        self.assertTrue((self.target / ".agents/quenching/references/components-align/"
                                       "harness-align.md").is_file())

    def test_without_the_components_module_no_flow_is_named(self):
        warning = self.advice("specs")
        self.assertNotIn("/quenching-", warning)
        self.assertIn("AGENTS.md by hand", warning)


class FollowingTheClaudeMdAdvice(Advice):
    """The front the warning names reaches `harness-align`, and what that step does clears it."""

    MINE = "# Mine\n\nRun `make test` first.\n\n- Never touch `legacy/`.\n"

    def conflicts(self) -> list[dict]:
        return [c for c in build_plan(self.target).conflicts if "CLAUDE.md" in (c["path"], c["with"])]

    def test_with_and_without_agents_md_and_skills(self):
        for agents in (True, False):
            for skills in (True, False):
                with self.subTest(agents=agents, skills=skills):
                    self.fresh_target()
                    claude, harness = self.target / "CLAUDE.md", self.target / "AGENTS.md"
                    claude.write_text(self.MINE, encoding="utf-8")
                    if agents:
                        harness.write_text("# Agents\n\nUse pnpm.\n", encoding="utf-8")
                    if skills:
                        skill = self.target / ".agents/skills/mine/SKILL.md"
                        skill.parent.mkdir(parents=True)
                        skill.write_text("---\nname: mine\ndescription: Mine.\n---\n# mine\n",
                                         encoding="utf-8")
                    subprocess.run(["git", "-C", str(self.target), "add", "-A"], check=True)
                    self.assertTrue([w for w in self.warnings("core") if w.startswith("CLAUDE.md")])
                    # The signal the front's first probe row reads, whatever the skills.
                    self.assertEqual(1, len(self.conflicts()))
                    kept = harness.read_text(encoding="utf-8")
                    harness.write_text(f"{kept}\n{self.MINE}", encoding="utf-8")
                    claude.unlink()
                    self.assertEqual([], [w for w in self.warnings("core") if "CLAUDE.md" in w])
                    self.assertEqual([], self.conflicts())
                    self.assertEqual(f"{kept}\n{self.MINE}", harness.read_text(encoding="utf-8"))

    def test_the_front_sends_the_conflict_to_the_step_before_any_stop(self):
        front = (PLUGIN / "references/components-align/align.md").read_text(encoding="utf-8")
        rows = [line for line in front.splitlines() if line.startswith("| ")]
        first = rows[rows.index("| Probe result | What happens |") + 2]
        self.assertIn("a `migrate` conflict names `CLAUDE.md`, skills or none", first)
        self.assertIn("harness-align.md", first)

    def test_the_secret_check_names_the_line_of_an_ignored_file_and_never_the_value(self):
        step = (PLUGIN / "references/components-align/harness-align.md").read_text(encoding="utf-8")
        [code] = re.findall(r'^python3 -c "(.*leak_patterns.*)"$', step, re.M)
        self.warnings("core")  # the guard ships with the smallest install that has the flow
        secret = "AKIA" + "ABCDEFGHIJKLMNOP"
        (self.target / "CLAUDE.md").write_text(f"{self.MINE}\nkey {secret}\n", encoding="utf-8")
        (self.target / ".gitignore").write_text("CLAUDE.md\n", encoding="utf-8")
        ignored = subprocess.run(["git", "check-ignore", "CLAUDE.md"], cwd=self.target)
        self.assertEqual(0, ignored.returncode)
        found = subprocess.run([sys.executable, "-B", "-c", code], cwd=self.target, check=True,
                               capture_output=True, text=True, encoding="utf-8").stdout
        self.assertEqual("7 ['aws-access-key-id']\n", found)
        # An install with no guard on disk: the command fails, and the text says what that means.
        shutil.rmtree(self.target / ".agents")
        bare = subprocess.run([sys.executable, "-B", "-c", code], cwd=self.target, capture_output=True)
        self.assertNotEqual(0, bare.returncode)
        self.assertIn("When it does not run (a `--runtime uvx` install has no guard on disk), every unit is "
                      "suspect and needs its own yes.", step)

    def test_every_text_gives_the_persons_claude_md_its_own_confirmation(self):
        for path, said in (
                ("references/components-align/harness-align.md",
                 "removing or rewriting a `CLAUDE.md` with its own instructions, still confirm on their own, always"),
                ("references/components-align/align.md",
                 "removing or rewriting the `CLAUDE.md` has its own confirmation, even under `/quenching-align`"),
                ("references/components-align/align.md",
                 "A suspect unit without its yes, or the move declined → `--write` does not run"),
                ("skills/quenching-align/SKILL.md", "Moving `CLAUDE.md` to `AGENTS.md` confirms on its own too"),
                ("references/align/convergence.md",
                 "`harness-align` does it, always on its own confirmation"),
                ("references/align/sweep-doctrine.md", "besides the `CLAUDE.md` confirmations of `harness-align`"),
                ("references/align/sweep-doctrine.md", "and the one for its move to `AGENTS.md`"),
                ("references/align/convergence.md", "the one below them and the move to `AGENTS.md`"),
                ("references/components-align/harness-routing.md",
                 "after the secret check and on its own confirmation"),
                ("skills/quenching-align/SKILL.md", "`harness-align` step settles on its own confirmation")):
            with self.subTest(path):
                self.assertIn(said, " ".join((PLUGIN / path).read_text(encoding="utf-8").split()))

    def test_no_flow_is_called_by_a_name_no_router_has(self):
        for path in (PLUGIN / "references").rglob("*.md"):
            self.assertNotIn("quenching-components harness-align", path.read_text(encoding="utf-8"))


class TheFlowsCqNames(unittest.TestCase):
    def test_every_flow_a_message_names_exists(self):
        dead = [f"{path.name}:{line} {name}" for path, line, text in self.messages()
                for name in dead_flows(text)]
        self.assertEqual([], dead)

    def messages(self):
        for path in sorted((PLUGIN / "assets/bin/quenching").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            # No message: a docstring, and the table that lists the retired names on purpose.
            skip = {id(sub) for node in ast.walk(tree)
                    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
                    or isinstance(node, ast.AnnAssign)
                    and getattr(node.target, "id", "") == "RETIRED_ROUTES"
                    for sub in ast.walk(node)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and id(node) not in skip:
                    yield path, node.lineno, node.value


if __name__ == "__main__":
    unittest.main()
