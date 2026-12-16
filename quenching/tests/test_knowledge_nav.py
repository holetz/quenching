from __future__ import annotations

import contextlib
import io
import json
import tempfile
import tomllib
import unittest
from pathlib import Path

import _paths  # noqa: F401
from quenching.knowledge import cli as knowledge_cli
from quenching.knowledge.nav import NavUnclosedError, generate, kept_titles, replace_nav


CONFIG = """[project]
site_name = "Docs"
nav = [
  "index.md",
  { "Intervalos [0, 1)" = [
    "how-to/index.md",
  ] },
]
theme = "x" # [not a bracket that counts
"""


class ReplaceNavTests(unittest.TestCase):
    def test_brackets_inside_strings_and_comments_do_not_count(self) -> None:
        block = 'nav = [\n  "index.md",\n]'
        out = replace_nav(CONFIG, block)
        self.assertEqual(
            out,
            '[project]\nsite_name = "Docs"\n' + block + '\n'
            'theme = "x" # [not a bracket that counts\n',
        )

    def test_literal_string_and_escaped_quote_are_skipped(self) -> None:
        config = "nav = [\n  { 'a [' = [\n    \"b\\\" [/index.md\",\n  ] },\n]\nrest = 1\n"
        self.assertEqual(replace_nav(config, "nav = []"), "nav = []\nrest = 1\n")

    def test_an_unclosed_nav_array_raises(self) -> None:
        config = '[project]\nnav = [\n  "index.md",\n'
        with self.assertRaises(NavUnclosedError):
            replace_nav(config, 'nav = [\n  "index.md",\n]')

    def test_kept_titles_keeps_a_bracketed_title(self) -> None:
        self.assertEqual(kept_titles(CONFIG), {"how-to": "Intervalos [0, 1)"})

    def test_a_new_page_under_a_bracketed_title_reaches_the_nav(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            (root / "how-to").mkdir(parents=True)
            (root / "index.md").write_text("# Home\n")
            (root / "how-to" / "index.md").write_text("# Intervalos [0, 1)\n")
            config = Path(tmp) / "zensical.toml"
            config.write_text('[project]\nnav = [\n]\n')
            current, desired = generate(str(root), str(config))
            config.write_text(desired)
            self.assertIn('{ "Intervalos [0, 1)" = [', desired)

            (root / "how-to" / "new.md").write_text("# New\n")
            current, desired = generate(str(root), str(config))
            self.assertNotEqual(current, desired)
            self.assertIn('"how-to/new.md",', desired)
            config.write_text(desired)
            current, desired = generate(str(root), str(config))
            self.assertEqual(current, desired)


class NavVerbKeepsHandWrittenTextTests(unittest.TestCase):
    """Through `cq knowledge nav` itself: what a person wrote survives or is refused, never lost."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / "zensical.toml"
        for path, text in {"index.md": "# Home\n", "how-to/index.md": "# Guias\n",
                           "how-to/boleto.md": "# Boleto\n", "how-to/ci-cd/deploy.md": "# Deploy\n",
                           }.items():
            page = self.root / "docs" / path
            page.parent.mkdir(parents=True, exist_ok=True)
            page.write_text(text, encoding="utf-8")

    def run_nav(self, mode: str) -> tuple[int, dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = knowledge_cli.main(["nav", "--root", str(self.root), mode, "--json"])
        return code, json.loads(out.getvalue())

    def written(self, config: str) -> list:
        """`--write` over `config`, proved idempotent; returns the nav it left."""
        self.config.write_text(config, encoding="utf-8")
        code, payload = self.run_nav("--write")
        self.assertEqual(code, 0, payload)
        self.assertEqual(self.run_nav("--check")[0], 0)
        return tomllib.loads(self.config.read_text(encoding="utf-8"))["project"]["nav"]

    def refused(self, config: str, code: str) -> dict:
        self.config.write_text(config, encoding="utf-8")
        before = self.config.read_bytes()
        for mode in ("--check", "--write"):
            exit_code, payload = self.run_nav(mode)
            self.assertEqual((exit_code, payload.get("code")), (2, code), payload)
            self.assertEqual(self.config.read_bytes(), before)
        return payload

    def test_page_titles_survive_by_path(self) -> None:
        nav = self.written('[project]\nnav = [\n  { "In\\u00edcio" = "index.md" },\n'
                           '  { "Boleto \\"em\\" 5 minutos" = "how-to/boleto.md" },\n]\n')
        self.assertEqual(nav, [{"In\u00edcio": "index.md"}, {"Guias": [
            "how-to/index.md", {'Boleto "em" 5 minutos': "how-to/boleto.md"},
            {"Ci Cd": ["how-to/ci-cd/deploy.md"]}]}])

    def test_a_section_title_survives_without_an_opening_index(self) -> None:
        nav = self.written('[project]\nnav = [\n  { "Receitas" = [\n    "how-to/boleto.md",\n'
                           '    { "CI/CD" = [ "how-to/ci-cd/deploy.md" ] },\n  ] },\n]\n')
        self.assertEqual(nav[1], {"Receitas": ["how-to/index.md", "how-to/boleto.md",
                                               {"CI/CD": ["how-to/ci-cd/deploy.md"]}]})

    def test_a_section_that_gains_an_index_takes_its_h1_once_its_title_is_replaced(self) -> None:
        index = self.root / "docs/how-to/index.md"
        text = index.read_text(encoding="utf-8")
        index.unlink()
        self.assertEqual(list(self.written("[project]\nnav = []\n")[1]), ["How To"])
        generated = self.config.read_text(encoding="utf-8")
        index.write_text(text, encoding="utf-8")
        self.assertEqual(list(self.written(generated)[1]), ["How To"])
        edited = self.config.read_text(encoding="utf-8").replace('"How To"', '"Guias"').replace(
            '"how-to/boleto.md"', '{ "Boleto em 5 minutos" = "how-to/boleto.md" }')
        self.assertEqual(self.written(edited)[1], {"Guias": [
            "how-to/index.md", {"Boleto em 5 minutos": "how-to/boleto.md"},
            {"Ci Cd": ["how-to/ci-cd/deploy.md"]}]})

    def test_text_with_no_place_in_the_list_is_refused_by_line(self) -> None:
        for entry in ('{ "Blog" = "https://blog.example" },', '"https://blog.example/post.md",',
                      '# falta o guia de estorno', '"index.md", # capa',
                      '{ "Estorno" = "how-to/estorno.md" },', '{ "Vazia" = [] },',
                      '{ "Mista" = [ "index.md", "how-to/boleto.md" ] },',
                      '{ "Guias" = [ "how-to/index.md" ] }, { "Extras" = [ "how-to/boleto.md" ] },'):
            with self.subTest(entry=entry):
                payload = self.refused(f'[project]\nnav = [\n  "index.md",\n  {entry}\n]\n',
                                       "nav-would-lose-text")
                self.assertEqual(payload["lines"], [{"line": 4, "text": entry}])
                self.assertIn(f"line 4: {entry}", payload["message"])

    def test_a_comment_on_the_closing_line_is_refused(self) -> None:
        self.refused('[project]\nnav = [\n  "index.md",\n] # fim\n', "nav-would-lose-text")

    def test_a_nav_that_loses_no_text_is_still_regenerated(self) -> None:
        for body in ('"index.md", "how-to/gone.md", "catalog/raw.md"', '"index.md" "how-to/index.md"',
                     '{ "Ci Cd" = [ "how-to/ci-cd/deploy.md" ] }', '#\n', ""):
            with self.subTest(body=body):
                self.assertEqual(self.written(f"[project]\nnav = [\n{body}\n]\n")[1]["Guias"][0],
                                 "how-to/index.md")

    def test_the_title_of_a_removed_folder_is_dropped_and_reported(self) -> None:
        self.config.write_text('[project]\nnav = [\n  { "Vision" = [ "vision/index.md" ] },\n]\n')
        code, payload = self.run_nav("--write")
        self.assertEqual((code, payload["dropped"]), (0, ["Vision"]))

    def test_a_folder_named_title_is_kept_when_the_section_index_says_otherwise(self) -> None:
        nav = self.written('[project]\nnav = [\n  { "How To" = [ "how-to/boleto.md" ] },\n]\n')
        self.assertEqual(list(nav[1]), ["How To"])

    def test_a_folder_named_title_of_a_removed_folder_is_reported_in_text_and_json(self) -> None:
        config = '[project]\nnav = [\n  { "Runbooks" = [ "how-to/runbooks/a.md" ] },\n]\n'
        for mode, code in (("--check", 1), ("--write", 0)):
            with self.subTest(mode=mode):
                self.config.write_text(config, encoding="utf-8")
                exit_code, payload = self.run_nav(mode)
                self.assertEqual((exit_code, payload["dropped"]), (code, ["Runbooks"]))
                self.config.write_text(config, encoding="utf-8")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    knowledge_cli.main(["nav", "--root", str(self.root), mode])
                self.assertIn("Runbooks", out.getvalue())

    def test_an_absent_nav_is_a_finding_and_write_inserts_it(self) -> None:
        config = ('[project] # site\n  site_name = "Docs"\n\n[project.theme]\n  nav = [ "other" ]\n')
        self.config.write_text(config, encoding="utf-8")
        code, payload = self.run_nav("--check")
        self.assertEqual((code, payload["findings"][0]["code"]), (1, "site-nav-absent"))
        nav = self.written(config)
        self.assertEqual(nav[0], "index.md")
        after = self.config.read_text(encoding="utf-8")
        start, end = after.index("  nav = [\n"), after.index("  site_name")
        self.assertEqual(after[:start] + after[end:], config)

    def test_an_absent_nav_with_no_safe_place_is_refused(self) -> None:
        for config in ('site_name = "Docs"\n', '[project]\nnav = "index.md"\n', "[project]\nbroken\n"):
            with self.subTest(config=config):
                self.refused(config, "nav-absent")


if __name__ == "__main__":
    unittest.main()
