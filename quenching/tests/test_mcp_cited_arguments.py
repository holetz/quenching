"""A `task` action the CLI has and the tool's `enum` lacks, or a double-quoted value outside a
tool's `enum` in a call a skill, reference or agent cites, goes red here. Prose and argument
names are not read."""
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


def task_actions():
    return set(schema("specs_task")["properties"]["action"]["enum"])


def cited_values(text):
    """`(call, argument, value, enum)` for each double-quoted value a cited call gives an
    argument that has an `enum`."""
    for match in mcp_citations._tool_call_re().finditer(text):
        rest = text[match.end():match.end() + 600].split(")")[0]
        verb = mcp_citations.VERB_ARG.match(rest)
        if not verb:
            continue
        name = grouped.logical(match.group(1), verb.group(1))
        props = schema(name).get("properties", {})
        for key, value in re.findall(r'\b([a-z_]+)="([^"<\n]*)"', rest):
            allowed = props.get(key, {}).get("enum")
            if allowed:
                yield name, key, value, allowed


def refused_values(text):
    """The cited values outside their `enum`; `a|b` cites either."""
    return [(name, key, value) for name, key, value, allowed in cited_values(text)
            if not set(value.split("|")) <= set(allowed)]


def task_action_mentions(text):
    """Each `action="x"` whose nearest call before it is the `task` verb, inside it or in the
    prose that follows."""
    calls = [(m.start(), grouped.logical(m.group(1), verb.group(1)))
             for m in mcp_citations._tool_call_re().finditer(text)
             if (verb := mcp_citations.VERB_ARG.match(text, m.end()))]
    for mention in re.finditer(r'\baction="([^"<\n]*)"', text):
        before = [name for start, name in calls if start < mention.start()]
        if before and before[-1] == "specs_task":
            yield mention.group(1)


def cli_task_actions():
    _, sub = build_parser()
    return {a.option_strings[-1].lstrip("-") for a in sub.choices["task"]._actions
            if a.option_strings and a.dest not in TASK_MODIFIERS}


class CitedArguments(unittest.TestCase):
    def test_every_cli_task_action_is_offered_by_the_tool(self):
        self.assertEqual(cli_task_actions(), task_actions())

    def test_every_cited_value_is_one_the_tool_offers(self):
        texts = {str(p.relative_to(PLUGIN)): p.read_text(encoding="utf-8") for p in BODIES}
        # A scan that stops matching must not pass by finding nothing.
        self.assertGreater(sum(len(list(cited_values(t))) for t in texts.values()), 50)
        self.assertEqual([(path, *hit) for path, t in texts.items() for hit in refused_values(t)],
                         [])

    def test_an_action_cited_outside_its_call_is_offered_too(self):
        cited = {value for p in BODIES
                 for value in task_action_mentions(p.read_text(encoding="utf-8"))}
        self.assertIn("add-files", cited)
        self.assertEqual(cited - task_actions(), set())

    def test_an_action_of_another_verb_is_not_the_tasks(self):
        text = 'specs_write(verb="task") then `action="a"`; config_read(verb="roles", action="list")'
        self.assertEqual(list(task_action_mentions(text)), ["a"])

    def test_a_value_outside_the_enum_is_found(self):
        self.assertEqual(list(refused_values('specs_write(verb="task", spec=1, action="amend")')),
                         [("specs_task", "action", "amend")])


if __name__ == "__main__":
    unittest.main()
