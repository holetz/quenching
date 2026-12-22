"""The glossary's abbreviation snippet is deterministic, source-addressed and gateable.

The route half of this module's subject is gone: the bundle root became `docs_dir`, so the
canonical glossary publishes itself and there is no derived page to keep in step. The tests for
`render_route`, `rewrite_link` and the publication-map decision went with the code they proved —
removed, not skipped, per `standards/workflows/retiring-a-standard.md`. What remains is the one
projection that is a real derivation rather than a copy.
"""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401
from quenching.knowledge import cli as knowledge_cli
from quenching.knowledge.projection import (
    parse_glossary,
    projection_findings,
    render_abbreviations,
    write_projection,
)


class GlossaryProjection(unittest.TestCase):
    def test_parser_reads_only_terms_and_wrapped_definitions(self):
        entries = parse_glossary("""# Glossary

Prose — not an entry.

## Terms

- [**ASRC**](standards/loss.md) — expected loss stage
  with a wrapped definition.
- **Local term** — a local meaning

## How to enrich

- **Prose** — not a term.
""")
        self.assertEqual([entry.term for entry in entries], ["ASRC", "Local term"])
        self.assertEqual(entries[0].definition, "expected loss stage with a wrapped definition.")

    def test_em_dashes_inside_the_definition_or_a_label_do_not_move_the_delimiter(self):
        entries = parse_glossary("""## Terms

- **Spec** — A unit of work — written in prose.
- **Plan — Act** — two words — one entry
- [Go — Stop](a.md) — halt — now
""")
        self.assertEqual(
            [(e.term, e.definition) for e in entries],
            [
                ("Spec", "A unit of work — written in prose."),
                ("Plan — Act", "two words — one entry"),
                ("Go — Stop", "halt — now"),
            ],
        )

    def test_snippet_is_addressed_to_the_source_it_was_derived_from(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "glossary.md"
            source.write_text("## Terms\n\n- **ASRC** — expected loss stage\n", encoding="utf-8")
            snippet = render_abbreviations(source, parse_glossary(source.read_text(encoding="utf-8")))
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            self.assertIn(f"source_sha256: {digest}", snippet)
            self.assertIn("*[ASRC]: expected loss stage", snippet)

    def test_a_definition_keeps_a_link_label_and_drops_its_target(self):
        # An abbr definition renders inside a tooltip attribute; markdown syntax would show up
        # there literally.
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "glossary.md"
            source.write_text("## Terms\n\n- **Probe** — the pass [align](standards/a.md) runs\n", encoding="utf-8")
            snippet = render_abbreviations(source, parse_glossary(source.read_text(encoding="utf-8")))
            self.assertIn("*[Probe]: the pass align runs", snippet)
            self.assertNotIn("standards/a.md", snippet)

    def test_title_cased_term_gains_running_prose_variant(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "glossary.md"
            source.write_text(
                "## Terms\n\n"
                "- **ASRC** — an acronym\n"
                "- **Derived stage** — computed, never written\n"
                "- **Probe** — the verifier pass\n"
                "- **probe** — a distinct lowercase entry\n",
                encoding="utf-8",
            )
            snippet = render_abbreviations(source, parse_glossary(source.read_text(encoding="utf-8")))
            self.assertIn("*[Derived stage]: computed, never written", snippet)
            self.assertIn("*[derived stage]: computed, never written", snippet)
            # An acronym keeps its exact form only.
            self.assertNotIn("*[aSRC]:", snippet)
            self.assertNotIn("*[asrc]:", snippet)
            # A lowercase form another entry claims is never shadowed by a variant.
            self.assertEqual(snippet.count("*[probe]:"), 1)
            self.assertIn("*[probe]: a distinct lowercase entry", snippet)

    def test_punctuation_term_is_declared_unabbreviatable_rather_than_emitted_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "glossary.md"
            source.write_text("## Terms\n\n- [**`[P]` marker**](standards/task.md) — opt-in marker\n", encoding="utf-8")
            snippet = render_abbreviations(source, parse_glossary(source.read_text(encoding="utf-8")))
            self.assertIn("explicit glossary abbr fallback", snippet)
            self.assertNotIn("*[[P] marker]:", snippet)

    def test_write_then_check_is_idempotent_to_the_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            (root / "assets").mkdir(parents=True)
            source = root / "glossary.md"
            source.write_text("---\ntype: concept\n---\n\n## Terms\n\n- **ASRC** — expected loss\n", encoding="utf-8")
            payload = write_projection(root)
            checked, findings = projection_findings(root)
            self.assertFalse(findings, checked)
            self.assertEqual(checked["terms"], 1)
            snippet = root / "assets" / "glossary-abbreviations.txt"
            before = snippet.read_bytes()
            write_projection(root)
            self.assertEqual(before, snippet.read_bytes())
            self.assertEqual(payload["snippet"], str(snippet))

    def test_a_snippet_left_behind_by_an_older_glossary_is_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            root.mkdir(parents=True)
            source = root / "glossary.md"
            source.write_text("## Terms\n\n- **ASRC** — expected loss stage\n", encoding="utf-8")
            write_projection(root)
            source.write_text("## Terms\n\n- **ASRC** — changed definition\n", encoding="utf-8")
            _, findings = projection_findings(root)
            self.assertEqual({f["code"] for f in findings}, {"glossary-snippet-stale"})

    def test_code_spans_keep_their_glob_and_underscores(self):
        body = """## Terms

- **Client projection** — built from `quenching/agents/*.md` and `test_x.py`, in **bold**.
"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "glossary.md"
            source.write_text(body, encoding="utf-8")
            text = render_abbreviations(source, parse_glossary(body))
        self.assertIn("quenching/agents/*.md", text)
        self.assertIn("test_x.py", text)
        self.assertIn("in bold.", text)

    def test_an_absent_glossary_is_not_a_finding(self):
        # A bundle may legitimately carry no vocabulary yet; inventing one is not this module's
        # business, and reporting its absence would make every young bundle red.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            root.mkdir(parents=True)
            payload, findings = projection_findings(root)
            self.assertFalse(findings)
            self.assertEqual(write_projection(root)["skipped"],
                             "canonical glossary is absent or empty")


class ValidateSeesTheSnippet(unittest.TestCase):
    def _validate(self, root: Path) -> dict[str, str]:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            knowledge_cli.main(["validate", "--root", str(root), "docs", "--json"])
        return {f["code"]: f["message"] for f in json.loads(output.getvalue())}

    def _bundle(self, tmp: str) -> Path:
        source = Path(tmp) / "docs" / "glossary.md"
        source.parent.mkdir()
        source.write_text("## Terms\n\n- **ASRC** — expected loss stage\n", encoding="utf-8")
        return source

    def test_a_stale_snippet_is_reported_with_the_command_that_regenerates_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self._bundle(tmp)
            write_projection(source.parent)
            self.assertNotIn("glossary-snippet-stale", self._validate(Path(tmp)))
            source.write_text("## Terms\n\n- **ASRC** — changed\n", encoding="utf-8")
            message = self._validate(Path(tmp))["glossary-snippet-stale"]
            self.assertIn("`cq knowledge project docs --write`", message)

    def test_a_bundle_that_never_generated_the_snippet_gets_no_snippet_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._bundle(tmp)
            codes = self._validate(Path(tmp))
            self.assertFalse([code for code in codes if code.startswith("glossary-snippet")])

    def test_a_crlf_checkout_of_a_current_snippet_is_not_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self._bundle(tmp)
            write_projection(source.parent)
            snippet = source.parent / "assets" / "glossary-abbreviations.txt"
            for path in (source, snippet):
                path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
            self.assertNotIn("glossary-snippet-stale", self._validate(Path(tmp)))

    def test_the_skeleton_snippet_counts_as_never_generated(self):
        skeleton = (Path(__file__).resolve().parents[1]
                    / "assets/knowledge/assets/glossary-abbreviations.txt").read_bytes()
        for payload in (skeleton, skeleton.replace(b"\n", b"\r\n")):
            with tempfile.TemporaryDirectory() as tmp:
                source = self._bundle(tmp)
                snippet = source.parent / "assets" / "glossary-abbreviations.txt"
                snippet.parent.mkdir()
                snippet.write_bytes(payload)
                self.assertNotIn("glossary-snippet-stale", self._validate(Path(tmp)))
                _, findings = projection_findings(source.parent)
                self.assertEqual([f["code"] for f in findings], ["glossary-snippet-stale"])

    def test_a_snippet_generated_over_no_terms_and_left_behind_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self._bundle(tmp)
            source.write_text("## Terms\n", encoding="utf-8")
            write_projection(source.parent)
            source.write_text("## Terms\n\n- **ASRC** — added later\n", encoding="utf-8")
            self.assertIn("glossary-snippet-stale", self._validate(Path(tmp)))

    def test_a_file_that_is_not_utf8_is_unreadable_and_the_report_still_comes_out(self):
        for name in ("glossary.md", "assets/glossary-abbreviations.txt"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                source = self._bundle(tmp)
                write_projection(source.parent)
                with (source.parent / name).open("ab") as handle:
                    handle.write(b"\xe7")
                codes = self._validate(Path(tmp))
                self.assertIn("unreadable", codes)
                self.assertNotIn("glossary-snippet-stale", codes)

    def test_only_the_digest_differing_over_no_terms_is_not_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self._bundle(tmp)
            source.write_text("## Terms\n", encoding="utf-8")
            write_projection(source.parent)
            source.write_text("## Terms\n\nStill none.\n", encoding="utf-8")
            self.assertNotIn("glossary-snippet-stale", self._validate(Path(tmp)))

    def test_removing_every_term_leaves_a_stale_snippet(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = self._bundle(tmp)
            write_projection(source.parent)
            source.write_text("## Terms\n", encoding="utf-8")
            self.assertIn("glossary-snippet-stale", self._validate(Path(tmp)))


if __name__ == "__main__":
    unittest.main()
