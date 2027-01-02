"""A note or a reply sent again after a lost answer is written once (spec 3154). The shipped screens run in node with the
POST cut; what they sent is then posted to a real portal over a git store, where a second write would show."""
import json
import os
import pathlib
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_open_screen as open_screen
import test_portal_revisao as revisao_tests
from quenching.portal import server as srv
from quenching.portal.panels import revisao, tarefas
from quenching.specs import store_loan
from quenching.specs.backends.git import GitBackend

UNSURE = "Não se sabe se foi gravado"

#: Each `send(route)` presses the form that is open; `posted` holds what every POST carried.
POSTS = """
const posted = [];
const answer = globalThis.fetch;
globalThis.fetch = async (path, init) => { if (init.method === "POST") posted.push([path, JSON.parse(init.body)]); return answer(path, init); };
const sendForm = async () => { const box = field(); await submit(root.all((n) => n.localName === "form" && n.all((x) => x === box).length)[0]); };
"""

NOTE = """
routes[P] = [spec({ waiting: null })];
await draw(SpecView, { id: "1" }, 0);
await goto("notes");
const field = () => one("note-text");
const W = "/api/panels/tarefas/note";
const reopen = () => {};      // the form of the screen stays
"""

ANSWER = """
routes[P] = [spec({ waiting: { kind: "question", reason: "pergunta", note: "n1", spec: "1", subject: "question" } })];
await draw(SpecView, { id: "1" }, 0);
await hit("ask-change");
const field = () => one("ask-note") && by("note-text", one("ask-note"))[0];
const reopen = () => hit("ask-change");
const W = "/api/panels/revisao/message";
"""

REPLY = """
routes[P] = [notes(note(1))];
await draw(NotesCard, { kind: "spec", id: "1" }, 0);
await hit("note-reply");
const field = () => reply();
const reopen = () => hit("note-reply");
const W = "/api/panels/revisao/message";
"""


class Screens(open_screen.Open):
    def sent(self, fixture: str, body: str) -> list:
        """Run `body` over the screen of `fixture` and give back the `[route, body]` of every POST."""
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "posted.json")
            self.typing(fixture + POSTS + body + f"""
(await import("node:fs")).writeFileSync({json.dumps(out)}, JSON.stringify(posted));""")
            return json.loads(pathlib.Path(out).read_text(encoding="utf-8"))

    def typing(self, body: str) -> None:
        self.shell(open_screen.TYPING + body)


#: What draws the screen and opens the form again, as a page that was loaded anew.
RELOAD = {"note": 'await draw(SpecView, { id: "1" }, 0); await goto("notes");', "answer": 'await draw(SpecView, { id: "1" }, 0); await reopen();',
          "reply": 'await draw(NotesCard, { kind: "spec", id: "1" }, 0); await reopen();'}

FORMS = {"note": open_screen.Typing.SPEC + NOTE, "answer": open_screen.Typing.SPEC + ANSWER,
         "reply": open_screen.Typing.NOTES + REPLY}


class SentAgain(Screens):
    def test_the_same_text_keeps_its_key_and_the_form_says_what_is_not_known(self):
        for name, fixture in FORMS.items():
            with self.subTest(form=name):
                first, again, other, after = [body for _, body in self.sent(fixture, f"""
routes[W] = ["cut", "cut", {{ ok: true }}];
await type(field(), "um texto");
await sendForm();
assert.match(said(), /{UNSURE}\\. Com o portal ainda no ar, enviar de novo o mesmo texto nesta aba não grava outra vez\\./);
assert.equal(field().value, "um texto");
await sendForm();
await type(field(), "outro texto");
await sendForm();
if (!field()) await reopen();
await type(field(), "outro texto");
await sendForm();""")]
                self.assertTrue(first["form_key"])
                self.assertEqual(first, again)
                self.assertNotEqual(first["form_key"], other["form_key"])
                self.assertNotEqual(other["form_key"], after["form_key"], "after a success the same text is new")

    def test_the_key_outlives_the_closed_form_and_the_reloaded_page(self):
        for name, fixture in FORMS.items():
            for storage in ("kept", "refused"):
                with self.subTest(form=name, storage=storage):
                    first, again, after = [body for _, body in self.sent(fixture, f"""
const held = new Map();
Object.defineProperty(globalThis, "sessionStorage", {{ configurable: true, value: {{
  getItem: (k) => {{ if ({json.dumps(storage == "refused")}) throw new Error("no"); return held.get(k) ?? null; }},
  setItem: (k, v) => {{ if ({json.dumps(storage == "refused")}) throw new Error("no"); held.set(k, v); }},
  removeItem: (k) => {{ held.delete(k); }} }} }});
const redraw = async () => {{ render(null, root); await rest(); {RELOAD[name]} }};
routes[W] = ["cut", {{ ok: true }}];
await type(field(), "um texto");
await sendForm();
assert.doesNotMatch(JSON.stringify([...held]), /um texto/);
await redraw();
await type(field(), "um texto");
await sendForm();
assert.equal(held.size, 0, "an answer drops the key");
await redraw();
await type(field(), "um texto");
await sendForm();""")]
                    self.assertEqual(first["form_key"], again["form_key"])
                    self.assertNotEqual(again["form_key"], after["form_key"])

    def test_a_refusal_is_said_in_its_own_words(self):
        for name, fixture in FORMS.items():
            with self.subTest(form=name):
                self.sent(fixture, f"""
routes[W] = [[500, {{ message: "o store quebrou" }}]];
await type(field(), "um texto");
await sendForm();
assert.match(said(), /o store quebrou/);
assert.doesNotMatch(said(), /{UNSURE}/);""")


    def test_a_session_that_ended_keeps_the_key(self):
        for name, fixture in FORMS.items():
            for status in (401, 403):
                with self.subTest(form=name, status=status):
                    lost, refused, again = [body for _, body in self.sent(fixture, f"""
routes[W] = ["cut", [{status}, {{ message: "a sessão terminou" }}], {{ ok: true }}];
await type(field(), "um texto");
await sendForm();
await sendForm();
await sendForm();""")]
                    self.assertEqual(lost["form_key"], again["form_key"])

    def test_a_write_done_in_part_is_said_with_what_was_written(self):
        self.shell("""
const partly = "O remoto não respondeu — já gravado: o time de #1.";
routes["/w"] = [[409, { code: "sp-git-fetch-failed", message: partly, partial: true }]];
await assert.rejects(api("/w", { method: "POST", body: {} }), (e) => e.message === partly);
routes["/w"] = [[409, { code: "sp-git-fetch-failed", message: "do servidor" }]];
await assert.rejects(api("/w", { method: "POST", body: {} }), (e) => e.message === "O remoto não respondeu.");
""")


class SlowMachine(Screens):
    def typing(self, body: str) -> None:
        # The digest a send awaits before its POST, slower than any fixed rest.
        self.shell("""
const quick = crypto.subtle.digest.bind(crypto.subtle);
crypto.subtle.digest = async (...args) => { await rest(300); return quick(...args); };
""" + open_screen.TYPING + body)

    def test_a_send_is_waited_for_however_long_it_takes(self):
        posts = self.sent(FORMS["note"], """
routes[W] = [{ ok: true }];
await type(field(), "um texto");
await sendForm();""")
        self.assertEqual(1, len(posts))


class WrittenOnce(revisao_tests.Portal, Screens):
    def setUp(self):
        super().setUp()
        self.portal = srv.Portal(self.a, revisao_tests.TOKEN, lender=store_loan, port=revisao_tests.PORT,
                                 panels=[revisao.Revisao(loan=store_loan), tarefas.Tarefas(loan=store_loan)])

    def lost_and_sent_again(self, fixture: str, text: str) -> None:
        """The first write reaches the server and its answer is cut; the person presses send once more."""
        posts = self.sent(fixture, f"""
routes[W] = ["cut", {{ ok: true }}];
await type(field(), {json.dumps(text)});
await sendForm();
await sendForm();""")
        self.assertEqual(2, len(posts))
        for route, body in posts:
            status, data = self.call("POST", route, body)
            self.assertEqual(200, status, data)

    def written(self, text: str) -> list:
        return [n for n in self.get("notes")["notes"] if n["text"] == text]

    def test_a_note_sent_twice_is_one_note(self):
        self.lost_and_sent_again(FORMS["note"], "o prazo é curto")
        self.assertEqual(1, len(self.written("o prazo é curto")))

    def test_a_decision_line_sent_twice_is_one_line(self):
        self.lost_and_sent_again(FORMS["note"], "decision: fica sexta")
        backend = GitBackend(self.a)
        info, _ = backend.read_spec("1")
        self.assertEqual(1, info["sections"]["Design"]["body"].count("decision: fica sexta"))

    def test_an_answer_and_a_reply_sent_twice_are_one_note_each(self):
        question = self.note(self.a, "1", "which date?", "question", actor="bruno")
        for name, text in (("answer", "sexta"), ("reply", "segunda")):
            fixture = FORMS[name].replace('note: "n1"', f'note: "{question["id"]}"').replace(
                "notes(note(1))", f'notes(note(1, {{ id: "{question["id"]}" }}))')
            self.lost_and_sent_again(fixture, text)
            self.assertEqual([question["id"]], [n["reply_to"] for n in self.written(text)], name)


if __name__ == "__main__":
    unittest.main()
