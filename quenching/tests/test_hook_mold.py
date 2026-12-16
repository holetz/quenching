"""The hook mold, copied as a person copies it: every wiring shape runs its check from any directory."""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

import _paths  # noqa: F401
from quenching.components.hooks import parse_frontmatter_hooks

PRODUCT = pathlib.Path(__file__).resolve().parents[1]
MOLD = PRODUCT / "assets" / "templates" / "automation" / "hook.md"
HOOK_NEW = PRODUCT / "skills" / "quenching-components" / "references" / "hook-new.md"
OTHER = '{"hook_event_name": "Other"}'
MATCHING = '{"hook_event_name": "PreToolUse"}'


def blocks(path: pathlib.Path, language: str) -> list[str]:
    return re.findall(rf"^```{language}\n(.*?)^```$", path.read_text(encoding="utf-8"), re.M | re.S)


def fill(text: str) -> str:
    return (text.replace("<name>", "check").replace("<Event>", "PreToolUse")
            .replace("finding = None\n", 'finding = "achado"\n', 1))


def wirings() -> dict[str, str]:
    """The command of each shape, read by the parser its client uses."""
    frontmatter, understood = parse_frontmatter_hooks(f"---\nname: x\n{fill(blocks(MOLD, 'yaml')[0])}---\n")
    assert understood
    settings = json.loads(fill(blocks(MOLD, "json")[0]))["hooks"]
    return {"frontmatter": frontmatter["PostToolUse"][0]["hooks"][0]["command"],
            "settings": settings["PreToolUse"][0]["hooks"][0]["command"]}


@unittest.skipIf(os.name == "nt", "the mold's wiring is POSIX shell")
class HookMold(unittest.TestCase):
    def project(self, name: str = "projeto", script: bool = True) -> pathlib.Path:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(os.path.realpath(tmp.name)) / name
        (root / "src" / "fundo").mkdir(parents=True)
        (root / ".claude" / "hooks").mkdir(parents=True)
        (root / ".claude" / "settings.json").write_text(fill(blocks(MOLD, "json")[0]), encoding="utf-8")
        if script:
            (root / ".claude" / "hooks" / "check.py").write_text(
                fill(blocks(MOLD, "python")[0]), encoding="utf-8")
        return root

    def fire(self, command: str, root: pathlib.Path, cwd: pathlib.Path, payload: str) -> tuple[int, str, str]:
        done = subprocess.run(command, shell=True, cwd=cwd, input=payload, text=True, capture_output=True,
                              env={**os.environ, "CLAUDE_PROJECT_DIR": str(root)})
        return done.returncode, done.stdout.strip(), done.stderr.strip()

    def test_each_shape_checks_from_the_root_and_from_a_subfolder(self):
        for name in ("projeto", "um projeto com espaço"):
            root = self.project(name)
            for shape, command in wirings().items():
                for cwd in (root, root / "src" / "fundo"):
                    with self.subTest(shape=shape, root=name, cwd=cwd.name):
                        self.assertEqual(self.fire(command, root, cwd, OTHER), (0, "{}", ""))
                        self.assertEqual(self.fire(command, root, cwd, MATCHING),
                                         (0, '{"systemMessage": "achado"}', ""))

    def test_a_missing_script_is_a_no_op_in_each_shape(self):
        root = self.project(script=False)
        for shape, command in wirings().items():
            for cwd in (root, root / "src" / "fundo"):
                with self.subTest(shape=shape, cwd=cwd.name):
                    self.assertEqual(self.fire(command, root, cwd, MATCHING), (0, "", ""))

    def step_7(self, root: pathlib.Path) -> subprocess.CompletedProcess[str]:
        snippet = re.search(r"<<'PY'\n(.*?)^PY$", "".join(blocks(HOOK_NEW, "bash")), re.M | re.S).group(1)
        snippet = fill(snippet).replace("<other>", "Other").replace("<one matching payload>", MATCHING)
        return subprocess.run([sys.executable, "-"], cwd=root, input=snippet, text=True, capture_output=True)

    def test_the_verify_step_of_hook_new_runs_the_wiring_from_both_directories(self):
        done = self.step_7(self.project("com espaço"))
        self.assertEqual(done.returncode, 0, done.stderr)
        fired = '0 {"systemMessage": "achado"}'
        self.assertEqual([line.rstrip() for line in done.stdout.splitlines()],
                         [". 0 {}", ".claude/hooks 0 {}", f". {fired}", f".claude/hooks {fired}"])

    def test_the_verify_step_shows_a_relative_wiring_that_only_works_at_the_root(self):
        root = self.project()
        settings = root / ".claude" / "settings.json"
        settings.write_text(settings.read_text(encoding="utf-8").replace("$CLAUDE_PROJECT_DIR", "."),
                            encoding="utf-8")
        lines = [line.rstrip() for line in self.step_7(root).stdout.splitlines()]
        self.assertEqual(lines[:2], [". 0 {}", ".claude/hooks 0"])


if __name__ == "__main__":
    unittest.main()
