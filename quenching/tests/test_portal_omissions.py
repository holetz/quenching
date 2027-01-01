"""What a screen of the portal left out without saying so (spec 3340)."""
import shutil
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from test_portal_gantt_bars import check
from test_portal_gantt_done import ITEMS
import test_portal_findings as portal_findings  # its cases, not imported by name, run in their own module
import test_portal_project_writes as project_writes  # the same
from test_portal_screens import SCREENS, run
from quenching.portal import panel as pm
from quenching.portal.panels import portfolio, tarefas
from quenching.specs import store_loan
from quenching.specs.backends.git import GitBackend


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class Gantt(unittest.TestCase):
    def test_an_open_spec_of_a_concluded_epic_is_outside_every_epic(self):
        check(ITEMS + """
const story = {...open, epics: ["99"]};
const feature = spec("9", {level: "feature", epics: ["99"]});
const groups = groupsOf(data({2: story, 9: feature, 3: spec("3", {features: ["9"], epics: []})}), "epicos", {});
assert.deepEqual(groups.map((g) => [g.key, g.rows.map((r) => r.item.id)]), [["none", ["9", "2"]]]);
const [hidden] = groupsOf(data({1: {...done, epics: ["99"]}}), "epicos", {});
assert.deepEqual([hidden.key, hidden.rows.length, hidden.sub], ["none", 0, "0 linhas · 1 concluída oculta"]);
const [visibleGroup] = groupsOf(data({1: {...done, hidden: false, epics: ["99"]}}), "epicos", {});
assert.deepEqual([visibleGroup.key, visibleGroup.rows.map((r) => r.item.id)], ["none", ["1"]]);
""")

    def test_times_and_outside_epics_say_how_many_concluded_lines_they_hide(self):
        check(ITEMS + """
const [team] = groupsOf(data({1: done, 2: open}), "times", {});
assert.equal(team.sub, "1 linha · 1 concluída oculta");
const [only] = groupsOf(data({1: done}), "times", {});
assert.deepEqual([only.key, only.rows.length, only.sub], ["t", 0, "0 linhas · 1 concluída oculta"]);
const [outside] = groupsOf({...data({1: {...done, epics: []}, 2: {...open, epics: []}}), epics: []}, "epicos", {});
assert.equal(outside.sub, "1 linha · 1 concluída oculta");
const [lit] = groupsOf(data({1: {...done, hidden: false}}), "times", {});
assert.equal(lit.sub, "1 linha");
const [mixed] = groupsOf(data({1: done, 2: open, 3: spec("3", {state: "dropped", hidden: true, team: "T", team_id: "t"})}), "times", {});
assert.equal(mixed.sub, "1 linha · 1 concluída oculta");
""")


class Steps(portal_findings.Store):
    def test_an_open_step_says_which_of_its_projects_is_gone(self):
        self.ok("project-set", "kept", "--name", "kept")
        self.ok("project-set", "gone", "--name", "gone")
        self.ok("step-set", "access", "--name", "grant the access", "--add", "1", "--add-projects", "kept,gone")
        GitBackend(self.path).update_element("project", "gone", lambda element, specs: (None, None))  # no verb does
        store_loan._ANSWERS.clear()
        ctx = pm.PortalContext(self.path, "p")
        spec = tarefas.Tarefas(loan=store_loan).spec(ctx, {"id": "1"})
        gantt = portfolio.Portfolio(loan=store_loan).gantt(ctx, {})
        self.assertEqual([["gone"]], [s["gone"] for s in spec["steps"]])
        self.assertEqual([["gone"]], [s["gone"] for s in gantt["steps"]])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class StepWords(unittest.TestCase):
    def test_the_gantt_and_the_spec_page_word_it_as_the_home_does(self):
        step = 'const step = {id: "a", name: "grant", state: "open", day: null, owner: null, result: null, gone: ["x"]};\n'
        check(step + 'assert.match(StepRow({step, axis}), /o projeto x não existe mais/);\n')
        run("../js/parts.js", step + 'assert.match(Steps({items: [step]}), /o projeto x não existe mais/);\n')


class MilestoneForm(project_writes.Portal):
    def test_the_form_that_failed_to_link_names_its_milestone_as_one_when_changed(self):
        self.make()
        real = tarefas.Tarefas._retried

        def refused(panel, ctx, argv):
            if argv[0] == "project-set":
                return 2, {"ok": False, "code": "sp-git-push-failed", "message": "no"}
            return real(panel, ctx, argv)

        body = {"name": "Entrega", "due": "2099-05-01", "project": "programa-novo", "form_key": "m1"}
        with mock.patch.object(tarefas.Tarefas, "_retried", refused):
            self.post("milestone-new", body)
        status, said = self.post("milestone-new", {**body, "name": "Outra"})
        self.assertEqual((409, ["entrega"]), (status, said["created"]), said)
        self.assertIn("o marco `entrega`", said["error"])
        self.assertNotIn("#entrega", said["error"])


class Repair(portal_findings.Store):
    def test_the_spec_page_gets_the_findings_no_task_names(self):
        finding = self.new("a defect", "low", "review", "1", "--repro-command", "run it", "--repro-output", "it breaks")
        self.ok("repair-set", "2", "--open", finding)
        backend = GitBackend(self.path)
        info = backend.read_spec(2)[0]
        backend.write_spec(info, info["text"] + "\n## Tasks\n\n- [ ] 1.1 a task that names no finding\n")
        backend.push()
        store_loan._ANSWERS.clear()
        spec = tarefas.Tarefas(loan=store_loan).spec(pm.PortalContext(self.path, "p"), {"id": "2"})
        self.assertEqual([finding], spec["untasked"])


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class RepairWords(unittest.TestCase):
    def test_the_line_of_what_is_missing_says_why_tasks_is(self):
        run("../js/parts.js", '''
const spec = {phase: "plans", sections: [], missing: ["Tasks"], untasked: ["20260101-00000000"]};
assert.match(unwrittenLine(spec), /nenhuma cita 20260101-00000000/);
assert.doesNotMatch(unwrittenLine({...spec, untasked: []}), /nenhuma cita/);
''')


class Layout(unittest.TestCase):
    """The rules `scripts/portal_round.py` shows at 1440 px with the panel open."""

    def test_the_portfolio_shrinks_beside_the_panel_and_the_request_card_clears_the_close_button(self):
        sheet = (SCREENS.parent / "portal.css").read_text("utf-8")
        at = sheet.index("@container (min-width: 480px) and (max-width: 940px)")
        self.assertIn(".pf-table { min-width: 0; }", sheet[at:sheet.index("\n}", at)])
        self.assertIn(".detail-close + .card { clear: right; }", sheet)


if __name__ == "__main__":
    unittest.main()
