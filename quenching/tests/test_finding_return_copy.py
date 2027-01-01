"""The copy of a returned finding to quenching's store and its mark in the origin (spec 3132).
Offline: quenching is a second bare repository reached by `file://`, and every name is invented."""

import contextlib
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _paths  # noqa: F401
import test_specs_backends as canonical
from test_specs_git_backend import GitStoreFixture, _sh
from quenching.specs import elements
from quenching.specs import finding_return as model
from quenching.specs import findings
from quenching.specs.backends import git as git_mod
from quenching.specs.backends import tree as tree_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import NO_FETCH_ENV, GitBackend

F1, F2 = "20261224-3f9a1c2b", "20261225-0000000b"
OPEN, CLOSED = elements.finding_paths(F1)
AT = "2026-12-25T18:31:07Z"
NOW = datetime(2026, 12, 26, 22, 17, 5, tzinfo=timezone(timedelta(hours=-3)))
DAY, SECONDS = "2026-12-27", 1798329600
PLANTED = ("Projeto Girassol", "/srv/girassol/app.py", "https://girassol.example/x",
           "ana@girassol.example", "she said to skip the review today")
EVERY = " | ".join(PLANTED)
ABOUT = {"flow": "specs/execute", "step": "5i", "code": "sp-git-stale-write",
         "defect": "wrong-refusal", "version": "12.2.0"}
WAITS = {"state": "waiting", "question": {"text": EVERY, "options": [EVERY, "no"],
                                          "recommended": 1}}
WHO = {"by": "ana", "agent": False}


def finding(ident=F1, *, status=None, about=None, stage="session", **more):
    return {"id": ident, "title": EVERY, "effect": EVERY, "recommendation": EVERY, "note": EVERY,
            "severity": "high", "where": [{"path": PLANTED[1], "line": 3}],
            "source": {"stage": stage, "spec": 77, "commit": "9817bd515", "key": None},
            "repro": {"command": EVERY, "output": EVERY}, "about": {**ABOUT, **(about or {})},
            "status": {"at": AT, "by": EVERY, "agent": True, **(status or {"state": "open"})},
            "history": [{"at": AT, "actor": EVERY, "why": EVERY}], **more}


class Returns(GitStoreFixture):
    """`self.a`, a clone of the origin, and `self.home`, the bare repository of quenching."""

    def setUp(self):
        super().setUp()
        self.person = os.path.join(self.tmp, "person")
        os.mkdir(self.person)
        os.mkdir(os.path.join(self.tmp, "temp"))
        self.config = os.path.join(self.person, "gitconfig")
        pathlib.Path(self.config).write_text(
            pathlib.Path(os.environ["GIT_CONFIG_GLOBAL"]).read_text(encoding="utf-8"),
            encoding="utf-8")
        for patch in (mock.patch.object(tempfile, "tempdir", os.path.join(self.tmp, "temp")),
                      mock.patch.object(git_mod, "FETCH_TTL_S", -1),
                      mock.patch.object(git_mod.random, "uniform", return_value=0),
                      mock.patch.dict(os.environ, {
                          "HOME": self.person, "GIT_CONFIG_GLOBAL": self.config,
                          **{f"GIT_{who}_NAME": PLANTED[0] for who in ("AUTHOR", "COMMITTER")},
                          **{f"GIT_{who}_EMAIL": PLANTED[3] for who in ("AUTHOR", "COMMITTER")},
                          "GIT_AUTHOR_DATE": "2026-12-26T21:44:33-0300"})):
            patch.start()
            self.addCleanup(patch.stop)
        os.environ.pop("QUENCHING_USER_CONFIG")
        self.home = os.path.join(self.tmp, "home.git")
        _sh(self.tmp, "init", "--quiet", "--bare", self.home)
        url = mock.patch.object(model, "URL", pathlib.Path(self.home).as_uri())
        url.start()
        self.addCleanup(url.stop)
        self.a = self.clone("a")
        GitBackend(self.a).create_spec("plans", canonical._case_doc("Origin"))
        self.seat = os.path.join(self.tmp, "seat")
        _sh(self.tmp, "clone", "--quiet", self.home, self.seat)
        GitBackend(self.seat).create_spec("plans", canonical._case_doc("Quenching"))

    # -- the stores -- #
    def plant(self, *held, path=None, sync=True):
        """Findings as somebody's hand would leave them: the leak gate does not judge them."""
        with mock.patch.object(tree_mod, "guard_store_write", lambda text, *_: text):
            for one in held:
                GitBackend(path or self.a).update_element(
                    "finding", one["id"], lambda *_, one=one: (one, None), sync=sync)

    def plan(self, path=None, moment=NOW):
        return model.plan_of(GitBackend(path or self.a), path or self.a, moment, lambda _: True)

    def give(self, path=None, plan=None, moment=NOW):
        plan = plan or self.plan(path, moment)
        env, temps = dict(os.environ), self.temps()
        try:
            return model.give(GitBackend(path or self.a), plan["leaves"], moment, **WHO)
        finally:
            self.assertEqual(env, dict(os.environ))
            self.assertEqual(temps, self.temps())

    @staticmethod
    def temps():
        return os.listdir(tempfile.gettempdir())

    def held(self, ident=F1, path=None):
        """`(finding, closed)` in the origin, read by another clone."""
        view = GitBackend(path or self.a).list_findings(ident=ident)
        return (view["open"] + view["closed"])[0], bool(view["closed"])

    def state(self, ident=F1):
        return self.held(ident)[0]["status"]["state"]

    # -- quenching -- #
    def tip(self):
        run = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "quenching"],
                             cwd=self.home, capture_output=True, text=True)
        return run.stdout.strip()

    def home_file(self, path=OPEN):
        run = subprocess.run(["git", "show", f"quenching:{path}"], cwd=self.home,
                             capture_output=True)
        return run.stdout.decode() if run.returncode == 0 else None

    @staticmethod
    def objects(repo):
        """`sha -> kind and raw bytes` of every object of a bare repository."""
        rows = _sh(repo, "cat-file", "--batch-all-objects", "--batch-check").splitlines()
        return {sha: kind.encode() + b" " + subprocess.run(
            ["git", "cat-file", kind, sha], cwd=repo, capture_output=True, check=True).stdout
            for sha, kind, _ in (row.split() for row in rows)}

    def nothing_left(self, said, tip):
        self.assertEqual(tip, self.tip())
        self.assertEqual("open", self.state(), said)


class WhatIsPushed(Returns):
    def test_only_the_seven_values_are_in_what_quenching_gets(self):
        for key, value in (("i18n.commitEncoding", "ISO-8859-1"), ("user.name", PLANTED[0]),
                           ("user.email", PLANTED[3])):
            _sh(self.tmp, "config", "--file", self.config, key, value)
        template = os.path.join(self.person, "template", "hooks")
        os.makedirs(template)
        ran = os.path.join(self.person, "ran")
        hook = pathlib.Path(template, "reference-transaction")
        hook.write_text(f"#!/bin/sh\necho ran >> '{ran}'\n", encoding="utf-8")
        hook.chmod(0o755)
        self.plant(finding())
        before = self.objects(self.home)
        with mock.patch.dict(os.environ, {"GIT_DEFAULT_HASH": "sha256",
                                          "GIT_TEMPLATE_DIR": os.path.dirname(template)}):
            said = self.give()
        self.assertEqual([{"id": F1, "copied": True, "marked": True}], said["results"])
        self.assertFalse(os.path.exists(ran))
        new = {sha: raw for sha, raw in self.objects(self.home).items() if sha not in before}
        pushed, origin = b"\n".join(new.values()), b"\n".join(self.objects(self.remote).values())
        self.assertGreaterEqual(len(new), 3)
        for text in PLANTED:
            with self.subTest(text=text):
                self.assertIn(text.encode(), origin)
                self.assertNotIn(text.encode(), pushed)
        for value in (F1, "high", *ABOUT.values()):
            self.assertIn(value.encode(), pushed)
        tree = _sh(self.home, "rev-parse", "quenching^{tree}").strip()
        who = f"quenching <quenching@localhost> {SECONDS} +0000"
        self.assertEqual(f"commit tree {tree}\nauthor {who}\ncommitter {who}\n\n"
                         f"[skip ci] specs: return {F1}\n".encode(), new[self.tip()])
        self.assertEqual(self.plan_text, self.home_file())

    @property
    def plan_text(self):
        return elements.render(model.build(model.values_of(finding()), NOW, lambda _: True))

    def test_what_is_there_is_what_the_plan_showed_and_every_other_file_stays(self):
        self.plant(finding(), finding(F2))
        before = _sh(self.home, "ls-tree", "-r", "quenching").splitlines()
        plan = self.plan()
        self.give(plan=plan)
        after = _sh(self.home, "ls-tree", "-r", "quenching").splitlines()
        self.assertEqual(set(before), set(after) - {r for r in after if "/_findings/" in r})
        self.assertEqual([one["text"] for one in plan["leaves"]],
                         [self.home_file(elements.element_path("finding", i)) for i in (F1, F2)])
        self.assertEqual(1, len(_sh(self.home, "log", "--format=%H", "quenching").split()))

    def test_no_fetch_changes_nothing(self):
        self.plant(finding())
        plan = self.plan()
        with mock.patch.dict(os.environ, {NO_FETCH_ENV: "1"}):
            said = self.give(plan=plan)
        self.assertTrue(said["results"][0]["marked"], said)

    def test_the_proxy_and_the_certificates_are_kept_and_nothing_else(self):
        for key, value in (("http.proxy", "http://proxy.example:3128"), ("http.sslCAInfo", "~/ca"),
                           ("http.extraHeader", "X-Who: ana"), ("core.hooksPath", "/x"),
                           ("url.http://other.example/.insteadOf", "https://github.com/")):
            _sh(self.tmp, "config", "--file", self.config, key, value)
        with mock.patch.object(model, "URL", "https://github.com/holetz/quenching.git"), \
                model.away(DAY) as (repo, env):
            said = subprocess.run(["git", "config", "--global", "--list"], cwd=repo, env=env,
                                  capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(sorted(["http.proxy=http://proxy.example:3128",
                                 f"http.sslcainfo={self.person}/ca"]), sorted(said))


class TheMark(Returns):
    def test_the_origin_keeps_its_text_and_says_the_day_once(self):
        self.plant(finding(status=WAITS))
        self.give()
        held, closed = self.held()
        self.assertTrue(closed)
        self.assertTrue(findings.readable(held, True))
        self.assertEqual({"state": "returned", "at": "2026-12-27T01:17:05Z", **WHO,
                          "via": "human-in-context", "answer": model.ANSWER}, held["status"])
        self.assertEqual((DAY, EVERY), (held["returned"], held["title"]))
        self.assertEqual({"leaves": [], "left": [], "digest": None}, self.plan())

    def test_repeated_and_by_another_clone_it_changes_nothing(self):
        self.plant(finding())
        plan, other = self.plan(), self.clone("b")
        self.give(plan=plan)
        tips = self.tip(), self.remote_tip()
        for path in (self.a, other):
            said = self.give(path, plan, NOW + timedelta(days=2))
            self.assertEqual([{"id": F1, "copied": False, "marked": True}], said["results"])
        self.assertEqual(tips, (self.tip(), self.remote_tip()))

    def test_one_reopened_after_its_return_is_not_returned_again(self):
        self.plant(finding())
        old = self.plan()
        self.give()
        self.change("open", "it came back")
        self.assertEqual("open", self.state())
        plan = self.plan()
        self.assertEqual([], plan["leaves"])
        self.assertIn("already returned", plan["left"][0]["why"])
        self.assertIn("sp-finding-moved", self.give(plan=old)["results"][0]["why"])
        self.change("dismissed", "it is by design")
        self.assertEqual("dismissed", self.state())

    def change(self, move, value, frm=None, person=True):
        ask = findings.asked(move, value, at="2026-12-28T00:00:00Z", by="bo", agent=True,
                             person=person, frm=frm)
        GitBackend(self.a).update_finding(F1, lambda f, closed, phases, delivered: findings.apply(
            f, closed, phases, delivered, ask, F1))

    def test_a_worker_who_took_it_between_the_copy_and_the_mark_keeps_it(self):
        self.plant(finding())
        plan, real = self.plan(), GitBackend.add_findings

        def copy(this, *args):
            held = real(this, *args)
            self.change("repair", "fix/guard")
            return held
        with mock.patch.object(GitBackend, "add_findings", copy):
            said = self.give(plan=plan)["results"][0]
        self.assertEqual((True, False), (said["copied"], said["marked"]))
        self.assertIn("sp-finding-moved", said["why"])
        self.assertEqual("repair", self.state())
        self.assertIsNotNone(self.home_file())


class Stopped(Returns):
    def test_between_the_copy_and_the_mark(self):
        self.plant(finding())
        with mock.patch.object(GitBackend, "update_finding", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.give()
        self.assertEqual("open", self.state())
        tip = self.tip()
        self.assertEqual([{"id": F1, "copied": False, "marked": True}],
                         self.give(moment=NOW + timedelta(days=1))["results"])
        self.assertEqual((tip, "returned"), (self.tip(), self.state()))

    @contextlib.contextmanager
    def lost_answer(self):
        """The push to quenching lands, and its answer and the ones after it do not come."""
        real, lost = GitBackend._git, []

        def git(this, *argv, **kw):
            if this.repo_root == self.a or argv[0] not in ("fetch", "ls-remote", "push"):
                return real(this, *argv, **kw)
            if not lost:
                result = real(this, *argv, **kw)
                if argv[0] != "push":
                    return result
                self.assertEqual(0, result[0], result)
                lost.append(True)
            return 128, b"", "fatal: Could not read from remote repository."
        with mock.patch.object(GitBackend, "_git", git):
            yield

    def test_with_the_answer_of_the_push_lost(self):
        self.plant(finding())
        with self.lost_answer(), self.assertRaises(BackendRefusal) as caught:
            self.give()
        self.assertEqual("sp-git-push-unanswered", caught.exception.err["code"])
        self.assertEqual("open", self.state())
        tip = self.tip()
        self.assertIsNotNone(self.home_file())
        self.assertTrue(self.give()["results"][0]["marked"])
        self.assertEqual(tip, self.tip())

    def test_a_push_that_quenching_refuses(self):
        hook = pathlib.Path(self.home, "hooks", "update")
        hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        hook.chmod(0o755)
        self.plant(finding())
        tip = self.tip()
        with self.assertRaises(BackendRefusal) as caught:
            self.give()
        self.assertEqual("sp-git-push-failed", caught.exception.err["code"])
        self.nothing_left(caught.exception.err, tip)

    def test_with_no_store_branch_none_is_made(self):
        _sh(self.home, "update-ref", "-d", "refs/heads/quenching")
        self.plant(finding())
        with self.assertRaises(BackendRefusal) as caught:
            self.give()
        self.assertEqual("sp-finding-return-no-store", caught.exception.err["code"])
        self.nothing_left(caught.exception.err, "")

    def test_the_branch_gone_between_the_fetch_and_the_push(self):
        self.plant(finding())
        real, gone = GitBackend._push, []

        def push(this, *args, **kw):
            if this.repo_root != self.a and not gone:
                gone.append(_sh(self.home, "update-ref", "-d", "refs/heads/quenching"))
            return real(this, *args, **kw)
        with mock.patch.object(GitBackend, "_push", push), \
                self.assertRaises(BackendRefusal) as caught:
            self.give()
        self.assertEqual("sp-finding-return-no-store", caught.exception.err["code"])
        self.nothing_left(caught.exception.err, "")

    def test_the_allowlist_of_the_person_that_refuses_the_author(self):
        path = pathlib.Path(self.person, ".config", "quenching", "config.json")
        path.parent.mkdir(parents=True)
        self.plant(finding())
        tip, plan = self.tip(), self.plan()
        for value in (["*@girassol.example"], "no list"):
            path.write_text(json.dumps({"shared": {"gitIdentity": {"allowedEmails": value}}}),
                            encoding="utf-8")
            with self.subTest(value=value), self.assertRaises(model.Kept) as caught:
                self.give(plan=plan)
            path.unlink()
            self.nothing_left(caught.exception, tip)

    def test_an_identity_that_the_origin_refuses(self):
        self.plant(finding())
        tip, plan = self.tip(), self.plan()
        folder = pathlib.Path(self.a, ".agents")
        folder.mkdir()
        (folder / "quenching.json").write_text(json.dumps({"backend": "git", "shared": {
            "gitIdentity": {"allowedEmails": ["bo@girassol.example"]}}}), encoding="utf-8")
        with self.assertRaisesRegex(model.Kept, "sp-identity-not-allowed"):
            self.give(plan=plan)
        self.nothing_left("", tip)

    def test_an_unsent_queue_in_conflict(self):
        self.plant(finding())
        other = GitBackend(self.clone("b"))
        for backend, text in ((GitBackend(self.a), "mine"), (other, "theirs")):
            info, _ = backend.read_spec(1)
            backend.write_spec(info, info["text"].replace("title:", f"title: {text}", 1))
        other.push()
        tip = self.tip()
        with self.assertRaisesRegex(model.Kept, "sp-git-stale-write"):
            self.give()
        self.nothing_left("", tip)

    def test_an_address_that_git_would_rewrite(self):
        self.plant(finding())
        tip, real = self.tip(), model._network_settings
        other = f"url.{pathlib.Path(self.remote).as_uri()}"
        for key in ("insteadOf", "pushInsteadOf"):
            with self.subTest(key=key), mock.patch.object(
                    model, "_network_settings", lambda base, key=key: {
                        **real(base), f"{other}.{key}": model.URL}), \
                    self.assertRaisesRegex(model.Kept, "another address"):
                self.give()
        self.nothing_left("", tip)


class TwoPeople(Returns):
    def race(self, between):
        """The second person's `give`, with `between` run right before their push."""
        self.plant(finding())
        other = self.clone("b")
        plan, real, done = self.plan(), GitBackend._push, []

        def push(this, *args, **kw):
            if this.repo_root != self.a and not done:
                done.append(True)
                between(other)
            return real(this, *args, **kw)
        with mock.patch.object(GitBackend, "_push", push):
            return self.give(plan=plan)["results"]

    def test_the_first_file_stands_on_another_day_too(self):
        first = []

        def between(other):
            day = NOW - timedelta(days=1)
            plan = self.plan(other, day)
            model.give(GitBackend(other), plan["leaves"], day, **WHO)
            first.append(plan["leaves"][0]["text"])
        self.assertEqual([{"id": F1, "copied": False, "marked": True}], self.race(between))
        self.assertEqual(first, [self.home_file()])
        self.assertIn("2026-12-26T00:00:00Z", first[0])

    def test_one_that_quenching_closed_in_between_stays_closed_alone(self):
        def between(other):
            model.give(GitBackend(other), self.plan(other)["leaves"], NOW, **WHO)
            GitBackend(self.seat).update_finding(F1, lambda f, *_: (
                {**f, "status": {**f["status"], "state": "dismissed", "reason": "gone"}}, True))
        self.assertEqual([{"id": F1, "copied": False, "marked": True}], self.race(between))
        self.assertIsNone(self.home_file(OPEN))
        self.assertIn("dismissed", self.home_file(CLOSED))


class WhatIsThere(Returns):
    def test_an_id_under_another_stage_is_this_very_store(self):
        self.plant(finding(), finding(F2))
        self.plant(finding(F2), path=self.seat)
        tip = self.tip()
        self.assertEqual({"home": True, "results": []}, self.give())
        self.nothing_left("", tip)
        self.assertEqual("open", self.state(F2))

    def test_an_unreadable_one_marks_nothing_and_holds_back_no_other(self):
        bare, stray = "20261224-000000ee", "20261201-000000ff"
        for ident, text in ((F1, "{"), (bare, "{}"), (stray, "not json")):
            self.raw(elements.element_path("finding", ident), text)
        self.plant(finding(), finding(bare), finding(F2))
        said = {r["id"]: r for r in self.give()["results"]}
        for ident in (F1, bare):
            self.assertEqual((False, False), (said[ident]["copied"], said[ident]["marked"]))
            self.assertIn("nobody can read", said[ident]["why"])
        self.assertEqual((True, True), (said[F2]["copied"], said[F2]["marked"]))
        self.assertEqual(("open", "open", "returned", "{"),
                         (self.state(), self.state(bare), self.state(F2), self.home_file()))

    def raw(self, path, text):
        """One file of quenching's branch, written past the store."""
        backend = GitBackend(self.seat)
        with mock.patch.object(tree_mod, "guard_store_write", lambda said, *_: said):
            backend._store(lambda snapshot: ({path: text}, None), "by hand")

    def test_a_closed_one_of_quenching_changes_nothing(self):
        self.plant({**finding(F2, stage="return"), "status": {
            "state": "dismissed", "at": AT, "by": None, "agent": False, "reason": "gone"}},
            path=self.seat)
        self.plant(finding())
        self.assertTrue(self.give()["results"][0]["marked"])


class Candidates(Returns):
    def why(self, one, **kw):
        self.plant(one, **kw)
        plan = self.plan()
        self.assertEqual(([], None), (plan["leaves"], plan["digest"]))
        return plan["left"][0]["why"]

    def test_only_an_open_and_a_waiting_one(self):
        self.plant(finding(), finding(F2, status=WAITS))
        self.assertEqual([(F1, "open"), (F2, f"waiting@{AT}")],
                         [(one["id"], one["from"]) for one in self.plan()["leaves"]])

    def test_one_under_way_is_left_with_where_it_is(self):
        self.assertIn("repair:77", self.why(finding(status={"state": "repair", "ref": 77})))

    def test_one_a_spec_took_is_no_open_one_and_is_not_named(self):
        self.plant(finding(status={"state": "spec", "ref": 77}))
        self.assertEqual({"leaves": [], "left": [], "digest": None}, self.plan())

    def test_the_standard_says_which_ones_are_named(self):
        rule = (pathlib.Path(__file__).parents[2] / "docs/standards/workflows/findings.md").read_text("utf-8")
        said = " ".join(rule.split("**From which state.**")[1].split("\n\n")[0].split())
        self.assertIn("One in `repair` is somebody's work.", said)
        self.assertIn("One a spec took (`spec`) is no open one: it is neither returned nor named.", said)

    def test_one_that_came_by_return(self):
        self.assertIn("came here by return", self.why(finding(stage="return")))

    def test_values_that_say_nothing_or_fail(self):
        self.assertIn("nothing to act on", self.why(finding(about={"defect": "other"})))
        self.assertIn("`version`", self.why(finding(about={"version": "5511987654321.0.0"})))

    def test_one_not_sent_yet_stays_whole(self):
        self.assertIn("cq specs push", self.why(finding(), sync=False))
        self.assertEqual(EVERY, self.held()[0]["title"])

    def test_one_about_another_thing_is_not_named(self):
        self.plant({k: v for k, v in finding().items() if k != "about"})
        self.assertEqual({"leaves": [], "left": [], "digest": None}, self.plan())

    def test_the_digest_covers_the_address_the_place_and_the_bytes(self):
        self.plant(finding())
        first = self.plan()
        self.assertEqual(first["digest"], self.plan(moment=NOW + timedelta(minutes=9))["digest"])
        self.assertRegex(first["digest"], r"^[0-9a-f]{64}$")
        leaf, seen = first["leaves"][0], {first["digest"]}
        seen.add(self.plan(moment=NOW + timedelta(days=1))["digest"])
        seen.add(model.digest_of([{**leaf, "from": "waiting@x"}]))
        with mock.patch.object(model, "REPOSITORY", "other/place"):
            seen.add(model.digest_of([leaf]))
        self.plant(finding(F2))
        seen.add(self.plan()["digest"])
        self.assertEqual(5, len(seen))


class Address(unittest.TestCase):
    def test_the_home_by_every_spelling_of_its_address(self):
        self.assertEqual("https://github.com/holetz/quenching.git", model.URL)
        for url, home in (("https://github.com/holetz/quenching.git", True),
                          ("git@github.com:Holetz/Quenching.git", True),
                          ("ssh://git@github.com/holetz/quenching", True),
                          ("https://github.com/holetz/quenching-site.git", False),
                          ("work:holetz/quenching.git", False), ("", False), (None, False)):
            with self.subTest(url=url):
                self.assertIs(home, model.is_home(url))


if __name__ == "__main__":
    unittest.main()
