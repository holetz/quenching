"""The `tarefas` panel of the project portal (spec 2692), ported from bricksmith's
`tests/unit/portal/test_portal_tasks.py` and `work/test_cli_{reads,writes}.py`.

Every read and write runs the real `cq specs` verb in process (`quenching.specs.store_loan`) over a
memory store, so each panel read is checked for parity with the verb it stands for."""
import contextlib
import http.client
import datetime
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from datetime import date
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_okrs as okr_tests
from test_portal_marcos import in_another_day
from quenching.common.config import find_repo_root
from quenching.portal import panel as pm
from quenching.portal import server as srv
from quenching.portal import words
from quenching.portal.panels import all_panels, tarefas
from quenching.portal.panels.reading import age_days
from quenching.portal.panel import shown_reason
from quenching.specs import backends as backends_mod
from quenching.specs import effort, claims, roles, store_loan
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import _STORES
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.cli import main
from quenching.specs.schema import canonical_headings

TOKEN, PORT = "t0ken", 4321
AUTH = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN}
JSON = {**AUTH, "Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json"}

CAPTURED = """---
title: {title}
date: 2026-01-01
---

## Problem

Something is wrong.
"""
READY_BODY = "".join(f"## {h}\n\n{'- [ ] 1.1 build it' if h == 'Tasks' else h + ' text.'}\n\n"
                     for h in canonical_headings())
READY = "---\ntitle: {title}\ndate: 2026-01-01\n---\n\n" + READY_BODY
BLOCKED = CAPTURED + "\n## Tasks\n\n- [x] 1. first\n- [!] 2. second — blocked: needs a call\n"
EPIC = """---
title: Programa
date: 2026-01-01
level: epic
---

## Tasks

### 1. Primeira

- [ ] S1 Um — spec: #{a}
- [ ] S2 Dois — spec: #{b} — after: S1

### 2. Segunda

- [ ] S3 Três — spec: #{c} — after: S2
"""


class StoreCase(unittest.TestCase):
    """A memory store with a captured spec, a ready one, a blocked one and an epic over them."""

    def setUp(self):
        person = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0"})     # a person runs the server
        person.start()
        self.addCleanup(person.stop)
        tmp = tempfile.mkdtemp(prefix="quenching-tarefas-")
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "init", "-q", tmp], check=True)
        self.root = find_repo_root(os.path.realpath(tmp))
        self.backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.root] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        for text in (CAPTURED.format(title="Alfa"), READY.format(title="Beta"), BLOCKED.format(title="Gama")):
            self.backend.create_spec("plans", text)
        self.alfa, self.beta, self.gama = (str(s["id"]) for s in self.backend.list_specs("plans"))
        self.backend.create_spec("plans", EPIC.format(a=self.alfa, b=self.beta, c=self.gama))
        self.epic = str(self.backend.list_specs("plans")[-1]["id"])
        self.panel = tarefas.Tarefas(loan=store_loan)
        self.ctx = pm.PortalContext(self.root, "p")

    def cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            main(["--root", self.root, *argv, "--json"])
        return json.loads(out.getvalue())

    def approval(self, spec_id):
        return {"spec": spec_id, "version": self.panel.spec(self.ctx, {"id": spec_id})["version"]}

    def board(self, **query):
        return self.panel.board(self.ctx, query)

    def cards(self, data):
        return {c["id"]: c for col in data["columns"] for c in col["cards"]}


class CaptureRefusals(okr_tests.VerbFixture):
    """A capture the write would refuse creates nothing: the corrected text then gives one spec."""

    def setUp(self):
        super().setUp()
        person = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0"})
        person.start()
        self.addCleanup(person.stop)
        self.panel, self.ctx = tarefas.Tarefas(loan=store_loan), pm.PortalContext(self.path, "p")

    def count(self):
        _STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        store_loan._ANSWERS.clear()
        return self.cli("list")[1]["count"]

    def refused(self, write, body):
        with self.assertRaises(pm.Refused) as caught:
            write(self.ctx, body)
        return caught.exception

    def test_every_refusal_of_the_write_leaves_nothing_and_the_correction_one_spec(self):
        token = "ghp" + "_" + "A1b2" * 9
        good = {"title": "Ideia", "problem": "Falta algo."}
        cases = {"sp-write-unclosed-fence": {"problem": "Antes.\n```\nsem fim"},
                 "sp-leak": {"problem": "colado\u200baqui"},
                 "sp-leak ": {"problem": f"o token {token}"},
                 "sp-leak  ": {"title": f"Token {token}"},
                 "sp-write-omitted-notice": {"problem": "P.\n(omitted: 300 chars, see `rest`)"},
                 "sp-write-nested-heading": {"problem": "## Outra"},
                 "sp-write-mojibake": {"problem": "a descri??o n?o veio"},
                 "sp-bad-title": {"title": "a\x07b"}}
        for code, wrong in cases.items():
            with self.subTest(code=code, field=list(wrong)):
                before = self.count()
                error = self.refused(self.panel.capture, {**good, **wrong})
                self.assertEqual((422, code.strip()), (error.status, error.code))
                self.assertEqual(before, self.count())
                done = self.panel.capture(self.ctx, good)
                self.assertEqual(before + 1, self.count())
                self.assertIn("Falta algo.", self.cli("section", done["spec"], "Problem")[1]["sections"][0]["body"])

    def test_every_wrong_type_of_a_text_field_is_400_and_creates_nothing(self):
        good = {"parent": "1", "kind": "story", "title": "T", "story": "S", "problem": "p", "subject": "", "text": "t"}
        writes = {self.panel.capture: ("title", "problem", "subject", "level"),
                  self.panel.child_new: ("kind", "title", "story", "problem", "subject"),
                  self.panel.note: ("text",)}
        before = self.count()
        for write, names in writes.items():
            for name in names:
                for wrong in (True, 7, 1.5, [], ["a"], {"a": 1}):
                    with self.subTest(write=write.__name__, field=name, value=wrong):
                        error = self.refused(write, {**good, name: wrong})
                        self.assertEqual((400, "sp-portal-bad-type"), (error.status, error.code))
        self.assertEqual(before, self.count())
        self.panel.capture(self.ctx, {**good, "tags": [1]})                 # no write reads `tags`
        self.assertEqual(before + 1, self.count())

    def test_an_indented_first_line_and_a_fenced_heading_are_kept(self):
        for problem in ("    code()\n\ndepois", "```\n## Problem\n```"):
            done = self.panel.capture(self.ctx, {"title": "T", "problem": f"\n{problem}\n\n"})
            body = self.cli("section", done["spec"], "Problem")[1]["sections"][0]["body"]
            self.assertEqual(problem, body.strip("\n"))

    def test_a_new_feature_checks_both_specs_before_the_first(self):
        parent = self.panel.capture(self.ctx, {"title": "Pai", "problem": "p"})["spec"]
        good = {"parent": parent, "kind": "feature", "title": "Recurso", "story": "Primeira", "problem": "p"}
        before = self.count()
        for wrong in ({"story": "a\x07b"}, {"title": "a\x07b"}, {"problem": "```"}):
            with self.subTest(wrong=wrong):
                self.assertNotIn("created", self.refused(self.panel.child_new, {**good, **wrong}).extra)
                self.assertEqual(before, self.count())
        self.panel.child_new(self.ctx, good)
        self.assertEqual(before + 2, self.count())

    def test_what_only_the_store_refuses_after_a_write_names_what_was_created(self):
        parent = self.panel.capture(self.ctx, {"title": "Pai", "problem": "p"})["spec"]
        body = {"parent": parent, "kind": "feature", "title": "Recurso", "story": "Primeira", "problem": "p"}
        real, calls = GitBackend.create_spec, []

        def second_fails(backend, *args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise BackendRefusal({"code": "sp-git-cas-exhausted", "exit": 2, "message": "corrida"})
            return real(backend, *args, **kwargs)

        before = self.count()
        with mock.patch.object(GitBackend, "create_spec", second_fails):
            error = self.refused(self.panel.child_new, body)
        self.assertEqual(before + 1, self.count())
        self.assertEqual(1, len(error.extra["created"]))
        self.assertIn(f"já gravado: a #{error.extra['created'][0]}", error.message)

        def remote_gone(backend, *args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise BackendRefusal({"code": "sp-git-fetch-failed", "exit": 2, "message": "remoto"})
            return real(backend, *args, **kwargs)

        calls.clear()
        with mock.patch.object(GitBackend, "create_spec", remote_gone):
            error = self.refused(self.panel.child_new, {**body, "title": "Outro", "story": "Outra"})
        self.assertIn("já gravado", error.message)
        self.assertNotIn("nada foi gravado", error.message)

    def test_a_single_capture_the_store_refuses_leaves_nothing(self):
        before = self.count()
        refusal = BackendRefusal({"code": "sp-git-push-failed", "exit": 2, "message": "remoto"})
        with mock.patch.object(GitBackend, "create_spec", side_effect=refusal):
            self.refused(self.panel.capture, {"title": "T", "problem": "p"})
        self.assertEqual(before, self.count())

    def test_two_captures_at_once_give_two_specs(self):
        before, done = self.count(), []
        portal_lock = threading.RLock()                 # the server holds its lock around each write

        def capture(title):
            with portal_lock:
                done.append(self.panel.capture(self.ctx, {"title": title, "problem": "p"})["spec"])

        threads = [threading.Thread(target=capture, args=(t,)) for t in ("Um", "Dois")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual((2, before + 2), (len(set(done)), self.count()))


class SpecFindings(okr_tests.VerbFixture):
    """On the git store: the box records a PO note, and the spec view counts the open findings."""

    def setUp(self):
        super().setUp()
        person = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0"})
        person.start()
        self.addCleanup(person.stop)
        ident = GitBackend(self.path).create_spec("plans", READY.format(title="Alfa"))
        self.ident = ident.rsplit("/", 1)[1].split(".")[0]
        self.panel, self.ctx = tarefas.Tarefas(loan=store_loan), pm.PortalContext(self.path, "p")
        self.fresh_read()

    def fresh_read(self):
        _STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        store_loan._ANSWERS.clear()

    def test_the_box_is_a_note_and_a_decision_goes_to_the_design(self):
        for body in ({"text": "o disco enche"}, {"text": "mudança pedida: outro nome", "subject": "decision"},
                     {"text": "decision: fica o nome"}):
            self.panel.note(self.ctx, {"spec": self.ident, **body})
        with self.assertRaises(pm.Refused):
            self.panel.note(self.ctx, {"spec": self.ident, "text": "x", "subject": "outro"})
        self.fresh_read()
        notes = self.cli("notes")[1]["notes"]
        self.assertEqual([("risk", "o disco enche"), ("decision", "mudança pedida: outro nome")],
                         sorted([(n["subject"], n["text"]) for n in notes], reverse=True))
        data = self.panel.spec(self.ctx, {"id": self.ident})
        self.assertEqual((["fica o nome"], []), (data["decisions"], data["discoveries"]))
        self.assertEqual({"open": 0, "list": f"cq specs findings --spec {self.ident}"}, data["findings"])

    def test_a_decision_added_after_the_approval_is_marked_with_who_wrote_it(self):
        def run(*argv):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(0, main(["--root", self.path, *argv]), argv)

        run("discover", self.ident, "decision: aprovada")
        run("record", self.ident, "approved", "--by", "human-in-context")
        self.fresh_read()
        self.assertEqual({}, self.panel.spec(self.ctx, {"id": self.ident})["after_approval"])
        with mock.patch.dict(os.environ, {roles.AGENT_ENV: "1"}):
            run("discover", self.ident, "decision: B no escopo")
        run("discover", self.ident, "decision: A cai")
        self.fresh_read()
        data = self.panel.spec(self.ctx, {"id": self.ident})
        self.assertEqual({"B no escopo": {"agent": True}, "A cai": {"agent": False}}, data["after_approval"])
        self.assertEqual(["aprovada", "B no escopo", "A cai"], data["decisions"])

    def test_a_revoked_approval_is_shown_with_its_date_who_and_reason(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, main(["--root", self.path, "record", self.ident, "approved", "--by", "human-in-context"]))
        self.fresh_read()
        approved = self.panel.spec(self.ctx, {"id": self.ident})
        self.assertIn(f'record {self.ident} approved --revoke', approved["revoke_command"])
        self.assertNotIn("revoked", approved)
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(0, main(["--root", self.path, "record", self.ident, "approved", "--revoke", "mudou",
                                      "--by", "human-in-context"]))
        self.fresh_read()
        data = self.panel.spec(self.ctx, {"id": self.ident})
        self.assertEqual({"date": datetime.date.today().isoformat(), "who": "", "reason": "mudou"}, data["revoked"])
        self.assertEqual((False, None), (data["approved"], data.get("revoke_command")))

    def test_the_refusal_of_a_subject_and_the_new_screen_sentences_are_said_in_both_languages(self):
        for code, said in (("pt-BR", "`subject` é `risk` ou `decision`"), ("en", "`subject` is `risk` or `decision`")):
            with self.subTest(code), words.speaking(code):
                with self.assertRaises(pm.Refused) as caught:
                    self.panel.note(self.ctx, {"spec": self.ident, "text": "x", "subject": "outro"})
                self.assertEqual(said, caught.exception.message)
                self.assertEqual(said, words.tr("`subject` é `risk` ou `decision`"))
        with words.speaking("en"):
            self.assertEqual(["Open findings: {n}", "Open findings: not read", "Execution"],
                             [words.entries("en")[k] for k in
                              ("Achados em aberto: {n}", "Achados em aberto: não lidos", "Execução@@section")])


class SpecOkrs(okr_tests.VerbFixture):
    def test_the_spec_view_lists_the_key_results_it_contributes_to(self):
        ident = GitBackend(self.path).create_spec("plans", CAPTURED.format(title="Alfa")).rsplit("/", 1)[1].split(".")[0]
        panel, ctx = tarefas.Tarefas(loan=store_loan), pm.PortalContext(self.path, "p")

        def shown():
            _STORES.clear()
            backends_mod._BACKEND_CACHE.clear()
            store_loan._ANSWERS.clear()
            return panel.spec(ctx, {"id": ident})["okrs"]

        self.assertEqual([], shown())
        self.cli("okr-set", "o1", "--name", "Cadastro", "--kr", json.dumps(okr_tests.SHARE))
        self.cli("okr-link", ident, "o1", "adesao", "--why", "muda o cadastro")
        self.assertEqual([("o1", "Cadastro", "Adesão", "linked")],
                         [(r["objective"], r["objectiveName"], r["resultName"], r["status"]) for r in shown()])


class Levels(StoreCase):
    def test_a_story_says_what_it_is_missing_and_a_feature_is_a_card(self):
        def add(text):
            self.backend.create_spec("plans", text)
            return str(self.backend.list_specs("plans")[-1]["id"])

        alone = add(CAPTURED.format(title="Sozinha"))
        only_epic = add(CAPTURED.format(title="Direta"))
        kept = add(CAPTURED.format(title="Contida"))
        listed = "\n## Tasks\n\n- [ ] S1 Um — spec: #{}\n"
        feature = add(CAPTURED.format(title="Frente") + listed.format(kept))
        epic = add(EPIC.split("## Tasks")[0].format() + listed.format(only_epic)
                   + f"- [ ] S2 Dois — spec: #{feature}\n")
        cards = self.cards(self.board())
        self.assertEqual((cards[alone]["level"], cards[alone]["loose"]), ("story", "Avulsa"))
        self.assertEqual((cards[only_epic]["epics"], cards[only_epic]["loose"]), ([epic], "Sem feature"))
        self.assertEqual((cards[kept]["features"], cards[kept]["loose"]), ([feature], None))
        self.assertEqual((cards[feature]["level"], cards[feature]["epics"]), ("feature", [epic]))
        self.assertNotIn(epic, cards)
        self.assertEqual(set(self.cards(self.board(epic=epic))), {only_epic, feature, kept})


class OpenBlock(StoreCase):
    def test_an_open_block_puts_the_card_in_blocked_and_the_epic_agrees(self):
        info = self.backend.read_spec(self.beta)[0]
        self.backend.write_spec(info, info["text"]
                                .replace("date: 2026-01-01", "date: 2026-01-01\napproved: {date: 2026-01-01, by: human}")
                                .replace("Discoveries text.", "- blocked: a person decides"))
        data = self.board()
        card = self.cards(data)[self.beta]
        self.assertEqual(("blocked", True, "a person decides"),
                         (card["stage"], card["blocked"], card["block_reason"]))
        column = next(c for c in data["columns"] if c["stage"] == "blocked")
        self.assertIn(self.beta, [c["id"] for c in column["cards"]])
        self.assertNotIn("block_reason", self.cards(data)[self.alfa])
        view = self.panel.epic(self.ctx, {"id": self.epic})
        (member,) = [m for m in [*view["loose_stories"], *view["members"]] if m["spec"] == self.beta][:1]
        self.assertEqual(("blocked", True, "blocked"),
                         (member["status"], member["blocked"], member["lane"]), member)
        (wait,) = [w for w in view["waiting"] if w["spec"] == self.beta]
        self.assertIn("a person decides", wait["reason"])


class Contract(StoreCase):
    def test_the_panel_keeps_the_contract_and_is_mounted_in_trabalho(self):
        self.assertIsNone(pm.check(self.panel))
        self.assertEqual((self.panel.id, self.panel.section, self.panel.screen), ("tarefas", "work", True))
        self.assertIn("tarefas", [p.id for p in all_panels()])

    def test_each_write_names_the_role_action_the_policy_gives_its_route(self):
        for name, action in self.panel.writes().items():
            with self.subTest(write=name):
                self.assertEqual(action.action, roles.PORTAL_ACTIONS[name])

    def test_without_the_store_loan_the_panel_is_unavailable(self):
        self.assertTrue(tarefas.Tarefas(loan=object()).available(self.ctx))
        self.assertIsNone(self.panel.available(self.ctx))


class Fila(StoreCase):
    def test_each_card_says_why_it_stands_where_it_does(self):
        data = self.panel.board(self.ctx, {})
        cards = [c for col in data["columns"] for c in col["cards"]]
        self.assertTrue(cards)
        for card in cards:
            self.assertIn("Sem marco", card["reason"])
        self.assertEqual(tarefas._why({"tier": 2, "service": {"wsjf": None, "direction": {
            "milestone": "m", "position": 2, "motive": "contrato", "via": "dependency", "because": "7"}}},
            {"m": "Entrega"}), "Marco Entrega (2º na fila): contrato · é preciso para a #7 · sem custo de atraso")


class Reads(StoreCase):
    def _snapshot_with(self, spec_id, expires):
        lease = {"spec": spec_id, "holder": "m1:-", "label": "maria", "stage": "execute", "expires": expires}
        at = datetime.datetime(2026, 12, 22, tzinfo=datetime.timezone.utc)
        snap = {"available": True, "scope": "remote", "me": "m1", "at": at, "leases": {spec_id: lease}}
        return mock.patch("quenching.specs.commands.read.claims.snapshot", return_value=snap)

    def test_an_expired_reservation_leaves_no_marker(self):
        with self._snapshot_with(self.alfa, "2026-12-21T00:00:00Z"):
            self.assertIsNone(self.cards(self.board())[self.alfa]["claimed"])
        with self._snapshot_with(self.alfa, "2026-12-23T00:00:00Z"):
            self.assertEqual(self.cards(self.board())[self.alfa]["claimed"], "maria")

    def test_a_scalar_tag_is_one_tag_not_its_letters(self):
        text = CAPTURED.format(title="Delta").replace("date: 2026-01-01", "date: 2026-01-01\ntags: infra")
        self.backend.create_spec("plans", text)
        delta = str(self.backend.list_specs("plans")[-1]["id"])
        data = self.board()
        self.assertEqual(self.cards(data)[delta]["tags"], ["infra"])
        self.assertEqual(data["tags"], ["infra"])

    def test_the_full_list_reuses_the_reservations_across_reads(self):
        claims.invalidate()
        self.addCleanup(claims.invalidate)
        clock = [1000.0]
        with mock.patch.object(claims.time, "monotonic", lambda: clock[0]), \
                mock.patch.object(claims, "Store", wraps=claims.Store) as store:
            for _ in range(4):
                self.board()
                clock[0] += 30
            self.assertEqual(store.call_count, 1)
            clock[0] += claims.LIST_TTL
            self.board()
            self.assertEqual(store.call_count, 2)

    def test_the_board_carries_the_tags_and_the_reservation_of_a_spec(self):
        text = CAPTURED.format(title="Delta").replace("date: 2026-01-01", "date: 2026-01-01\ntags: [infra, ux]")
        self.backend.create_spec("plans", text)
        delta = str(self.backend.list_specs("plans")[-1]["id"])
        lease = {"spec": delta, "holder": "m1:-", "stage": "execute"}
        snap = {"available": True, "scope": "remote", "me": "m1", "at": "2026-12-22T00:00:00Z",
                "leases": {delta: lease}}
        reading = {"holder": "m1:-", "label": "maria", "expires": None, "mine": True, "live": True}
        with mock.patch("quenching.specs.commands.read.claims.snapshot", return_value=snap), \
                mock.patch("quenching.specs.commands.read.claims.reading",
                           side_effect=lambda s, i, t=False: reading if str(i) == delta else None):
            data = self.board()
        cards = self.cards(data)
        self.assertEqual(cards[delta]["tags"], ["infra", "ux"])
        self.assertEqual(cards[delta]["claimed"], "maria")
        self.assertIsNone(cards[self.alfa]["claimed"])
        self.assertEqual(cards[self.alfa]["tags"], [])
        self.assertEqual(data["tags"], ["infra", "ux"])
        self.assertEqual([c["id"] for col in self.board(tag="ux")["columns"] for c in col["cards"]], [delta])

    def test_the_board_shows_and_filters_the_type_under_its_label(self):
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"workItemTypes": {"urgencia": {"description": "Down.", "name": "Hotfix"},
                                                   "epic": {"description": "Old."}}}}, handle)
        text = CAPTURED.format(title="Delta").replace("date: 2026-01-01", "date: 2026-01-01\nworkItemType: urgencia")
        self.backend.create_spec("plans", text)
        delta = str(self.backend.list_specs("plans")[-1]["id"])
        data = self.board()
        self.assertEqual(data["types"], [{"id": "urgencia", "name": "Hotfix"}])
        self.assertEqual((self.cards(data)[delta]["type"], self.cards(data)[self.alfa]["type"]), ("Hotfix", None))
        self.assertEqual(list(self.cards(self.board(type="urgencia"))), [delta])
        self.assertEqual(self.panel.spec(self.ctx, {"id": delta})["type"], "Hotfix")
        self.assertIsNone(self.panel.spec(self.ctx, {"id": self.alfa})["type"])

    def test_the_board_groups_open_specs_by_stage_in_the_ranks_order(self):
        data = self.board()
        ranks = {str(r["id"]): r["rank"] for r in self.cli("rank")["specs"]}
        rows = {str(r["id"]): r for r in self.cli("list", "--full")["specs"]}
        cards = self.cards(data)
        self.assertNotIn(self.epic, cards)  # an epic is not a card
        for spec_id, card in cards.items():
            row = rows[spec_id]
            self.assertEqual(card["stage"], "blocked" if row["tasks"]["blocked"] else row["stage"])
            self.assertEqual(card["rank"], ranks[spec_id])
        for column in data["columns"]:
            ranks = [c["rank"] for c in column["cards"]]
            self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(data["columns"][0]["stage"], "captured")
        self.assertEqual(cards[self.gama]["stage"], "blocked")
        self.assertTrue(cards[self.gama]["blocked"])
        self.assertEqual((data["total"], data["shown"]), (3, 3))
        self.assertEqual(data["epics"], [{"id": self.epic, "title": "Programa"}])
        self.assertTrue(data["writable"])

    def test_a_card_stands_on_its_step_with_its_epic_progress_and_age(self):
        data = self.board()
        cards = self.cards(data)
        self.assertEqual([(step["title"], step["cards"]) for step in data["lanes"]],
                         [("Triagem", [self.alfa]), ("Desenho", [self.beta]), ("Execução", [self.gama]),
                          ("Revisão", [])])  # a blocked spec keeps its step
        self.assertEqual(cards[self.gama]["epic"], {"id": self.epic, "title": "Programa", "wave": 2})
        self.assertEqual(cards[self.gama]["tasks"], {"done": 1, "total": 2})
        self.assertEqual([c for c in cards if cards[c]["waits"]], [self.beta, self.gama])
        age = (datetime.date.today() - datetime.date(2026, 1, 1)).days
        self.assertLessEqual(abs(cards[self.alfa]["age_days"] - age), 1)

    def test_an_approved_spec_is_in_execution_and_one_with_a_review_in_review(self):
        self.panel.approve(self.ctx, self.approval(self.beta))
        self.assertEqual(self.cards(self.board())[self.beta]["lane"], "build")
        store_loan.verb(self.root, ["record", self.beta, "reviewed", "--set=date=2026-01-03"])
        self.assertEqual(self.cards(self.board())[self.beta]["lane"], "review")

    def test_a_spec_has_one_place_whatever_the_filter_and_an_epic_takes_none(self):
        self.cli("record", self.epic, "priority", "--set=level=1")
        data = self.board()
        places = {i: c["place"] for i, c in self.cards(data).items()}
        self.assertEqual(sorted(places.values()), [1, 2, 3])
        for spec_id, place in places.items():
            self.assertEqual(self.cards(self.board(q=f"#{spec_id}"))[spec_id]["place"], place)
            read = self.panel.spec(self.ctx, {"id": spec_id})
            self.assertEqual((read["rank"], read["open"]), (place, 3))
        self.assertIsNone(self.panel.spec(self.ctx, {"id": self.epic})["rank"])

    def test_the_board_filters_by_team_and_person(self):
        text = CAPTURED.format(title="Delta").replace("date: 2026-01-01", "date: 2026-01-01\nowner: ana\nteam: web")
        self.backend.create_spec("plans", text)
        delta = str(self.backend.list_specs("plans")[-1]["id"])
        self.assertEqual((self.board()["teams"], self.board()["people"]), (["web"], ["ana"]))
        self.assertEqual(set(self.cards(self.board(person="ana"))), {delta})
        self.assertEqual(set(self.cards(self.board(team="web"))), {delta})
        self.assertEqual(self.cards(self.board(person="rui")), {})

    def test_the_board_filters_by_epic_and_text(self):
        self.assertEqual(set(self.cards(self.board(q="beta"))), {self.beta})
        self.assertEqual(set(self.cards(self.board(q=f"#{self.alfa}"))), {self.alfa})
        by_epic = self.cards(self.board(epic=self.epic))
        self.assertEqual(set(by_epic), {self.alfa, self.beta, self.gama})
        self.assertEqual(by_epic[self.beta]["waiting_on"], ["S1"])

    def test_read_only_hides_the_writes(self):
        ctx = pm.PortalContext(self.root, "p", read_only=True)
        data = self.panel.board(ctx, {})
        self.assertEqual((data["writable"], data["can_approve"]), (False, False))

    def test_the_spec_read_carries_the_verbs_sections_tasks_and_records(self):
        self.cli("discover", self.beta, "achado solto")
        self.cli("discover", self.beta, "decision: escolhido A")
        data = self.panel.spec(self.ctx, {"id": self.beta})
        status = self.cli("status", self.beta)
        self.assertEqual((data["id"], data["title"], data["stage"]), (self.beta, "Beta", status["stage"]))
        self.assertTrue(data["ready"])
        heads = [s["heading"] for s in data["sections"]]
        self.assertEqual(heads[:2], ["Problem", "Proposal"])
        self.assertNotIn("Discoveries", heads)
        problem = next(s for s in data["sections"] if s["heading"] == "Problem")
        self.assertEqual(problem["body"], self.cli("section", self.beta, "Problem")["sections"][0]["body"].strip())
        self.assertEqual(data["tasks"], [{"id": t["id"], "checked": False, "text": t["text"]}
                                         for t in self.cli("show", self.beta)["tasks"]])
        self.assertEqual((data["discoveries"], data["decisions"]), (["achado solto"], ["escolhido A"]))
        self.assertEqual(data["cli"], f"cq specs show {self.beta} --json")

    def test_the_spec_read_carries_the_commit_of_each_task_that_has_one(self):
        first = self.cli("show", self.beta)["tasks"][0]["id"]
        sha = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678"
        self.cli("task", self.beta, "--check", first, "--commit", sha, "--subject", "um assunto")
        tasks = self.panel.spec(self.ctx, {"id": self.beta})["tasks"]
        self.assertEqual(tasks[0]["commit"], sha)
        self.assertFalse(any("commit" in t for t in tasks[1:]))

    def test_the_spec_read_carries_its_steps_place_epic_and_dependencies(self):
        self.cli("depends", "--spec", self.beta, "--add", self.alfa)
        data = self.panel.spec(self.ctx, {"id": self.beta})
        self.assertEqual([(s["title"], s["state"]) for s in data["trail"]],
                         [("Captura", "done"), ("Triagem", "done"), ("Desenho", "current"), ("Execução", "todo"),
                          ("Revisão", "todo"), ("Concluída", "todo")])
        self.assertEqual((data["trail"][0]["note"], data["trail"][3]["note"]), ("2026-01-01", ""))
        self.assertEqual((data["lane"], data["epic"]["id"], data["open"]), ("design", self.epic, 3))
        self.assertEqual(data["waiting"]["kind"], "approval")
        self.assertEqual(data["depends_on"], [{"id": self.alfa, "title": "Alfa", "lane": "triage"}])
        self.assertEqual([d["id"] for d in self.panel.spec(self.ctx, {"id": self.alfa})["dependents"]], [self.beta])

    def test_the_epic_read_carries_its_waves_members_and_what_waits(self):
        data = self.panel.epic(self.ctx, {"id": self.epic})
        self.assertEqual(data["groups"], [{"wave": 1, "title": "Primeira"}, {"wave": 2, "title": "Segunda"}])
        self.assertEqual([(m["lane"], m["tasks"]) for m in data["members"]],
                         [("triage", {"done": 0, "total": 0}), ("design", {"done": 0, "total": 1}),
                          ("blocked", {"done": 1, "total": 2})])
        self.assertEqual({w["spec"] for w in data["waiting"]}, {self.beta, self.gama})
        self.assertEqual((data["position"], data["objective"]), (1, ""))

    def test_the_epic_shows_each_waiting_spec_once_and_a_question_is_not_a_block(self):
        note = {"at": "2026-12-01T10:00:00Z", "subject": "question", "text": "qual?", "agent": True,
                "author": None, "replyTo": None, "refs": []}
        rows = [{**note, "id": n, "target": {"kind": "spec", "id": s}} for n, s in (
            ("n1", self.alfa), ("n2", self.beta), ("n3", self.beta))]
        self.backend.read_log = lambda kind: [json.dumps(r) for r in rows] if kind == "notes" else []
        before = {w["spec"]: (w["label"], w["questions"])
                  for w in self.panel.epic(self.ctx, {"id": self.epic})["waiting"]}
        self.assertEqual({self.alfa: ("1 pergunta", 1), self.beta: ("para aprovar · 2 perguntas", 2),
                          self.gama: ("bloqueada", 0)}, before)
        # Concluded: an open question still shows, as a question; nothing else of it does.
        for spec in (self.alfa, self.gama):
            info = self.backend.read_specs([spec])[spec]
            self.backend.write_spec(info, info["text"].rstrip() + "\n\n## Outcome\n\nFeito.\n")
            said = self.cli("promote", spec, "--to", "archive", "--outcome", "done", "--force")
            self.assertTrue(said["ok"], said)
        data = self.panel.epic(self.ctx, {"id": self.epic})
        self.assertEqual({self.alfa: ("1 pergunta", "question"), self.beta: ("para aprovar · 2 perguntas", "approval")},
                         {w["spec"]: (w["label"], w["kind"]) for w in data["waiting"]})
        self.assertEqual(len(data["waiting"]), len({w["spec"] for w in data["waiting"]}))
        both = next(w for w in data["waiting"] if w["spec"] == self.beta)
        self.assertEqual(["n2", "n3"], [n["note"] for n in both["notes"]])

    def test_the_home_numbers_come_from_the_summary_with_their_source(self):
        metrics = self.panel.summary(self.ctx).metrics
        self.assertEqual([(m.label, m.value, m.source) for m in metrics],
                         [("Specs", "2", "cq specs rank"), ("Specs abertas", "3", "cq specs list")])
        self.assertTrue(metrics[0].waits)

    def test_the_events_of_today_are_named_once_per_spec_and_kind_newest_first(self):
        def event(at, spec, kind, fields=()):
            return {"at": f"{tarefas.today()}T1{at}:00:00Z", "spec": int(spec), "kind": kind, "fields": list(fields)}
        feed = {"count": 4, "omitted": 0, "events": [
            event(1, self.alfa, "create"), event(2, self.beta, "record", ["approved"]),
            event(3, self.beta, "record", ["approved"]), event(4, self.beta, "section", ["Handoff"])]}

        class Feed:
            agent_run = staticmethod(store_loan.agent_run)

            @staticmethod
            def verb(root, argv, stdin=None):
                return (0, feed) if argv[0] == "activity" else store_loan.verb(root, argv, stdin)

        events = tarefas.Tarefas(loan=Feed()).today(self.ctx)
        self.assertEqual([(e.title, e.text) for e in events],
                         [("Spec aprovada", f"#{self.beta} Beta"), ("Spec capturada", f"#{self.alfa} Alfa")])
        self.assertEqual(self.panel.today(self.ctx), [])  # a store with no feed has no events

    def test_the_feed_and_the_ages_are_of_the_local_day_of_each_moment(self):
        """The store files an event under its UTC day; here the local day is another one."""
        in_another_day(self)
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        moments = {self.alfa: now, self.beta: now - datetime.timedelta(days=1)}
        events = [{"at": at.strftime("%Y-%m-%dT%H:%M:%SZ"), "spec": int(spec), "kind": "create"}
                  for spec, at in sorted(moments.items(), key=lambda pair: pair[1])]
        asked = []

        class Feed:
            agent_run = staticmethod(store_loan.agent_run)

            @staticmethod
            def verb(root, argv, stdin=None):
                if argv[0] != "activity":
                    return store_loan.verb(root, argv, stdin)
                asked.append(argv[argv.index("--since") + 1])
                return 0, {"count": len(events), "omitted": 0, "events": events}

        found = tarefas.Tarefas(loan=Feed()).today(self.ctx)
        self.assertEqual([f"#/tarefas/spec:{self.alfa}"], [e.href for e in found])
        self.assertEqual([(datetime.date.today() - datetime.timedelta(days=1)).isoformat()], asked)
        self.assertEqual(0, age_days(events[-1]["at"]))
        self.assertEqual(1, age_days(events[0]["at"]))

    def test_a_concluded_card_carries_its_type_and_a_type_filter_leaves_the_step_out(self):
        text = CAPTURED.format(title="Delta").replace("date: 2026-01-01", "date: 2026-01-01\nworkItemType: bug")
        self.backend.create_spec("archive", text)
        delta = str(self.backend.list_specs("archive")[-1]["id"])
        feed = {"count": 1, "omitted": 0, "events": [{"at": f"{tarefas.today()}T12:00:00Z", "spec": int(delta),
                                                       "kind": "archive"}]}

        class Feed:
            agent_run = staticmethod(store_loan.agent_run)

            @staticmethod
            def verb(root, argv, stdin=None):
                return (0, feed) if argv[0] == "activity" else store_loan.verb(root, argv, stdin)

        panel = tarefas.Tarefas(loan=Feed())
        self.assertEqual([(c["id"], c["type"]) for c in panel.board(self.ctx, {})["done"]], [(delta, "Bug")])
        self.assertEqual(panel.board(self.ctx, {"type": "bug"})["done"], [])

    def test_the_done_step_lists_only_what_is_delivered_now(self):
        """One panel across a reopening, as the served portal is: nothing it read before may stand."""
        events = []   # the memory store keeps no activity feed: one `archive` event per closing

        class Feed:
            agent_run = staticmethod(store_loan.agent_run)

            @staticmethod
            def verb(root, argv, stdin=None):
                feed = {"count": len(events), "omitted": 0, "events": events}
                return (0, feed) if argv[0] == "activity" else store_loan.verb(root, argv, stdin)

        panel = tarefas.Tarefas(loan=Feed())

        def close(spec, outcome):
            answer = self.cli("promote", spec, "--to", "archive", "--outcome", outcome, "--force")
            self.assertTrue(answer.get("ok"), answer)
            events.append({"at": f"{tarefas.today()}T1{len(events)}:00:00Z", "spec": int(spec), "kind": "archive"})

        def done():
            data = panel.board(self.ctx, {})
            count = next(lane["count"] for lane in data["lanes"] if lane["lane"] == "done")
            return count, [c["id"] for c in data["done"]], set(self.cards(data))

        store_loan.verb(self.root, ["section", self.alfa, "Outcome", "--write"], "Dropped.\n")
        close(self.alfa, "abandoned")
        close(self.beta, "done")
        self.assertEqual(done()[:2], (1, [self.beta]))
        self.cli("promote", self.beta, "--to", "plans")
        count, ids, open_ids = done()
        self.assertEqual((count, ids), (0, []))
        self.assertIn(self.beta, open_ids)
        self.assertEqual([e.title for e in panel.today(self.ctx) if e.title.startswith("Spec concl")], [])
        close(self.beta, "done")
        self.assertEqual(done()[:2], (1, [self.beta]))
        self.assertEqual([m.value for m in panel.summary(self.ctx).metrics if m.label == "Concluídas"], ["1"])
        titles = {e.href.rsplit(":", 1)[1]: e.title for e in panel.today(self.ctx)
                  if e.title.startswith("Spec ") and e.title.split()[1] in ("concluída", "abandonada")}
        self.assertEqual(titles, {self.beta: "Spec concluída", self.alfa: "Spec abandonada"})

    def test_a_refused_feed_keeps_the_deliveries_in_their_place_with_a_reason_that_names_no_path_or_remote(self):
        class Feed:
            agent_run = staticmethod(store_loan.agent_run)

            @staticmethod
            def verb(root, argv, stdin=None):
                if argv[0] != "activity":
                    return store_loan.verb(root, argv, stdin)
                return 2, {"ok": False, "code": "sp-git-fetch",
                           "message": "fetch of https://forge.example/acme/specs.git into "
                                      "'/var/tmp/a mirror/specs' and /opt/mirror was refused"}

        panel = tarefas.Tarefas(loan=Feed())
        metric, = (m for m in panel.summary(self.ctx).metrics if m.label == "Concluídas")
        self.assertEqual(("—", shown_reason("")), (metric.value, metric.unread))
        lane, = (lane for lane in panel.board(self.ctx, {})["lanes"] if lane["lane"] == "done")
        self.assertEqual((metric.unread, []), (lane["unread"], lane["cards"]))
        self.assertNotIn("count", lane)
        # A store that keeps no feed refused nothing: the number is left out, as before.
        self.assertEqual([], [m for m in self.panel.summary(self.ctx).metrics if m.label == "Concluídas"])
        self.assertEqual([], [lane for lane in self.board()["lanes"] if lane["lane"] == "done"])

    def test_a_refused_schedule_is_said_on_the_spec_with_a_clean_reason_and_never_as_no_dependency(self):
        class Cut:
            agent_run = staticmethod(store_loan.agent_run)

            @staticmethod
            def verb(root, argv, stdin=None):
                if argv[0] != "schedule":
                    return store_loan.verb(root, argv, stdin)
                return 2, {"ok": False, "code": "sp-git-fetch",
                           "message": "git@forge.example:acme/specs.git could not be fetched into /opt/mirror"}

        shown = tarefas.Tarefas(loan=Cut()).spec(self.ctx, {"id": self.alfa})
        self.assertEqual(shown_reason(""), shown["schedule_unread"])
        self.assertNotIn("schedule_unread", self.panel.spec(self.ctx, {"id": self.alfa}))

    def test_the_spec_read_marks_a_live_reservation_and_not_an_expired_one(self):
        with self._snapshot_with(self.alfa, "2026-12-23T00:00:00Z"):
            self.assertEqual(self.panel.spec(self.ctx, {"id": self.alfa})["claimed"], "maria")
        with self._snapshot_with(self.alfa, "2026-12-21T00:00:00Z"):
            self.assertIsNone(self.panel.spec(self.ctx, {"id": self.alfa})["claimed"])

    def test_the_spec_read_carries_the_tags(self):
        text = CAPTURED.format(title="Delta").replace("date: 2026-01-01", "date: 2026-01-01\ntags: [infra, ux]")
        self.backend.create_spec("plans", text)
        delta = str(self.backend.list_specs("plans")[-1]["id"])
        self.assertEqual(self.panel.spec(self.ctx, {"id": delta})["tags"], ["infra", "ux"])

    def test_an_unknown_spec_is_404_with_the_verbs_code(self):
        with self.assertRaises(pm.Refused) as caught:
            self.panel.spec(self.ctx, {"id": "999999"})
        self.assertEqual(caught.exception.status, 404)
        self.assertTrue(caught.exception.code.startswith("sp-"))

    def test_the_epic_names_who_has_more_hours_this_week_than_their_weekly_load(self):
        """The hours the Gantt's load sums, over every story in hand, whatever its epic (spec 3267)."""
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        path = os.path.join(self.root, ".agents", "quenching.json")

        def declare(hours):
            with open(path, "w", encoding="utf-8") as fh:
                json.dump({"specs": {"people": [{"id": "ana", "name": "Ana", "weeklyHours": hours}],
                                     "teams": [{"id": "web", "name": "Web", "members": ["ana"]}]}}, fh)

        def story(title, extra):
            self.backend.create_spec("plans", f"---\ntitle: {title}\ndate: 2026-01-01\nowner: ana\n{extra}---\n\n"
                                     "## Problem\n\nx\n")
            spec = str(self.backend.list_specs("plans")[-1]["id"])
            day = date.today().isoformat()
            self.cli("start", spec, day)
            self.cli("end", spec, day)
            return spec

        declare(2)
        hour = "humanEffort: {decide: 60, review: 0, act: 0, via: human}\n"
        inside = story("Dentro", "team: web\n" + hour)
        self.backend.create_spec("plans", EPIC.format(a=inside, b=self.beta, c=self.gama))
        epic = str(self.backend.list_specs("plans")[-1]["id"])

        def busy():
            return [t["busy"] for t in self.panel.epic(self.ctx, {"id": epic})["teams"] if t["name"] == "Web"][0]

        self.assertEqual([], busy())
        story("Fora", hour)
        story("Sem registro", "")
        self.assertEqual([{"name": "Ana", "minutes": 180.0, "limit": 2, "estimated": 1}], busy())
        declare(3)
        self.assertEqual([], busy())

        declare(2)
        day = date.today().isoformat()
        self.backend.create_spec("archive", f"---\ntitle: Largada\ndate: 2026-01-01\nowner: ana\noutcome: abandoned\n"
                                            f"start: {day}\nend: {day}\n{hour}---\n\n## Problem\n\nx\n")
        gone = str(self.backend.list_specs("archive")[-1]["id"])
        with mock.patch.object(tarefas, "pr_verdicts", lambda read, rows, ids: {gone: "unmerged"}):
            self.assertEqual(180.0, busy()[0]["minutes"])     # abandoned adds nothing, even read as unmerged

    def test_the_epic_reads_match_the_composition_of_status(self):
        self.assertEqual([e["id"] for e in self.panel.epics(self.ctx, {})["epics"]], [self.epic])
        data = self.panel.epic(self.ctx, {"id": self.epic})
        comp = self.cli("status", self.epic)["composition"]
        self.assertEqual([m["label"] for m in data["members"]], [i["label"] for i in comp["items"]])
        self.assertEqual(data["waves"], [g["title"] for g in comp["groups"]])
        self.assertEqual(data["critical_path"], comp["criticalPath"])
        self.assertEqual(data["progress"], {k: comp["progress"][k] for k in ("done", "total", "blocked", "ready")})
        self.assertEqual(data["edges"], [{"from": "S1", "to": "S2"}, {"from": "S2", "to": "S3"}])
        self.assertEqual([m["spec"] for m in data["members"]], [self.alfa, self.beta, self.gama])

    def test_the_epic_of_a_plain_spec_refuses(self):
        with self.assertRaises(pm.Refused) as caught:
            self.panel.epic(self.ctx, {"id": self.alfa})
        self.assertEqual((caught.exception.status, caught.exception.code), (422, "sp-portal-not-epic"))

    def test_decide_summary_and_inbox_list_what_waits_for_a_person(self):
        items = {i["spec"]: i for i in self.panel.decide(self.ctx, {})["items"]}
        self.assertEqual(set(items), {self.beta, self.gama})
        self.assertEqual((items[self.beta]["kind"], items[self.beta]["actions"]), ("approval", ["note"]))
        self.assertEqual((items[self.gama]["kind"], items[self.gama]["actions"]), ("decision", ["note"]))
        summary = self.panel.summary(self.ctx)
        self.assertEqual((summary.state, summary.waiting), ("attention", 2))
        inbox = {i.id: i for i in self.panel.inbox(self.ctx)}
        self.assertEqual(dict(inbox[f"approval-{self.beta}"].action), {})
        self.assertEqual(inbox[f"approval-{self.beta}"].href, f"#/tarefas/spec:{self.beta}")
        self.assertEqual(dict(inbox[f"decision-{self.gama}"].action), {})

    def test_a_human_step_is_in_the_queue_on_the_card_and_on_the_spec(self):
        self.backend.read_refusal, self.backend.element_refusals = None, {}
        rows = [{"id": "regra", "name": "Definir a regra", "due": "2027-01-15", "specs": [self.alfa]},
                {"id": "acesso", "name": "Liberar o acesso", "specs": [self.alfa],
                 "closed": {"outcome": "done", "by": "ana", "date": "2027-01-02", "result": "só leitura"}}]
        self.backend.read_elements = lambda kind: (rows if kind == "step" else [], [])
        item = next(i for i in self.panel.decide(self.ctx, {})["items"] if i["kind"] == "step")
        self.assertEqual(("step-regra", f"#/tarefas/spec:{self.alfa}", []),
                         (item["id"], item["href"], item["actions"]))
        self.assertIn("2027-01-15", item["reason"])
        self.assertIn("step-regra", [i.id for i in self.panel.inbox(self.ctx)])
        cards = self.cards(self.board())
        self.assertEqual((["Definir a regra"], []), (cards[self.alfa]["waits_for"], cards[self.beta]["waits_for"]))
        shown = self.panel.spec(self.ctx, {"id": self.alfa})
        self.assertEqual([("regra", "open", None), ("acesso", "done", "só leitura")],
                         [(s["id"], s["state"], s["result"]) for s in shown["steps"]])
        self.assertEqual([], shown["depends_on"])

    def test_a_step_with_no_link_does_not_empty_the_queue(self):
        self.backend.read_refusal, self.backend.element_refusals = None, {}
        rows = [{"id": "orfa", "name": "Sem vínculo"}]
        self.backend.read_elements = lambda kind: (rows if kind == "step" else [], [])
        items = {i["id"]: i for i in self.panel.decide(self.ctx, {})["items"]}
        self.assertIn(f"approval-{self.beta}", items)
        self.assertEqual("sem vínculo", items["step-orfa"]["where"])

    def test_decide_shows_every_item_the_verb_lists(self):
        note = {"at": "2026-12-01T10:00:00Z", "subject": "question", "text": "qual?", "agent": True, "author": None,
                "replyTo": None, "refs": []}
        done = self.backend.create_spec("archive", CAPTURED.format(title="Zeta")).rsplit("/", 1)[1]
        rows = [{**note, "id": n, "target": t} for n, t in (
            ("n1", {"kind": "spec", "id": self.beta}), ("n2", {"kind": "spec", "id": self.beta}),
            ("n3", {"kind": "milestone", "id": "m1"}), ("n4", {"kind": "project", "id": "p1"}),
            ("n5", {"kind": "spec", "id": done}))]
        self.backend.read_log = lambda kind: [json.dumps(r) for r in rows] if kind == "notes" else []
        listed = {(i["kind"], i.get("spec"), i.get("milestone"), i.get("project"), i.get("note"))
                  for g in self.cli("waiting")["groups"] for i in g["items"]}
        items = self.panel.decide(self.ctx, {})["items"]
        self.assertEqual(7, len(listed))
        self.assertEqual(len(listed), len(items))
        self.assertEqual({(n, s, m, p) for _, s, m, p, n in listed},
                         {(i.get("note"), i.get("spec"), i.get("milestone"), i.get("project"))
                          for i in items})
        inbox = self.panel.inbox(self.ctx)
        self.assertEqual((7, 7), (len({i.id for i in inbox}), self.panel.summary(self.ctx).waiting))


class Effort(StoreCase):
    """The effort of spec 2803: read after the screen, only from the verbs, the two sides apart."""

    def read(self, spec_id):
        return self.panel.reads()["effort"](self.ctx, {"id": spec_id})

    def fix(self, **body):
        body.setdefault("version", self.read(body["spec"])["version"])
        return self.panel.writes()["effort"].run(self.ctx, body)

    def test_a_spec_with_nothing_recorded_has_no_basis_never_zero(self):
        got = self.read(self.alfa)
        agent, human = got["effort"]["agent"], got["effort"]["human"]
        self.assertEqual((None, None), (agent["minutes"], agent["origin"]))
        self.assertEqual("default", human["origin"])      # an automatic ceiling, nobody's value
        self.assertIsNone(got["concluded"])
        self.assertEqual(got["bands"], [0, 5, 15, 30, 60, 120])
        self.assertNotIn("backtest", got["effort"]["agent"])

    def test_the_spec_read_of_the_screen_does_not_carry_the_effort(self):
        self.assertNotIn("effort", self.panel.spec(self.ctx, {"id": self.alfa}))

    def test_fixing_a_value_needs_a_reason_and_the_origin_becomes_the_person_at_once(self):
        for body in ({"spec": self.alfa, "decide": "5", "review": "15", "act": "0"},
                     {"spec": self.alfa, "why": "because"},
                     {"spec": self.alfa, "agent": "--clear", "why": "because"}):
            with self.assertRaises(pm.Refused) as caught:
                self.fix(**body)
            self.assertEqual(caught.exception.status, 422, body)
        self.fix(spec=self.alfa, agent="45", decide="5", review="15", act="0", why="seen it")
        got = self.read(self.alfa)["effort"]
        self.assertEqual((45, "human", "seen it"),
                         (got["agent"]["minutes"], got["agent"]["origin"], got["agent"]["why"]))
        self.assertEqual((20, "human"), (got["human"]["total"], got["human"]["origin"]))

    def test_a_page_older_than_the_fixed_value_does_not_overwrite_it(self):
        stale = self.read(self.alfa)["version"]
        self.fix(spec=self.alfa, agent="10", why="Ana mediu")
        for version, status, code in ((stale, 409, "sp-effort-changed"), (None, 409, "sp-effort-version-missing"),
                                      (7, 422, "sp-portal-bad-input"),
                                      (self.read(self.beta)["version"], 409, "sp-effort-changed")):
            with self.assertRaises(pm.Refused) as caught:
                self.fix(spec=self.alfa, agent="99", why="página velha", version=version)
            self.assertEqual((status, code), (caught.exception.status, caught.exception.code), version)
        self.assertEqual((10, "Ana mediu"), tuple(self.read(self.alfa)["effort"]["agent"][k] for k in ("minutes", "why")))
        self.fix(spec=self.alfa, agent="99", why="depois de ler")
        self.assertEqual(99, self.read(self.alfa)["effort"]["agent"]["minutes"])

    def test_the_version_of_a_value_stored_with_any_text_is_the_one_the_write_takes(self):
        self.cli("effort", self.alfa, "--agent=10", "--why=  Ação — «medida» em 中文, com  espaços  ")
        self.fix(spec=self.alfa, agent="11", why="depois de ler")
        self.assertEqual(11, self.read(self.alfa)["effort"]["agent"]["minutes"])

    def test_an_estimate_that_moved_is_not_a_changed_value(self):
        read = self.read(self.alfa)["version"]
        self.cli("record", self.alfa, "priority", "--set=complexity=low")
        self.fix(spec=self.alfa, agent="45", why="seen it", version=read)

    def test_the_epic_totals_are_the_ones_the_verb_answers(self):
        self.fix(spec=self.alfa, decide="5", review="15", act="0", why="seen it")
        got = self.panel.reads()["effort-epic"](self.ctx, {"id": self.epic})
        self.assertEqual(got["effort"], self.cli("status", "--epic", self.epic, "--effort")["effort"])
        self.assertEqual((20, None, 3), (got["effort"]["human"]["minutes"], got["effort"]["agent"]["minutes"],
                                         got["effort"]["agent"]["noBasis"]))

    def test_the_waiting_view_carries_the_verbs_groups_and_minutes(self):
        self.fix(spec=self.beta, decide="5", review="15", act="0", why="seen it")
        data = self.panel.decide(self.ctx, {})
        verb = self.cli("waiting")
        self.assertEqual(data["people"], 0)
        self.assertEqual([(g["person"], g["name"], g["minutes"], g["noBasis"], len(g["ids"])) for g in data["groups"]],
                         [(g["person"], g["name"], g["minutes"], g["noBasis"], len(g["items"])) for g in verb["groups"]])
        items = {i["id"]: i for i in data["items"]}
        self.assertEqual(sorted(data["groups"][0]["ids"]), sorted(items))
        self.assertEqual(items[f"approval-{self.beta}"]["minutes"], 20)
        self.assertIsNone(items[f"decision-{self.gama}"]["minutes"])


class OverHttp(StoreCase):
    """A bound server over the memory store, with the agent markers of its environment in the test's hand."""

    MARKERS = ({roles.AGENT_ENV: "1"}, {roles.AGENT_ENV: "true"}, {roles.AGENT_ENV: "yes"},
               *({name: "1"} for name in roles.AGENT_ENVS))

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        lent = mock.patch.object(tarefas.PANEL, "_loan", store_loan)     # as `cq portal serve` lends it
        lent.start()
        self.addCleanup(lent.stop)
        self.server = srv.make_server(self.root, lender=store_loan)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.environ({roles.AGENT_ENV: "0"})

    def environ(self, markers):
        for name in (roles.AGENT_ENV, *roles.AGENT_ENVS):
            os.environ.pop(name, None)
        os.environ.update(markers)

    def call(self, method, route, body=None):
        portal, port = self.server.portal, self.server.server_address[1]
        link = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
        self.addCleanup(link.close)
        link.request(method, f"/api/panels/tarefas/{route}", None if body is None else json.dumps(body),
                     {"X-Quenching-Token": portal.token, "Origin": f"http://127.0.0.1:{port}",
                      "Content-Type": "application/json"})
        answer = link.getresponse()
        return answer.status, json.loads(answer.read())


class EffortOverHttp(OverHttp):
    """"Fixar valor" through a bound server: a person's write, unless an agent runs the portal."""

    def post(self, **body):
        body.setdefault("version", self.call("GET", f"effort?id={body['spec']}")[1]["version"])
        return self.call("POST", "effort", body)

    def records(self, spec_id):
        info, _ = self.backend.read_spec(spec_id)
        fm = info["frontmatter"]
        found = info["sections"].get("Discoveries")
        return fm.get(effort.AGENT_RECORD), fm.get(effort.HUMAN_RECORD), found["body"] if found and found["filled"] else ""

    def test_a_person_running_the_server_writes_as_a_person(self):
        for markers in ({roles.AGENT_ENV: "0"}, {}, {roles.AGENT_ENV: "0", "CLAUDECODE": "1"}):
            self.environ(markers)
            status, got = self.post(spec=self.alfa, agent="45", why="seen it")
            self.assertEqual((200, "human"), (status, self.records(self.alfa)[0]["via"]), (markers, got))

    def test_an_agent_running_the_server_writes_as_an_agent_under_every_marker(self):
        for markers in self.MARKERS:
            self.environ(markers)
            status, got = self.post(spec=self.alfa, agent="45", decide="5", review="15", act="0", why="guess")
            agent, human, _ = self.records(self.alfa)
            self.assertEqual((200, "agent", "agent", "agent", "agent"),
                             (status, agent["via"], agent["by"], human["via"], human["by"]), (markers, got))

    def test_an_agent_is_refused_over_a_persons_pin_under_every_marker(self):
        self.assertEqual(200, self.post(spec=self.alfa, agent="45", decide="5", review="15", act="0",
                                        why="seen it")[0])
        held = self.records(self.alfa)
        for markers in self.MARKERS:
            self.environ(markers)
            for body in ({"agent": "5"}, {"review": "30"}, {"agent": "5", "by": "human-in-context", "person": True}):
                status, got = self.post(spec=self.alfa, why="guess", **body)
                self.assertEqual((422, "sp-effort-pinned"), (status, got.get("code")), (markers, body, got))
                self.assertIn("seen it", got["message"])
                self.assertIn("agente", got["message"])
                self.assertNotIn("--by", got["message"])
            self.assertEqual(held, self.records(self.alfa), markers)

    def test_nothing_in_a_request_makes_an_agents_write_a_persons(self):
        self.environ({roles.AGENT_ENV: "1"})
        status, got = self.post(spec=self.alfa, agent="45", why="guess", person=True, via="human",
                                by="human-in-context")
        self.assertEqual((200, "agent", "agent"),
                         (status, self.records(self.alfa)[0]["via"], self.records(self.alfa)[0]["by"]), got)

    def test_a_person_replacing_a_value_leaves_the_trace_the_cli_leaves(self):
        for spec_id in (self.alfa, self.beta):
            self.cli("effort", spec_id, "--agent=45", "--why=first")
        trails = [self.records(spec_id)[2] for spec_id in (self.alfa, self.beta)]
        self.assertEqual(200, self.post(spec=self.alfa, agent="5", why="second")[0])
        self.cli("effort", self.beta, "--agent=5", "--why=second")
        self.assertEqual(self.records(self.beta)[:2], self.records(self.alfa)[:2])
        self.assertEqual(trails, [self.records(spec_id)[2] for spec_id in (self.alfa, self.beta)])


class ApproveOverHttp(OverHttp):
    """"Aprovar" stamps a person's approval, so a portal an agent runs neither takes it nor offers it (spec 2880)."""

    def approved(self):
        return self.cli("status", self.beta)["records"]["approved"]

    def offered(self):
        decide, spec = self.call("GET", "decide")[1], self.call("GET", f"spec?id={self.beta}")[1]
        return (spec["can_approve"], decide["can_approve"]), (spec.get("approve_how"), decide.get("approve_how"))

    def test_an_agent_running_the_server_approves_nothing_under_every_marker(self):
        held = self.backend.read_spec(self.beta)[0]["text"]
        for markers in self.MARKERS:
            self.environ(markers)
            for body in ({}, {"by": "human", "person": True, "agent": False}):
                status, got = self.call("POST", "approve", {"spec": self.beta, **body})
                self.assertEqual((403, "sp-portal-agent-approve"), (status, got.get("code")), (markers, body, got))
                self.assertIn(f"cq specs record {self.beta} approved --set=by=human", got["message"])
            self.assertEqual(held, self.backend.read_spec(self.beta)[0]["text"], markers)
            flags, how = self.offered()
            self.assertEqual((False, False), flags, markers)
            self.assertIn(f"record {self.beta} approved", how[0])
            self.assertIn("cq portal serve", how[1])

    def test_a_person_running_the_server_approves_as_before(self):
        self.assertEqual(((True, True), (None, None)), self.offered())
        version = self.call("GET", f"spec?id={self.beta}")[1]["version"]
        status, got = self.call("POST", "approve", {"spec": self.beta, "version": version})
        self.assertEqual((200, "human"), (status, self.approved()["by"]), got)

    def test_the_role_check_of_a_write_stays_a_persons_where_an_agent_runs_the_server(self):
        verdicts = {}
        for agents in ("allow", "enforce"):
            cfg = {"people": [{"id": "dev", "roles": ["dev"]}],
                   "rolePolicy": roles.read_role_policy({"rolePolicy": {"agents": agents}})[0]}
            for name, markers in (("person", {roles.AGENT_ENV: "0"}), ("agent", {"CLAUDECODE": "1"})):
                self.environ(markers)
                with mock.patch("quenching.specs.config.load_config", return_value=cfg), \
                        mock.patch("quenching.specs.directory.resolve_actor",
                                   return_value={"actor": cfg["people"][0], "via": "env", "ambiguous": []}):
                    warning, refusal = store_loan.guard("prioritize", self.root)
                verdicts[agents, name] = (warning or {}).get("why") or (refusal or {}).get("code")
        self.assertEqual(dict.fromkeys(((a, n) for a in ("allow", "enforce") for n in ("person", "agent")),
                                       "sp-role-forbidden"), verdicts)


class DetailReads(StoreCase):
    """What the detail panel reads for a feature, a story and an epic."""

    def setUp(self):
        super().setUp()
        self.backend.create_spec("plans", "---\ntitle: Recurso\ndate: 2026-01-01\n---\n\n## Tasks\n\n"
                                          f"- [ ] S1 Um — spec: #{self.alfa}\n")
        self.feature = str(self.backend.list_specs("plans")[-1]["id"])
        store_loan.verb(self.root, ["link", "add", self.epic, self.feature])
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"people": [{"id": "ana", "name": "Ana"}],
                                 "projects": [{"id": "p1", "name": "Um", "epics": [self.epic]}]}}, handle)

    def test_a_feature_answers_its_stories_and_its_parent_and_every_level_its_projects(self):
        data = self.panel.epic(self.ctx, {"id": self.feature})
        self.assertEqual(data["level"], "feature")
        self.assertEqual([m["spec"] for m in data["loose_stories"]], [self.alfa])
        self.assertEqual(data["parent"]["id"], self.epic)
        self.assertEqual([p["id"] for p in data["projects"]], ["p1"])
        for read in (self.panel.epic(self.ctx, {"id": self.epic}), self.panel.spec(self.ctx, {"id": self.alfa})):
            self.assertEqual([p["id"] for p in read["projects"]], ["p1"])

    def test_the_owner_and_the_due_are_written_only_over_what_the_panel_showed(self):
        for name, value in (("owner", "ana"), ("due", "2027-01-05")):
            with self.subTest(name=name):
                self.assertEqual({"spec": self.alfa},
                                 self.panel.writes()[name].run(self.ctx, {"spec": self.alfa, name: value, "was": ""}))
                with self.assertRaises(pm.Refused) as caught:
                    self.panel.writes()[name].run(self.ctx, {"spec": self.alfa, name: "", "was": ""})
                self.assertEqual((409, f"sp-{name}-changed"), (caught.exception.status, caught.exception.code))
                self.assertEqual(self.cli("status", self.alfa)[name] if name == "owner"
                                 else self.cli("due", self.alfa)["due"], value)
                self.panel.writes()[name].run(self.ctx, {"spec": self.alfa, name: "", "was": value})
        data = self.panel.spec(self.ctx, {"id": self.alfa})
        self.assertEqual((data["owner_id"], data["due_declared"]), (None, None))
        with self.assertRaises(pm.Refused) as caught:
            self.panel.owner(self.ctx, {"spec": self.alfa, "owner": "ana"})
        self.assertEqual("sp-portal-shown-missing", caught.exception.code)

    def test_a_milestone_is_taken_off_only_while_the_spec_holds_it(self):
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"milestones": [{"id": "m1", "name": "M", "due": "2027-01-01"}]}}, handle)
        self.cli("milestone", self.alfa, "--add", "m1")
        self.panel.milestone_unlink(self.ctx, {"spec": self.alfa, "milestone": "m1"})
        self.assertEqual([], self.cli("milestone", self.alfa)["milestones"])
        with self.assertRaises(pm.Refused) as caught:
            self.panel.milestone_unlink(self.ctx, {"spec": self.alfa, "milestone": "m1"})
        self.assertEqual("sp-portal-milestone-changed", caught.exception.code)


class Writes(StoreCase):
    def order(self):
        return [str(r["id"]) for r in sorted(self.cli("rank")["specs"], key=lambda r: r["rank"])]

    def test_rank_moves_the_spec_and_writes_only_priority_levels(self):
        before = self.order()
        moved, anchor = before[-1], before[0]
        done = self.panel.rank(self.ctx, {"spec": moved, "before": anchor, "version": self.board()["version"]})
        self.assertEqual(self.order()[0], moved)
        self.assertEqual(done["order"], self.order())
        self.assertEqual(done["changed"], [moved])
        self.assertEqual(self.cli("status", moved)["records"]["priority"]["level"], "10")
        again = self.panel.rank(self.ctx, {"spec": moved, "before": self.order()[1],
                                           "version": self.board()["version"]})
        self.assertEqual(again["changed"], [])  # the order already stored writes nothing

    def move(self, spec_id, where, anchor):
        return self.panel.rank(self.ctx, {"spec": spec_id, where: anchor, "version": self.board()["version"]})

    def level(self, **levels):
        for spec_id, value in levels.items():
            store_loan.verb(self.root, ["record", getattr(self, spec_id), "priority", f"--set=level={value}"])

    def test_a_move_into_a_free_level_writes_one_spec(self):
        self.level(alfa=10, beta=20, gama=30)
        done = self.move(self.gama, "before", self.beta)
        self.assertEqual(done["changed"], [self.gama])
        self.assertEqual(self.order()[:3], [self.alfa, self.gama, self.beta])

    def test_a_move_without_a_free_level_writes_only_the_neighbours_it_needs(self):
        self.level(alfa=1, beta=2, gama=3)
        self.backend.create_spec("plans", CAPTURED.format(title="Delta"))
        last = str(self.backend.list_specs("plans")[-1]["id"])
        store_loan.verb(self.root, ["record", last, "priority", "--set=level=40"])
        done = self.move(last, "before", self.beta)
        self.assertEqual(sorted(done["changed"]), sorted([last, self.beta, self.gama]))
        self.assertEqual(self.order(), done["order"])
        self.assertEqual(self.cli("status", self.alfa)["records"]["priority"]["level"], "1")

    def test_every_move_leaves_the_order_that_was_asked(self):
        self.level(alfa=5, beta=5)
        for spec_id, where, anchor in [(a, w, b) for a in self.order() for b in self.order() if a != b
                                       for w in ("before", "after")]:
            with self.subTest(spec=spec_id, where=where, anchor=anchor):
                done = self.move(spec_id, where, anchor)
                self.assertEqual(self.order(), done["order"])

    def test_a_move_the_class_of_service_would_undo_is_refused_and_writes_nothing(self):
        self.cli("service", "--spec", self.gama, "expedite")
        before = self.order()
        with self.assertRaises(pm.Refused) as caught:
            self.move(self.gama, "after", self.alfa)
        self.assertEqual((caught.exception.status, caught.exception.code), (422, "sp-portal-rank-group"))
        self.assertEqual(self.order(), before)

    def test_a_refused_move_names_what_orders_the_two_apart(self):
        self.cli("service", "--spec", self.gama, "expedite")
        with self.assertRaises(pm.Refused) as caught:
            self.move(self.gama, "after", self.alfa)
        self.assertIn("classe de serviço", caught.exception.message)
        self.assertNotIn("WSJF", caught.exception.message)
        self.cli("service", "--spec", self.gama, "standard")
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"milestones": [{"id": "marco", "due": "2099-01-10"}]}}, handle)
        self.cli("milestone", self.gama, "--add", "marco")
        rows = self.cli("rank")["specs"]
        inside, outside = (next(str(r["id"]) for r in rows if r["group"][0] == tier) for tier in (2, 3))
        with self.assertRaises(pm.Refused) as caught:
            self.move(outside, "before", inside)
        self.assertIn("ordem dos marcos", caught.exception.message)
        self.assertNotIn("WSJF", caught.exception.message)

    def test_rank_with_a_stale_version_is_409_and_writes_nothing(self):
        before = self.order()
        with self.assertRaises(pm.Refused) as caught:
            self.panel.rank(self.ctx, {"spec": before[-1], "before": before[0], "version": "old"})
        self.assertEqual((caught.exception.status, caught.exception.code), (409, "sp-portal-board-changed"))
        self.assertEqual(self.order(), before)

    def test_rank_validates_its_input(self):
        version = self.board()["version"]
        for body in ({"spec": self.alfa, "version": version},
                     {"spec": self.alfa, "before": self.beta, "after": self.gama, "version": version},
                     {"spec": self.alfa, "before": self.alfa, "version": version}):
            with self.subTest(body=body), self.assertRaises(pm.Refused) as caught:
                self.panel.rank(self.ctx, body)
            self.assertEqual(caught.exception.status, 422)

    def test_capture_creates_a_spec_holding_its_problem(self):
        done = self.panel.capture(self.ctx, {"title": "  Nova   ideia ", "problem": "Falta algo."})
        status = self.cli("status", done["spec"])
        self.assertEqual((status["title"], status["stage"]), ("Nova ideia", "captured"))
        self.assertIn("Falta algo.", self.cli("section", done["spec"], "Problem")["sections"][0]["body"])
        with self.assertRaises(pm.Refused):
            self.panel.capture(self.ctx, {"title": "x", "problem": " "})

    def test_capture_refuses_the_notice_of_a_shortened_read_and_creates_nothing(self):
        before = len(self.backend.list_specs("plans"))
        with self.assertRaises(pm.Refused) as caught:
            self.panel.capture(self.ctx, {"title": "T", "problem": "P.\n(omitted: 300 chars, see `rest`)"})
        self.assertEqual((422, "sp-write-omitted-notice"), (caught.exception.status, caught.exception.code))
        self.assertEqual(before, len(self.backend.list_specs("plans")))

    def declare_subjects(self):
        os.makedirs(os.path.join(self.root, ".agents"), exist_ok=True)
        with open(os.path.join(self.root, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"specs": {"subjects": {"web": {"name": "Web", "description": "Site.", "tags": ["front:web"]}}}},
                      handle)

    def test_capture_asks_for_a_declared_subject(self):
        self.assertEqual(self.board()["subjects"], [])
        self.declare_subjects()
        self.assertEqual(self.board()["subjects"], [{"id": "web", "name": "Web"}])
        done = self.panel.capture(self.ctx, {"title": "Com assunto", "problem": "Falta.", "subject": "web"})
        self.assertIn("front:web", self.cli("status", done["spec"])["tags"])

    def test_capture_refuses_an_undeclared_subject_with_422_and_creates_nothing(self):
        for declare in (False, True):
            if declare:
                self.declare_subjects()
            before = len(self.backend.list_specs("plans"))
            with self.subTest(declared=declare), self.assertRaises(pm.Refused) as caught:
                self.panel.capture(self.ctx, {"title": "T", "problem": "P.", "subject": "outro"})
            self.assertEqual(caught.exception.status, 422)
            self.assertEqual(len(self.backend.list_specs("plans")), before)

    def test_a_capture_with_no_subject_and_no_default_is_refused_in_the_screens_words(self):
        self.declare_subjects()
        before = len(self.backend.list_specs("plans"))
        with self.assertRaises(pm.Refused) as caught:
            self.panel.capture(self.ctx, {"title": "T", "problem": "P."})
        self.assertEqual((422, "sp-no-subject"), (caught.exception.status, caught.exception.code))
        self.assertNotIn("--subject", caught.exception.message)
        self.assertEqual(before, len(self.backend.list_specs("plans")))

    def test_a_leak_refusal_names_the_field_and_the_kind_without_the_content(self):
        token = "ghp" + "_" + "A1b2" * 9
        good = {"parent": self.epic, "kind": "feature", "title": "T", "story": "S", "problem": "P."}
        for write, field, word in ((self.panel.capture, "title", "Título"), (self.panel.capture, "problem", "Problema"),
                                   (self.panel.child_new, "story", "Primeira story")):
            with self.subTest(field=field), self.assertRaises(pm.Refused) as caught:
                write(self.ctx, {**good, field: f"o token {token}"})
            self.assertEqual((422, "sp-leak"), (caught.exception.status, caught.exception.code))
            self.assertIn(f"o campo {word} traz conteúdo do tipo `", caught.exception.message)
            self.assertNotIn(token, caught.exception.message)

    def test_a_decision_goes_to_the_spec_and_a_store_without_notes_refuses_the_rest(self):
        self.panel.note(self.ctx, {"spec": self.alfa, "text": "decision: --json\n não é opção"})
        data = self.panel.spec(self.ctx, {"id": self.alfa})
        self.assertEqual((["--json não é opção"], []), (data["decisions"], data["discoveries"]))
        self.assertNotIn("findings", data)
        with self.assertRaises(pm.Refused) as caught:
            self.panel.note(self.ctx, {"spec": self.alfa, "text": "um risco"})
        self.assertEqual("sp-note-unsupported", caught.exception.code)

    def test_approve_refuses_a_spec_that_is_not_ready_and_stamps_a_ready_one(self):
        with self.assertRaises(pm.Refused) as caught:
            self.panel.approve(self.ctx, self.approval(self.alfa))
        self.assertEqual((caught.exception.status, caught.exception.code), (422, "sp-portal-not-ready"))
        self.assertIsNone(self.cli("status", self.alfa)["records"]["approved"])
        self.panel.approve(self.ctx, self.approval(self.beta))
        self.assertEqual(self.cli("status", self.beta)["records"]["approved"]["by"], "human")
        with mock.patch.object(tarefas, "today", return_value="2999-01-01"), self.assertRaises(pm.Refused) as caught:
            self.panel.approve(self.ctx, self.approval(self.beta))
        day = self.cli("status", self.beta)["records"]["approved"]["date"]
        self.assertEqual((409, f"a #{self.beta} já está aprovada por uma pessoa em {day}; nada foi gravado"),
                         (caught.exception.status, caught.exception.message))

    def test_read_only_refuses_every_write(self):
        ctx = pm.PortalContext(self.root, "p", read_only=True)
        for name, action in self.panel.writes().items():
            with self.subTest(write=name), self.assertRaises(pm.Refused) as caught:
                action.run(ctx, {"spec": self.alfa, "title": "t", "problem": "p", "text": "t"})
            self.assertEqual((caught.exception.status, caught.exception.code), (403, "sp-read-only"))

    def test_a_crafted_spec_id_is_refused_before_it_reaches_the_store(self):
        for bad in ("--root=/", "-1", "1;2", "../1", "", True, None):
            with self.subTest(id=bad), self.assertRaises(pm.Refused) as caught:
                self.panel.note(self.ctx, {"spec": bad, "text": "x"})
            self.assertEqual(caught.exception.status, 422)

    def test_plain_and_cross_repository_spec_ids_pass_the_check(self):
        self.assertEqual(tarefas.spec_ref("#12"), "12")
        self.assertEqual(tarefas.spec_ref(12), "12")
        self.assertEqual(tarefas.spec_ref("holetz/forge#9"), "holetz/forge#9")


class Routes(StoreCase):
    """The panel behind the server: its reads and writes, each write after its role action."""

    def setUp(self):
        super().setUp()
        self.guarded = []
        lender = self

        class Lender:
            @staticmethod
            def writes_blocked():
                return ""

            @staticmethod
            def guard(action, root):
                lender.guarded.append(action)
                return None, lender.refusal

        self.refusal = None
        self.portal = srv.Portal(self.root, TOKEN, lender=Lender(), port=PORT, panels=[self.panel])

    def call(self, method, target, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        status, _, payload = self.portal.handle(method, target, JSON if body is not None else AUTH, raw)
        return status, json.loads(payload)

    def test_the_reads_answer_through_the_server_with_the_panels_payload(self):
        status, data = self.call("GET", "/api/panels/tarefas/board?q=beta")
        self.assertEqual(status, 200)
        self.assertEqual(data, json.loads(json.dumps(self.board(q="beta"))))
        status, data = self.call("GET", "/api/panels/tarefas/spec?id=999999")
        self.assertEqual(status, 404)
        shell = self.call("GET", "/api/shell")[1]
        self.assertEqual(shell["panels"][0]["summary"]["waiting"], 2)
        self.assertIn(f"approval-{self.beta}", [i["id"] for i in shell["inbox"]])

    def test_a_form_sent_again_answers_the_spec_it_already_created(self):
        def send(**body):
            return self.call("POST", "/api/panels/tarefas/capture", {"title": "Ideia", "problem": "p", **body})

        def count():
            return len(self.backend.list_specs("plans"))

        before, done = count(), []
        threads = [threading.Thread(target=lambda: done.append(send(form_key="um"))) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        first = done[0][1]["spec"]
        self.assertEqual([(200, first), (200, first)], [(status, data["spec"]) for status, data in done])
        self.assertEqual(first, send(form_key="um")[1]["spec"])
        status, data = send(form_key="um", problem="outro texto")
        self.assertEqual((409, "sp-portal-key-reused", [first]), (status, data["code"], data["created"]))
        self.assertEqual(before + 1, count())
        self.assertNotEqual(first, send(form_key="dois")[1]["spec"])        # the same text, a second form
        self.assertEqual(before + 2, count())

    def test_a_refusal_that_wrote_nothing_is_not_kept_with_the_key(self):
        body = {"title": "Ideia", "problem": "## Outra", "form_key": "um"}
        self.assertEqual(422, self.call("POST", "/api/panels/tarefas/capture", body)[0])
        self.assertEqual(200, self.call("POST", "/api/panels/tarefas/capture", {**body, "problem": "p"})[0])

    def test_each_write_passes_its_role_action_and_a_refusal_writes_nothing(self):
        self.call("POST", "/api/panels/tarefas/note", {"spec": self.alfa, "text": "decision: uma nota"})
        self.call("POST", "/api/panels/tarefas/approve", {"spec": self.beta})
        self.assertEqual(self.guarded, ["capture", "approve"])
        self.refusal = {"code": "sp-role-forbidden", "message": "não é seu papel", "exit": 2}
        status, data = self.call("POST", "/api/panels/tarefas/rank",
                                 {"spec": self.alfa, "before": self.beta, "version": self.board()["version"]})
        self.assertEqual((status, data["code"]), (403, "sp-role-forbidden"))
        self.assertEqual(self.guarded[-1], "prioritize")
        self.assertIsNone(self.cli("status", self.alfa)["records"]["priority"])


if __name__ == "__main__":
    unittest.main()
