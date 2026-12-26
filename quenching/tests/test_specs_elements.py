"""Store elements (`quenching.specs.elements`): the shared rules and the git store's read, write
and merge of them, offline against a temporary bare remote."""

import contextlib
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_git_backend as store
from quenching.config.effective import effective
from quenching.portal.server import Portal
from quenching.specs import elements, store_loan
from quenching.specs import backends as backends_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend, open_git_backend, refused_read
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import cli
from quenching.specs.commands.migrate import migrate, migrate_to_github
from quenching.specs.config import load_config

PATH = "specs/artifacts/_milestones/r1.json"


def _set(backend, sync=True, ident="r1", at="2027-01-01T00:00:00Z", **changes):
    """One field write, the way a command does it."""
    def change(current, specs):
        element, _ = elements.revise(current or {"id": ident}, changes, at=at, actor="ana",
                                     agent=False, why="because")
        return element, None
    backend.update_element("milestone", ident, change, sync=sync)


def _read(backend, ident="r1"):
    return next(e for e in backend.list_elements("milestone")[0] if e["id"] == ident)


class Rules(unittest.TestCase):
    def test_an_id_is_a_file_name(self):
        for good in ("r1", "2027.Q1", "a_b-c"):
            self.assertTrue(elements.valid_id(good), good)
        for bad in ("", "a b", "a/b", "..", ".x", "março", "a" * 116):
            self.assertFalse(elements.valid_id(bad), bad)

    def test_a_change_records_who_moved_what_and_why(self):
        element, replaced = elements.revise({"id": "r1", "due": "2027-01-01"},
                                            {"due": "2027-02-01", "name": None}, at="t",
                                            actor="ana", agent=True, why="slip")
        self.assertEqual({"due": "2027-01-01"}, replaced)
        self.assertEqual([{"at": "t", "actor": "ana", "agent": True, "field": "due",
                           "from": "2027-01-01", "to": "2027-02-01", "why": "slip"}],
                         element["history"])

    def test_two_writers_merge_field_by_field_and_the_local_one_wins_a_tie(self):
        base = {"id": "r1", "due": "1", "name": "n"}
        mine = {**base, "due": "2", "history": [{"at": "2", "to": "2"}]}
        theirs = {**base, "due": "3", "owner": "bo", "history": [{"at": "1", "to": "3"}]}
        merged, conflicts = elements.merge(base, mine, theirs)
        self.assertEqual(("2", "bo", "n"), (merged["due"], merged["owner"], merged["name"]))
        self.assertEqual([{"field": "due", "kept": "2", "replaced": "3"}], conflicts)
        self.assertEqual(["3", "2"], [r["to"] for r in merged["history"]])

    def test_an_element_replaces_the_declared_entry_of_its_id(self):
        entries = [{"id": "r1", "due": "old"}, {"id": "r2"}]
        held = [{"id": "r1", "due": "new"}, {"id": "a1"}]
        self.assertEqual([{"id": "r1", "due": "new"}, {"id": "r2"}, {"id": "a1"}],
                         elements.unite(entries, held))
        self.assertEqual(["r1"], elements.shadowed(entries, held))
        self.assertEqual("broken", elements.unite("broken", []))

    def test_dropping_the_entries_keeps_the_values_the_element_overrides(self):
        element = {"id": "r1", "due": "2", "name": "n"}
        entries = [{"id": "r1", "due": "1", "name": "n", "owner": "bo", "team": ""},
                   {"id": "r1", "due": "3", "owner": "bo"}]
        kept, discarded = elements.absorb(element, entries, at="t", actor="ana", agent=False)
        self.assertEqual({"due": ["1", "3"], "owner": ["bo"]}, discarded)
        self.assertEqual([("due", "1", "2"), ("due", "3", "2"), ("owner", "bo", None)],
                         [(r["field"], r["from"], r["to"]) for r in kept["history"]])
        self.assertEqual("2", kept["due"])
        self.assertEqual((element, {}),
                         elements.absorb(element, [{"id": "r1", "due": "2"}], at="t",
                                         actor="ana", agent=False))

    def test_dropping_an_entry_keeps_its_history_once_and_in_date_order(self):
        def row(at, to):
            return {"at": at, "actor": "bo", "agent": False, "field": "due", "from": None,
                    "to": to, "why": None}
        element = {"id": "r1", "due": "c", "history": [row("2027-01-02", "b"),
                                                       row("2027-01-04", "c")]}
        entries = [{"id": "r1", "history": [row("2027-01-03", "x"), row("2027-01-02", "b")]},
                   {"id": "r1", "history": [row("2027-01-01", "a")]}]
        out, discarded = elements.absorb(element, entries, at="2027-02-01", actor="ana",
                                         agent=False)
        self.assertEqual({}, discarded)
        self.assertEqual(["a", "b", "x", "c"], [r["to"] for r in out["history"]])

    def test_a_history_that_is_no_list_of_rows_is_kept_as_a_value(self):
        for bad in (5, "text", {"a": 1}, ["row", 3]):
            with self.subTest(bad=bad):
                out, discarded = elements.absorb({"id": "r1"}, [{"id": "r1", "history": bad}],
                                                 at="t", actor="ana", agent=False)
                self.assertEqual([bad], discarded["history"])
                self.assertEqual([("history", bad)],
                                 [(r["field"], r["from"]) for r in out["history"]])
                revised, replaced = elements.revise({"id": "r1", "history": bad},
                                                    {"name": "n"}, at="t", actor="ana",
                                                    agent=False)
                self.assertEqual(bad, replaced["history"])
                self.assertEqual(["history", "name"], [r["field"] for r in revised["history"]])

    def test_a_store_without_elements_refuses(self):
        with self.assertRaises(BackendRefusal) as caught:
            MemoryBackend().list_elements("milestone")
        self.assertEqual("sp-element-unsupported", caught.exception.err["code"])


class Store(store.GitStoreFixture):
    def test_a_write_is_sent_at_once_and_another_clone_reads_it(self):
        a = GitBackend(self.clone("a"))
        _set(a, due="2027-03-01")
        self.assertIsNone(a.pending_state())
        self.assertIn('"due": "2027-03-01"', self.remote_file(PATH))
        self.assertEqual("2027-03-01", _read(GitBackend(self.clone("b")))["due"])
        self.assertEqual([], a.list_artifacts(), "an element is no handoff")

    def test_the_element_and_the_config_change_in_one_commit(self):
        a = GitBackend(self.clone("a"))
        a.write_config({"milestones": [{"id": "r1"}], "areas": []})

        def move(current, specs):
            return {"id": "r1", "name": "first"}, {**specs, "milestones": []}
        a.update_element("milestone", "r1", move, sync=False)
        self.assertEqual({"milestones": [], "areas": []}, a.read_config())
        self.assertEqual("first", _read(a)["name"])
        self.assertEqual(["r1.json"], [p.rsplit("/", 1)[1] for p in a.pending_state()["artifacts"]])
        a.update_element("milestone", "r1", lambda current, specs: (None, None))
        self.assertEqual(([], []), a.list_elements("milestone"))

    def _diverge(self, mine: dict, theirs: dict):
        """Clone a holds a pending write while clone b sends one; then a pushes."""
        a, b = GitBackend(self.clone("a")), GitBackend(self.clone("b"))
        _set(a, due="2027-01-01", name="n")
        b.refresh_remote()
        _set(a, sync=False, at="2027-01-03T00:00:00Z", **mine)
        _set(b, at="2027-01-02T00:00:00Z", **theirs)
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            sync = a.push()
        self.assertIsNone(a.pending_state())
        return _read(GitBackend(self.clone("c"))), sync, said.getvalue()

    def test_two_clones_changing_different_fields_keep_both(self):
        element, sync, said = self._diverge({"name": "mine"}, {"due": "2027-02-02"})
        self.assertEqual(("mine", "2027-02-02"), (element["name"], element["due"]))
        self.assertNotIn("elementConflicts", sync)
        self.assertEqual("", said)
        self.assertEqual(4, len(element["history"]))

    def test_the_same_field_keeps_the_local_value_warns_and_keeps_both(self):
        element, sync, said = self._diverge({"due": "2027-03-03"}, {"due": "2027-02-02"})
        self.assertEqual("2027-03-03", element["due"])
        self.assertEqual([{"path": PATH, "field": "due", "kept": "2027-03-03",
                           "replaced": "2027-02-02"}], sync["elementConflicts"])
        self.assertIn("2027-02-02", said)
        self.assertEqual({"2027-02-02", "2027-03-03"},
                         {r["to"] for r in element["history"] if r["field"] == "due"
                          and r["from"] is not None})

    def test_a_write_made_during_a_sync_merges_with_what_the_sync_brought(self):
        a, b = GitBackend(self.clone("a")), GitBackend(self.clone("b"))
        _set(a, due="2027-01-01")
        _set(b, owner="bo")
        _set(a, sync=False, name="pending")
        real = GitBackend._push

        def push_after_a_local_write(backend, lease, commit):
            with mock.patch.object(GitBackend, "_push", real):
                _set(GitBackend(a.repo_root), sync=False, motive="late")
            return real(backend, lease, commit)
        a.refresh_remote()
        with mock.patch.object(GitBackend, "_push", push_after_a_local_write):
            a.push()
        a.push()
        element = _read(GitBackend(self.clone("c")))
        self.assertEqual(("bo", "pending", "late"),
                         (element["owner"], element["name"], element["motive"]))

    def test_an_unreachable_remote_refuses_and_keeps_nothing(self):
        a = GitBackend(self.clone("a"))
        _set(a, due="2027-01-01")
        with mock.patch.object(GitBackend, "_push", return_value=(1, "fatal: unreachable")):
            with self.assertRaises(BackendRefusal) as caught:
                _set(a, due="2027-02-02")
        self.assertIn("nothing was saved", caught.exception.err["message"])
        self.assertIsNone(a.pending_state())


class Order(store.GitStoreFixture):
    """`milestone-order` over elements and the entries still in `specs.milestones`."""

    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".agents"), exist_ok=True)
        with open(os.path.join(self.path, ".agents", "quenching.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"backend": "git"}, fh)
        a = GitBackend(self.path)
        _set(a, ident="a", due="2027-02-01")
        a.write_config({"milestones": [{"id": "b", "due": "2027-03-01"}, {"id": "c"}]})
        a.push()

    def run_cli(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.main(["--root", self.path, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def orders(self) -> dict:
        git_mod._STORES.clear()
        return {m["id"]: m.get("order") for m in load_config(self.path)["milestones"]}

    def test_the_whole_list_is_one_push_and_a_declared_milestone_becomes_an_element(self):
        real, pushes = GitBackend._push, []

        def counted(backend, lease, commit):
            pushes.append(commit)
            return real(backend, lease, commit)
        with mock.patch.object(GitBackend, "_push", counted):
            code, said = self.run_cli("milestone-order", "b,a", "--why", "regulatory")
        self.assertEqual((0, 1), (code, len(pushes)), said)
        self.assertEqual({"a": 2, "b": 1, "c": None}, self.orders())
        backend = GitBackend(self.path)
        self.assertEqual([{"id": "c"}], backend.read_config()["milestones"])
        self.assertEqual(("2027-03-01", "regulatory"),
                         (_read(backend, "b")["due"], _read(backend, "b")["history"][-1]["why"]))

    def test_a_milestone_left_out_of_the_list_loses_its_place(self):
        self.run_cli("milestone-order", "b,a")
        code, said = self.run_cli("milestone-order", "a")
        self.assertEqual((0, ["b"]), (code, said["cleared"]))
        self.assertEqual({"a": 1, "b": None, "c": None}, self.orders())

    def test_an_unknown_id_or_an_unreadable_element_writes_nothing(self):
        code, said = self.run_cli("milestone-order", "a,ghost")
        self.assertEqual((2, "sp-unknown-milestone"), (code, said["code"]))
        backend = GitBackend(self.path)
        backend._store(lambda view: ({"specs/artifacts/_milestones/d.json": "[]"}, None), "break")
        git_mod._STORES.clear()
        code, said = self.run_cli("milestone-order", "b,a")
        self.assertEqual((2, "sp-element-unreadable", ["d"]), (code, said["code"], said["ids"]))
        self.assertEqual({"a": None, "b": None, "c": None}, self.orders())

    def elsewhere(self, value) -> None:
        """Another clone writes `specs.milestones`, while this one's read cache is fresh."""
        other = GitBackend(self.clone("other"))
        other.update_config(lambda specs: {**specs, "milestones": value})
        other.push()

    def declared(self):
        fresh = GitBackend(self.clone("fresh"))
        return fresh.read_config()["milestones"]

    def test_a_declared_value_that_is_no_list_is_never_written_over(self):
        self.assertEqual({"a", "b", "c"}, set(self.orders()))
        self.elsewhere({"note": "typed by hand"})
        code, said = self.run_cli("milestone-order", "b")
        self.assertEqual((2, "sp-milestone-malformed"), (code, said.get("code")), said)
        self.assertEqual({"note": "typed by hand"}, self.declared())

    def test_elements_are_ordered_beside_a_value_that_is_left_and_said(self):
        self.assertEqual({"a", "b", "c"}, set(self.orders()))
        self.elsewhere("soon")
        code, said = self.run_cli("milestone-order", "a")
        self.assertEqual(0, code, said)
        self.assertIn("a string, not a list", said["declared"])
        self.assertEqual("soon", self.declared())

    def test_entries_another_clone_added_to_the_list_stay(self):
        self.assertEqual({"a", "b", "c"}, set(self.orders()))
        self.elsewhere([{"id": "b"}, {"id": "c"}, {"id": "new", "name": "theirs"}, "odd"])
        code, said = self.run_cli("milestone-order", "b")
        self.assertEqual(0, code, said)
        self.assertEqual([{"id": "c"}, {"id": "new", "name": "theirs"}, "odd"], self.declared())

    def test_a_store_without_elements_says_why_it_refuses(self):
        with mock.patch.object(GitBackend, "update_elements",
                               backends_mod.base.SpecBackend.update_elements):
            code, said = self.run_cli("milestone-order", "a")
        self.assertEqual((2, "sp-milestone-unsupported"), (code, said["code"]))
        self.assertIn("git store", said["message"])


class Reads(store.GitStoreFixture):
    def _repo(self, name: str, specs: dict | None = None) -> str:
        path = self.clone(name)
        os.makedirs(os.path.join(path, ".agents"), exist_ok=True)
        with open(os.path.join(path, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
            json.dump({"backend": "git", "specs": specs or {}}, fh)
        return path

    def test_the_config_reads_both_and_the_element_wins(self):
        path = self._repo("a", {"milestones": [{"id": "r1", "due": "2027-01-01"}, {"id": "r2"}]})
        _set(GitBackend(self.clone("b")), due="2027-05-05", motive="why it matters")
        cfg = load_config(path)
        self.assertEqual([("r1", "2027-05-05"), ("r2", None)],
                         [(m["id"], m["due"]) for m in cfg["milestones"]])
        self.assertEqual("why it matters", cfg["milestones"][0]["motive"])
        self.assertEqual(["sp-milestone-both"], [i["code"] for i in cfg["planIssues"]])
        rows = {row["key"]: row for row in effective(path)["values"]}
        self.assertEqual(("branch", "2027-05-05"), (rows["specs.milestones"]["source"],
                                                    rows["specs.milestones"]["value"][0]["due"]))

    def test_a_write_records_what_it_discards_from_a_recreated_entry(self):
        path = self._repo("a")
        _set(GitBackend(path), due="2027-05-05")
        GitBackend(path).update_config(
            lambda specs: {**specs, "milestones": [{"id": "r1", "due": "2027-09-09"}]})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = cli.main(["--root", path, "milestone-set", "r1", "--name", "M", "--json"])
        said = json.loads(out.getvalue())
        self.assertEqual((0, "2027-09-09"), (code, said["replaced"]["due"]))
        held = _read(GitBackend(path))
        self.assertEqual("2027-05-05", held["due"])
        self.assertIn(("due", "2027-09-09", "2027-05-05"),
                      [(r["field"], r["from"], r["to"]) for r in held["history"]])

    def test_the_history_of_a_dropped_entry_lands_in_the_element(self):
        path = self._repo("a")
        _set(GitBackend(path), due="2027-05-05")
        row = {"at": "2026-01-01T00:00:00Z", "actor": "bo", "agent": False, "field": "due",
               "from": None, "to": "2027-09-09", "why": "first plan"}
        GitBackend(path).update_config(lambda specs: {**specs, "milestones": [
            {"id": "r1", "history": [row]}]})
        with contextlib.redirect_stdout(io.StringIO()):
            code = cli.main(["--root", path, "milestone-set", "r1", "--name", "M", "--json"])
        self.assertEqual(0, code)
        self.assertEqual(row, _read(GitBackend(path))["history"][0])
        self.assertEqual([], GitBackend(path).read_config()["milestones"])

    def test_a_refused_store_read_is_said_to_whoever_asked(self):
        path = self._repo("a")
        _set(GitBackend(self.clone("b")), due="2027-05-05")
        os.rename(self.remote, self.remote + ".gone")
        # `a` was cloned before the store branch existed: it has no tracking ref to read
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cold"),
                                          "HOME": self.tmp, "USERPROFILE": self.tmp}):
            with contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                code = cli.main(["--root", path, "milestones", "--json"])
            said = json.loads(out.getvalue())
            self.assertEqual((0, []), (code, said["milestones"]))
            self.assertEqual("sp-git-fetch-failed", said["storeRead"]["refusal"])
            self.assertNotIn(self.tmp, said["storeRead"]["message"])
            self.assertIn("~", said["storeRead"]["message"])
            self.assertIn("warning: the store read was refused", err.getvalue())
            self.assertIn("sp-store-read-refused",
                          [i["code"] for i in load_config(path)["planIssues"]])
            self.assertTrue(any("refused" in w for w in effective(path)["warnings"]))
            os.rename(self.remote + ".gone", self.remote)
            # the next fetch that answers clears the refusal
            backend = open_git_backend(path)[0]
            backend._fetch()
            self.assertIsNone(refused_read(path))

    def test_every_dropped_entry_is_said_beside_what_the_edit_replaced(self):
        path = self._repo("a")
        _set(GitBackend(path), due="2027-01-01")
        GitBackend(path).update_config(lambda specs: {**specs, "milestones": [
            {"id": "r1", "due": "2027-02-02"}, {"id": "r1", "due": "2027-03-03"}]})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            cli.main(["--root", path, "milestone-set", "r1", "--due", "2027-04-04", "--json"])
        said = json.loads(out.getvalue())
        self.assertEqual("2027-01-01", said["replaced"]["due"])
        self.assertEqual(["2027-02-02", "2027-03-03"], said["discarded"]["due"])
        self.assertEqual({"2027-02-02", "2027-03-03"},
                         {r["from"] for r in _read(GitBackend(path))["history"]
                          if r["why"] and "dropped" in r["why"]})

    def test_every_json_verb_says_a_refused_read_and_an_answered_one_says_nothing(self):
        path = self._repo("a")

        def ask(*argv):
            with contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["--root", path, *argv, "--json"])
            return code, json.loads(out.getvalue())
        verbs = (["rank"], ["flow"], ["context"], ["forecast", "--dues"], ["list"],
                 ["milestones"])
        for verb in verbs:
            self.assertNotIn("storeRead", ask(*verb)[1], verb)
        os.rename(self.remote, self.remote + ".gone")
        git_mod._STORES.clear()
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cold")}):
            for verb in verbs:
                code, said = ask(*verb)
                self.assertEqual((0, "sp-git-fetch-failed"),
                                 (code, said.get("storeRead", {}).get("refusal")), verb)

    def test_the_portal_says_a_refused_background_fetch_until_one_answers(self):
        path = self._repo("a")
        GitBackend(path).write_artifact(None, "x", "seed")
        git_mod._STORES.clear()
        store, _ = store_loan.open_store(path)
        store.fetch_on_read = False
        portal = Portal(path, "t", store=store, lender=store_loan)
        self.addCleanup(store_loan._ANSWERS.clear)

        def said():
            return ("storeRead" in portal.shell(),
                    "storeRead" in store_loan.verb(path, ["rank"])[1])
        store.refresh_remote()
        self.assertEqual((False, False), said())
        os.rename(self.remote, self.remote + ".gone")
        store.refresh_remote()
        self.assertEqual((True, True), said())
        os.rename(self.remote + ".gone", self.remote)
        store.refresh_remote()
        self.assertEqual((False, False), said())

    def _lose(self, path: str, what: str) -> str:
        sha = store._sh(path, "rev-parse", f"refs/remotes/origin/quenching:{what}").strip()
        os.remove(os.path.join(path, ".git", "objects", sha[:2], sha[2:]))
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        return sha

    def test_an_unreadable_element_stays_said_after_a_background_fetch(self):
        path = self._repo("a")
        _set(GitBackend(path), due="2027-01-01")
        self._lose(path, PATH)
        backend, _ = open_git_backend(path)
        backend.fetch_on_read = False
        load_config(path)
        before = backend.index_signature()
        backend.refresh_remote()
        self.assertEqual("sp-git-object-missing", backend.read_notice()["refusal"])
        self.assertEqual(before[-1], backend.index_signature()[-1])
        # what the person runs is noticed by the next background refresh
        store._sh(path, "fetch", "--quiet", "--refetch", "origin", "quenching")
        backend.refresh_remote()
        self.assertIsNone(backend.read_notice())

    def _cli(self, path: str, *argv):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        with contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()), \
                mock.patch("sys.stdin", io.StringIO()):     # `new` reads a body from stdin
            code = cli.main(["--root", path, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def test_a_missing_object_or_tree_names_the_command_that_recovers_it(self):
        path = self._repo("a")
        _set(GitBackend(path), due="2027-01-01")
        for what in (PATH, "specs/artifacts"):
            with self.subTest(what=what):
                sha = self._lose(path, what)
                _, said = self._cli(path, "milestones")
                message = said["storeRead"]["message"]
                command = re.search(r"`git (fetch [^`]+)`", message).group(1)
                store._sh(path, *command.split())                  # as printed
                _, said = self._cli(path, "milestones")
                self.assertNotIn("storeRead", said, sha)
                self.assertEqual(["r1"], [m["id"] for m in said["milestones"]])

    def _said_by_an_old_git(self, sync: bool) -> tuple[str, str]:
        path = self._repo("a")
        _set(GitBackend(path), due="2027-01-01", sync=sync)
        if sync:
            self._lose(path, PATH)
        else:
            sha = store._sh(path, "rev-parse", f"{GitBackend(path).pending_ref}:{PATH}").strip()
            os.remove(os.path.join(path, ".git", "objects", sha[:2], sha[2:]))
            git_mod._STORES.clear()
            backends_mod._BACKEND_CACHE.clear()
        real = GitBackend._git

        def old(backend, *argv, **kw):
            if argv == ("version",):
                return 0, b"git version 2.30.2\n", ""
            return real(backend, *argv, **kw)
        with mock.patch.object(GitBackend, "_git", old):
            return GitBackend(path)._recovery(), GitBackend(path).pending_ref

    def test_a_git_without_refetch_is_sent_to_a_new_clone(self):
        message, _ = self._said_by_an_old_git(sync=True)
        self.assertIn("clone the repository again", message)
        self.assertNotIn("git fetch --refetch origin", message)
        self.assertNotIn("cq specs push", message)          # nothing is held: nothing to send

    def test_a_git_without_refetch_keeps_the_clone_that_holds_a_write(self):
        message, ref = self._said_by_an_old_git(sync=False)
        self.assertLess(message.index("`cq specs push`"), message.index("clone the repository"))
        for why in ("rejected", "offline", "tree is missing"):
            self.assertIn(why, message)
        self.assertIn(f"keep this clone: the unsent write is held in `{ref}`", message)

    def test_a_refused_push_shows_no_token_the_remote_said(self):
        path = self._repo("a")
        _set(GitBackend(path), due="2027-01-01", sync=False)
        token = "ghp_" + "a1B2" * 9
        hook = os.path.join(self.remote, "hooks", "pre-receive")
        with open(hook, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f"#!/bin/sh\necho 'used {token}' >&2\n"
                     f"echo 'Authorization: Bearer {token}' >&2\nexit 1\n")
        os.chmod(hook, 0o755)
        code, said = self._cli(path, "push")
        self.assertEqual((2, "sp-git-push-failed"), (code, said["code"]))
        self.assertIn("used ***", said["message"])
        self.assertIn("Authorization: Bearer ***", said["message"])
        self.assertNotIn(token, json.dumps(said))

    def test_no_message_contradicts_the_notice_of_an_unreadable_milestone(self):
        path = self._repo("a")
        self._cli(path, "new", "one", "--title", "One")
        _set(GitBackend(path), due="2027-01-01")
        self._cli(path, "milestone", "1", "r1")
        self._cli(path, "service", "1", "fixed-date")
        self._cli(path, "push")
        self._lose(path, PATH)
        code, said = self._cli(path, "forecast", "--milestone", "r1")
        self.assertEqual((2, "sp-unknown-milestone"), (code, said["code"]))
        self.assertIn("none of the milestones read", said["message"])
        _, said = self._cli(path, "forecast", "--milestone", "never-existed")
        self.assertIn("whether it exists is unknown", said["message"])
        self.assertNotIn("may exist", said["message"])
        _, said = self._cli(path, "rank")
        row = said["specs"][0]
        self.assertEqual("milestone-unread", row["service"]["dueReason"])
        self.assertIn("due unknown", row["reason"])
        self.assertNotIn("no due", row["reason"])
        _, said = self._cli(path, "doctor")
        found = {f["code"]: f for f in said["findings"]}
        self.assertIn("git fetch --refetch origin quenching",
                      found["sp-store-read-refused"]["remedy"])
        self.assertIn("unknown", found["sp-fixed-date-no-due"]["message"])

    def test_no_error_of_the_store_shows_the_home_directory(self):
        path = self._repo("a")
        _set(GitBackend(path), due="2027-01-01")
        os.rename(self.remote, self.remote + ".gone")
        home = {"HOME": self.tmp, "USERPROFILE": self.tmp}
        for verb in (["validate"], ["activity"], ["schedule"], ["artifact", "list"], ["list"]):
            for flags in ([], ["--json"]):
                git_mod._STORES.clear()
                cold = tempfile.mkdtemp(dir=self.tmp)       # a fresh cache: the verb fetches
                for name in os.listdir(os.path.join(path, ".git")):     # and no stamp of the clone
                    if name.startswith("quenching-specs-fetched-"):
                        os.unlink(os.path.join(path, ".git", name))
                with mock.patch.dict(os.environ, {**home, "XDG_CACHE_HOME": cold}), \
                        contextlib.redirect_stdout(io.StringIO()) as out, \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    cli.main(["--root", path, *verb, *flags])
                said = out.getvalue() + err.getvalue()
                self.assertNotIn(self.tmp, said, (verb, flags))
                # a verb that fetched already may answer from the local ref, with no error
                if "could not" in said or verb in (["validate"], ["list"]):
                    self.assertIn("~", said, (verb, flags))

    def test_an_element_missing_from_the_clone_leaves_the_others_and_is_not_written(self):
        path = self._repo("a")
        _set(GitBackend(path), due="2027-01-01")
        _set(GitBackend(path), ident="r2", due="2027-02-02")
        blob = store._sh(path, "rev-parse", f"refs/remotes/origin/quenching:{PATH}").strip()
        os.remove(os.path.join(path, ".git", "objects", blob[:2], blob[2:]))
        git_mod._STORES.clear()

        def ask(*argv):
            with contextlib.redirect_stdout(io.StringIO()) as out, \
                    contextlib.redirect_stderr(io.StringIO()):
                code = cli.main(["--root", path, *argv, "--json"])
            return code, json.loads(out.getvalue())
        code, said = ask("milestones")
        self.assertEqual((0, ["r2"]), (code, [m["id"] for m in said["milestones"]]))
        self.assertEqual("sp-git-object-missing", said["storeRead"]["refusal"])
        for part in ("`r1`", "git fetch --refetch origin quenching"):
            self.assertIn(part, said["storeRead"]["message"])
        tip = self.remote_tip()
        for argv in (["milestones", "r1"], ["milestone-set", "r1", "--due", "2027-03-03"],
                     ["milestone-set", "r1", "--remove"]):
            code, said = ask(*argv)
            self.assertEqual(2, code, argv)
            self.assertNotIn("declare it", said["message"], argv)
        self.assertEqual(tip, self.remote_tip())
        code, said = ask("milestone-set", "r2", "--due", "2027-04-04")
        self.assertEqual((0, "2027-04-04"), (code, said["milestone"]["due"]))
        self.assertEqual(blob, store._sh(self.remote, "rev-parse", f"quenching:{PATH}").strip())
        with self.assertRaises(BackendRefusal):       # whole-set readers (`migrate`) stay strict
            GitBackend(path).list_elements("milestone")

    def test_an_unreadable_element_is_reported_and_not_read(self):
        path = self._repo("a")
        GitBackend(path).write_artifact(None, "x", "seed")
        GitBackend(path)._store(lambda view: ({PATH: "not json"}, None), "hand edit")
        cfg = load_config(path)
        self.assertEqual(([], ["sp-element-unreadable"]),
                         (cfg["milestones"], [i["code"] for i in cfg["planIssues"]]))
        _, said = self._cli(path, "forecast", "--milestone", "r1")
        self.assertIn("no JSON object", said["message"])
        self.assertNotIn("storeRead", said["message"])

    def test_the_move_to_a_tracker_carries_the_milestones_into_the_configuration(self):
        backend = GitBackend(self.clone("a"))
        _set(backend, due="2027-05-05")

        class Empty(MemoryBackend):
            pass
        report = migrate_to_github(backend, Empty(), write=False)
        self.assertEqual(["r1"], [m["id"] for m in report["configChange"]["specs"]["milestones"]])

    def test_the_move_to_git_does_not_copy_back_a_milestone_held_as_an_element(self):
        target = GitBackend(self.clone("a"))
        _set(target, due="2027-05-05")
        source = MemoryBackend()
        source.create_spec("plans", "---\ntitle: One\n---\n\n## Problem\n\np\n")
        report = migrate(source, target,
                         {"milestones": [{"id": "r1"}, {"id": "r2"}]}, write=False)
        self.assertEqual([{"id": "r2"}], report["branchConfig"]["milestones"])


if __name__ == "__main__":
    unittest.main()
