"""The portal stamps a person's approval only over what its screen showed (spec 2941, first promised by 2578, whose
test left with the old portal in spec 2695): every approve button sends the version it read, and the comparison is
made inside the write."""
import json
import os
import pathlib
import re
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_portal_tarefas as fixtures
from test_specs_git_backend import GitStoreFixture
from quenching.common.dates import today
from quenching.portal import panel as pm
from quenching.portal.panels import tarefas
from quenching.specs import backends as backends_mod
from quenching.specs import roles, store_loan
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.parse.sections import approval_version, filled_bodies
from quenching.specs.schema import canonical_headings

APPROVED = [h for h in canonical_headings() if h != "Discoveries"]
SCREENS = pathlib.Path(__file__).resolve().parents[1] / "assets" / "portal" / "shell" / "screens"


def edited(text: str, heading: str) -> str:
    """`text` with one more line under `## heading`."""
    return text.replace(f"## {heading}\n\n", f"## {heading}\n\nUma linha nova.\n\n", 1)


class Approval(fixtures.StoreCase):
    def shown(self, spec_id=None):
        return self.panel.spec(self.ctx, {"id": spec_id or self.beta})["version"]

    def approve(self, version, spec_id=None):
        return self.panel.approve(self.ctx, {"spec": spec_id or self.beta, "version": version})

    def refusal(self, version):
        with self.assertRaises(pm.Refused) as caught:
            self.approve(version)
        return caught.exception

    def text(self):
        return self.backend.read_spec(self.beta)[0]["text"]

    def rewrite(self, change):
        info, _ = self.backend.read_spec(self.beta)
        self.backend.write_spec(info, change(info["text"]))

    def record(self):
        return self.cli("status", self.beta)["records"]["approved"]

    def test_approving_right_after_reading_stamps_a_person(self):
        self.approve(self.shown())
        self.assertEqual("human", self.record()["by"])

    def test_a_change_in_any_approved_section_or_in_the_title_is_409_and_writes_nothing(self):
        original = self.text()
        changes = [(h, lambda t, h=h: edited(t, h)) for h in APPROVED]
        changes.append(("title", lambda t: t.replace("title: Beta", "title: Beta, revista")))
        for name, change in changes:
            with self.subTest(name):
                read = self.shown()
                self.rewrite(change)
                held = self.text()
                got = self.refusal(read)
                self.assertEqual((409, "sp-approve-changed", [name]), (got.status, got.code, got.extra["changed"]))
                self.assertIn(tarefas.CHANGED[name], got.message)
                self.assertEqual(held, self.text())
                self.rewrite(lambda _: original)

    def test_a_note_a_record_or_an_event_alone_refuses_nothing(self):
        read = self.shown()
        self.panel.note(self.ctx, {"spec": self.beta, "text": "uma descoberta de outra pessoa"})
        self.cli("record", self.beta, "priority", "--set=level=2")
        self.approve(read)
        self.assertEqual("human", self.record()["by"])

    def test_after_the_refusal_the_screen_reads_the_new_text_and_approves_it(self):
        read = self.shown()
        self.rewrite(lambda t: edited(t, "Proposal"))
        self.refusal(read)
        again = self.panel.spec(self.ctx, {"id": self.beta})
        self.assertIn("Uma linha nova.", next(s["body"] for s in again["sections"] if s["heading"] == "Proposal"))
        self.approve(again["version"])
        self.assertEqual("human", self.record()["by"])

    def test_the_version_is_of_the_text_the_answer_carries_not_of_a_later_read(self):
        """A read may be older than the store (spec 2919): its version must be of what it shows."""
        real = self.panel._open

        def late(ctx):     # somebody writes after the sections were read, before the answer is built
            self.rewrite(lambda t: edited(t, "Proposal"))
            self.panel._open = real
            return real(ctx)

        self.panel._open = late
        got = self.refusal(self.shown())
        self.assertEqual(["Proposal"], got.extra["changed"])

    def test_approving_again_with_the_same_version_keeps_the_one_stamp(self):
        read = self.shown()
        self.approve(read)
        stamped = self.record()
        self.approve(read)
        self.assertEqual(stamped, self.record())

    def test_no_version_a_wrong_type_or_another_specs_version_stamps_nothing(self):
        read, held = self.shown(), self.text()
        with self.assertRaises(pm.Refused) as caught:
            self.panel.approve(self.ctx, {"spec": self.beta})
        self.assertEqual((409, "sp-approve-version-missing"), (caught.exception.status, caught.exception.code))
        for wrong in ("abc", 3, [], {}, {**read, "sections": []}, {**read, "title": None},
                      {**read, "sections": {"Problem": 1}}):
            with self.subTest(wrong=wrong):
                self.assertEqual((422, "sp-portal-bad-input"),
                                 (self.refusal(wrong).status, self.refusal(wrong).code))
        other = self.refusal(self.shown(self.alfa))
        self.assertEqual((409, "sp-approve-changed"), (other.status, other.code))
        self.assertIn("spec", other.extra["changed"])
        self.assertEqual(held, self.text())

    def test_the_queue_of_the_home_screen_and_of_esperando_carry_a_version_the_approve_takes(self):
        def queued():
            item = next(i for i in self.panel.decide(self.ctx, {})["items"] if i.get("spec") == self.beta)
            inbox = next(i for i in self.panel.inbox(self.ctx) if i.id == f"approval-{self.beta}")
            self.assertEqual({"spec": self.beta, "version": item["version"]}, inbox.action["body"])
            return item["version"]

        read = queued()
        self.assertEqual(self.shown(), read)
        self.rewrite(lambda t: edited(t, "Impact"))
        self.assertEqual(["Impact"], self.refusal(read).extra["changed"])
        self.approve(queued())
        self.assertEqual("human", self.record()["by"])

    def test_the_command_line_stamps_as_before(self):
        self.rewrite(lambda t: edited(t, "Proposal"))
        self.assertTrue(self.cli("record", self.beta, "approved", "--set=by=human-in-context")["ok"])

    def test_every_screen_that_approves_sends_a_version(self):
        detail = (SCREENS / "tarefas" / "detail.js").read_text(encoding="utf-8")
        calls = re.findall(r'write\("approve", (\{[^}]*\})', detail)
        self.assertEqual(2, len(calls))
        self.assertEqual([], [c for c in calls if "version:" not in c])


#: Bodies as a document can store them, each under one heading of an otherwise ready spec.
SHAPES = {
    "indented first line": "    cq specs status\n\nRun the command above.\n",
    "tab indented first line": "\tcq specs status\n",
    "blank lines around": "\n\n\nText.\n\n\n",
    "trailing spaces": "Text.   \n\nMore.  \n",
    "crlf": "Text.\r\n\r\nMore.\r\n",
    "code fence first": "```sh\ncq specs status\n```\n",
    "indented list": "  - one\n  - two\n",
    "empty": "",
    "heading only": None,
    "non-ascii": "Ação, coração — não “é” só ASCII: 中文.\n",
    "a task or block opening indented": "    - [ ] 1.1 build it\n",
}


def document(title: str, heading: str, body: str | None) -> str:
    """A ready spec whose `## heading` holds `body`; None leaves the heading as the last line."""
    parts = [f"## {h}\n\n{'- [ ] 1.1 build it' if h == 'Tasks' else h + ' text.'}\n\n"
             for h in canonical_headings() if h != heading]
    special = f"## {heading}\n" if body is None else f"## {heading}\n\n{body}\n"
    parts.insert(len(parts) if body is None else canonical_headings().index(heading), special)
    return f"---\ntitle: {title}\ndate: 2026-01-01\n---\n\n" + "".join(parts)


class StoredShapes(fixtures.StoreCase):
    """One version for one stored text, whatever its shape: every document of a generated store."""

    def fresh_store(self):
        """An empty store in the place of the last one, with no answer kept from it: the ids start again."""
        self.backend = MemoryBackend()
        store_loan._ANSWERS.clear()
        backends_mod._BACKEND_CACHE[self.root] = self.backend

    def test_every_document_is_approved_as_read_and_one_changed_character_is_not(self):
        approved = changed = 0
        # One store per heading: the panel reads the whole store for each case (spec 3075).
        for heading in canonical_headings():
            self.fresh_store()
            made = []
            for shape, body in SHAPES.items():
                title = f"Título — «{shape}» em {heading}"
                self.backend.create_spec("plans", document(title, heading, body))
                made.append((str(self.backend.list_specs("plans")[-1]["id"]), shape))
            queue = {i["spec"]: i["version"] for i in self.panel.decide(self.ctx, {})["items"]
                     if i["kind"] == "approval"}
            for spec_id, shape in made:
                with self.subTest(heading=heading, shape=shape):
                    info, _ = self.backend.read_spec(spec_id)
                    got = self.panel.spec(self.ctx, {"id": spec_id})
                    stored = approval_version(spec_id, info["frontmatter"].get("title"),
                                              filled_bodies(info["sections"]), self.ctx.root)
                    self.assertEqual(stored, got["version"])
                    if not got["ready"]:    # an emptied required section: nothing to approve
                        continue
                    if spec_id in queue:
                        self.assertEqual(stored, queue[spec_id])
                    original = info["text"]
                    name = heading if heading in stored["sections"] and heading != "Tasks" else "Problem"
                    head, _, tail = original.partition(f"## {name}\n")
                    at = next(i for i, c in enumerate(tail) if c.isalnum())
                    self.backend.write_spec(info, f"{head}## {name}\n{tail[:at]}X{tail[at + 1:]}")
                    with self.assertRaises(pm.Refused) as caught:
                        self.panel.approve(self.ctx, {"spec": spec_id, "version": got["version"]})
                    self.assertEqual((409, [name]), (caught.exception.status, caught.exception.extra["changed"]))
                    changed += 1
                    self.backend.write_spec(self.backend.read_spec(spec_id)[0], original)
                    self.panel.approve(self.ctx, {"spec": spec_id, "version": got["version"]})
                    approved += 1
        self.assertEqual(approved, changed)
        self.assertGreater(approved, len(canonical_headings()) * 5)


class AnotherClone(GitStoreFixture):
    def setUp(self):
        super().setUp()
        person = mock.patch.dict(os.environ, {roles.AGENT_ENV: "0"})
        person.start()
        self.addCleanup(person.stop)
        self.a, self.b = self.repository("a"), self.repository("b")
        backend = GitBackend(self.a)
        backend.create_spec("plans", fixtures.READY.format(title="Beta"))
        backend.push(collapse=False)
        self.spec = str(backend.list_specs("plans")[0]["id"])
        self.panel, self.ctx = tarefas.Tarefas(loan=store_loan), pm.PortalContext(self.a, "p")

    def repository(self, name):
        path = self.clone(name)
        os.makedirs(os.path.join(path, ".agents"))
        with open(os.path.join(path, ".agents", "quenching.json"), "w", encoding="utf-8") as handle:
            json.dump({"backend": "git"}, handle)
        return path

    def test_an_indented_section_in_crlf_is_approved_as_read(self):
        backend = GitBackend(self.a)
        info, _ = backend.read_spec(self.spec)
        backend.write_spec(info, info["text"].replace("Proposal text.", "    cq specs status\r\n\r\nRun it.\r"))
        read = self.panel.spec(self.ctx, {"id": self.spec})["version"]
        self.panel.approve(self.ctx, {"spec": self.spec, "version": read})

    def test_a_stamp_landing_between_the_check_and_the_write_of_another_is_judged_again(self):
        """Two people at once: the second one writes while the first one's write is under way."""
        read = self.panel.spec(self.ctx, {"id": self.spec})["version"]
        real, landed = GitBackend.write_spec, []

        def late(backend, info, text):
            if not landed:
                landed.append(True)
                other = GitBackend(self.a)      # their own process: its own instance over the same clone
                theirs, _ = other.read_spec(self.spec)
                real(other, theirs, theirs["text"].replace(
                    "date: 2026-01-01", f"date: 2026-01-01\napproved: {{date: {today()}, by: human}}"))
            return real(backend, info, text)

        with mock.patch.object(GitBackend, "write_spec", late):
            self.panel.approve(self.ctx, {"spec": self.spec, "version": read})
        self.assertEqual([True], landed)
        text = GitBackend(self.a).read_spec(self.spec)[0]["text"]
        self.assertEqual(1, text.count("\napproved:"))

    def test_a_change_sent_by_another_clone_is_seen_before_stamping(self):
        read = self.panel.spec(self.ctx, {"id": self.spec})["version"]
        other = GitBackend(self.b)
        info, _ = other.read_spec(self.spec)
        other.write_spec(info, edited(info["text"], "Proposal"))
        other.push(collapse=False)
        with self.assertRaises(pm.Refused) as caught:
            self.panel.approve(self.ctx, {"spec": self.spec, "version": read})
        self.assertEqual((409, ["Proposal"]), (caught.exception.status, caught.exception.extra["changed"]))
        self.assertIsNone(GitBackend(self.a).pending_state())
        again = self.panel.spec(self.ctx, {"id": self.spec})
        self.assertIn("Uma linha nova.", next(s["body"] for s in again["sections"] if s["heading"] == "Proposal"))
        self.panel.approve(self.ctx, {"spec": self.spec, "version": again["version"]})


if __name__ == "__main__":
    unittest.main()
