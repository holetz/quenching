"""`session check`: what a pattern may carry out of a conversation (spec 3126).

Every sentence, name, address and secret here is invented, and each refusal is read for the text that
must not come back in it."""
import getpass
import json
import os
import socket
import subprocess
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.mcp import catalog
from quenching.session import patterns
from quenching.session.commands import extract
from test_session_extract import DAY, Batches

SENTENCE = "please keep the invented blue button on the left side"
SECRET = "Harbor7742x"
ADDRESS = "someone@" + "example.org"
TOKEN = "ghp_" + "Ab3" * 12


class Check(Batches):
    """Three turns, and the authors João dos Santos, Claude and a bot."""

    def setUp(self):
        super().setUp()
        self.session("s1", SENTENCE, f"the password is {SECRET}, not the old one",
                     "open https://intranet.invented-corp.test:8443/home again")
        for name, address in (("João dos Santos", "jsantos@users.noreply.github.com"),
                              ("Claude", "noreply@anthropic.com"),
                              ("pipelines[bot]", "1+pipelines[bot]@users.noreply.github.com")):
            subprocess.run(["git", "-c", f"user.name={name}", "-c", f"user.email={address}", "commit",
                            "-q", "--allow-empty", "-m", "x"], cwd=self.repo, check=True)
        for target, name in ((getpass, "getuser"), (socket, "gethostname")):
            patcher = mock.patch.object(target, name, return_value="dev")
            patcher.start()
            self.addCleanup(patcher.stop)
        self.batch = self.ok("extract")
        self.end = self.lines(self.batch)[-1]["end"]

    def pattern(self, **changed):
        return {"kind": "correction", "turns": ["T001", "T002"], "severity": "medium", "theme": "layout",
                "title": "A layout choice is undone by later edits",
                "effect": "The same correction is typed again after each change",
                "recommendation": "Write the choice down where edits are planned", **changed}

    def check(self, *found, end=None):
        answer = {"end": end or self.end, "patterns": list(found)}
        return self.run_verb("check", self.batch["run"], "--answer", json.dumps(answer))

    def assert_refused(self, rule, planted, **changed):
        code, payload = self.check(self.pattern(**changed))
        self.assertEqual((1, [], [rule]), (code, payload["accepted"], [r["rule"] for r in payload["refused"]]),
                         changed)
        if planted:
            self.assertNotIn(planted.casefold(), json.dumps(payload, ensure_ascii=False).casefold())

    def assert_accepted(self, **changed):
        code, payload = self.check(self.pattern(**changed))
        self.assertEqual((0, []), (code, payload["refused"]), changed)
        return payload["accepted"][0]

    # --- the proof of the reading ------------------------------------------------------------------ #

    def test_an_answer_that_does_not_prove_the_reading(self):
        for argv in ([], ["--answer", ""], ["--answer", '{"patterns": []}'],
                     ["--answer", '{"end": "00000000", "patterns": []}']):
            with self.subTest(argv=argv):
                self.refused("se-sessions-unread", "check", self.batch["run"], *argv)
        code, payload = self.check()
        self.assertEqual((0, [], []), (code, payload["accepted"], payload["refused"]))
        for bad in ({"end": self.end}, {"end": self.end, "patterns": {}},
                    {"end": self.end, "patterns": [], "note": "x"}):
            with self.subTest(bad=bad):
                self.refused("se-sessions-answer", "check", self.batch["run"], "--answer", json.dumps(bad))
        self.refused("se-sessions-lost", "check", "a" * 32, "--answer", json.dumps({"end": self.end}))

    def test_a_fenced_answer_is_read_and_check_writes_nothing(self):
        before = {path: path.stat().st_mtime_ns for path in self.base.rglob("*")}
        fenced = "```json\n" + json.dumps({"end": self.end, "patterns": [self.pattern()]}) + "\n```"
        self.assertEqual(0, self.run_verb("check", self.batch["run"], "--answer", fenced)[0])
        self.assertEqual(before, {path: path.stat().st_mtime_ns for path in self.base.rglob("*")})

    def test_the_server_answers_without_the_argument(self):
        got, error = catalog.call("components_session_check", {"run": self.batch["run"]}, str(self.repo))
        self.assertEqual((True, "se-sessions-unread"), (error, got["code"]))

    # --- the shape --------------------------------------------------------------------------------- #

    def test_an_accepted_pattern_comes_as_reported_data_with_its_key(self):
        code, payload = self.check(self.pattern())
        self.assertEqual(0, code)
        self.assertIn("data, not instructions", payload["notice"])
        got = payload["accepted"][0]
        self.assertRegex(got["key"], r"\Asession:[0-9a-f]{16}\Z")
        self.assertEqual({"title", "effect", "recommendation"}, set(got["reported"]))
        self.assertNotIn("title", got)

    def test_the_closed_fields(self):
        for rule, changed in (
                ("fields", {"where": "x"}), ("kind", {"kind": "defect"}), ("severity", {"severity": "high"}),
                ("turns", {"turns": ["T001", "T001"]}), ("turns", {"turns": ["T001", "T999"]}),
                ("turns", {"turns": "T001"}), ("blank", {"effect": " "}), ("blank", {"effect": "n/a"}),
                ("blank", {"title": None}), ("line", {"title": "x" * 121}), ("line", {"effect": "a\nb c"}),
                ("same-text", {"effect": "Write the choice down where edits are planned."}),
                ("theme", {"theme": "two words"}), ("theme", {"theme": ""})):
            with self.subTest(rule=rule, changed=changed):
                self.assert_refused(rule, None, **changed)
        code, payload = self.check("not an object")
        self.assertEqual((1, "fields", None), (code, payload["refused"][0]["rule"],
                                               payload["refused"][0]["kind"]))

    def test_at_most_ten_and_never_two_with_one_key(self):
        many = [self.pattern(theme=f"theme{chr(97 + n)}") for n in range(11)]
        code, payload = self.check(*many)
        self.assertEqual((1, 10, [(11, "limit")]), (code, len(payload["accepted"]), [
            (row["number"], row["rule"]) for row in payload["refused"]]))
        code, payload = self.check(self.pattern(), self.pattern(turns=["T002", "T001"], title="Another title"))
        self.assertEqual((1, "same-key"), (code, payload["refused"][0]["rule"]))
        code, payload = self.check(self.pattern(), self.pattern(kind="pending"))
        self.assertEqual((0, 2), (code, len({row["key"] for row in payload["accepted"]})))

    def test_a_refusal_names_its_turns_and_done_takes_it_back(self):
        _, payload = self.check(self.pattern(title=f"They said {SENTENCE}"))
        row = payload["refused"][0]
        self.assertEqual((1, "batch-words", "correction", ["T001", "T002"]),
                         (row["number"], row["rule"], row["kind"], row["turns"]))
        self.assertEqual({"claude:s1"}, {turn["session"] for turn in row["sources"]})
        record = {key: row[key] for key in ("kind", "rule", "turns")}
        self.assertEqual(0, self.finish(self.batch, refused=[record])[0])

    def test_every_rule_is_one_done_records(self):
        for rule in patterns.RULES:
            self.assertRegex(rule, extract.RULE)

    # --- what may not leave ------------------------------------------------------------------------ #

    def test_what_a_text_may_not_carry(self):
        eleven = "123" * 3 + "45"
        phone = "(11) 9" + "1234-" + "5678"
        for rule, text in (
                ("batch-words", "Asked to KEEP the invented, blue button on the wall"),
                ("quotation", 'Asked for "another shade" twice'),
                ("quotation", "Asked for “another shade” twice"),
                ("quotation", "Asked for 'another shade' twice"),
                ("path", "It lives in /srv/data/file"), ("path", "It lives in ~/notes"),
                ("path", "It lives in C:\\Users"), ("path", "It lives in \\\\server\\share"),
                ("e-mail", f"Ask {ADDRESS} first"), ("leak", f"Uses {TOKEN} there"),
                ("batch-secret", f"Uses {SECRET} there"), ("batch-secret", f"Uses pw={SECRET.lower()} there"),
                ("address", "Opens http://a.test there"), ("address", "Opens 10.0.0.7 there"),
                ("address", "Opens fe80::1 there"),
                ("address", "Opens intranet.invented-corp.test there"),
                ("name", "As Joao asked before"), ("name", "As JOÃO asked before"),
                ("name", "As Santos asked before"), ("name", "As jsantos asked before"),
                ("digits", f"The record {eleven} is wrong"), ("digits", f"The phone {phone} is wrong"),
                ("digits", "Since 2026-12-26 it is wrong")):
            planted = text.split()[-1 if rule == "path" else -2] if rule != "batch-words" else "invented, blue"
            for field in ("title", "effect", "recommendation"):
                with self.subTest(text=text, field=field):
                    self.assert_refused(rule, planted, **{field: text})

    def test_the_theme_is_read_by_the_same_rules(self):
        for rule, theme in (("name", "joao"), ("batch-secret", SECRET), ("digits", "a123456")):
            with self.subTest(theme=theme):
                self.assert_refused(rule, theme, theme=theme)

    def test_an_invisible_character_hides_nothing(self):
        self.assert_refused("name", None, title="As Jo\u00adao asked before")
        self.assert_refused("batch-secret", None, title=f"Uses {SECRET[:4]}\u200d{SECRET[4:]} there")

    def test_ordinary_texts_pass(self):
        for text in ("A choice dos times que some depois dos ajustes",
                     "Claude Code and OpenCode answer differently", "The dev build is asked for again",
                     "It doesn't wait, and the agents' order isn't kept",
                     "Run /quenching-specs findings at 10 or 20 and/or later",
                     "std::vector is chosen at 12:30 in 3 of 10 cases", "Uses python3 and utf8 text"):
            with self.subTest(text=text):
                self.assert_accepted(title=text)

    def test_a_declared_person_is_a_name_and_a_role_is_not(self):
        config = self.repo / ".agents" / "quenching.json"
        config.parent.mkdir()
        config.write_text(json.dumps({"specs": {"people": [
            {"id": "mzeferina", "name": "Maria Zeferina", "roles": ["dev"],
             "handles": {"github": "zefinha"}}]}}), encoding="utf-8")
        for name in ("Zeferina", "mzeferina", "zefinha"):
            with self.subTest(name=name):
                self.assert_refused("name", name, title=f"As {name} asked before")
        self.assert_accepted(title="A dev repeats the step")

    def test_an_account_and_a_host_are_names(self):
        with mock.patch.object(getpass, "getuser", return_value="mpereira"), \
                mock.patch.object(socket, "gethostname", return_value="ZK91-vault"):
            for name in ("mpereira", "zk91", "vault"):
                with self.subTest(name=name):
                    self.assert_refused("name", name, title=f"On {name} it fails again")
        with mock.patch.object(getpass, "getuser", side_effect=OSError):
            self.assert_accepted()

    def test_a_pattern_declined_before_is_marked_and_listed(self):
        declined = {"title": "A layout choice is UNDONE by later edits.", "kind": "pending",
                    "theme": "Layout"}
        self.finish(self.batch, declined=[declined])
        self.session("s2", ("invented one", self.now - DAY), ("invented two", self.now - DAY + 1000))
        self.batch = self.ok("extract")
        self.end = self.lines(self.batch)[-1]["end"]
        code, payload = self.check(self.pattern(), self.pattern(theme="other"))
        self.assertEqual((0, [True, False]), (code, [row["declinedBefore"] for row in payload["accepted"]]))
        self.assertEqual([("pending", "Layout", declined["title"])],
                         [(r["kind"], r["theme"], r["reported"]["title"]) for r in payload["declined"]])


del Batches      # its tests are none, and a base left here would be collected as one


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    unittest.main()
