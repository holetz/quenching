"""Human steps (`quenching.specs.steps`): the element's rules, who may close one, what one holds and
the verbs over a temporary git store. Every step and person here is invented."""

import contextlib
import datetime
import io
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
import test_specs_projects as projects_test
from quenching.git import slots
from quenching.specs import claims, contract, elements, iterations, steps, waiting
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands.cli import main
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.parse.deps import schedule

PERSON = {"QUENCHING_AGENT": "0"}
AGENT = {"QUENCHING_AGENT": "1"}
DONE = {"outcome": "done", "by": "ana", "date": "2027-01-10", "result": "aprovado"}


class Rules(unittest.TestCase):
    def test_the_state_is_derived_from_the_closing_and_the_proposal(self):
        for item, state in (({}, "open"), ({"proposed": True}, "proposed"),
                            ({"closed": DONE, "proposed": True}, "done"),
                            ({"closed": {**DONE, "outcome": "dropped"}}, "dropped")):
            self.assertEqual(state, steps.state_of(item))

    def test_a_step_needs_a_name_and_something_that_waits_for_it(self):
        missing, wrong = steps.problems({"due": "amanhã", "owner": "ana@exemplo.co"})
        self.assertEqual((["name"], 3), (missing, len(wrong)), wrong)
        for key in steps.LINKS:
            self.assertEqual(([], []), steps.problems({"name": "n", key: ["1"]}))

    def test_two_closings_are_never_mixed(self):
        other = {**DONE, "by": "bia", "result": "recusado"}
        merged, conflicts = elements.merge({"id": "s"}, {"id": "s", "closed": DONE},
                                           {"id": "s", "closed": other})
        self.assertEqual((DONE, ["closed"]),
                         (merged["closed"], [c["field"] for c in conflicts]))

    def test_two_writers_of_one_link_list_keep_both(self):
        merged, _ = elements.merge(None, {"id": "s", "projects": ["a"]},
                                   {"id": "s", "projects": ["b"]})
        self.assertEqual(["b", "a"], merged["projects"])


class VerbFixture(projects_test.VerbFixture):
    """A person writes unless a test says it is an agent."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, PERSON)
        env.start()
        self.addCleanup(env.stop)

    def step(self, ident: str, *argv, root=None) -> dict:
        code, said = self.cli("step-set", ident, *argv, root=root)
        self.assertEqual(0, code, said)
        return said["step"]

    def agent(self, *argv):
        with mock.patch.dict(os.environ, AGENT):
            return self.cli(*argv)


class ProjectRemovedWhileLinked(VerbFixture):
    """The other write lands between a verb's own check and its store write."""

    def between(self, kind: str, other, *argv):
        real, done = GitBackend.update_element, []

        def update(backend, asked, *args, **kwargs):
            if asked == kind and not done:
                done.append(True)
                git_mod._STORES.clear()
                backends_mod._BACKEND_CACHE.clear()
                self.assertEqual(0, self.cli(*argv, root=other)[0], argv)
            return real(backend, asked, *args, **kwargs)

        return mock.patch.object(GitBackend, "update_element", update)

    def setUp(self):
        super().setUp()
        self.assertEqual(0, self.cli("project-set", "p1", "--name", "Portal")[0])
        self.other = self._repo("b", {})

    def test_a_step_linked_during_the_removal_keeps_the_project(self):
        with self.between("project", self.other, "step-set", "s1", "--name", "n",
                          "--add-projects", "p1"):
            code, said = self.cli("project-set", "p1", "--remove-project")
        self.assertEqual((2, "sp-project-linked"), (code, said.get("code")), said)
        self.assertEqual(0, self.fresh("projects", "p1")[0])

    def test_a_project_removed_during_the_link_refuses_the_link(self):
        with self.between("step", self.other, "project-set", "p1", "--remove-project"):
            code, said = self.cli("step-set", "s1", "--name", "n", "--add-projects", "p1")
        self.assertEqual((2, "sp-unknown-project"), (code, said.get("code")), said)
        self.assertEqual([], self.fresh("steps")[1]["steps"])


class Verbs(VerbFixture):
    def test_a_step_is_created_read_closed_and_keeps_who_when_and_what(self):
        one = self.spec("um")
        made = self.step("acesso", "--name", "Liberar o acesso", "--due", "2027-01-15", "--add", one)
        self.assertEqual(("open", [one]), (made["state"], made["specs"]))
        done = self.step("acesso", "--done", "acesso liberado para leitura")
        self.assertEqual("done", done["state"])
        self.assertEqual("acesso liberado para leitura", done["closed"]["result"])
        self.assertTrue(done["closed"]["by"] and done["closed"]["date"], done)
        code, said = self.cli("steps", "--contract", "management/v1")
        self.assertEqual((0, []), (code, contract.validate(said, "stepList")), said)
        self.assertEqual([], self.cli("steps", "--open")[1]["steps"])
        self.assertEqual("open", self.step("acesso", "--reopen")["state"])

    def test_an_agent_proposes_and_never_confirms_closes_or_changes_a_persons_step(self):
        one, two = self.spec("um"), self.spec("dois")
        code, said = self.agent("step-set", "s1", "--name", "n", "--add", one)
        self.assertEqual((0, "proposed"), (code, said["step"]["state"]), said)
        code, said = self.agent("step-set", "s1", "--due", "2027-02-01")
        self.assertEqual((0, "proposed"), (code, said["step"]["state"]), said)
        tip = self.remote_tip()
        for argv in (["--confirm"], ["--done", "ok"], ["--drop", "não precisa"]):
            code, said = self.agent("step-set", "s1", *argv)
            self.assertEqual((2, "sp-step-needs-person"), (code, said["code"]), argv)
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual("open", self.step("s1", "--confirm")["state"])
        for argv in (["--add", two], ["--remove", one], ["--due", ""], ["--done", "ok"]):
            code, said = self.agent("step-set", "s1", *argv)
            self.assertEqual((2, "sp-step-needs-person"), (code, said["code"]), argv)
        code, said = self.agent("step-set", "s1", "--done", "definido", "--by", "human-in-context")
        self.assertEqual((0, "human-in-context"), (code, said["step"]["closed"].get("via")), said)

    def test_an_agent_never_takes_a_spec_off_a_step_even_a_proposed_one(self):
        one, two = self.spec("um"), self.spec("dois")
        self.assertEqual(0, self.agent("step-set", "s1", "--name", "n", "--add", f"{one},{two}")[0])
        tip = self.remote_tip()
        code, said = self.agent("step-set", "s1", "--remove", one)
        self.assertEqual((2, "sp-step-needs-person"), (code, said["code"]), said)
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual([two], self.step("s1", "--remove", one)["specs"])

    def test_the_mcp_is_an_agent_whatever_the_environment_says(self):
        one = self.spec("um")
        failed, said = self.mcp("specs_write", "step_set", step="s1", name="n", add=one)
        self.assertEqual((False, "proposed"), (failed, said["step"]["state"]), said)
        failed, said = self.mcp("specs_read", "steps", spec=one)
        self.assertEqual((False, ["s1"]), (failed, [s["id"] for s in said["steps"]]), said)

    def test_what_is_wrong_is_refused_and_nothing_is_written(self):
        one = self.spec("um")
        self.step("s1", "--name", "n", "--add", one)
        tip = self.remote_tip()
        for argv, code in ((["s2", "--name", "n"], "sp-step-invalid"),
                           (["s2", "--name", "n", "--add", "999"], "sp-not-found"),
                           (["s2", "--name", "n", "--add-milestones", "x"], "sp-unknown-milestone"),
                           (["s2", "--name", "n", "--add-projects", "x"], "sp-unknown-project"),
                           (["s2", "--done", "ok"], "sp-unknown-step"),
                           (["s1", "--remove", one], "sp-step-invalid"),
                           (["s1", "--remove", "999"], "sp-not-linked"),
                           (["s1", "--name", "falar com ana@exemplo.co"], "sp-step-invalid"),
                           (["s1", "--done", "ana@exemplo.co aprovou"], "sp-step-invalid"),
                           (["s1", "--done", "uma\nduas"], "sp-step-invalid"),
                           (["s1", "--done", " "], "sp-step-invalid"),
                           (["s1", "--due", "2027-02-30"], "sp-step-invalid"),
                           (["s1", "--done", "a", "--confirm"], "sp-scope-conflict"),
                           (["s1", "--name", "x", "--why", "a@exemplo.co"], "sp-bad-scalar")):
            status, said = self.cli("step-set", *argv)
            self.assertEqual((2, code), (status, said["code"]), argv)
        self.assertEqual(tip, self.remote_tip())
        self.step("s1", "--done", "ok")
        self.assertEqual("sp-step-closed", self.cli("step-set", "s1", "--done", "de novo")[1]["code"])

    def test_a_directory_that_does_not_know_who_closes_refuses(self):
        one = self.spec("um")
        self.step("s1", "--name", "n", "--add", one)
        GitBackend(self.path).update_config(
            lambda specs: {**specs, "people": [{"id": "bia", "name": "Bia Exemplo"}]})
        code, said = self.fresh("step-set", "s1", "--done", "ok")
        self.assertEqual((2, "sp-step-no-person"), (code, said["code"]), said)
        code, said = self.fresh("step-set", "s1", "--owner", "ninguem")
        self.assertEqual((2, "sp-unknown-person"), (code, said["code"]), said)
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "bia"}):
            code, said = self.fresh("step-set", "s1", "--done", "ok")
        self.assertEqual((0, "bia"), (code, said["step"]["closed"]["by"]), said)

    def test_a_store_that_is_not_git_refuses_the_write_and_says_why(self):
        path = self._repo("b", {}, backend="github")
        with mock.patch("quenching.specs.commands.steps.open_backend",
                        return_value=(MemoryBackend(), None)):
            code, said = self.cli("step-set", "s1", "--name", "n", root=path)
        self.assertEqual((2, "sp-element-unsupported"), (code, said["code"]), said)


READY = "".join(f"## {h}\n\n- none — teste\n\n" for h in (
    "Problem", "Proposal", "Out of Scope", "Impact", "Validation", "Design",
    "Alternatives Considered", "Open Decisions", "Risks"))


class DependsOn(VerbFixture):
    """Who a step waits for outside the team, and the day it was opened."""

    def test_the_outside_party_is_written_read_and_cleared_beside_the_owner(self):
        one = self.spec("um")
        made = self.step("acesso", "--name", "Liberar o acesso", "--add", one, "--depends-on", "Área de redes")
        self.assertEqual("Área de redes", made["dependsOn"])
        _, listed = self.cli("steps")
        self.assertIn("depends on Área de redes", steps.said(steps.brief(listed["steps"][0])))
        self.assertEqual("Área de redes", steps.brief(listed["steps"][0])["dependsOn"])
        cleared = self.step("acesso", "--depends-on", " ")
        self.assertNotIn("dependsOn", cleared)

    def test_an_e_mail_or_a_long_line_is_refused_and_nothing_is_written(self):
        one = self.spec("um")
        for value in ("redes@exemplo.co", "x" * (steps.MAX_DEPENDS_ON + 1)):
            code, said = self.cli("step-set", "acesso", "--name", "n", "--add", one, "--depends-on", value)
            self.assertEqual((2, "sp-step-invalid"), (code, said["code"]), said)
        self.assertEqual([], self.cli("steps")[1]["steps"])

    def test_the_day_it_opened_is_stamped_once_and_a_later_write_keeps_what_it_does_not_name(self):
        one = self.spec("um")
        with mock.patch.object(iterations, "today", return_value="2027-01-02"):
            self.step("acesso", "--name", "n", "--add", one, "--depends-on", "Área de redes")
        with mock.patch.object(iterations, "today", return_value="2027-02-03"):
            changed = self.step("acesso", "--name", "outro nome")
        self.assertEqual(("2027-01-02", "Área de redes"), (changed["opened"], changed["dependsOn"]))

    def test_a_step_written_before_the_day_was_stored_reads_with_no_date(self):
        row = steps.brief({"id": "velho", "name": "n", "specs": ["1"]})
        self.assertNotIn("opened", row)
        self.assertNotIn("dependsOn", row)
        self.assertEqual([], contract.validate(row, "stepRef"))


class Holding(VerbFixture):
    """What a step holds, through the real verbs: what waits is named, and does not start."""

    def built(self, name: str, tasks: str = "- [ ] 1.1 Fazer\n") -> str:
        ident = self.spec(name)
        backend = GitBackend(self.path)
        info, _ = backend.read_spec(int(ident))
        head = info["text"].split("---")[1].rstrip()
        backend.write_spec(info, f"---{head}\napproved: {{date: 2027-01-01, by: human}}\n---\n\n"
                                 f"{READY}## Tasks\n\n### 1. Grupo\n\n{tasks}")
        return ident

    def held(self, ident: str) -> list[str]:
        """The verbs that say the spec waits, each asked anew."""
        said = []
        code, got = self.fresh("next", "--spec", ident)
        self.assertEqual(0, code, got)
        if got["action"] == "blocked" and got.get("waitsFor"):
            said.append("next")
        front = self.fresh("next", "--front")[1]
        row = next(c for c in front["candidates"] if str(c["id"]) == ident)
        if "Definir a regra" in (row["state"] or ""):
            self.assertNotEqual(ident, str(front["top"]))
            said.append("front")
        for verb in ("list", "rank"):
            argv = [verb, "--full"] if verb == "list" else [verb]
            row = next(s for s in self.fresh(*argv)[1]["specs"] if str(s["id"]) == ident)
            if row.get("waitsFor"):
                said.append(verb)
        if any(s["state"] in steps.HOLDING for s in self.fresh("status", ident)[1].get("steps", ())):
            said.append("status")
        if slots.open_steps(self.path, ident):
            said.append("worktree")
        code, got = self.fresh("claim", "acquire", ident, "--session", "s")
        if code == 1 and got["reason"] == "waits-step":
            said.append("claim")
        else:
            self.assertEqual(0, code, got)
            self.assertEqual(0, self.fresh("claim", "release", ident, "--session", "s")[0])
        return said

    ALL = ["next", "front", "list", "rank", "status", "worktree", "claim"]

    def test_a_spec_waits_in_every_reader_until_a_person_closes_the_step(self):
        one, two = self.built("um"), self.built("dois")
        self.assertEqual([], self.held(one))
        self.step("regra", "--name", "Definir a regra", "--add", one)
        self.assertEqual(self.ALL, self.held(one))
        self.assertEqual([], self.held(two))
        self.step("regra", "--done", "arredonda para cima")
        self.assertEqual([], self.held(one))
        code, said = self.fresh("status", one, "--contract", "management/v1")
        self.assertEqual([], contract.validate(said, "specStatus"), said)
        self.assertEqual("arredonda para cima", said["steps"][0]["result"])

    def test_a_proposed_step_holds_and_a_dropped_one_does_not(self):
        one = self.built("um")
        self.agent("step-set", "regra", "--name", "Definir a regra", "--add", one)
        self.assertEqual(self.ALL, self.held(one))
        self.step("regra", "--drop", "não é preciso")
        self.assertEqual([], self.held(one))

    def test_a_step_on_a_composite_holds_its_stories_and_names_them_left_out(self):
        one, two = self.built("um"), self.built("dois")
        feature = self.built("tela", f"- [ ] S1 Um — spec: #{one}\n- [ ] S2 Dois — spec: #{two}\n")
        self.step("regra", "--name", "Definir a regra", "--add", feature)
        self.assertEqual(self.ALL, self.held(one))
        _, said = self.fresh("next", "--epic", feature)
        self.assertEqual(([], ["waiting", "waiting"]),
                         (said["ready"], [r["reason"] for r in said["leftOut"]]), said)
        self.assertEqual("regra", said["leftOut"][0]["waitsFor"][0]["id"])

    def test_the_run_of_a_milestone_leaves_out_what_waits_and_what_depends_on_it(self):
        one, two, three = self.built("um"), self.built("dois"), self.built("tres")
        self.cli("milestone-set", "m1", "--name", "Marco", "--due", "2027-02-01")
        for ident in (one, two, three):
            self.assertEqual(0, self.fresh("milestone", ident, "m1")[0])
        self.assertEqual(0, self.fresh("depends", two, "--add", one)[0])
        self.step("regra", "--name", "Definir a regra", "--add", one)
        _, said = self.fresh("next", "--milestone", "m1")
        self.assertEqual([three], [r["spec"] for r in said["ready"]], said)
        self.assertEqual({one: "waiting", two: "waiting"},
                         {r["spec"]: r["reason"] for r in said["leftOut"]})

    def test_a_build_under_way_keeps_its_reservation(self):
        one = self.built("um")
        self.assertEqual(0, self.fresh("claim", "acquire", one, "--session", "s")[0])
        self.step("regra", "--name", "Definir a regra", "--add", one)
        self.assertEqual(0, self.fresh("claim", "acquire", one, "--session", "s")[0])

    def text(self, *argv) -> str:
        out, err = io.StringIO(), io.StringIO()
        projects_test.git_mod._STORES.clear()
        projects_test.backends_mod._BACKEND_CACHE.clear()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            main(["--root", self.path, *argv])
        return out.getvalue() + err.getvalue()

    def feature(self, *members) -> str:
        return self.built("tela", "".join(f"- [ ] S{n} m — spec: #{m}\n"
                                          for n, m in enumerate(members, 1)))

    def test_a_step_that_appears_during_my_build_is_named_and_does_not_stop_it(self):
        one = self.built("um")
        feature = self.feature(one)
        self.cli("milestone-set", "m1", "--name", "Marco", "--due", "2027-02-01")
        self.assertEqual(0, self.fresh("milestone", one, "m1")[0])
        self.assertEqual(0, self.fresh("claim", "acquire", one, "--session", "s")[0])
        self.step("regra", "--name", "Definir a regra", "--add", one)
        said = self.fresh("next", "--spec", one)[1]
        self.assertEqual(("implement_task", "regra"),
                         (said["action"], said.get("waitsFor", [{}])[0].get("id")), said)
        for argv in (["--epic", feature], ["--milestone", "m1"]):
            said = self.fresh("next", *argv)[1]
            self.assertEqual([one], [str(r["spec"]) for r in said["ready"]], (argv, said))
            self.assertEqual("regra", said["ready"][0]["waitsFor"][0]["id"])
        self.assertEqual("orchestrate", self.fresh("next", "--spec", feature)[1]["action"])
        self.assertEqual([], slots.open_steps(self.path, one))

    def test_another_machines_reservation_is_not_mine(self):
        one = self.built("um")
        other = self._repo("outra", {})
        self.assertEqual(0, self.fresh("claim", "acquire", one, "--session", "s", root=other)[0])
        self.step("regra", "--name", "Definir a regra", "--add", one)
        self.assertEqual("blocked", self.fresh("next", "--spec", one)[1]["action"])
        self.assertEqual(["regra"], [s["id"] for s in slots.open_steps(self.path, one)])

    def lapsed(self, ident: str) -> None:
        """A reservation of this machine that expired 30 days ago."""
        store = claims.Store(self.path, "origin")
        holder = claims.holder_of(claims.machine_id(self.path), "s")
        lease = claims.new_lease(ident, holder, None, 45,
                                 claims.now() - datetime.timedelta(days=30))
        self.assertTrue(store.swap(ident, store.make(lease), store.read(ident)[0]))

    def under_an_epic(self) -> tuple[str, str]:
        one = self.built("um")
        epic = self.feature(one)
        self.assertEqual(0, self.fresh("level", epic, "epic")[0])
        self.step("regra", "--name", "Definir a regra", "--add", epic)
        return one, epic

    def refused(self, *argv) -> None:
        code, said = self.agent(*argv)
        self.assertEqual((1, "waits-step"), (code, said.get("reason")), (argv, said))

    def test_taking_a_spec_nobody_reserved_waits_for_the_step_like_reserving_it(self):
        one = self.built("um")
        self.step("regra", "--name", "Definir a regra", "--add", one)
        self.refused("claim", "take", one, "--session", "s")
        self.assertIsNone(claims.Store(self.path, "origin").read(one)[0])
        self.assertEqual("blocked", self.fresh("next", "--spec", one)[1]["action"])
        self.assertTrue(slots.open_steps(self.path, one))

    def test_taking_another_machines_reservation_waits_for_the_step_on_the_epic(self):
        one, _ = self.under_an_epic()
        other = self._repo("outra", {})
        lease = claims.Store(other, "origin")
        held = claims.new_lease(one, "outra:s", None, 45, claims.now())
        self.assertTrue(lease.swap(one, lease.make(held), None))
        self.refused("claim", "take", one, "--session", "s")

    def test_a_reservation_that_lapsed_exempts_nowhere(self):
        one, epic = self.under_an_epic()
        self.assertEqual(0, self.fresh("milestone-set", "m1", "--name", "M")[0])
        self.assertEqual(0, self.fresh("milestone", one, "m1")[0])
        self.lapsed(one)
        for action in ("acquire", "renew", "take"):
            self.refused("claim", action, one, "--session", "s")
        self.assertEqual("blocked", self.fresh("next", "--spec", one)[1]["action"])
        for argv in (["--epic", epic], ["--milestone", "m1"]):
            said = self.fresh("next", *argv)[1]
            self.assertEqual([], said["ready"], (argv, said))
        self.assertEqual(["regra"], [s["id"] for s in slots.open_steps(self.path, one)])

    def test_a_live_reservation_of_mine_renews_and_is_taken_again(self):
        one = self.built("um")
        self.assertEqual(0, self.fresh("claim", "acquire", one, "--session", "s")[0])
        self.step("regra", "--name", "Definir a regra", "--add", one)
        for action in ("renew", "take", "acquire"):
            self.assertEqual(0, self.fresh("claim", action, one, "--session", "s")[0], action)

    def test_reservations_that_cannot_be_read_exempt_nothing(self):
        one = self.built("um")
        self.assertEqual(0, self.fresh("claim", "acquire", one, "--session", "s")[0])
        self.step("regra", "--name", "Definir a regra", "--add", one)
        unread = {"available": False, "me": "", "leases": {}, "at": claims.now()}
        for patch in ({"return_value": unread}, {"side_effect": OSError("git")}):
            with mock.patch.object(claims, "snapshot", **patch):
                self.assertEqual(["regra"], [s["id"] for s in slots.open_steps(self.path, one)],
                                 patch)

    def test_a_feature_does_not_offer_a_member_that_waits(self):
        one, two = self.built("um"), self.built("dois")
        feature = self.feature(one, two)
        self.step("regra", "--name", "Definir a regra", "--add", one)
        said = self.fresh("next", "--spec", feature)[1]
        self.assertEqual([two], [str(r["spec"]) for r in said["ready"]], said)
        status = self.fresh("status", feature)[1]
        self.assertEqual(1, status["composition"]["progress"]["ready"])
        self.step("outra", "--name", "Liberar o acesso", "--add", two)
        said = self.fresh("next", "--spec", feature)[1]
        self.assertEqual(("blocked", ["outra", "regra"]),
                         (said["action"], sorted(s["id"] for s in said.get("waitsFor", ()))), said)

    def test_an_agent_takes_no_story_out_of_what_a_step_holds(self):
        one = self.built("um")
        feature = self.feature(one)
        self.step("regra", "--name", "Definir a regra", "--add", feature)
        tip = self.remote_tip()
        code, said = self.agent("link", "remove", feature, one)
        self.assertEqual((2, "sp-step-needs-person"), (code, said.get("code")), said)
        self.assertEqual(tip, self.remote_tip())
        self.assertEqual(0, self.fresh("link", "remove", feature, one)[0])

    def test_a_step_file_nobody_can_read_holds_nothing_and_is_said(self):
        one = self.built("um")
        path = "specs/artifacts/_steps/torta.json"
        GitBackend(self.path)._store(lambda view: ({path: "not json"}, None), "hand edit")

        def said_by(*argv):
            code, said = self.fresh(*argv)
            self.assertEqual(0, code, said)
            self.assertIn(path, said.get("stepsUnread", {}).get("message", ""), (argv, said))
            self.assertIn("cq specs doctor", said["stepsUnread"]["message"])
            self.assertIn(path, self.text(*argv), argv)

        said_by("claim", "acquire", one, "--session", "s")
        said_by("next", "--spec", one)
        said_by("next", "--front")
        said_by("status", one)
        code, said = self.fresh("status", one, "--contract", "management/v1")
        self.assertEqual([], contract.validate(said, "specStatus"), said)
        unread: dict = {}
        self.assertEqual([], slots.open_steps(self.path, one, unread))
        self.assertIn(path, unread.get("stepsUnread", {}).get("message", ""))

    def test_a_step_blob_git_cannot_read_is_said_too(self):
        one = self.built("um")
        self.step("regra", "--name", "Definir a regra", "--add", one)
        blob = GitBackend(self.path)._view()["specs/artifacts/_steps/regra.json"][0]
        real = GitBackend._texts

        def lost(backend, blobs):
            if blob in blobs:
                raise BackendRefusal({"code": "sp-git-blob", "message": "lost"})
            return real(backend, blobs)
        with mock.patch.object(GitBackend, "_texts", lost):
            said = self.fresh("next", "--spec", one)[1]
        self.assertEqual("implement_task", said["action"], said)
        self.assertIn("_steps/regra.json", said.get("stepsUnread", {}).get("message", ""), said)

    def test_the_text_of_status_names_the_step(self):
        one = self.built("um")
        self.step("regra", "--name", "Definir a regra", "--add", one)
        self.assertIn("Definir a regra", self.text("status", one))

    def test_a_step_waits_for_its_owner_and_a_store_without_one_says_nothing_new(self):
        one = self.built("um")
        self.assertNotIn("step", [i["kind"] for g in self.fresh("waiting")[1]["groups"]
                                  for i in g["items"]])
        self.assertNotIn("steps", self.fresh("status", one)[1])
        self.step("regra", "--name", "Definir a regra", "--add", one, "--due", "2027-02-01")
        GitBackend(self.path).update_config(
            lambda specs: {**specs, "people": [{"id": "bia", "name": "Bia Exemplo"}]})
        self.assertEqual(0, self.fresh("step-set", "regra", "--owner", "bia")[0])
        code, said = self.fresh("waiting", "--person", "bia")
        item = said["groups"][0]["items"][0]
        self.assertEqual((0, "step", "regra", "2027-02-01"),
                         (code, item["kind"], item["step"], item["due"]), said)
        self.assertIn(f"spec {one}", item["reason"])


def _doc(title: str, **frontmatter) -> dict:
    return {"phase": "plans", "frontmatter": {"title": title, **frontmatter}}


class Waiting(unittest.TestCase):
    def test_a_step_whose_specs_are_all_archived_is_said_to_hold_nothing(self):
        row = {"id": "s", "name": "Definir", "specs": ["1"], "state": "open"}
        for infos in ({}, {"1": {"phase": "archive", "frontmatter": {}}}):
            found = waiting.entries(infos, [], {}, [row])[0]
            self.assertNotIn("spec 1 waits", found["reason"])
            self.assertIn("holds nothing", found["reason"])
            self.assertIn("step-set s --drop", found["reason"])
        for held in (row, {**row, "projects": ["p"]}):
            open_spec = {"1": {"phase": "plans", "frontmatter": {}, "stage": "captured"}}
            infos = open_spec if held is row else {}
            self.assertNotIn("holds nothing", waiting.entries(infos, [], {}, [held])[0]["reason"])


class Schedule(unittest.TestCase):
    INFOS = {"1": _doc("um", start="2027-01-04", target="2027-01-08"),
             "2": _doc("dois", start="2027-01-04", target="2027-01-05", dependsOn=["1"])}

    def drawn(self, *items, infos=None) -> dict:
        infos = infos or self.INFOS
        waits = {k: [steps.NODE + i["id"] for i in held]
                 for k, held in steps.by_spec(list(items), lambda ids: {
                     i: infos.get(i) for i in ids}).items()}
        found = schedule(infos, None, steps.nodes(list(items)), waits)
        return {**found, "nodes": {n["id"]: n for n in found["nodes"]}}

    def test_an_open_step_pushes_the_spec_and_enters_the_critical_path(self):
        late = self.drawn({"id": "s", "name": "Definir", "due": "2027-01-20", "specs": ["1"]})
        self.assertEqual(["step:s", "1", "2"], late["criticalPath"])
        self.assertEqual("2027-01-20", late["nodes"]["1"]["earliestStart"])
        self.assertEqual(("step", "open", True), (late["nodes"]["step:s"]["kind"],
                         late["nodes"]["step:s"]["step"]["state"], late["nodes"]["step:s"]["critical"]))
        self.assertEqual(([], ["1"]), (late["nodes"]["1"]["dependsOn"], late["nodes"]["2"]["dependsOn"]))
        self.assertEqual(["step:s"], late["nodes"]["1"]["afterSteps"])

    def test_a_step_without_a_date_leaves_the_start_unknown_and_a_dropped_one_frees_it(self):
        item = {"id": "s", "name": "Definir", "specs": ["1"]}
        self.assertIsNone(self.drawn(item)["nodes"]["1"]["earliestStart"])
        gone = self.drawn({**item, "due": "2027-01-20", "closed": {**DONE, "outcome": "dropped"}})
        self.assertEqual("2027-01-04", gone["nodes"]["1"]["earliestStart"])
        done = self.drawn({**item, "due": "2027-01-05", "closed": DONE})
        self.assertEqual("2027-01-10", done["nodes"]["1"]["earliestStart"])

    def test_with_no_step_the_answer_is_the_same_as_before(self):
        self.assertEqual(schedule(self.INFOS), schedule(self.INFOS, None, {}, {}))
        self.assertFalse([k for n in schedule(self.INFOS)["nodes"] for k in n
                          if k in ("kind", "step", "afterSteps")])


class Views(VerbFixture):
    def test_a_milestone_and_a_project_show_their_steps_and_the_schedule_names_them(self):
        one = self.spec("um")
        self.cli("milestone-set", "m1", "--name", "Marco", "--due", "2027-02-01")
        self.assertEqual(0, self.cli("milestone", one, "m1")[0])
        self.cli("project-set", "p1", "--name", "Projeto", "--add-milestones", "m1")
        self.step("a", "--name", "Definir", "--add", one, "--due", "2027-01-20")
        self.step("b", "--name", "Homologar", "--add-milestones", "m1")
        self.step("c", "--name", "Combinar o início", "--add-projects", "p1")
        self.step("d", "--name", "Outra coisa", "--add", self.spec("dois"))
        for argv, kind, ids in ((("milestones", "m1"), "milestoneDetail", ["a", "b"]),
                                (("projects", "p1"), "projectDetail", ["a", "b", "c"])):
            code, said = self.fresh(*argv, "--contract", "management/v1")
            self.assertEqual((0, []), (code, contract.validate(said, kind)), said)
            self.assertEqual(ids, [s["id"] for s in said["steps"]])
        code, said = self.fresh("schedule")
        self.assertEqual((0, {"step:a", "step:b", "step:c", "step:d"}),
                         (code, {n["id"] for n in said["nodes"] if n.get("kind") == "step"}))
        self.assertEqual("step:a", said["criticalPath"][0])

    def test_a_closed_step_of_an_epic_stays_in_the_milestone_once_the_story_is_archived(self):
        epic, story, other = (self.spec(n) for n in ("epico", "historia", "outra"))
        for argv in (["level", epic, "epic"], ["link", "add", epic, story], ["link", "add", epic, other],
                     ["milestone-set", "m1", "--name", "Marco"], ["milestone", story, "m1"]):
            self.assertEqual(0, self.fresh(*argv)[0], argv)
        self.step("fechada", "--name", "Definir", "--add", epic)
        self.step("fechada", "--done", "definido com a área")
        self.step("aberta", "--name", "Liberar", "--add", epic)

        def of_milestone():
            code, said = self.fresh("milestones", "m1")
            self.assertEqual(0, code, said)
            return {s["id"]: (s["state"], s.get("result")) for s in said.get("steps", [])}

        closed = ("done", "definido com a área")
        self.assertEqual({"fechada": closed, "aberta": ("open", None)}, of_milestone())
        with mock.patch("sys.stdin", io.StringIO("## Problem\n\nx\n\n## Outcome\n\nx\n")):
            self.assertEqual(0, self.fresh("section", story, "Problem,Outcome", "--write")[0])
        code, said = self.fresh("promote", story, "--outcome", "done", "--to", "archive")
        self.assertEqual(0, code, said)
        self.assertEqual({"fechada": closed}, of_milestone())

    def test_the_doctor_names_a_step_whose_link_is_gone(self):
        one = self.spec("um")
        self.step("a", "--name", "Definir", "--add", one)

        def broken(current, specs):
            return {**current, "specs": [one, "999"], "milestones": ["sumiu"]}, None
        GitBackend(self.path).update_element("step", "a", broken)
        findings = [f for f in self.fresh("doctor")[1]["findings"] if f["code"].startswith("sp-step")]
        self.assertEqual(["sp-step-unknown-link"], [f["code"] for f in findings], findings)
        self.assertIn("spec 999, milestone sumiu", findings[0]["message"])


if __name__ == "__main__":
    unittest.main()
