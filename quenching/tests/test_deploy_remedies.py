"""A refusal's printed remedy is run as printed, in the repository that was refused.

Every target is disposable, with its own HOME and no remote; the person's command must survive."""
from __future__ import annotations

import json
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
CQ = ROOT / "quenching/assets/bin/cq"
sys.path.insert(0, str(CQ.parent))

from quenching.common import output  # noqa: E402

BODY = "Rode os testes da pessoa.\n"
COMMAND = f"---\ndescription: Testar.\n---\n{BODY}"


@unittest.skipIf(os.name == "nt", "the printed lines are pasted into a POSIX shell here")
class Remedies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = pathlib.Path(tmp.name)
        (self.base / "home").mkdir()
        self.env = {"HOME": str(self.base / "home"), "PATH": os.environ["PATH"],
                    "GIT_CONFIG_NOSYSTEM": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        self.target = self.base / "meu repo"
        self.target.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "T")
        self.git("config", "user.email", "t@example.invalid")

    def run_in(self, argv, cwd=None, **kwargs):
        return subprocess.run(argv, cwd=cwd or self.target, env=self.env, capture_output=True,
                              text=True, **kwargs)

    def git(self, *argv):
        done = self.run_in(["git", *argv])
        self.assertEqual(0, done.returncode, done.stderr)

    def write(self, rel, text=COMMAND):
        path = self.target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def deploy(self, *argv, cq=CQ):
        return self.run_in([sys.executable, str(cq), "deploy", "--target", str(self.target), *argv])

    def refused(self, *argv, cq=CQ):
        done = self.deploy("--write", *argv, cq=cq)
        self.assertEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertIn("\nremedy: ", done.stderr)
        return done.stderr

    def follow(self, text):
        """Paste the printed commands, from a directory that is not the target."""
        steps = [line for line in text.splitlines() if line.startswith("  ") and line[2] != "-"]
        self.assertTrue(steps, text)
        done = self.run_in(["sh", "-ec", "\n".join(steps)], cwd=self.base)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)

    def installed(self, *skills):
        done = self.deploy("--write")
        self.assertEqual(0, done.returncode, done.stderr)
        for skill in skills:
            for root in (".agents/skills", ".claude/skills"):
                text = (self.target / root / skill / "SKILL.md").read_text(encoding="utf-8")
                self.assertIn(BODY, text)

    def test_a_tracked_command(self):
        self.write(".claude/commands/testar.md")
        self.write(".claude/commands/banco/criar.md")
        self.git("add", "-A")
        self.git("commit", "-qm", "c")
        text = self.refused()
        self.assertNotIn(" add ", text)
        self.follow(text)
        self.installed("testar", "banco-criar")

    def test_an_untracked_command(self):
        self.write(".claude/commands/testar.md")
        self.write(".claude/references/nota.md", "nota\n")
        self.follow(self.refused())
        self.installed("testar")
        self.assertTrue((self.target / ".agents/references/nota.md").is_file())

    def test_a_command_git_ignores(self):
        self.write(".gitignore", ".claude/\n")
        self.write(".claude/commands/testar.md")
        self.write(".claude/references/.env", "SEGREDO=1\n")
        text = self.refused()
        self.assertIn("no command here settles this", text)
        self.assertIn("  - .claude/commands/testar.md\n  - .claude/references/.env\n", text)
        self.assertNotIn(" add ", text)
        self.assertNotIn("migrate --target", text)
        self.assertEqual("", self.run_in(["git", "ls-files"]).stdout)
        # The person's decision: the secret leaves, the command is tracked.
        (self.target / ".claude/references/.env").rename(self.target / ".env")
        (self.target / ".claude/references").rmdir()
        self.git("add", "-f", "--", ".claude/commands/testar.md")
        self.follow(self.refused())
        self.installed("testar")

    def test_only_the_files_the_migration_moves_are_staged(self):
        self.write(".claude/commands/a*.md")
        self.write(".claude/settings.local.json", "{}\n")
        self.write("solto.txt", "x\n")
        text = self.refused()
        self.write(".claude/commands/abc.md")
        self.follow(text)
        listed = self.run_in(["git", "ls-files"]).stdout
        self.assertIn("/a*/SKILL.md", listed)
        for other in ("abc", "settings.local", "solto"):
            self.assertNotIn(other, listed)

    def test_a_name_in_a_printed_command_is_never_run(self):
        self.target = self.target.rename(self.base / "alvo $(touch PWNED1)`touch PWNED2`'\"; touch PWNED3 #")
        self.write(".claude/commands/x$(touch PWNED4)`touch PWNED5`.md")
        self.write(".claude/references/y'; touch PWNED6 #.md", "nota\n")
        self.follow(self.refused())
        self.assertEqual(0, self.deploy("--write").returncode)
        refused = self.run_in([sys.executable, ".agents/quenching/bin/cq", "--root", ".", "ops", "doctor"])
        self.assertEqual(2, refused.returncode)
        self.assertIn(f" --target {shlex.quote(str(self.target))} --modules ", refused.stderr)
        self.follow(refused.stderr.replace("<quenching checkout>", str(ROOT)))
        manifest = json.loads((self.target / ".agents/.quenching-deploy.json").read_text())
        self.assertIn("quenching-ops", manifest["modules"])
        self.write(".claude/quenching.json", "{}\n")
        self.git("add", "-A")
        warned = self.deploy("--json").stdout
        line = next(w for w in json.loads(warned)["warnings"] if ".claude/quenching.json" in w)
        self.run_in(["sh", "-c", line.split(" with: ")[1]], cwd=self.base)
        self.assertEqual([], [str(p) for p in self.base.rglob("PWNED*")])

    def test_a_line_break_in_a_name_does_not_print_a_line_of_its_own(self):
        self.write(".claude/commands/a\n  touch PWNED.sh", "x\n")
        self.assertIn("  - .claude/commands/a\\n  touch PWNED.sh\n", self.refused())

    def test_a_folder_that_is_no_repository(self):
        subprocess.run(["rm", "-rf", str(self.target / ".git")], check=True)
        self.write(".claude/commands/testar.md")
        self.follow(self.refused())
        self.follow(self.refused())
        self.installed("testar")

    def test_a_command_added_after_the_install_is_migrated_by_the_installed_copy(self):
        self.installed()
        self.write(".claude/commands/testar.md")
        self.follow(self.refused(cq=self.target / ".agents/quenching/bin/cq"))
        self.installed("testar")

    def test_what_the_migration_leaves_is_named_first(self):
        self.write(".claude/commands/testar.md")
        self.write(".claude/commands/opsx/propor.md")
        self.write(".claude/commands/rodar.sh", "echo\n")
        text = self.refused()
        self.assertIn("  - .claude/commands/opsx/propor.md\n  - .claude/commands/rodar.sh\n", text)
        self.assertNotIn("migrate --target", text)
        self.write("guardado/propor.md")
        (self.target / ".claude/commands/opsx/propor.md").unlink()
        (self.target / ".claude/commands/rodar.sh").rename(self.target / "rodar.sh")
        self.follow(self.refused())
        # The folder `opsx/` is empty and still there: the next refusal says so.
        if (self.target / ".claude/commands").exists():
            self.assertIn("delete each empty folder", self.refused())
            (self.target / ".claude/commands/opsx").rmdir()
            (self.target / ".claude/commands").rmdir()
        self.installed("testar")

    def test_a_conflict_is_named_by_the_deploy_and_by_the_migration(self):
        self.write(".claude/commands/testar.md")
        self.write("CLAUDE.md", "# Meu\n")
        self.write("AGENTS.md", "# Outro\n")
        self.git("add", "-A")
        pair = "AGENTS.md vs CLAUDE.md — both carry their own instructions"
        self.assertIn(pair, self.refused())
        done = self.run_in([sys.executable, str(CQ), "components", "migrate", "--target",
                            str(self.target), "--write"])
        self.assertEqual(2, done.returncode)
        self.assertIn(pair, done.stderr)
        self.assertIn("\nremedy: settle each pair", done.stderr)
        (self.target / "AGENTS.md").write_text("# Outro\n# Meu\n", encoding="utf-8")
        self.git("rm", "-qf", "CLAUDE.md")
        self.follow(self.refused())
        self.installed("testar")

    def test_the_other_deploy_refusals_name_the_files_and_the_way_out(self):
        self.assertIn("comma list of: specs, ", self.refused("--modules", "nada"))
        skill = ".agents/skills/quenching-specs/SKILL.md"
        self.write(skill, "minha\n")
        self.assertIn(f"  {skill} — exists but no deploy manifest owns it\n", self.refused())
        (self.target / skill).rename(self.target / "minha.md")
        self.installed()
        with (self.target / skill).open("a", encoding="utf-8") as handle:
            handle.write("editada\n")
        self.assertIn(f"  {skill}\nremedy: move each edit", self.refused())
        self.assertEqual(0, self.deploy("--write", "--force").returncode)

    def test_the_json_refusal_carries_the_same_remedy(self):
        self.write(".claude/commands/testar.md")
        payload = json.loads(self.deploy("--write", "--json").stdout)
        self.assertEqual({"ok", "code", "path", "message", "remedy"}, set(payload))
        self.assertEqual("ct-deploy-legacy", payload["code"])
        self.assertIn(payload["remedy"], self.refused())

    def test_doctor_without_zensical_prints_the_remedy(self):
        self.installed()
        bare = self.base / "bin"
        bare.mkdir()
        (bare / "git").symlink_to(subprocess.run(["which", "git"], capture_output=True, text=True,
                                                 check=True).stdout.strip())
        self.env["PATH"] = str(bare)
        done = self.run_in([sys.executable, ".agents/quenching/bin/cq", "doctor"])
        self.assertEqual(2, done.returncode, done.stdout)
        self.assertIn("`zensical` is not on PATH\nremedy: install `zensical`", done.stderr)

    def test_a_module_that_is_not_installed_is_added_by_the_printed_command(self):
        self.installed()
        local = [sys.executable, ".agents/quenching/bin/cq", "--root", ".", "ops", "doctor"]
        refused = self.run_in(local)
        self.assertEqual(2, refused.returncode)
        command = refused.stderr.splitlines()[1].replace("<quenching checkout>", str(ROOT))
        before = json.loads((self.target / ".agents/.quenching-deploy.json").read_text())["modules"]
        done = self.run_in(["sh", "-c", command], cwd=self.base)
        self.assertEqual(0, done.returncode, done.stderr)
        after = json.loads((self.target / ".agents/.quenching-deploy.json").read_text())["modules"]
        self.assertEqual({*before, "quenching-ops"}, set(after))
        self.assertIn("opsRoot", self.run_in(local).stdout + self.run_in(local).stderr)

    def test_the_adoption_guide_says_what_its_verify_answers(self):
        guide = (ROOT / "docs/how-to/adopt-quenching.md").read_text(encoding="utf-8")
        lines = [line.split("#")[0].strip() for line in guide.split("## Verify")[1].splitlines()
                 if line.startswith("python3 $cq")]

        def codes():
            return {line.split("$cq ")[1]: self.run_in(
                ["sh", "-c", f"cq=.agents/quenching/bin/cq; {line}"]).returncode for line in lines}

        ops, proof = "--root . ops doctor --json", "--root . proof doctor --json"
        green = {"components doctor --json": 0, "components lint --json": 0}
        self.installed()
        self.assertEqual({"knowledge validate docs": 1, **green, ops: 2, proof: 2}, codes())
        self.assertEqual(0, self.deploy("--modules", "all", "--write").returncode)
        self.assertEqual({"knowledge validate docs": 1, **green, ops: 2, proof: 2}, codes())
        config = self.target / ".agents/quenching.json"
        document = json.loads(config.read_text(encoding="utf-8"))
        document.setdefault("ops", {}).update(opsRoot="scripts", router="pyproject.toml")
        config.write_text(json.dumps(document), encoding="utf-8")
        self.write("pyproject.toml", "[project]\nname = 'x'\nversion = '0'\n")
        (self.target / "scripts").mkdir()
        (self.target / "tests").mkdir()
        self.assertEqual({"knowledge validate docs": 1, **green, ops: 0, proof: 1}, codes())


class ShellLine(unittest.TestCase):
    """Each printed command that carries a value is built by `shell_line`: no pillar quotes by hand."""

    NAME = "a $(touch P)`touch P`'; touch P"

    def test_a_posix_shell_reads_back_the_same_words(self):
        with mock.patch.object(output.os, "name", "posix"):
            self.assertEqual(["cq", self.NAME], shlex.split(output.shell_line(["cq", self.NAME])))

    def test_windows_quotes_what_either_shell_would_read(self):
        with mock.patch.object(output.os, "name", "nt"):
            self.assertEqual("cq C:\\r\\x \"C:\\a&b c\\\\\" 'C:\\$(x)'",
                             output.shell_line(["cq", "C:\\r\\x", "C:\\a&b c\\", "C:\\$(x)"]))

    def test_the_other_pillars_quote_the_value(self):
        from quenching.common import surface_version
        from quenching.git import slots
        from quenching.specs.commands import promote
        quoted = output.shell_line([self.NAME])
        self.assertIn(f"git -C {quoted} switch", slots.migrate_hint(self.NAME))
        held = {"slots": [{"n": 1, "path": self.NAME, "branch": "b", "holder": {}, "locked": "",
                           "state": "held"}]}
        self.assertTrue(slots._holders(held)[0]["release"].endswith(quoted))
        self.assertIn(f"git merge {quoted}`", surface_version.line(
            {"local": "1", "base": "2", "ref": self.NAME}))
        info = {"id": 1, "frontmatter": {}}
        self.assertIn(f"git fetch {quoted} ", promote.merge_exit(info, remote=self.NAME))


if __name__ == "__main__":
    unittest.main()
