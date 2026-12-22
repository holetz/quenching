"""The project portal's static shell (`quenching/assets/portal/shell/`, spec 2691): the vendored libraries match
their pinned sha256, and the page keeps the CSP's promises (no inline script or style, no other origin, no
`innerHTML`) in pt-BR."""
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal import server as srv

SHELL = pathlib.Path(__file__).resolve().parents[1] / "assets" / "portal" / "shell"
OWN_JS = sorted(p for p in SHELL.rglob("*.js") if "vendor" not in p.parts)


class Vendor(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((SHELL / "vendor" / "manifest.json").read_text("utf-8"))

    def test_every_vendored_file_matches_its_pinned_sha256(self):
        for entry in self.manifest["files"]:
            with self.subTest(file=entry["file"]):
                data = (SHELL / "vendor" / entry["file"]).read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])

    def test_the_manifest_names_every_vendored_file_and_its_version(self):
        on_disk = {p.name for p in (SHELL / "vendor").iterdir()} - {"manifest.json"}
        self.assertEqual(on_disk, {e["file"] for e in self.manifest["files"]})
        versions = {e["file"]: e["version"] for e in self.manifest["files"]}
        self.assertEqual(versions["htm-preact-standalone.module.js"], "3.1.1")

    def test_each_library_ships_its_licence_and_no_echarts(self):
        self.assertTrue({"htm.LICENSE", "preact.LICENSE"} <= {e["file"] for e in self.manifest["files"]})
        self.assertFalse(any("echarts" in e["file"] for e in self.manifest["files"]))


class Page(unittest.TestCase):
    def test_the_page_is_pt_br_with_no_inline_script_or_style_and_no_other_origin(self):
        page = (SHELL / "index.html").read_text("utf-8")
        self.assertIn('<html lang="pt-BR">', page)
        self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)[^>]*>", page))
        self.assertNotIn("<style", page)
        self.assertNotIn("style=", page)
        self.assertIsNone(re.search(r"(src|href)=\"(https?:)?//", page))
        self.assertNotIn("echarts", page)

    def test_the_modules_build_no_markup_from_strings_and_load_nothing_remote(self):
        self.assertTrue(OWN_JS)
        for path in OWN_JS:
            text = path.read_text("utf-8")
            with self.subTest(file=path.name):
                for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "dangerouslySetInnerHTML",
                               "document.write", "eval(", "new Function"):
                    self.assertNotIn(banned, text)
                self.assertIsNone(re.search(r"from \"(https?:)?//", text))

    def test_the_kit_imports_the_pinned_vendor_and_the_screens_import_only_the_kit(self):
        kit = (SHELL / "js" / "kit.js").read_text("utf-8")
        self.assertIn('from "/static/vendor/htm-preact-standalone.module.js"', kit)
        for screen in (SHELL / "screens").glob("*.js"):
            with self.subTest(screen=screen.name):
                imports = re.findall(r'from "([^"]+)"', screen.read_text("utf-8"))
                self.assertEqual(set(imports), {"/static/js/kit.js"})

    def test_every_shipped_panel_has_its_screen(self):
        portal = srv.Portal("/tmp", "t")
        for panel in portal.panels:
            if panel.screen:
                with self.subTest(panel=panel.id):
                    self.assertTrue((SHELL / "screens" / f"{panel.id}.js").is_file())

    def test_the_shipped_assets_resolve_beside_bin(self):
        self.assertEqual(srv.assets_dir().resolve(), SHELL.resolve())

    def test_the_shell_drops_the_assistant_and_names_the_sections_in_pt_br(self):
        shell = (SHELL / "js" / "shell.js").read_text("utf-8")
        self.assertNotIn("assistant", shell.lower())
        for title in ("Início", "Trabalho", "Configuração"):
            self.assertIn(title, shell)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_every_module_parses(self):
        for path in OWN_JS:
            with self.subTest(file=path.name):
                run = subprocess.run(["node", "--input-type=module", "--check"], input=path.read_text("utf-8"),
                                     capture_output=True, text=True, encoding="utf-8")
                self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
