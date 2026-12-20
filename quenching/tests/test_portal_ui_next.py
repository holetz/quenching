"""The new interface's asset contract (served under `/ui/`): virtual list, shell, views, read-only.

The old page keeps its own contract in `test_portal_ui.py`; this file pins only `assets/portal/ui/`.
"""

import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import backends as backends_mod
from quenching.specs import portal as portal_mod
from quenching.specs.backends.memory import MemoryBackend

ASSETS = portal_mod.static_dir()
UI = ASSETS / "ui"
HOST = {"Host": "127.0.0.1:4321"}
NODE = shutil.which("node")


def read(name):
    return (UI / name).read_text(encoding="utf-8")


class VirtualList(unittest.TestCase):
    def test_the_list_ships_as_a_plain_script(self):
        js = read("vlist.js")
        self.assertIn("root.QVList = api", js)
        for needle in ("innerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(needle, js)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_window_holds_a_small_fraction_of_1300_rows(self):
        script = (
            "const {range}=require(process.argv[1]);"
            "const o=(s,c=1300)=>range({count:c,rowHeight:40,scrollTop:s,viewport:600,overscan:6});"
            "console.log(JSON.stringify({top:o(0),mid:o(20000),end:o(1300*40-600),none:o(0,0),neg:o(-50),"
            "one:o(0,1)}));"
        )
        out = subprocess.run([NODE, "-e", script, str(UI / "vlist.js")], capture_output=True,
                             text=True, check=True, timeout=30).stdout
        r = json.loads(out)
        self.assertEqual(r["top"], {"start": 0, "end": 21, "offset": 0, "total": 52000})
        self.assertEqual((r["mid"]["start"], r["mid"]["end"]), (494, 521))
        self.assertEqual(r["mid"]["offset"], 494 * 40)
        self.assertEqual(r["end"]["end"], 1300)
        self.assertLess(r["end"]["end"] - r["end"]["start"], 30)
        self.assertEqual(r["none"], {"start": 0, "end": 0, "offset": 0, "total": 0})
        self.assertEqual(r["neg"]["start"], 0)
        self.assertEqual(r["one"], {"start": 0, "end": 1, "offset": 0, "total": 40})
        for key in ("top", "mid", "end"):
            self.assertLess(r[key]["end"] - r[key]["start"], 80)


class SpecMarkdown(unittest.TestCase):
    """The detail renders each section through `markdown.js`, node by node, instead of a `<pre>`."""
    JS = read("markdown.js")

    def test_the_detail_renders_sections_through_the_script_loaded_before_the_shell(self):
        html = read("index.html")
        self.assertLess(html.index("/ui/markdown.js"), html.index("/ui/ui.js"))
        self.assertIn("root.QMarkdown = api", self.JS)
        shell = read("ui.js")
        self.assertIn("window.QMarkdown.render(sec.body, h)", shell)
        self.assertNotIn('h("pre", {}, sec.body)', shell)
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        status, _, body = portal.handle("GET", "/ui/markdown.js", HOST)
        self.assertEqual((status, body), (200, (UI / "markdown.js").read_bytes()))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_safe_subset_is_built_node_by_node(self):
        src = "\n".join([
            "# Título", "", "Texto com **negrito**, `código`, ~~velho~~, _ênfase_ e foo_bar_baz.", "",
            "- [x] feita", "- [ ] aberta", "1. um", "", "```", "<b>cru</b>", "```", "",
            "| a | b |", "| --- | --- |", "| 1 | 2 |", "", "> citação", "", "---", "",
            "[ok](https://example.org) e [mau](javascript:alert)",
        ])
        script = (
            "const {render}=require(process.argv[1]);"
            "const h=(tag,attrs,...kids)=>{const n={tag,attrs:attrs||{},kids:[]};"
            "n.append=(...k)=>{n.kids.push(...k.flat().filter((x)=>x!=null&&x!==false));};"
            "n.append(...kids);return n;};"
            "const strip=(n)=>typeof n==='string'?n:{tag:n.tag,attrs:n.attrs,kids:n.kids.map(strip)};"
            "console.log(JSON.stringify(strip(render(process.argv[2],h))));"
        )
        out = subprocess.run([NODE, "-e", script, str(UI / "markdown.js"), src], capture_output=True,
                             text=True, check=True, timeout=30).stdout
        root = json.loads(out)
        self.assertEqual((root["tag"], root["attrs"]), ("div", {"class": "md"}))
        self.assertEqual([k["tag"] for k in root["kids"]],
                         ["h2", "p", "ul", "ol", "pre", "table", "blockquote", "hr", "p"])
        para = root["kids"][1]["kids"]
        self.assertEqual([k["tag"] for k in para if isinstance(k, dict)], ["strong", "code", "del", "em"])
        self.assertTrue(para[-1].endswith(" e foo_bar_baz."))
        boxes = [li["kids"][0]["attrs"] for li in root["kids"][2]["kids"]]
        self.assertEqual([(b["type"], b["checked"]) for b in boxes], [("checkbox", True), ("checkbox", False)])
        self.assertEqual(root["kids"][4]["kids"][0]["kids"], ["<b>cru</b>"])
        links = root["kids"][8]["kids"]
        self.assertEqual(links[0]["attrs"]["href"], "https://example.org")
        self.assertEqual(links[1:], [" e ", "mau"])


class Shell(unittest.TestCase):
    def test_the_page_is_served_under_ui_with_the_strict_csp(self):
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        for name in ("index.html", "ui.css", "ui.js", "vlist.js"):
            with self.subTest(name=name):
                status, headers, body = portal.handle("GET", f"/ui/{name}", HOST)
                self.assertEqual(status, 200)
                self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
                self.assertEqual(body, (UI / name).read_bytes())

    def test_the_document_has_one_h1_a_sidebar_menu_and_no_inline_code(self):
        html = read("index.html")
        self.assertEqual(html.count("<h1"), 1)
        self.assertIn('<aside class="side">', html)
        self.assertIn('lang="pt-BR"', html)
        self.assertLess(html.index("/ui/vlist.js"), html.index("/ui/ui.js"))
        self.assertNotRegex(html, r"<script(?![^>]*\bsrc=)")
        self.assertNotRegex(html, r"\sstyle=|\son[a-z]+=")
        ids = re.findall(r'\bid="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        for view in ("board", "list", "human", "epics", "gantt"):
            self.assertIn(f'href="#/{view}" data-view="{view}"', html)

    def test_the_stylesheet_has_the_delimited_token_block(self):
        def tokens(css):
            return css[css.index("/* ── tokens:"):css.index("/* ── end tokens ── */")]
        self.assertIn("generated from design-system/tokens.json", tokens(read("ui.css")))

    def test_every_var_the_stylesheet_reads_is_declared(self):
        css = read("ui.css")
        declared = set(re.findall(r"--([\w-]+)\s*:", css))
        used = set(re.findall(r"var\(--([\w-]+)", css))
        self.assertEqual(sorted(used - declared), [])


class Client(unittest.TestCase):
    JS = read("ui.js")

    def test_the_client_is_read_only_and_builds_no_html(self):
        for needle in ("innerHTML", "insertAdjacentHTML", "document.write", "POST", "body:",
                       "X-Quenching-Token", "sessionStorage", "localStorage", 'setAttribute("style"'):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.JS)

    def test_it_reads_the_same_routes_as_the_current_page_and_watches_the_events(self):
        for route in ('api("projects", "")', 'api("specs")', 'api("human")', 'api("epics")'):
            self.assertIn(route, self.JS)
        self.assertIn('new EventSource("/api/events")', self.JS)
        self.assertIn("EventSource", self.JS)

    def test_the_board_and_the_ranking_mount_virtual_lists(self):
        self.assertIn("window.QVList.mount", self.JS)
        self.assertGreaterEqual(self.JS.count("mountLater("), 3)  # definition + board + ranking

    def test_the_six_views_are_routed_and_read_their_own_endpoint(self):
        routes = re.search(r"const ROUTES = \{([^}]*)\}", self.JS).group(1)
        for view in ("board", "list", "spec", "human", "epics", "gantt"):
            self.assertRegex(routes, rf"\b{view}:")
        for route in ('api("specs/"', 'api("schedule")', 'api("epics")', 'api("human")'):
            self.assertIn(route, self.JS)

    def test_the_gantt_draws_only_the_visible_rows_from_the_servers_schedule(self):
        gantt = self.JS[self.JS.index("async function viewGantt"):self.JS.index("const pendingPaint")]
        self.assertIn("QVList.range(", gantt)
        self.assertIn("createElementNS", self.JS)
        self.assertIn("earliestStart", gantt)

    def test_the_board_has_three_columns_with_their_pt_br_labels(self):
        self.assertIn('["backlog", "andamento", "concluido"]', self.JS)
        for label in ('"Backlog"', '"Em andamento"', '"Concluído"'):
            self.assertIn(label, self.JS)
        board = self.JS[self.JS.index("function boardColumns"):self.JS.index("function viewRanking")]
        self.assertIn("state.columns", board)
        self.assertNotIn("state.stages", board)  # the stages still feed the pills and the Gantt

    def test_each_card_carries_its_stage_the_human_and_the_delivery_in_pt_br(self):
        cards = self.JS[self.JS.index("function badgeOf"):self.JS.index("const rankOf")]
        for text in ("capturada", "em desenvolvimento", "pronta", "aprovada", "em execução",
                     "aguardando conclusão", "PR aberto", "bloqueada",
                     "em develop", "em produção", '"release "'):
            with self.subTest(text=text):
                self.assertIn(text, cards)
        card = self.JS[self.JS.index("function cardOf"):self.JS.index("function viewRanking")]
        self.assertIn("s.needsYou", card)
        self.assertIn('"precisa de você"', card)

    def test_the_head_counts_filters_and_never_warns(self):
        head = self.JS[self.JS.index("function boardHead"):self.JS.index("function viewBoard")]
        self.assertIn("state.onlyNeeds = !state.onlyNeeds", head)
        self.assertIn('"aria-pressed"', head)
        self.assertIn("concludedRecent", head)
        self.assertIn('"insufficient-history"', head)
        self.assertIn("histórico insuficiente", head)
        self.assertNotIn("hot", head)
        self.assertNotIn("WIP", self.JS)

    def test_the_backlog_follows_the_ranking_and_concluded_opens_on_the_window(self):
        cols = self.JS[self.JS.index("function boardColumns"):self.JS.index("function boardHead")]
        self.assertIn('by.get("backlog").sort((a, b) => rankOf(a) - rankOf(b))', cols)
        self.assertIn("concludedSince", cols)
        self.assertIn("state.allDone", cols)

    def test_the_decidir_view_also_lists_the_prs_waiting_for_the_merge(self):
        human = self.JS[self.JS.index("async function viewHuman"):self.JS.index("async function viewEpics")]
        for queue in ("Tarefas bloqueadas", "Aguardando aprovação", "Aguardando merge", "Membros de épicos"):
            self.assertIn(queue, human)

    def test_the_human_queues_are_virtual_lists_of_fixed_height(self):
        human = self.JS[self.JS.index("function queue("):self.JS.index("async function viewHuman")]
        self.assertIn("mountLater(list", human)
        self.assertIn("LROW", human)



class ModulesPage(unittest.TestCase):
    """`#/modules` (M9): the only file of the new interface that writes, and only the deploy."""
    JS = read("deploy.js")

    def test_the_page_is_served_linked_from_the_menu_and_loaded_before_the_shell(self):
        html = read("index.html")
        self.assertIn('href="#/modules" data-view="modules"', html)
        self.assertLess(html.index("/ui/deploy.js"), html.index("/ui/ui.js"))
        self.assertIn('href="/ui/deploy.css"', html)
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        for name in ("deploy.js", "deploy.css"):
            with self.subTest(name=name):
                status, headers, body = portal.handle("GET", f"/ui/{name}", HOST)
                self.assertEqual((status, body), (200, (UI / name).read_bytes()))

    def test_it_registers_the_view_the_shell_routes_to(self):
        self.assertIn("window.QUIViews.modules = view", self.JS)
        shell = read("ui.js")
        self.assertIn("ROUTES[route.view] || extraView(route.view)", shell)
        self.assertIn("window.QUIViews", shell)

    def test_it_reads_the_plan_and_writes_only_the_confirmed_deploy(self):
        self.assertIn('api("modules")', self.JS)
        self.assertIn('"deploy-plan?modules="', self.JS)
        self.assertEqual(self.JS.count('method: "POST"'), 1)
        self.assertIn('request(base(), "deploy", { modules: selection(), planId: plan.planId })', self.JS)
        self.assertIn('"sp-deploy-plan-changed"', self.JS)
        self.assertEqual(set(re.findall(r'request\(base\(\), "([^"?]+)', self.JS)), {"deploy-plan", "deploy"})
        self.assertEqual(re.findall(r'\bapi\("([^"]+)"', self.JS), ["modules"])

    def test_it_builds_no_html_keeps_no_token_and_no_flag_that_skips_a_refusal(self):
        for needle in ("innerHTML", "insertAdjacentHTML", "document.write", "X-Quenching-Token",
                       "sessionStorage", "localStorage", 'setAttribute("style"', "force",
                       "allow-regress", "allowRegress", "prune", "remove:"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.JS)

    def test_the_stylesheet_reads_only_variables_ui_css_declares(self):
        declared = set(re.findall(r"--([\w-]+)\s*:", read("ui.css")))
        used = set(re.findall(r"var\(--([\w-]+)", read("deploy.css")))
        self.assertEqual(sorted(used - declared), [])

class SettingsPage(unittest.TestCase):
    """`#/settings` (M8): writes only `POST /api/settings`, previewing before it confirms."""
    JS = read("settings.js")

    def test_the_page_is_served_linked_from_the_menu_and_loaded_before_the_shell(self):
        html = read("index.html")
        self.assertIn('href="#/settings" data-view="settings"', html)
        self.assertLess(html.index("/ui/settings.js"), html.index("/ui/ui.js"))
        self.assertIn('href="/ui/settings.css"', html)
        self.assertIn("window.QUIViews.settings = view", self.JS)
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        for name in ("settings.js", "settings.css"):
            with self.subTest(name=name):
                status, _, body = portal.handle("GET", f"/ui/{name}", HOST)
                self.assertEqual((status, body), (200, (UI / name).read_bytes()))

    def test_it_writes_only_settings_and_only_after_a_preview(self):
        self.assertEqual(self.JS.count('method: "POST"'), 1)
        self.assertIn('"/api/settings"', self.JS)
        self.assertEqual(re.findall(r'\bapi\("([^"]+)"', self.JS), ["settings", "config"])
        self.assertEqual(self.JS.split("(function", 1)[1].count("confirm: true"), 1)
        confirm = self.JS[self.JS.index('confirm.addEventListener("click"'):]
        self.assertIn("if (!pending) return;", confirm)
        self.assertIn('{ ...pending, confirm: true }', confirm)

    def test_it_offers_only_the_project_and_local_layers(self):
        self.assertIn('{ project: ', self.JS)
        self.assertNotIn('"user"', self.JS)
        self.assertNotIn('"branch"', self.JS.split("const LAYERS")[1].split("\n")[0])

    def test_it_builds_no_html_and_keeps_no_token(self):
        for needle in FORBIDDEN:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.JS)

    def test_the_stylesheet_reads_only_variables_ui_css_declares(self):
        declared = set(re.findall(r"--([\w-]+)\s*:", read("ui.css")))
        used = set(re.findall(r"var\(--([\w-]+)", read("settings.css")))
        self.assertEqual(sorted(used - declared), [])


FORBIDDEN = ("innerHTML", "insertAdjacentHTML", "document.write", "X-Quenching-Token", "sessionStorage",
             "localStorage", 'setAttribute("style"', "force", "allow-regress", "allowRegress")


class WritePages(unittest.TestCase):
    """`#/capture`, `#/reorder`, `#/push` (M7): each page calls only its own verb."""
    JS = read("write.js")

    def test_the_pages_are_served_linked_from_the_menu_and_loaded_before_the_shell(self):
        html = read("index.html")
        for view in ("capture", "reorder", "push"):
            self.assertIn(f'href="#/{view}" data-view="{view}"', html)
            self.assertIn(f"window.QUIViews.{view} = {view}", self.JS)
        self.assertLess(html.index("/ui/write.js"), html.index("/ui/ui.js"))
        self.assertIn('href="/ui/write.css"', html)
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        for name in ("write.js", "write.css"):
            with self.subTest(name=name):
                status, headers, body = portal.handle("GET", f"/ui/{name}", HOST)
                self.assertEqual((status, body), (200, (UI / name).read_bytes()))

    def test_each_page_writes_only_its_verb(self):
        self.assertEqual(self.JS.count('method: "POST"'), 1)
        for call in ('request(base(), "capture", body)', 'request(base(), "reorder", { order:',
                     'request(base(), "push", {})'):
            self.assertIn(call, self.JS)
        self.assertEqual(set(re.findall(r'request\(base\(\), "([^"?]+)"', self.JS)),
                         {"config", "capture", "reorder", "push"})
        self.assertNotRegex(self.JS, r'drop\s*:')

    def test_it_builds_no_html_and_keeps_no_token(self):
        for needle in FORBIDDEN:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.JS)

    def test_the_stylesheet_reads_only_variables_ui_css_declares(self):
        declared = set(re.findall(r"--([\w-]+)\s*:", read("ui.css")))
        used = set(re.findall(r"var\(--([\w-]+)", read("write.css")))
        self.assertEqual(sorted(used - declared), [])


class DetailActions(unittest.TestCase):
    """The detail's section, discovery and approval (M7): the shell only calls the hook."""
    JS = read("detail.js")

    def test_the_hook_is_registered_loaded_before_the_shell_and_called_by_it(self):
        html = read("index.html")
        self.assertIn("window.QUIViews.detailActions = actions", self.JS)
        self.assertLess(html.index("/ui/detail.js"), html.index("/ui/ui.js"))
        self.assertIn("window.QUIViews.detailActions", read("ui.js"))
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        status, _, body = portal.handle("GET", "/ui/detail.js", HOST)
        self.assertEqual((status, body), (200, (UI / "detail.js").read_bytes()))

    def test_it_writes_only_the_three_verbs_and_approves_nothing_by_itself(self):
        self.assertEqual(self.JS.count('method: "POST"'), 1)
        self.assertEqual(set(re.findall(r'request\(base\(\), "([^"?]+)"', self.JS)),
                         {"config", "section", "discovery", "approve"})
        self.assertIn('request(base(), "approve", { spec: id, title, versions: seen })', self.JS)
        self.assertNotIn("by:", self.JS)

    def test_it_builds_no_html_and_keeps_no_token(self):
        for needle in FORBIDDEN:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.JS)


class WriteRoutesAnswer(unittest.TestCase):
    """Every route the new scripts call exists on the server and takes the body they send."""
    PORT = 4321
    HEADERS = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": "t0ken",
               "Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json"}
    SPEC = "---\ntitle: {t}\ndate: 2026-01-01\ntags: [\"a\"]\n---\n\n## Problem\n\nSomething.\n"

    def setUp(self):
        import tempfile
        from quenching.specs import backends as backends_mod
        from quenching.specs.backends.memory import MemoryBackend
        self.tmp = tempfile.mkdtemp(prefix="quenching-ui-write-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for title in ("Alpha", "Beta"):
            self.backend.create_spec("plans", self.SPEC.format(t=title))
        self.portal = portal_mod.Portal(self.tmp, "t0ken", False, "127.0.0.1", self.PORT)

    def call(self, method, route, data=None):
        body = json.dumps(data).encode() if data is not None else b""
        status, _, out = self.portal.handle(method, "/api/" + route, self.HEADERS, body)
        return status, json.loads(out)

    def test_the_config_carries_what_the_pages_read(self):
        status, cfg = self.call("GET", "config")
        self.assertEqual(status, 200)
        for key in ("writable", "headings", "sessions", "chat"):
            self.assertIn(key, cfg)
        self.assertIn("Problem", cfg["headings"])

    def test_capture_section_discovery_and_reorder_write_with_the_bodies_the_scripts_send(self):
        status, body = self.call("POST", "capture", {"title": "Gamma", "problem": "It hurts.", "complexity": "low"})
        self.assertEqual((status, body["ok"]), (200, True), body)
        status, body = self.call("POST", "section", {"spec": "1", "heading": "Proposal", "body": "Do it."})
        self.assertEqual((status, body["ok"]), (200, True), body)
        status, body = self.call("POST", "discovery", {"spec": "1", "text": "found a thing"})
        self.assertEqual((status, body["ok"]), (200, True), body)
        status, body = self.call("POST", "reorder", {"order": ["2", "1"], "levels": {"1": "", "2": ""}})
        self.assertEqual((status, body["ok"]), (200, True), body)

    def test_approve_before_ready_is_refused_with_what_is_missing(self):
        detail = self.call("GET", "specs/1")[1]
        status, body = self.call("POST", "approve", {
            "spec": "1", "title": detail["spec"]["title"],
            "versions": {s["heading"]: s["version"] for s in detail["sections"] if s["state"] == "filled"}})
        self.assertEqual((status, body["ok"], body["code"]), (422, False, "sp-portal-not-ready"))
        self.assertTrue(body["missing"])

    def test_push_answers_json_and_sessions_are_off_without_their_flag(self):
        status, body = self.call("POST", "push", {})
        self.assertIn("ok", body)
        self.assertNotEqual(status, 404)
        self.assertEqual(self.call("GET", "sessions")[0], 404)


class SessionsAndChat(unittest.TestCase):
    """`#/sessions` and `#/chat` (M7): gated by the server's own config flags."""
    JS = read("sessions.js")

    def test_the_views_are_registered_linked_and_loaded_before_the_shell(self):
        html = read("index.html")
        for view in ("sessions", "chat"):
            self.assertIn(f'href="#/{view}" data-view="{view}"', html)
            self.assertIn(f"window.QUIViews.{view} = {view}", self.JS)
        self.assertLess(html.index("/ui/sessions.js"), html.index("/ui/ui.js"))
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        status, _, body = portal.handle("GET", "/ui/sessions.js", HOST)
        self.assertEqual((status, body), (200, (UI / "sessions.js").read_bytes()))

    def test_it_reads_the_config_flags_and_writes_only_the_chat_question(self):
        self.assertIn("cfg.sessions", self.JS)
        self.assertIn("cfg.chat", self.JS)
        self.assertEqual(self.JS.count('method: "POST"'), 1)
        self.assertEqual(set(re.findall(r'request\(base\(\), "([^"?/]+)', self.JS)),
                         {"config", "sessions", "chat"})
        self.assertIn('request(base(), "chat", body)', self.JS)
        self.assertIn('"chat/" + encodeURIComponent(job)', self.JS)

    def test_it_builds_no_html_and_keeps_no_token(self):
        for needle in FORBIDDEN:
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.JS)

    def test_the_stylesheet_still_reads_only_declared_variables(self):
        declared = set(re.findall(r"--([\w-]+)\s*:", read("ui.css")))
        used = set(re.findall(r"var\(--([\w-]+)", read("write.css")))
        self.assertEqual(sorted(used - declared), [])


class GuidePage(unittest.TestCase):
    """`#/guide` (M10): offline help, read-only, with a "?" on every screen."""
    JS = read("guide.js")

    def test_the_page_is_served_linked_from_the_menu_and_loaded_before_the_shell(self):
        html = read("index.html")
        self.assertIn('href="#/guide" data-view="guide"', html)
        self.assertIn("window.QUIViews.guide = view", self.JS)
        self.assertLess(html.index("/ui/guide.js"), html.index("/ui/ui.js"))
        self.assertIn('href="/ui/guide.css"', html)
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        for name in ("guide.js", "guide.css"):
            with self.subTest(name=name):
                status, _, body = portal.handle("GET", f"/ui/{name}", HOST)
                self.assertEqual((status, body), (200, (UI / name).read_bytes()))

    def test_it_reads_only_the_docs_catalog_and_needs_no_network(self):
        self.assertEqual(re.findall(r'\bapi\("([^"]+)"', self.JS), ["docs"])
        code = self.JS.replace("http://www.w3.org/2000/svg", "")
        self.assertNotRegex(code, r"https?://")
        for needle in ("method:", "fetch(", "XMLHttpRequest", "innerHTML", "insertAdjacentHTML",
                       "document.write", "X-Quenching-Token", "sessionStorage", "localStorage",
                       'setAttribute("style"'):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, code)

    def test_every_screen_has_a_help_target_and_the_shell_points_the_question_mark_at_it(self):
        html = read("index.html")
        self.assertIn('id="help"', html)
        shell = read("ui.js")
        self.assertIn('"#/guide/" + encodeURIComponent(route.view)', shell)
        self.assertIn('e.key === "?"', shell)
        views = re.findall(r'data-view="(\w+)"', html)
        for view in views:
            with self.subTest(view=view):
                self.assertRegex(self.JS, rf'\b{view}:\s*"[a-z]+"')
        for key in set(re.findall(r':\s*"([a-z]+)"', re.search(r"SCREEN_SECTION = \{(.*?)\};", self.JS, re.S).group(1))):
            if key != "top":
                with self.subTest(section=key):
                    self.assertTrue(f'section(h, "{key}"' in self.JS)

    def test_the_project_switcher_shortcut_is_in_the_list_once_and_not_repeated_on_each_screen(self):
        shortcuts = re.search(r"const SHORTCUTS = \[(.*?)\n  \];", self.JS, re.S).group(1)
        self.assertIn("Ctrl+K / ⌘K", shortcuts)
        self.assertIn("seletor de projetos", shortcuts)
        screens = re.search(r"const SCREENS = \[(.*?)\n  \];", self.JS, re.S).group(1)
        self.assertNotIn("Ctrl+K", screens)
        self.assertNotIn("SWITCH", self.JS)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_search_matches_name_flows_and_description(self):
        script = (
            "global.window={};global.document={};require(process.argv[1]);"
            "const f=window.QUIViews.guide.filterCommands;"
            "const c=[{name:'quenching-specs',flows:['create','develop'],description:'Run one specs flow'},"
            "{name:'quenching-git',flows:['branch'],description:'Run one git flow'}];"
            "console.log(JSON.stringify([f(c,'').length,f(c,'DEVELOP').map(x=>x.name),f(c,'git flow').map(x=>x.name),"
            "f(c,'nada').length]));"
        )
        out = subprocess.run([NODE, "-e", script, str(UI / "guide.js")], capture_output=True, text=True,
                             check=True, timeout=30).stdout
        self.assertEqual(json.loads(out), [2, ["quenching-specs"], ["quenching-git"], 0])

    def test_the_stylesheet_reads_only_variables_ui_css_declares(self):
        declared = set(re.findall(r"--([\w-]+)\s*:", read("ui.css")))
        used = set(re.findall(r"var\(--([\w-]+)", read("guide.css")))
        self.assertEqual(sorted(used - declared), [])


ALL_JS = {p.name: p.read_text(encoding="utf-8") for p in sorted(UI.glob("*.js"))}
TOKENS = json.loads((ASSETS.parents[2] / "design-system" / "tokens.json").read_text(encoding="utf-8"))


def declared(block):
    """The custom properties a CSS block declares, name → value; the last declaration wins."""
    return {name: value.strip() for name, value in re.findall(r"--([\w-]+)\s*:\s*([^;]+);", block)}


def css_block(selector):
    match = re.search(r"(?:^|\n)" + re.escape(selector) + r"\s*\{([^{}]*)\}", read("ui.css"))
    return declared(match.group(1)) if match else {}


class Security(unittest.TestCase):
    """The single interface carries the old page's security contract: no HTML string, no secret, no eval."""

    def test_no_script_builds_an_html_string(self):
        for name, code in ALL_JS.items():
            for needle in ("innerHTML", "insertAdjacentHTML", "document.write", "outerHTML"):
                with self.subTest(script=name, needle=needle):
                    self.assertNotIn(needle, code)

    def test_no_script_keeps_a_secret_or_session_storage(self):
        for name, code in ALL_JS.items():
            for needle in ("X-Quenching-Token", "sessionStorage", "?token", 'get("token")'):
                with self.subTest(script=name, needle=needle):
                    self.assertNotIn(needle, code)

    def test_no_script_evaluates_a_string(self):
        for name, code in ALL_JS.items():
            with self.subTest(script=name):
                self.assertIsNone(re.search(r"\beval\s*\(", code))
                self.assertIsNone(re.search(r"\bnew\s+Function\s*\(", code))

    def test_the_stylesheet_has_no_external_reference(self):
        self.assertNotIn("@import", read("ui.css"))
        self.assertNotIn("url(", read("ui.css"))

    def test_motion_and_small_screens_are_handled(self):
        self.assertIn("prefers-reduced-motion", read("ui.css"))
        self.assertIn("@media (max-width:", read("ui.css"))


class TokenBlock(unittest.TestCase):
    """`ui.css` carries the design system's tokens verbatim, in all three theme layers."""

    def test_the_block_is_delimited(self):
        css = read("ui.css")
        self.assertIn("/* ── tokens: generated from design-system/tokens.json ── */", css)
        self.assertIn("/* ── end tokens ── */", css)

    def test_the_light_block_carries_every_value_from_the_json(self):
        light = css_block(':root, :root[data-theme="light"]')
        self.assertTrue(light)
        for family in ("step", "spacing", "radius"):
            for token in TOKENS[family]["tokens"]:
                with self.subTest(token=token["name"]):
                    self.assertEqual(light.get(token["name"]), token["value"])
        for family, value in TOKENS["type"]["families"].items():
            with self.subTest(token=f"font-{family}"):
                self.assertEqual(light.get(f"font-{family}"), value)
        for family in ("color", "shadow"):
            for token in TOKENS[family]["tokens"]:
                with self.subTest(token=token["name"]):
                    self.assertEqual(light.get(token["name"]), token["value"]["light"])

    def test_the_dark_block_carries_every_dark_value(self):
        dark = css_block(':root[data-theme="dark"]')
        self.assertTrue(dark)
        for family in ("color", "shadow"):
            for token in TOKENS[family]["tokens"]:
                with self.subTest(token=token["name"]):
                    self.assertEqual(dark.get(token["name"]), token["value"]["dark"])


class Retirement(unittest.TestCase):
    """The old page is gone: `/` answers with the new interface and no old asset is served."""
    TOKEN = {**HOST, "X-Quenching-Token": "t0ken"}

    def portal(self):
        tmp = tempfile.mkdtemp(prefix="quenching-retire-")
        self.addCleanup(shutil.rmtree, tmp, True)
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[tmp] = MemoryBackend()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        return portal_mod.Portal(tmp, "t0ken", True, "127.0.0.1", 4321)

    def test_the_root_serves_the_new_interface(self):
        portal = self.portal()
        for path in ("/", "/index.html", "/ui", "/ui/"):
            with self.subTest(path=path):
                status, _, body = portal.handle("GET", path, self.TOKEN)
                self.assertEqual(status, 200)
                self.assertEqual(body, (UI / "index.html").read_bytes())

    def test_the_old_files_are_not_shipped_nor_served(self):
        portal = self.portal()
        for name in ("app.js", "app.css", "docs.js", "docs.css", "modules.js", "modules.css",
                     "settings.js", "settings.css"):
            with self.subTest(name=name):
                self.assertFalse((ASSETS / name).exists())
                self.assertEqual(portal.handle("GET", "/" + name, self.TOKEN)[0], 404)

    def test_the_assets_directory_is_found_by_the_new_page(self):
        self.assertTrue((ASSETS / "ui" / "index.html").is_file())
        self.assertFalse((ASSETS / "index.html").exists())


class DetailContract(unittest.TestCase):
    """The detail page reads the REAL `GET /api/specs/<id>` payload, not a shape the test invents."""
    DOC = "---\ntitle: Alpha\ndate: 2026-01-01\n---\n\n## Problem\n\nSomething is wrong.\n"

    def payload(self):
        tmp = tempfile.mkdtemp(prefix="quenching-detail-")
        self.addCleanup(shutil.rmtree, tmp, True)
        backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[tmp] = backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        backend.create_spec("plans", self.DOC)
        portal = portal_mod.Portal(tmp, "t0ken", True, "127.0.0.1", 4321)
        auth = {**HOST, "X-Quenching-Token": "t0ken"}
        listed = json.loads(portal.handle("GET", "/api/specs", auth)[2])
        status, _, body = portal.handle("GET", f"/api/specs/{listed['specs'][0]['id']}", auth)
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_the_payload_states_are_the_ones_the_page_filters_on(self):
        sections = {s["heading"]: s["state"] for s in self.payload()["sections"]}
        self.assertEqual(sections["Problem"], "filled")
        self.assertEqual(sections["Proposal"], "absent")
        self.assertTrue(set(sections.values()) <= {"filled", "empty", "absent"})
        code = read("ui.js")
        self.assertIn('sec.state !== "filled"', code)
        self.assertNotIn('"present"', code)


class SideMenu(unittest.TestCase):
    """D18 of epic 732: icons, three sections, a fixed footer, the current item in ink."""
    HTML = read("index.html")
    SECTIONS = {"Specs": ["board", "list", "human", "epics", "gantt"],
                "Ações": ["capture", "reorder", "push"],
                "Agentes": ["sessions", "chat"]}
    FOOTER = ["modules", "settings", "guide"]

    def groups(self):
        return re.findall(r'<div class="menu-group" role="group" aria-labelledby="(\w[\w-]*)">(.*?)</div>',
                          self.HTML, re.S)

    def test_three_named_groups_hold_the_views_in_order(self):
        found = self.groups()
        self.assertEqual(len(found), 3)
        for (label, block), (title, views) in zip(found, self.SECTIONS.items()):
            with self.subTest(section=title):
                self.assertRegex(self.HTML, rf'<p class="menu-title" id="{label}">{title}</p>')
                self.assertEqual(re.findall(r'data-view="(\w+)"', block), views)

    def test_the_footer_sits_outside_the_scrolling_area_with_system_pages_and_the_live_indicator(self):
        scroll = self.HTML[self.HTML.index('class="side-scroll"'):self.HTML.index('<footer class="side-foot">')]
        foot = self.HTML[self.HTML.index('<footer class="side-foot">'):self.HTML.index("</footer>")]
        self.assertEqual(re.findall(r'data-view="(\w+)"', foot), self.FOOTER)
        self.assertIn('id="conn"', foot)
        self.assertNotIn('id="conn"', scroll)
        for view in self.FOOTER:
            self.assertNotIn(f'data-view="{view}"', scroll)
        css = read("ui.css")
        self.assertRegex(css, r"\.side-scroll \{[^}]*overflow-y: auto")
        self.assertRegex(css, r"\.side-foot \{[^}]*flex: none")

    def test_every_menu_item_has_one_label_and_one_icon_from_the_design_system_set(self):
        icons = read("icons.js")
        names = dict(re.findall(r'^\s+(\w+): "([^"]+)",$', icons, re.S | re.M))
        items = re.findall(r'<a href="#/(\w+)" data-view="\1" data-icon="(\w+)">([^<]+)', self.HTML)
        self.assertEqual([v for v, _, _ in items], [v for views in self.SECTIONS.values() for v in views] + self.FOOTER)
        for view, icon, label in items:
            with self.subTest(view=view):
                self.assertIn(icon, names)
                self.assertTrue(label.strip())
        self.assertEqual(len({i for _, i, _ in items}), len(items))

    def test_the_icon_paths_are_the_design_systems_and_are_drawn_without_innerhtml(self):
        icons = read("icons.js")
        authored = pathlib.Path(__file__).resolve().parents[2] / "design-system" / "build.py"
        self.assertTrue(authored.is_file(), authored)
        source = authored.read_text(encoding="utf-8")
        block = source[source.index("ICONS = {"):source.index("\n}\n", source.index("ICONS = {"))]
        theirs = dict(re.findall(r'"(\w+)": "([^"]+)"', block))
        ours = dict(re.findall(r'^\s+(\w+): "([^"]+)",$', icons, re.M))
        self.assertTrue(ours)
        for name, path in ours.items():
            with self.subTest(icon=name):
                self.assertEqual(theirs.get(name), path)
        self.assertIn("createElementNS", icons)
        for needle in ("innerHTML", "insertAdjacentHTML", "document.write"):
            self.assertNotIn(needle, icons)
        self.assertIn('<script src="/ui/icons.js"></script>', self.HTML)
        self.assertLess(self.HTML.index("/ui/icons.js"), self.HTML.index("/ui/ui.js"))
        self.assertIn("QUIIcons.decorate(document)", read("ui.js"))

    def test_the_current_item_is_ink_and_only_a_waiting_counter_burns(self):
        css = read("ui.css")
        current = re.search(r'\.menu a\[aria-current="page"\] \{([^}]*)\}', css).group(1)
        self.assertIn("color: var(--ink)", current)
        self.assertNotIn("accent", current)
        self.assertNotIn("heat", current)
        self.assertRegex(css, r"\.count\.hot \{[^}]*var\(--accent\)")
        self.assertIn('classList.toggle("hot", n > 0)', read("ui.js"))


class HumanCounter(unittest.TestCase):
    def test_the_menu_counter_is_the_servers_count_not_two_queues_added(self):
        shell = read("ui.js")
        body = shell[shell.index("async function loadHuman"):shell.index("async function loadEpics")]
        self.assertIn("state.human.count", body)
        self.assertNotIn(".length", body)

    def test_the_real_count_includes_an_epic_member_that_no_queue_holds(self):
        tmp = tempfile.mkdtemp(prefix="quenching-human-")
        self.addCleanup(shutil.rmtree, tmp, True)
        backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[tmp] = backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        backend.create_spec("plans", "---\ntitle: Decidir com o humano\ndate: 2026-01-01\n---\n\n## Problem\n\nx\n\n"
                            "## Tasks\n\n### 1. Onda\n\n- [ ] M1 Primeiro — spec: #50\n")
        portal = portal_mod.Portal(tmp, "t0ken", True, "127.0.0.1", 4321)
        human = json.loads(portal.handle("GET", "/api/human", {**HOST, "X-Quenching-Token": "t0ken"})[2])
        self.assertEqual(len(human["blocked"]) + len(human["awaitingApproval"]), 0)
        self.assertEqual((human["count"], len(human["epicMembers"])), (1, 1))


class IncompatibleProject(unittest.TestCase):
    """A project whose major differs from the app's (`compatible: false`) is marked, never silent."""

    def test_the_shell_marks_only_a_false_flag_on_every_page_with_the_way_to_modules(self):
        shell = read("ui.js")
        body = shell[shell.index("function paintCompat"):shell.index("async function render")]
        self.assertIn("p.compatible !== false", body)
        self.assertIn('role: "alert"', body)
        self.assertIn('href: "#/modules"', body)
        self.assertIn("p.installedVersion", body)
        render = shell[shell.index("async function render"):shell.index("async function refresh")]
        self.assertEqual(render.count("paintCompat()"), 2)  # the page, and the error state

    def test_the_switcher_marks_the_project_in_its_list(self):
        js = read("switcher.js")
        self.assertIn('p.compatible === false ? h("span", { class: "sw-chip sw-bad"', js)
        self.assertIn("incompatível", js)
        self.assertIn('p.missing ? h("span", { class: "sw-chip sw-bad"', js)
        self.assertIn("pasta ausente", js)
        self.assertIn("var(--bad-tint)", read("switcher.css"))

    def test_the_central_server_reports_the_flag_the_page_reads(self):
        from quenching.portal import compat
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(compat.check(root)["compatible"])  # never deployed: not marked
            version = pathlib.Path(root, compat.VERSION_FILE)
            version.parent.mkdir(parents=True)
            version.write_text("7.0.0\n", encoding="utf-8")
            state = compat.check(root)
        self.assertIs(state["compatible"], False)
        self.assertEqual(state["installedVersion"], "7.0.0")


class ProjectSwitcher(unittest.TestCase):
    """Ctrl+K (M6): the picker lives in switcher.js; ui.js only changes the open project."""
    JS = read("switcher.js")
    SHELL = read("ui.js")

    def test_it_is_served_linked_after_the_shell_and_the_menu_carries_the_button(self):
        html = read("index.html")
        self.assertLess(html.index("/ui/ui.js"), html.index("/ui/switcher.js"))
        self.assertIn('href="/ui/switcher.css"', html)
        self.assertIn('id="switcher-open"', html)
        portal = portal_mod.Portal(str(ASSETS), "t0ken", True, "127.0.0.1", 4321)
        for name in ("switcher.js", "switcher.css"):
            with self.subTest(name=name):
                status, _, body = portal.handle("GET", f"/ui/{name}", HOST)
                self.assertEqual((status, body), (200, (UI / name).read_bytes()))

    def test_the_shell_changes_project_in_place_and_stays_read_only(self):
        self.assertIn("window.QUI = {", self.SHELL)
        for name in ("switchProject", "reloadProjects", "projects", "recent", "current"):
            self.assertIn(name, self.SHELL[self.SHELL.index("window.QUI = {"):])
        self.assertIn('new CustomEvent("quenching:project"', self.SHELL)
        self.assertIn('api("projects", "")', self.SHELL)  # the list is read from the root
        self.assertIn("state.recent[0]", self.SHELL)  # the default project is the latest used

    def test_only_the_open_projects_change_refreshes_the_page(self):
        stream = self.SHELL[self.SHELL.index("function watch"):self.SHELL.index("window.QUI = {")]
        self.assertIn("JSON.parse(ev.data).project", stream)
        self.assertIn("who === state.project", stream)

    def test_it_opens_on_ctrl_or_cmd_k_and_closes_on_escape(self):
        self.assertIn("e.ctrlKey || e.metaKey", self.JS)
        self.assertIn('e.key.toLowerCase() === "k"', self.JS)
        self.assertIn('e.key === "Escape"', self.JS)
        self.assertIn('role: "dialog"', self.JS)
        self.assertIn('"aria-modal": "true"', self.JS)

    def test_it_writes_only_the_two_routes_the_decision_gives_it(self):
        self.assertEqual(self.JS.count("method: \"POST\""), 1)
        self.assertEqual(sorted(set(re.findall(r'post\("([^"]+)"', self.JS))), ["projects", "recent"])
        for needle in ("innerHTML", "insertAdjacentHTML", "document.write", "X-Quenching-Token",
                       "sessionStorage", "localStorage", 'setAttribute("style"', "force"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.JS)

    def test_the_stylesheet_reads_only_variables_ui_css_declares(self):
        declared = set(re.findall(r"--([\w-]+)\s*:", read("ui.css")))
        used = set(re.findall(r"var\(--([\w-]+)", read("switcher.css")))
        self.assertEqual(sorted(used - declared), [])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_list_is_recent_first_then_by_name_and_the_query_matches_branches_and_paths(self):
        script = (
            "const {order}=require(process.argv[1]);"
            "const P=(name,wt=[])=>({name,path:'/r/'+name,worktrees:wt});"
            "const ps=[P('zeta'),P('alpha'),P('mid',[{branch:'plan/9-x',path:'/r/mid-slot-1'}]),P('beta')];"
            "const n=(r)=>r.map(p=>p.name);"
            "console.log(JSON.stringify({all:n(order(ps,['beta','zeta'],'')),"
            "branch:n(order(ps,[],'PLAN/9')),path:n(order(ps,[],'slot-1')),none:n(order(ps,[],'nope')),"
            "blank:n(order(ps,[],'  ')),empty:n(order([],[],''))}));"
        )
        out = subprocess.run([NODE, "-e", script, str(UI / "switcher.js")], capture_output=True,
                             text=True, check=True, timeout=30).stdout
        r = json.loads(out)
        self.assertEqual(r["all"], ["beta", "zeta", "alpha", "mid"])
        self.assertEqual((r["branch"], r["path"], r["none"]), (["mid"], ["mid"], []))
        self.assertEqual(r["blank"], ["alpha", "beta", "mid", "zeta"])
        self.assertEqual(r["empty"], [])


if __name__ == "__main__":
    unittest.main()
