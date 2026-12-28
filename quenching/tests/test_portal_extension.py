"""What a project adds to the portal (`quenching.portal.extension`, spec 3078): the versioned contract, the sections and
files, and a panel that breaks contained to its own place."""
import asyncio
import contextlib
import io
import json
import pathlib
import re
import sys
import tempfile
import threading
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal import extension as ex
from quenching.portal import panel as pm
from quenching.portal import settings as st
from quenching.portal import server

KIT = pathlib.Path(__file__).resolve().parents[1] / "assets" / "portal" / "shell" / "js" / "kit.js"
MAJOR, MINOR = map(int, ex.CONTRACT.split("."))
CTX = pm.PortalContext("/p", "p")


class Jobs(pm.Panel):
    id, title, section = "jobs", "Jobs", "engineering"

    def reads(self):
        return {"list": lambda ctx, q: {}}

    def writes(self):
        return {"repair": pm.Action(lambda ctx, body: {}, action="acme:operate")}


def acme(*panels, **over):
    given = {"name": "acme", "contract": ex.CONTRACT, "panels": panels,
             "sections": (ex.Section("engineering", "Engineering"),), **over}
    return ex.Extension(**given)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="quenching-extension-")
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.said = io.StringIO()
        held = contextlib.redirect_stderr(self.said)
        held.__enter__()
        self.addCleanup(held.__exit__, None, None, None)

    def file(self, name):
        path = self.dir / name
        path.write_text("export default 1;", "utf-8")
        return path

    def mount(self, *extensions, reserved=("tarefas",)):
        return ex.mount(extensions, set(reserved))

    def one(self, panel):
        return self.mount(acme(panel)).panels[0]


class Contract(Case):
    def test_the_version_offered_or_an_older_addition_mounts(self):
        for version in {ex.CONTRACT, f"{MAJOR}.0"}:
            self.assertEqual(1, len(self.mount(acme(Jobs(), contract=version)).panels))

    def test_another_version_refuses_with_the_way_out(self):
        for version, remedy in ((f"{MAJOR}.{MINOR + 1}", "cq deploy"), (f"{MAJOR + 1}.0", "cq deploy"),
                                (f"{MAJOR - 1}.9", "update the extension"), ("", "contract="), (1, "contract="),
                                (f"{ex.CONTRACT}\n", "contract=")):
            with self.subTest(version=version), self.assertRaises(ex.HostRefused) as refused:
                self.mount(acme(Jobs(), contract=version))
            self.assertEqual("sp-portal-contract", refused.exception.code)
            self.assertIn(remedy, refused.exception.remedy)

    def test_the_kit_publishes_the_same_version(self):
        self.assertEqual([ex.CONTRACT], re.findall(r'^export const CONTRACT = "([^"]+)";', KIT.read_text("utf-8"), re.M))

    def test_what_an_extension_rests_on_is_still_there(self):
        """Taking one of these away breaks an extension: it needs the first number of `CONTRACT` to move."""
        kit = KIT.read_text("utf-8")
        names = set(re.findall(r"^export (?:async )?(?:function|const|class) (\w+)", kit, re.M))
        names |= {n.strip() for line in re.findall(r"^export \{([^}]+)\}", kit, re.M) for n in line.split(",")}
        self.assertLessEqual({
            "CONTRACT", "html", "render", "useState", "useEffect", "useLayoutEffect", "useRef", "useCallback", "useMemo",
            "useErrorBoundary", "api", "ApiError", "changed", "useResource", "ResourceView", "Page", "Card", "Kpi", "SegBar", "Progress",
            "Pill", "Tag", "Dialog", "FormDialog", "Segmented", "Select", "SearchField", "Icon", "StateBadge", "RoleNote",
            "may", "Loading", "Empty", "ErrorState", "Offline", "Stale", "NotRead", "useSelection", "shortDate",
            "dayMonth", "longDate", "clock", "ago", "daysSince", "plural", "formatNumber", "parseNumber",
            "LANGUAGE", "words"}, names)
        self.assertLessEqual({"id", "title", "section", "order", "screen", "style", "source", "cli", "icon", "links",
                              "available", "summary", "inbox", "today", "renew", "reads", "writes", "search", "card"}, set(dir(pm.Panel)))
        for kind, fields in ((pm.Summary, "state waiting text source reason metrics overlap partial unset"),
                             (pm.InboxItem, "panel id title state href since kind text action unread"),
                             (pm.PortalContext, "root project read_only caller language"), (pm.Action, "run action also"),
                             (pm.CardRow, "text state href detail"), (pm.Card, "title rows unread"),
                             (pm.SearchItem, "panel id title href text kind"), (pm.Search, "items unread"),
                             (pm.Caller, "id actions person credential"), (pm.Request, "method target headers"),
                             (ex.Extension, "name contract panels sections files settings setting_sections"), (ex.Section, "id title order"),
                             (st.Setting, "key type title text section part scopes default choices fields details warning unit hint minimum maximum"),
                             (st.SettingField, "id title kind options required"), (st.SettingsSection, "id title text order")):
            self.assertLessEqual(set(fields.split()), set(kind.__dataclass_fields__), kind.__name__)


class Declaration(Case):
    def test_its_sections_stand_between_the_cores_in_their_own_order(self):
        found = self.mount(acme(sections=(ex.Section("ml", "ML", 20), ex.Section("engineering", "Engineering", 10))))
        self.assertEqual(("overview", "work", "engineering", "ml", "settings"), found.sections)
        self.assertEqual({"engineering": "Engineering", "ml": "ML"}, found.titles)

    def test_a_section_or_a_name_that_is_taken_or_malformed_refuses(self):
        for over in ({"sections": (ex.Section("work", "Mine"),)}, {"sections": (ex.Section("a", "A"), ex.Section("a", "B"))},
                     {"sections": (ex.Section("a", ""),)}, {"sections": (ex.Section("A b", "A"),)}, {"name": "Acme/.."}):
            with self.subTest(over=over), self.assertRaises(ex.HostRefused) as refused:
                self.mount(acme(**over))
            self.assertEqual("sp-portal-extension", refused.exception.code)
        with self.assertRaises(ex.HostRefused):
            self.mount(acme(), acme(sections=()))

    def test_only_declared_files_enter_the_table_by_their_exact_path(self):
        screen, style, shared = self.file("jobs.js"), self.file("jobs.css"), self.file("common.js")
        self.file("secret.js")

        class Drawn(Jobs):
            pass
        Drawn.screen, Drawn.style = screen, style
        found = self.mount(acme(Drawn(), files={"lib/common.js": shared}))
        self.assertEqual({"/screens/jobs.js": screen, "/screens/jobs.css": style, "/extensions/acme/lib/common.js": shared},
                         dict(found.files))
        self.assertEqual(("/screens/jobs.js", "/screens/jobs.css"),
                         (found.panels[0].describe()["screen"], found.panels[0].describe()["style"]))

    def test_a_shared_file_with_another_name_place_or_kind_refuses(self):
        good = self.file("common.js")
        for name, path in (("../common.js", good), ("/common.js", good), ("common.html", self.file("common.html")),
                           ("common.css", good), ("common.js", pathlib.Path("common.js")), ("common.js", str(good)),
                           ("a//b.js", good), ("common.js\n", good)):
            with self.subTest(name=name, path=path), self.assertRaises(ex.HostRefused):
                self.mount(acme(files={name: path}))


class Broken(Case):
    def reason(self, panel):
        guest = self.one(panel)
        summary, inbox, today = guest.answers(CTX)
        self.assertEqual(("unknown", [], []), (summary["state"], inbox, today))
        return guest, summary["reason"]

    def test_a_panel_that_does_not_load_is_a_placeholder_and_the_page_gets_no_message(self):
        def failing():
            raise RuntimeError("token=abc")
        found = self.mount(acme(failing, Jobs()))
        self.assertEqual(["acme-panel-1", "jobs"], [p.id for p in found.panels])
        self.assertEqual("não foi montado: RuntimeError", found.panels[0].answers(CTX)[0]["reason"])
        self.assertNotIn("token=abc", self.said.getvalue(), "nor does a log, which other people may read")
        self.assertRegex(self.said.getvalue(), r"panel 1 was not mounted: RuntimeError at .*test_portal_extension\.py:\d+")

    def test_no_value_path_or_message_of_a_panel_that_does_not_mount_is_told(self):
        """Second review, M2: the reason goes to every caller."""
        secret = "postgres://app:s3cret@db/prod"

        class Raising(Jobs):
            @property
            def links(self):
                raise AttributeError(secret)

        def odd(**fields):
            return type("Odd", (Jobs,), fields)()

        def connect():
            raise ConnectionError(secret)
        write = pm.Action(lambda ctx, body: {}, action="s3cret:operate")
        for panel in (connect, Raising(), odd(id=secret), odd(section=secret), odd(screen=pathlib.Path("/srv/s3cret/x.js")),
                      odd(screen=secret), odd(style=pathlib.Path("/srv/s3cret.txt")), odd(reads=lambda self: {secret: None}),
                      odd(writes=lambda self: {"x": write}), odd(links=(secret,)), odd(cli=type("s3cret", (), {})())):
            with self.subTest(panel=panel):
                guest, reason = self.reason(panel)
                self.assertTrue(reason.startswith("não foi montado: "), reason)
                for told in (reason, repr(guest.describe()), self.said.getvalue()):
                    self.assertNotIn("s3cret", told)
                    self.assertNotIn("/srv", told)

    def test_a_panel_that_breaks_the_contract_says_which_part(self):
        class NoTitle(Jobs):
            title = ""

        class Elsewhere(Jobs):
            section = "nowhere"

        class Shell(Jobs):
            screen = True

        class Gone(Jobs):
            screen = pathlib.Path("/nowhere/x.js")

        class Taken(Jobs):
            id = "tarefas"

        class Foreign(Jobs):
            def writes(self):
                return {"x": pm.Action(lambda ctx, body: {}, action="other:operate")}

        class Loose(Jobs):
            def writes(self):
                return {"x": lambda ctx, body: {}}

        class Named(Jobs):
            def reads(self):
                return {"../x": lambda ctx, q: {}}
        for panel, said in ((NoTitle(), "no title"), (Elsewhere(), "section"), (Shell(), "absolute path"),
                            (Gone(), "does not exist"), (Taken(), "already used"), (Foreign(), "another extension"),
                            (Loose(), "not an Action"), (Named(), "read or write name"), (object, "is not a")):
            with self.subTest(panel=panel):
                guest, reason = self.reason(panel)
                self.assertIn(said, reason)
                self.assertEqual(({}, {}, ""), (guest.reads(), guest.writes(), guest.describe()["screen"]))
        self.assertEqual("settings", self.one(Elsewhere()).section)

    def test_a_repeated_id_keeps_the_first(self):
        found = self.mount(acme(Jobs(), Jobs()))
        self.assertEqual((["jobs", "acme-panel-2"], ""), ([p.id for p in found.panels], found.panels[0].rule))

    def test_what_a_panel_answers_wrong_is_its_own_state(self):
        def answering(**methods):
            return self.one(type("Odd", (Jobs,), {name: (lambda self, ctx, v=v: v() if callable(v) else v)
                                                  for name, v in methods.items()})())

        def boom():
            raise RuntimeError("secret")
        metric = pm.Metric("a", "1")
        for found in (boom, None, {"state": "ok"}, pm.Summary("ok", text=object()), pm.Summary("ok", waiting=float("nan")),
                      pm.Summary("ok", metrics=("x",)), pm.Summary("ok", metrics=(pm.Metric("a", 1),)),
                      pm.Summary("ok", metrics=(metric, pm.Metric("b", "2", bar=(("ok", "3"),))))):
            with self.subTest(found=found):
                summary = answering(summary=found).answers(CTX)[0]
                self.assertEqual("unknown", summary["state"])
                self.assertIn("o resumo falhou", summary["reason"])
                self.assertNotIn("secret", summary["reason"] + self.said.getvalue())
        for inbox in (boom, None, [object()], [pm.InboxItem("tarefas", "1", "t")], [pm.InboxItem("jobs", "1", "t", since=3)],
                      [pm.InboxItem("jobs", "1", "t", action={"body": object()})]):
            with self.subTest(inbox=inbox):
                summary, items, _ = answering(inbox=inbox).answers(CTX)
                self.assertEqual(("ok", True, []), (summary["state"], summary["partial"], items))
        self.assertEqual([], answering(today=[pm.Event(at=None, title="t")]).answers(CTX)[2])

    def test_a_list_that_does_not_end_is_cut_and_says_so(self):
        """Second review: an endless inbox grew in its own thread."""
        taken = []

        def many(make):
            def items(self, ctx):
                for n in range(50 * ex.MAX_ITEMS):
                    taken.append(n)
                    yield make(n)
            return items
        inbox = many(lambda n: pm.InboxItem("jobs", str(n), "t"))
        summary, items, _ = self.one(type("Long", (Jobs,), {"inbox": inbox})()).answers(CTX)
        self.assertEqual((ex.MAX_ITEMS, True), (len(items), summary["partial"]))
        self.assertIn(f"cortada em {ex.MAX_ITEMS} itens", summary["reason"])
        self.assertLessEqual(len(taken), ex.MAX_ITEMS + 1)
        taken.clear()
        today = many(lambda n: pm.Event("2026-01-01T00:00:00Z", "t"))
        summary, _, events = self.one(type("Long", (Jobs,), {"today": today})()).answers(CTX)
        self.assertEqual((ex.MAX_ITEMS, False), (len(events), summary["partial"]), "what waits is all there")
        self.assertIn("cortada", summary["reason"])
        exact = [pm.InboxItem("jobs", str(n), "t") for n in range(ex.MAX_ITEMS)]
        summary = self.one(type("Full", (Jobs,), {"inbox": lambda self, ctx: exact})()).answers(CTX)[0]
        self.assertEqual((False, ""), (summary["partial"], summary["reason"]))

    def test_a_cancelled_task_and_a_log_nobody_reads_are_failures_of_the_panel_alone(self):
        """Second review, L4."""
        def cancelled(*_):
            raise asyncio.CancelledError
        panel = type("Off", (Jobs,), dict.fromkeys(("summary", "inbox", "today", "renew"), cancelled))()
        for stderr in (self.said, mock.Mock(write=mock.Mock(side_effect=BrokenPipeError)), None):
            with self.subTest(stderr=stderr), mock.patch.object(sys, "stderr", stderr):
                mounted = self.mount(acme(cancelled, panel)).panels
                self.assertEqual("CancelledError", mounted[0].rule)
                self.assertEqual("o resumo falhou: CancelledError", mounted[1].answers(CTX)[0]["reason"])
                mounted[1].renew(CTX)
        with self.assertRaises(KeyboardInterrupt):
            self.one(type("Stop", (Jobs,), {"summary": mock.Mock(side_effect=KeyboardInterrupt)})()).answers(CTX)

    def test_the_links_of_a_panel_are_read_once(self):
        panel = type("Linked", (Jobs,), {"links": iter([pm.Link("a", "A", "panel"), pm.Link("b", "B", "panel")])})()
        self.assertEqual(["a", "b"], [link["view"] for link in self.one(panel).describe()["links"]])

    def test_a_panel_nobody_set_up_is_told_from_one_that_failed(self):
        for why, unset in ((pm.NotSetUp("no profile"), True), ("the profile is wrong", False)):
            summary = self.one(type("Off", (Jobs,), {"available": lambda self, ctx, w=why: w})()).answers(CTX)[0]
            self.assertEqual((str(why), unset), (summary["reason"], summary["unset"]))


class Core(pm.Panel):
    """A panel of the core beside the extension's, whose answer no panel of an extension may take away."""

    id, title, section = "core", "Core", "work"

    def summary(self, ctx):
        return pm.Summary("attention", 1)

    def inbox(self, ctx):
        return [pm.InboxItem("core", "1", "waits")]


class Served(Case):
    def get(self, path, panel, core=None, **over):
        portal = server.Portal(str(self.dir), "t", extensions=(acme(panel, **over),), panels=[core or Core()])
        status, _, body = portal.handle("GET", path, {"host": "127.0.0.1:0", "x-quenching-token": "t"})
        self.assertEqual(200, status, body)
        return json.loads(body)

    def test_an_unread_item_comes_last_without_action_and_leaves_its_count_a_floor(self):
        items = [pm.InboxItem("jobs", "lost", "not read", state="critical", unread=True,
                              action={"label": "Go", "write": "repair"}),
                 pm.InboxItem("jobs", "1", "waits")]
        said = self.get("/api/shell", type("Lost", (Jobs,), {"inbox": lambda self, ctx: items})())
        self.assertEqual([("core", "1"), ("jobs", "1"), ("jobs", "lost")], [(i["panel"], i["id"]) for i in said["inbox"]])
        self.assertEqual(({}, True), (said["inbox"][-1]["action"], said["inbox"][-1]["unread"]))
        self.assertEqual({"core": False, "jobs": True}, {p["id"]: p["summary"]["partial"] for p in said["panels"]})

    def test_an_unread_item_of_the_core_leaves_its_own_summary_partial(self):
        core = type("Partly", (Core,), {"inbox": lambda self, ctx: [pm.InboxItem("core", "x", "lost", unread=True)]})()
        said = self.get("/api/shell", Jobs(), core)
        self.assertEqual({"core": True, "jobs": False}, {p["id"]: p["summary"]["partial"] for p in said["panels"]})

    def test_a_mark_that_is_not_true_or_false_is_a_list_that_failed(self):
        odd = type("Odd", (Jobs,), {"inbox": lambda self, ctx: [pm.InboxItem("jobs", "1", "t", unread="yes")]})()
        summary, items, _ = self.one(odd).answers(CTX)
        self.assertEqual((True, []), (summary["partial"], items))


class Older(Served):
    def test_an_extension_written_for_1_1_works_unchanged(self):
        """Only what 1.1 had: a summary, an inbox item and an event, with no search, card or unread mark."""
        older = type("Older", (Jobs,), {
            "summary": lambda self, ctx: pm.Summary("attention", 1, "one waits"),
            "inbox": lambda self, ctx: [pm.InboxItem("jobs", "1", "waits", action={"label": "Go", "write": "repair"})],
            "today": lambda self, ctx: [pm.Event("2026-01-01T00:00:00Z", "ran")]})()
        said = self.get("/api/shell", older, contract="1.1")
        summary = said["panels"][-1]["summary"]
        self.assertEqual(("attention", 1, "one waits", False, ""),
                         tuple(summary[k] for k in ("state", "waiting", "text", "partial", "reason")))
        item = next(i for i in said["inbox"] if i["panel"] == "jobs")
        self.assertEqual(({"label": "Go", "write": "repair"}, False), (item["action"], item["unread"]))
        self.assertEqual((["ran"], []), ([e["title"] for e in said["today"]], said["cards"]))
        self.assertEqual({"items": [], "unread": []}, self.get("/api/search", older, contract="1.1"))

    def test_the_search_and_the_card_are_asked_from_1_2_on(self):
        """Before 1.2 a panel's own `search` and `card` were any method of its own."""
        called = []
        own = type("Own", (Jobs,), {
            "search": lambda self, ctx: called.append("search") or pm.Search((pm.SearchItem("jobs", "7", "Nightly"),)),
            "card": lambda self, ctx: called.append("card") or pm.Card("Runs", (pm.CardRow("row"),))})()
        for contract, asked, cards, items in (("1.0", [], [], []), ("1.1", [], [], []),
                                              ("1.2", ["card", "search"], ["Runs"], ["Nightly"])):
            with self.subTest(contract=contract):
                called.clear()
                shell = self.get("/api/shell", own, contract=contract)
                search = self.get("/api/search", own, contract=contract)
                self.assertEqual((asked, cards), (called, [c["title"] for c in shell["cards"]]))
                self.assertEqual((items, []), ([i["title"] for i in search["items"]], search["unread"]))

    def test_a_panel_mounted_with_no_version_counts_as_the_oldest(self):
        own = type("Own", (Jobs,), {"section": "work", "search": lambda self, ctx: pm.Search(), "card": lambda self, ctx: None})()
        guest = ex.Guest("acme", "jobs", own)
        self.assertEqual((False, False), (guest.offers("search"), guest.offers("card")))


def listing(search):
    """A panel of the extension whose search is `search()`."""
    return type("Listed", (Jobs,), {"search": lambda self, ctx: search()})()


class Listing(pm.Panel):
    id, title, section = "core", "Core", "work"

    def search(self, ctx):
        return pm.Search((pm.SearchItem("core", "1", "Of the core", "#/core"),))


class Searched(Served):
    def search(self, panel, core=None):
        return self.get("/api/search", panel, core or Listing())

    def of_the_core_and(self, said):
        """The core's item is there whatever the extension did; the rest of the answer."""
        self.assertEqual("Of the core", said["items"][0]["title"])
        return said["items"][1:], [(u["panel"], u["what"], u["why"]) for u in said["unread"]]

    def test_items_and_kinds_not_read_of_both(self):
        found = pm.Search((pm.SearchItem("jobs", "7", "Nightly", "#/jobs", "daily", "Job"),), ("Datasets",))
        items, unread = self.of_the_core_and(self.search(listing(lambda: found)))
        self.assertEqual(([found.items[0].payload()], [("jobs", "Datasets", "")]), (items, unread))

    def test_a_search_that_raises_is_named_and_takes_nothing_else(self):
        def boom():
            raise RuntimeError("secret")
        for search in (boom, lambda: None, lambda: pm.Search((pm.SearchItem("core", "1", "not mine"),)),
                       lambda: pm.Search(unread="Datasets")):
            with self.subTest(search=search):
                items, unread = self.of_the_core_and(self.search(listing(search)))
                self.assertEqual(([], [("jobs", "Jobs")]), (items, [u[:2] for u in unread]))
                self.assertIn("a busca falhou", unread[0][2])
                self.assertNotIn("secret", unread[0][2])

    def test_a_search_that_hangs_is_left_behind(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(server, "GUEST_WAIT", 0.05):
            items, unread = self.of_the_core_and(self.search(listing(lambda: release.wait(30) and None)))
        self.assertEqual(([], [("jobs", "Jobs", "não respondeu em 0.05 s")]), (items, unread))

    def test_a_search_that_returns_too_much_is_cut_and_says_so(self):
        def endless():
            return pm.Search(pm.SearchItem("jobs", str(n), "t") for n in range(50 * ex.MAX_ITEMS))
        items, unread = self.of_the_core_and(self.search(listing(endless)))
        self.assertEqual(ex.MAX_ITEMS, len(items))
        self.assertEqual([("jobs", "Jobs", f"uma lista foi cortada em {ex.MAX_ITEMS} itens")], unread)

    def test_a_core_search_that_fails_is_named_too(self):
        def boom(self, ctx):
            raise ValueError
        said = self.search(Jobs(), type("Broken", (Listing,), {"search": boom})())
        self.assertEqual(([], [("core", "Core")]), (said["items"], [(u["panel"], u["what"]) for u in said["unread"]]))


def carding(card):
    """A panel of the extension whose card is `card()`."""
    return type("Carded", (Jobs,), {"card": lambda self, ctx: card()})()


class Shown(Core):
    def card(self, ctx):
        return pm.Card("Of the core", (pm.CardRow("row", href="#/core"),))


class Carded(Served):
    def shell(self, panel, core=None):
        return self.get("/api/shell", panel, core or Shown())

    def of_the_core_and(self, said):
        """The core's summary, queue and card are whole whatever the extension did; the rest of the cards."""
        self.assertEqual(1, said["panels"][0]["summary"]["waiting"])
        self.assertIn("core", [item["panel"] for item in said["inbox"]])
        self.assertEqual(("Of the core", "row"), (said["cards"][0]["title"], said["cards"][0]["rows"][0]["text"]))
        return said["cards"][1:]

    def test_a_card_of_each_and_none_where_none_is_given(self):
        row = pm.CardRow("Nightly", "attention", "#/jobs", "02:00")
        cards = self.of_the_core_and(self.shell(carding(lambda: pm.Card("Next runs", (row,)))))
        self.assertEqual([{"panel": "jobs", "title": "Next runs", "rows": [row.payload()], "unread": "", "note": ""}],
                         cards)
        self.assertEqual([], self.of_the_core_and(self.shell(carding(lambda: None))))
        self.assertEqual([], self.of_the_core_and(self.shell(Jobs())))

    def test_a_search_or_a_card_set_on_the_panel_itself_is_asked_too(self):
        panel = Jobs()
        panel.card = lambda ctx: pm.Card("Set", (pm.CardRow("t"),))
        panel.search = lambda ctx: pm.Search((pm.SearchItem("jobs", "1", "set"),))
        self.assertEqual(["Set"], [c["title"] for c in self.of_the_core_and(self.shell(panel))])
        self.assertEqual(["set"], [i["title"] for i in self.get("/api/search", panel, Core())["items"]])

    def test_a_card_that_raises_is_named_and_takes_nothing_else(self):
        def boom():
            raise RuntimeError("secret")
        for card in (boom, lambda: {"title": "x"}, lambda: pm.Card("x", (pm.InboxItem("jobs", "1", "t"),)),
                     lambda: pm.Card("x", (pm.CardRow("t", "odd"),))):
            with self.subTest(card=card):
                said = self.shell(carding(card))
                [drawn] = self.of_the_core_and(said)
                self.assertEqual(("jobs", []), (drawn["panel"], drawn["rows"]))
                self.assertIn("o cartão falhou", drawn["unread"])
                self.assertNotIn("secret", drawn["unread"])
                self.assertEqual("ok", said["panels"][-1]["summary"]["state"], "its summary stands")

    def test_a_card_that_hangs_leaves_the_summary_of_its_panel(self):
        release = threading.Event()
        self.addCleanup(release.set)
        with mock.patch.object(server, "GUEST_WAIT", 0.5):
            said = self.shell(carding(lambda: release.wait(30) and None))
        [drawn] = self.of_the_core_and(said)
        self.assertEqual("não respondeu em 0.5 s", drawn["unread"])
        self.assertEqual("ok", said["panels"][-1]["summary"]["state"])

    def test_a_card_that_returns_too_much_is_cut_and_says_so(self):
        def endless():
            return pm.Card("x", (pm.CardRow(str(n)) for n in range(50 * ex.MAX_ROWS)))
        [drawn] = self.of_the_core_and(self.shell(carding(endless)))
        self.assertEqual(ex.MAX_ROWS, len(drawn["rows"]))
        self.assertEqual(f"o cartão foi cortado em {ex.MAX_ROWS} linhas", drawn["note"])

    def test_a_core_card_that_fails_is_named_too(self):
        def boom(self, ctx):
            raise ValueError
        said = self.shell(Jobs(), type("Broken", (Core,), {"card": boom})())
        self.assertEqual([("core", "o cartão falhou: ValueError")], [(c["panel"], c["unread"]) for c in said["cards"]])


class Person(unittest.TestCase):
    def test_a_caller_may_do_nothing_until_the_host_says_so(self):
        self.assertEqual((frozenset(), ""), (pm.Caller("ana@x").actions, pm.Caller("ana@x").person))

    def test_a_caller_without_an_id_or_with_loose_text_for_actions_is_refused(self):
        for given in ({"id": ""}, {"id": " "}, {"id": None}, {"id": "a", "actions": "acme:operate"},
                      {"id": "a", "actions": [1]}, {"id": "a", "person": None}, {"id": "a", "actions": b"x"},
                      {"id": "a", "actions": {"acme:operate": False}}):
            with self.subTest(given=given), self.assertRaises(ValueError):
                pm.Caller(**given)

    def test_actions_given_as_an_iterator_are_read_once(self):
        """Second review, L2: the check used the iterator up, so every action was lost and a core one was let through."""
        self.assertEqual({"acme:operate"}, pm.Caller("a", iter(["acme:operate"])).actions)
        with self.assertRaises(pm.Refused):
            pm.Caller("a", (name for name in ("acme:operate", "approve")))
        with self.assertRaises(ValueError):
            pm.Caller("a", iter([1]))
        self.assertEqual(("approve",), pm.Action(lambda ctx, body: {}, "acme:operate", also=iter(["approve"])).also)

    def test_the_credential_is_never_written_out(self):
        self.assertNotIn("s3cret", repr(pm.Caller("a", credential="s3cret")))
        self.assertNotIn("s3cret", repr(pm.Request("GET", "/", {"x-token": "s3cret"})))


if __name__ == "__main__":
    unittest.main()
