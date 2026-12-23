"""A body in an enforced front cites a `cq` verb as its MCP tool, never as the CLI."""
import ast
import contextlib
import io
import json
import pathlib
import re
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.components.commands import cli as components_cli
from quenching.components import mcp_citations
from quenching.mcp import catalog, grouped

ENFORCED = "skills/quenching-specs/references/develop.md"


def codes(body, path=ENFORCED):
    return [f["code"] for f in mcp_citations.findings(body, {"command": "-", "path": path},
                                                      source=True)]


def lint(surface, files):
    """`(exit, citation messages)` of `cq components lint <surface>` over a throwaway tree."""
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in files.items():
            path = pathlib.Path(tmp, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = components_cli.main(["lint", str(pathlib.Path(tmp, surface)), "--json"])
    return code, [f["message"] for f in json.loads(out.getvalue())["findings"]
                  if f["code"] in ("sk-cq-cli-citation", "sk-mcp-unknown-tool")]


FALSE_CLAIMS = ("cq proof readme --write <!-- cli: no MCP tool for the proof README -->",
                "cq proof readme --write <!-- cli: no MCP tool -->",
                'specs_read(verb="parallel", spec=3, spec="[--json]")')
TRUE_CITATIONS = ("`cq specs next --table` <!-- cli: no MCP tool publishes --table -->",
                  "`cq specs next --table` <!-- cli: no MCP tool for --table -->",
                  "`cq knowledge validate` <!-- cli: no tool in the default server -->",
                  """specs_write(verb="discover", spec=3, text='a, spec=4')""",
                  """specs_write(verb="discover", spec=3, text='a ", spec=4')""",
                  """specs_write(verb="task", spec=<the spec's id>, task=<the task's id>)""")
AGENT = "---\nname: mine\ndescription: A user agent.\n---\n\n"
COMMAND = "---\ndescription: Use when the user says \"run it\".\n---\n\n# Run\n"


class CitationForm(unittest.TestCase):
    def test_a_cli_citation_of_a_verb_with_a_tool_is_an_error(self):
        found = mcp_citations.findings("Run `.agents/quenching/bin/cq specs status --spec 3 --json`.",
                                       {"command": "-", "path": ENFORCED})
        self.assertEqual([f["code"] for f in found], ["sk-cq-cli-citation"])
        self.assertEqual(found[0]["severity"], "error")
        self.assertIn('specs_read(verb="status"', found[0]["message"])
        self.assertEqual(found[0]["line"], 1)

    def test_the_reference_fronts_are_enforced_too(self):
        self.assertEqual(codes("cq specs validate --spec 3", "references/specs-develop/artifacts.md"),
                         ["sk-cq-cli-citation"])
        self.assertEqual(codes("cq git commit --subject s", ".agents/skills/quenching-specs/SKILL.md"),
                         ["sk-cq-cli-citation"])

    def test_every_quenching_front_and_shared_reference_is_enforced(self):
        for path in ("skills/quenching-git/references/branch.md",
                     "skills/quenching-knowledge/SKILL.md",
                     "references/git/isolation.md", "references/align/convergence.md",
                     ".agents/quenching/references/knowledge-align/conformance.md"):
            with self.subTest(path):
                self.assertEqual(codes("cq git state --json", path), ["sk-cq-cli-citation"])

    def test_the_tool_form_passes(self):
        body = ("Call `specs_read(verb=\"status\", spec=<id>)`, then "
                "`components_read(verb=\"read\", path=\"x.md\", sections=[\"§A\"], rules_only=true)`, "
                "`specs_write(verb=\"record\", spec=<id>, name=\"run\", fields={\"state\": \"done\"})` "
                "and `git_read(verb=\"help\")`; `specs_read` alone is a mention.")
        self.assertEqual(codes(body), [])

    def test_a_per_verb_call_names_the_grouped_form(self):
        found = mcp_citations.findings("call `git_state(root=w)`", {"command": "-", "path": ENFORCED})
        self.assertEqual([f["code"] for f in found], ["sk-mcp-unknown-tool"])
        self.assertIn('git_read(verb="state"', found[0]["message"])

    def test_a_grouped_call_needs_a_verb_that_tool_serves(self):
        self.assertEqual(codes("call `git_read(root=w)`"), ["sk-mcp-unknown-tool"])
        self.assertEqual(codes('call `git_read(verb="commit")`'), ["sk-mcp-unknown-tool"])
        self.assertEqual(codes('call `git_write(verb="commit", subject="s")`'), [])

    def test_a_verb_with_no_tool_stays_cli(self):
        for text in ("cq deploy --target . --write", "cq specs migrate --to git",
                     "cq specs claim take 3", "cq specs serve"):
            with self.subTest(text):
                self.assertEqual(codes(text), [])

    def test_prose_that_names_no_verb_is_not_counted(self):
        self.assertEqual(codes("the cq specs write operations; cq git pr; cq is the launcher"), [])

    def test_a_launch_root_does_not_hide_the_citation(self):
        self.assertEqual(codes('cq --root "$TARGET_ROOT" delivery status --json'),
                         ["sk-cq-cli-citation"])
        self.assertEqual(codes('cq --root "$T" delivery status --json <!-- cli: flag -->'), [])

    def test_a_marked_line_passes(self):
        self.assertEqual(codes("cd w && cq git commit --subject s <!-- cli: root -->"), [])

    def test_a_marker_alone_covers_the_following_fenced_block(self):
        body = "\n".join(["<!-- cli: atomic -->", "```bash",
                          "cq specs section 3 \"A,B\" --write <<'BODY'", "BODY", "```",
                          "", "cq specs validate --spec 3"])
        self.assertEqual(codes(body), ["sk-cq-cli-citation"])

    def test_a_hash_marker_inside_a_fence_covers_its_line(self):
        body = "```bash\ncq git state --json   # cli: root\ncq git base --json\n```"
        self.assertEqual(codes(body), ["sk-cq-cli-citation"])

    def test_a_marker_alone_covers_the_following_paragraph_only(self):
        body = "<!-- cli: by -->\ncq specs record 3 approved\n\ncq specs record 3 run"
        self.assertEqual(codes(body), ["sk-cq-cli-citation"])

    def test_an_unknown_tool_is_an_error(self):
        self.assertEqual(codes("call `specs_inexistente(spec=3)`"), ["sk-mcp-unknown-tool"])

    def test_a_body_outside_the_enforced_fronts_is_not_checked(self):
        for path in (".claude/skills/my-own/SKILL.md",
                     ".agents/skills/my-own/references/notes.md",
                     "references/align/tool-resolution.md"):
            with self.subTest(path):
                self.assertEqual(codes("cq specs status --spec 3; specs_nope(x)", path), [])

    def test_an_argument_named_twice_is_an_error(self):
        found = mcp_citations.findings('specs_read(verb="parallel", spec=<id>, spec="[--json]")',
                                       {"command": "-", "path": ENFORCED}, source=True)
        self.assertEqual([f["code"] for f in found], ["sk-mcp-unknown-tool"])
        self.assertIn("`spec` twice", found[0]["message"])
        self.assertEqual(codes('specs_read(verb="status",\n  spec=1,\n  spec=2)'),
                         ["sk-mcp-unknown-tool"])

    def test_a_name_inside_a_value_is_not_a_repeated_argument(self):
        for text in ('specs_write(verb="discover", spec=3, text="spec=4, spec=\\"5\\", (")',
                     'specs_write(verb="section_write", spec=3, sections=[\n  {"heading": "A"},\n'
                     '  {"heading": "B"}])',
                     'specs_read(verb="status", spec=3) and specs_read(verb="status", spec=4)',
                     'specs_read(verb="status", spec=3, spec=4'):
            with self.subTest(text):
                self.assertEqual(codes(text), [])

    def test_a_marker_claiming_no_tool_exempts_nothing(self):
        for text in ("cq proof readme --write <!-- cli: no MCP tool for the proof README -->",
                     "<!-- cli: no MCP tool -->\ncq proof readme --write",
                     "```bash\ncq proof readme --write   # cli: no tool\n```"):
            with self.subTest(text):
                self.assertEqual(codes(text), ["sk-cq-cli-citation"])
        self.assertEqual(codes("cq specs serve <!-- cli: no MCP tool -->"), [])
        self.assertEqual(codes("cq proof readme --write <!-- cli: fallback -->"), [])

    def test_a_target_s_own_agents_and_references_get_no_source_only_error(self):
        body = "\n\n".join(TRUE_CITATIONS + FALSE_CLAIMS)
        for name in ("agents/mine.md", "references/mine.md", "references/align/tool-resolution.md"):
            with self.subTest(name):
                code, messages = lint(".claude", {".claude/commands/run.md": COMMAND,
                                                  f".claude/{name}": AGENT + body})
                self.assertEqual((code, messages), (0, []))

    def test_the_source_flags_the_false_claims_and_accepts_the_true_citations(self):
        tree = {"src/VERSION": "0", "src/assets/modules.json": "{}",
                "src/commands/run.md": COMMAND}
        for home in ("agents/mine.md", "references/mine.md"):
            for text, count in [(t, 0) for t in TRUE_CITATIONS] + [(t, 1) for t in FALSE_CLAIMS]:
                with self.subTest(home=home, text=text):
                    _code, messages = lint("src", {**tree, f"src/{home}": AGENT + text})
                    self.assertEqual(len(messages), count, messages)

    def test_the_convention_body_names_verbs_its_tools_serve(self):
        home = "references/align/tool-resolution.md"
        self.assertEqual(codes('`knowledge_read(verb="project")`', home),
                         ["sk-mcp-unknown-tool"])
        self.assertEqual(codes('`knowledge_write(verb="project")`; `git_state(`', home), [])

    def test_the_shipped_references_cite_calls_that_exist(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        for path in ("references/specs-execute/execution-delegation.md",
                     "references/align/tool-resolution.md",
                     "references/specs-develop/artifacts.md",
                     "references/specs-develop/notes.md",
                     "references/specs-execute/execution.md"):
            with self.subTest(path):
                self.assertEqual(codes((root / path).read_text(encoding="utf-8"), path), [])

    def test_create_and_develop_cite_the_one_rule_for_notes(self):
        flows = pathlib.Path(__file__).resolve().parent.parent / "skills/quenching-specs/references"
        for path in ("specs-create/step-5-capture.md", "specs-develop/step-2-read-state.md",
                     "specs-develop/step-7-apply.md"):
            with self.subTest(path):
                self.assertIn(".agents/quenching/references/specs-develop/notes.md",
                              (flows / path).read_text(encoding="utf-8"))

    def test_create_publishes_the_note_it_writes(self):
        step = (pathlib.Path(__file__).resolve().parent.parent
                / "skills/quenching-specs/references/specs-create/step-5-capture.md")
        self.assertIn('specs_external(verb="push")', step.read_text(encoding="utf-8"))

    def test_the_notes_text_says_to_leave_empty_refs_out(self):
        """The template shows `refs`, and the MCP schema refuses it empty: the note would be lost."""
        notes = pathlib.Path(__file__).resolve().parent.parent / "references/specs-develop/notes.md"
        self.assertIn("Leave `refs` out when it cites nothing.", notes.read_text(encoding="utf-8"))

    def test_every_note_call_written_in_the_bodies_passes_the_mcp_schema(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        written = re.compile(r'specs_(?:read|write)\(verb="(note|notes|note_read)"((?:"[^"]*"|[^()"])*)\)')
        seen = []
        for path in sorted(p for home in ("agents", "references", "skills")
                           for p in (root / home).rglob("*.md")):
            for verb, rest in written.findall(path.read_text(encoding="utf-8")):
                # A placeholder stands for a value: `<subject>` for one of the enum, any other for an id.
                filled = re.sub(r"<[^<>\"]*subject>", "risk", rest)
                filled = re.sub(r'(=\s*)<[^<>]*>', r'\g<1>"1"', filled)
                filled = re.sub(r'"<[^<>"]*>"', '"1"', filled)
                with self.subTest(path=path.name, call=verb + rest):
                    node = ast.parse("f(" + filled.lstrip(", ") + ")", mode="eval").body
                    args = {kw.arg: ast.literal_eval(kw.value) for kw in node.keywords}
                    name = "specs_" + verb
                    catalog.argv(catalog.CATALOG[name], grouped._typed(name, args), str(root))
                seen.append(verb)
        self.assertIn("note", seen)

    def test_the_flow_agents_are_enforced(self):
        for path in ("agents/spec-runner.md", ".agents/quenching/agents/spec-verifier.md"):
            with self.subTest(path):
                self.assertEqual(codes("cq git audit --worktree w", path), ["sk-cq-cli-citation"])
                self.assertEqual(codes("call `git_nope(x)`", path), ["sk-mcp-unknown-tool"])
                self.assertEqual(codes('call `git_read(verb="audit", worktree=<wt>)`', path), [])


if __name__ == "__main__":
    unittest.main()
