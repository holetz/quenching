"""The portal speaks pt-BR or English (spec 3079): every sentence of the core has its English entry and every entry its
sentence, the language comes from the page, the host or the project, and what a person or a verb wrote is not touched."""
import ast
import contextlib
import io
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_brand as branded
from _portal_words import SHELL, WORDS
from quenching.common import doctor, language
from quenching.config.schema import REGISTRY
from quenching.portal import host, words
from quenching.portal import server as srv
from quenching.portal.extension import HostRefused
from quenching.portal.panel import Panel, PortalContext, Summary

PORTAL = Path(srv.__file__).resolve().parent
EN = json.loads((SHELL / "lang" / "en.json").read_text("utf-8"))
PLACES = re.compile(r"\{\w+\}")

#: What tells a Portuguese text from a name, a class or a command: an accent, or a word English does not have.
PT = re.compile(r"[À-ÖØ-öø-ÿ]|\b(?:da|das|de|dos|em|nas?|sem|com|por|para|que|uma?|dias?|marcos?|nenhuma?|abrir|objetivos?|assunto|captura)\b", re.I)
#: A text in Portuguese the portal does not say: what it reads in a document, or keeps in a file.
UNSAID = {
    r"(?:Onda|Wave)\s+\d+",
}
#: An id, a route or a flag: written alike in both languages.
IDENT = re.compile(r"[a-z0-9_:/#=.-]*")
#: Text drawn as it is in both languages: names, commands and keys of the keyboard.
SAME = {"CTRL + K", "cq deploy", "cq specs doctor", "cq specs project-set", "okr.json"}


def python_texts():
    """`(file:line, text)` of each string of the Python side but its docstrings, and the sentences marked as words."""
    for file in (*sorted(PORTAL.glob("*.py")), *sorted((PORTAL / "panels").glob("*.py"))):
        tree = ast.parse(file.read_text("utf-8"))
        docs = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                yield f"{file.name}:{node.lineno}", node.value


def python_sentences() -> set[str]:
    found = set()
    for file in (*PORTAL.glob("*.py"), *(PORTAL / "panels").glob("*.py")):
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("tr", "trn", "noted"):
                found.update(n.value for arg in node.args[:2 if node.func.id == "trn" else 1]
                             for n in ([arg.body, arg.orelse] if isinstance(arg, ast.IfExp) else [arg])
                             if isinstance(n, ast.Constant))
    return found


_CODE = re.compile(r"""//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`|[{}]"""
                   r"""|(?<=[(,=:\[!&|?{};\n])\s*/(?![/*])(?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/[a-z]*""", re.S)


def js_texts(text: str):
    """`(offset, template, text)` of each string and each fixed part of a template of a module: `template` is None for a
    string, "" for a text template and the offset of its start for one of `html`."""
    at, stack, held = 0, [], []
    while at < len(text):
        if stack and stack[-1] == "`":
            piece = re.compile(r"(?:[^`\\$]|\\.|\$(?!\{))*", re.S).match(text, at)
            if piece[0]:
                yield at, held[-1], piece[0]
            at = piece.end()
            if text.startswith("${", at):
                stack.append("{")
                at += 2
            else:
                stack.pop()
                held.pop()
                at += 1
            continue
        found = _CODE.search(text, at)
        if not found:
            return
        at, token = found.end(), found[0]
        if token in "`{":
            stack.append(token)
            if token == "`":
                held.append(found.start() if text.endswith("html", 0, found.start()) else "")
        elif token == "}":
            stack.pop()
        elif token[0] in "\"'":
            yield found.start(), None, re.sub(r"\\(.)", r"\1", token[1:-1])


def js_modules():
    return [p for folder in ("js", "screens") for p in sorted((SHELL / folder).rglob("*.js"))]


_CALLED = re.compile(r"\b(tr|trn|told)\($")


def js_sentences() -> set[str]:
    """The strings given to `tr`, `trn` and `told`: the first ones of the call, up to one that is not a string."""
    found = set()
    for file in js_modules():
        text = file.read_text("utf-8")
        for call in re.finditer(r"\b(tr|trn|told)\(", text):
            many = {"tr": 1, "trn": 2, "told": 3}[call[1]]
            args = re.compile(r'\s*(?:[^"(),]*\? *)?"((?:[^"\\\n]|\\.)*)"(?: : "((?:[^"\\\n]|\\.)*)")?,?')
            at = call.end()
            for _ in range(many):
                if not (arg := args.match(text, at)):
                    break
                found.update(re.sub(r"\\(.)", r"\1", a) for a in arg.groups() if a is not None)
                at = arg.end()
    return found


class Catalogue(unittest.TestCase):
    maxDiff = None

    def test_every_sentence_has_its_entry_and_every_entry_its_sentence(self):
        said = python_sentences() | js_sentences()
        self.assertEqual([], sorted(said - set(EN)), "sentences with no English entry in lang/en.json")
        self.assertEqual([], sorted(set(EN) - said), "entries of lang/en.json no code says")

    def test_an_entry_keeps_the_places_the_marks_and_the_spaces_at_the_ends(self):
        for sentence, english in EN.items():
            with self.subTest(sentence=sentence):
                self.assertTrue(english.strip())
                self.assertEqual(sorted(set(PLACES.findall(sentence))), sorted(set(PLACES.findall(english))))
                self.assertEqual(sentence.count("`"), english.count("`"))
                self.assertEqual(sentence[:1].isspace(), english[:1].isspace())
                self.assertEqual(sentence[-1:].isspace(), english[-1:].isspace())

    def test_no_entry_is_left_in_portuguese(self):
        self.assertEqual([], [e for e in EN.values() if PT.search(e)])

    def test_python_says_nothing_outside_the_catalogue(self):
        self.assertEqual([], [f"{where}: {text}" for where, text in python_texts()
                              if PT.search(text) and text not in EN and not IDENT.fullmatch(text)
                              and not any(part in text for part in UNSAID)])

    def test_the_shell_says_nothing_outside_the_catalogue(self):
        loose = []
        for file in js_modules():
            text = file.read_text("utf-8")
            inside = {}
            for at, template, piece in js_texts(text):
                where = f"{file.relative_to(SHELL)}:{text.count(chr(10), 0, at) + 1}"
                if not template:
                    if PT.search(piece) and piece not in EN and (" " in piece or not piece.isascii()):
                        loose.append(f"{where}: {piece}")
                    continue
                drawn, inside[template] = _drawn(piece, inside.get(template, False))
                loose += [f"{where}: {said}" for said in drawn
                          if re.search(r"[^\W\d_]{2}", re.sub(r"&\w+;", "", said)) and said not in SAME]
        self.assertEqual([], loose)


def _drawn(piece: str, inside: bool) -> tuple[list[str], bool]:
    """What a fixed part of a template draws: the text between its tags and the attributes a person reads. The second
    value says whether it ends inside a tag."""
    said = []
    for n, part in enumerate(re.split(r"(<(?=[/a-z]|$)|>)", piece)):
        if part in ("<", ">"):
            inside = part == "<"
        elif inside:
            said += [m[1] for m in re.finditer(r'(?<![-\w])(?:title|aria-label|placeholder|alt|text|what|label|group)="([^"]+)"', part)]
        elif part.strip():
            said.append(part.strip())
    return said, inside


class Guest(Panel):
    id, title, section, order, source, icon = "jobs", "Início", "work", 9, "Marcos", "panel"

    def summary(self, ctx: PortalContext) -> Summary:
        return Summary("ok", text=f"guest in {ctx.language}", source=self.source)


class Chosen(branded.Case):
    """Which language answers: the page's, the host's, the project's, pt-BR."""

    def declare(self, code):
        Path(self.root, ".agents", "quenching.json").write_text(
            json.dumps({"backend": "git", "shared": {"portal": {"language": code}}}), "utf-8")

    def page(self, portal=None):
        return (portal or self.portal).handle("GET", "/", branded.AUTH | {"Cookie": f"{srv.COOKIE_NAME}={branded.TOKEN}"})[2].decode()

    def frame(self, portal=None, **headers):
        return json.loads((portal or self.portal).handle("GET", "/api/frame", branded.AUTH | headers)[2])

    def test_the_key_offers_the_languages_the_portal_speaks(self):
        entry = REGISTRY[language.KEY]
        self.assertEqual((language.DEFAULT, list(language.LANGUAGES)), (entry["default"], entry["choices"]))

    def test_a_project_that_declares_nothing_is_answered_in_pt_br(self):
        self.assertEqual((SHELL / "index.html").read_text("utf-8"), self.page())
        self.assertEqual({"code": "pt-BR", "refused": False}, self.frame()["language"])
        self.assertEqual(language.Language(), language.read(self.root))

    def test_the_project_declares_english_and_the_page_opens_in_it(self):
        self.declare("en")
        page = self.page()
        self.assertIn('<html lang="en">', page)
        self.assertIn("Loading the portal…", page)
        self.assertIn("<title>Project portal</title>", page)
        self.assertEqual({"code": "en", "refused": False}, self.frame()["language"])

    def test_a_page_keeps_the_language_it_was_drawn_in_until_it_is_loaded_again(self):
        portal = srv.Portal(self.root, branded.TOKEN, port=branded.PORT, panels=[srv.all_panels()[0]])
        self.declare("en")
        titles = [self.frame(portal, **h)["panels"][0]["title"] for h in ({}, {srv.LANGUAGE_HEADER: "pt-BR"})]
        self.assertEqual(titles, [EN[titles[1]], titles[1]])
        self.assertEqual("en", self.frame(portal, **{srv.LANGUAGE_HEADER: "pt-BR"})["language"]["code"])
        self.assertEqual(titles[0], self.frame(portal, **{srv.LANGUAGE_HEADER: "xx"})["panels"][0]["title"])

    def test_the_language_of_the_host_wins_and_one_the_portal_does_not_speak_is_refused(self):
        self.declare("pt-BR")
        portal = srv.Portal(self.root, branded.TOKEN, port=branded.PORT, panels=[], language="en")
        self.assertIn('<html lang="en">', self.page(portal))
        self.assertEqual("en", self.frame(portal)["language"]["code"])
        for code in ("fr", "", "EN"):
            with self.subTest(code=code), self.assertRaises(HostRefused) as refused:
                srv.Portal(self.root, branded.TOKEN, port=branded.PORT, panels=[], language=code)
            self.assertEqual("sp-portal-language", refused.exception.code)

    def test_a_language_the_portal_does_not_speak_is_said_and_pt_br_answers(self):
        for value in ("fr", 3, "PT-BR", ["en"]):
            with self.subTest(value=value):
                self.declare(value)
                found = language.read(self.root)
                self.assertEqual(("pt-BR", True), (found.code, found.declared))
                self.assertIn("shared.portal.language takes one of pt-BR, en", language.line(found))
                self.assertEqual({"code": "pt-BR", "refused": True}, self.frame()["language"])

    def test_the_doctor_says_the_language_and_what_is_wrong_with_it(self):
        for code, ok in (("en", True), ("fr", False)):
            self.declare(code)
            with contextlib.redirect_stdout(io.StringIO()) as out:
                doctor.run(True, self.root)
            self.assertEqual(ok, json.loads(out.getvalue())["portalLanguage"]["ok"])

    def test_a_panel_of_an_extension_reads_the_language_and_keeps_its_own_words(self):
        extension = host.Extension("acme", panels=(Guest(),), contract="1.0")
        portal = srv.Portal(self.root, branded.TOKEN, port=branded.PORT, panels=[], extensions=[extension], language="en")
        with words.speaking("en"):
            row = portal.shell()["panels"][0]
        # `Início` and `Marcos` are sentences of the core too: said by a guest they are its own
        self.assertEqual(("Início", "Marcos"), (row["title"], row["source"]))
        self.assertEqual("guest in en", row["summary"]["text"])


class Said(unittest.TestCase):
    def test_a_value_is_never_translated_and_a_sentence_with_no_entry_passes(self):
        with words.speaking("en"):
            self.assertEqual("Epic · Marcos", words.tr("Épico · {title}", title="Marcos"))
            self.assertEqual("nunca dita", words.tr("nunca dita"))
            self.assertEqual("1 story", words.trn("{n} story", "{n} stories", 1))
            self.assertEqual("Dec 8, 2026", words.day("2026-12-08"))
        self.assertEqual("08.12.2026", words.day("2026-12-08"))
        self.assertEqual("Épico · Marcos", words.tr("Épico · {title}", title="Marcos"))

    def test_an_extension_says_its_words_in_the_language_of_the_request(self):
        said = host.Words("en", {"pt-BR": {"{n} tables": "{n} tabelas"}})
        self.assertEqual("3 tabelas", said("{n} tables", n=3))
        with words.speaking("en"):
            self.assertEqual("3 tables", said("{n} tables", n=3))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_shell_reads_the_same_catalogue(self):
        page = "globalThis.document = { documentElement: { lang: 'en' } };\n" \
               f"globalThis.fetch = async (url) => (url === '/static/lang/en.json' ? {{ ok: true, json: async () => ({json.dumps(EN)}) }} : null);\n"
        numbers = re.sub(r"^import .*\n", "", (SHELL / "js" / "numbers.js").read_text("utf-8"), flags=re.M)
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp, "words.mjs")
            file.write_text(page + WORDS + numbers + """
console.log(JSON.stringify([LANGUAGE, tr("Épico · {title}", { title: "Marcos" }), trn("{n} dia", "{n} dias", 2),
  tr("Épico · {title}", { title: { node: 1 } }), ["1,500.25", "1.5", "1.500,25"].map(parseNumber), formatNumber(1.5)]));
""", "utf-8")
            done = subprocess.run(["node", str(file)], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual("", done.stderr)
        self.assertEqual(["en", "Epic · Marcos", "2 days", ["Epic · ", {"node": 1}], [1500.25, 1.5, None], "1.5"],
                         json.loads(done.stdout))


if __name__ == "__main__":
    unittest.main()
