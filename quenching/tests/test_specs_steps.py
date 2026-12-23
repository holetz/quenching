"""Human steps (`quenching.specs.steps`): the element's rules, who may close one, what one holds and
the verbs over a temporary git store. Every step and person here is invented."""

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
from quenching.specs import contract, elements, steps
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands.migrate import migrate_to_github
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

    def test_the_doctor_names_a_step_whose_link_is_gone(self):
        one = self.spec("um")
        self.step("a", "--name", "Definir", "--add", one)

        def broken(current, specs):
            return {**current, "specs": [one, "999"], "milestones": ["sumiu"]}, None
        GitBackend(self.path).update_element("step", "a", broken)
        findings = [f for f in self.fresh("doctor")[1]["findings"] if f["code"].startswith("sp-step")]
        self.assertEqual(["sp-step-unknown-link"], [f["code"] for f in findings], findings)
        self.assertIn("spec 999, milestone sumiu", findings[0]["message"])

    def test_the_move_to_a_tracker_says_the_steps_it_leaves(self):
        self.step("a", "--name", "Definir", "--add", self.spec("um"))
        report = migrate_to_github(GitBackend(self.path), MemoryBackend(), write=False)
        self.assertEqual(1, report["loss"]["steps"], report)


if __name__ == "__main__":
    unittest.main()
