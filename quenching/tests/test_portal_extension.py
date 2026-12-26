"""What a project adds to the portal (`quenching.portal.extension`, spec 3078): the versioned contract, the sections and
files, and a panel that breaks contained to its own place."""
import contextlib
import io
import pathlib
import re
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.portal import extension as ex
from quenching.portal import panel as pm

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
            "dayMonth", "longDate", "clock", "ago", "daysSince", "plural", "formatNumber", "parseNumber"}, names)
        self.assertLessEqual({"id", "title", "section", "order", "screen", "style", "source", "cli", "icon", "links",
                              "available", "summary", "inbox", "today", "renew", "reads", "writes"}, set(dir(pm.Panel)))
        for kind, fields in ((pm.Summary, "state waiting text source reason metrics overlap partial unset"),
                             (pm.InboxItem, "panel id title state href since kind text action"),
                             (pm.PortalContext, "root project read_only caller"), (pm.Action, "run action also"),
                             (pm.Caller, "id actions person credential"), (pm.Request, "method target headers"),
                             (ex.Extension, "name contract panels sections files"), (ex.Section, "id title order")):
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
        self.assertIn("token=abc", self.said.getvalue(), "the terminal of the host says why")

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
        for panel, said in ((NoTitle(), "no title"), (Elsewhere(), "engineering"), (Shell(), "absolute path"),
                            (Gone(), "does not exist"), (Taken(), "already used"), (Foreign(), "another extension"),
                            (Loose(), "not an Action"), (Named(), "read or write name"), (object, "is not a")):
            with self.subTest(panel=panel):
                guest, reason = self.reason(panel)
                self.assertIn(said, reason)
                self.assertEqual(({}, {}, ""), (guest.reads(), guest.writes(), guest.describe()["screen"]))
        self.assertEqual("settings", self.one(Elsewhere()).section)

    def test_a_repeated_id_keeps_the_first(self):
        found = self.mount(acme(Jobs(), Jobs()))
        self.assertEqual((["jobs", "acme-panel-2"], ""), ([p.id for p in found.panels], found.panels[0].reason))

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

    def test_a_panel_nobody_set_up_is_told_from_one_that_failed(self):
        for why, unset in ((pm.NotSetUp("no profile"), True), ("the profile is wrong", False)):
            summary = self.one(type("Off", (Jobs,), {"available": lambda self, ctx, w=why: w})()).answers(CTX)[0]
            self.assertEqual((str(why), unset), (summary["reason"], summary["unset"]))


class Person(unittest.TestCase):
    def test_a_caller_may_do_nothing_until_the_host_says_so(self):
        self.assertEqual((frozenset(), ""), (pm.Caller("ana@x").actions, pm.Caller("ana@x").person))

    def test_a_caller_without_an_id_or_with_loose_text_for_actions_is_refused(self):
        for given in ({"id": ""}, {"id": " "}, {"id": None}, {"id": "a", "actions": "acme:operate"},
                      {"id": "a", "actions": [1]}, {"id": "a", "person": None}):
            with self.subTest(given=given), self.assertRaises(ValueError):
                pm.Caller(**given)

    def test_the_credential_is_never_written_out(self):
        self.assertNotIn("s3cret", repr(pm.Caller("a", credential="s3cret")))
        self.assertNotIn("s3cret", repr(pm.Request("GET", "/", {"x-token": "s3cret"})))


if __name__ == "__main__":
    unittest.main()
