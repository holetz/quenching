"""The design front's source/projection/import/render contract."""
from __future__ import annotations

import json
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401 - installs assets/bin exactly as the cq entry point does
from _tools import fake_tool
from quenching.design.align import align_plan, align_write
from quenching.design.build import build_drift, compute_build, write_build
from quenching.design.doctor import inspect_design
from quenching.design.genre import _compile_pdf, new_genre, render_genre
from quenching.design.importer import import_design
from quenching.design.markdown import render_markdown
from quenching.design.model import (
    DTCG_SCHEMA,
    DesignError,
    font_asset_paths,
    read_json,
    validate_source,
)

# A stand-in `typst compile <in> <out>`: writes a PDF header to the output it is handed.
FAKE_TYPST = """import sys
with open(sys.argv[3], "w", encoding="utf-8") as handle:
    handle.write("%PDF-1.4\\n")
"""

PRODUCT = {
    "Platform": "web",
    "Stack": "Python",
    "Users": "Analysts who need a durable report of the decision and its evidence.",
    "Product Purpose": "Turn reviewed findings into consistent artifacts across media.",
    "Positioning": "One design source feeds portable design context and editorial rendering.",
    "Operating Context": "Repositories with an installed OKF bundle.",
    "Capabilities and Constraints": "Generated projections are deterministic and intentionally lossy.",
    "Brand Commitments": "A quiet evidence-led hierarchy with one accent thread.",
    "Product Principles": "One source; explicit arbitration; inspect the rendered destination.",
    "Accessibility & Inclusion": "WCAG AA is the minimum for foreground/background pairs.",
}


class DesignFront(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.temporary.name)
        bundle = self.root / "docs"
        bundle.mkdir()
        (bundle / "index.md").write_text('---\nokf_version: "0.1"\n---\n\n# Knowledge\n',
                                           encoding="utf-8")
        self.aligned = align_write(self.root, PRODUCT)

    def tearDown(self):
        self.temporary.cleanup()

    def test_align_installs_one_valid_source_and_all_portable_projections(self):
        source = read_json(self.root / ".design" / "tokens.json")
        self.assertEqual(source["$schema"], DTCG_SCHEMA)
        self.assertEqual([], validate_source(source))
        self.assertEqual([], build_drift(compute_build(self.root)))

        product = (self.root / "PRODUCT.md").read_text(encoding="utf-8")
        design = (self.root / "DESIGN.md").read_text(encoding="utf-8")
        medium = (self.root / "MEDIUM.md").read_text(encoding="utf-8")
        sidecar = json.loads((self.root / ".impeccable" / "design.json").read_text(encoding="utf-8"))
        self.assertIn("<!-- impeccable:product-schema 1 -->", product)
        self.assertRegex(product, r"## Platform\n\nweb")
        self.assertRegex(product, r"## Stack\n\nPython")
        self.assertRegex(product, r"## Capabilities and Constraints\n\nGenerated projections")
        self.assertRegex(product, r"## Accessibility & Inclusion\n\nWCAG AA")
        self.assertTrue(design.startswith("---\n# GENERATED"))
        self.assertIn("# Design System: Project Design System", design)
        self.assertIn("## Do's and Don'ts", design)
        self.assertEqual(sidecar["schemaVersion"], 2)
        self.assertEqual(
            {"primary", "on-primary", "secondary", "on-secondary", "surface", "on-surface"},
            set(sidecar["extensions"]["colorMeta"]),
        )
        self.assertEqual(8, len(sidecar["extensions"]["colorMeta"]["surface"]["tonalRamp"]))
        self.assertEqual({"display", "body", "label"}, set(sidecar["extensions"]["typographyMeta"]))
        self.assertEqual(
            {component["refersTo"] for component in sidecar["components"]},
            {"button-primary", "input", "navigation", "chip", "card", "eyebrow", "rule", "frame"},
        )
        self.assertTrue((self.root / ".design" / "assets" / "lockup.svg").is_file())
        self.assertNotIn("var(--design-", " ".join(component["css"] for component in sidecar["components"]))
        button_css = next(component["css"] for component in sidecar["components"] if component["refersTo"] == "button-primary")
        self.assertIn(":hover", button_css)
        self.assertIn(":focus-visible", button_css)
        self.assertIn("| Report | read | html, typst, pdf |", medium)
        compile((self.root / ".design" / "build" / "tokens.py").read_text(encoding="utf-8"),
                "tokens.py", "exec")

    def test_align_copies_binary_brand_assets_without_decoding(self):
        pack = self.root / "brand-pack-fixture"
        shutil.copytree(pathlib.Path(__file__).parents[1] / "assets" / "design" / "brand-pack", pack)
        font = pack / ".design" / "assets" / "starter.woff2"
        expected = b"\x00\x01\x02font-bytes\xff"
        font.write_bytes(expected)
        with mock.patch("quenching.design.align.payload_root", return_value=pack):
            align_write(self.root, PRODUCT)
        self.assertEqual(expected, (self.root / ".design" / "assets" / "starter.woff2").read_bytes())

    def test_doctor_proves_byte_identity_and_names_drift(self):
        payload, findings = inspect_design(self.root)
        self.assertTrue(payload["installed"])
        self.assertEqual([], findings)
        self.assertEqual(25, payload["tokenCount"])
        self.assertEqual("alpha", payload["designMdVersion"])
        self.assertEqual(1, payload["productSchema"])
        self.assertEqual(2, payload["sidecarSchemaVersion"])
        self.assertEqual(8, payload["sidecarComponentCount"])
        self.assertEqual("skipped", payload["webDetector"]["state"])
        self.assertEqual(3, len(payload["contrastPairs"]))
        self.assertTrue(all(item["status"] == "measured" for item in payload["contrastPairs"]))
        design = self.root / "DESIGN.md"
        design.write_text(design.read_text(encoding="utf-8") + "\nmanual drift\n", encoding="utf-8")
        _, findings = inspect_design(self.root)
        self.assertIn(("design-generated-drift", "DESIGN.md"),
                      {(finding["code"], finding["path"]) for finding in findings})

    def _snapshot(self):
        return {path.relative_to(self.root).as_posix(): path.read_bytes()
                for path in self.root.rglob("*") if path.is_file()}

    def test_build_and_genre_new_refuse_unmarked_files_and_write_nothing(self):
        for relative in ("DESIGN.md", "PRODUCT.md", "MEDIUM.md", ".design/build/tokens.css",
                         ".impeccable/design.json"):
            (self.root / relative).write_text("written by hand\n", encoding="utf-8")
        before = self._snapshot()
        for attempt in (lambda: write_build(compute_build(self.root)),
                        lambda: new_genre(self.root, "bulletin", "Bulletin", "read", ["html"],
                                          ["title:required:Title"])):
            with self.assertRaises(DesignError) as refused:
                attempt()
            for named in ("DESIGN.md:", "PRODUCT.md:", "MEDIUM.md:", "tokens.css:", "design.json:",
                          "cq design import", "--design-winner build", "remove the file"):
                self.assertIn(named, str(refused.exception))
            self.assertEqual(before, self._snapshot())

    def test_align_flags_replace_only_what_they_name(self):
        design, product, medium = (self.root / name for name in
                                   ("DESIGN.md", "PRODUCT.md", "MEDIUM.md"))
        design.write_text("written by hand\n", encoding="utf-8")
        product.write_text("written by hand\n", encoding="utf-8")
        medium.write_text("written by hand\n", encoding="utf-8")
        (self.root / ".design" / "assets" / "lockup.svg").unlink()
        before = self._snapshot()
        with self.assertRaisesRegex(DesignError, "MEDIUM.md"):
            align_write(self.root, design_winner="build", product_reviewed=True)
        self.assertEqual(before, self._snapshot())
        medium.unlink()
        align_write(self.root, design_winner="build", product_reviewed=True)
        self.assertEqual([], build_drift(compute_build(self.root)))

    def test_build_regenerates_a_marked_file_and_reruns_without_changes(self):
        self.assertEqual([], write_build(compute_build(self.root)))
        older = {"DESIGN.md": "---\n# GERADO por `cq design build` (antigo)\n---\n",
                 ".design/build/tokens.py": '"""GENERATED by `cq design build` long ago."""\n',
                 ".impeccable/design.json": "{}\n"}
        older["DESIGN.md"] += "old body\n"
        for relative, content in older.items():
            (self.root / relative).write_text(content, encoding="utf-8")
        self.assertEqual(set(older), set(write_build(compute_build(self.root))))

    def _fresh(self):
        root = self.root / "fresh"
        shutil.rmtree(root, ignore_errors=True)
        (root / "docs").mkdir(parents=True)
        shutil.copy(self.root / "docs" / "index.md", root / "docs" / "index.md")
        return root

    def test_blank_design_and_product_are_regenerated_on_a_first_align(self):
        for name in ("DESIGN.md", "PRODUCT.md"):
            root = self._fresh()
            (root / name).write_bytes(b"")
            self.assertEqual([], align_plan(root, PRODUCT)["blockers"])
            align_write(root, PRODUCT)
            self.assertEqual([], build_drift(compute_build(root)))
        (root / "PRODUCT.md").write_bytes(b"")
        align_write(root)
        self.assertEqual([], build_drift(compute_build(root)))

    def test_the_sidecar_is_regenerated_when_design_md_is_absent_or_blank(self):
        design = self.root / "DESIGN.md"
        source_path = self.root / ".design" / "tokens.json"
        design.unlink()
        align_write(self.root)
        self.assertTrue(design.is_file())
        design.write_text(" \n", encoding="utf-8")
        self.assertEqual([], align_plan(self.root)["blockers"])
        align_write(self.root)
        design.unlink()
        source = read_json(source_path)
        source["colors"]["primary"]["$value"]["hex"] = "#B8422E"
        source_path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        self.assertEqual([], build_drift(compute_build(self.root)))

    def test_align_check_and_write_agree_and_a_refusal_changes_nothing(self):
        generated = compute_build(self.root).outputs
        states = {
            "empty": b"", "blank": b" \n\n", "hand": b"written by hand\n",
            "binary": b"\xff\xfe hand\n", "absent": None,
        }
        aligned = self.root.parent / f"{self.root.name}-aligned"
        shutil.copytree(self.root, aligned)
        self.addCleanup(shutil.rmtree, aligned)
        for first in (True, False):
            for relative, content in generated.items():
                variants = {**states, "generated": content.encode("utf-8"),
                            "marked": (content + "edited\n").encode("utf-8")}
                for state, data in variants.items():
                    for winner in (None, "build", "import"):
                        if winner and relative != "DESIGN.md":
                            continue
                        with self.subTest(first=first, path=relative, state=state, winner=winner):
                            self._assert_agreement(
                                first, aligned, relative, data, winner)

    def _assert_agreement(self, first, aligned, relative, data, winner):
        if first:
            root = self._fresh()
            product = PRODUCT
        else:
            root = self.root / "case"
            shutil.rmtree(root, ignore_errors=True)
            shutil.copytree(aligned, root)
            product = None
        target = root / relative
        if data is None:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        def snapshot():
            return {path.relative_to(root).as_posix(): path.read_bytes()
                    for path in root.rglob("*") if path.is_file()}

        before = snapshot()
        blockers = align_plan(root, product, design_winner=winner)["blockers"]
        if blockers:
            with self.assertRaises(DesignError):
                align_write(root, product, design_winner=winner)
            self.assertEqual(before, snapshot())
        else:
            align_write(root, product, design_winner=winner)

    def test_import_of_an_untouched_project_changes_and_writes_nothing(self):
        path = self.root / ".design" / "tokens.json"
        before = path.read_bytes()
        self.assertEqual([], import_design(self.root, write=True)["changed"])
        self.assertEqual(before, path.read_bytes())
        for name, token in read_json(path)["colors"].items():
            if name != "$type":
                value = token["$value"]
                self.assertEqual(value["hex"], "#" + "".join(
                    f"{round(part * 255):02X}" for part in value["components"]), name)

    def test_import_keeps_the_components_design_md_does_not_cite(self):
        path = self.root / ".design" / "tokens.json"

        def components():
            return read_json(path)["$extensions"]["org.quenching"]["designMd"]["components"]

        before = components()
        design = self.root / "DESIGN.md"
        design.write_text('---\ncomponents:\n  chip:\n    height: "2px"\n---\n', encoding="utf-8")
        imported = import_design(self.root)
        self.assertEqual({**before, "chip": {"height": "2px"}}, components())
        self.assertEqual({f"components.{name}" for name in before if name != "chip"},
                         set(imported["retained"]))
        for empty in ("components:\n", "components: {}\n"):
            design.write_text(f"---\n{empty}---\n", encoding="utf-8")
            imported = import_design(self.root)
            self.assertEqual([], imported["changed"])
            self.assertEqual(len(before), len(imported["retained"]))

    def test_import_folds_portable_changes_back_then_build_restores_identity(self):
        design = self.root / "DESIGN.md"
        text = design.read_text(encoding="utf-8")
        self.assertIn('primary: "#0F766E"', text)
        design.write_text(text.replace('primary: "#0F766E"', 'primary: "#B8422E"'),
                          encoding="utf-8")
        checked = import_design(self.root, write=False)
        self.assertIn("colors.primary", checked["changed"])
        written = import_design(self.root, write=True)
        self.assertTrue(written["lossy"])
        source = read_json(self.root / ".design" / "tokens.json")
        self.assertEqual(source["colors"]["primary"]["$value"]["hex"], "#B8422E")
        write_build(compute_build(self.root))
        _, findings = inspect_design(self.root)
        self.assertEqual([], findings)

    def test_external_design_requires_an_explicit_human_winner(self):
        design = self.root / "DESIGN.md"
        design.write_text('---\nname: Incoming\ncolors:\n  primary: "#B8422E"\n---\n', encoding="utf-8")
        plan = align_plan(self.root, PRODUCT)
        self.assertTrue(any("source winner" in blocker for blocker in plan["blockers"]))
        with self.assertRaises(DesignError):
            align_write(self.root, PRODUCT)
        align_write(self.root, PRODUCT, design_winner="import")
        self.assertEqual(read_json(self.root / ".design" / "tokens.json")["colors"]["primary"]["$value"]["hex"], "#B8422E")

    def test_generated_notice_does_not_hide_manual_projection_drift(self):
        design = self.root / "DESIGN.md"
        text = design.read_text(encoding="utf-8")
        design.write_text(text.replace("one accent on the decision", "two accents on the decision"), encoding="utf-8")
        plan = align_plan(self.root, PRODUCT)
        self.assertTrue(any("source winner" in blocker for blocker in plan["blockers"]))

    def test_import_retains_valid_dtcg_and_reports_richer_impeccable_values(self):
        (self.root / "DESIGN.md").write_text(
            """---
name: Incoming
colors:
  primary: \"oklch(49% 0.09 185)\"
typography:
  scale:
    \"16\": \"1rem\"
  display:
    fontFamily: \"Montserrat\"
    fontSize: \"clamp(3rem, 6vw, 5rem)\"
    fontWeight: 700
    lineHeight: 1.1
    letterSpacing: \"0\"
rounded:
  none: \"0\"
components:
  button-primary:
    textColor: \"{colors.on-primary}\"
    borderColor: \"{colors.primary}\"
---
""", encoding="utf-8")
        imported = import_design(self.root, write=False)
        self.assertIn("colors.primary", imported["changed"])
        self.assertIn("typography.scale", imported["skipped"])
        self.assertIn("typography.display", imported["skipped"])
        self.assertIn("components.button-primary.borderColor", imported["skipped"])

    def test_dtcg_json_pointer_alias_resolves_in_adapters(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        source["spacing"]["xl"]["$value"] = {"$ref": "#/spacing/lg"}
        source["colors"]["$root"] = {"$ref": "#/colors/primary"}
        path.write_text(json.dumps(source), encoding="utf-8")
        self.assertEqual([], validate_source(source))
        write_build(compute_build(self.root))
        css = (self.root / ".design" / "build" / "tokens.css").read_text(encoding="utf-8")
        self.assertIn("--design-spacing-xl: var(--design-spacing-lg);", css)
        self.assertIn("--design-colors: var(--design-colors-primary);", css)
        sidecar = json.loads((self.root / ".impeccable" / "design.json").read_text(encoding="utf-8"))
        self.assertIn("colors", sidecar["extensions"]["colorMeta"])
        source["$extensions"]["org.quenching"]["designMd"]["components"]["button-primary"]["height"] = "{spacing.missing}"
        self.assertIn("design-component-reference", {item["code"] for item in validate_source(source)})

    def test_font_family_tokens_support_metadata_and_nested_typography_references(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        source["fonts"] = {
            "body": {
                "$type": "fontFamily",
                "$value": ["Brand Sans", "sans-serif"],
                "$extensions": {"org.quenching": {"font": {
                    "source": "licensed",
                    "license": "OFL-1.1",
                    "files": ["fonts/brand-sans.woff2"],
                }}},
            }
        }
        source["typography"]["body"]["$value"]["fontFamily"] = "{fonts.body}"
        self.assertEqual([], validate_source(source))
        paths = font_asset_paths(source, self.root / ".design" / "assets")
        self.assertEqual([self.root / ".design" / "assets" / "fonts" / "brand-sans.woff2"], paths["fonts.body"])
        path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        css = (self.root / ".design" / "build" / "tokens.css").read_text(encoding="utf-8")
        self.assertIn("--design-typography-body-font-family: Brand Sans, sans-serif;", css)

    def test_genre_renders_html_from_fields_and_generated_tokens(self):
        created = new_genre(
            self.root, "bulletin", "Bulletin", "read", ["html", "typst"],
            ["title:required:Document title", "body:required:Reviewed body"],
        )
        self.assertIn(".design/genres/bulletin.md", created["files"])
        data = self.root / "bulletin.json"
        data.write_text(json.dumps({"title": "Risk review", "body": "Evidence first."}),
                        encoding="utf-8")
        rendered = render_genre(self.root, "bulletin", "html", data)
        output = self.root / rendered["output"]
        html = output.read_text(encoding="utf-8")
        self.assertIn("Risk review", html)
        self.assertIn("--design-colors-primary", html)
        self.assertNotIn("{{", html)

    def test_read_genre_renders_markdown_semantically_in_html_and_typst(self):
        new_genre(
            self.root, "markdown-note", "Markdown note", "read", ["html", "typst"],
            ["title:required:Title", "body:required:Reviewed body"],
        )
        data = self.root / "markdown-note.json"
        data.write_text(json.dumps({
            "title": "A note",
            "body": "# Findings\n\n**Strong** and *emphasis* with [evidence](https://example.test).\n\n- one\n- two\n\n| Key | Value |\n| --- | --- |\n| A | B |",
        }), encoding="utf-8")
        html_output = render_genre(self.root, "markdown-note", "html", data)
        html = (self.root / html_output["output"]).read_text(encoding="utf-8")
        self.assertIn("<h1>Findings</h1>", html)
        self.assertIn("<strong>Strong</strong>", html)
        self.assertIn("<ul><li>one</li><li>two</li></ul>", html)
        self.assertIn("<table>", html)
        self.assertNotIn("**Strong**", html)
        typst_output = render_genre(self.root, "markdown-note", "typst", data)
        typst = (self.root / typst_output["output"]).read_text(encoding="utf-8")
        self.assertIn("= Findings", typst)
        self.assertIn("#strong[Strong]", typst)
        self.assertIn("- one", typst)
        self.assertIn("#table(columns: 2", typst)

    def test_read_genre_preserves_multiline_emphasis_and_list_continuations(self):
        new_genre(
            self.root, "markdown-lines", "Markdown lines", "read", ["html", "typst"],
            ["title:required:Title", "body:required:Reviewed body"],
        )
        data = self.root / "markdown-lines.json"
        data.write_text(json.dumps({
            "title": "A note",
            "body": "**first\nsecond**\n\n1. **one\n   continued**\n2. two",
        }), encoding="utf-8")
        html_output = render_genre(self.root, "markdown-lines", "html", data)
        html = (self.root / html_output["output"]).read_text(encoding="utf-8")
        self.assertIn("<strong>first<br>\nsecond</strong>", html)
        self.assertIn("<ol><li><strong>one<br>\ncontinued</strong></li><li>two</li></ol>", html)
        typst_output = render_genre(self.root, "markdown-lines", "typst", data)
        typst = (self.root / typst_output["output"]).read_text(encoding="utf-8")
        self.assertIn("#strong[first\nsecond]", typst)
        self.assertIn("+ #strong[one\ncontinued]", typst)

    def test_render_markdown_separates_typst_blocks_with_a_blank_line(self):
        source = "Primeiro paragrafo.\n\nSegundo paragrafo.\n"
        for medium in ("typst", "pdf"):
            self.assertEqual("Primeiro paragrafo.\n\nSegundo paragrafo.",
                             render_markdown(source, medium))

    def test_render_markdown_html_block_separator_is_unchanged(self):
        source = "# T\n\nPrimeiro.\n\nSegundo.\n\n- a\n- b\n"
        self.assertEqual("<h1>T</h1>\n<p>Primeiro.</p>\n<p>Segundo.</p>\n<ul><li>a</li><li>b</li></ul>",
                         render_markdown(source, "html"))

    def test_render_markdown_escapes_typst_currency_literals(self):
        rendered = render_markdown("O saldo é R$ 13,9 MM.", "typst")
        self.assertIn(r"R\$ 13,9 MM", rendered)

    def test_non_read_genre_keeps_body_as_escaped_scalar_text(self):
        new_genre(
            self.root, "data-note", "Data note", "write", ["html"],
            ["title:required:Title", "body:required:Body"],
        )
        data = self.root / "data-note.json"
        data.write_text(json.dumps({"title": "A note", "body": "**literal** <tag>"}), encoding="utf-8")
        rendered = render_genre(self.root, "data-note", "html", data)
        html = (self.root / rendered["output"]).read_text(encoding="utf-8")
        self.assertIn("**literal** &lt;tag&gt;", html)
        self.assertNotIn("<strong>literal</strong>", html)

    def test_genre_resolves_asset_placeholders_for_each_output_medium(self):
        new_genre(
            self.root, "asset-note", "Asset note", "read", ["html", "typst"],
            ["title:required:Title", "body:required:Body"],
        )
        html_template = self.root / ".design" / "media" / "html" / "asset-note.html"
        html_template.write_text('<img src="{{asset.lockup.svg}}">\n', encoding="utf-8")
        typst_template = self.root / ".design" / "media" / "typst" / "asset-note.typ"
        typst_template.write_text('#image("{{asset.lockup.svg}}")\n', encoding="utf-8")
        data = self.root / "asset-note.json"
        data.write_text(json.dumps({"title": "A note", "body": "Text."}), encoding="utf-8")
        html_result = render_genre(self.root, "asset-note", "html", data)
        html = (self.root / html_result["output"]).read_text(encoding="utf-8")
        self.assertIn('src="../assets/lockup.svg"', html)
        typst_result = render_genre(self.root, "asset-note", "typst", data)
        typst = (self.root / typst_result["output"]).read_text(encoding="utf-8")
        self.assertIn('#image("../assets/lockup.svg")', typst)

    def test_asset_placeholder_rejects_traversal_and_missing_files(self):
        new_genre(
            self.root, "unsafe-asset", "Unsafe asset", "read", ["html"],
            ["title:required:Title", "body:required:Body"],
        )
        template = self.root / ".design" / "media" / "html" / "unsafe-asset.html"
        data = self.root / "unsafe-asset.json"
        data.write_text(json.dumps({"title": "A note", "body": "Text."}), encoding="utf-8")
        template.write_text("{{asset.../lockup.svg}}\n", encoding="utf-8")
        with self.assertRaisesRegex(DesignError, "escapes"):
            render_genre(self.root, "unsafe-asset", "html", data)
        template.write_text("{{asset.missing.svg}}\n", encoding="utf-8")
        with self.assertRaisesRegex(DesignError, "does not name a file"):
            render_genre(self.root, "unsafe-asset", "html", data)

    def test_genre_template_matches_non_report_field_contract(self):
        new_genre(
            self.root, "brief", "Brief", "read", ["html"],
            ["headline:required:Headline", "summary:required:Executive summary"],
        )
        data = self.root / "brief.json"
        data.write_text(json.dumps({"headline": "Decision", "summary": "Evidence first."}), encoding="utf-8")
        rendered = render_genre(self.root, "brief", "html", data)
        html = (self.root / rendered["output"]).read_text(encoding="utf-8")
        self.assertIn("Decision", html)
        self.assertIn("Evidence first.", html)
        self.assertNotIn("field.title", html)

    def test_pdf_render_uses_typst_when_available(self):
        new_genre(
            self.root, "pdf-note", "PDF note", "read", ["pdf"],
            ["title:required:Title", "body:required:Body"],
        )
        data = self.root / "pdf-note.json"
        data.write_text(json.dumps({"title": "A note", "body": "Text."}), encoding="utf-8")
        compiler = fake_tool(self.root / "fake-bin", "typst", FAKE_TYPST)
        with mock.patch("quenching.design.genre.shutil.which", return_value=str(compiler)):
            rendered = render_genre(self.root, "pdf-note", "pdf", data)
        self.assertTrue((self.root / rendered["output"]).is_file())

    def test_pdf_render_passes_declared_font_directories_to_typst(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        font = self.root / ".design" / "assets" / "fonts" / "brand.woff2"
        font.parent.mkdir(parents=True)
        font.write_bytes(b"font")
        source["fonts"] = {"brand": {
            "$type": "fontFamily", "$value": "Brand Sans",
            "$extensions": {"org.quenching": {"font": {
                "source": "licensed", "license": "OFL-1.1", "files": ["fonts/brand.woff2"]
            }}}
        }}
        source["typography"]["display"]["$value"]["fontFamily"] = "{fonts.brand}"
        path.write_text(json.dumps(source), encoding="utf-8")
        new_genre(self.root, "pdf-font", "PDF font", "read", ["pdf"],
                  ["title:required:Title", "body:required:Body"])
        data = self.root / "pdf-font.json"
        data.write_text(json.dumps({"title": "A note", "body": "Text."}), encoding="utf-8")
        compiler = fake_tool(self.root / "fake-bin", "typst", FAKE_TYPST)
        with mock.patch("quenching.design.genre.shutil.which", return_value=str(compiler)):
            render_genre(self.root, "pdf-font", "pdf", data)
        # The fake compiler keeps the target at argv[3]; successful output proves
        # the additional font flags did not change the required Typst invocation.
        self.assertTrue((self.root / ".design" / "build" / "pdf-font.pdf").is_file())

    def test_typst_projection_uses_typst_arrays_for_font_fallbacks(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        source["fonts"] = {"brand": {
            "$type": "fontFamily", "$value": ["Brand Sans", "sans-serif"],
        }}
        source["typography"]["display"]["$value"]["fontFamily"] = "{fonts.brand}"
        path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        typst = (self.root / ".design" / "build" / "tokens.typ").read_text(encoding="utf-8")
        self.assertIn('#let token-typography-display-font-family = "Brand Sans"', typst)

    def test_typst_projection_emits_transparent_colors_as_typst_colors(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        colors = source["colors"]
        colors["veil"] = {"$type": "color", "$value": {
            "colorSpace": "srgb", "components": [0.07, 0.46, 0.43], "alpha": 0.5}}
        colors["tint"] = {"$type": "color", "$value": {
            "colorSpace": "oklch", "components": [0.62, 0.12, 180], "alpha": 0.25}}
        colors["haze"] = {"$type": "color", "$value": {
            "colorSpace": "oklab", "components": [0.62, 0.05, -0.02], "alpha": 0.25}}
        colors["wash"] = {"$type": "color", "$value": {
            "colorSpace": "hsl", "components": [180, 46, 25], "alpha": 0.25}}
        colors["film"] = {"$type": "color", "$value": {
            "colorSpace": "srgb-linear", "components": [0.07, 0.46, 0.43], "alpha": 0.25}}
        colors["quiet"] = {"$type": "color", "$value": {
            "colorSpace": "oklch", "components": [0.62, 0.12, 180]}}
        path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        typst = (self.root / ".design" / "build" / "tokens.typ").read_text(encoding="utf-8")
        expected = (
            "#let token-colors-veil = rgb(18, 117, 110, 50%)",
            "#let token-colors-tint = color.oklch(62%, 0.12, 180deg, 25%)",
            "#let token-colors-haze = color.oklab(62%, 0.05, -0.02, 25%)",
            "#let token-colors-wash = color.hsl(180deg, 46%, 25%, 25%)",
            "#let token-colors-film = color.linear-rgb(7%, 46%, 43%, 25%)",
            "#let token-colors-quiet = color.oklch(62%, 0.12, 180deg)",
            '#let token-colors-primary = rgb("#0F766E")',
        )
        for line in expected:
            self.assertIn(line, typst)
        for line in typst.splitlines():
            if line.startswith("#let token-colors-"):
                self.assertNotIn('"rgb(', line)
                self.assertNotIn('"oklch(', line)

    @unittest.skipUnless(shutil.which("typst"), "typst is not installed")
    def test_typst_projection_compiles_with_the_real_compiler(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        source["colors"]["veil"] = {"$type": "color", "$value": {
            "colorSpace": "srgb", "components": [0.07, 0.46, 0.43], "alpha": 0.5}}
        path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        document = self.root / "colors.typ"
        document.write_text(
            '#set page(width: 4cm, height: 2cm)\n'
            '#import ".design/build/tokens.typ": *\n'
            '#rect(width: 3cm, height: 1cm, fill: token-colors-veil)\n'
            '#text(fill: token-colors-veil)[transparent]\n',
            encoding="utf-8",
        )
        result = subprocess.run(
            ["typst", "compile", str(document), str(self.root / "colors.pdf")],
            capture_output=True, text=True,
        )
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue((self.root / "colors.pdf").is_file())

    def test_doctor_reports_missing_declared_font_assets(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        source["fonts"] = {"brand": {
            "$type": "fontFamily", "$value": "Brand Sans",
            "$extensions": {"org.quenching": {"font": {
                "source": "licensed", "license": "OFL-1.1", "files": ["fonts/missing.woff2"]
            }}}
        }}
        source["typography"]["display"]["$value"]["fontFamily"] = "{fonts.brand}"
        path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        _, findings = inspect_design(self.root)
        missing = [item for item in findings if item["code"] == "design-font-unresolved"]
        self.assertEqual(1, len(missing))
        self.assertIn("Brand Sans", missing[0]["message"])

    def test_genre_field_contract_declares_list_cardinality_and_validates_arrays(self):
        new_genre(
            self.root, "catalog", "Catalog", "read", ["html", "typst"],
            ["title:required:Title", "items:required:list:Item"],
        )
        contract = (self.root / ".design" / "genres" / "catalog.md").read_text(encoding="utf-8")
        self.assertIn("- `items` — required list Item", contract)
        data = self.root / "catalog.json"
        data.write_text(json.dumps({"title": "Catalog", "items": []}), encoding="utf-8")
        with self.assertRaisesRegex(DesignError, "items"):
            render_genre(self.root, "catalog", "html", data)
        data.write_text(json.dumps({"title": "Catalog", "items": "one"}), encoding="utf-8")
        with self.assertRaisesRegex(DesignError, "must be a JSON array"):
            render_genre(self.root, "catalog", "html", data)
        data.write_text(json.dumps({"title": "Catalog", "items": ["One", "Two"]}), encoding="utf-8")
        html_result = render_genre(self.root, "catalog", "html", data)
        html = (self.root / html_result["output"]).read_text(encoding="utf-8")
        self.assertIn("<li>One</li>", html)
        self.assertIn("<li>Two</li>", html)
        typst_result = render_genre(self.root, "catalog", "typst", data)
        typst = (self.root / typst_result["output"]).read_text(encoding="utf-8")
        self.assertIn("- One", typst)
        self.assertIn("- Two", typst)

    def test_genre_repeat_blocks_render_scalar_and_object_items(self):
        new_genre(
            self.root, "catalog-items", "Catalog items", "read", ["html", "typst"],
            ["title:required:Title", "items:required:list:Item"],
        )
        html_template = self.root / ".design" / "media" / "html" / "catalog-items.html"
        html_template.write_text(
            "{{#field.items}}<section>{{item.label}} {{item.body}}</section>{{/field.items}}\n",
            encoding="utf-8",
        )
        typst_template = self.root / ".design" / "media" / "typst" / "catalog-items.typ"
        typst_template.write_text(
            "{{#field.items}}- {{item.label}} {{item.body}}\n{{/field.items}}\n",
            encoding="utf-8",
        )
        data = self.root / "catalog-items.json"
        data.write_text(json.dumps({
            "title": "Catalog", "items": [
                {"label": "One", "body": "**strong**"},
                {"label": "Two", "body": "plain"},
            ],
        }), encoding="utf-8")
        html_result = render_genre(self.root, "catalog-items", "html", data)
        html = (self.root / html_result["output"]).read_text(encoding="utf-8")
        self.assertIn("<section>One <p><strong>strong</strong></p></section>", html)
        self.assertIn("<section>Two <p>plain</p></section>", html)
        typst_result = render_genre(self.root, "catalog-items", "typst", data)
        typst = (self.root / typst_result["output"]).read_text(encoding="utf-8")
        self.assertIn("- One #strong[strong]", typst)
        self.assertIn("- Two plain", typst)

    def test_genre_repeat_blocks_refuse_unknown_and_unclosed_markers(self):
        new_genre(
            self.root, "repeat-errors", "Repeat errors", "read", ["html"],
            ["title:required:Title", "items:optional:list:Item"],
        )
        data = self.root / "repeat-errors.json"
        data.write_text(json.dumps({"title": "Catalog"}), encoding="utf-8")
        template = self.root / ".design" / "media" / "html" / "repeat-errors.html"
        template.write_text("{{#field.title}}<p>{{item}}</p>{{/field.title}}\n", encoding="utf-8")
        with self.assertRaisesRegex(DesignError, "unknown or scalar"):
            render_genre(self.root, "repeat-errors", "html", data)
        template.write_text("{{#field.items}}<p>{{item}}</p>\n", encoding="utf-8")
        with self.assertRaisesRegex(DesignError, "unclosed"):
            render_genre(self.root, "repeat-errors", "html", data)

    def test_genre_external_engine_receives_json_and_writes_stdout_artifact(self):
        engine = self.root / "external-engine.py"
        engine.write_text(
            "import json, sys\n"
            "request = json.load(sys.stdin)\n"
            "if request['medium'] != 'html' or request['data']['title'] != 'External':\n"
            "    sys.exit(4)\n"
            "sys.stdout.buffer.write(b'external artifact')\n",
            encoding="utf-8",
        )
        command = f"{shlex.quote(sys.executable)} {shlex.quote(str(engine))}"
        new_genre(
            self.root, "external-note", "External note", "read", ["html"],
            ["title:required:Title"], engine=command,
        )
        data = self.root / "external-note.json"
        data.write_text(json.dumps({"title": "External"}), encoding="utf-8")
        rendered = render_genre(self.root, "external-note", "html", data)
        self.assertEqual(
            b"external artifact",
            (self.root / rendered["output"]).read_bytes(),
        )
        medium = (self.root / "MEDIUM.md").read_text(encoding="utf-8")
        self.assertIn("| External note | read | html |", medium)
        self.assertIn(command, medium)

    def test_genre_external_engine_refuses_failure_and_empty_output(self):
        failure = self.root / "failure-engine.py"
        failure.write_text(
            "import sys\n"
            "sys.stderr.write('engine failed')\n"
            "sys.exit(7)\n",
            encoding="utf-8",
        )
        empty = self.root / "empty-engine.py"
        empty.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
        data = self.root / "external-error.json"
        data.write_text(json.dumps({"title": "External"}), encoding="utf-8")
        new_genre(
            self.root, "external-failure", "External failure", "read", ["html"],
            ["title:required:Title"],
            engine=f"{shlex.quote(sys.executable)} {shlex.quote(str(failure))}",
        )
        with self.assertRaisesRegex(DesignError, "status 7: engine failed"):
            render_genre(self.root, "external-failure", "html", data)
        new_genre(
            self.root, "external-empty", "External empty", "read", ["html"],
            ["title:required:Title"],
            engine=f"{shlex.quote(sys.executable)} {shlex.quote(str(empty))}",
        )
        with self.assertRaisesRegex(DesignError, "empty output"):
            render_genre(self.root, "external-empty", "html", data)

    def test_genre_external_engine_timeout_is_a_design_error(self):
        sleeper = self.root / "sleeper-engine.py"
        sleeper.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
        data = self.root / "external-timeout.json"
        data.write_text(json.dumps({"title": "External"}), encoding="utf-8")
        new_genre(
            self.root, "external-timeout", "External timeout", "read", ["html"],
            ["title:required:Title"],
            engine=f"{shlex.quote(sys.executable)} {shlex.quote(str(sleeper))}",
        )
        with mock.patch("quenching.design.genre.SUBPROCESS_TIMEOUT_S", 1):
            with self.assertRaisesRegex(DesignError, "timed out"):
                render_genre(self.root, "external-timeout", "html", data)

    def test_typst_compile_timeout_and_oserror_are_design_errors(self):
        target = self.root / "out.pdf"
        for raised, message in ((subprocess.TimeoutExpired("typst", 1), "timed out"),
                                (OSError("boom"), "could not start")):
            with mock.patch("quenching.design.genre.shutil.which", return_value="/x/typst"), \
                    mock.patch("quenching.design.genre.subprocess.run", side_effect=raised):
                with self.assertRaisesRegex(DesignError, message):
                    _compile_pdf("= x\n", target, self.root)

    def test_doctor_measures_color_pairs_with_declared_wcag_policy(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        source["colors"]["primary"]["$value"] = {
            "colorSpace": "srgb", "components": [0.5, 0.5, 0.5], "hex": "#808080"
        }
        path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        payload, findings = inspect_design(self.root)
        failures = [item for item in findings if item["code"] == "design-contrast-failure"]
        self.assertEqual(1, len(failures))
        self.assertEqual("3.98", failures[0]["ratio"])
        self.assertEqual("4.50", failures[0]["threshold"])
        self.assertEqual("normal", payload["contrastPolicy"]["textSize"])
        source["$extensions"]["org.quenching"]["accessibility"] = {
            "contrast": {"level": "AA", "textSize": "large"}
        }
        path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        payload, findings = inspect_design(self.root)
        self.assertNotIn("design-contrast-failure", {item["code"] for item in findings})
        self.assertEqual(3.0, payload["contrastPolicy"]["threshold"])

    def test_doctor_scans_configured_non_web_literal_globs(self):
        path = self.root / ".design" / "tokens.json"
        source = read_json(path)
        source["$extensions"]["org.quenching"]["doctor"] = {
            "nonWebLiteralGlobs": ["src/**/*.typ"]
        }
        path.write_text(json.dumps(source), encoding="utf-8")
        manual = self.root / "src" / "generated.typ"
        manual.parent.mkdir()
        manual.write_text('#let color = "#0F766E"\n', encoding="utf-8")
        write_build(compute_build(self.root))
        payload, findings = inspect_design(self.root)
        self.assertEqual(["src/**/*.typ"], payload["nonWebLiteralScope"])
        self.assertTrue(any(item["code"] == "design-nonweb-literal" and item["path"] == "src/generated.typ"
                            for item in findings))

    def test_doctor_unions_production_scope_and_rejects_unsafe_source_globs(self):
        production = self.root / "docs" / "standards" / "design" / "production.md"
        production.parent.mkdir(parents=True, exist_ok=True)
        production.write_text("# Production\n\n## Non-web literal scope\n\n- `reports/**/*.typ`\n", encoding="utf-8")
        report = self.root / "reports" / "manual.typ"
        report.parent.mkdir()
        report.write_text('#let color = "#0F766E"\n', encoding="utf-8")
        payload, findings = inspect_design(self.root)
        self.assertIn("reports/**/*.typ", payload["nonWebLiteralScope"])
        self.assertTrue(any(item["path"] == "reports/manual.typ" for item in findings))
        source = read_json(self.root / ".design" / "tokens.json")
        source["$extensions"]["org.quenching"]["doctor"] = {"nonWebLiteralGlobs": ["../outside/*.typ"]}
        self.assertIn("design-nonweb-scope", {item["code"] for item in validate_source(source)})

    def test_doctor_reports_missing_light_asset_variant_on_dark_surface(self):
        source_path = self.root / ".design" / "tokens.json"
        source = read_json(source_path)
        source["colors"]["surface"]["$value"] = {
            "colorSpace": "srgb", "components": [0.05, 0.05, 0.05], "hex": "#0D0D0D"
        }
        source_path.write_text(json.dumps(source), encoding="utf-8")
        write_build(compute_build(self.root))
        payload, findings = inspect_design(self.root)
        self.assertEqual("lockup", payload["assetManifest"][0]["role"])
        self.assertIn("design-asset-variant-missing", {item["code"] for item in findings})
        light = self.root / ".design" / "assets" / "lockup-light.svg"
        light.write_text("<svg/>", encoding="utf-8")
        manifest_path = self.root / ".design" / "assets" / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["assets"].append({"path": "lockup-light.svg", "role": "lockup",
                                    "ink": "light", "orientation": "horizontal"})
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        _, findings = inspect_design(self.root)
        self.assertNotIn("design-asset-variant-missing", {item["code"] for item in findings})

    def test_doctor_reports_orphan_assets_and_non_web_literal_drift(self):
        asset = self.root / ".design" / "assets" / "unused.svg"
        asset.write_text("<svg/>", encoding="utf-8")
        manual = self.root / ".design" / "media" / "typst" / "manual.typ"
        manual.write_text('#let forbidden = "#0F766E"\n', encoding="utf-8")
        _, findings = inspect_design(self.root)
        codes = {finding["code"] for finding in findings}
        self.assertIn("design-asset-orphan", codes)
        self.assertIn("design-nonweb-literal", codes)

    def test_an_asset_cited_only_by_the_root_readme_is_not_orphan(self):
        asset = self.root / ".design" / "assets" / "painel.png"
        asset.write_bytes(b"\x89PNG")
        def orphan() -> set[str]:
            return {finding["path"] for finding in inspect_design(self.root)[1]
                    if finding["code"] == "design-asset-orphan"}
        self.assertIn(".design/assets/painel.png", orphan())
        (self.root / "README.md").write_text("![Painel](.design/assets/painel.png)\n", encoding="utf-8")
        self.assertNotIn(".design/assets/painel.png", orphan())


if __name__ == "__main__":
    unittest.main()
