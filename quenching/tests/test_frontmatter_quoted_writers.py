"""Every writer and reader that finds a frontmatter key by name takes a quoted one for that key:
a set, record, drop or strip leaves one copy and every other line byte for byte."""
import contextlib
import io
import json
import pathlib
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.frontmatter import parse_frontmatter
from quenching.components.bench import _frontmatter as bench_frontmatter
from quenching.components.commands.cli import main as components_main
from quenching.components.commands.lint import lint_command
from quenching.components.commands.migrate import _flow_frontmatter, with_name
from quenching.components.hooks import parse_frontmatter_hooks
from quenching.deploy.translate import claude_rule_document, split_frontmatter
from quenching.knowledge.checks import _read_mapping_list
from quenching.specs.backends.hybrid import hybrid_title_split
from quenching.specs.legacy.hybrid import hybrid_title_join
from quenching.specs.parse.fields import (drop_frontmatter_record, set_frontmatter_key,
                                          set_frontmatter_record, set_frontmatter_title,
                                          strip_frontmatter_keys)
from quenching.specs.parse.records import record_defect

QUOTED = ('"priority"', "'priority'", '"priority" ')


def doc(*lines: str, eol: str = "\n") -> str:
    return "".join(line + eol for line in ("---", *lines, "---", "", "body"))


class Writers(unittest.TestCase):
    def check(self, write, written: list[str], held=("{complexity: low, date: 2026-01-01}",)):
        for spelled in QUOTED:
            for eol in ("\n", "\r\n"):
                with self.subTest(spelled=spelled, eol=eol):
                    before = doc("title: T", f"{spelled}: {held[0]}", "other: 'x' # kept",
                                 eol=eol)
                    got = write(before).splitlines(keepends=True)
                    kept = [line for line in before.splitlines(keepends=True)
                            if "priority" not in line]
                    new = [line.rstrip("\r\n") for line in got if "priority" in line]
                    self.assertEqual(written, new)
                    self.assertEqual(kept, [line for line in got if "priority" not in line])

    def test_set_writes_one_copy(self):
        self.check(lambda t: set_frontmatter_key(t, "priority", "high"), ["priority: high"])

    def test_record_writes_one_copy(self):
        self.check(lambda t: set_frontmatter_record(t, "priority", {"complexity": "high"}),
                   ["priority: {complexity: high}"])

    def test_drop_and_strip_remove_it(self):
        self.check(lambda t: drop_frontmatter_record(t, "priority"), [])
        self.check(lambda t: strip_frontmatter_keys(t, ("priority",)), [])

    def test_set_and_strip_leave_no_later_copy(self):
        before = doc('"priority": a', "other: x", "priority:", "  - b", "'priority': c")
        self.assertEqual(doc("priority: d", "other: x"),
                         set_frontmatter_key(before, "priority", "d"))
        self.assertEqual(doc("other: x"), drop_frontmatter_record(before, "priority"))
        self.assertEqual(doc("title: N", "other: x"),
                         set_frontmatter_title(doc('"title": a', "other: x", "title: b"), "N"))

    def test_a_quoted_record_is_read_not_misnamed(self):
        for spelled in ('"branch"', "'branch'"):
            with self.subTest(spelled=spelled):
                self.assertIsNone(record_defect(doc(f"{spelled}: {{base: a, work: b}}"), "branch"))
        self.assertIsNotNone(record_defect(doc('"Branch": {base: a}'), "branch"))

    def test_hybrid_title_round_trips_beside_a_quoted_slug(self):
        text = doc('"slug": s', "title: T").replace("\nbody", "\n# T\n\nbody")
        stored, title = hybrid_title_split(text)
        self.assertEqual(text, hybrid_title_join(stored, title))

    def test_name_is_replaced_and_dropped_under_any_spelling(self):
        for eol in ("\n", "\r\n"):
            with self.subTest(eol=eol):
                before = doc('"name": old', "description: d", eol=eol)
                self.assertEqual(doc("name: new", "description: d", eol=eol),
                                 with_name(before, "new"))
                self.assertEqual(doc("description: d", eol=eol), _flow_frontmatter(before))


class Readers(unittest.TestCase):
    def test_bench_hooks_knowledge_and_deploy_find_a_quoted_key(self):
        self.assertEqual("n", bench_frontmatter(doc('"name": n'))["name"])
        hooks, _ = parse_frontmatter_hooks(doc('"hooks":', "  Stop:", "    - matcher: x"))
        self.assertIn("Stop", hooks)
        self.assertEqual([{"id": "a"}],
                         _read_mapping_list(doc('"sources":', "  - id: a"), "sources"))
        self.assertEqual("m", split_frontmatter(doc("'model': m"))[0]["model"])
        rule = claude_rule_document(doc('"paths":', "  - src/**"), "r")
        self.assertIn('  - "src/**"', rule)

    def test_lint_flags_an_unscoped_bash_under_a_quoted_key(self):
        for eol in ("\n", "\r\n"):
            with self.subTest(eol=eol), tempfile.TemporaryDirectory() as tmp:
                path = pathlib.Path(tmp) / "command.md"
                path.write_bytes(doc("description: d", '"allowed-tools": Read, Bash', eol=eol).encode())
                text = path.read_text(encoding="utf-8")
                item = {"command": "/front:verb", "path": str(path),
                        "frontmatter": parse_frontmatter(text), "anomalies": [], "hooks": {},
                        "hooksParsed": True, "body": "body\n", "bodyLines": 1}
                self.assertIn("sk-unscoped-bash",
                              {f["code"] for f in lint_command(item, ".claude")})

    def test_the_router_takes_the_exact_union_of_quoted_grants(self):
        for eol in ("\n", "\r\n"):
            with self.subTest(eol=eol), tempfile.TemporaryDirectory() as tmp:
                repo = pathlib.Path(tmp)

                def git(*argv):
                    subprocess.run(["git", "-C", tmp, *argv], check=True, capture_output=True)

                git("init", "-q")
                for flow, head in (("alfa", '"allowed-tools": Read, Bash'),
                                   ("beta", "'allowed-tools': Grep"), ("gama", "other: x")):
                    path = repo / f".claude/commands/bi/{flow}.md"
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(doc("description: Run it.", head, eol=eol).encode())
                git("add", "-A")
                git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "legacy")
                out = io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                    components_main(["migrate", "--target", tmp, "--json"])
                (router,) = json.loads(out.getvalue())["routers"]
                self.assertEqual((["Read", "Bash", "Grep"], []),
                                 (router["grant"], router["conflicts"]))


if __name__ == "__main__":
    unittest.main()
