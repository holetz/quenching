"""`shared.denylistFile`: a repository's private denylist, named by the local or the user layer.

One resolver answers the store write, `cq security leak` and the store sync. A declared list is
required wherever it is read, the versioned file never holds the key, and no answer carries a term.
Every term and path here is the test's own."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401 — must precede the `quenching` import
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture
from quenching import security
from quenching.common import leak
from quenching.specs import activity
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli
from quenching.specs.commands.push import sync_store
from quenching.specs.elements import KINDS
from quenching.specs.notes import parse_notes

TERM = "acme-corp"
OTHER = "globex-inc"


def spec(body: str) -> str:
    return f"---\ntitle: guard\n---\n\n## Problem\n\n{body}\n"


class Case(GitStoreFixture):
    """A git store whose home, user layer and lists are the test's own, with the variable unset."""

    def setUp(self):
        super().setUp()
        self.home = pathlib.Path(self.tmp, "home")
        self.home.mkdir()
        self.user = pathlib.Path(self.tmp, "user.json")
        patcher = mock.patch.dict(os.environ, {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "QUENCHING_USER_CONFIG": str(self.user)})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(leak.DENYLIST_ENV, None)
        self.root = self.clone("a")
        self.write(pathlib.Path(self.root, ".agents", "quenching.json"), {"backend": "git"})
        self.terms = self.list_of("terms.txt", TERM)

    def list_of(self, name: str, *terms: str) -> pathlib.Path:
        path = pathlib.Path(self.home, name)
        path.write_text("\n".join(terms) + "\n", encoding="utf-8")
        return path

    @staticmethod
    def write(path: pathlib.Path, document: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding="utf-8")

    def declare(self, value, layer: str = "local") -> None:
        shared = {"shared": {"denylistFile": str(value) if isinstance(value, pathlib.Path) else value}}
        if layer == "user":
            return self.write(self.user, shared)
        name = "quenching.local.json" if layer == "local" else "quenching.json"
        self.write(pathlib.Path(self.root, ".agents", name), {"backend": "git", **shared})

    def refused(self, code: str, text: str = "clean") -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            GitBackend(self.root).create_spec("plans", spec(text))
        err = caught.exception.err
        self.assertEqual((err["code"], err["exit"]), (code, 2), err)
        self.assertNotIn(TERM, json.dumps(err))
        self.assertEqual(self.remote_tip(), "")
        return err

    def leak_gate(self, root: str | None = None) -> tuple[int, dict]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = security.main(["--root", root or self.root, "leak", "--all", "--json"])
        return code, json.loads(out.getvalue())


class Resolution(Case):
    def test_a_byte_order_mark_does_not_hide_the_first_term(self):
        path = pathlib.Path(self.home, "bom.txt")
        path.write_bytes(b"\xef\xbb\xbf" + f"{TERM}\n{OTHER}\n".encode())
        self.declare(path)
        for term in (TERM, OTHER):
            self.assertNotIn(term, json.dumps(self.refused("sp-leak", term)))

    def test_a_list_inside_a_linked_worktree_is_refused_from_the_primary_checkout(self):
        self.declare("~/gone.txt")
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], cwd=self.root, check=True)
        pathlib.Path(self.root, ".gitignore").write_text(".worktrees/\n", encoding="utf-8")
        for where in (pathlib.Path(self.tmp, "beside"), pathlib.Path(self.root, ".worktrees", "in")):
            with self.subTest(where=where.name):
                subprocess.run([*git, "worktree", "add", "-q", "--detach", str(where)],
                               cwd=self.root, check=True, capture_output=True)
                (where / "terms.txt").write_text(TERM + "\n", encoding="utf-8")
                self.declare(where / "terms.txt")
                self.refused("leak-denylist-inside")

    def test_each_layer_names_the_list_and_the_local_one_wins(self):
        self.declare(self.list_of("user.txt", OTHER), "user")
        self.refused("sp-leak", f"org {OTHER}")
        self.declare("~/terms.txt")
        self.assertEqual(leak.denylist_path(self.root), self.terms)
        self.refused("sp-leak", f"org {TERM}")
        GitBackend(self.root).create_spec("plans", spec(f"org {OTHER}"))

    def test_the_variable_wins_and_a_declaration_makes_its_file_required(self):
        self.declare(self.terms)
        with mock.patch.dict(os.environ, {leak.DENYLIST_ENV: str(self.list_of("env.txt", OTHER))}):
            self.refused("sp-leak", f"org {OTHER}")
        with mock.patch.dict(os.environ, {leak.DENYLIST_ENV: str(self.home / "none.txt")}):
            self.assertIn("none.txt", self.refused("leak-denylist-missing")["message"])

    def test_with_no_declaration_nothing_changes(self):
        default = self.home / ".config" / "quenching" / "denylist.txt"
        self.assertEqual(leak.denylist_source(self.root), (default, False))
        GitBackend(self.root).create_spec("plans", spec(f"org {TERM}"))
        code, payload = self.leak_gate()
        self.assertEqual((code, payload["code"]), (2, "leak-denylist-missing"))

    def test_a_linked_worktree_reads_the_primary_checkouts_layer(self):
        def git(*argv):
            subprocess.run(["git", *argv], cwd=self.root, check=True, capture_output=True)
        git("add", ".agents/quenching.json")
        git("commit", "-q", "-m", "config")
        self.declare(self.terms)
        for place in (pathlib.Path(self.tmp, "beside"), pathlib.Path(self.root, ".worktrees", "in")):
            with self.subTest(place=place.name):
                git("worktree", "add", "-q", "--detach", str(place))
                self.assertEqual(leak.denylist_source(str(place)), (self.terms, True))
                own = self.list_of("own.txt", OTHER)
                self.write(place / ".agents" / "quenching.local.json",
                           {"shared": {"denylistFile": str(own)}})
                self.assertEqual(leak.denylist_path(str(place)), own)


class Sync(Case):
    """Another worker wrote without the list; this clone's sync is what would publish it."""

    def pending(self, text: str) -> tuple[GitBackend, int]:
        backend = GitBackend(self.root)
        locator = backend.create_spec("plans", spec("clean"))
        self.path = locator.removeprefix("quenching:")
        spec_id = int(locator.rsplit("/", 1)[1].removesuffix(".md"))
        backend.push()
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"] + text + "\n")
        return backend, spec_id

    def test_a_pending_write_made_without_the_list_is_not_sent(self):
        backend, spec_id = self.pending(f"org {TERM}")
        tip = self.remote_tip()
        self.declare(self.terms)
        for send in (lambda: sync_store(self.root), lambda: self.push_error(backend)):
            err = send()
            self.assertEqual((err["code"], self.remote_tip()), ("sp-leak", tip), err)
            self.assertIn(f"--drop {spec_id}", err["message"])
            self.assertNotIn(TERM, json.dumps(err))
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"].replace(TERM, "the client"))
        self.assertTrue(sync_store(self.root)["ok"])
        self.assertIn("org the client", self.remote_file(self.path))

    def test_a_dropped_write_no_longer_holds_the_sync(self):
        backend, spec_id = self.pending(f"org {TERM}")
        self.declare(self.terms)
        backend.push(drop=(spec_id,))
        self.assertIsNone(backend.pending_state())

    def test_lines_the_remote_already_holds_are_not_judged_again(self):
        backend, spec_id = self.pending(f"legacy {TERM}")
        backend.push()
        self.declare(self.terms)
        info, _ = backend.read_spec(spec_id)
        backend.write_spec(info, info["text"] + "a clean line\n")
        backend.move_spec(backend.read_spec(spec_id)[0], "archive")
        backend.push()
        self.assertIn("a clean line", self.remote_file(f"specs/archive/{spec_id}.md"))

    def test_a_sync_that_writes_over_a_pending_text_does_not_carry_its_term(self):
        backend, spec_id = self.pending(f"org {TERM}")
        tip = self.remote_tip()
        self.declare(self.terms)
        text = backend.read_spec(spec_id)[0]["text"] + "one more line\n"
        with self.assertRaises(BackendRefusal) as caught:
            backend._store(lambda _view: ({self.path: text}, None), "record")
        self.assertEqual((caught.exception.err["code"], self.remote_tip()), ("sp-leak", tip))

    def test_without_a_declaration_the_sync_judges_nothing_again(self):
        backend, _ = self.pending(f"org {TERM}")
        with mock.patch.dict(os.environ, {leak.DENYLIST_ENV: str(self.terms)}):
            self.assertTrue(sync_store(self.root)["ok"])

    def test_a_list_that_went_missing_holds_the_sync(self):
        self.pending("clean")
        self.declare("~/gone.txt")
        self.assertEqual(sync_store(self.root)["code"], "leak-denylist-missing")

    def test_a_repeated_key_holds_the_sync(self):
        self.pending(f"org {TERM}")
        pathlib.Path(self.root, ".agents", "quenching.local.json").write_text(
            f'{{"shared": {{"denylistFile": {json.dumps(str(self.terms))}}}, "shared": {{}}}}',
            encoding="utf-8")
        self.assertEqual("leak-denylist-invalid", sync_store(self.root).get("code"))

    def push_error(self, backend: GitBackend) -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            backend.push()
        return caught.exception.err


class Names(Case):
    """A name a person chooses reaches the store's tree and the commit subject like a text does."""

    def store(self) -> tuple[GitBackend, int]:
        backend = GitBackend(self.root)
        backend.create_spec("plans", spec("clean"))
        backend.push()
        return backend, 1

    def assert_leak(self, call) -> dict:
        with self.assertRaises(BackendRefusal) as caught:
            call()
        err = caught.exception.err
        self.assertEqual(err["code"], "sp-leak", err)
        self.assertNotIn(TERM, json.dumps(err).lower())
        return err

    def subject(self) -> str:
        return subprocess.run(["git", "--git-dir", self.remote, "show", "-s", "--format=%B",
                               "quenching"], check=True, capture_output=True, text=True).stdout

    def test_a_write_refuses_the_name_of_an_artifact_and_masks_it(self):
        backend, spec_id = self.store()
        self.declare(self.terms)
        for owner in (spec_id, None):
            for name in (f"{TERM}.md", f"{TERM.upper()}-notes.md", f"not one segment/{TERM}"):
                with self.subTest(owner=owner, name=name):
                    err = self.assert_leak(lambda: backend.write_artifact(owner, name, "clean\n"))
                    self.assertIn("***", err["message"])
        self.assertIsNone(backend.pending_state())

    def test_the_default_list_and_the_generic_patterns_judge_the_name_too(self):
        backend, spec_id = self.store()
        self.assert_leak(lambda: self.with_default(
            lambda: backend.write_artifact(spec_id, f"{TERM}.md", "clean\n")))
        with self.assertRaises(BackendRefusal) as caught:
            backend.write_artifact(spec_id, "111.222." + "333-44.md", "clean\n")
        self.assertEqual(caught.exception.err["findings"][0]["label"], "brazilian-cpf")

    def with_default(self, call):
        default = self.home / ".config" / "quenching" / "denylist.txt"
        default.parent.mkdir(parents=True)
        default.write_text(TERM + "\n", encoding="utf-8")
        self.addCleanup(default.unlink)
        return call()

    def test_a_write_refuses_the_id_of_every_kind_of_element(self):
        backend, _ = self.store()
        self.declare(self.terms)
        tip = self.remote_tip()
        for kind in KINDS:
            with self.subTest(kind=kind):
                self.assert_leak(lambda: backend.update_element(
                    kind, TERM, lambda _old, _specs: ({"name": "clean"}, None)))
        self.assertEqual(self.remote_tip(), tip)

    def test_ordinary_names_are_written(self):
        backend, spec_id = self.store()
        self.declare(self.terms)
        names = ("handoff-2026-12-24-portal-lento.md", "handoff-2026-12-24-portal-lento-2.md",
                 "contributions.json", "gate-20261224-101112.log", "0001-fix.patch", "a.b_c-1.txt")
        for name in names:
            backend.write_artifact(spec_id, name, "clean\n")
        backend.update_element("milestone", "2026-q4", lambda *_: ({"name": "clean"}, None))
        self.assertEqual({row["name"] for row in backend.list_artifacts(spec_id)}, set(names))

    def test_the_sync_refuses_a_pending_name_and_says_what_takes_it_out(self):
        for owner, way in ((1, "--drop 1"), (None, "artifact rm")):
            with self.subTest(owner=owner):
                backend = self.store()[0] if owner else GitBackend(self.root)
                backend.write_artifact(owner, f"{TERM}.md", "clean\n")
                self.declare(self.terms)
                tip = self.remote_tip()
                self.assertIn(way, self.assert_leak(backend.push)["message"])
                err = sync_store(self.root)
                self.assertEqual((err["code"], self.remote_tip()), ("sp-leak", tip))
                self.assertNotIn(TERM, json.dumps(err))
                backend.write_artifact(owner, "clean.md", "clean\n")
                backend.remove_artifact(owner, f"{TERM}.md")
                backend.push()
                self.assertNotIn(TERM, self.subject() + self.tree())
                self.assertIn("clean.md", self.tree())
                self.write(pathlib.Path(self.root, ".agents", "quenching.local.json"), {})

    def tree(self) -> str:
        return subprocess.run(["git", "--git-dir", self.remote, "ls-tree", "-r", "--name-only",
                               "quenching"], check=True, capture_output=True, text=True).stdout

    def test_a_drop_takes_the_name_out_of_the_answer_and_of_the_subject(self):
        backend, spec_id = self.store()
        backend.write_artifact(spec_id, f"{TERM}.md", "clean\n")
        backend.write_artifact(None, "kept.md", "clean\n")
        self.declare(self.terms)
        got = backend.push(drop=(spec_id,))
        self.assertNotIn(TERM, json.dumps(got) + self.subject() + self.tree())
        self.assertIn("kept.md", self.tree())

    def test_a_name_the_remote_already_holds_is_not_judged_again(self):
        backend, spec_id = self.store()
        backend.write_artifact(spec_id, f"{TERM}.md", "clean\n")
        backend.push()
        self.declare(self.terms)
        backend.write_artifact(spec_id, f"{TERM}.md", "clean again\n")
        backend.push()
        self.assertNotIn(TERM, self.subject())

    def test_the_reason_of_a_role_override_is_judged(self):
        backend, spec_id = self.store()
        self.declare(self.terms)
        activity.set_override({"role": "po", "reason": f"asked by {TERM}"})
        self.addCleanup(activity.set_override, None)
        info, _ = backend.read_spec(spec_id)
        self.assert_leak(lambda: backend.write_spec(info, info["text"] + "clean\n"))


class PendingNotes(Case):
    """A note written before the list was declared must not hold the clone's sync for good."""

    def note(self, backend: GitBackend, ident: str, target: dict, text: str) -> None:
        backend.append_log("notes", "2026-01-02T03:04:05Z", lambda _writer: [
            {"id": ident, "at": "2026-01-02T03:04:05Z", "author": None, "agent": True,
             "subject": "risk", "target": target, "refs": [], "text": text, "replyTo": None}])

    def setUp(self):
        super().setUp()
        self.backend = GitBackend(self.root)
        for _ in range(2):
            self.backend.create_spec("plans", spec("clean"))
        self.note(self.backend, "sent", {"kind": "spec", "id": 1}, "already on the remote")
        self.backend.push()

    def ids(self) -> list[str]:
        return [n["id"] for n in parse_notes(GitBackend(self.root).read_log("notes"))]

    def refusal(self) -> dict:
        err = sync_store(self.root)
        self.assertEqual(err["code"], "sp-leak", err)
        self.assertNotIn(TERM, json.dumps(err))
        return err

    def test_the_refusal_names_the_drop_that_takes_only_that_specs_unsent_notes(self):
        self.note(self.backend, "listed", {"kind": "spec", "id": 1}, f"org {TERM}")
        self.note(self.backend, "other", {"kind": "spec", "id": 2}, "clean")
        self.note(self.backend, "loose", {"kind": "milestone", "id": "m1"}, "clean")
        self.declare(self.terms)
        self.assertIn("cq specs push --drop 1`", self.refusal()["message"])
        with self.assertRaises(BackendRefusal) as caught:
            self.backend.push()
        err = caught.exception.err
        got = self.backend.push(drop=(1,))
        self.assertEqual(err["discards"], got["discarded"])
        self.assertIn(f"`{got['discarded'][0]['read']}`", err["message"])
        self.assertEqual([["listed"]], [e["notes"] for e in got["discarded"]])
        self.assertEqual(["loose", "other", "sent"], sorted(self.ids()))
        self.assertIsNone(self.backend.pending_state())

    def test_a_file_with_nothing_but_the_dropped_note_leaves_nothing_to_send(self):
        self.note(self.backend, "listed", {"kind": "spec", "id": 2}, f"org {TERM}")
        self.declare(self.terms)
        tip = self.remote_tip()
        self.backend.push(drop=(2,))
        self.assertEqual((["sent"], tip), (self.ids(), self.remote_tip()))
        self.assertTrue(sync_store(self.root)["ok"])

    def test_a_write_landing_during_the_drop_does_not_bring_the_note_back(self):
        self.note(self.backend, "listed", {"kind": "spec", "id": 1}, f"org {TERM}")
        self.note(self.backend, "other", {"kind": "spec", "id": 2}, "clean")
        self.declare(self.terms)
        push, late = self.backend._push, [True]

        def pushing(*args, **kwargs):
            if late and late.pop():
                self.note(GitBackend(self.root), "late", {"kind": "spec", "id": 2}, "clean")
            return push(*args, **kwargs)

        with mock.patch.object(self.backend, "_push", pushing):
            self.backend.push(drop=(1,))
        self.assertEqual(["late", "other", "sent"], sorted(self.ids()))
        self.assertTrue(sync_store(self.root)["ok"])

    def test_the_notes_of_a_milestone_or_project_are_discarded_by_name(self):
        self.note(self.backend, "listed", {"kind": "milestone", "id": "m1"}, f"org {TERM}")
        self.note(self.backend, "other", {"kind": "project", "id": "p1"}, "clean")
        self.declare(self.terms)
        self.assertIn("cq specs push --drop milestone:m1`", self.refusal()["message"])
        parsed = cli.build_parser()[0].parse_args(["push", "--drop", "milestone:m1", "--drop", "7"])
        self.assertEqual(["milestone:m1", 7], parsed.drop)
        got = self.backend.push(drop=("milestone:m1",))
        self.assertEqual([["listed"]], [e["notes"] for e in got["discarded"]])
        self.assertEqual(["other", "sent"], sorted(self.ids()))
        self.assertTrue(sync_store(self.root)["ok"])

    def test_the_one_command_given_clears_a_spec_note_and_a_milestone_note(self):
        self.note(self.backend, "listed", {"kind": "spec", "id": 1}, f"org {TERM}")
        self.note(self.backend, "also", {"kind": "milestone", "id": "m1"}, f"org {TERM}")
        self.declare(self.terms)
        command, = re.findall(r"`(cq specs push [^`]*)`", self.refusal()["message"])
        given = cli.build_parser()[0].parse_args(shlex.split(command)[2:])
        self.backend.push(drop=tuple(given.drop))
        self.assertEqual(["sent"], self.ids())
        self.assertTrue(sync_store(self.root)["ok"])

    def test_a_note_whose_target_the_list_matches_gets_no_command(self):
        self.note(self.backend, "loose", {"kind": "milestone", "id": TERM}, f"org {TERM}")
        self.declare(self.terms)
        message = self.refusal()["message"]
        self.assertNotIn("--drop", message)
        self.assertIn(self.backend.pending_ref, message)


class Refusals(Case):
    def test_a_declared_list_that_is_missing_or_unreadable_refuses_every_caller(self):
        self.declare("~/gone.txt")
        self.assertIn(str(self.home / "gone.txt"), self.refused("leak-denylist-missing")["message"])
        code, payload = self.leak_gate()
        self.assertEqual((code, payload["code"]), (2, "leak-denylist-missing"))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.root, "scrub", "--json"])
        self.assertEqual((code, json.loads(out.getvalue())["code"]), (2, "leak-denylist-missing"))
        self.terms.write_bytes(b"\xff\xfe")
        self.declare(self.terms)
        self.refused("leak-denylist-unreadable")

    def test_a_declared_list_that_yields_no_term_refuses_every_caller(self):
        backend = GitBackend(self.root)
        backend.create_spec("plans", spec("clean"))
        backend.push()
        backend.write_artifact(1, "pending.md", f"org {TERM}\n")
        tip = self.remote_tip()
        lists = {"utf-16le": (f"{TERM}\n".encode("utf-16-le"), "NUL byte"),
                 "utf-16be": (f"{TERM}\n".encode("utf-16-be"), "NUL byte"),
                 "nul beside a term": (f"{TERM}\n\0\n".encode(), "NUL byte"),
                 "empty": (b"", "no term"), "blank": (b" \r\n\n", "no term"),
                 "bom alone": (b"\xef\xbb\xbf", "no term"),
                 "comments": (f"# {TERM}\n# later\n".encode(), "no term"),
                 "utf-16 with bom": (f"{TERM}\n".encode("utf-16"), "cannot be read")}
        for layer in ("local", "user"):
            self.declare(self.terms, layer)
            for name, (raw, reason) in lists.items():
                with self.subTest(layer=layer, name=name):
                    self.terms.write_bytes(raw)
                    with self.assertRaises(BackendRefusal) as caught:
                        backend.write_artifact(1, "x.md", "clean\n")
                    code, gate = self.leak_gate()
                    self.assertEqual(2, code)
                    for err in (caught.exception.err, sync_store(self.root), gate):
                        self.assertEqual(err["code"], "leak-denylist-unreadable", err)
                        self.assertIn(reason, err["message"])
                        self.assertNotIn(TERM, json.dumps(err))
                        if reason == "no term":
                            self.assertIn("add one", err["message"])
                            self.assertIn("remove `shared.denylistFile`", err["message"])
            pathlib.Path(self.root, ".agents", "quenching.local.json").unlink(missing_ok=True)
        self.assertEqual(self.remote_tip(), tip)

    def test_windows_line_ends_keep_every_term(self):
        self.terms.write_bytes(f"# mine\r\n{TERM}\r\n{OTHER}\r\n".encode())
        self.declare(self.terms)
        for term in (TERM, OTHER):
            self.refused("sp-leak", f"org {term}")

    def test_the_variables_list_must_hold_a_term_only_where_the_key_is_declared(self):
        empty = self.home / "empty.txt"
        empty.write_bytes(b"")
        with mock.patch.dict(os.environ, {leak.DENYLIST_ENV: str(empty)}):
            self.assertEqual({}, leak.denylist_patterns(self.root))
            self.declare(self.terms)
            self.refused("leak-denylist-unreadable")

    def test_an_invalid_expression_is_named_by_its_line_alone(self):
        self.terms.write_text(f"# mine\n({TERM}\n", encoding="utf-8")
        self.declare(self.terms)
        self.assertIn("line 2", self.refused("leak-denylist-unreadable")["message"])

    def test_the_versioned_file_never_holds_the_key(self):
        self.declare(self.terms, "project")
        for env in ({}, {leak.DENYLIST_ENV: str(self.terms)}):
            with self.subTest(env=env), mock.patch.dict(os.environ, env):
                self.assertNotIn("terms.txt", json.dumps(self.refused("leak-denylist-versioned")))
        code, payload = self.leak_gate()
        self.assertEqual((code, payload["code"]), (2, "leak-denylist-versioned"))
        self.assertNotIn("terms.txt", json.dumps(payload))

    def test_a_path_that_is_not_absolute_or_that_git_could_commit_is_refused(self):
        for value in ("terms.txt", "", None, 3):
            with self.subTest(value=value):
                self.declare(value)
                self.refused("leak-denylist-invalid")
        inside = pathlib.Path(self.root, "terms.txt")
        inside.write_text(f"{TERM}\n", encoding="utf-8")
        self.declare(inside)
        self.refused("leak-denylist-inside")
        pathlib.Path(self.root, ".git", "info", "exclude").write_text("/terms.txt\n", encoding="utf-8")
        self.refused("sp-leak", f"org {TERM}")

    def layer_text(self, text: str, name: str = "quenching.local.json") -> None:
        pathlib.Path(self.root, ".agents", name).write_text(text, encoding="utf-8")

    def test_a_repeated_key_never_drops_the_list(self):
        """Spec 3098: JSON keeps the last declaration, and the list was gone in silence."""
        held = f'"shared": {{"denylistFile": {json.dumps(str(self.terms))}}}'
        for text in (f'{{{held}, "shared": {{}}}}', f'{{{held}, "shared": null}}',
                     '{"shared": {"denylistFile": "~/terms.txt", "denylistFile": "~/other.txt"}}'):
            for layer in ("local", "user", "versioned"):
                with self.subTest(text=text, layer=layer):
                    if layer == "user":
                        self.user.write_text(text, encoding="utf-8")
                    elif layer == "local":
                        self.layer_text(text)
                    else:
                        self.layer_text('{"backend": "git", ' + text[1:], "quenching.json")
                    self.assertIn("more than once", self.refused("leak-denylist-invalid")["message"])
                    self.assertEqual((2, "leak-denylist-invalid"),
                                     (self.leak_gate()[0], self.leak_gate()[1]["code"]))
                self.user.unlink(missing_ok=True)
                self.layer_text("{}")
                self.layer_text('{"backend": "git"}', "quenching.json")

    def test_an_escaped_key_under_a_repeated_parent_refuses_in_every_file(self):
        """Spec 3098: the key was searched in the raw text, where an escape hides it."""
        git = ("git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t@example.com")
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], check=True, capture_output=True)
        beside = pathlib.Path(self.tmp, "beside")
        subprocess.run([*git, "worktree", "add", "-q", "--detach", str(beside)], check=True,
                       capture_output=True)
        held = json.dumps(str(self.terms))
        text = f'{{"shared": {{"\\u0064enylistFile": {held}}}, "shared": {{}}}}'
        home = pathlib.Path(self.root, ".agents")
        for name, path, root in (("local", home / "quenching.local.json", self.root),
                                 ("primary checkout", home / "quenching.local.json", str(beside)),
                                 ("user", self.user, self.root),
                                 ("versioned", home / "quenching.json", self.root)):
            with self.subTest(name):
                before = path.read_text(encoding="utf-8") if path.exists() else None
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(leak.DenylistRefused) as caught:
                    leak.denylist_source(root)
                self.assertIn("more than once", str(caught.exception))
                path.unlink() if before is None else path.write_text(before, encoding="utf-8")

    def test_a_repetition_that_does_not_name_the_list_stops_no_write(self):
        repeated = '"shared": {"worktreeSlots": {}}, "shared": {}, "specs": {}, "specs": {}'
        self.layer_text(f"{{{repeated}}}")
        self.user.write_text(f"{{{repeated}}}", encoding="utf-8")
        self.layer_text(f'{{"backend": "git", {repeated}}}', "quenching.json")
        GitBackend(self.root).create_spec("plans", spec("clean"))

    def test_a_layer_that_is_there_and_is_no_file_refuses(self):
        """Spec 3098: a directory in the place of the file read as no declaration."""
        layer = pathlib.Path(self.root, ".agents", "quenching.local.json")
        for path in (layer, self.user):
            with self.subTest(path=path.name):
                path.mkdir()
                self.assertIn("cannot be read", self.refused("leak-denylist-invalid")["message"])
                path.rmdir()

    @unittest.skipIf(os.name == "nt", "a symbolic link needs a privilege on Windows")
    def test_a_broken_link_in_the_place_of_a_layer_refuses(self):
        self.user.symlink_to(self.home / "gone.json")
        self.refused("leak-denylist-invalid")
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": os.devnull}):
            GitBackend(self.root).create_spec("plans", spec("clean"))

    def test_a_broken_layer_that_cites_the_key_refuses(self):
        path = pathlib.Path(self.root, ".agents", "quenching.local.json")
        path.write_text('{"shared": {"denylistFile": "~/terms.txt",}', encoding="utf-8")
        self.refused("leak-denylist-invalid")
        path.write_text('{"shared": {', encoding="utf-8")
        GitBackend(self.root).create_spec("plans", spec("clean"))


if __name__ == "__main__":
    unittest.main()
