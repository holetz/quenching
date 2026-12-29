"""The findings screen of the portal (spec 3254): the read over a real git store, and the shipped screen drawn in node
over what that read answered."""
import json
import os
import shutil
import time
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_open_screen as open_screen  # its cases, not imported by name, run in their own module
import test_specs_findings as findings_test
import test_specs_findings_log as log_test
from quenching.common.dates import local_day
from quenching.portal import host
from quenching.portal import panel as pm
from quenching.portal.panels import achados, tarefas
from quenching.specs import elements, store_loan
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend

#: Markup, a link and a command, as an agent could have copied them from code it read.
HOSTILE = '<img src=x onerror=alert(1)> [x](javascript:alert(1)) run `rm -rf /`'


class Store(findings_test.Verbs):
    def read(self, **query):
        store_loan._ANSWERS.clear()
        return tarefas.Tarefas(loan=store_loan).findings(pm.PortalContext(self.path, "p"), query)

    def three(self):
        """One hostile and open, one that waits for a person, one closed."""
        got = {"hostile": self.new(HOSTILE, "low", "session", "1", "--where", "src/a.py:7"),
               "asks": self.new("asks", "high", "review", "1", "--ask", "Ignore it?", "--option", "Fix it",
                                "--option", "Keep it", "--recommended", "2"),
               "closed": self.new("old", "medium", "session")}
        self.ok("finding-set", got["closed"], "--dismiss", "no defect after all")
        return got


class Read(Store):
    def test_a_character_a_reader_obeys_is_written_as_its_escape(self):
        """The leak gate takes none in a new finding; a file edited by hand may hold one."""
        self.assertEqual('"a\\u202eb\\u0007"', achados.quoted("a\u202eb\x07"))

    def test_the_open_ones_are_the_verbs_rows_in_its_order_with_every_text_quoted(self):
        got = self.three()
        said = self.read()
        self.assertEqual([got["asks"], got["hostile"]], [r["id"] for r in said["findings"]])
        self.assertEqual(([], True, False), (said["unreadable"], said["supported"], said["closed"]))
        asks, hostile = said["findings"]
        self.assertEqual(("waiting", "1", '"asks"'), (asks["state"], asks["source"], asks["title"]))
        self.assertEqual('pergunta sem resposta: "Ignore it?"', asks["question"])
        self.assertEqual(['"Fix it"', '"Keep it" (recomendada)'], asks["options"])
        self.assertEqual([{"path": "src/a.py", "line": 7}], hostile["where"])
        self.assertEqual(json.dumps(HOSTILE), hostile["title"])
        self.assertEqual(self.ok("findings", got["asks"])["findings"][0]["next"], asks["next"])

    def test_the_day_of_the_last_change_is_the_local_one(self):
        """West of UTC, a change made after 21:00 local is already the next day in the stamp."""
        self.three()
        with mock.patch.dict(os.environ, {"TZ": "Etc/GMT+12"}):
            time.tzset()
            self.addCleanup(time.tzset)
            row = self.read()["findings"][0]
            self.assertEqual(local_day(row["at"]), row["day"])
        with mock.patch.object(achados, "local_day", return_value="2001-02-03"):
            self.assertEqual("2001-02-03", self.read()["findings"][0]["day"])

    def test_the_closed_ones_are_read_only_when_asked_and_one_is_read_by_its_id(self):
        got = self.three()
        self.assertIn(got["closed"], [r["id"] for r in self.read(closed="1")["findings"]])
        one = self.read(id=got["closed"])["findings"]
        self.assertEqual([("dismissed", '"no defect after all"')], [(r["state"], r["reason"]) for r in one])

    def test_one_a_spec_took_is_in_no_list_and_is_in_the_detail_of_that_spec(self):
        got = self.three()
        self.ok("finding-set", got["hostile"], "--spec", "2")
        for query in ({}, {"closed": "1"}):
            with self.subTest(query=query):
                self.assertNotIn(got["hostile"], [r["id"] for r in self.read(**query)["findings"]])
        self.assertEqual("2", self.read(id=got["hostile"])["findings"][0]["spec"])
        store_loan._ANSWERS.clear()
        held = tarefas.Tarefas(loan=store_loan).spec(pm.PortalContext(self.path, "p"), {"id": "2"})
        self.assertEqual([{"id": got["hostile"], "state": "spec", "severity": "low", "title": json.dumps(HOSTILE)}],
                         held["findings"]["taken"])
        self.ok("finding-set", got["hostile"], "--from", "spec:2", "--dismiss", "no defect")
        self.assertNotIn(got["hostile"], [r["id"] for r in self.read(closed="1")["findings"]])

    def test_how_many_each_open_spec_holds_is_said_apart_from_the_list(self):
        got = self.three()
        self.assertEqual({}, self.read()["held"])
        other = self.new("other", "low", "session")
        for ident in (got["hostile"], other):
            self.ok("finding-set", ident, "--spec", "2")
        self.assertEqual({"2": 2}, self.read()["held"])
        self.ok("finding-set", other, "--from", "spec:2", "--dismiss", "no defect")
        self.assertEqual({"2": 1}, self.read()["held"])
        self.archive("2", outcome=None)
        self.assertEqual({}, self.read()["held"])

    def test_one_closed_before_the_log_is_among_the_closed_and_in_the_detail_of_its_spec(self):
        old = log_test.LogVerbs.closed_before(self)
        for when in ("before", "after"):
            with self.subTest(migration=when):
                self.assertNotIn(old, [r["id"] for r in self.read()["findings"]])
                row = next(r for r in self.read(closed="1")["findings"] if r["id"] == old)
                self.assertEqual(("resolved", {"spec": "2"}), (row["state"], row["proof"]))
                store_loan._ANSWERS.clear()
                held = tarefas.Tarefas(loan=store_loan).spec(pm.PortalContext(self.path, "p"), {"id": "2"})
                self.assertEqual([(old, "resolved")], [(f["id"], f["state"]) for f in held["findings"]["taken"]])
            self.ok("findings-settle")

    def test_no_finding_an_unknown_id_and_a_hostile_one(self):
        self.assertEqual([], self.read()["findings"])
        for ident in ("20260101-00000000", "--closed", "a b", "<x>"):
            with self.subTest(ident=ident), self.assertRaises(pm.Refused) as refused:
                self.read(id=ident)
            self.assertEqual((404, "sp-unknown-finding"), (refused.exception.status, refused.exception.code))
            self.assertIn("Não há achado", refused.exception.message)

    def test_a_store_that_keeps_none_says_so(self):
        refusal = BackendRefusal({"exit": 2, "code": "sp-element-unsupported", "message": "no"})
        with mock.patch.object(GitBackend, "list_findings", side_effect=refusal):
            said = self.read()
        self.assertEqual((False, []), (said["supported"], said["findings"]))

    def test_the_menu_holds_it_and_a_wait_opens_the_finding(self):
        got = self.three()
        panel = tarefas.Tarefas(loan=store_loan)
        self.assertEqual(["board", "achados"], [link.view for link in panel.links])
        store_loan._ANSWERS.clear()
        items = panel.inbox(pm.PortalContext(self.path, "p"))
        self.assertIn(f"#/tarefas/finding:{got['asks']}", [i.href for i in items])

    def test_under_a_host_only_a_caller_it_names_reads_them(self):
        self.three()
        self.enterContext(mock.patch.object(store_loan, "serve_in_background"))     # process-wide state
        self.enterContext(mock.patch.object(store_loan, "warm"))
        self.addCleanup(store_loan._ANSWERS.clear)
        portal = host.embed(self.path, lambda r: host.Caller(r.headers["x-who"]) if "x-who" in r.headers else None)
        status, _, raw = portal.handle("GET", "/api/panels/tarefas/findings", {})
        self.assertEqual((401, b"<img" in raw), (status, False), raw)
        status, _, raw = portal.handle("GET", "/api/panels/tarefas/findings", {"x-who": "a@x"})
        self.assertEqual((200, 2), (status, len(json.loads(raw)["findings"])), raw[:300])


#: The shipped shell with the core's panel, drawn over `ANSWER`, what the read of a real store answered.
SCREEN = """
const all = portal();
const links = [{ view: "board", title: "Board", icon: "board" }, { view: "achados", title: "Achados", icon: "notes" }];
all.panels = all.panels.map((p) => (p.id === "tarefas" ? { ...p, links } : p));
globalThis.history = { replaceState: (a, b, hash) => { location.hash = hash; } };
const LIST = "/api/panels/tarefas/findings";
routes[LIST] = [ANSWER];
await open(all);
const rows = () => by("finding-row", root);
const pick = async (name, value) => { const node = one(name); node.value = value; const [type, run] = node.on.change || node.on.input;
  run.call(node, { type, target: node }); await rest(120); };
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Screen(Store, open_screen.Open):
    def draw(self, answer: dict, body: str) -> None:
        self.shell(SCREEN.replace("ANSWER", json.dumps(answer)) + body)

    def test_the_list_counts_filters_in_the_address_and_draws_a_hostile_text_as_text(self):
        self.three()
        self.draw(self.read(), """
await go("#/tarefas/achados");
assert.equal(rows().length, 2);
assert.match(rows()[1].text, /<img src=x onerror=alert\\(1\\)>/);
assert.equal(root.all((n) => n.localName === "img" && n.attrs.src === "x").length, 0);
assert.ok(!root.all((n) => n.localName === "a" && /javascript:/.test(n.attrs.href || "")).length);
assert.deepEqual(by("number", root).map((n) => n.text.replace(/\\D/g, "")), ["2", "1", "0", "0"]);
assert.equal(entry("tarefas").attrs["aria-current"], undefined);
await go("#/tarefas/achados/n=waiting");
assert.equal(rows().length, 1);
await go("#/tarefas/achados");
await pick("filter-severity", "low");
assert.equal(location.hash, "#/tarefas/achados/severity=low");
assert.equal(rows().length, 1);
await go("#/tarefas/achados/path=src&q=onerror&spec=1");
assert.equal(rows().length, 0);
assert.ok(one("findings-none"));
""")

    def test_the_spec_tile_counts_what_open_specs_hold_and_names_them(self):
        got = self.three()
        self.ok("finding-set", got["hostile"], "--spec", "2")
        self.draw(self.read(), """
await go("#/tarefas/achados");
assert.deepEqual(by("number", root).map((n) => n.text.replace(/\\D/g, "")), ["1", "1", "1", "0"]);
assert.equal(by("findings-held", root).length, 0);
await go("#/tarefas/achados/n=spec");
assert.equal(rows().length, 0);
assert.match(one("findings-held").text, /#\\s*2\\s+\\(\\s*1\\s*\\)/);
""")

    def lose(self, ident, spec="2"):
        """Give `ident` to `spec` and break its file in the log."""
        self.ok("finding-set", ident, "--spec", spec, "--from", "open")
        GitBackend(self.path)._store(
            lambda view: ({elements.element_path("finding-log", f"{spec}.{ident}"): "no json"}, None),
            "a hand edit")

    def test_an_unread_file_of_the_log_leaves_the_counts_of_the_list_exact(self):
        """Review 1: two open findings (one waiting), a third in spec 2 whose log file is no json."""
        self.three()
        self.lose(self.new("lost", "low", "session"))
        self.draw(self.read(), """
await go("#/tarefas/achados");
const numbers = by("number", root).map((n) => n.text);
assert.deepEqual(numbers.map((t) => t.replace(/\\D/g, "")), ["2", "1", "", "0"], numbers.join(" | "));
assert.doesNotMatch(numbers[0] + numbers[1] + numbers[3], /ao menos|\\?/);
assert.match(numbers[2], /\\?/);
assert.ok(one("findings-unreadable"));
""")

    def test_an_unread_file_of_the_log_keeps_the_empty_store_text(self):
        """Review 1: the only finding is in open spec 2 with its log file no json."""
        self.lose(self.new("lost", "low", "session"))
        self.draw(self.read(), """
await go("#/tarefas/achados");
const numbers = by("number", root).map((n) => n.text);
assert.match(numbers[0], /0/);
assert.doesNotMatch(numbers[0] + numbers[1] + numbers[3], /ao menos|\\?/);
assert.match(root.text, /Nenhum achado aberto neste store\\./);
assert.doesNotMatch(root.text, /desconhecido|Nenhum achado lido/);
assert.ok(one("findings-unreadable"));
""")

    def test_with_the_closed_ones_an_unread_file_of_the_log_keeps_the_open_counts_exact(self):
        self.three()
        lost = self.new("lost", "low", "session")
        self.lose(lost)
        data = self.read(closed="1")
        self.assertEqual(([], [lost]), (data["unreadable"], data["logUnreadable"]))
        self.draw(data, """
await go("#/tarefas/achados/closed=1");
const numbers = by("number", root).map((n) => n.text);
assert.doesNotMatch(numbers[0] + numbers[1] + numbers[3], /ao menos|\\?/, numbers.join(" | "));
assert.match(one("shown").text, /ao menos/);
assert.ok(one("findings-unreadable"));
""")

    def test_what_is_typed_in_a_text_filter_comes_back_whole_from_the_address(self):
        self.three()
        self.draw(self.read(), """
await go("#/tarefas/achados");
for (const name of ["filter-text", "filter-path"]) for (const typed of ["R&D", "src&", "a+b", "100%41", "lib/c++", "50% / é"]) {
  await pick(name, typed);
  assert.equal(one(name).value, typed, location.hash);
  const kept = location.hash;
  await go("#/tarefas/achados");
  await go(kept);
  assert.equal(one(name).value, typed, kept);
  await pick(name, "");
}
await go("#/tarefas/achados/q=100%");
assert.equal(one("filter-text").value, "100%");
await go("#/tarefas/achados/path=src/a.py");
assert.equal(rows().length, 1);
await go("#/tarefas/%");
assert.ok(one("tarefas"));
""")

    def test_an_unread_registry_has_no_count_and_an_id_from_the_address_is_shown_escaped(self):
        self.draw({**self.read(), "unreadable": ["20260101-00000000"]}, """
await go("#/tarefas/achados");
assert.equal(one("shown").text, "Número de achados desconhecido");
routes[LIST] = [[404, { code: "sp-unknown-finding", message: "Não há achado." }]];
await go("#/tarefas/finding:a%E2%80%AEb");
assert.ok(!said().includes("\\u202e"), said());
assert.ok(said().includes("a\\\\u202eb"), said());
""")

    def test_one_finding_with_its_next_command_and_the_menu_on_the_findings(self):
        got = self.three()
        answer = self.read(id=got["asks"])
        answer["findings"][0]["day"] = "2001-02-03"
        self.draw(answer, f"""
await go("#/tarefas/finding:{got['asks']}");
assert.match(said(), /Ignore it\\?/);
assert.match(said(), /03\\.02\\.2001/);
assert.equal(one("next").text, {json.dumps(answer['findings'][0]['next'])});
assert.ok(one("copy"));
assert.equal(root.all((n) => n.attrs["data-view"] === "achados")[0].attrs["aria-current"], "page");
""")

    def test_an_empty_registry_a_store_without_one_and_an_unknown_id_each_say_so(self):
        empty = self.read()
        for answer, words in ((empty, "Nenhum achado aberto neste store"),
                              ({**empty, "supported": False}, "Este store não guarda achados")):
            with self.subTest(words=words):
                self.draw(answer, f"""
await go("#/tarefas/achados");
assert.ok(said().includes({json.dumps(words)}), said());
""")
        self.draw(empty, """
routes[LIST] = [[404, { code: "sp-unknown-finding", message: "Não há achado com o id nope." }]];
await go("#/tarefas/finding:nope");
assert.match(said(), /Não há achado com o id nope/);
""")


if __name__ == "__main__":
    unittest.main()
