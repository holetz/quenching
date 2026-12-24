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
from quenching.portal import panel as pm
from quenching.portal.panels import tarefas
from quenching.specs import roles, store_loan
from quenching.specs.backends.git import GitBackend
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

    def test_two_people_with_the_same_text_both_get_an_answer_and_one_stamp(self):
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
