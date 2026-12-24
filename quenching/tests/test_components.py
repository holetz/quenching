"""The section rule over FREE markdown — the half of the pre-refactor components script's
`cmd_selftest` that is this pillar's OWN, migrated from its `selftest` subcommand.

The specs and components readers share ONE canonical case list (`SECTION_CASES`, run against
`SECTION_FIXTURE`) proving what both agree on: level-2 sections. That shared pair now lives
once, in `test_sections.py` — nothing about it is duplicated here.

What IS this pillar's own, and covered below: the components reader also resolves `#` and
`###` over free markdown (a reference or a standard has headings at every level, unlike a
spec's thirteen `##`s), and it owns two ladders the specs reader has no equivalent of —
`--sections` (comma-vs-address) and `--rules-only` (the binding sentence vs. its rationale).
Each fixture below is local to the assertion it drives, on purpose: growing the shared
`SECTION_FIXTURE` with a comma-bearing heading to serve the `--sections` ladder would change
an index `test_sections.py` asserts on too.

`canonical_case_failures()` (the FRONTMATTER cases) is also not here — it moved to
`test_frontmatter.py` with the one parser that now answers for all three tools.
"""
import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.components.sections import (
    RATIONALE_MARKER,
    RULES_MARKER,
    expand_section_args,
    markdown_sections,
    select_sections,
    split_rule_and_rationale,
)
from quenching.components.commands import cli as components_cli
from quenching.components.surface import find_surface_root, load_surface

# The fixture lives in `test_sections.py`, which owns it for BOTH readers (task 6.4 collapsed
# the `EDIT BOTH, OR NEITHER` pair). What stays here is only what this pillar answers alone:
# the every-level index and the `###` resolution, neither of which the specs reader has.
from test_sections import SECTION_FIXTURE


class EveryLevelIndex(unittest.TestCase):
    """Free markdown has headings at every level, and a reference cited as `§The [P] check`
    is a `###`. A reader that only resolved `##` would refuse half the citations in the repo."""

    def test_every_heading_resolves_at_its_own_level_fences_included(self):
        got = [(h["level"], h["heading"]) for h in markdown_sections(SECTION_FIXTURE)]
        self.assertEqual(got, [(1, "Top"), (2, "Alpha"), (3, "Alpha sub"),
                               (2, "Beta"), (2, "Gamma")])


class ReadNotUtf8(unittest.TestCase):
    def test_the_refusal_names_the_file_with_and_without_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "latin.md"
            path.write_bytes("# Seção\n".encode("latin-1"))
            for argv in ((), ("Seção",)):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = components_cli.main(["read", str(path), *argv, "--json"])
                payload = json.loads(out.getvalue())
                self.assertEqual((2, "sk-read-not-utf8"), (code, payload["code"]), argv)
                self.assertIn("latin.md is not UTF-8", payload["message"])


class SubHeadingResolution(unittest.TestCase):
    def test_a_level_3_heading_resolves_on_its_own_and_stops_at_the_next_same_or_shallower(self):
        sub, missing = select_sections(markdown_sections(SECTION_FIXTURE), ["Alpha sub"])
        self.assertEqual(missing, [])
        self.assertNotIn("Beta", sub[0]["body"])


# Local to the `--sections` ladder: a heading may carry a comma of its own, so a value is
# first resolved as an ADDRESS and only then split as a list. Not part of `SECTION_FIXTURE`
# on purpose — adding a comma heading there would change an index the 6.4 suite asserts on.
COMMA_HEADINGS = markdown_sections(
    "## What crosses, what stays\n\nCrossing body.\n\n"
    "## The procedure\n\nProcedure body.\n\n## Invariants\n\nInvariant body.\n")

SECTIONS_LADDER_CASES = (
    # the whole title wins, which is the bug this ladder exists to fix
    ("whole", ["What crosses, what stays"], ["What crosses, what stays"]),
    # a value that resolves to nothing is still a list
    ("list", ["The procedure,Invariants"], ["The procedure", "Invariants"]),
    # a PREFIX carrying a comma resolves whole too — the case that fails if step one is
    # exact-match alone, and the reason it is the whole ladder
    ("prefix", ["§What crosses, what"], ["§What crosses, what"]),
    # a name that resolves to nothing travels on, so `cmd_read` refuses BY NAME rather than
    # silently dropping it
    ("refusal", ["Delta"], ["Delta"]),
)


class SectionsLadder(unittest.TestCase):
    """`--sections`, this pillar's own — the specs reader's arm resolves name by name and
    splits nothing, so a comma case there would prove a rule that tool does not have."""

    def test_a_value_is_first_an_address_and_only_then_a_list(self):
        for label, ask, want in SECTIONS_LADDER_CASES:
            with self.subTest(case=label):
                self.assertEqual(expand_section_args(COMMA_HEADINGS, ask), want)


MARKED = (f"{RULES_MARKER}\nThe binding sentence.\n{RATIONALE_MARKER}\n"
          f"The measurement behind it.")
NESTED = (f"{RULES_MARKER}\nParent rule.\n\n### Sub one\n\n{RULES_MARKER}\nSub rule.\n"
          f"{RATIONALE_MARKER}\nSub story.\n\n### Sub two\n\nUnmarked sub rule.")

RULES_ONLY_CASES = (
    ("marked", MARKED, "The binding sentence.", True),
    ("no-rationale", f"{RULES_MARKER}\nOnly a rule.", "Only a rule.", True),
    ("unmarked", "A whole section nobody marked up.",
     "A whole section nobody marked up.", False),
    # a marker's reach ends at the next heading: one sub-section's rationale must not swallow
    # the sub-sections after it
    ("nested", NESTED,
     "Parent rule.\n\n### Sub one\n\nSub rule.\n\n### Sub two\n\nUnmarked sub rule.", True),
)


class RulesOnlyLadder(unittest.TestCase):
    """`--rules-only`, this pillar's own. The fallback arm is the one `## Validation` insists
    on: a missing marker must never become an empty answer, because a caller that asked for a
    rule and got silence proceeds as though the rule did not exist."""

    def test_the_four_arms_split_to_the_documented_rule_text_and_marked_flag(self):
        for label, body, want_text, want_marked in RULES_ONLY_CASES:
            with self.subTest(case=label):
                got_text, got_marked = split_rule_and_rationale(body)
                self.assertEqual(got_text.strip(), want_text)
                self.assertEqual(got_marked, want_marked)

    def test_no_arm_degrades_to_an_empty_answer(self):
        for label, body, _, _ in RULES_ONLY_CASES:
            with self.subTest(case=label):
                got_text, _ = split_rule_and_rationale(body)
                self.assertTrue(got_text.strip())


class ComponentsStatusFamilies(unittest.TestCase):
    def test_families_name_the_router_candidates_without_moving_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            skills = pathlib.Path(tmp, "skills")
            for name, flag in (("bundle-a", ""), ("bundle-b", ""), ("bundle-c", ""),
                               ("bi-a", ""), ("bi-b", ""), ("bi-c", "disable-model-invocation: true\n")):
                folder = skills / name
                folder.mkdir(parents=True)
                (folder / "SKILL.md").write_text(
                    f"---\nname: {name}\ndescription: use for {name}\n{flag}---\n\nBody.\n",
                    encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                components_cli.main(["--root", tmp, "status", "--json"])
        payload = json.loads(output.getvalue())
        bundle, bi = payload["families"]["bundle"], payload["families"]["bi"]
        self.assertEqual((3, 3, True, "new", "bundle"),
                         (bundle["skills"], bundle["invocable"], bundle["candidate"],
                          bundle["kind"], bundle["router"]))
        self.assertEqual((3, 2, True), (bi["skills"], bi["invocable"], bi["candidate"]))
        self.assertEqual(["a", "b", "c"], bundle["flows"])
        self.assertEqual(payload["state"], "conformant")
        self.assertTrue(payload["ok"])


class ComponentsStatusUsage(unittest.TestCase):
    """`status` shows what each skill was used for and lists the one nobody uses nor cites."""

    @staticmethod
    def _skill(root: str, name: str, body: str = "Body.") -> None:
        folder = pathlib.Path(root, "skills", name)
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: use for {name}\n---\n\n{body}\n", encoding="utf-8")

    @staticmethod
    def _session(transcripts: str, root: str, records: list) -> None:
        from quenching.session.transcript import encode_cwd
        folder = pathlib.Path(transcripts, encode_cwd(pathlib.Path(root).resolve()))
        folder.mkdir(parents=True)
        (folder / "s1.jsonl").write_text(
            "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
        with (folder / "s1.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "system", "cwd": str(pathlib.Path(root).resolve())}) + "\n")

    @staticmethod
    def _call(uuid: str, when, skill: str, args: str | None = None) -> dict:
        import datetime
        stamp = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=when)
                 ).strftime("%Y-%m-%dT%H:%M:%SZ")
        inp = {"skill": skill} | ({"args": args} if args else {})
        return {"type": "assistant", "uuid": uuid, "timestamp": stamp,
                "message": {"content": [{"type": "tool_use", "name": "Skill", "input": inp}]}}

    def _status(self, root: str, transcripts: str) -> dict:
        env = {"QUENCHING_TRANSCRIPTS_ROOT": transcripts,
               "QUENCHING_OPENCODE_DB": os.path.join(transcripts, "none.db")}
        output = io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(output):
            components_cli.main(["--root", root, "status", "--json"])
        return json.loads(output.getvalue())

    def test_the_usage_counts_and_the_unused_skill_without_a_citer_is_listed(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as transcripts:
            for name, body in (("used", "Body."), ("cited", "Body."), ("unused", "Body."),
                               ("old", "Body."), ("citer", "Reads `/cited` by name.")):
                self._skill(root, name, body)
            self._session(transcripts, root, [
                self._call("a", 3, "used", "go 1"), self._call("b", 1, "used"),
                self._call("c", 200, "old")])
            payload = self._status(root, transcripts)
        usage = payload["usage"]
        self.assertEqual(usage["windowDays"], 60)
        self.assertEqual(usage["sessions"], {"claude": 1, "opencode": 0})
        self.assertEqual(usage["skills"]["used"]["count"], 2)
        self.assertEqual(usage["skills"]["used"]["flows"]["go"]["count"], 1)
        self.assertEqual(sorted(i["command"] for i in usage["unused"]), ["/citer", "/old", "/unused"])
        self.assertEqual({i["severity"] for i in usage["unused"]}, {"info"})
        self.assertEqual(payload["findings"], {"sk-unused": 3})
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["state"], "conformant")

    def test_no_session_read_means_no_verdict(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as transcripts:
            self._skill(root, "unused")
            payload = self._status(root, transcripts)
        self.assertEqual(payload["usage"]["unused"], [])
        self.assertEqual(payload["findings"], {})


class ComponentsStatus(unittest.TestCase):
    def test_status_reports_the_surface_without_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            commands = pathlib.Path(tmp, "commands", "front")
            commands.mkdir(parents=True)
            pathlib.Path(commands, "verb.md").write_text(
                "---\ndescription: a command\n---\n\nBody.\n", encoding="utf-8")
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = components_cli.main(["--root", tmp, "status", "--json"])

        payload = json.loads(output.getvalue())
        self.assertEqual(code, 0)
        self.assertEqual(payload["commands"], 1)
        self.assertEqual(payload["fronts"], {"front": 1})
        self.assertEqual(payload["findings"], {})
        self.assertTrue(payload["ok"])

    def test_a_generic_surface_is_preferred_and_each_skill_is_invoked_by_its_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = pathlib.Path(tmp, ".agents", "skills", "front-verb")
            skill.mkdir(parents=True)
            pathlib.Path(skill, "SKILL.md").write_text(
                "---\ndescription: a skill\n---\n\nBody.\n", encoding="utf-8")
            legacy = pathlib.Path(tmp, ".claude", "commands", "old")
            legacy.mkdir(parents=True)
            pathlib.Path(legacy, "verb.md").write_text(
                "---\ndescription: legacy\n---\n\nBody.\n", encoding="utf-8")
            with contextlib.chdir(tmp):
                root = find_surface_root(None)
            surface = load_surface(root)

        self.assertEqual(pathlib.Path(root).name, ".agents")
        self.assertEqual([c["command"] for c in surface["commands"]], ["/front-verb"])

    def test_root_at_a_target_repository_resolves_its_claude_or_agents_surface(self):
        with tempfile.TemporaryDirectory() as tmp:
            claude = pathlib.Path(tmp, "a", ".claude", "commands", "x")
            claude.mkdir(parents=True)
            pathlib.Path(claude, "y.md").write_text("---\ndescription: c\n---\n\nBody.\n",
                                                    encoding="utf-8")
            skill = pathlib.Path(tmp, "b", ".agents", "skills", "front-verb")
            skill.mkdir(parents=True)
            pathlib.Path(skill, "SKILL.md").write_text("---\ndescription: s\n---\n\nBody.\n",
                                                       encoding="utf-8")
            plugin = pathlib.Path(tmp, "c", "commands", "x")
            plugin.mkdir(parents=True)
            pathlib.Path(plugin, "y.md").write_text("---\ndescription: p\n---\n\nBody.\n",
                                                    encoding="utf-8")
            empty = pathlib.Path(tmp, "d")
            empty.mkdir()
            a = find_surface_root(str(pathlib.Path(tmp, "a")))
            b = find_surface_root(str(pathlib.Path(tmp, "b")))
            c = find_surface_root(str(pathlib.Path(tmp, "c")))
            d = find_surface_root(str(empty))
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                components_cli.main(["--root", str(pathlib.Path(tmp, "a")), "status", "--json"])

        self.assertEqual(pathlib.Path(a).name, ".claude")
        self.assertEqual(pathlib.Path(b).name, ".agents")
        self.assertEqual(pathlib.Path(c).name, "c")
        self.assertEqual(pathlib.Path(d).name, "d")
        self.assertEqual(json.loads(output.getvalue())["commands"], 1)

    def test_root_prefers_the_target_surface_over_a_loose_commands_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            both = pathlib.Path(tmp, "both")
            pathlib.Path(both, "commands").mkdir(parents=True)
            pathlib.Path(both, "commands", "bar.md").write_text(
                "---\ndescription: p\n---\n\nBody.\n", encoding="utf-8")
            skill = pathlib.Path(both, ".agents", "skills", "foo")
            skill.mkdir(parents=True)
            pathlib.Path(skill, "SKILL.md").write_text(
                "---\ndescription: s\n---\n\nBody.\n", encoding="utf-8")
            claude = pathlib.Path(tmp, "claude")
            pathlib.Path(claude, ".claude", "commands").mkdir(parents=True)
            pathlib.Path(claude, "commands").mkdir()
            with_root = find_surface_root(str(both))
            claude_root = find_surface_root(str(claude))
            with contextlib.chdir(both):
                walked = find_surface_root(None)

        self.assertEqual(pathlib.Path(with_root).name, ".agents")
        self.assertEqual(pathlib.Path(with_root).resolve(), pathlib.Path(walked).resolve())
        self.assertEqual(pathlib.Path(claude_root).name, ".claude")

    def test_doctor_names_a_skill_by_its_folder_and_reads_claude_agents_beside_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = pathlib.Path(tmp, ".agents", "skills", "front-verb")
            skill.mkdir(parents=True)
            pathlib.Path(skill, "SKILL.md").write_text(
                '---\nname: front-verb\ndescription: Do the verb. Use for "do the verb". '
                'Not for: other work.\n---\n\nBody.\n', encoding="utf-8")
            agents = pathlib.Path(tmp, ".claude", "agents")
            agents.mkdir(parents=True)
            pathlib.Path(agents, "runner.md").write_text("---\nname: runner\n---\n",
                                                         encoding="utf-8")
            surface = load_surface(str(pathlib.Path(tmp, ".agents")))
            findings = components_cli._doctor_findings(surface)

        codes = {f["code"] for f in findings}
        self.assertNotIn("sk-non-canonical-name", codes)
        self.assertIn("sk-agent-no-description", codes)

    def _harness_repo(self, tmp, agents_md, nested=None):
        repo = pathlib.Path(tmp)
        skill = repo / ".agents" / "skills" / "front-verb"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(
            '---\nname: front-verb\ndescription: Do the verb. Use for "do the verb". '
            'Not for: other work.\n---\n\nBody.\n', encoding="utf-8")
        (repo / "docs").mkdir()
        (repo / "docs" / "index.md").write_text("x\n", encoding="utf-8")
        (repo / "AGENTS.md").write_text(agents_md, encoding="utf-8")
        if nested:
            (repo / "docs" / "AGENTS.md").write_text(nested, encoding="utf-8")
        surface = load_surface(str(repo / ".agents"))
        return {f["code"]: f for f in components_cli._doctor_findings(surface)}

    def test_doctor_accepts_a_harness_whose_pointers_resolve(self):
        with tempfile.TemporaryDirectory() as tmp:
            codes = self._harness_repo(
                tmp, "See [docs](docs/index.md) and `docs/index.md`, `/docs/index.md`, "
                     "`.quenching/`, `/gone/` and [web](https://x.io/a).\n```\n`docs/" + "gone.md`\n```\n")
        self.assertFalse([c for c in codes if c.startswith("sk-harness")])

    def test_doctor_flags_a_broken_link_and_a_missing_cited_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            codes = self._harness_repo(tmp, "[gone](" + "docs/" + "gone.md) and `docs/" + "also-gone.md`\n")
        self.assertEqual(codes["sk-harness-broken-link"]["severity"], "error")
        self.assertEqual(codes["sk-harness-missing-path"]["severity"], "error")
        self.assertIn("remedy", codes["sk-harness-missing-path"])

    def test_doctor_warns_when_a_harness_is_over_its_line_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            codes = self._harness_repo(tmp, "line\n" * 61, nested="line\n" * 21)
            over = [c for c in codes]
        self.assertIn("sk-harness-over-budget", over)
        self.assertEqual(codes["sk-harness-over-budget"]["severity"], "warn")

    def test_doctor_has_no_harness_to_check_without_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            (repo / ".agents" / "skills" / "a").mkdir(parents=True)
            (repo / ".agents" / "skills" / "a" / "SKILL.md").write_text(
                '---\nname: a\ndescription: A. Use for "a". Not for: b.\n---\n', encoding="utf-8")
            surface = load_surface(str(repo / ".agents"))
            findings = components_cli._doctor_findings(surface)
        self.assertFalse([f for f in findings if f["code"].startswith("sk-harness")])

    def test_doctor_still_flags_a_skill_md_under_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            front = pathlib.Path(tmp, ".claude", "commands", "front")
            front.mkdir(parents=True)
            pathlib.Path(front, "SKILL.md").write_text(
                '---\ndescription: Do it. Use for "do it". Not for: other.\n---\n\nBody.\n',
                encoding="utf-8")
            surface = load_surface(str(pathlib.Path(tmp, ".claude")))
            findings = components_cli._doctor_findings(surface)

        self.assertIn("sk-non-canonical-name", {f["code"] for f in findings})

    def test_a_translated_or_nested_agents_tree_leaves_the_legacy_surface_in_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            nested = pathlib.Path(tmp, ".agents", "skills", "front", "verb")
            nested.mkdir(parents=True)
            pathlib.Path(nested, "SKILL.md").write_text("---\ndescription: x\n---\n",
                                                         encoding="utf-8")
            pathlib.Path(tmp, ".claude", "commands").mkdir(parents=True)
            with contextlib.chdir(tmp):
                root = find_surface_root(None)

        self.assertEqual(pathlib.Path(root).name, ".claude")


if __name__ == "__main__":
    unittest.main()
