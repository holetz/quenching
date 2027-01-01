"""Projects (`quenching.specs.projects`): the element's rules, the join of the link lists, the
scope, and the verbs over a temporary git store. Every project here is invented."""

import io
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_backends as canonical
import test_specs_git_backend as store
import test_specs_okrs as okrs
from quenching.specs import backends as backends_mod
from quenching.specs import contract, elements, projects, roles
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.cli import build_parser
from quenching.specs.commands.migrate import migrate
from _bare_store import BareStore


def _write(backend, sync=True, ident="p1", **changes):
    def change(current, specs):
        element, _ = elements.revise(current or {"id": ident}, changes, at="t", actor="ana",
                                     agent=False)
        return element, None
    backend.update_element("project", ident, change, sync=sync)


class Rules(unittest.TestCase):
    def test_a_project_needs_a_name_and_a_known_state(self):
        missing, wrong = projects.problems({"state": "closed", "specs": "3", "goal": "a@b.co"})
        self.assertEqual(["name"], missing)
        self.assertEqual(3, len(wrong), wrong)
        self.assertEqual(([], []), projects.problems({"name": "n", "state": "paused"}))

    def test_a_link_list_is_read_as_ids_and_anything_else_as_none(self):
        self.assertEqual(["3", "4"], projects.links({"specs": [3, "#4", "3", None, {}]}, "specs"))
        self.assertEqual([], projects.links({"specs": "3"}, "specs"))

    def test_two_writers_of_one_link_list_keep_what_either_added_and_removed(self):
        base = {"id": "p1", "specs": ["1", "2"]}
        merged, conflicts = elements.merge(base, {"id": "p1", "specs": ["2", "3"]},
                                           {"id": "p1", "specs": ["1", "2", "4"]})
        self.assertEqual((["2", "4", "3"], []), (merged["specs"], conflicts))
        merged, _ = elements.merge(None, {"id": "p1", "epics": ["1"]},
                                   {"id": "p1", "epics": ["2"]})
        self.assertEqual(["2", "1"], merged["epics"])


class Store(store.GitStoreFixture):
    def test_pending_creations_of_one_project_keep_the_links_of_both(self):
        a, b = GitBackend(self.clone("a")), GitBackend(self.clone("b"))
        b.refresh_remote()
        _write(a, sync=False, name="local", specs=["1"])
        _write(b, name="remoto", specs=["2"])
        a.push()
        element = GitBackend(self.clone("c")).list_elements("project")[0][0]
        self.assertEqual(("local", ["2", "1"]), (element["name"], element["specs"]))
        self.assertEqual({"local", "remoto"},
                         {r["to"] for r in element["history"] if r["field"] == "name"})

    def test_the_move_to_git_does_not_copy_back_a_project_held_as_an_element(self):
        target = GitBackend(self.clone("a"))
        _write(target, name="Portal")
        source = MemoryBackend()
        source.create_spec("plans", "---\ntitle: One\n---\n\n## Problem\n\np\n")
        report = migrate(source, target, {"projects": [{"id": "p1"}, {"id": "p2"}]},
                         write=False)
        self.assertEqual([{"id": "p2"}], report["branchConfig"]["projects"])


def _named(name):
    def change(current, specs):
        element, _ = elements.revise(current or {"id": "p1"}, {"name": name}, at="t",
                                     actor="ana", agent=False)
        return element, None
    return change


class Batch(store.GitStoreFixture):
    """`write_batch`: spec documents and projects in one commit, all or nothing (spec 2794)."""

    def setUp(self):
        super().setUp()
        self.backend = GitBackend(self.clone("a"))
        self.backend.create_spec("plans", canonical._case_doc("One"))
        self.backend.push()

    def mark(self, text: str) -> str:
        return text.replace("# One", "# One\n\nbatched")

    def test_one_commit_holds_the_specs_and_the_projects(self):
        with mock.patch.object(GitBackend, "_push", autospec=True,
                               side_effect=GitBackend._push) as push:
            self.backend.write_batch({1: self.mark}, {"p1": _named("Portal")}, "place")
        self.assertEqual(1, push.call_count)
        self.assertIn("batched", self.remote_file("specs/1.md"))
        self.assertEqual(["p1"], [p["id"] for p in
                                  GitBackend(self.clone("b")).list_elements("project")[0]])

    def test_a_lost_race_is_run_again_over_the_newer_view(self):
        other = GitBackend(self.clone("b"))
        real, won = GitBackend._push, []

        def race(this, lease, commit):
            if this is self.backend and not won:
                won.append(True)
                info, _ = other.read_spec(1)
                other.write_spec(info, info["text"] + "\nfrom the winner\n")
                other.push()
            return real(this, lease, commit)

        with mock.patch.object(GitBackend, "_push", race):
            self.backend.write_batch({1: self.mark}, {"p1": _named("Portal")}, "place")
        text = self.remote_file("specs/1.md")
        self.assertIn("batched", text)
        self.assertIn("from the winner", text)

    def test_one_bad_row_writes_nothing(self):
        def refuse(current, specs):
            raise BackendRefusal({"code": "sp-unknown-project"})

        tip = self.remote_tip()
        for documents, projects_ in (({1: self.mark, 99: self.mark}, {}),
                                     ({1: self.mark}, {"p1": refuse})):
            with self.assertRaises(BackendRefusal):
                self.backend.write_batch(documents, projects_, "place")
        self.assertEqual((tip, None), (self.remote_tip(), self.backend._pending()))


class VerbFixture(okrs.VerbFixture):
    def fresh(self, *argv, root=None):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        return self.cli(*argv, root=root)

    def spec(self, name: str) -> str:
        with mock.patch("sys.stdin", io.StringIO("")):     # `new` reads a body from stdin
            code, said = self.cli("new", name)
        self.assertEqual(0, code, said)
        return str(said["id"])

    def ids(self, *argv) -> list[str]:
        code, said = self.cli(*argv)
        self.assertEqual(0, code, said)
        return sorted((str(s["id"]) for s in said["specs"]), key=int)

    def shown(self, ident: str = "p1") -> dict:
        code, said = self.cli("projects", ident, "--contract", "management/v1")
        self.assertEqual(0, code, said)
        self.assertEqual([], contract.validate(said, "projectDetail"), said)
        return said


class Scope(VerbFixture):
    def test_epic_milestone_and_loose_spec_reach_their_stories_once_each_with_why(self):
        epic, inside, dated, loose = (self.spec(n) for n in ("epico", "dentro", "datada", "solta"))
        for argv in (["level", epic, "epic"], ["link", "add", epic, inside],
                     ["milestone-set", "m1", "--name", "Marco"], ["milestone", dated, "m1"],
                     ["milestone", inside, "m1"]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        code, said = self.cli("project-set", "p1", "--name", "Portal", "--add", f"{epic},{loose}",
                              "--add-milestones", "m1")
        self.assertEqual((0, [epic], [loose]),
                         (code, said["project"]["epics"], said["project"]["specs"]), said)
        view = self.shown()
        self.assertEqual({epic: ("direct", ""), inside: ("epic", int(epic) and epic),
                          dated: ("milestone", "m1"), loose: ("direct", "")},
                         {str(r["id"]): (r["via"], str(r["because"])) for r in view["specs"]})
        self.assertEqual((3, {"epic": 1, "milestone": 1, "direct": 1}),
                         (view["totals"]["total"], view["reasons"]))
        later = self.spec("depois")
        self.assertEqual(0, self.cli("link", "add", epic, later)[0])
        self.assertIn(later, [str(r["id"]) for r in self.shown()["specs"]])

        everything = sorted([epic, inside, dated, loose, later], key=int)
        self.assertEqual(everything, self.ids("list", "--project", "p1"))
        self.assertEqual(everything, self.ids("rank", "--project", "p1"))
        _, forecast = self.cli("forecast", "--project", "p1")
        self.assertEqual(sorted([inside, dated, loose, later]),
                         sorted(str(i) for i in forecast["target"]["specs"]), forecast)

    def test_the_effort_total_counts_each_story_once_and_matches_its_rows(self):
        epic, one, two = (self.spec(n) for n in ("epico", "um", "dois"))
        for argv in (["level", epic, "epic"], ["link", "add", epic, one],
                     ["milestone-set", "m1", "--name", "Marco"], ["milestone", one, "m1"],
                     ["effort", one, "--decide", "5", "--review", "15", "--act", "0",
                      "--agent", "40", "--why", "conta", "--by", "human-in-context"],
                     ["project-set", "p1", "--name", "Portal", "--add", f"{epic},{one},{two}",
                      "--add-milestones", "m1"]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        view = self.shown()
        total = view["effort"]
        stories = [r["effort"] for r in view["specs"] if r["story"]]
        self.assertEqual((2, 2), (total["specs"], len(stories)))
        for side in ("agent", "human"):
            held = [r[side] for r in stories if r[side] is not None]
            self.assertEqual((sum(held), 1), (total[side]["minutes"], total[side]["noBasis"]))
        code, said = self.cli("milestones", "m1")
        self.assertEqual((1, 40, 20), (said["effort"]["specs"],
                                       said["effort"]["agent"]["minutes"],
                                       said["effort"]["human"]["minutes"]), said)
        code, said = self.cli("status", "--epic", epic, "--effort")
        self.assertEqual((1, 40, 20), (said["effort"]["specs"],
                                       said["effort"]["agent"]["minutes"],
                                       said["effort"]["human"]["minutes"]), said)

    def test_the_contract_describes_the_total_of_an_epic(self):
        epic, one = self.spec("epico"), self.spec("um")
        for argv in (["level", epic, "epic"], ["link", "add", epic, one]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        code, said = self.cli("status", "--epic", epic, "--effort", "--contract", "management/v1")
        self.assertEqual((0, "epic", []), (code, said["kind"], contract.validate(said, "epic")))
        defs = contract.load_contract("management/v1")["$defs"]
        self.assertIn("effort", defs["epic"]["properties"])
        self.assertNotIn("effort", defs["taskCount"]["properties"])
        self.assertNotEqual([], contract.validate({**said, "effort": 3}, "epic"))

    def test_the_total_of_an_epic_reads_the_store_once(self):
        epic, one = self.spec("epico"), self.spec("um")
        for argv in (["level", epic, "epic"], ["link", "add", epic, one]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        batches = []
        real = git_mod.GitBackend.read_specs

        def read_specs(backend, ids):
            batches.append(len(ids))
            return real(backend, ids)

        with mock.patch.object(git_mod.GitBackend, "read_specs", read_specs):
            code, said = self.cli("status", "--epic", epic, "--effort")
        self.assertEqual((0, 1, 1), (code, said["effort"]["specs"], len(batches)), batches)

    def fixed(self, ident: str, agent: int):
        self.assertEqual(0, self.cli("effort", ident, "--agent", str(agent), "--why", "conta",
                                     "--by", "human-in-context")[0])

    def test_the_total_leaves_the_abandoned_out_and_counts_the_moved_and_the_twice_listed_once(self):
        epic, old, one, two, moved, twice, gone = (self.spec(n) for n in (
            "epico", "[feature] antiga", "[feature] um", "[feature] dois", "movida",
            "repetida", "desistida"))
        for argv in (["level", epic, "epic"], ["link", "add", epic, old],
                     ["link", "add", epic, one], ["link", "add", epic, two],
                     ["link", "add", old, moved], ["link", "add", one, moved],
                     ["link", "add", one, twice], ["link", "add", two, twice],
                     ["link", "add", two, gone],
                     ["project-set", "p1", "--name", "Portal", "--add", epic]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        for ident, minutes in ((moved, 10), (twice, 20), (gone, 400)):
            self.fixed(ident, minutes)
        for ident in (old, gone):
            for heading in ("Problem", "Outcome"):
                failed, said = self.mcp("specs_write", "section_write", spec=ident,
                                        heading=heading, body="Não vai ser feita.")
                self.assertFalse(failed, said)
            code, said = self.cli("promote", ident, "--outcome", "abandoned", "--to", "archive")
            self.assertEqual(0, code, said)
        total = self.shown()["effort"]
        self.assertEqual((2, 30, 0), (total["specs"], total["agent"]["minutes"],
                                      total["agent"]["noBasis"]), total)
        _, said = self.cli("status", "--epic", epic, "--effort")
        self.assertEqual(total, said["effort"])

    def test_a_member_of_another_repository_is_said_by_the_project_and_its_forecast(self):
        epic, one = self.spec("epico"), self.spec("um")
        for argv in (["level", epic, "epic"], ["link", "add", epic, one],
                     ["project-set", "p1", "--name", "n", "--add", epic]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        backend = GitBackend(self.path)
        info = backend.read_spec(int(epic))[0]
        backend.write_spec(info, info["text"].replace(
            "\n## Tasks\n", "\n## Tasks\n\n- [ ] S9 longe — spec: outro/repo#7\n", 1))
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        _, by_epic = self.cli("forecast", "--epic", epic)
        _, by_project = self.cli("forecast", "--project", "p1")
        self.assertEqual((["outro/repo#7"],) * 3,
                         (by_epic["target"]["foreign"], by_project["target"]["foreign"],
                          self.shown()["foreign"]))
        self.assertEqual(1, self.shown()["totals"]["total"])
        self.assertEqual([epic, one], self.ids("list", "--project", "p1"))

    def test_the_total_of_an_epic_is_the_same_in_the_project_and_in_the_forecast(self):
        epic, one, two, needed = (self.spec(n) for n in ("epico", "um", "dois", "preciso"))
        for argv in (["level", epic, "epic"], ["link", "add", epic, one],
                     ["link", "add", epic, two], ["depends", two, "--add", needed],
                     ["project-set", "p1", "--name", "n", "--add", epic]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        _, forecast = self.cli("forecast", "--epic", epic)
        self.assertEqual((3, 3), (self.shown()["totals"]["remaining"],
                                  forecast["target"]["items"]), forecast)

    def test_an_abandoned_spec_leaves_the_counts(self):
        one = self.spec("um")
        document = canonical._case_doc("Abandonada").replace(
            "\n---\n", "\noutcome: abandoned\n---\n", 1)
        held = GitBackend(self.path)
        held.create_spec("archive", document)
        held.push()
        gone = next(str(s["id"]) for s in held.list_specs("archive"))
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        code, said = self.cli("project-set", "p1", "--name", "n", "--add", f"{one},{gone}")
        self.assertEqual(0, code, said)
        self.assertEqual((1, [one]), (self.shown()["totals"]["total"],
                                      [str(r["id"]) for r in self.shown()["specs"]]))

    def test_a_store_with_projects_and_no_milestone_answers(self):
        one = self.spec("um")
        self.spec("outra")
        self.cli("project-set", "p1", "--name", "n", "--add", one)
        self.assertEqual([one], self.ids("rank", "--project", "p1"))
        self.assertEqual([one], self.ids("list", "--project", "p1", "--full"))

    def test_a_project_changes_nothing_of_the_queue_and_costs_no_scope(self):
        self.spec("um")
        self.spec("dois")
        _, before = self.cli("rank")
        self.cli("project-set", "p1", "--name", "n", "--add", "1")
        with mock.patch("quenching.specs.milestone_scope.read_infos",
                        side_effect=AssertionError("a queue with no milestone reads no scope")):
            _, after = self.cli("rank")
        self.assertEqual(before["specs"], after["specs"])

    def test_an_unknown_project_is_refused_never_answered_empty(self):
        for argv in (["list", "--project", "no"], ["rank", "--project", "no"],
                     ["forecast", "--project", "no"], ["projects", "no"]):
            code, said = self.cli(*argv)
            self.assertEqual((2, "sp-unknown-project"), (code, said["code"]), argv)


class Verbs(VerbFixture):
    def test_the_mcp_takes_its_arguments_as_strings(self):
        one, two = self.spec("um"), self.spec("dois")
        failed, said = self.mcp("specs_write", "project_set", project="p1", name="n",
                                add=json.dumps([one, two]))
        self.assertFalse(failed, said)
        failed, said = self.mcp("specs_write", "project_set", project="p1",
                                remove=json.dumps([two]))
        self.assertFalse(failed, said)
        self.assertEqual([one], said["project"]["specs"], said)
        for verb, args in (("projects", {"project": "p1"}), ("rank", {"project": "p1"}),
                           ("list", {"project": "p1"}), ("forecast", {"project": "p1"})):
            failed, said = self.mcp("specs_read", verb, **args)
            self.assertFalse(failed, (verb, said))

    def test_what_is_wrong_is_refused_and_nothing_is_written(self):
        self.cli("project-set", "p1", "--name", "n")
        tip = self.remote_tip()
        for argv, code in ((["p2"], None), (["p1", "--add", "999"], "sp-not-found"),
                           (["p1", "--add-milestones", "x"], "sp-unknown-milestone"),
                           (["p1", "--goal", "ana@exemplo.co"], "sp-project-invalid"),
                           (["p1", "--text", "ana@exemplo.co"], "sp-project-invalid"),
                           (["p1", "--name", ""], "sp-project-invalid"),
                           (["p3", "--goal", "g"], "sp-project-invalid")):
            status, said = self.cli("project-set", *argv)
            self.assertEqual((2, code or "sp-unknown-project"), (status, said["code"]), argv)
        self.assertEqual(tip, self.remote_tip())

    def test_a_store_that_is_not_git_refuses_the_write_and_says_why(self):
        path = self._repo("b", {}, backend="github")
        with mock.patch("quenching.specs.commands.projects.open_backend",
                        return_value=(BareStore(), None)):
            code, said = self.cli("project-set", "p1", "--name", "n", root=path)
        self.assertEqual((2, "sp-element-unsupported"), (code, said["code"]), said)
        self.assertIn("git store", said["message"])

    def test_the_same_project_created_in_two_clones_loses_nothing_in_silence(self):
        other = self._repo("b", {})
        self.cli("projects")                                # `a` holds a view with no project
        _write(GitBackend(other), name="de b", specs=["7"])
        one = self.spec("um")
        code, said = self.cli("project-set", "p1", "--name", "de a", "--add", one)
        self.assertEqual((0, False, "de b"), (code, said["created"], said["replaced"]["name"]),
                         said)
        self.assertEqual(["7", one], said["project"]["specs"])
        self.assertIn("de b", [r["to"] for r in said["project"]["history"]
                               if r["field"] == "name"])

    def test_entries_dropped_by_a_write_are_discarded_with_their_history(self):
        self.cli("project-set", "p1", "--name", "do elemento")
        old = {"at": "2020-01-01T00:00:00Z", "field": "name", "from": None, "to": "velho"}
        GitBackend(self.path).update_config(lambda specs: {**specs, "projects": [
            {"id": "p1", "name": "um", "history": [old]}, {"id": "p1", "name": "dois"}]})
        _, doctor = self.fresh("doctor")
        self.assertIn("sp-project-duplicate-id", [f["code"] for f in doctor["findings"]])
        code, said = self.fresh("project-set", "p1", "--state", "paused")
        self.assertEqual((0, ["um", "dois"]), (code, said["discarded"]["name"]), said)
        self.assertIn(old, said["project"]["history"])
        self.assertEqual([], GitBackend(self.path).read_config()["projects"])

    def test_a_declaration_that_is_no_list_is_kept_and_said(self):
        GitBackend(self.path).update_config(lambda specs: {**specs, "projects": "mine"})
        code, said = self.fresh("project-set", "p1", "--name", "n")
        self.assertEqual(0, code, said)
        self.assertIn("`specs.projects`", said["declared"])
        self.assertEqual("mine", GitBackend(self.path).read_config()["projects"])

    def test_a_read_that_failed_is_told_through_store_read(self):
        path = self._repo("c", {})
        self.cli("project-set", "p1", "--name", "n")
        os.rename(self.remote, self.remote + ".gone")
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": os.path.join(self.tmp, "cold")}):
            code, said = self.cli("projects", root=path)
            self.assertEqual((0, 0, "sp-git-fetch-failed"),
                             (code, said["count"], said["storeRead"]["refusal"]), said)
            code, said = self.cli("projects", "p1", root=path)
            self.assertIn("could not be read", said["message"])

    def test_one_unreadable_project_is_named_the_others_answered_and_not_written_over(self):
        self.cli("project-set", "p1", "--name", "um")
        self.cli("project-set", "p2", "--name", "dois")
        sha = store._sh(self.path, "rev-parse", "refs/remotes/origin/quenching:"
                        + elements.element_path("project", "p1")).strip()
        os.remove(os.path.join(self.path, ".git", "objects", sha[:2], sha[2:]))
        code, said = self.fresh("projects")
        self.assertEqual((0, ["p2"]), (code, [p["id"] for p in said["projects"]]), said)
        self.assertIn("`p1`", said["storeRead"]["message"])
        tip = self.remote_tip()
        for argv in (["projects", "p1"], ["project-set", "p1", "--name", "outro"],
                     ["rank", "--project", "p1"]):
            self.assertEqual(2, self.fresh(*argv)[0], argv)
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual(0, self.fresh("project-set", "p2", "--state", "done")[0])

    def test_a_project_that_is_no_object_is_named_and_not_written_over(self):
        path = elements.element_path("project", "p1")
        GitBackend(self.path)._store(lambda view: ({path: "not json"}, None), "hand edit")
        _, said = self.fresh("projects")
        self.assertEqual((["p1"], []), (said["unreadable"], said["projects"]), said)
        code, said = self.fresh("project-set", "p1", "--name", "n")
        self.assertEqual((2, "sp-element-unreadable"), (code, said["code"]), said)

    def test_the_read_only_lock_refuses_before_acting(self):
        self.cli("project-set", "p1", "--name", "um")
        tip = self.remote_tip()
        with mock.patch.dict(os.environ, {"QUENCHING_SPECS_READ_ONLY": "1"}):
            code, said = self.fresh("project-set", "p1", "--name", "outro")
        self.assertEqual((2, "sp-read-only", tip), (code, said["code"], self.remote_tip()), said)

    def test_an_unread_role_policy_refuses_the_write(self):
        self.cli("project-set", "p1", "--name", "um")
        GitBackend(self.path).write_config({"rolePolicy": {"mode": "enforce"}})
        GitBackend(self.path).push()
        tip = self.remote_tip()
        blob = store._sh(self.path, "rev-parse",
                         "refs/remotes/origin/quenching:quenching.json").strip()
        os.remove(os.path.join(self.path, ".git", "objects", blob[:2], blob[2:]))
        code, said = self.fresh("project-set", "p1", "--name", "outro")
        self.assertEqual((2, "sp-role-policy-unread", tip),
                         (code, said["code"], self.remote_tip()), said)


class Expected(VerbFixture):
    """`--expect` and `--remove-project` (spec 3255)."""

    def held(self, ident: str = "p1") -> dict:
        return self.fresh("projects", ident)[1]["project"]

    def seen(self, **fields) -> str:
        return json.dumps({"name": "um", "goal": None, "owner": None, "state": "active", **fields})

    def test_a_write_over_a_value_that_moved_writes_nothing_and_answers_the_current_one(self):
        self.cli("project-set", "p1", "--name", "um")
        self.assertEqual(0, self.fresh("project-set", "p1", "--goal", "g", "--expect", self.seen())[0])
        tip = self.remote_tip()
        for expect, moved in ((self.seen(), ["goal"]), (self.seen(name="outro", goal="g"), ["name"]),
                              (self.seen(goal="g", state="done"), ["state"]),
                              (self.seen(goal="g", owner="ana"), ["owner"])):
            code, said = self.fresh("project-set", "p1", "--name", "novo", "--expect", expect)
            self.assertEqual((2, "sp-project-changed", moved), (code, said["code"], said["changed"]), said)
            self.assertEqual(("um", "g", "active"), tuple(said["current"][k] for k in ("name", "goal", "state")))
        self.assertEqual(tip, self.remote_tip())

    def test_the_comparison_runs_again_after_a_lost_push(self):
        self.cli("project-set", "p1", "--name", "um")
        other = self._repo("b", {})
        _write(GitBackend(other), name="de outro clone")
        with mock.patch("quenching.specs.commands.projects.fetch_first"):     # this clone stays behind
            code, said = self.cli("project-set", "p1", "--name", "meu", "--expect", self.seen())
        self.assertEqual((2, "sp-project-changed"), (code, said["code"]), said)
        self.assertEqual("de outro clone", self.held()["name"])

    def test_a_creation_of_an_id_in_use_is_refused_and_edits_nothing(self):
        self.assertEqual(0, self.cli("project-set", "p1", "--name", "um", "--expect", "none")[0])
        tip = self.remote_tip()
        code, said = self.fresh("project-set", "p1", "--name", "dois", "--expect", "none")
        self.assertEqual((2, "sp-project-exists", "um"), (code, said["code"], said["name"]), said)
        self.assertEqual(tip, self.remote_tip())
        other = self._repo("c", {})
        _write(GitBackend(other), ident="p2", name="de outro")
        with mock.patch("quenching.specs.commands.projects.fetch_first"):
            code, said = self.cli("project-set", "p2", "--name", "meu", "--expect", "none")
        self.assertEqual((2, "sp-project-exists"), (code, said["code"]), said)

    def test_expect_exists_writes_over_any_value_and_never_creates(self):
        spec = self.spec("um")
        tip = self.remote_tip()
        code, said = self.fresh("project-set", "p9", "--name", "n", "--expect", "exists")
        self.assertEqual((2, "sp-unknown-project"), (code, said["code"]), said)
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual(0, self.cli("project-set", "p1", "--name", "um")[0])
        self.assertEqual(0, self.fresh("project-set", "p1", "--add", spec, "--expect", "exists")[0])

    def test_a_bad_or_lonely_expect_is_refused(self):
        self.cli("project-set", "p1", "--name", "um")
        for argv, code in ((["p1", "--expect", "none"], "sp-scope-conflict"),
                           (["p1", "--name", "n", "--expect", "[]"], "sp-project-invalid"),
                           (["p1", "--name", "n", "--expect", '{"text": "t"}'], "sp-project-invalid"),
                           (["p9", "--name", "n", "--expect", self.seen()], "sp-unknown-project"),
                           (["p1", "--remove-project", "--name", "n"], "sp-scope-conflict"),
                           (["p9", "--remove-project"], "sp-unknown-project")):
            status, said = self.fresh("project-set", *argv)
            self.assertEqual((2, code), (status, said["code"]), (argv, said))

    def test_a_project_is_removed_only_while_nothing_links_it(self):
        spec, epic = self.spec("um"), self.spec("epico")
        for argv in (["level", epic, "epic"], ["milestone-set", "m1", "--name", "M"],
                     ["project-set", "p1", "--name", "um", "--add", f"{spec},{epic}", "--add-milestones", "m1"],
                     ["step-set", "s1", "--name", "Passo", "--add-projects", "p1"]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        tip = self.remote_tip()
        code, said = self.fresh("project-set", "p1", "--remove-project")
        self.assertEqual((2, "sp-project-linked"), (code, said["code"]), said)
        self.assertEqual({"epics": [epic], "milestones": ["m1"], "specs": [spec], "steps": ["s1"]}, said["linked"])
        self.assertIn("`done` or `paused`", said["message"])
        self.assertEqual(tip, self.remote_tip())
        for argv in (["project-set", "p1", "--remove", f"{spec},{epic}", "--remove-milestones", "m1"],
                     ["step-set", "s1", "--add", spec], ["step-set", "s1", "--remove-projects", "p1"]):
            self.assertEqual(0, self.fresh(*argv)[0], argv)
        code, said = self.fresh("project-set", "p1", "--remove-project", "--expect", self.seen(name="velho"))
        self.assertEqual((2, "sp-project-changed"), (code, said["code"]), said)
        code, said = self.fresh("project-set", "p1", "--remove-project", "--expect", self.seen())
        self.assertEqual((0, "p1"), (code, said["removed"]), said)
        self.assertEqual([], self.fresh("projects")[1]["projects"])

    def test_a_link_made_by_another_clone_stops_the_removal(self):
        self.cli("project-set", "p1", "--name", "um")
        other = self._repo("b", {})
        _write(GitBackend(other), name="um", specs=["7"])
        with mock.patch("quenching.specs.commands.projects.fetch_first"):
            code, said = self.cli("project-set", "p1", "--remove-project")
        self.assertEqual((2, "sp-project-linked"), (code, said["code"]), said)

    def test_a_removal_takes_the_entry_of_the_configured_list_too(self):
        GitBackend(self.path).update_config(lambda specs: {**specs, "projects": [{"id": "p1", "name": "um"}]})
        code, said = self.fresh("project-set", "p1", "--remove-project")
        self.assertEqual(0, code, said)
        self.assertEqual([], self.fresh("projects")[1]["projects"])

    def test_text_the_gate_refuses_is_not_written(self):
        tip = self.remote_tip()
        code, said = self.fresh("project-set", "p1", "--name", "n", "--goal",
                                "token ghp_" + "a1B2" * 9, "--expect", "none")
        self.assertEqual((2, "sp-leak", tip), (code, said["code"], self.remote_tip()), said)


class Place(VerbFixture):
    """`place --batch`: several specs to milestones and projects in one commit (spec 2794)."""

    def setUp(self):
        super().setUp()
        backends_mod._BACKEND_CACHE.clear()
        self.one, self.two = self.spec("um"), self.spec("dois")
        for argv in (["milestone-set", "m1", "--name", "Um"],
                     ["milestone-set", "m2", "--name", "Dois"],
                     ["milestone", self.one, "m1"],
                     ["project-set", "p1", "--name", "Portal"]):
            self.assertEqual(0, self.cli(*argv)[0], argv)
        GitBackend(self.path).push()

    def place(self, *rows, **kw):
        return self.cli("place", "--batch", json.dumps(list(rows)), **kw)

    def milestones(self, ident):
        return self.fresh("milestone", ident)[1]["milestones"]

    def test_the_batch_links_all_of_it_in_one_commit(self):
        with mock.patch.object(GitBackend, "_push", autospec=True,
                               side_effect=GitBackend._push) as push:
            code, said = self.place({"spec": self.one, "milestones": ["m2"], "project": "p1"},
                                    {"spec": int(self.two), "milestones": "m1"})
        self.assertEqual((0, 2, 1), (code, said["count"], push.call_count), said)
        self.assertEqual(["m1", "m2"], self.milestones(self.one))
        self.assertEqual(["m1"], self.milestones(self.two))
        self.assertEqual([self.one], self.shown()["project"]["specs"])

    def test_one_bad_row_refuses_the_whole_batch_and_names_the_spec(self):
        tip = self.remote_tip()
        good = {"spec": self.two, "milestones": ["m1"], "project": "p1"}
        for row, code in (({"spec": "999", "milestones": ["m1"]}, "sp-not-found"),
                          ({"spec": self.one, "milestones": ["nope"]}, "sp-unknown-milestone"),
                          ({"spec": self.one, "project": "nope"}, "sp-unknown-project"),
                          ({"spec": self.one}, "sp-place-invalid"),
                          ({"spec": self.two, "milestones": ["m2"]}, "sp-place-invalid"),
                          ({"spec": self.one, "due": "2027-01-01"}, "sp-place-invalid")):
            status, said = self.place(good, row)
            self.assertEqual((2, code), (status, said["code"]), said)
            self.assertIn(str(row["spec"]), said["message"], said)
        for batch in ("[]", "{}", "not json"):
            status, said = self.cli("place", "--batch", batch)
            self.assertEqual((2, "sp-place-invalid"), (status, said["code"]), batch)
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual([], self.milestones(self.two))

    def test_an_archived_spec_refuses_the_batch(self):
        backend = GitBackend(self.path)
        backend.move_spec(backend.read_spec(int(self.two))[0], "archive")
        backend.push()
        status, said = self.place({"spec": self.one, "milestones": ["m2"]},
                                  {"spec": self.two, "milestones": ["m2"]})
        self.assertEqual((2, "sp-place-closed"), (status, said["code"]), said)
        self.assertEqual(["m1"], self.milestones(self.one))

    def test_a_milestone_removed_while_the_batch_is_sent_refuses_all_of_it(self):
        other = self.clone("winner")
        os.makedirs(os.path.join(other, ".agents"), exist_ok=True)
        with open(os.path.join(other, ".agents", "quenching.json"), "w") as handle:
            json.dump({"backend": "git"}, handle)
        real, won = GitBackend._push, []

        def race(this, lease, commit):
            if not won:
                won.append(True)
                git_mod._STORES.clear()
                backends_mod._BACKEND_CACHE.clear()
                self.assertEqual(0, self.cli("milestone-set", "m2", "--remove", root=other)[0])
            return real(this, lease, commit)

        with mock.patch.object(GitBackend, "_push", race):
            status, said = self.place({"spec": self.one, "milestones": ["m1"], "project": "p1"},
                                      {"spec": self.two, "milestones": ["m2"]})
        self.assertEqual((2, "sp-unknown-milestone"), (status, said["code"]), said)
        self.assertIn(f"spec {self.two}", said["message"])
        self.assertEqual([], self.milestones(self.two))
        self.assertEqual([], self.shown()["project"].get("specs") or [])

    def test_doctor_names_a_spec_linked_to_a_milestone_that_does_not_exist(self):
        backend = GitBackend(self.path)
        info, _ = backend.read_spec(int(self.two))
        backend.write_spec(info, info["text"].replace("---\n", "---\nmilestones: [gone]\n", 1))
        code, said = self.fresh("doctor")
        found = [f for f in said["findings"] if f["code"] == "sp-milestone-unknown"]
        self.assertEqual([("gone", self.two)], [(f["milestone"], str(f["spec"])) for f in found],
                         said)

    def test_a_milestone_another_clone_just_created_is_known_to_the_batch(self):
        other = self.clone("author")
        os.makedirs(os.path.join(other, ".agents"), exist_ok=True)
        with open(os.path.join(other, ".agents", "quenching.json"), "w") as handle:
            json.dump({"backend": "git"}, handle)
        self.shown()                       # this clone's view is now fresh enough to be reused
        with mock.patch.object(git_mod, "FETCH_TTL_S", 10 ** 9):
            git_mod._STORES.clear()
            self.assertEqual(0, self.fresh("milestone-set", "m9", "--name", "Nine", root=other)[0])
            status, said = self.place({"spec": self.one, "milestones": ["m9"]})
        self.assertEqual(0, status, said)

    def test_a_refused_push_leaves_neither_half(self):
        with mock.patch.object(GitBackend, "_push", return_value=(1, "fatal: unreachable")):
            status, said = self.place({"spec": self.two, "milestones": ["m1"], "project": "p1"})
        self.assertEqual(2, status, said)
        self.assertEqual([], self.milestones(self.two))
        self.assertEqual([], self.shown()["project"].get("specs") or [])

    def test_the_mcp_takes_the_batch_and_a_store_without_it_refuses(self):
        failed, said = self.mcp("specs_write", "place",
                                batch=json.dumps([{"spec": self.two, "project": "p1"}]))
        self.assertFalse(failed, said)
        with mock.patch("quenching.specs.commands.plan.open_backend",
                        return_value=(BareStore(), None)):
            status, said = self.place({"spec": self.two, "project": "p1"})
        self.assertEqual((2, "sp-place-unsupported"), (status, said["code"]), said)


class Roles(unittest.TestCase):
    PEOPLE = [{"id": "ana", "roles": ["dev"]}]

    def test_every_flag_alone_passes_through_the_role_policy_and_a_read_does_not(self):
        parser = build_parser()[0]
        for flag, value in (("--name", "n"), ("--goal", "g"), ("--state", "done"),
                            ("--owner", "ana"), ("--text", "t"), ("--add", "1"),
                            ("--remove", "1"), ("--add-milestones", "m"),
                            ("--remove-milestones", "m"), ("--remove-project", None)):
            args = parser.parse_args(["project-set", "p1", flag, *([value] if value else [])])
            action = roles.action_of("project-set", args)
            self.assertEqual("plan", action, flag)
            verdict = roles.decide(action, roles.DEFAULT_POLICY, self.PEOPLE,
                                   {"actor": self.PEOPLE[0]}, agent=False)
            self.assertEqual("refuse", verdict["decision"], flag)
        self.assertIsNone(roles.action_of("project-set",
                                          parser.parse_args(["project-set", "p1"])))


if __name__ == "__main__":
    unittest.main()
