"""The Ajuda screen (spec 3251), run in node over the shipped modules with the help the server answers: what the search finds
and in which order, the menu, and what a page shows when its vertical or a panel it links to is missing."""
import contextlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401
from _portal_words import SHELL, WORDS
from quenching.portal import extension as ex
from quenching.portal import help as helping
from quenching.portal import host

SCREENS = SHELL / "screens"
STUBS = """
const flat = (v) => Array.isArray(v) ? v.map(flat).join("") : v === null || v === undefined || v === false ? ""
  : typeof v === "function" ? v.name : String(v);
const html = (parts, ...values) => parts.reduce((out, part, i) => out + part + (i < values.length ? flat(values[i]) : ""), "");
const useMemo = (make) => make();
const Tag = function Tag() {}, Page = Tag, SearchField = Tag, ResourceView = Tag;
"""


def acme() -> host.Help:
    return host.Help(
        pages=(host.HelpPage("fila", "Fechamento e fila", "A fila.", (
            host.HelpSection("Como a fila anda", ({"ul": ["Cada task tem duas tentativas."]}, {"p": "O bloqueio sai quando `alguém` reabre."})),
            host.HelpSection("No terminal", ({"commands": [["acme run", "Roda a fila.", "no terminal"]]},))),
            words="fechar o mês", see=("testes",), settings=("board",), href="#/acme", go="Abrir o board"),),
        terms=(host.HelpEntry("Raia", "Grupo de workers com o mesmo nó.", "fila"),), notes={"git": "Os PRs vão para `hlg`."})


def source(name: str) -> str:
    text = re.sub(r"^import [^;]*;\n", "", (SCREENS / name).read_text("utf-8"), flags=re.M)
    return re.sub(r"^export (default )?", "", text, flags=re.M)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Case(unittest.TestCase):
    def screen(self, body: str, language: str = "pt-BR", installed: tuple = ()) -> None:
        root = self.enterContext(tempfile.TemporaryDirectory())
        board = host.Setting("on", "boolean", "Ligado", section="board")
        extension = ex.Extension("acme", "1.4", help=acme, settings=(board,), setting_sections=(host.SettingsSection("board", "Quadro"),))
        with contextlib.redirect_stderr(io.StringIO()):
            help_ = helping.payload(language, root, ex.mount((extension,), {"ajuda"}).help)
        for page in help_["pages"]:
            if page.get("vertical"):
                page["installed"] = page["id"] in installed
        code = (WORDS + STUBS + source("ajuda/model.js") + source("ajuda.js") + f"\nimport assert from 'node:assert/strict';\nconst help = {json.dumps(help_)};\n"
                "const entries = index(help), found = (query) => search(entries, query), pages = (query) => found(query).map((one) => one.page);\n"
                "const page = (id) => help.pages.find((one) => one.id === id), titles = Object.fromEntries(help.pages.map((one) => [one.id, one.title]));\n" + body)
        done = subprocess.run(["node", "--input-type=module"], input=code, capture_output=True, text=True, timeout=60)
        if done.returncode:
            raise AssertionError(done.stderr[-3000:])


class Search(Case):
    def test_a_section_title_comes_before_a_mention_and_the_place_is_said(self):
        self.screen("""
const hits = found("fila");
assert.deepEqual([hits[0].page, hits[0].section, hits[0].where], ["acme-fila", 0, "Como a fila anda"]);
assert.ok(hits.some((hit) => hit.section === 1 && hit.where === "No terminal"), "a later section enters by its own text");
assert.equal(found("fechar o mês").length, 1, "the words of a page bring its first section, not every one");
""")

    def test_accents_case_and_common_words_do_not_matter(self):
        self.screen("""
assert.deepEqual(pages("ALGUEM reabre"), ["acme-fila"]);
assert.deepEqual(found("como está o CI"), found("ci"));
assert.ok(found("como").length > 0, "a query of common words alone is still searched");
assert.deepEqual([found(""), found("   "), found("xyzzy")], [[], [], []]);
""")

    def test_a_short_word_is_whole_and_a_sign_is_only_text(self):
        self.screen("""
const few = search(index({ pages: [], terms: [{ title: "A", text: "um projeto" }, { title: "B", text: "os PRs (dois)" }] }), "pr");
assert.deepEqual(few.map((hit) => hit.title), ["B"]);
for (const query of ["(", "[a-", "\\\\", "*", "a|b", "$&"]) assert.ok(Array.isArray(found(query)), query);
""")

    def test_every_word_must_appear_and_a_term_leads_to_the_glossary(self):
        self.screen("""
assert.deepEqual(found("raia").map((hit) => [hit.page, hit.title, hit.where]), [["glossario", "Raia", ""]]);
assert.deepEqual(found("raia xyzzy"), []);
assert.ok(pages("hlg").includes("git"), "what the extension says of a page is found on it");
""")

    def test_the_excerpt_is_around_the_word_without_the_backquotes(self):
        self.screen("""
const long = "inicio ".repeat(40) + "`agulha` " + "fim ".repeat(80);
const [hit] = search(index({ pages: [], terms: [{ title: "T", text: long }] }), "agulha");
assert.ok(hit.text.startsWith("…") && hit.text.endsWith("…") && hit.text.includes("agulha") && !hit.text.includes("`"));
assert.ok(hit.text.length <= 192, String(hit.text.length));
""")

    def test_every_page_is_found_by_its_title_in_both_languages(self):
        for language in ("pt-BR", "en"):
            self.screen("for (const one of help.pages) assert.ok(pages(one.title).includes(one.id), one.title);", language)


class Shown(Case):
    def test_the_menu_has_every_page_once_with_the_extension_first(self):
        self.screen("""
const groups = menu(help);
assert.equal(groups[0].id, "extension-acme");
assert.deepEqual(groups.flatMap((group) => group.pages.map((one) => one.id)).sort(), help.pages.map((one) => one.id).sort());
assert.ok(groups.every((group) => group.pages.length), "no empty group");
""")

    def test_code_is_told_from_text(self):
        self.screen("""
assert.deepEqual(pieces("rode `cq x` agora"), [["rode ", false], ["cq x", true], [" agora", false]]);
assert.deepEqual(pieces("`cq`"), [["cq", true]]);
assert.ok(help.pages.every((one) => one.sections.every((section) => section.blocks.every((block) => Block({ block })))));
""")

    def test_a_vertical_that_is_not_installed_says_so_and_where_to_install_it(self):
        self.screen("""
const shown = (id, panels) => Topic({ page: page(id), titles, panels });
assert.match(shown("testes", ["deploy"]), /não está instalada[\\s\\S]*#\\/deploy/);
assert.doesNotMatch(shown("testes", []), /#\\/deploy/, "no link to a panel this portal does not serve");
assert.match(shown("git", []), /Instalada/);
assert.doesNotMatch(shown("acme-fila", ["deploy"]), /nstalada/, "only a vertical is installed or not");
""", installed=("git",))

    def test_the_settings_are_linked_only_where_the_panel_is(self):
        self.screen("""
assert.match(Topic({ page: page("acme-fila"), titles, panels: ["configuracao"] }), /#\\/configuracao\\/extension-acme-board/);
assert.doesNotMatch(Topic({ page: page("acme-fila"), titles, panels: [] }), /configuracao/);
assert.match(Topic({ page: page("git"), titles, panels: [] }), /segundo acme/);
""")

    def test_the_home_lists_each_vertical(self):
        self.screen("""
const home = Home({ help, titles });
for (const one of help.pages.filter((one) => one.vertical)) assert.ok(home.includes(`href=#/ajuda/${one.id}>`), one.id);
""")


if __name__ == "__main__":
    unittest.main()
