"""The shipped prose names the bundle `/docs/` and its homes by their current names."""
from __future__ import annotations

import pathlib
import re
import unittest
from collections import Counter

SURFACE = pathlib.Path(__file__).resolve().parents[1]
REFERENCES = SURFACE / "references"
FOLDER = re.compile(r"(?<![\w-])(?:knowledge|reference|explanation)/")
# Another path, or no path: the bundle skeleton the deploy ships, and prose alternatives.
NOT_THE_BUNDLE = re.compile(r"assets/knowledge/|\breference/(?:variant|iconic)\b")
# file -> (occurrences, why the name stays)
KEPT = {
    "references/components-align/align.md": (1, "older registry path the tool still reads"),
    "references/components-command-new/taxonomy.md": (1, "older registry path the tool still reads"),
    "references/knowledge-align/conformance.md": (5, "the retired names the validator reports"),
    "references/knowledge-align/migration.md": (15, "the retired names a migration starts from"),
    "references/knowledge-align/taxonomy.md": (3, "the retired names, cited as retired"),
    "references/specs-develop/report-mold.md": (1, "a command path, not a bundle folder"),
    "references/specs-execute/execution-delegation.md": (1, "the roots `specs estimate` tests"),
    "skills/quenching-components/references/components-command-eval/evaluation.md":
        (3, "command and eval paths, not a bundle folder"),
}

REMEDY = """
A shipped text gained or lost `knowledge/`, `reference/` or `explanation/`. Where it means the
bundle or one of its homes, write the current name: `/docs/`, `concepts/`, `external/` (or
`project/` on the site), `documentation/`. Where the old name is meant, update the file's count and
its reason in `KEPT`, in this test."""


class RetiredHomeNames(unittest.TestCase):
    maxDiff = None

    def test_a_retired_folder_name_stays_only_where_it_is_cited_on_purpose(self) -> None:
        found: Counter[str] = Counter()
        for root in (REFERENCES, SURFACE / "skills"):
            for path in root.rglob("*.md"):
                text = NOT_THE_BUNDLE.sub("", path.read_text(encoding="utf-8"))
                count = len(FOLDER.findall(text))
                if count:
                    found[path.relative_to(SURFACE).as_posix()] = count
        self.assertEqual({name: count for name, (count, _) in KEPT.items()}, dict(found), REMEDY)

    def test_the_exact_lookup_of_the_import_searches_the_bundle(self) -> None:
        text = (REFERENCES / "knowledge-import/sources.md").read_text(encoding="utf-8")
        self.assertEqual(["docs/"], re.findall(r"grep -rn 'source_uri: <[^>]*>' (\S+?)`", text))


if __name__ == "__main__":
    unittest.main()
