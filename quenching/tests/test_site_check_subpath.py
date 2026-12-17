"""The site checker over sites Zensical really built, published at the host root and below it."""
from __future__ import annotations

import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unicodedata
import unittest
from urllib.parse import quote

ROOT = pathlib.Path(__file__).resolve().parents[2]
CHECKER = ROOT / "quenching/assets/checks/documentation-site-check.py"


def zensical() -> list[str] | None:
    """This interpreter's Zensical, else the checkout's: a bare `python3` carries none."""
    if importlib.util.find_spec("zensical"):
        return [sys.executable, "-m", "zensical"]
    found = shutil.which("zensical", path=os.pathsep.join(
        (str(ROOT / ".venv/bin"), str(ROOT / ".venv/Scripts"), os.environ.get("PATH", ""))))
    return [found] if found else None


ZENSICAL = zensical()
PAGES = {
    "index.md": "# Loja\n\n[Passos](guia/index.md#passos)\n\n[Um](um.md)\n",
    "guia/index.md": "# Guia\n\n## Passos\n\n[volta](../index.md)\n",
    "um.md": "# Um\n\ntexto\n",
}
# Names whose URL is not the file name: accents in both Unicode forms, a space, `%` and `#`.
NAMES = ("a\u00e7\u00e3o", unicodedata.normalize("NFD", "cora\u00e7\u00e3o"), "meu guia", "100%", "c#")
AT_ROOT = ("https://loja.invalid/", "https://loja.invalid", "http://127.0.0.1:8000/")
BELOW_ROOT = {
    "https://acme.invalid/loja/": "/loja",
    "https://acme.invalid/loja": "/loja",
    "https://acme.invalid/a/loja/": "/a/loja",
    "https://acme.invalid/a/loja": "/a/loja",
    "https://acme.invalid/minha%20loja/": "/minha%20loja",
    "https://acme.invalid/cole%C3%A7%C3%A3o/": "/cole%C3%A7%C3%A3o",
    # The published path repeats the name of a page, and of an asset directory.
    "https://acme.invalid/guia/": "/guia",
    "https://acme.invalid/assets/": "/assets",
}


@unittest.skipUnless(ZENSICAL, "zensical is not installed")
class BuiltSite(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)

    def build(self, site_url: str | None, extra: str = "",
              more: dict[str, str] | None = None) -> pathlib.Path:
        root = pathlib.Path(tempfile.mkdtemp(dir=self.tmp))
        for name, text in {**PAGES, **(more or {})}.items():
            page = root / "site-source" / name
            page.parent.mkdir(parents=True, exist_ok=True)
            page.write_text(text, encoding="utf-8")
        url = f'site_url = "{site_url}"\n' if site_url else ""
        (root / "zensical.toml").write_text(
            f'[project]\nsite_name = "Loja"\n{url}{extra}docs_dir = "site-source"\n'
            'site_dir = "site"\n'
            '[project.theme]\nfont = false\n', encoding="utf-8")
        home = str(self.tmp / "home")
        run = subprocess.run([*(ZENSICAL or ()), "build", "--clean", "--strict"],
                             cwd=root, env={**os.environ, "HOME": home, "USERPROFILE": home},
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(0, run.returncode, run.stdout + run.stderr)
        return root / "site"

    def check(self, site: pathlib.Path, *argv: str) -> tuple[int, list[str]]:
        """Run the script the way the flows call it; the exit code and the error lines."""
        run = subprocess.run([sys.executable, str(CHECKER), site.name, *argv], cwd=site.parent,
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual("", run.stderr)
        return run.returncode, [line for line in run.stdout.splitlines()
                                if line.startswith("error: ")]

    def hints(self, site: pathlib.Path) -> list[str]:
        run = subprocess.run([sys.executable, str(CHECKER), str(site)], capture_output=True,
                             text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        return [line for line in run.stdout.splitlines() if line.startswith("hint: ")]

    def add(self, site: pathlib.Path, markup: str) -> None:
        page = site / "um" / "index.html"
        page.write_text(page.read_text(encoding="utf-8") + markup, encoding="utf-8")

    def test_a_site_at_the_root_passes(self) -> None:
        for url in AT_ROOT:
            with self.subTest(url=url):
                self.assertEqual((0, []), self.check(self.build(url)))

    def test_a_site_below_the_root_passes(self) -> None:
        for url, prefix in BELOW_ROOT.items():
            with self.subTest(url=url):
                site = self.build(url)
                self.assertIn(f'"{prefix}/assets/', (site / "404.html").read_text(encoding="utf-8"))
                self.assertEqual((0, []), self.check(site))
                self.assertEqual((0, []), self.check(site, "--local"))

    def test_file_named_urls_read_the_same_below_the_root(self) -> None:
        option = "use_directory_urls = false\n"
        below = self.build("https://acme.invalid/a/loja/", option)
        self.assertIn('"/a/loja/um.html"', (below / "404.html").read_text(encoding="utf-8"))
        self.assertEqual((0, []), self.check(below))
        site = self.build("https://loja.invalid/", option)
        self.assertEqual((0, []), self.check(site))
        page = site / "um.html"
        # `#loja` is an anchor of index.html, never of this page.
        page.write_text(page.read_text(encoding="utf-8") + '<a href="#falta">x</a><a href="#loja">x</a>',
                        encoding="utf-8")
        self.assertEqual((1, ["error: site-anchor-missing: um.html: #falta",
                              "error: site-anchor-missing: um.html: #loja"]), self.check(site))

    def test_names_that_need_encoding(self) -> None:
        more = {f"{name}.md": "# T\n\n## Passos\n\n[p](#passos)\n" for name in NAMES}
        more["lista.md"] = "\n\n".join(f"[x](<{quote(name)}.md>)" for name in NAMES)
        for url, prefix in (("https://loja.invalid/", ""), ("https://acme.invalid/a/loja/", "/a/loja")):
            for option, end in (("", "/"), ("use_directory_urls = false\n", ".html")):
                with self.subTest(url=url, option=option):
                    site = self.build(url, option, more)
                    home = (site / "404.html").read_text(encoding="utf-8")
                    for name in NAMES:
                        self.assertIn(f"{prefix}/{quote(name)}{end}", home)
                    self.assertEqual((0, []), self.check(site))
            broken = (f"{prefix}/a%C3%A7%C3%A3o-falta/", f"{prefix}/a%C3%A7%C3%A3o/#falta",
                      # The other Unicode form is another file on the published host.
                      f"{prefix}/{quote(unicodedata.normalize('NFD', NAMES[0]))}/",
                      f"{prefix}/100%2525/")
            site = self.build(url, more=more)
            self.add(site, "".join(f'<a href="{link}">x</a>' for link in broken))
            page = pathlib.Path("um/index.html")
            self.assertEqual((1, [f"error: site-anchor-missing: {page}: {link}" for link in broken]),
                             self.check(site))

    def test_an_anchor_named_outside_is_an_anchor(self) -> None:
        site = self.build("https://loja.invalid/", more={"um.md": "# Um\n\n## Outside\n\n[o](#outside)\n"})
        self.assertEqual((0, []), self.check(site))

    def test_an_encoded_path_never_leaves_the_site(self) -> None:
        for url, prefix in (("https://loja.invalid/", ""), ("https://acme.invalid/loja/", "/loja")):
            site = self.build(url)
            (site.parent / "fora").mkdir()
            for name in ("fora/index.html", "fora/x.png"):
                (site.parent / name).write_text("x", encoding="utf-8")
            absolute = quote(str(site.parent / "fora"), safe="")
            links = ("%2e%2e/%2e%2e/fora/", "%2E%2E%2F%2E%2E%2Ffora/", f"{prefix}/%2e%2e/fora/",
                     "%2e%2e/%2e%2e/site/guia/", f"{prefix}/%2e%2e/site/guia/", f"{absolute}/")
            self.add(site, "".join(f'<a href="{link}">x</a>' for link in links)
                     + '<img src="%2e%2e/%2e%2e/fora/x.png"><a href="%2e%2e/guia/">dentro</a>')
            page = pathlib.Path("um/index.html")
            with self.subTest(url=url):
                self.assertEqual((1, [f"error: site-asset-missing: {page}: %2e%2e/%2e%2e/fora/x.png",
                                      *(f"error: site-anchor-missing: {page}: {link}" for link in links)]),
                                 self.check(site))

    def test_no_site_url_still_needs_local(self) -> None:
        site = self.build(None)
        self.assertEqual((1, ["error: site-sitemap-empty: sitemap.xml: no URLs"]), self.check(site))
        self.assertEqual((0, []), self.check(site, "--local"))

    def test_what_breaks_below_the_root_is_still_caught(self) -> None:
        broken = {
            '<img src="{}/assets/falta.png">': "site-asset-missing",
            '<a href="{}/falta/">x</a>': "site-anchor-missing",
            '<a href="{}/guia/#falta">x</a>': "site-anchor-missing",
            '<a href="/outra/">x</a>': "site-anchor-missing",
            '<a href="{}/../outra/">x</a>': "site-anchor-missing",
            '<a href="{}-velha/guia/">x</a>': "site-anchor-missing",
            '<a href="//outro.invalid{}/guia/">x</a>': "site-anchor-missing",
            # Right at the host root, broken where the site is published.
            '<a href="/guia/">x</a>': "site-anchor-missing",
            '<a href="/">x</a>': "site-anchor-missing",
            '<img src="/assets/images/favicon.png">': "site-asset-missing",
        }
        for url in ("https://acme.invalid/loja/", "https://acme.invalid/a/minha%20loja/"):
            prefix = url.removeprefix("https://acme.invalid").rstrip("/")
            built = self.build(url)
            for markup, code in broken.items():
                with self.subTest(url=url, markup=markup):
                    site = pathlib.Path(tempfile.mkdtemp(dir=self.tmp)) / "site"
                    shutil.copytree(built, site)
                    self.add(site, markup.format(prefix))
                    raw = markup.format(prefix).split('"')[1]
                    self.assertEqual(
                        (1, [f"error: {code}: {pathlib.Path('um/index.html')}: {raw}"]),
                        self.check(site))

    def test_an_unencoded_path_is_caught(self) -> None:
        # Zensical then leaves the 404 page's links at the host root, broken once published.
        for path, encoded in (("coleção", "cole%C3%A7%C3%A3o"), ("minha loja", "minha%20loja")):
            with self.subTest(path=path):
                site = self.build(f"https://acme.invalid/{path}/")
                code, errors = self.check(site)
                self.assertEqual(1, code)
                self.assertIn("error: site-anchor-missing: 404.html: /guia/", errors)
                self.assertEqual([f"hint: percent-encode the path of site_url: /{encoded}/"],
                                 self.hints(site))
        site = self.build("https://acme.invalid/minha%20loja/")
        self.add(site, '<a href="/guia/">x</a>')
        self.assertEqual([], self.hints(site))

    def test_links_inside_the_published_path_pass(self) -> None:
        site = self.build("https://acme.invalid/minha%20loja/")
        self.add(site, '<a href="/minha%20loja">a</a><a href="/minha%20loja/guia/#passos">b</a>'
                       '<a href="/minha loja/guia/">c</a>')
        self.assertEqual((0, []), self.check(site))

    def test_without_a_proven_path_the_site_is_read_at_the_root(self) -> None:
        built = self.build("https://acme.invalid/loja/")
        text = (built / "sitemap.xml").read_text(encoding="utf-8")
        loc = "<loc>https://acme.invalid/loja/um/</loc>"
        self.assertIn(loc, text)
        sitemaps = {
            "missing": None,
            "invalid": text[:-12],
            "empty": "<urlset></urlset>",
            "relative": "<urlset><url><loc>index.html</loc></url></urlset>",
            "two hosts": text.replace(loc, "<loc>https://outro.invalid/loja/um/</loc>"),
            "unknown page": text.replace(loc, "<loc>https://acme.invalid/loja/falta/</loc>"),
        }
        for name, sitemap in sitemaps.items():
            with self.subTest(sitemap=name):
                if sitemap is None:
                    (built / "sitemap.xml").unlink()
                else:
                    (built / "sitemap.xml").write_text(sitemap, encoding="utf-8")
                code, errors = self.check(built)
                self.assertEqual(1, code)
                self.assertIn("error: site-anchor-missing: 404.html: /loja/guia/", errors)


if __name__ == "__main__":
    unittest.main()
