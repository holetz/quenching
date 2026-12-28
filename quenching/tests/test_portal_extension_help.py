"""The help an extension declares (`quenching.portal.help`, contract 1.4): asked in each language when the portal starts,
listed before quenching's own, and judged piece by piece, so what is wrong costs only itself."""
import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal import extension as ex
from quenching.portal import help as helping
from quenching.portal import host, server as srv
from quenching.specs.backends.memory import MemoryBackend

TOKEN, PORT = "t0ken", 4321
HEADERS = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN}
SAID = host.Words("pt-BR", {"en": {"Fechamento": "Closing", "Como a fila anda": "How the queue moves", "Raia": "Lane"}})
ONE = (host.HelpSection("Um", ({"p": "texto"},)),)


def closing() -> host.Help:
    return host.Help(
        groups=(host.HelpGroup("run", "Operação"),),
        pages=(host.HelpPage("closing", SAID("Fechamento"), "A fila.", (
            host.HelpSection(SAID("Como a fila anda"), ({"p": "Duas tentativas."}, {"table": {"head": ("A", "B"), "rows": (("1", "2"),)}},
                                                         {"commands": (("x run", "Roda.", "no terminal"),)})),),
            group="run", facts=(("Dono", "time"),), see=("alerts", "testes", "glossario"), settings=("board",), href="#/acme", go="Abrir"),
            host.HelpPage("alerts", "Alertas", sections=ONE)),
        terms=(host.HelpEntry(SAID("Raia"), "Workers com o mesmo nó.", "closing"),),
        questions=(host.HelpEntry("Por quê?", "Porque sim.", "specs"),),
        starts=(host.HelpEntry("Gestor", "O prazo", "closing", "#/acme"),),
        notes={"git": "Os PRs vão para `hlg`."})


def acme(said=closing, **over) -> ex.Extension:
    return ex.Extension(**{"name": "acme", "contract": "1.4", "help": said, **over})


def mounted(*extensions) -> tuple[ex.Mounted, str]:
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        found = ex.mount(extensions, {"ajuda"})
    return found, err.getvalue()


class Declared(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())

    def content(self, *extensions, language="pt-BR") -> dict:
        return helping.payload(language, self.root, mounted(*extensions)[0].help)

    def test_its_pieces_come_first_in_their_places(self):
        board = host.Setting("on", "boolean", "Ligado", section="board")
        said = self.content(acme(settings=(board,), setting_sections=(host.SettingsSection("board", "Quadro"),)))
        self.assertEqual([("extension-acme", "acme"), ("extension-acme.run", "Operação")], [(g["id"], g["title"]) for g in said["groups"][:2]])
        page = said["pages"][0]
        self.assertEqual(("acme.closing", "extension-acme.run", "#/acme"), (page["id"], page["group"], page["href"]))
        self.assertEqual(["acme.alerts", "testes", "glossario"], page["see"])
        self.assertEqual([{"id": "extension-acme-board", "title": "Quadro"}], page["settings"])
        self.assertEqual([["1", "2"]], page["sections"][0]["blocks"][1]["table"]["rows"])
        self.assertEqual("extension-acme", said["pages"][1]["group"])
        self.assertEqual([("Raia", "acme.closing"), ("Por quê?", "specs"), ("Gestor", "acme.closing")],
                         [(said[name][0]["title"], said[name][0]["page"]) for name in ("terms", "questions", "starts")])
        git = next(p for p in said["pages"] if p["id"] == "git")
        self.assertEqual([{"from": "acme", "text": "Os PRs vão para `hlg`."}], git["notes"])
        self.assertEqual([], said["lost"])

    def test_it_is_asked_in_the_language_of_the_request(self):
        for language, title, section, term in (("pt-BR", "Fechamento", "Como a fila anda", "Raia"), ("en", "Closing", "How the queue moves", "Lane")):
            said = self.content(acme(), language=language)
            self.assertEqual((title, section, term), (said["pages"][0]["title"], said["pages"][0]["sections"][0]["title"], said["terms"][0]["title"]))

    def test_a_piece_declared_wrong_costs_only_itself(self):
        page = host.HelpPage
        wrong = {
            "id": page("No Way", "T", sections=ONE), "title": page("a", "", sections=ONE), "section": page("a", "T"),
            "group": page("a", "T", sections=ONE, group="none"), "href": page("a", "T", sections=ONE, href="javascript:alert(1)"),
            "used": page("good", "Outra", sections=ONE), "block": page("a", "T", sections=(host.HelpSection("S", ({"html": "<b>"},)),)),
            "width": page("a", "T", sections=(host.HelpSection("S", ({"table": {"head": ["A"], "rows": [["1", "2"]]}},)),)),
            "facts": page("a", "T", sections=ONE, facts=(("one",),)), "kind": "a page", "nan": page("a", "T", summary=float("nan"), sections=ONE)}
        for rule, piece in wrong.items():
            with self.subTest(rule=rule):
                found, err = mounted(acme(host.Help(pages=(page("good", "Boa", sections=ONE), piece))))
                shelf = found.help["pt-BR"][0]
                self.assertEqual((["acme.good"], 1), ([p["id"] for p in shelf["pages"]], shelf["lost"]))
                self.assertIn("help of acme: page 2 was left out", err)
                self.assertNotIn("alert(1)", err)
                self.assertEqual(["acme"], helping.payload("pt-BR", self.root, found.help)["lost"])

    def test_an_entry_a_note_and_a_link_that_lead_nowhere(self):
        entry = host.HelpEntry
        found, err = mounted(acme(host.Help(terms=(entry("A", ""), entry("B", "b", "gone")), notes={"gone": "x", "git": "", "specs": "ok"},
                                            starts=(entry("C", "c", href="ftp://x"),), questions=7)))
        shelf = found.help["en"][0]
        self.assertEqual(([{"title": "B", "text": "b", "page": "", "href": ""}], {"specs": "ok"}, [], []),
                         (shelf["terms"], shelf["notes"], shelf["starts"], shelf["questions"]))
        self.assertEqual(6, shelf["lost"])
        self.assertIn("a page that does not exist is named", err)

    def test_no_id_of_an_extension_takes_the_place_of_another(self):
        def one(name, page, group=""):
            groups = (host.HelpGroup(group, "G"),) if group else ()
            return ex.Extension(name, "1.4", help=host.Help(groups=groups, pages=(host.HelpPage(page, "T", sections=ONE, group=group),)))

        said = self.content(one("carga", "da-maquina"), one("a", "b-c", "b"), one("a-b", "c"))
        for name in ("pages", "groups"):
            ids = [piece["id"] for piece in said[name]]
            self.assertEqual(len(set(ids)), len(ids), ids)

    def test_stderr_names_a_piece_by_its_place_and_a_lost_link_is_counted(self):
        class Bad(host.HelpPage):
            @property
            def id(self):
                raise RuntimeError("a secret")

        good = host.HelpPage("good", "Boa", sections=ONE, see=("nowhere",), settings=("nothing",))
        found, err = mounted(acme(host.Help(pages=(good, host.HelpPage("hunter2-secret", ""), object.__new__(Bad)))))
        shelf = found.help["en"][0]
        self.assertEqual((["acme.good"], [], [], 4),
                         ([page["id"] for page in shelf["pages"]], shelf["pages"][0]["see"], shelf["pages"][0]["settings"], shelf["lost"]))
        self.assertIn("page 3 was left out", err)
        self.assertNotIn("secret", err)

    def test_a_declaration_that_fails_or_never_ends_leaves_the_help_of_quenching(self):
        def broken():
            raise SystemExit("a secret")

        def endless():
            while True:
                yield host.HelpEntry("T", "t")

        for said in (broken, lambda: None, lambda: host.Help(terms=endless())):
            found, err = mounted(acme(said))
            said = helping.payload("en", self.root, found.help)
            self.assertEqual(len(helping.pages()["pages"]), len(said["pages"]))
            self.assertEqual(["acme"], said["lost"])
            self.assertNotIn("a secret", err)

    def test_help_needs_the_contract_that_has_it(self):
        with self.assertRaises(ex.HostRefused) as refused:
            ex.mount((acme(contract="1.3"),), set())
        self.assertEqual("sp-portal-contract", refused.exception.code)
        self.assertEqual({}, ex.mount((acme(None, contract="1.0"),), set()).help)


class Old(host.Panel):
    id, title, section = "ajuda", "A nossa ajuda", "settings"

    def summary(self, ctx):
        return host.Summary("ok")


class Served(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="quenching-help-")
        self.addCleanup(shutil.rmtree, self.root, True)
        subprocess.run(["git", "init", "-q", self.root], check=True)

    def portal(self, *extensions, **over) -> srv.Portal:
        with contextlib.redirect_stderr(io.StringIO()):
            return srv.Portal(self.root, TOKEN, port=PORT, store=MemoryBackend(), extensions=extensions, **over)

    @staticmethod
    def get(portal, path, **headers):
        status, _, body = portal.handle("GET", path, {**HEADERS, **headers}, b"")
        return status, json.loads(body)

    def test_the_panel_answers_the_whole_help_and_lists_each_page_in_the_search(self):
        portal = self.portal(acme())
        status, said = self.get(portal, "/api/panels/ajuda/content")
        self.assertEqual((200, "acme.closing"), (status, said["pages"][0]["id"]))
        items = [item for item in self.get(portal, "/api/search")[1]["items"] if item["panel"] == "ajuda"]
        self.assertEqual([page["id"] for page in said["pages"]], [item["id"] for item in items])
        self.assertEqual(("Fechamento", "#/ajuda/acme.closing", "Ajuda"), (items[0]["title"], items[0]["href"], items[0]["kind"]))

    def test_a_host_that_answers_for_people_serves_it(self):
        with contextlib.redirect_stderr(io.StringIO()):
            portal = srv.Portal(self.root, caller=lambda request: host.Caller("ana"), store=MemoryBackend(), extensions=(acme(),))
        self.assertIn("ajuda", [panel.id for panel in portal.panels])

    def test_a_panel_called_ajuda_of_an_older_contract_stays_and_the_core_steps_aside(self):
        for contract, title in (("1.3", "A nossa ajuda"), ("1.4", "Ajuda")):
            portal = self.portal(ex.Extension("acme", contract, panels=(Old(),)))
            self.assertEqual([title], [panel.title for panel in portal.panels if panel.id == "ajuda"], contract)
        portal = self.portal(ex.Extension("one", "1.0", panels=(Old(),)), ex.Extension("two", "1.0", panels=(Old(),)))
        self.assertEqual(["ajuda", "two-panel-1"], [panel.id for panel in portal.panels if getattr(panel, "extension", "")])


if __name__ == "__main__":
    unittest.main()
