"""The project portal's static shell (`quenching/assets/portal/shell/`, spec 2691): the vendored libraries match
their pinned sha256, and the page keeps the CSP's promises (no inline script or style, no other origin, no
`innerHTML`) in pt-BR."""
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from _portal_words import alone
from quenching.common import brand
from quenching.portal import server as srv

SHELL = pathlib.Path(__file__).resolve().parents[1] / "assets" / "portal" / "shell"
OWN_JS = sorted(p for p in SHELL.rglob("*.js") if "vendor" not in p.parts)


def _as_files(tmp):
    """The portal's modules under `tmp` as files node imports: `/static/…` becomes a file address."""
    for source in OWN_JS + [SHELL / "vendor" / "htm-preact-standalone.module.js"]:
        target = pathlib.Path(tmp, source.relative_to(SHELL)).with_suffix(".mjs")
        target.parent.mkdir(parents=True, exist_ok=True)
        text = re.sub(r'"/static/([^"]+)\.js"', lambda m: f'"{pathlib.Path(tmp).as_uri()}/{m[1]}.mjs"',
                      source.read_text("utf-8"))
        target.write_text(re.sub(r'from "(\./[^"]+)\.js"', r'from "\1.mjs"', text), "utf-8")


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

    def test_the_kit_imports_the_pinned_vendor_and_the_screens_import_only_the_kit_and_their_own_folder(self):
        kit = (SHELL / "js" / "kit.js").read_text("utf-8")
        self.assertIn('from "/static/vendor/htm-preact-standalone.module.js"', kit)
        for screen in (SHELL / "screens").rglob("*.js"):
            owner = screen.relative_to(SHELL / "screens").parts[0].removesuffix(".js")
            with self.subTest(screen=str(screen.relative_to(SHELL))):
                imports = set(re.findall(r'from "([^"]+)"', screen.read_text("utf-8")))
                if screen.parent == SHELL / "screens":      # a module of a screen's folder may need nothing
                    self.assertIn("/static/js/kit.js", imports)
                for path in imports - {"/static/js/kit.js"}:
                    self.assertTrue(path.startswith(f"/static/screens/{owner}/"), path)

    def test_the_tarefas_screen_routes_its_views_and_talks_only_to_its_panel(self):
        text = "".join(p.read_text("utf-8") for p in [SHELL / "screens" / "tarefas.js",
                                                     *(SHELL / "screens" / "tarefas").glob("*.js"), SHELL / "js" / "parts.js"])
        capture = (SHELL / "js" / "capture.js").read_text("utf-8")      # the Board's dialog, shared with the Portfólio
        self.assertIn('const BASE = "/api/panels/tarefas"', text)
        self.assertEqual(set(re.findall(r'"/api/panels/([a-z0-9-]+)', text + capture)), {"tarefas"})
        text += capture
        for view in ('"epics"', '"decide"'):
            self.assertIn(view, text)
        # a spec and an epic are no view of the screen: their old addresses open the panel, which holds their writes
        self.assertIn('(spec|epic)', (SHELL / "js" / "shell.js").read_text("utf-8"))
        text += (SHELL / "js" / "detail.js").read_text("utf-8")
        for write in ('"capture"', '"note"', '"approve"', '"child-new"'):
            self.assertIn(f"write({write}", text)
        self.assertNotIn('"rank",', text)

    def test_the_portfolio_screen_talks_only_to_its_panel_and_writes_milestones_and_links(self):
        text = "".join(p.read_text("utf-8") for p in [SHELL / "screens" / "portfolio.js",
                                                     *(SHELL / "screens" / "portfolio").glob("*.js")])
        self.assertIn('const BASE = "/api/panels/portfolio"', text)
        self.assertEqual(set(re.findall(r'"/api/panels/([a-z0-9-]+)', text)), {"portfolio"})
        for view in ('"portfolio"', '"gantt"', '"marcos"', '"projeto"'):
            self.assertIn(view, text)
        detail = (SHELL / "js" / "detail.js").read_text("utf-8")    # a milestone's date and links are the panel's
        for write in ('"milestone-new"', '"milestone-date"', '"milestone-owner"', '"milestone-link"', '"epic-team"'):
            self.assertIn(write, text + detail)
        for gone in ('write("rank"', 'write("milestone-order"', 'run("rank"', "draggable"):
            self.assertNotIn(gone, text)

    def test_the_revisao_screen_reads_its_panel_and_marks_nothing(self):
        screen = (SHELL / "screens" / "revisao.js").read_text("utf-8")
        kit = (SHELL / "js" / "kit.js").read_text("utf-8")
        self.assertIn('const BASE = "/api/panels/revisao"', screen)
        self.assertEqual({"revisao"}, set(re.findall(r'"/api/panels/([a-z0-9-]+)', screen + kit.split("// ---- a triagem")[1])))
        self.assertNotIn("note-read", screen + kit)
        # the writes of the page are the triage and the reply: nothing marks
        self.assertEqual({"message"}, set(re.findall(r'writeNote\("([a-z-]+)"', screen + kit)))
        self.assertEqual(["triage"], re.findall(r"\$\{TRIAGE\}/([a-z]+)`, \{ method", kit))
        for owner in ("../js/detail.js", "portfolio/projeto.js"):    # a milestone is the panel's
            self.assertIn("<${NotesCard}", (SHELL / "screens" / owner).read_text("utf-8"), owner)
        self.assertIn('addEventListener("portal:changed"', (SHELL / "js" / "shell.js").read_text("utf-8"))

    def test_the_shell_says_what_is_only_in_this_clone_and_offers_to_send_it(self):
        shell = (SHELL / "js" / "shell.js").read_text("utf-8")
        self.assertIn("data.unsent", shell)
        self.assertIn('api("/api/send", { method: "POST"', shell)
        self.assertIn("Escritas só neste clone", shell)

    def test_the_refusals_of_the_verbs_read_in_portuguese_by_code(self):
        kit = (SHELL / "js" / "kit.js").read_text("utf-8")
        for code in ("sp-email-in-text", "sp-store-secret", "sp-role-forbidden", "sp-unknown-milestone"):
            self.assertIn(f'"{code}":', kit)
        self.assertIn("refusalText(data && data.code, data && (data.message || data.error))", kit)

    def test_a_question_listed_in_decidir_is_answered_not_turned_into_a_new_note(self):
        screen = (SHELL / "screens" / "tarefas" / "detail.js").read_text("utf-8")
        row = screen.split("const row = (d, item, group)")[1].split("return html`<${Page}")[0]
        self.assertIn('item.note ? tr("Nota") : tr("Anotar")', row)
        self.assertIn("wait=${item}", row)

    def test_the_okrs_screen_talks_only_to_its_panel_and_tells_measured_from_estimated_without_colour(self):
        text = (SHELL / "screens" / "okrs.js").read_text("utf-8")
        self.assertIn('const BASE = "/api/panels/okrs"', text)
        self.assertEqual(set(re.findall(r'"/api/panels/([a-z0-9-]+)', text)), {"okrs"})
        for write in ('"objective"', '"result"', '"contribution"'):
            self.assertIn(f"run({write}", text)
        sheet = (SHELL / "portal.css").read_text("utf-8")
        self.assertIn("repeating-linear-gradient", re.search(r"^\.okr-estimated \{([^}]*)\}", sheet, re.M).group(1))
        self.assertIn("export function FormDialog", (SHELL / "js" / "kit.js").read_text("utf-8"))

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_numbers_are_pt_br_and_a_missing_bar_says_its_true_reason(self):
        script = alone("js/numbers.js") + """
        const out = {
          parsed: ["1.000", "1.500", "1.500,25", "1,5", "-0,5", "1000", "1.5", "1.00", "1,5,0", "abc", ""].map(parseNumber),
          shown: [0.5, 1.5, 1000, 1234567.89, -2.5, 1e15, 1e-7].map(formatNumber),
          hints: ["1.500", "1,5", "1.5", ""].map(understood),
          why: [{combine: "sum"}, {combine: "latest", target: 5}, {combine: "latest", target: 5, baseline: 5},
                {combine: "sum", target: 0}].map(whyNoBar),
        };
        console.log(JSON.stringify(out));"""
        run = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True,
                             encoding="utf-8", check=True)
        out = json.loads(run.stdout)
        self.assertEqual([1000, 1500, 1500.25, 1.5, -0.5, 1000, None, None, None, None, None], out["parsed"])
        self.assertEqual(["0,5", "1,5", "1000", "1234567,89", "-2,5", "1000000000000000", "0,0000001"], out["shown"])
        self.assertEqual(["entendido como 1500", "entendido como 1,5"], [h["text"] for h in out["hints"][:2]])
        self.assertEqual([False, False, True], [h["invalid"] for h in out["hints"][:3]])
        self.assertIsNone(out["hints"][3])
        self.assertEqual(["falta a meta", "falta a linha de base", "a meta é igual à linha de base",
                          "a meta é zero e não há linha de base"], out["why"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_read_in_progress_is_shared_and_never_answers_for_after_a_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            _as_files(tmp)
            script = """
            const asked = [], waiting = [], events = [];
            globalThis.window = { dispatchEvent: (e) => events.push(e.type) };
            globalThis.fetch = (path, { method, headers }) => {
              asked.push([method, path, headers["if-none-match"] || ""]);
              return new Promise((done) => waiting.push(done));
            };
            const answer = (status, body, etag) => waiting.shift()({ status, ok: status < 300,
              text: async () => JSON.stringify(body), headers: { get: () => etag } });
            const { api } = await import(%s);
            const [a, b] = [api("/api/shell"), api("/api/shell")];
            answer(200, { n: 1 }, "t1");
            const same = (await a) === (await b);
            const again = api("/api/shell");
            answer(304, null, "t1");
            const kept = (await again) === (await a);
            const before = api("/api/shell"), slow = waiting.shift();
            const write = api("/api/panels/x/y", { method: "POST", body: {} });
            answer(200, { ok: true });
            await write;
            const after = api("/api/shell");
            answer(200, { n: 2 }, "t2");
            const fresh = (await after).n;
            slow({ status: 304, ok: false, text: async () => "", headers: { get: () => "t1" } });
            const stale = (await before).n;
            const quiet = api("/api/refresh", { method: "POST", body: {}, quiet: true });
            answer(200, { ok: true });
            await quiet;
            console.log(JSON.stringify({ asked, same, kept, fresh, stale, events }));""" % json.dumps(
                pathlib.Path(tmp, "js", "kit.mjs").as_uri())
            run = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True,
                                 encoding="utf-8", check=True)
        out = json.loads(run.stdout)
        self.assertTrue(out["same"] and out["kept"])
        self.assertEqual((2, 1), (out["fresh"], out["stale"]))
        self.assertEqual([["GET", "/api/shell", ""], ["GET", "/api/shell", "t1"], ["GET", "/api/shell", "t1"]],
                         [a for a in out["asked"] if a[0] == "GET"][:3])
        self.assertEqual(["portal:changed"], out["events"], "a refresh writes nothing")

    def test_only_the_person_brings_the_page_up_to_date(self):
        shell = (SHELL / "js" / "shell.js").read_text("utf-8")
        self.assertIn('api("/api/refresh", { method: "POST", body: {}, quiet: true })', shell)
        self.assertNotIn("visibilitychange", shell)
        # the one interval of the whole portal redraws the age of the last refresh and asks nothing
        timers = [line for path in OWN_JS for line in path.read_text("utf-8").splitlines() if "setInterval(" in line]
        self.assertEqual(1, len(timers), timers)
        self.assertIn("beat((n) => n + 1)", timers[0])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_the_effort_card_shows_no_basis_as_such_and_compares_only_with_the_range_of_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            _as_files(tmp)
            script = """
            const { effortSides } = await import(%s);
            const none = { minutes: null, origin: null };
            const human = { decide: null, review: null, act: null, total: null, origin: null };
            const range = { p50: 30, p85: 50, samples: 12, method: "median", warnings: [] };
            const ceiling = { decide: 15, review: 15, act: 0, total: 30, origin: "default" };
            const ask = (data, dropped) => effortSides(data, dropped);
            console.log(JSON.stringify([
              ask({ effort: { agent: none, human }, concluded: null }),
              ask({ effort: { agent: { minutes: 300, origin: "history", ...range, p50: 300, p85: 400 }, human },
                    concluded: { measured: 60, times: 2, before: { ...range, asOf: "2026-03-01" } } }),
              ask({ effort: { agent: none, human }, concluded: { measured: 60, times: null,
                    before: { p50: null, asOf: "2026-03-01" } } }),
              ask({ effort: { agent: { minutes: 9, origin: "history", ...range }, human }, concluded: null }, true),
              ask({ effort: { agent: { minutes: 40, origin: "human", by: "ana", why: "seen", date: "2026-02-02" }, human },
                    names: { ana: "Ana" }, concluded: null }),
              ask({ effort: { agent: none, human: ceiling }, concluded: null }),
              ask({ effort: { agent: none, human: ceiling }, concluded: null }, true),
              ...[{ notCounted: null, ratio: 1.5 }, { notCounted: "after-start", ratio: null }].map(({ notCounted, ratio }) =>
                ask({ effort: { agent: none, human }, concluded: { measured: 60, times: null, before: null,
                      recorded: { minutes: 40, notCounted }, ratio } })),
            ]));""" % json.dumps(pathlib.Path(tmp, "js", "parts.mjs").as_uri())
            run = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True,
                                 encoding="utf-8", check=True)
        empty, compared, unbased, dropped, pinned, ceiling, gone, counted, late = json.loads(run.stdout)
        said = " ".join(counted["agent"]["lines"])
        self.assertIn("estimativa registrada: 40 min", said)
        self.assertIn("levou 1,5x a estimativa registrada", said.replace("1.5x", "1,5x"))
        said = " ".join(late["agent"]["lines"])
        self.assertIn("não conta como previsão", said)
        self.assertNotIn("x a estimativa", said)
        self.assertEqual((None, None), (empty["agent"]["minutes"], empty["human"]["minutes"]))
        said = " ".join(compared["agent"]["lines"])
        self.assertEqual((60, "medido"), (compared["agent"]["minutes"], compared["agent"]["kind"]))
        self.assertIn("p50 30 · p85 50", said)
        self.assertIn("2x", said)
        self.assertNotIn("300", said)     # today's range knows the result
        self.assertIn("não tinha base", " ".join(unbased["agent"]["lines"]))
        self.assertIsNone(dropped["agent"]["minutes"])
        self.assertIn("por Ana", " ".join(pinned["agent"]["lines"]))
        self.assertIn(": seen", " ".join(pinned["agent"]["lines"]))
        said = " ".join(ceiling["human"]["lines"])
        self.assertEqual((30, "teto automático"), (ceiling["human"]["minutes"], ceiling["human"]["kind"]))
        self.assertIn("ninguém informou", said)
        for claim in ("fixado", "estimado", "registrado"):
            self.assertNotIn(claim, said)
        self.assertIsNone(gone["human"]["minutes"])

    def test_the_effort_is_asked_apart_from_each_screen_and_the_two_sides_are_never_added(self):
        screens = SHELL / "screens"
        for name, read in (("../js/parts.js", 'read("effort"'), ("../js/detail.js", 'read("effort-epic"'),
                           ("../js/detail.js", "/effort-milestone?"), ("portfolio/projeto.js", "/effort-project?")):
            self.assertIn(read, (screens / name).read_text("utf-8"), name)
        for source in OWN_JS:
            self.assertIsNone(re.search(r"agent\.minutes\s*\+|human\.(minutes|total)\s*\+", source.read_text("utf-8")),
                              source.name)

    def test_the_waiting_view_is_split_by_person_with_the_minutes_of_attention(self):
        detail = (SHELL / "screens" / "tarefas" / "detail.js").read_text("utf-8")
        for said in ('title=${tr("Esperando")}', "withNoted(d.people ? d.groups : ", 'tr("atenção: {minutes}", { minutes: minutesText(item.minutes) })'):
            self.assertIn(said, detail)

    def test_an_address_names_one_milestone(self):
        shell = (SHELL / "js" / "shell.js").read_text("utf-8")
        self.assertIn('item: parts[2] || ""', shell)
        self.assertIn("#/portfolio/marcos/", (SHELL / "screens" / "portfolio" / "common.js").read_text("utf-8"))

    def test_the_board_opens_on_the_queue_and_keeps_the_choice(self):
        board = (SHELL / "screens" / "tarefas.js").read_text("utf-8")
        self.assertIn('["fila", tr("Fila")], ["step", tr("Etapa")]', board)
        self.assertIn('return GROUPS.some(([id]) => id === found) ? found : "fila";', board)
        self.assertIn('const GROUP_KEY = "portal-board-group";', board)

    def test_a_scroll_box_contains_the_hidden_labels_of_its_cells(self):
        """A `.sr-only` is absolute: with no positioned scroll box it widens the whole page on a narrow screen."""
        sheet = (SHELL / "portal.css").read_text("utf-8")
        self.assertIn("position: relative", re.search(r"^\.scroll-x \{([^}]*)\}", sheet, re.M).group(1))

    def test_the_row_header_of_acompanhamento_draws_the_same_line_as_its_cells(self):
        sheet = (SHELL / "portal.css").read_text("utf-8")
        line = re.search(r"^\.table td \{[^}]*(border-top: [^;]+;)", sheet, re.M).group(1)
        self.assertIn(line, re.search(r'^\.ac-blocks th\[scope="row"\], \.ac-list th\[scope="row"\] \{([^}]*)\}', sheet, re.M).group(1))

    def test_a_measure_reaches_the_page_as_a_style_object_never_as_a_style_string(self):
        texts = {p.name: p.read_text("utf-8") for p in OWN_JS}
        for name, text in texts.items():
            with self.subTest(file=name):
                self.assertIsNone(re.search(r"style=(\"|'|\$\{[`\"'])", text))
        self.assertIn("style=${{", texts["gantt.js"])
        self.assertIn("style=${{", texts["kit.js"])

    def test_the_brand_replaces_the_default_tokens_after_the_portals_own_sheet(self):
        page = (SHELL / "index.html").read_text("utf-8")
        self.assertLess(page.index('href="/static/portal.css"'), page.index('href="/brand/brand.css"'))
        tokens = set(re.findall(r"(--[a-z-]+):", (SHELL / "portal.css").read_text("utf-8")))
        self.assertLessEqual(set(re.findall(r"(--[a-z-]+):", brand.css("#2456d6"))), tokens)

    def test_every_entry_of_the_navigation_has_an_icon_of_the_set(self):
        kit = (SHELL / "js" / "kit.js").read_text("utf-8")
        icons = set(re.findall(r"^  ([a-z]+): \"M", kit, re.M))
        for panel in srv.Portal("/tmp", "t").panels:
            for link in panel.describe()["links"]:
                self.assertIn(link["icon"], icons, panel.id)

    def test_the_text_of_each_theme_reads_over_its_surfaces(self):
        sheet = (SHELL / "portal.css").read_text("utf-8")
        light = dict(re.findall(r"(--[a-z0-9-]+): (#[0-9a-f]{6});", sheet[:sheet.index(':root[data-theme="dark"]')]))
        dark = {**light, **dict(re.findall(r"(--[a-z0-9-]+): (#[0-9a-f]{6});",
                                           sheet[sheet.index(':root[data-theme="dark"]'):sheet.index("* {")]))}
        pairs = [("--text", s) for s in ("--bg", "--surface", "--surface-2", "--sunken")]
        pairs += [("--muted", s) for s in ("--bg", "--surface", "--surface-2")]
        pairs += [(f"--{t}-fg", f"--{t}-bg") for t in ("ok", "attention", "critical")]
        pairs += [("--on-primary", "--primary"), ("--on-accent-soft", "--accent-soft"), ("--accent-ink", "--surface"),
                  ("--on-pressed", "--pressed"), ("--chrome-text", "--chrome"), ("--chrome-muted", "--chrome-field"),
                  ("--chrome-faint", "--chrome"), ("--on-accent-chrome", "--accent-chrome")]
        for theme, tokens in (("light", light), ("dark", dark)):
            for ink, under in pairs:
                with self.subTest(theme=theme, ink=ink, under=under):
                    self.assertGreaterEqual(brand.contrast(tokens[ink], tokens[under]), 4.5)

    def test_the_markdown_renderer_keeps_only_safe_links(self):
        text = (SHELL / "js" / "markdown.js").read_text("utf-8")
        self.assertIn("export function safeHref", text)
        self.assertIn("same-origin.invalid", text)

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
        for title in ("Início", "Specs", "Suporte"):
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
