"""What the skills, references and agents tell a caller to send, the MCP tools accept: a `task`
action the CLI has and the tool lacks, or a cited value outside a tool's `enum`, goes red here."""
import pathlib
import re
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.components import mcp_citations
from quenching.mcp import catalog, grouped
from quenching.specs import mcp as specs_mcp
from quenching.specs.commands.cli import build_parser

PLUGIN = pathlib.Path(__file__).resolve().parents[1]
BODIES = [p for d in ("agents", "references", "skills") for p in sorted((PLUGIN / d).rglob("*.md"))]
# The options of `cq specs task` that qualify an action; every other one is an action.
TASK_MODIFIERS = {"help", "json", "root", "spec", "reason", "file", "replaced_by", "subject",
                  "commit"}


def schema(name):
    for table in (specs_mcp.TOOLS, specs_mcp.WRITES):
        if name in table:
            return table[name][1]
    if name in catalog.CATALOG:
        return catalog.schema(catalog.resolve(catalog.CATALOG[name]))
    return {"properties": {}}


def refused_values(text):
    """`(call, argument, value)` for each quoted value a cited call gives outside its `enum`.
    `a|b` cites either."""
    for match in mcp_citations._tool_call_re().finditer(text):
        rest = text[match.end():match.end() + 600].split(")")[0]
        verb = mcp_citations.VERB_ARG.match(rest)
        if not verb:
            continue
        name = grouped.logical(match.group(1), verb.group(1))
        props = schema(name).get("properties", {})
        for key, value in re.findall(r'\b([a-z_]+)="([^"<\n]*)"', rest):
            allowed = props.get(key, {}).get("enum")
            if allowed and not set(value.split("|")) <= set(allowed):
                yield name, key, value


def cli_task_actions():
    _, sub = build_parser()
    return {a.option_strings[-1].lstrip("-") for a in sub.choices["task"]._actions
            if a.option_strings and a.dest not in TASK_MODIFIERS}


class CitedArguments(unittest.TestCase):
    def test_every_cli_task_action_is_offered_by_the_tool(self):
        self.assertEqual(cli_task_actions(), set(specs_mcp.TASK_ACTIONS))

    def test_every_cited_value_is_one_the_tool_offers(self):
        found = [(str(p.relative_to(PLUGIN)), *hit) for p in BODIES
                 for hit in refused_values(p.read_text(encoding="utf-8"))]
        self.assertEqual(found, [])

    def test_an_action_cited_outside_its_call_is_offered_too(self):
        cited = {value for p in BODIES
                 for value in re.findall(r'\baction="([^"<\n]*)"', p.read_text(encoding="utf-8"))}
        self.assertIn("add-files", cited)
        self.assertEqual(cited - set(specs_mcp.TASK_ACTIONS), set())

    def test_a_value_outside_the_enum_is_found(self):
        self.assertEqual(list(refused_values('specs_write(verb="task", spec=1, action="amend")')),
                         [("specs_task", "action", "amend")])


if __name__ == "__main__":
    unittest.main()
