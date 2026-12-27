"""Executable proofs for `cq components migrate`: the legacy `.claude/` source moves to `.agents/`."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from urllib.parse import unquote

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.frontmatter import parse_frontmatter
from quenching.components.commands import migrate
from quenching.components.commands.cli import main as components_main

COMMAND = ("---\ndescription: Create a table.\nallowed-tools: Bash\n---\n"
           "Read .claude/references/bundle/rules.md and .claude/commands/bundle/tabela/criar.md.\n"
           "Then run /bundle:tabela:criar, never /bundle:tabela:criar:x.\n"
           'Or call Skill(skill="bundle:tabela:criar"), Skill(\'bundle:tabela:criar\', args="t"), '
           'Skill(bundle:tabela:criar) or {"skill": "bundle:tabela:criar"}, '
           'never Skill(skill="bundle:tabela:criar:x").\n'
           "Branch with /quenching-git branch first.\n"
           + "".join(f"Step {n}: a line of body that the move keeps unchanged.\n"
                     for n in range(20)))


class Migrate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = pathlib.Path(tmp.name)
        self.git("init", "-q")
        self.write(".claude/commands/bundle/tabela/criar.md", COMMAND)
        self.write(".claude/references/bundle/rules.md", "rules\n")
        self.write(".claude/quenching.json", '{"backend": "github"}\n')
        self.write(".claude/agents/runner.md", "---\nname: runner\n---\n")
        self.write("CLAUDE.md", "# Instructions\n")
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "legacy")

    def commit(self, message="next"):
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message)

    def git(self, *argv):
        return subprocess.run(["git", "-C", str(self.repo), *argv], check=True,
                              capture_output=True, text=True).stdout

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = components_main(["migrate", "--target", str(self.repo), "--json", *argv])
        return code, json.loads(out.getvalue() or "{}")

    def test_plan_writes_nothing_and_exits_1(self):
        code, payload = self.run_cli()
        self.assertEqual((1, False), (code, payload["conformant"]))
        self.assertEqual({".claude/commands/bundle/tabela/criar.md":
                          ".agents/skills/bundle-tabela-criar/SKILL.md"}, payload["renames"])
        self.assertTrue((self.repo / ".claude/commands/bundle/tabela/criar.md").is_file())

    def test_write_moves_the_source(self):
        self.assertEqual(0, self.run_cli("--write")[0])
        skill = (self.repo / ".agents/skills/bundle-tabela-criar/SKILL.md").read_text()
        self.assertTrue(skill.startswith("---\nname: bundle-tabela-criar\ndescription:"))
        self.assertIn(".agents/references/bundle/rules.md", skill)
        self.assertIn(".agents/skills/bundle-tabela-criar/SKILL.md", skill)
        self.assertIn("run /bundle-tabela-criar, never /bundle:tabela:criar:x.", skill)
        self.assertEqual("rules\n", (self.repo / ".agents/references/bundle/rules.md").read_text())
        self.assertFalse((self.repo / ".agents/skills/bundle").exists())
        self.assertFalse((self.repo / ".claude/commands").exists())
        self.assertEqual('{"backend": "github"}\n',
                         (self.repo / ".agents/quenching.json").read_text())
        self.assertEqual("# Instructions\n", (self.repo / "AGENTS.md").read_text())
        self.assertFalse((self.repo / "CLAUDE.md").exists())
        self.assertTrue((self.repo / ".claude/agents/runner.md").is_file())
        status = self.git("status", "--porcelain")
        self.assertIn("R  .claude/commands/bundle/tabela/criar.md -> "
                      ".agents/skills/bundle-tabela-criar/SKILL.md", status)

    def test_second_pass_is_conformant(self):
        self.run_cli("--write")
        code, payload = self.run_cli()
        self.assertEqual((0, True), (code, payload["conformant"]))

    def test_two_configurations_that_differ_are_a_conflict_and_nothing_is_written(self):
        self.write(".agents/quenching.json", '{"backend": "git"}\n')
        self.git("add", "-A")
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertEqual(".agents/quenching.json", payload["conflicts"][0]["path"])
        self.assertEqual(2, self.run_cli("--write")[0])
        self.assertTrue((self.repo / ".claude/commands/bundle/tabela/criar.md").is_file())

    def test_untracked_home_beside_the_legacy_file_is_a_conflict(self):
        self.write(".agents/quenching.json", '{"backend": "git"}\n')
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertEqual("the home exists but is not tracked", payload["conflicts"][0]["why"])
        self.assertTrue((self.repo / ".claude/quenching.json").is_file())

    def test_own_instructions_in_both_harness_files_are_a_conflict(self):
        self.write("AGENTS.md", "# Other\n")
        self.git("add", "-A")
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertEqual("AGENTS.md", payload["conflicts"][0]["path"])

    def test_an_agents_md_equal_to_claude_md_removes_the_duplicate(self):
        self.write("AGENTS.md", "# Instructions\n")
        self.git("add", "-A")
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertEqual([], payload["conflicts"])
        self.assertIn({"op": "remove", "path": "CLAUDE.md",
                       "why": "duplicate of AGENTS.md; one source remains"}, payload["operations"])
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertFalse((self.repo / "CLAUDE.md").exists())

    def test_agents_md_without_claude_md_adds_no_pointer(self):
        self.git("mv", "CLAUDE.md", "AGENTS.md")
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertNotIn("CLAUDE.md", [op.get("path") for op in payload["operations"]])
        self.assertEqual([], payload["conflicts"])
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertFalse((self.repo / "CLAUDE.md").exists())

    def test_a_pointer_only_claude_md_is_removed(self):
        self.write("AGENTS.md", "# Instructions\n")
        self.write("CLAUDE.md", "@AGENTS.md\n")
        self.commit()
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertIn({"op": "remove", "path": "CLAUDE.md",
                       "why": "legacy @AGENTS.md pointer; AGENTS.md is read directly"},
                      payload["operations"])
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertFalse((self.repo / "CLAUDE.md").exists())

    def test_a_copy_beside_its_source_is_a_conflict_and_nothing_is_written(self):
        """The copies the retired `translate` verb wrote are no longer recognised: whoever wrote a
        second editable copy, the human settles it."""
        self.write(".agents/skills/bundle/tabela/criar/SKILL.md",
                   "---\nname: criar\ndescription: My own skill.\n---\nhand written\n")
        self.write(".agents/references/bundle/rules.md", "my own rules\n")
        self.commit()
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertEqual({".agents/skills/bundle-tabela-criar/SKILL.md", ".agents/references/bundle/rules.md"},
                         {conflict["path"] for conflict in payload["conflicts"]})
        self.assertEqual({"two editable copies"}, {conflict["why"] for conflict in payload["conflicts"]})
        self.assertEqual(2, self.run_cli("--write")[0])
        self.assertEqual("", self.git("status", "--porcelain"))

    def test_the_skill_tool_forms_are_rewritten(self):
        self.assertEqual(0, self.run_cli("--write")[0])
        skill = (self.repo / ".agents/skills/bundle-tabela-criar/SKILL.md").read_text()
        self.assertIn('Or call Skill(skill="bundle-tabela-criar"), '
                      'Skill(\'bundle-tabela-criar\', args="t"), Skill(bundle-tabela-criar) or '
                      '{"skill": "bundle-tabela-criar"}, never Skill(skill="bundle:tabela:criar:x").',
                      skill)

    def test_legacy_openspec_and_opsx_stay_where_they_are(self):
        self.write(".claude/commands/opsx/propose.md", "---\ndescription: Propose.\n---\nbody\n")
        self.write(".claude/skills/openspec-propose/SKILL.md",
                   "---\nname: openspec-propose\ndescription: Openspec.\n---\nbody\n")
        self.commit()
        code, payload = self.run_cli()
        touched = json.dumps(payload["operations"]) + json.dumps(payload["conflicts"])
        self.assertNotIn("opsx", touched)
        self.assertNotIn("openspec", touched)
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertTrue((self.repo / ".claude/commands/opsx/propose.md").is_file())
        self.assertTrue((self.repo / ".claude/skills/openspec-propose/SKILL.md").is_file())
        self.assertEqual(0, self.run_cli()[0])

    def test_a_nested_skill_flattens_with_its_sibling_files_and_the_bridge_copies_them(self):
        nested = ".agents/skills/mlops/comum/"
        self.write(nested + "SKILL.md", "---\nname: comum\ndescription: Shared.\n---\n"
                                        "Run .agents/skills/mlops/comum/scripts/run.sh.\n")
        self.write(nested + "scripts/run.sh", "#!/bin/sh\necho ok\n")
        self.write(nested + "references/notes.md", "notes\n")
        self.write(nested + "deeper/SKILL.md", "---\nname: deeper\ndescription: Deeper.\n---\n")
        self.write(nested + "deeper/data.txt", "data\n")
        self.commit()
        code, payload = self.run_cli()
        self.assertEqual([], payload["conflicts"])
        self.assertEqual(".agents/skills/mlops-comum/scripts/run.sh",
                         payload["renames"][nested + "scripts/run.sh"])
        self.assertEqual(0, self.run_cli("--write")[0])
        flat = self.repo / ".agents/skills/mlops-comum"
        self.assertEqual({"SKILL.md", "scripts/run.sh", "references/notes.md"},
                         {p.relative_to(flat).as_posix() for p in flat.rglob("*") if p.is_file()})
        self.assertIn("Run .agents/skills/mlops-comum/scripts/run.sh.", (flat / "SKILL.md").read_text())
        self.assertTrue((self.repo / ".agents/skills/mlops-comum-deeper/data.txt").is_file())
        self.assertFalse((self.repo / ".agents/skills/mlops").exists())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, components_main(["bridge", "--target", str(self.repo), "--write",
                                                 "--json"]))
        copy = self.repo / ".claude/skills/mlops-comum"
        self.assertEqual("#!/bin/sh\necho ok\n", (copy / "scripts/run.sh").read_text())
        self.assertEqual("notes\n", (copy / "references/notes.md").read_text())

    def test_scoped_rules_move_to_the_generic_layer(self):
        self.write(".claude/rules/guard.md",
                   "---\npaths:\n  - \"src/**\"\n---\n\nA rule.\n")
        self.commit()
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertIn({"op": "move", "from": ".claude/rules/guard.md",
                       "to": ".agents/rules/guard.md"}, payload["operations"])
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual("---\npaths:\n  - \"src/**\"\n---\n\nA rule.\n",
                         (self.repo / ".agents/rules/guard.md").read_text())
        self.assertFalse((self.repo / ".claude/rules").exists())
        self.assertEqual(0, self.run_cli()[0])

    def test_a_rule_beside_its_source_is_a_conflict_and_nothing_is_written(self):
        self.write(".claude/rules/guard.md", "---\npaths:\n  - \"src/**\"\n---\n\nMine.\n")
        self.write(".agents/rules/guard.md", "---\npaths:\n  - \"lib/**\"\n---\n\nTheirs.\n")
        self.commit()
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        self.assertIn({"path": ".agents/rules/guard.md",
                       "with": ".claude/rules/guard.md",
                       "why": "two editable copies"}, payload["conflicts"])
        self.assertEqual(2, self.run_cli("--write")[0])
        self.assertTrue((self.repo / ".claude/rules/guard.md").is_file())

    def test_a_deploy_owned_rule_projection_is_not_the_migrations(self):
        self.write(".claude/rules/guard.md", "---\npaths:\n  - \"src/**\"\n---\n\nMine.\n")
        self.write(".agents/.quenching-deploy.json", json.dumps({
            "files": {".claude/rules/guard.md": "h"}}))
        self.commit()
        code, payload = self.run_cli()
        touched = json.dumps(payload["operations"]) + json.dumps(payload["conflicts"])
        self.assertNotIn(".claude/rules/guard.md", touched)

    def test_what_the_deploy_installed_is_never_the_migrations(self):
        self.write(".agents/skills/quenching-git/SKILL.md", "---\nname: quenching-git\n---\n")
        self.write(".agents/skills/quenching-git/references/nested/x.md", "x\n")
        self.write(".agents/quenching/agents/runner.md", "runner\n")
        self.write(".claude/skills/quenching-git/SKILL.md", "---\nname: quenching-git\n---\n")
        self.write(".agents/.quenching-deploy.json", json.dumps({
            "skills": ["quenching-git"],
            "files": {".agents/quenching/agents/runner.md": "h",
                      ".claude/skills/quenching-git/SKILL.md": "h"}}))
        self.commit()
        code, payload = self.run_cli()
        touched = json.dumps(payload["operations"]) + json.dumps(payload["conflicts"])
        self.assertNotIn("quenching-git", touched)
        self.assertNotIn("runner", touched)
        self.assertEqual([], payload["conflicts"])

    def test_a_skill_of_the_target_with_the_reserved_prefix_is_a_conflict(self):
        self.write(".claude/commands/quenching-mine.md", "---\ndescription: Mine.\n---\nbody\n")
        self.write(".agents/skills/quenching-other/SKILL.md", "---\nname: quenching-other\n---\n")
        self.commit()
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        reserved = {c["path"] for c in payload["conflicts"] if c["why"] == "reserved prefix"}
        self.assertEqual({".agents/skills/quenching-mine", ".agents/skills/quenching-other"}, reserved)
        self.assertEqual(2, self.run_cli("--write")[0])

    def add_family(self, family="bi", flows=("alfa", "beta", "gama")):
        for flow in flows:
            self.write(f".claude/commands/{family}/{flow}.md",
                       f"---\ndescription: Run {flow} now. It does more.\n"
                       f"allowed-tools: Read, Bash(git add:*)\n---\nBody of {flow}.\n")
        self.commit()

    def test_the_plan_names_the_router_candidates_and_writes_nothing(self):
        self.add_family()
        code, payload = self.run_cli()
        self.assertEqual(1, code)
        (router,) = [r for r in payload["routers"] if r["family"] == "bi"]
        self.assertEqual(("new", "bi"), (router["kind"], router["router"]))
        self.assertEqual(["bi-alfa", "bi-beta", "bi-gama"], router["members"])
        self.assertEqual(["alfa", "beta", "gama"], router["flows"])
        self.assertEqual(["Read", "Bash(git add:*)"], router["grant"])
        self.assertEqual([], router["conflicts"])
        self.assertEqual("", self.git("status", "--porcelain"))

    def lint_codes(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            components_main(["--root", str(self.repo / ".agents"), "lint", "--json"])
        return {item["code"] for item in json.loads(out.getvalue()).get("findings", [])}

    def test_writing_a_router_groups_the_family_with_history_and_a_second_pass_is_clean(self):
        self.add_family()
        self.write(".agents/references/note.md", "Call /bi:alfa then /bi-beta, never /bi-alfa-x.\n")
        self.write(".agents/references/other.md", "See /bi-gama and .agents/skills/bi-alfa/SKILL.md.\n")
        self.commit()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        home = self.repo / ".agents/skills/bi"
        self.assertEqual({"SKILL.md", "references/alfa.md", "references/beta.md",
                          "references/gama.md"},
                         {p.relative_to(home).as_posix() for p in home.rglob("*") if p.is_file()})
        reference = (home / "references/alfa.md").read_text()
        self.assertTrue(reference.startswith("---\ndescription: Run alfa now."))
        self.assertNotIn("name:", reference.split("---")[1])
        self.assertIn("Body of alfa.", reference)
        router = (home / "SKILL.md").read_text()
        self.assertIn("allowed-tools: Read, Bash(git add:*)", router)
        self.assertIn("| `beta` | [references/beta.md](.agents/skills/bi/references/beta.md) |", router)
        self.assertFalse((self.repo / ".agents/skills/bi-alfa").exists())
        self.assertIn("Call /bi alfa then /bi beta, never /bi-alfa-x.",
                      (self.repo / ".agents/references/note.md").read_text())
        self.assertIn("See /bi gama and .agents/skills/bi/references/alfa.md.",
                      (self.repo / ".agents/references/other.md").read_text())
        self.assertNotIn("sk-router-grant", self.lint_codes())
        self.assertNotIn("sk-router-description", self.lint_codes())
        code, payload = self.run_cli()
        self.assertEqual((0, True, []), (code, payload["conformant"], payload["routers"]))
        self.commit("grouped")
        log = self.git("log", "--follow", "--oneline", "--", ".agents/skills/bi/references/alfa.md")
        self.assertIn("next", log)

    def add_grants(self, *heads):
        for flow, head in zip(("alfa", "beta", "gama"), heads):
            self.write(f".claude/commands/bi/{flow}.md",
                       f"---\ndescription: Run {flow} now.\n{head}---\nBody of {flow}.\n")
        self.commit()

    def test_members_in_every_form_give_one_line_with_the_exact_union(self):
        self.add_grants("allowed-tools: Read, Bash(git add:*, git commit:*)\n",
                        "allowed-tools: [Read, Bash(git log:*, git show:*)]\n",
                        "allowed-tools:\n  - Bash(git add:*, git commit:*)\n  - Grep\n")
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        router = (self.repo / ".agents/skills/bi/SKILL.md").read_text()
        self.assertEqual(["allowed-tools: Read, Bash(git add:*, git commit:*), "
                          "Bash(git log:*, git show:*), Grep"],
                         [ln for ln in router.splitlines() if ln.startswith("allowed-tools:")])
        self.assertNotIn("sk-router-grant", self.lint_codes())

    def test_a_bash_in_any_list_yaml_accepts_reaches_the_router(self):
        for head in ("allowed-tools:\n- Read\n- Bash\n", "allowed-tools: [\n  Read,\n  Bash\n]\n",
                     "allowed-tools:\n  - Read\n  -\n  - Bash # shell\n", "allowed-tools: Read Bash\n",
                     "allowed-tools: |\n  Read\n  Bash\n"):
            with self.subTest(head=head):
                self.add_grants(head, "allowed-tools:\n  # none yet\n", "allowed-tools: Read\n")
                (router,) = self.run_cli()[1]["routers"]
                self.assertEqual((["Read", "Bash"], []), (router["grant"], router["conflicts"]))

    def test_a_grant_with_text_left_unread_is_a_conflict(self):
        for head in ("[\n  Read\n], Bash", "[\n  Read\n],", "[\n  Read\n] x", "[\n  Read\n]]",
                     "[\n  Read\n];", "\n- Read\nBash", "\n- Read\nBash(git log:*)",
                     "[Read]\n  Bash", "\n  - Read\n  Bash", "\nBash", "|\n  Read\nBash", "{Bash}"):
            for nl in ("\n", "\r\n"):
                with self.subTest(head=head, nl=nl):
                    self.add_grants(f"allowed-tools: {head}\n".replace("\n", nl),
                                    "allowed-tools: Read\n", "allowed-tools: Grep\n")
                    (router,) = self.run_cli()[1]["routers"]
                    self.assertTrue(router["conflicts"])
        self.add_grants("allowed-tools: [Read]\nBash(git log:*)\n", "allowed-tools: {Bash: x}\n",
                        "allowed-tools: [[Bash], Read]\n")
        (router,) = self.run_cli()[1]["routers"]
        for text, conflict in zip(("`Bash(git log:*)`", "`Bash: x`", "`[Bash]`"),
                                  router["conflicts"], strict=True):
            self.assertIn(text, conflict["why"])

    def test_a_key_of_any_name_below_the_grant_is_no_part_of_it(self):
        for nl in ("\n", "\r\n"):
            keys = nl.join(("cost (USD): 3", "a, b: 3", "-x: 3", "'it''s': 3", '"a\\"b": 3', '"on" : 3'))
            for grant in ("[Read, Bash]", "Read", f"{nl}- Read{nl}- Bash"):
                with self.subTest(grant=grant, nl=nl):
                    self.add_grants(*(f"allowed-tools: {grant}{nl}{keys}{nl}" for _ in range(3)))
                    self.assertEqual([], self.run_cli()[1]["routers"][0]["conflicts"])
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        self.assertNotIn("sk-frontmatter-unparsed", self.lint_codes())

    def test_no_tool_is_lost_in_silence_whatever_the_value(self):
        tokens = ("Read", "Bash", "Grep", "[", "]", "],", "]]", "{", "}", ",", "\n", "\n  ", "\n- ",
                  "\n  - ", "\n]", '"', "'", " ", ";", " # Edit\n", "|", "\n\n")
        draw = random.Random(3002)
        for _ in range(20000):
            value = "".join(draw.choice(tokens) for _ in range(draw.randint(1, 8)))
            first, *rest = re.sub(r"(^|\s)#.*", r"\1", value, flags=re.M).split("\n")
            plain = first.strip() not in ("", "|") and first.strip()[0] not in "\"'[{"
            if plain and all(ln[:1] in ("", " ") for ln in rest):
                continue    # a plain scalar wrapped onto indented lines: read to its first line only
            for nl in ("\n", "\r\n"):
                text = f"---\nallowed-tools: {value}\nname: x\n---\n".replace("\n", nl)
                grant = parse_frontmatter(text)["allowed-tools"]
                if migrate._unreadable_grant(text, grant):
                    continue
                found = " ".join(migrate._split_tools(grant))
                for tool in ("Read", "Bash", "Grep"):
                    self.assertEqual(found.count(tool), "\n".join([first, *rest]).count(tool), text)

    def test_members_without_a_grant_add_nothing(self):
        self.add_grants("allowed-tools: null\n", "allowed-tools: []\n", "allowed-tools:\n")
        (router,) = self.run_cli()[1]["routers"]
        self.assertEqual(([], []), (router["grant"], router["conflicts"]))

    def test_a_grant_that_cannot_be_written_as_it_is_read_is_a_conflict(self):
        bad = ("allowed-tools:\n  Bash: x\n", "allowed-tools: {Bash: x}\n",
               "allowed-tools: [[Bash], Read]\n", "allowed-tools:\n  Bash\n  Read\n",
               "allowed-tools: [\n  Bash,\n  Read\n", "allowed-tools: [Bash, Read\n",
               "allowed-tools:\n  - Bash(x\n", "allowed-tools:\n  - \"Bash(grep ' #':*)\"\n")
        for head in bad:
            with self.subTest(head=head):
                self.add_grants(head, "allowed-tools: Read\n", "allowed-tools: Grep\n")
                (router,) = self.run_cli()[1]["routers"]
                self.assertTrue(router["conflicts"])
                self.assertEqual(2, self.run_cli("--write", "--router", "bi")[0])
                self.assertFalse((self.repo / ".agents/skills/bi").exists())

    def test_only_the_named_family_is_touched(self):
        self.add_family("bi")
        self.add_family("ops", ("um", "dois", "tres"))
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        self.assertTrue((self.repo / ".agents/skills/ops-um/SKILL.md").is_file())
        self.assertEqual(["ops"], [r["family"] for r in self.run_cli()[1]["routers"]])

    def test_an_existing_router_drops_its_shortcuts_when_the_reference_is_there(self):
        self.add_family("bi")
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        # the old mold: router + .agents/references/bi-flows + typed-only shortcuts
        for flow in ("alfa", "beta", "gama"):
            self.write(f".agents/skills/bi-{flow}/SKILL.md",
                       f"---\nname: bi-{flow}\ndescription: Shortcut {flow}.\n"
                       "disable-model-invocation: true\n---\nRead .agents/references/bi-flows/"
                       f"{flow}.md\n")
            self.git("rm", "-q", "-f", f".agents/skills/bi/references/{flow}.md")
            self.write(f".agents/references/bi-flows/{flow}.md", f"flow {flow}\n")
        self.commit()
        code, payload = self.run_cli()
        (router,) = payload["routers"]
        self.assertEqual(("existing", []), (router["kind"], router["conflicts"]))
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        self.assertFalse((self.repo / ".agents/skills/bi-alfa").exists())
        self.assertEqual("flow beta\n", (self.repo / ".agents/skills/bi/references/beta.md").read_text())
        self.assertEqual((0, []), (lambda r: (r[0], r[1]["routers"]))(self.run_cli()))

    def add_linked_family(self):
        """Three skills of the generic layer whose files link to each other and to the outside."""
        skill = "---\nname: bi-{0}\ndescription: Run {0} now.\nallowed-tools: Read\n---\n"
        for flow in ("alfa", "beta", "gama"):
            self.write(f".agents/skills/bi-{flow}/SKILL.md", skill.format(flow) + "Body.\n")
        self.write("wiki/a b.md", "# Doc\n")
        self.write(".agents/references/note.md", "# Note\n")
        self.write(".agents/skills/bi-alfa/references/b.md", "# B\n")
        self.write(".agents/skills/bi-alfa/img.png", "png")

    LINKS = {
        ".agents/skills/bi-alfa/SKILL.md": (
            ("[k](references/b.md)", "[k](alfa/references/b.md)"),
            ("[k](./references/b.md#sec)", "[k](alfa/references/b.md#sec)"),
            ("[k](references/)", "[k](alfa/references/)"),
            ("[k](SKILL.md#sec)", "[k](alfa.md#sec)"),
            ("[![i](img.png)](../bi-beta/SKILL.md)", "[![i](alfa/img.png)](beta.md)"),
            ("[k](../bi-beta/)", "[k](beta.md)"),
            ("[k](../../references/note.md 'T')", "[k](../../../references/note.md 'T')"),
            ("[k](<../../../wiki/a b.md>)", "[k](<../../../../wiki/a b.md>)"),
            ("[k](../../../wiki/a%20b.md?x=1#s)", "[k](../../../../wiki/a%20b.md?x=1#s)"),
            ("[ref]: references/b.md", "[ref]: alfa/references/b.md"),
        ),
        ".agents/skills/bi-alfa/references/a.md": (
            ("[k](../SKILL.md)", "[k](../../alfa.md)"),
            ("[k](../SKILL.md#sec)", "[k](../../alfa.md#sec)"),
            ("[k](b.md)", "[k](b.md)"),
            ("[k](./b.md)", "[k](./b.md)"),
            ("[k](../references/b.md)", "[k](../references/b.md)"),
            ("[k](../../bi-alfa/references/b.md#s)", "[k](b.md#s)"),
            ("[k](..)", "[k](../../alfa.md)"),
            ("[k](../../bi-gama/SKILL.md)", "[k](../../gama.md)"),
            ("[k](../../../../README.md)", "[k](../../../../../../README.md)"),
        ),
        "README.md": (
            ("[k](.agents/skills/bi-alfa/SKILL.md#s)", "[k](.agents/skills/bi/references/alfa.md#s)"),
            ("[k](wiki/a%20b.md)", "[k](wiki/a%20b.md)"),
            ("[k](./wiki/../wiki/a%20b.md)", "[k](./wiki/../wiki/a%20b.md)"),
            ("[k](.agents/skills/bi-alfa/../../references/note.md)", "[k](.agents/references/note.md)"),
        ),
        "wiki/guide.md": (
            ("[k](../.agents/skills/bi-alfa/references/b.md)",
             "[k](../.agents/skills/bi/references/alfa/references/b.md)"),
        ),
    }
    # What is no link, or was broken before the move, stays as written in every file.
    KEPT = ("[k](#sec)", "[k](https://x.test/SKILL.md)", "[k](mailto:a@x.test)", "[k](missing.md)",
            "[k](../missing/SKILL.md#s)", "`[k](../SKILL.md)`", "```\n[k](../SKILL.md)\n```",
            "````md\n```\n[k](SKILL.md)\n```\n````", "> ```\n> [k](SKILL.md)\n> ```",
            "    [k](SKILL.md)", r"\[k](SKILL.md)")

    def test_grouping_recomputes_the_relative_links_it_would_break(self):
        self.add_linked_family()
        for rel, pairs in self.LINKS.items():
            path = self.repo / rel
            head = path.read_text() if path.is_file() else ""
            self.write(rel, head + "\n\n".join([old for old, _ in pairs] + list(self.KEPT)) + "\n")
        self.commit()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        home = ".agents/skills/bi/references"
        places = {".agents/skills/bi-alfa/SKILL.md": f"{home}/alfa.md",
                  ".agents/skills/bi-alfa/references/a.md": f"{home}/alfa/references/a.md"}
        for rel, pairs in self.LINKS.items():
            path = self.repo / places.get(rel, rel)
            text = path.read_text()
            expected = "\n\n".join([new for _, new in pairs] + list(self.KEPT)) + "\n"
            with self.subTest(rel):
                self.assertEqual(expected, text[-len(expected):])
            for _, new in pairs:
                for target in re.findall(r"\]\((?:<([^>]+)>|([^) ?#]+))|\]: (\S+)", new):
                    with self.subTest(rel, link=new):
                        self.assertTrue((path.parent / unquote("".join(target))).exists())

    def test_a_link_the_run_does_not_break_stays_byte_for_byte(self):
        self.add_linked_family()
        text = "[k](nowhere/../wiki/a%20b.md) [k](./wiki//a%20b.md) [k](.agents/skills/../references/note.md)\n"
        self.write("README.md", text)
        self.commit()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        self.assertEqual(text, (self.repo / "README.md").read_text())

    def group_and_read(self, *files):
        self.commit()
        code, payload = self.run_cli("--write", "--router", "bi")
        self.assertEqual((0, []), (code, payload.get("unstaged", [])))
        for rel in files:
            text = (self.repo / rel).read_text()
            for target in re.findall(r"\]\(([^)#]+)", text):
                with self.subTest(rel, target=target):
                    self.assertTrue(((self.repo / rel).parent / target).exists())
            yield text.splitlines()[-1]

    def test_grouping_from_the_claude_skills_layer_keeps_the_links(self):
        for flow in ("alfa", "beta", "gama"):
            self.write(f".claude/skills/bi-{flow}/SKILL.md",
                       f"---\nname: bi-{flow}\ndescription: D.\n---\n"
                       "[r](refs/a.md) [b](../bi-beta/SKILL.md) [n](../../references/bundle/rules.md) "
                       "[g](../../../README.md) [o](../openspec-x/SKILL.md)\n")
            self.write(f".claude/skills/bi-{flow}/refs/a.md", "[s](../SKILL.md#x) [m](../../../../CLAUDE.md)\n")
        self.write(".claude/skills/openspec-x/SKILL.md", "---\nname: openspec-x\n---\n")
        self.write("README.md", "[a](.claude/skills/bi-alfa/SKILL.md) [d](.claude/skills/bi-alfa/) "
                                "[f](.claude/skills/bi-alfa/refs/) [c](.claude/commands) [m](CLAUDE.md)\n")
        home = ".agents/skills/bi/references"
        self.assertEqual([
            "[a](.agents/skills/bi/references/alfa.md) [d](.agents/skills/bi/references/alfa.md) "
            "[f](.agents/skills/bi/references/alfa/refs/) [c](.agents/skills) [m](AGENTS.md)",
            "[r](alfa/refs/a.md) [b](beta.md) [n](../../../references/bundle/rules.md) "
            "[g](../../../../README.md) [o](../../../../.claude/skills/openspec-x/SKILL.md)",
            "[s](../../alfa.md#x) [m](../../../../../../AGENTS.md)",
        ], list(self.group_and_read("README.md", f"{home}/alfa.md", f"{home}/alfa/refs/a.md")))

    def test_grouping_from_the_claude_commands_layer_keeps_the_links(self):
        for flow in ("alfa", "beta", "gama"):
            self.write(f".claude/commands/bi/{flow}.md",
                       "---\ndescription: D.\n---\n[b](beta.md) [n](../../references/bundle/rules.md) "
                       "[c](../bundle/tabela/criar.md)\n")
        self.write(".claude/references/bundle/rules.md", "[a](../../commands/bi/alfa.md)\n")
        self.write("README.md", "[a](.claude/commands/bi/alfa.md#s) [d](.claude/commands/bi/) "
                                "[t](.claude/commands/bundle/tabela)\n")
        self.assertEqual([
            "[a](.agents/skills/bi/references/alfa.md#s) [d](.agents/skills/bi/) [t](.agents/skills)",
            "[b](beta.md) [n](../../../references/bundle/rules.md) "
            "[c](../../bundle-tabela-criar/SKILL.md)",
            "[a](../../skills/bi/references/alfa.md)",
        ], list(self.group_and_read("README.md", ".agents/skills/bi/references/alfa.md",
                                    ".agents/references/bundle/rules.md")))

    def test_a_relinked_file_with_a_pending_edit_stays_out_of_the_index(self):
        self.add_linked_family()
        link = "[k](.agents/skills/bi-alfa/SKILL.md)\n"
        for rel in ("README.md", "wiki/clean.md", "AGENTS.md"):
            self.write(rel, link if rel != "wiki/clean.md" else "[k](../.agents/skills/bi-alfa/SKILL.md)\n")
        self.git("rm", "-q", "-f", "CLAUDE.md")
        self.write(".agents/skills/bi-alfa/references/a.md", "[k](../SKILL.md)\n")
        self.commit()
        pending = ["AGENTS.md", "README.md", ".agents/skills/bi-alfa/references/a.md"]
        for rel in pending:
            self.write(rel, (self.repo / rel).read_text() + "mine\n")
        code, payload = self.run_cli("--write", "--router", "bi")
        moved = ".agents/skills/bi/references/alfa/references/a.md"
        self.assertEqual(0, code)
        for rel in ("AGENTS.md", "README.md"):
            self.assertEqual("[k](.agents/skills/bi/references/alfa.md)\nmine\n",
                             (self.repo / rel).read_text())
            self.assertEqual(link, self.git("show", f":{rel}"))
        self.assertEqual("[k](../../alfa.md)\nmine\n", (self.repo / moved).read_text())
        self.assertNotIn("mine", self.git("diff", "--cached"))
        self.assertIn("wiki/clean.md", self.git("diff", "--cached", "--name-only"))
        self.assertEqual(sorted(["AGENTS.md", "README.md", moved]), payload["unstaged"])

    def test_a_moved_file_that_took_a_pending_edit_into_the_index_is_named(self):
        for where, options in ((".agents/skills/bi-{}/SKILL.md", ["--json"]),
                               (".claude/commands/bi/{}.md", [])):
            with self.subTest(where):
                self.setUp()
                for flow in ("alfa", "beta", "gama"):
                    self.write(where.format(flow), f"---\ndescription: {flow}.\n---\nBody.\n")
                self.commit()
                path = where.format("alfa")
                self.write(path, (self.repo / path).read_text() + "mine\n")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = components_main(["migrate", "--target", str(self.repo), "--write",
                                            "--router", "bi", *options])
                moved = ".agents/skills/bi/references/alfa.md"
                self.assertEqual(0, code)
                self.assertIn("mine", self.git("show", f":{moved}"))
                if options:
                    payload = json.loads(out.getvalue())
                    self.assertEqual(([moved], []), (payload.get("stagedWithEdits"), payload["unstaged"]))
                else:
                    self.assertIn(f"staged with your pending edit: {moved}", out.getvalue())
                    self.assertNotIn("beta.md — the move", out.getvalue())

    CITED = "See .claude/commands/bundle/tabela/criar.md.\n"
    MOVED = "See .agents/skills/bundle-tabela-criar/SKILL.md.\n"
    SKILL = ".agents/skills/bundle-tabela-criar/SKILL.md"

    def test_without_a_router_a_pending_edit_stays_out_of_the_index_and_is_named(self):
        command = ".claude/commands/bundle/tabela/criar.md"
        for staged in ("", "prepared\n"):
            for options in (["--json"], []):
                with self.subTest(staged=staged, options=options):
                    self.setUp()
                    self.write("CLAUDE.md", self.CITED)
                    self.write("data.txt", "data\n")
                    self.commit()
                    for rel in ("CLAUDE.md", command, "data.txt"):
                        self.write(rel, (self.repo / rel).read_text() + staged)
                    self.git("add", "-A")
                    for rel in ("CLAUDE.md", command, "data.txt"):
                        self.write(rel, (self.repo / rel).read_text() + self.CITED + "SECRET\n")
                    out = io.StringIO()
                    with contextlib.redirect_stdout(out):
                        code = components_main(["migrate", "--target", str(self.repo), "--write", *options])
                    self.assertEqual(0, code)
                    self.assertNotIn("SECRET", self.git("diff", "--cached"))
                    self.assertEqual(self.CITED + staged, self.git("show", ":AGENTS.md"))
                    self.assertEqual(self.MOVED + staged + self.MOVED + "SECRET\n",
                                     (self.repo / "AGENTS.md").read_text())
                    self.assertEqual(COMMAND + staged, self.git("show", f":{self.SKILL}"))
                    skill = (self.repo / self.SKILL).read_text()
                    self.assertTrue(skill.startswith("---\nname: bundle-tabela-criar\n"))
                    self.assertTrue(skill.endswith(staged + self.MOVED + "SECRET\n"))
                    self.assertEqual("data\n" + staged, self.git("show", ":data.txt"))
                    if options:
                        self.assertEqual([self.SKILL, "AGENTS.md"], json.loads(out.getvalue())["unstaged"])
                    else:
                        for rel in (self.SKILL, "AGENTS.md"):
                            self.assertIn(f"not staged: {rel} — it has an edit of yours", out.getvalue())

    def test_in_a_subfolder_the_index_keeps_what_it_held_and_the_disk_its_line_endings(self):
        top, self.repo = self.repo, self.repo / "sub"
        self.write("CLAUDE.md", "x\n")
        (self.repo / "CLAUDE.md").write_bytes(self.CITED.replace("\n", "\r\n").encode())
        self.write(".claude/commands/bundle/tabela/criar.md", COMMAND)
        self.commit()
        with (self.repo / "CLAUDE.md").open("ab") as file:
            file.write(b"mine\r\n")
        self.assertEqual((0, ["AGENTS.md"]), (lambda r: (r[0], r[1]["unstaged"]))(self.run_cli("--write")))
        held = subprocess.run(["git", "-C", str(top), "show", ":sub/AGENTS.md"], check=True,
                              capture_output=True).stdout
        self.assertEqual(self.CITED.replace("\n", "\r\n").encode(), held)
        self.assertEqual(self.MOVED.replace("\n", "\r\n").encode() + b"mine\r\n", (self.repo / "AGENTS.md").read_bytes())
        self.assertEqual("", self.git("ls-files", "AGENTS.md", "--others"))

    def test_untracked_and_ignored_files_stay_where_they_are_and_out_of_the_index(self):
        self.write(".gitignore", "*.local.md\n")
        self.commit()
        kept = {".claude/commands/bundle/draft.md": "draft\n", "CLAUDE.local.md": "SECRET\n",
                ".claude/commands/bundle/me.local.md": "SECRET\n"}
        for rel, text in kept.items():
            self.write(rel, text)
        self.assertEqual((0, []), (lambda r: (r[0], r[1]["unstaged"]))(self.run_cli("--write")))
        for rel, text in kept.items():
            self.assertEqual(text, (self.repo / rel).read_text())
            self.assertNotIn(rel, self.git("ls-files"))

    def test_an_edit_hidden_from_git_never_stops_the_run_nor_enters_the_index(self):
        for flag in ("--skip-worktree", "--assume-unchanged"):
            for router in ([], ["--router", "bi"]):
                with self.subTest(flag, router=router):
                    self.setUp()
                    self.write("CLAUDE.md", self.CITED)
                    self.add_family()
                    self.write("CLAUDE.md", self.CITED + "SECRET\n")
                    self.git("update-index", flag, "CLAUDE.md")
                    code, payload = self.run_cli("--write", *router)
                    self.assertEqual((0, ["AGENTS.md"]), (code, payload["unstaged"]))
                    self.assertEqual(self.CITED, self.git("show", ":AGENTS.md"))
                    self.assertEqual(self.MOVED + "SECRET\n", (self.repo / "AGENTS.md").read_text())

    def test_a_file_only_announced_to_git_is_moved_without_staging_its_content(self):
        self.write(".claude/commands/new.md", "SECRET\n")
        self.git("add", "-N", ".claude/commands/new.md")
        code, payload = self.run_cli("--write")
        self.assertEqual((0, [".agents/skills/new/SKILL.md"]), (code, payload["unstaged"]))
        self.assertEqual("", self.git("show", ":.agents/skills/new/SKILL.md"))
        self.assertIn("SECRET", (self.repo / ".agents/skills/new/SKILL.md").read_text())

    LATIN = "Instru\u00e7\u00e3o: .claude/references/bundle/rules.md [k](../skills/bi-alfa/SKILL.md)\n".encode("latin-1")

    def test_a_file_that_is_not_utf_8_keeps_its_bytes_and_is_named_while_the_rest_is_written(self):
        self.add_linked_family()
        self.write("README.md", "[k](.agents/skills/bi-alfa/SKILL.md)\n")
        self.write(".agents/references/zz.md", "x")
        latin = (".agents/references/latin.md", "wiki/latin.md", "CLAUDE.md", ".claude/commands/velho.md")
        for rel in latin:
            self.write(rel, "x")
            (self.repo / rel).write_bytes(self.LATIN)
        (self.repo / "wiki/unlinked.md").write_bytes("a\u00e7\u00e3o\n".encode("latin-1"))
        (self.repo / "wiki/latin.md").write_bytes(b"\xe7 [k](../.agents/skills/bi-alfa/SKILL.md)\n")
        (self.repo / ".agents/references/broken.md").symlink_to("nowhere.md")
        self.commit()
        bytes_of = {rel: (self.repo / rel).read_bytes() for rel in latin}
        places = {"CLAUDE.md": "AGENTS.md", ".claude/commands/velho.md": ".agents/skills/velho/SKILL.md"}
        refused = self.refuses("--router", "bi")
        self.assertEqual([".agents/references/latin.md", "wiki/latin.md"],
                         sorted({c["path"] for c in refused["conflicts"]}))
        for rel in (".agents/references/latin.md", "wiki/latin.md"):
            (self.repo / rel).write_bytes("a\u00e7\u00e3o .claude/references/x\n".encode("latin-1"))
        self.commit()
        bytes_of = {rel: (self.repo / rel).read_bytes() for rel in latin}
        code, payload = self.run_cli("--write", "--router", "bi")
        self.assertEqual((1, "ct-migrate-unwritten", ["bi"]), (code, payload["code"], payload["applied"]))
        self.assertEqual(sorted([places.get(rel, rel) for rel in latin if rel != "wiki/latin.md"]
                                + [".agents/references/broken.md"]),
                         [item["path"] for item in payload["unwritten"]])
        for rel in latin:
            self.assertEqual(bytes_of[rel], (self.repo / places.get(rel, rel)).read_bytes())
        self.assertEqual("[k](.agents/skills/bi/references/alfa.md)\n", (self.repo / "README.md").read_text())

    def test_without_a_router_a_file_that_is_not_utf_8_stops_nothing(self):
        (self.repo / "CLAUDE.md").write_bytes(self.LATIN)
        (self.repo / ".claude/references/bundle/rules.md").unlink()
        (self.repo / ".claude/references/bundle/rules.md").symlink_to("nowhere.md")
        self.commit()
        self.assertEqual(1, self.run_cli()[0])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = components_main(["migrate", "--target", str(self.repo), "--write"])
        self.assertEqual(1, code)
        self.assertIn("not written: AGENTS.md — not UTF-8, left as it was", out.getvalue())
        self.assertIn("not written: .agents/references/bundle/rules.md", out.getvalue())
        self.assertEqual(self.LATIN, (self.repo / "AGENTS.md").read_bytes())
        self.assertTrue((self.repo / self.SKILL).is_file())

    def refuses(self, *argv):
        """`--write` exits 2 and leaves the index and every file as they were."""
        def state():
            return self.git("ls-files", "-s"), self.git("diff"), {
                path: path.read_bytes() for path in self.repo.rglob("*")
                if path.is_file() and ".git" not in path.parts}

        before = state()
        code, payload = self.run_cli("--write", *argv)
        self.assertEqual(2, code)
        self.assertEqual(before, state())
        return payload

    def test_a_member_that_is_not_utf_8_is_a_conflict_before_anything_moves(self):
        self.add_family()
        path = self.repo / ".claude/commands/bi/alfa.md"
        path.write_bytes(path.read_bytes() + b"\xe7\n")
        self.commit()
        (conflict,) = self.refuses("--router", "bi")["conflicts"]
        self.assertEqual(".claude/commands/bi/alfa.md", conflict["path"])
        self.assertIn("not UTF-8", conflict["why"])

    def test_a_destination_git_does_not_track_is_refused_before_anything_moves(self):
        self.write(".gitignore", "*.env.md\nignored/\n")
        self.add_family()
        for rel, router in ((self.SKILL, []), (".agents/references/bundle/rules.md", []),
                            (".agents/skills/bi/SKILL.md", ["--router", "bi"]),
                            (".agents/skills/bi/references/beta.md", ["--router", "bi"])):
            with self.subTest(rel):
                self.write(rel, "mine\n")
                self.assertIn(rel, json.dumps(self.refuses(*router)))
                (self.repo / rel).unlink()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])

    def test_an_edit_in_a_file_the_run_would_delete_stops_it_before_anything_moves(self):
        self.write("AGENTS.md", "# Instructions\nmine\n")
        self.commit()
        self.write("CLAUDE.md", "# Instructions\nmine\n")
        payload = self.refuses()
        self.assertEqual("ct-migrate-git", payload["code"])
        self.assertIn("CLAUDE.md", " ".join(payload["refused"]))

    def finish(self):
        """Commit what is staged and return a clean clone of it."""
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "migrated")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = [arg for name in ("clean", "smudge", "required")
                  for arg in ("-c", f"filter.b.{name}={self.git('config', '--default', '', f'filter.b.{name}').strip()}")
                  ] if "filter.b" in self.git("config", "--list") else []
        done = subprocess.run(["git", *config, "clone", "-q", str(self.repo), f"{tmp.name}/clone"],
                              cwd=tmp.name, capture_output=True, text=True)
        self.assertEqual(0, done.returncode, done.stderr)
        return pathlib.Path(tmp.name) / "clone"

    def age_the_index(self):
        """Make every tracked entry stat-clean and not racily clean, as it is whenever a second
        passes between a file's write and the `git add` that records it."""
        old = time.time() - 3600
        for rel in self.git("ls-files").splitlines():
            os.utime(self.repo / rel, (old, old))
        self.git("update-index", "--refresh")
        index = self.repo / ".git" / "index"
        os.utime(index, (old + 60, old + 60))

    def test_a_filtered_file_with_a_pending_edit_still_checks_out_in_a_clone(self):
        self.git("config", "filter.b.clean", "base64 -w0")
        self.git("config", "filter.b.smudge", "base64 -d")
        self.git("config", "filter.b.required", "true")
        self.age_the_index()
        self.write(".gitattributes", "*.md filter=b\n")
        self.write("CLAUDE.md", self.CITED)
        # The legacy files went in raw; `git add` skips an entry whose stat is clean and not racy,
        # so a filter set afterwards only reaches them through a renormalize.
        self.git("add", "--renormalize", "-A")
        self.commit()
        self.write(".claude/commands/bundle/tabela/criar.md", COMMAND + "SECRET\n")
        self.assertEqual((0, [self.SKILL]), (lambda r: (r[0], r[1]["unstaged"]))(self.run_cli("--write")))
        clone = self.finish()
        self.assertEqual(self.MOVED, (clone / "AGENTS.md").read_text())
        self.assertEqual(COMMAND, (clone / self.SKILL).read_text())

    def test_a_link_is_never_rewritten_as_text(self):
        self.write("shared/a.md", self.CITED)
        self.write("shared/b.md", self.CITED)
        link = self.repo / ".claude/commands/bundle/k.md"
        link.symlink_to("../../../shared/a.md")
        self.commit()
        link.unlink()
        link.symlink_to("../../../shared/b.md")
        code, payload = self.run_cli("--write")
        moved = ".agents/skills/bundle-k/SKILL.md"
        self.assertEqual((0, [moved]), (code, payload["unstaged"]))
        self.assertEqual("../../../shared/a.md", self.git("show", f":{moved}"))
        self.assertEqual("../../../shared/b.md", os.readlink(self.repo / moved))
        self.assertIn(self.MOVED, (self.repo / "shared/b.md").read_text())
        self.assertEqual(self.CITED, (self.finish() / moved).read_text())

    def test_an_edit_of_the_same_size_in_the_instant_of_the_commit_is_seen(self):
        self.git("config", "core.trustctime", "false")
        path, instant = self.repo / "CLAUDE.md", (1_700_000_000, 1_700_000_000)
        self.write("CLAUDE.md", "# one\n")
        os.utime(path, instant)
        self.commit()
        os.utime(self.repo / ".git/index", instant)
        self.write("CLAUDE.md", "# two\n")
        os.utime(path, instant)
        self.assertEqual(["AGENTS.md"], self.run_cli("--write")[1]["unstaged"])
        self.assertEqual("# one\n", self.git("show", ":AGENTS.md"))

    def test_a_name_with_a_pattern_character_stages_only_itself(self):
        for name in ("a?", "ab"):
            self.write(f".claude/references/{name}.md", self.CITED)
        self.commit()
        self.write(".claude/references/ab.md", self.CITED + "SECRET\n")
        self.assertEqual([".agents/references/ab.md"], self.run_cli("--write")[1]["unstaged"])
        self.assertEqual(self.MOVED, self.git("show", ":.agents/references/a?.md"))
        self.assertNotIn("SECRET", self.git("diff", "--cached"))

    def test_harness_files_that_are_links_keep_the_content(self):
        for claude, agents in (("shared.md", "shared.md"), ("shared.md", "CLAUDE.md"),
                               ("AGENTS.md", "shared.md"), (None, "CLAUDE.md")):
            with self.subTest(claude=claude, agents=agents):
                self.setUp()
                self.write("shared.md", "# Mine\n")
                if claude:
                    (self.repo / "CLAUDE.md").unlink()
                    (self.repo / "CLAUDE.md").symlink_to(claude)
                (self.repo / "AGENTS.md").symlink_to(agents)
                self.commit()
                self.assertEqual(0, self.run_cli("--write")[0])
                clone = self.finish()
                self.assertEqual("# Mine\n" if claude else "# Instructions\n", (clone / "AGENTS.md").read_text())
                self.assertFalse(os.path.lexists(clone / "CLAUDE.md"))

    def test_an_untracked_agents_md_that_links_to_claude_md_is_a_conflict(self):
        (self.repo / "AGENTS.md").symlink_to("CLAUDE.md")
        self.assertEqual(["AGENTS.md"], [c["path"] for c in self.refuses()["conflicts"]])

    def test_an_agents_md_deleted_only_on_disk_gives_way_to_claude_md(self):
        for link in (False, True):
            with self.subTest(link=link):
                self.setUp()
                self.write("AGENTS.md", "# Old\n")
                if link:
                    (self.repo / "AGENTS.md").unlink()
                    (self.repo / "AGENTS.md").symlink_to("CLAUDE.md")
                self.commit()
                (self.repo / "AGENTS.md").unlink()
                self.assertEqual((0, []), (lambda r: (r[0], r[1]["unstaged"]))(self.run_cli("--write")))
                clone = self.finish()
                self.assertEqual("# Instructions\n", (clone / "AGENTS.md").read_text())
                self.assertFalse((clone / "AGENTS.md").is_symlink())

    def paste(self, *argv, only):
        """Run the migration in text, paste each suggested line in a shell, and return the output:
        the lines stage `only` and nothing else."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, components_main(["migrate", "--target", str(self.repo), "--write", *argv]))
        lines = [line for line in out.getvalue().splitlines() if "not staged: " in line]
        before = self.git("ls-files", "-s").splitlines()
        for line in lines:
            subprocess.run(line[line.index(": git ") + 2:], shell=True, check=True, cwd="/", capture_output=True)
        after = self.git("ls-files", "-s").splitlines()
        self.assertEqual(only, sorted(line.split("\t")[1] for line in set(after) - set(before)))
        return out.getvalue()

    MARKS = (("--assume-unchanged",), ("--skip-worktree",), ("--assume-unchanged", "--skip-worktree"))

    @unittest.skipIf(os.name == "nt", "pastes into a POSIX shell")
    def test_the_line_for_a_marked_file_leaves_a_clone_complete(self):
        for flags in self.MARKS:
            for edit in ("", "mine\n"):
                for router in ([], ["--router", "bi"]):
                    with self.subTest(flags, edit=edit, router=router):
                        self.setUp()
                        self.write("CLAUDE.md", self.CITED)
                        self.add_family()
                        for flag in flags:
                            self.git("update-index", flag, "CLAUDE.md")
                        self.write("CLAUDE.md", self.CITED + edit)
                        out = self.paste(*router, only=["AGENTS.md"])
                        self.assertEqual(bool(edit), "an edit of yours" in out)
                        self.assertEqual(self.MOVED + edit, (self.finish() / "AGENTS.md").read_text())

    @unittest.skipIf(os.name == "nt", "pastes into a POSIX shell")
    def test_the_line_stages_one_file_under_an_ignored_folder_and_with_a_pattern_in_its_name(self):
        self.write(".gitignore", ".agents/\n")
        for name in ("a?", "ab", "it's $x"):
            self.write(f".claude/references/{name}.md", self.CITED)
        self.commit()
        for name in ("a?", "it's $x"):
            self.write(f".claude/references/{name}.md", self.CITED + "mine\n")
        self.write(".agents/references/ignored.md", "SECRET\n")
        self.write(".agents/references/ac.md", "SECRET\n")
        self.paste(only=[".agents/references/a?.md", ".agents/references/it's $x.md"])
        self.assertEqual(self.MOVED + "mine\n", (self.finish() / ".agents/references/a?.md").read_text())

    def test_a_mark_survives_the_run_and_a_failure_in_the_middle_of_it(self):
        def marked():
            return [line for line in self.git("ls-files", "-v").splitlines() if line[0] != "H"]

        for fails in (False, True):
            with self.subTest(fails=fails):
                self.setUp()
                for rel in ("other.md", "third.md"):
                    self.write(rel, "x\n")
                self.write("CLAUDE.md", self.CITED)
                self.commit()
                for flag, rel in (("--skip-worktree", "other.md"), ("--assume-unchanged", "third.md"),
                                  ("--skip-worktree", "CLAUDE.md")):
                    self.git("update-index", flag, rel)
                if fails:
                    stop = subprocess.CalledProcessError(128, ["git", "add"], stderr="stop")
                    with mock.patch.object(migrate.Writes, "save", side_effect=stop):
                        self.assertEqual(2, self.run_cli("--write")[0])
                else:
                    self.assertEqual((0, ["AGENTS.md"]), (lambda r: (r[0], r[1]["unstaged"]))(self.run_cli("--write")))
                self.assertEqual(["S AGENTS.md", "S other.md", "h third.md"], marked())

    def test_a_destination_deleted_on_disk_gets_the_source_rewritten(self):
        for router, names in (([], "/bi-alfa"), (["--router", "bi"], "/bi alfa")):
            for link in (False, True):
                with self.subTest(router=router, link=link):
                    self.setUp()
                    self.write("CLAUDE.md", self.CITED + "Run /bi:alfa.\n")
                    if link:
                        (self.repo / "AGENTS.md").symlink_to("CLAUDE.md")
                    else:
                        self.write("AGENTS.md", "# Old\n")
                    self.add_family()
                    (self.repo / "AGENTS.md").unlink()
                    code, payload = self.run_cli("--write", *router)
                    self.assertEqual((0, None, []), (code, payload.get("unwritten"), payload["unstaged"]))
                    self.assertEqual(f"{self.MOVED}Run {names}.\n", (self.finish() / "AGENTS.md").read_text())

    def test_a_tracked_destination_of_any_other_move_missing_on_disk_is_refused(self):
        for rel, router in ((".agents/skills/bi/references/alfa.md", ["--router", "bi"]),
                            (self.SKILL, []), (".agents/references/bundle/rules.md", [])):
            with self.subTest(rel):
                self.setUp()
                self.add_family()
                self.write(rel, "old\n")
                self.commit()
                (self.repo / rel).unlink()
                self.assertIn(rel, json.dumps(self.refuses(*router)))

    def test_a_marked_pointer_without_an_edit_is_removed(self):
        for flags in self.MARKS:
            with self.subTest(flags):
                self.setUp()
                self.write("CLAUDE.md", "@AGENTS.md\n")
                self.write("AGENTS.md", "# Mine\n")
                self.commit()
                for flag in flags:
                    self.git("update-index", flag, "CLAUDE.md")
                self.assertEqual((0, []), (lambda r: (r[0], r[1]["unstaged"]))(self.run_cli("--write")))
                self.assertFalse(os.path.lexists(self.finish() / "CLAUDE.md"))

    def test_a_file_git_does_not_track_behind_a_link_is_left_as_it_was(self):
        self.write(".gitignore", "*.local.md\n")
        for name in ("me.local", "draft"):
            (self.repo / f".claude/references/to-{name[:2]}.md").symlink_to(f"../../{name}.md")
        self.commit()
        for name in ("me.local", "draft"):
            self.write(f"{name}.md", self.CITED)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(0, components_main(["migrate", "--target", str(self.repo), "--write"]))
        for name in ("me.local", "draft"):
            self.assertEqual(self.CITED, (self.repo / f"{name}.md").read_text())
            self.assertRegex(out.getvalue(), f"left as it was: {name}.md — .*the paths it cites are out of date")
        self.assertNotIn("git --literal", out.getvalue())

    def test_a_leftover_folder_of_a_flow_stops_no_router(self):
        for ignored in (False, True):
            with self.subTest(ignored=ignored):
                self.setUp()
                self.write(".gitignore", "*.log\n")
                self.add_family()
                folder = self.repo / ".agents/skills/bi/references/alfa"
                folder.mkdir(parents=True)
                if ignored:
                    (folder / "x.log").write_text("mine\n")
                self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
                self.assertTrue((self.finish() / ".agents/skills/bi/references/alfa.md").is_file())
                self.assertEqual(ignored, (folder / "x.log").is_file())

    def test_a_folder_where_a_file_has_to_be_is_refused_before_anything_moves(self):
        (self.repo / ".agents/references/bundle/rules.md").mkdir(parents=True)
        self.assertIn("rules.md: the destination already exists", " ".join(self.refuses()["refused"]))

    def test_an_ignored_agents_folder_stops_no_run(self):
        self.write(".gitignore", ".agents/\n")
        self.add_family()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        self.assertIn("name: bi\n", (self.finish() / ".agents/skills/bi/SKILL.md").read_text())

    def test_an_agents_folder_that_is_a_link_is_refused_before_anything_moves(self):
        self.write("shared/keep.md", "x\n")
        (self.repo / ".agents").symlink_to("shared")
        self.commit()
        payload = self.refuses()
        self.assertEqual("ct-migrate-git", payload["code"])
        self.assertIn(".agents: a link", " ".join(payload["refused"]))

    def add_shortcuts(self):
        """The commands of an old router: each one only loads its flow."""
        for flow in ("alfa", "beta", "gama"):
            self.write(f".claude/commands/bi/{flow}.md", f"---\ndescription: Run {flow} now.\n---\n"
                       f"Read .claude/references/bi-flows/{flow}.md and follow it.\n")

    def test_an_existing_router_of_the_legacy_layout_drops_its_shortcuts(self):
        self.add_shortcuts()
        rows = "".join(f"| `{flow}` | x | y |\n" for flow in ("alfa", "beta", "gama"))
        self.write(".claude/commands/bi.md", f"---\ndescription: Router.\n---\n{rows}")
        for flow in ("alfa", "beta", "gama"):
            self.write(f".claude/references/bi-flows/{flow}.md", f"flow {flow}\n")
        self.commit()
        self.assertEqual((0, ["bi"]), (lambda r: (r[0], r[1].get("applied")))(
            self.run_cli("--write", "--router", "bi")))
        self.assertFalse((self.repo / ".agents/skills/bi-alfa").exists())
        self.assertEqual("flow beta\n", (self.repo / ".agents/skills/bi/references/beta.md").read_text())

    @unittest.skipIf(os.name == "nt", "pastes into a POSIX shell")
    def test_no_line_cites_a_marked_shortcut_the_run_deleted(self):
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag):
                self.setUp()
                self.add_shortcuts()
                rows = "".join(f"| `{flow}` | x | y |\n" for flow in ("alfa", "beta", "gama"))
                self.write(".claude/commands/bi.md", f"---\ndescription: Router.\n---\n{rows}")
                for flow in ("alfa", "beta", "gama"):
                    self.write(f".claude/references/bi-flows/{flow}.md", f"flow {flow}\n")
                self.commit()
                self.git("update-index", flag, ".claude/commands/bi/alfa.md")
                self.assertNotIn("not staged: ", self.paste("--router", "bi", only=[]))
                self.assertFalse((self.finish() / ".agents/skills/bi-alfa").exists())

    def newer_git(self):
        """A `git` first in PATH that, as 2.56 does, refuses `mv` (`-n` or not) into a missing folder."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = pathlib.Path(tmp.name) / "git"
        fake.write_text(f"""#!{sys.executable} -IS
import os, sys
argv, base = sys.argv[1:], "."
at = 0
while at < len(argv) and argv[at].startswith("-"):
    if argv[at] in ("-C", "-c"):
        at += 1
        base = argv[at] if argv[at - 1] == "-C" else base
    at += 1
if argv[at:at + 1] == ["mv"] and not os.path.isdir(os.path.dirname(os.path.join(base, argv[-1]))):
    sys.exit(f"fatal: destination directory does not exist, source={{argv[-2]}}, destination={{argv[-1]}}")
os.execv({shutil.which("git")!r}, ["git", *argv])
""")
        fake.chmod(0o755)
        return mock.patch.dict(os.environ, {"PATH": f"{tmp.name}{os.pathsep}{os.environ['PATH']}"})

    @unittest.skipIf(os.name == "nt", "the stand-in is a POSIX script")
    def test_a_git_that_refuses_a_missing_destination_folder_stops_no_run(self):
        for legacy in (False, True):
            for router in ([], ["--router", "bi"]):
                with self.subTest(legacy=legacy, router=router):
                    self.setUp()
                    (self.add_shortcuts if legacy else self.add_family)()
                    if legacy:
                        rows = "".join(f"| `{flow}` | x | y |\n" for flow in ("alfa", "beta", "gama"))
                        self.write(".claude/commands/bi.md", f"---\ndescription: Router.\n---\n{rows}")
                        for flow in ("alfa", "beta", "gama"):
                            self.write(f".claude/references/bi-flows/{flow}.md", f"flow {flow}\n")
                        self.commit()
                    with self.newer_git():
                        with self.assertRaises(subprocess.CalledProcessError):
                            self.git("mv", "-n", "CLAUDE.md", "missing/CLAUDE.md")
                        self.assertEqual(0, self.run_cli("--write", *router)[0])
                    clone = self.finish()
                    self.assertTrue((clone / self.SKILL).is_file())
                    self.assertEqual(bool(router), (clone / ".agents/skills/bi/references/beta.md").is_file())

    def test_a_source_in_conflict_or_missing_is_refused_before_anything_moves(self):
        for rel in ("CLAUDE.md", ".claude/references/bundle/rules.md"):
            with self.subTest(rel):
                self.setUp()
                self.git("branch", "other")
                self.write(rel, "ours\n")
                self.commit()
                self.git("checkout", "-q", "other")
                self.write(rel, "theirs\n")
                self.commit()
                with self.assertRaises(subprocess.CalledProcessError):
                    self.git("-c", "user.email=t@t", "-c", "user.name=t", "merge", "-q", "-")
                payload = self.refuses()
                if rel == "CLAUDE.md":
                    self.assertEqual([f"{rel}: it has a merge conflict"], payload["refused"])
                self.assertFalse((self.repo / ".agents").exists())
        self.git("add", "-A")
        (self.repo / rel).unlink()
        self.assertEqual([f"{rel}: it is tracked, but it is not on disk"], self.refuses()["refused"])
        self.assertFalse((self.repo / ".agents").exists())

    def lock(self, *rels):
        for rel in rels:
            (self.repo / rel).chmod(0o444)
        if os.access(self.repo / rels[0], os.W_OK):
            self.skipTest("this user writes to a read-only file")

    def test_a_file_that_cannot_be_written_stops_no_other_and_is_named(self):
        self.add_linked_family()
        self.git("rm", "-q", "-f", "CLAUDE.md")
        self.write("AGENTS.md", "Run /bi-alfa, see [k](.agents/skills/bi-alfa/SKILL.md#s).\n")
        self.write("README.md", "[k](.agents/skills/bi-alfa/SKILL.md#s) and [b](.agents/skills/bi-beta)\n")
        self.write("wiki/guide.md", "[k](../.agents/skills/bi-alfa/SKILL.md)\n")
        self.write(".agents/skills/bi-gama/SKILL.md",
                   "---\nname: bi-gama\ndescription: D.\n---\n[k](../bi-alfa/SKILL.md)\n")
        self.commit()
        before = (self.repo / "README.md").read_text()
        self.lock("README.md", "AGENTS.md", ".agents/skills/bi-gama/SKILL.md")
        code, payload = self.run_cli("--write", "--router", "bi")
        self.assertEqual((1, False, "ct-migrate-unwritten", ["bi"]),
                         (code, payload["ok"], payload["code"], payload["applied"]))
        self.assertEqual("[k](../.agents/skills/bi/references/alfa.md)\n",
                         (self.repo / "wiki/guide.md").read_text())
        self.assertEqual(before, (self.repo / "README.md").read_text())
        alfa = ".agents/skills/bi/references/alfa.md#s"
        self.assertEqual({
            "README.md": [{"from": ".agents/skills/bi-alfa/SKILL.md#s", "to": alfa},
                          {"from": ".agents/skills/bi-beta", "to": ".agents/skills/bi/references/beta.md"}],
            "AGENTS.md": [{"from": "/bi-alfa,", "to": "/bi alfa,"},
                          {"from": ".agents/skills/bi-alfa/SKILL.md#s", "to": alfa}],
            ".agents/skills/bi/references/gama.md": [{"from": "name: bi-gama", "to": ""},
                                                     {"from": "../bi-alfa/SKILL.md", "to": "alfa.md"}],
        }, {item["path"]: item["changes"] for item in payload["unwritten"]})
        self.assertTrue(all(item["error"] for item in payload["unwritten"]))

    def test_the_text_output_names_the_file_not_written_and_its_link(self):
        self.add_linked_family()
        self.write("README.md", "[k](.agents/skills/bi-alfa/SKILL.md)\n")
        self.commit()
        self.lock("README.md")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = components_main(["migrate", "--target", str(self.repo), "--write", "--router", "bi"])
        self.assertEqual(1, code)
        self.assertIn("not written: README.md", out.getvalue())
        self.assertIn(".agents/skills/bi-alfa/SKILL.md -> .agents/skills/bi/references/alfa.md", out.getvalue())

    def test_the_text_output_names_the_file_left_out_of_the_index(self):
        self.add_linked_family()
        self.write("README.md", "[k](.agents/skills/bi-alfa/SKILL.md)\n")
        self.commit()
        self.write("README.md", "[k](.agents/skills/bi-alfa/SKILL.md)\nmine\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            components_main(["migrate", "--target", str(self.repo), "--write", "--router", "bi"])
        self.assertIn("not staged: README.md", out.getvalue())

    def test_a_second_run_after_grouping_changes_nothing(self):
        self.add_linked_family()
        self.write(".agents/skills/bi-alfa/references/a.md", "[k](../SKILL.md) [b](b.md)\n")
        self.commit()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        self.commit("grouped")
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual("ct-migrate-router-unknown",
                         self.run_cli("--write", "--router", "bi")[1]["code"])
        self.assertEqual("", self.git("status", "--porcelain"))

    def test_two_families_grouped_together_keep_the_links_between_them(self):
        self.add_linked_family()
        for flow in ("um", "dois", "tres"):
            self.write(f".agents/skills/ops-{flow}/SKILL.md",
                       f"---\nname: ops-{flow}\ndescription: Run {flow}.\n---\n"
                       "[k](../bi-alfa/SKILL.md)\n")
        self.write(".agents/skills/bi-alfa/references/a.md", "[k](../../ops-um/SKILL.md)\n")
        self.commit()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi", "--router", "ops")[0])
        skills = self.repo / ".agents/skills"
        self.assertIn("[k](../../bi/references/alfa.md)",
                      (skills / "ops/references/um.md").read_text())
        self.assertEqual("[k](../../../../ops/references/um.md)\n",
                         (skills / "bi/references/alfa/references/a.md").read_text())

    def test_without_a_router_only_a_link_the_move_breaks_is_rewritten(self):
        self.add_linked_family()
        self.write(".agents/skills/bi-alfa/references/a.md", "[k](../SKILL.md)\n")
        self.write(".claude/skills/solo/SKILL.md", "---\nname: solo\n---\n[k](../../agents/runner.md)\n")
        self.write("README.md", "[k](.agents/skills/bi-alfa/SKILL.md)\n")
        self.commit()
        self.assertEqual(0, self.run_cli("--write")[0])
        self.assertEqual("[k](../SKILL.md)\n",
                         (self.repo / ".agents/skills/bi-alfa/references/a.md").read_text())
        self.assertIn("[k](../../../.claude/agents/runner.md)",
                      (self.repo / ".agents/skills/solo/SKILL.md").read_text())
        self.assertEqual("[k](.agents/skills/bi-alfa/SKILL.md)\n", (self.repo / "README.md").read_text())

    def test_an_existing_router_relinks_its_flows_and_the_links_to_its_shortcuts(self):
        self.add_family("bi")
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        for flow in ("alfa", "beta", "gama"):
            self.write(f".agents/skills/bi-{flow}/SKILL.md",
                       f"---\nname: bi-{flow}\ndescription: S.\n---\n"
                       f"Read [{flow}](../../references/bi-flows/{flow}.md)\n")
            self.git("rm", "-q", "-f", f".agents/skills/bi/references/{flow}.md")
            self.write(f".agents/references/bi-flows/{flow}.md",
                       "[r](../../skills/bi/SKILL.md) [s](../../skills/bi-beta/SKILL.md)\n")
        self.write("README.md", "[k](.agents/references/bi-flows/alfa.md) [s](.agents/skills/bi-beta)\n")
        self.commit()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        self.assertEqual("[r](../SKILL.md) [s](beta.md)\n",
                         (self.repo / ".agents/skills/bi/references/alfa.md").read_text())
        self.assertEqual("[k](.agents/skills/bi/references/alfa.md) "
                         "[s](.agents/skills/bi/references/beta.md)\n",
                         (self.repo / "README.md").read_text())

    def test_relinking_keeps_the_line_endings_and_the_frontmatter(self):
        self.add_linked_family()
        raw = (b"---\r\nname: bi-alfa\r\ndescription: See [k](references/b.md)\r\n---\r\n"
               b"[k](references/b.md)\r\n")
        (self.repo / ".agents/skills/bi-alfa/SKILL.md").write_bytes(raw)
        self.commit()
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        self.assertEqual(b"---\r\ndescription: See [k](references/b.md)\r\n---\r\n"
                         b"[k](alfa/references/b.md)\r\n",
                         (self.repo / ".agents/skills/bi/references/alfa.md").read_bytes())

    def test_a_shortcut_without_a_reference_is_a_conflict(self):
        self.add_family("bi")
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        for flow in ("alfa", "beta", "gama"):
            self.write(f".agents/skills/bi-{flow}/SKILL.md", f"---\nname: bi-{flow}\ndescription: S.\n---\n")
        self.git("rm", "-q", "-f", ".agents/skills/bi/references/alfa.md")
        self.commit()
        code, payload = self.run_cli("--write", "--router", "bi")
        self.assertEqual(2, code)
        self.assertIn("shortcut without a reference in the router",
                      {c["why"] for c in payload["conflicts"]})

    def test_a_plan_the_write_refuses_with_nothing_to_move_is_not_conformant(self):
        for flow in ("alfa", "beta", "gama"):
            self.write(f".agents/skills/bi-{flow}/SKILL.md", f"---\nname: bi-{flow}\n---\nBody.\n")
        self.git("rm", "-q", "-r", "-f", "CLAUDE.md", ".claude")
        self.commit()
        self.write(".agents/skills/bi/references/alfa.md", "mine\n")
        code, plan = self.run_cli("--router", "bi")
        self.assertEqual((1, False, False, []),
                         (code, plan["ok"], plan["conformant"], plan["operations"]))
        self.assertEqual(plan["refused"], self.refuses("--router", "bi")["refused"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(1, components_main(["migrate", "--target", str(self.repo),
                                                 "--router", "bi"]))
        self.assertIn("--write is refused", out.getvalue())
        self.assertNotIn("nothing to align", out.getvalue())

    def test_a_link_label_that_is_more_than_a_pointer_is_refused(self):
        self.add_existing_router()
        path = ".agents/skills/bi-beta/SKILL.md"
        target = ".agents/skills/bi/references/beta.md"
        for label in ("NEVER PUSH to main", "beta, then push", "alfa.md", "Never/push/beta.md now"):
            with self.subTest(label):
                self.write(path, f"---\nname: bi-beta\n---\nRead [{label}]({target})\n")
                self.commit()
                ((found, why),) = self.refused_both_ways("--router", "bi")
                self.assertEqual(path, found)
                self.assertIn("instructions of its own", why)

    BETA = ".agents/skills/bi/references/beta.md"

    def write_beta(self, line):
        self.write(".agents/skills/bi-beta/SKILL.md", f"---\nname: bi-beta\n---\n{line}\n")
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "b", "--allow-empty")

    def refuses_beta(self, line):
        self.write_beta(line)
        ((found, why),) = self.refused_both_ways("--router", "bi")
        self.assertEqual(".agents/skills/bi-beta/SKILL.md", found)
        self.assertIn("instructions of its own", why)

    def test_a_link_label_that_only_names_the_flow_is_grouped(self):
        beside = "../bi/references/beta.md"
        for label, target in ((self.BETA, self.BETA), (beside, beside), ("beta.md", self.BETA),
                              ("beta", self.BETA), ("bi-beta", self.BETA), ("beta", beside)):
            with self.subTest(label=label, target=target):
                self.setUp()
                self.add_existing_router()
                self.write_beta(f"Read [{label}]({target})")
                code, payload = self.run_cli("--write", "--router", "bi")
                self.assertEqual((0, []), (code, payload["conflicts"]))

    def test_a_bare_path_that_resolves_to_the_reference_is_grouped(self):
        for line in (f"Read {self.BETA}", f"Read `{self.BETA}`.", f"Load ./{self.BETA} and follow it.",
                     "Follow ../bi/references/beta.md whole and follow it"):
            with self.subTest(line):
                self.setUp()
                self.add_existing_router()
                self.write_beta(line)
                code, payload = self.run_cli("--write", "--router", "bi")
                self.assertEqual((0, []), (code, payload["conflicts"]))

    def test_a_path_that_does_not_resolve_to_the_reference_is_refused(self):
        self.add_existing_router()
        for path in ("Do-not-push/bi/references/beta.md", "NEVER_PUSH_TO_MAIN/bi/references/beta.md",
                     "https://evil/bi/references/beta.md", "$ARGUMENTS/bi/references/beta.md",
                     "@secrets.env/bi/references/beta.md", ".agents/skills/bi/references/alfa.md",
                     f"../{self.BETA}", f"../{self.repo.name}/{self.BETA}", f"/{self.BETA}",
                     f"Do-not-push/../{self.BETA}", "references/beta.md",
                     ".agents/skills/bi/references/../references/beta.md"):
            for line in (f"Read {path}", f"Read {path} and follow it.", f"Read [beta]({path})"):
                with self.subTest(line):
                    self.refuses_beta(line)

    def test_a_link_label_in_any_other_spelling_is_refused(self):
        self.add_existing_router()
        for label in ("Do-not-push/bi/references/beta.md", "NEVER_PUSH_TO_MAIN/bi/references/beta.md",
                      "https://evil/bi/references/beta.md", "$ARGUMENTS/bi/references/beta.md",
                      "@secrets.env/bi/references/beta.md", ".agents/skills/bi/references/alfa.md",
                      "references/beta.md", "../bi/references/beta.md", f"`{self.BETA}`", "`beta`",
                      f"./{self.BETA}", "", " beta"):
            with self.subTest(label):
                self.refuses_beta(f"Read [{label}]({self.BETA})")

    def test_the_text_quenching_generated_for_its_own_shortcuts_is_more_than_a_pointer(self):
        """The body commit 096a676a88 stamped, with its reference's path resolved."""
        self.add_existing_router()
        self.refuses_beta(
            "# /bi:beta — typed shortcut\n\n"
            "Typed shortcut to the `beta` flow of [/bi](.agents/skills/bi/SKILL.md).\n"
            "Input: `$ARGUMENTS`.\n\n```bash\n"
            f".agents/quenching/bin/cq components read {self.BETA}\n```\n"
            "Read the flow whole, once, and follow it from its own `## Workflow` with `$ARGUMENTS` as "
            "its input:\nits steps, `Done when:` lines and invariants bind this run as they would the "
            "flow itself.\n**Done when:** the flow ran to its own `Done when:`, or stopped on its own "
            "stop condition.")

    def test_a_legacy_shortcut_resolves_where_the_files_are_and_where_they_end(self):
        rows = "".join(f"| `{flow}` | x | y |\n" for flow in ("alfa", "beta", "gama"))
        for path, code in ((".claude/references/bi-flows/beta.md", 0),
                           ("../../references/bi-flows/beta.md", 0),
                           (".agents/references/bi-flows/beta.md", 0),
                           ("Do-not-push/.claude/references/bi-flows/beta.md", 2)):
            with self.subTest(path):
                self.setUp()
                self.add_shortcuts()
                self.write(".claude/commands/bi.md", f"---\ndescription: Router.\n---\n{rows}")
                for flow in ("alfa", "beta", "gama"):
                    self.write(f".claude/references/bi-flows/{flow}.md", f"flow {flow}\n")
                self.write(".claude/commands/bi/beta.md", f"---\ndescription: D.\n---\nRead {path}\n")
                self.commit()
                self.assertEqual(code, self.run_cli("--write", "--router", "bi")[0])
                if code:
                    self.assertEqual("", self.git("status", "--porcelain"))

    def test_a_shortcut_with_a_key_that_changes_how_its_flow_runs_is_refused(self):
        self.add_existing_router()
        path = ".agents/skills/bi-beta/SKILL.md"
        for head, key in (("model: opus", "model"), ("disallowed-tools: Bash", "disallowed-tools"),
                          ("context: fork", "context"), ("agent: runner", "agent"),
                          ("effort: high", "effort"), ("user-invocable: false", "user-invocable"),
                          ('"model": opus', "model"), ("{model: opus}", "{model: opus}")):
            with self.subTest(head):
                self.write(path, f"---\nname: bi-beta\n{head}\n---\n"
                           "Read .agents/skills/bi/references/beta.md\n")
                self.commit()
                ((found, why),) = self.refused_both_ways("--router", "bi")
                self.assertEqual(path, found)
                self.assertIn(f"`{key}`", why)

    def test_a_shortcut_with_only_the_keys_of_a_generated_one_is_grouped(self):
        self.add_existing_router()
        self.write(".agents/skills/bi-beta/SKILL.md",
                   "---\nname: bi-beta\ndescription: >-\n  Run beta:\n  now.\nargument-hint: \"[id]\"\n"
                   "allowed-tools:\n- Read\ndisable-model-invocation: true\n---\n"
                   "Read .agents/skills/bi/references/beta.md\n")
        self.commit()
        code, payload = self.run_cli("--write", "--router", "bi")
        self.assertEqual((0, []), (code, payload["conflicts"]))

    def refused_both_ways(self, *argv):
        """The plan and the write name the same conflicts, and neither writes."""
        code, plan = self.run_cli(*argv)
        self.assertEqual(1, code)
        self.assertEqual(plan["conflicts"], self.refuses(*argv)["conflicts"])
        return [(c["path"], c["why"]) for c in plan["conflicts"]]

    def add_existing_router(self):
        self.add_family("bi")
        self.assertEqual(0, self.run_cli("--write", "--router", "bi")[0])
        for flow in ("alfa", "beta", "gama"):
            self.write(f".agents/skills/bi-{flow}/SKILL.md", f"---\nname: bi-{flow}\n---\n"
                       f"Read `.agents/skills/bi/references/{flow}.md`.\n")
        self.commit()

    def test_a_shortcut_with_instructions_of_its_own_is_refused(self):
        self.add_existing_router()
        path = ".agents/skills/bi-beta/SKILL.md"
        self.write(path, "---\nname: bi-beta\n---\nRead .agents/skills/bi/references/beta.md\n"
                         "Never push.\n")
        self.commit()
        ((found, why),) = self.refused_both_ways("--router", "bi")
        self.assertEqual(path, found)
        self.assertIn("instructions of its own", why)

    def test_a_shortcut_with_a_script_is_refused(self):
        self.add_existing_router()
        self.write(".agents/skills/bi-beta/scripts/run.sh", "true\n")
        self.commit()
        ((found, _),) = self.refused_both_ways("--router", "bi")
        self.assertEqual(".agents/skills/bi-beta/scripts/run.sh", found)

    def test_a_member_that_declares_hooks_is_refused(self):
        self.add_family()
        path = ".claude/commands/bi/beta.md"
        self.write(path, "---\ndescription: D.\nhooks:\n  Stop: []\n---\nBody.\n")
        self.commit()
        ((found, why),) = self.refused_both_ways("--router", "bi")
        self.assertEqual(path, found)
        self.assertIn("hooks", why)

    def test_a_sure_skill_call_to_a_member_calls_the_router(self):
        self.add_family()
        self.write(".claude/agents/runner.md",
                   'Skill(skill="bi-alfa") Skill("bi:beta", args="t u") {"skill": "bi-gama"}\n')
        self.write(".agents/references/note.md", "Skill(skill='/bi-alfa', args='x')\n")
        self.commit()
        _, plan = self.run_cli("--router", "bi")
        code, payload = self.run_cli("--write", "--router", "bi")
        self.assertEqual(0, code)
        self.assertEqual(plan["rewrites"], payload["rewrites"])
        self.assertEqual({".claude/agents/runner.md", ".agents/references/note.md",
                          ".agents/skills/bundle-tabela-criar/SKILL.md"},
                         {item["path"] for item in plan["rewrites"]})
        self.assertEqual('Skill(skill="bi", args="alfa") Skill("bi", args="beta t u") '
                         '{"skill": "bi", "args": "gama"}\n',
                         (self.repo / ".claude/agents/runner.md").read_text())
        self.assertEqual("Skill(skill='bi', args='alfa x')\n",
                         (self.repo / ".agents/references/note.md").read_text())

    def test_a_skill_call_with_no_sure_rewrite_is_refused(self):
        self.add_family()
        for rel, text in ((".claude/agents/runner.md", "Skill(bi-alfa)\n"),
                          (".claude/agents/runner.md", "---\nallowed-tools: Skill(bi-alfa:*)\n---\n"),
                          (".claude/agents/runner.md", 'Skill(skill="bi-alfa", args=f"{x}")\n'),
                          (".claude/settings.json", '{"deny": ["Skill(bi-alfa)"]}\n'),
                          ("run.py", 'Skill("bi-alfa")\n')):
            with self.subTest(text):
                self.write(rel, text)
                self.commit()
                self.assertEqual({rel}, {path for path, _ in self.refused_both_ways("--router", "bi")})
                self.git("rm", "-q", rel)
                self.commit()

    def test_an_agent_that_preloads_a_member_is_refused(self):
        self.add_family()
        rel = ".claude/agents/runner.md"
        for skills, entry in (("skills: [bi-alfa, other]", "bi-alfa"),
                              ("skills: ['bi:beta']", "bi:beta"),
                              ('skills: "other, bi-gama"', "bi-gama"),
                              ("skills:\n  - other\n  - bi-alfa", "bi-alfa"),
                              ('skills:\n  - "bi-beta"', "bi-beta")):
            with self.subTest(skills):
                self.write(rel, f"---\nname: runner\n{skills}\n---\nBody.\n")
                self.commit()
                ((found, why),) = self.refused_both_ways("--router", "bi")
                self.assertEqual(rel, found)
                self.assertIn(f"`{entry}`", why)

    def test_a_name_that_only_contains_a_member_or_stands_in_the_body_is_not_refused(self):
        self.add_family()
        self.write(".claude/agents/runner.md", "---\nname: runner\nskills: [bi-alfa-x, my-bi-beta]\n"
                   "---\nskills: [bi-alfa]\n")
        self.commit()
        code, payload = self.run_cli("--write", "--router", "bi")
        self.assertEqual((0, []), (code, payload["conflicts"]))

    def test_the_plan_shows_the_links_the_write_rewrites(self):
        self.add_linked_family()
        self.write("README.md", "[k](.agents/skills/bi-alfa/SKILL.md) and /bi-alfa\n")
        self.write("AGENTS.md", "Run /bi-alfa.\n")
        self.git("rm", "-q", "-f", "CLAUDE.md")
        self.commit()
        _, plan = self.run_cli("--router", "bi")
        payload = self.run_cli("--write", "--router", "bi")[1]
        self.assertEqual(plan["rewrites"], payload["rewrites"])
        self.assertEqual([".agents/skills/bundle-tabela-criar/SKILL.md", "AGENTS.md", "README.md"],
                         [item["path"] for item in plan["rewrites"]])

    def test_the_plan_names_what_git_would_refuse(self):
        self.write(".agents/skills/bundle-tabela-criar/SKILL.md", "mine\n")
        code, payload = self.run_cli()
        self.assertEqual((1, False), (code, payload["ok"]))
        self.assertEqual(payload["refused"], self.refuses()["refused"])

    def test_two_skills_do_not_make_a_router_candidate(self):
        self.add_family("bi", ("alfa", "beta"))
        self.assertEqual([r["family"] for r in self.run_cli()[1]["routers"]], [])

    def test_a_router_named_for_no_candidate_is_refused(self):
        self.add_family()
        code, payload = self.run_cli("--write", "--router", "nope")
        self.assertEqual((2, "ct-migrate-router-unknown"), (code, payload["code"]))
        self.assertFalse((self.repo / ".agents").exists())

    def test_outside_git_refuses(self):
        with tempfile.TemporaryDirectory() as plain:
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                code = components_main(["migrate", "--target", plain, "--json"])
        self.assertEqual(2, code)


if __name__ == "__main__":
    unittest.main()
