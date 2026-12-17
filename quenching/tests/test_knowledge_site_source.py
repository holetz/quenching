from __future__ import annotations

import json
import tempfile
import tomllib
import unittest
from pathlib import Path

import _paths  # noqa: F401
from quenching.common.output import shell_line
from quenching.knowledge.nav import build_nav, generate
from quenching.knowledge.site_source import MANIFEST_NAME, site_source_findings, stage_site_source


class SiteSourceTests(unittest.TestCase):
    def test_stages_only_the_allowlist_and_is_checkable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            destination = Path(tmp) / "site-source"
            docs_root = "/docs/"
            glossary_route = docs_root + "glossary"
            (root / "tutorials").mkdir(parents=True)
            (root / "catalog").mkdir()
            (root / "external").mkdir()
            (root / "assets").mkdir()
            (root / "index.md").write_text("# Home\n")
            (root / "glossary.md").write_text("# Terms\n")
            (root / "tutorials" / "index.md").write_text("# Tutorials\n")
            (root / "tutorials" / "guide.md").write_text(
                "# Guide\n\n[private catalogue](../catalog/item.md), [private harness](../CLAUDE.md), "
                "[plugin note](/quenching/references/note.md), "
                "[external note](https://example.test/note), [protocol-relative](//example.test/note), "
                f"[root]({docs_root}), [glossary]({glossary_route}), and [home](index.md).\n\n"
                "```md\n[code](/quenching/references/note.md)\n```\n"
            )
            (root / "tutorials" / "CLAUDE.md").write_text("private harness\n")
            (root / "catalog" / "huge-table.md").write_text("catalogue data\n")
            (root / "external" / "vendor.md").write_text("external fact\n")
            (root / "assets" / "styles.css").write_text("body {}\n")

            payload = stage_site_source(root, destination)

            self.assertEqual(payload["files"], 5)
            self.assertTrue((destination / MANIFEST_NAME).is_file())
            self.assertFalse((destination / "catalog").exists())
            self.assertFalse((destination / "external").exists())
            self.assertFalse((destination / "tutorials" / "CLAUDE.md").exists())
            rendered_guide = (destination / "tutorials" / "guide.md").read_text()
            rendered_prose = rendered_guide.split("```", 1)[0]
            self.assertNotIn("](../catalog", rendered_guide)
            self.assertNotIn("](../CLAUDE", rendered_guide)
            self.assertNotIn("](/quenching", rendered_prose)
            self.assertNotIn("](../external", rendered_guide)
            self.assertIn("private catalogue", rendered_guide)
            self.assertIn("https://example.test/note", rendered_guide)
            self.assertIn("//example.test/note", rendered_guide)
            self.assertIn("[root](../index.md)", rendered_guide)
            self.assertIn("[glossary](../glossary.md)", rendered_guide)
            self.assertIn("[code](/quenching/references/note.md)", rendered_guide)
            self.assertIn("[home](index.md)", rendered_guide)
            checked, findings = site_source_findings(root, destination)
            self.assertFalse(findings, checked)

            (destination / "rogue.md").write_text("must not be read\n")
            _, findings = site_source_findings(root, destination)
            self.assertEqual([finding["code"] for finding in findings], ["site-source-stale"])

    def test_a_copy_staged_by_an_earlier_version_is_stale_until_written_again(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, destination = Path(tmp) / "my docs", Path(tmp) / "site-source"
            root.mkdir()
            (root / "index.md").write_text("# Home\n", encoding="utf-8")
            stage_site_source(root, destination)
            marker = destination / MANIFEST_NAME
            recorded = json.loads(marker.read_text(encoding="utf-8"))
            for version in (1, 2, None):
                with self.subTest(version=version):
                    marker.write_text(json.dumps({**recorded, "version": version}), encoding="utf-8")
                    _, findings = site_source_findings(root, destination)
                    self.assertEqual(["site-source-stale"], [f["code"] for f in findings])
                    self.assertIn(shell_line(["cq", "knowledge", "site-source", root, destination,
                                              "--write"]), findings[0]["message"])
                    stage_site_source(root, destination)
                    self.assertEqual([], site_source_findings(root, destination)[1])

    def _staged(self, body: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            root.mkdir()
            (root / "index.md").write_text(body, encoding="utf-8")
            stage_site_source(root, Path(tmp) / "site-source")
            return (Path(tmp) / "site-source" / "index.md").read_text(encoding="utf-8")

    def test_a_link_example_inside_inline_code_is_published_as_written(self) -> None:
        for body in ("Write `[text](file.md)` here.\n",
                     "Write ``a ` [text](file.md)`` here.\n",
                     "Write `see\n[text](file.md) now` here.\n",
                     "| `[text](file.md)` | cell |\n",
                     "Path `C:\\` then `[text](file.md)`.\n"):
            with self.subTest(body=body):
                self.assertEqual(self._staged(body + "\n[gone](gone.md)\n"), body + "\ngone\n")

    def test_a_real_link_beside_code_is_still_removed(self) -> None:
        for body, expected in (
                ("[`code`](file.md)\n", "`code`\n"),
                ("`[` then [text](file.md)\n", "`[` then text\n"),
                ("A stray ` then [text](file.md)\n", "A stray ` then text\n"),
                ("An escaped \\` then [text](file.md) and `x`\n",
                 "An escaped \\` then text and `x`\n"),
                ("Runs ``a [text](file.md) b`\n", "Runs ``a text b`\n"),
                ("Wrapped `a\nb` [text](file.md) `c`\n", "Wrapped `a\nb` text `c`\n"),
                ("- stray `\n- [text](file.md) `\n", "- stray `\n- text `\n"),
                ("stray `\n\n[text](file.md) `\n", "stray `\n\ntext `\n")):
            with self.subTest(body=body):
                self.assertEqual(self._staged(body), expected)

    def _relinked(self, body: str) -> str:
        """The staged body of ``how-to/deep/page.md`` in a bundle with every kind of target.

        ``@`` stands for the bundle root both ways, so no fixture reads as a citation of a real doc.
        """
        body = body.replace("@", "/docs")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            for name in ("index.md", "glossary.md", "standards/index.md", "standards/rule.md",
                         "standards/my rule.md", "standards/a_(b).md", "standards/ação.md",
                         "how-to/deep/other.md", "assets/a.png", "catalog/table.md"):
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text("# x\n", encoding="utf-8")
            page = root / "how-to" / "deep" / "page.md"
            page.write_text(body, encoding="utf-8")
            stage_site_source(root, Path(tmp) / "site-source")
            self.assertEqual(page.read_text(encoding="utf-8"), body)
            return (Path(tmp) / "site-source/how-to/deep/page.md").read_text(
                encoding="utf-8").replace("/docs", "@")

    def test_an_absolute_link_to_a_published_page_becomes_relative(self) -> None:
        up = "../../"
        for body, expected in (
                ("[x](@/standards/rule.md)", f"[x]({up}standards/rule.md)"),
                ("[x](@/standards/rule.md#a-b)", f"[x]({up}standards/rule.md#a-b)"),
                ("[x](@/standards/rule.md?q=1#a)", f"[x]({up}standards/rule.md?q=1#a)"),
                ('[x](@/standards/rule.md#a "T (1)")', f'[x]({up}standards/rule.md#a "T (1)")'),
                ("[x](@/standards/rule.md\n  'T')", f"[x]({up}standards/rule.md\n  'T')"),
                ("[x](@/standards/my%20rule.md#a)", f"[x]({up}standards/my%20rule.md#a)"),
                ("[x](<@/standards/my rule.md> 'T')", f"[x](<{up}standards/my rule.md> 'T')"),
                ("[x](@/standards/a_(b).md)", f"[x]({up}standards/a_(b).md)"),
                ("[x](@/standards/a%C3%A7%C3%A3o.md)", f"[x]({up}standards/a%C3%A7%C3%A3o.md)"),
                ("[x](@/standards/ação.md)", f"[x]({up}standards/ação.md)"),
                ("[x](@/standards/)", f"[x]({up}standards/index.md)"),
                ("[x](@/standards#a)", f"[x]({up}standards/index.md#a)"),
                ("[x](@/standards/index.md)", f"[x]({up}standards/index.md)"),
                ("[x](@/standards/rule)", f"[x]({up}standards/rule.md)"),
                ("[x](@/)", f"[x]({up}index.md)"),
                ("[x](@/how-to/deep/other.md)", "[x](other.md)"),
                ("![x](@/assets/a.png 'T')", f"![x]({up}assets/a.png 'T')"),
                ("[![x](@/assets/a.png)](@/glossary.md)",
                 f"[![x]({up}assets/a.png)]({up}glossary.md)"),
                ("[a [b] `]` c\nd](@/glossary.md)", f"[a [b] `]` c\nd]({up}glossary.md)"),
                ("[x][r]\n\n[r]: @/standards/rule.md#a 'T'",
                 f"[x][r]\n\n[r]: {up}standards/rule.md#a 'T'"),
                ("> [r]: <@/standards/my rule.md>", f"> [r]: <{up}standards/my rule.md>"),
                ('<a title="a > b" href="@/standards/rule.md#a">x</a>',
                 f'<a title="a > b" href="{up}standards/rule.md#a">x</a>'),
                ("<img src='@/assets/a.png'><a href=@/standards/>x</a>",
                 f"<img src='{up}assets/a.png'><a href={up}standards/index.md>x</a>")):
            with self.subTest(body=body):
                self.assertEqual(self._relinked(body + "\n"), expected + "\n")

    def test_prose_indented_inside_a_container_is_relinked(self) -> None:
        for opener in ("- item", "1. item", "!!! note", '=== "Tab"', "??? note", "[^1]: note",
                       "Term\n:   text"):
            with self.subTest(opener=opener):
                self.assertEqual(
                    self._relinked(f"{opener}\n\n    [x](@/glossary.md)\n"),
                    f"{opener}\n\n    [x](../../glossary.md)\n")

    def test_an_absolute_link_in_code_is_published_as_written(self) -> None:
        link = "[x](@/glossary.md)"
        for body in (f"```md\n{link}\n```\n", f"~~~\n{link}\n~~~\n", f"`{link}`\n",
                     f"`` ` {link}``\n", '`<a href="@/glossary.md">`\n',
                     f"    {link}\n", f"\t{link}\n\n    {link}\n", f"Title\n=====\n\n    {link}\n",
                     f"- item\n\n        {link}\n", f"- item\n\nprose\n\n    - {link}\n",
                     f"<pre>\n{link}\n\n<a href='@/glossary.md'>x</a>\n</pre>\n",
                     f"\\{link}\n", "[x\\](@/glossary.md)\n"):
            with self.subTest(body=body):
                self.assertEqual(self._relinked(body + f"\nprose {link}\n"),
                                 body + "\nprose [x](../../glossary.md)\n")

    def test_code_inside_a_container_is_published_as_written(self) -> None:
        link = "[x](@/glossary.md)"
        for body in (f"- ```md\n  {link}\n  ```\n", f"1. ```md\n   {link}\n   ```\n",
                     f"- ```md\n\n  {link}\n\n  ```\n",
                     f"> ~~~\n> {link}\n> ~~~\n", f"> ```md\n> {link}\n>\n> {link}\n> ```\n",
                     f">     {link}\n", f"> text\n>\n>     {link}\n",
                     f"# Title\n    {link}\n", f"***\n    {link}\n", f"text\n\n---\n    {link}\n",
                     f"Title\n===\n    {link}\n", f"- item\n# Title\n    {link}\n",
                     f"<div><pre>{link}</pre></div>\n",
                     f'<div class="a">\n<pre>\n{link}\n\n{link}\n</pre>\n</div>\n'):
            with self.subTest(body=body):
                self.assertEqual(self._relinked(body + f"\nprose {link}\n"),
                                 body + "\nprose [x](../../glossary.md)\n")

    def test_prose_beside_code_is_relinked(self) -> None:
        link, relative = "[x](@/glossary.md)", "[x](../../glossary.md)"
        for body in ("<pre>x</pre> {}\n", "<pre>\nx\n</pre> {}\n", "> {}\n", "> text\n>     {}\n",
                     "> text\nlazy\n>     {}\n",
                     "> - item\n>\n>     {}\n", "# {}\n", "- item\n\n  # Title\n\n    {}\n",
                     "- ```md\n  x\n  ```\n- {}\n", "> ~~~\n\n{}\n", "- ```md\n\n{}\n"):
            with self.subTest(body=body):
                self.assertEqual(self._relinked(body.format(link)), body.format(relative))

    def test_a_link_out_of_the_published_tree_keeps_its_rule(self) -> None:
        for body, expected in (
                ("[x](@/catalog/table.md)", "x"),
                ("[x](@ify/page.md)", "x"),
                ('[x](@/catalog/a_(b).md "T (1)") y', "x y"),
                ('[x](@/catalog/t.md "T ( 1") y', "x y"),
                ('[x](../../catalog/t.md "ok :(") y', "x y"),
                ("[x](@/catalog/t.md 'a (b') y", "x y"),
                ("<pre>x</pre> [x](@/catalog/t.md)", "<pre>x</pre> x"),
                ('<pre>x</pre> [x](../../catalog/t.md "ok :(")', "<pre>x</pre> x"),
                ("[r]: @/catalog/table.md", "[r]: @/catalog/table.md"),
                ('<a href="@/catalog/table.md">x</a>', '<a href="@/catalog/table.md">x</a>'),
                ("[x](https://example.test@/glossary.md)",
                 "[x](https://example.test@/glossary.md)"),
                ("[x](/@/glossary.md)", "[x](/@/glossary.md)"),
                ("[x](../../standards/my%20rule.md)", "[x](../../standards/my%20rule.md)")):
            with self.subTest(body=body):
                self.assertEqual(self._relinked(body + "\n"), expected + "\n")

    def test_source_changes_require_a_new_stage_and_stage_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            destination = Path(tmp) / "site-source"
            root.mkdir()
            (root / "index.md").write_text("# Home\n")
            stage_site_source(root, destination)
            before = (destination / MANIFEST_NAME).read_bytes()
            stage_site_source(root, destination)
            self.assertEqual(before, (destination / MANIFEST_NAME).read_bytes())

            (root / "index.md").write_text("# Changed\n")
            _, findings = site_source_findings(root, destination)
            self.assertEqual({finding["code"] for finding in findings}, {"site-source-stale"})

    def test_refuses_to_replace_an_unowned_destination(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "docs"
            destination = Path(tmp) / "site-source"
            root.mkdir()
            destination.mkdir()
            with self.assertRaises(ValueError):
                stage_site_source(root, destination)


class SiteNavTests(unittest.TestCase):
    def test_nav_uses_the_same_allowlist_as_the_staged_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for home in ("tutorials", "catalog", "external", "scratch"):
                (root / home).mkdir()
                (root / home / "index.md").write_text(f"# {home}\n")
            (root / "index.md").write_text("# Home\n")
            (root / "glossary.md").write_text("# Glossary\n")

            nav = build_nav(str(root))
            rendered_paths = repr(nav)
            self.assertIn("tutorials/index.md", rendered_paths)
            self.assertIn("glossary.md", rendered_paths)
            self.assertNotIn("catalog/index.md", rendered_paths)
            self.assertNotIn("external/index.md", rendered_paths)
            self.assertNotIn("scratch/index.md", rendered_paths)

    def test_nav_skips_private_dirs_and_files_like_the_staged_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "index.md").write_text("# Home\n")
            (root / "standards" / "_drafts").mkdir(parents=True)
            (root / "standards" / "index.md").write_text("# standards\n")
            (root / "standards" / "guide.md").write_text("# guide\n")
            (root / "standards" / "_drafts" / "wip.md").write_text("# rascunho privado\n")
            (root / "standards" / "_scratch.md").write_text("# scratch\n")

            rendered_paths = repr(build_nav(str(root)))
            self.assertIn("standards/guide.md", rendered_paths)
            self.assertNotIn("_drafts", rendered_paths)
            self.assertNotIn("_scratch.md", rendered_paths)

    def test_titles_with_quotes_and_backslashes_stay_valid_toml_and_idempotent(self) -> None:
        for title in ('Guia "avançado"', "Pasta C:\\dados", 'Mix \\"x\\" fim'):
            with self.subTest(title=title), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "how-to").mkdir()
                (root / "how-to" / "index.md").write_text(f"---\ntitle: {title}\n---\n# x\n",
                                                          encoding="utf-8")
                (root / "index.md").write_text("# Home\n")
                config = root / "zensical.toml"
                config.write_text("[project]\nnav = []\n")

                _, first = generate(str(root), str(config))
                self.assertIn(title.replace("\\", "\\\\").replace('"', '\\"'), first)
                loaded = tomllib.loads(first)["project"]["nav"]
                self.assertEqual(list(loaded[1])[0], title)
                config.write_text(first)
                current, second = generate(str(root), str(config))
                self.assertEqual(current, second)


if __name__ == "__main__":
    unittest.main()
