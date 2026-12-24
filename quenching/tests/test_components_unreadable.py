"""`sk-unreadable`: a surface file that is not UTF-8 is reported once, never judged as empty."""
import contextlib
import io
import json
import pathlib
import tempfile
import unittest
from types import SimpleNamespace

import _paths  # noqa: F401  — must precede the `quenching` import
from quenching.components.commands.doctor import _doctor_findings
from quenching.components.commands.lint import cmd_lint
from quenching.components.surface import load_surface

LATIN1 = "---\ndescription: ação\n---\n\nVeja `/quenching-gone` e `docs/sumiu.md`.\n".encode("latin-1")
SKILL = ('---\nname: front-verb\ndescription: Do the verb. Use for "do the verb". '
         'Not for: other work.\n---\n\nBody.\n')


class TestUnreadable(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name)
        # a `quenching-` route on the surface is what makes lint read the project's prose too
        self.write(".agents/skills/quenching-verb/SKILL.md", SKILL.replace("front-verb", "quenching-verb").encode())

    def write(self, name: str, content: bytes):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def lint(self) -> list[tuple[str, str]]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            cmd_lint(SimpleNamespace(path=str(self.repo / ".agents"), json=True), str(self.repo))
        return [(f["code"], f["path"]) for f in json.loads(output.getvalue())["findings"]]

    def doctor(self) -> list[tuple[str, str]]:
        return [(f["code"], f["path"]) for f in _doctor_findings(load_surface(str(self.repo / ".agents")))]

    def test_lint_names_each_unreadable_file_once_and_nothing_else_about_it(self):
        names = [".agents/skills/bad-one/SKILL.md", ".agents/skills/front-verb/references/a.md",
                 ".agents/quenching/references/b.md", ".claude/agents/runner.md", "docs/c.md"]
        for name in names:
            self.write(name, LATIN1)
        found = self.lint()
        for suffix in ("bad-one/SKILL.md", "references/a.md", "references/b.md", "agents/runner.md",
                       "docs/c.md"):
            with self.subTest(file=suffix):
                self.assertEqual(["sk-unreadable"],
                                 [code for code, path in found if path.endswith(suffix)])

    def test_a_readable_surface_and_a_missing_file_report_no_unreadable(self):
        self.assertNotIn("sk-unreadable", [code for code, _ in self.lint()])

    def test_doctor_reports_the_skill_the_agent_and_the_harness_without_a_second_finding(self):
        self.write(".agents/skills/bad-one/SKILL.md", LATIN1)
        self.write(".claude/agents/runner.md", LATIN1)
        self.write("AGENTS.md", LATIN1)
        self.write(".agents/quenching.json", b'{"shared": {"workArea": ".quenching"}}\n')
        found = self.doctor()
        self.assertEqual(sorted([("sk-unreadable", "bad-one/SKILL.md"),
                                 ("sk-unreadable", "agents/runner.md"),
                                 ("sk-unreadable", "AGENTS.md")]), sorted(found))


if __name__ == "__main__":
    unittest.main()
