"""The open choices of a spec (spec 3363): which lines of `## Open Decisions` still wait, and where `list` says them."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_backends as canonical
from test_specs_notes import Store
from quenching.specs.backends.git import GitBackend
from quenching.specs.parse.sections import open_decisions, parse_sections

BODY = """## Open Decisions

- Which format does the export use: one file or
  one per month? Contact someone@example.com.
- none — nothing else is open
- decision: the name stays
- ~~dropped~~

A paragraph that leaves a second choice.
<!-- a comment -->

```
- not an item
```
"""


class Items(unittest.TestCase):
    def test_only_what_still_waits_is_an_item(self):
        self.assertEqual(["Which format does the export use: one file or one per month? Contact someone@example.com.",
                          "A paragraph that leaves a second choice."], open_decisions(parse_sections(BODY)))

    def test_an_explicit_none_or_an_absent_section_has_no_item(self):
        self.assertEqual([], open_decisions(parse_sections("## Open Decisions\n\n- none — all settled\n")))
        self.assertEqual([], open_decisions(parse_sections("## Problem\n\nx\n")))


class Listed(Store):
    def test_the_full_row_of_an_open_spec_carries_them_without_addresses(self):
        backend = GitBackend(self.a)
        doc = canonical._case_doc("Three")
        doc += "\n" + BODY if "## Open Decisions" not in doc else ""
        if "- Which format" not in doc:
            start = doc.index("## Open Decisions")
            end = doc.find("\n## ", start + 3)
            doc = doc[:start] + BODY + (doc[end:] if end >= 0 else "")
        ident = backend.create_spec("plans", doc).rsplit("/", 1)[1].split(".")[0]
        backend.push()
        code, got = self.run_cli(self.a, "list", "--full", "--json")
        self.assertEqual(0, code, got)
        rows = {str(r["id"]): r for r in got["specs"]}
        self.assertIn("<e-mail>", rows[ident]["openDecisions"][0])
        self.assertEqual(2, len(rows[ident]["openDecisions"]))
        self.assertNotIn("openDecisions", rows["1"])


if __name__ == "__main__":
    unittest.main()
