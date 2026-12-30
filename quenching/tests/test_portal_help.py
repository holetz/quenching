"""The help centre's content (`quenching.portal.help`, spec 3251): both languages with the same pages and the same shape, and
every command, setting and page it names one that exists, so a flow that is renamed or added turns this red."""
import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common.language import LANGUAGES
from quenching.config import guide
from quenching.portal import help as helping

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
FRONT = re.compile(r"^\| `([a-z]+)` — ", re.M)
#: The areas of quenching a person sees: the four with flows of their own, and each front of the align with `security`.
FLOWS = {"specs": "quenching-specs", "git": "quenching-git", "conhecimento": "quenching-knowledge", "componentes": "quenching-components"}
FRONTS = {"knowledge": "conhecimento", "design": "design", "components": "componentes", "ops": "operacoes", "proof": "testes",
          "toolchain": "ferramentas", "delivery": "entrega", "opensource": "codigo-aberto", "flows": "fluxos",
          "security": "seguranca"}


def texts(value):
    """Every string in `value`, wherever it is."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for inner in value.values() if isinstance(value, dict) else value:
            yield from texts(inner)


def shape(value):
    """`value` with its texts taken out: what the two languages share."""
    if isinstance(value, dict):
        return {name: shape(inner) for name, inner in value.items()}
    return [shape(inner) for inner in value] if isinstance(value, list) else ""


def commands(language: str) -> set[str]:
    """Every command the pages name: between backquotes, in a row of commands or in a line of code."""
    said, spans = helping.words(language), []
    for text in texts(said):
        spans += text.split("`")[1::2]
    for page in said["pages"].values():
        for block in (block for section in page["sections"] for block in section["blocks"]):
            spans += [row[0] for row in block.get("commands", ())] + block.get("code", "").splitlines()
    return {found for span in spans for found in re.findall(r"/quenching-[a-z]+(?: [a-z][a-z-]*)*|\bcq(?: [a-z][a-z-]*){1,2}(?![\w.])", span)}


class Content(unittest.TestCase):
    def test_both_languages_have_the_same_pages_sections_and_blocks(self):
        first, *others = (helping.words(language) for language in LANGUAGES)
        for other in others:
            self.assertEqual(shape(first), shape(other))

    def test_the_layout_and_the_words_name_the_same_things(self):
        layout, said = helping.pages(), helping.words("en")
        self.assertEqual([page["id"] for page in layout["pages"]], list(said["pages"]))
        for name in ("terms", "questions", "starts"):
            self.assertEqual(list(layout[name]), list(said[name]), name)
        self.assertEqual(layout["groups"], list(said["groups"]))
        self.assertEqual(set(layout["groups"]), {page["group"] for page in layout["pages"]})

    def test_every_block_can_be_drawn_and_no_text_is_empty(self):
        for language in LANGUAGES:
            said = helping.words(language)
            for ident, page in said["pages"].items():
                self.assertTrue(page["title"] and page["summary"] and page["sections"], ident)
                for section in page["sections"]:
                    self.assertTrue(section["title"] and section["blocks"], ident)
                    for block in section["blocks"]:
                        self.assertEqual("", helping.judge_block(block), (ident, block))
            for name in ("terms", "questions", "starts"):
                self.assertTrue(all(entry["title"] and entry["text"] for entry in said[name].values()), name)

    def test_what_is_named_exists(self):
        layout = helping.pages()
        known = {page["id"] for page in layout["pages"]} | {helping.GLOSSARY}
        sections = {section["id"] for section in guide.layout()["sections"]}
        modules = {module["name"] for module in json.loads((ROOT / "assets" / "modules.json").read_text("utf-8"))["modules"]}
        for page in layout["pages"]:
            self.assertLessEqual(set(page["see"]), known - {page["id"]}, page["id"])
            self.assertLessEqual(set(page.get("settings", ())), sections, page["id"])
            self.assertEqual(bool(page.get("vertical")), "module" in page, page["id"])
        self.assertEqual(modules, {page["module"] for page in layout["pages"] if "module" in page})
        for name in ("terms", "questions", "starts"):
            self.assertLessEqual(set(layout[name].values()), known, name)

    def test_a_setting_a_page_names_is_in_a_section_it_links_to(self):
        layout = guide.layout()
        place = {key: section["id"] for section in layout["sections"] for part in section["parts"] for key in part["keys"]}
        linked = {page["id"]: set(page.get("settings", ())) for page in helping.pages()["pages"]}
        for language in LANGUAGES:
            for ident, page in helping.words(language)["pages"].items():
                for span in re.findall(r"`([^`]+)`", json.dumps(page, ensure_ascii=False)):
                    found = {section for key, section in place.items() if key == span or key.startswith(span + ".")}
                    self.assertTrue(not found or found & linked[ident], f"{language} {ident}: {span} is in {found}")

    def test_each_vertical_has_a_page(self):
        fronts = {*FRONT.findall((SKILLS / "quenching-align" / "SKILL.md").read_text("utf-8")), "security"}
        self.assertEqual(set(FRONTS), fronts)
        verticals = {page["id"] for page in helping.pages()["pages"] if page.get("vertical")}
        self.assertEqual({*FLOWS, *FRONTS.values()}, verticals)
        self.assertEqual(12, len(verticals))

    def test_a_command_of_a_skill_is_a_flow_it_has_and_each_flow_is_in_the_help(self):
        flows = {(skill, path.stem) for skill in FLOWS.values() for path in (SKILLS / skill / "references").glob("*.md")}
        for language in LANGUAGES:
            named = set()
            for command in commands(language):
                if not command.startswith("/"):
                    continue
                skill, _, rest = command[1:].partition(" ")
                self.assertTrue((SKILLS / skill / "SKILL.md").is_file(), command)
                words = rest.split()
                if skill == "quenching-align":
                    self.assertLessEqual(set(words), {"status", *FRONTS}, command)
                elif words:
                    self.assertIn((skill, words[0]), flows, command)
                    named.add((skill, words[0]))
            self.assertEqual(set(), flows - named, f"{language}: a flow no page names")

    def test_a_verb_of_cq_exists(self):
        verbs = {command for language in LANGUAGES for command in commands(language) if not command.startswith("/")}
        self.assertLessEqual({"cq design build", "cq config machine", "cq security leak", "cq git hooks", "cq portal serve"}, verbs)
        for command in sorted(verbs):
            with self.subTest(command=command):
                self.assertEqual(0, self._help(command.split()[1:]))

    @staticmethod
    def _help(argv: list[str]) -> int:
        from importlib import machinery, util
        loader = machinery.SourceFileLoader("cq_of_the_help", str(ROOT / "assets" / "bin" / "cq"))
        cq = util.module_from_spec(util.spec_from_loader(loader.name, loader))
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            try:
                loader.exec_module(cq)
                return cq.main([*argv, "--help"]) or 0
            except SystemExit as done:
                return int(done.code or 0)


class PoPage(unittest.TestCase):
    def test_the_review_screen_leaves_the_po_page_to_the_help_and_the_page_says_each_mode(self):
        screen = (ROOT / "assets" / "portal" / "shell" / "screens" / "revisao.js").read_text("utf-8")
        self.assertNotIn("ajuda/po", screen)
        flow = (SKILLS / "quenching-specs" / "references" / "po.md").read_text("utf-8")
        modes = set(re.findall(r"^\| `([a-z]+)` \| §", flow, re.M)) - {"request"}
        for language in LANGUAGES:
            page = helping.words(language)["pages"]["po"]
            said = {row[0] for section in page["sections"] for block in section["blocks"] for row in block.get("commands", ())}
            self.assertLessEqual({f"/quenching-specs po {mode}" for mode in modes}, said, language)


class Payload(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def page(self, ident: str, language: str = "en") -> dict:
        return next(page for page in helping.payload(language, str(self.root))["pages"] if page["id"] == ident)

    def test_a_page_comes_whole_in_the_language_asked(self):
        page = self.page("testes")
        self.assertEqual(("Tests", "align", True), (page["title"], page["group"], page["vertical"]))
        self.assertEqual([{"id": "tests", "title": guide.words("en")["sections"]["tests"]["title"]}], page["settings"])
        self.assertEqual("Testes", self.page("testes", "pt-BR")["title"])
        self.assertEqual("Testes", self.page("testes", "fr")["title"])

    def test_a_vertical_says_whether_it_is_installed_only_where_that_is_known(self):
        self.assertIsNone(self.page("design")["installed"])
        manifest = self.root / ".agents" / ".quenching-deploy.json"
        manifest.parent.mkdir()
        for content, design, specs in (('{"modules": ["quenching-specs", "quenching-design"]}', True, True),
                                       ('{"modules": ["quenching-specs"]}', False, True), ("{", None, None), ("[]", None, None),
                                       ('{"modules": "all"}', None, None)):
            manifest.write_text(content, encoding="utf-8")
            self.assertEqual((design, specs), (self.page("design")["installed"], self.page("specs")["installed"]), content)


if __name__ == "__main__":
    unittest.main()
