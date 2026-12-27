"""The OKR row, its total and `cq specs okrs` judge an archived contribution by its pull request (spec 3244). A
temporary git store with a local bare remote; the provider is faked and every name is invented."""
import contextlib
import io
import json
import pathlib
import re
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_portal_okrs as screen
from quenching.specs.commands import epic as epic_cmd
from quenching.specs.commands.cli import main
from quenching.specs.commands import okrs as okrs_cmd

ARCHIVED = "---\ntitle: {title}\ndate: 2026-01-01\noutcome: done\npr:\n  number: {pr}\n{merge}---\n"
MERGED_BY_RECORD = "merge:\n  strategy: merge-commit\n  pr: {pr}\n"


class Delivered(screen.Case):
    def delivery(self, pr, recorded=False):
        merge = MERGED_BY_RECORD.format(pr=pr) if recorded else ""
        return self.spec(phase="archive", text=ARCHIVED.format(title=f"Entrega {pr}", pr=pr, merge=merge))

    def agreed(self):
        """`(state by spec, totals)`, after asserting the screen and the CLI give the same."""
        self.fresh()
        said = self.cli("okrs", "cadastro-rapido")[1]["okr"]["keyResults"][0]
        shown = self.objective()["keyResults"][0]
        self.assertEqual(said["totals"], shown["totals"])
        states = {str(r["spec"]): r.get("verdict") or "done" for r in said["contributions"]}
        self.assertEqual(states, {r["spec"]: r["step"] for r in shown["contributions"]})
        self.assertEqual({str(r["spec"]): r.get("left") for r in said["contributions"]},
                         {r["spec"]: r.get("left") for r in shown["contributions"]})
        return states, shown["totals"]

    def test_the_row_the_total_and_the_verb_say_the_same_delivery(self):
        self.declare()
        merged, open_pr, lost = self.delivery(1), self.delivery(2), self.delivery(3)
        recorded = self.delivery(4, recorded=True)
        for spec in (merged, open_pr, lost, recorded):
            self.link(spec)
        answers = {"1": ("MERGED", "", ""), "2": ("OPEN", "", ""), "3": None}
        asked = []

        def view(member, *_args):
            asked.append(epic_cmd.pr_number(member))
            return answers[epic_cmd.pr_number(member)]

        with mock.patch.object(epic_cmd, "_pr_view", view):
            states, totals = self.agreed()
            self.assertEqual({merged: "done", open_pr: "unmerged", lost: "unread", recorded: "done"}, states)
            self.assertEqual((60, 2), (totals["measured"], totals["count"]))
            self.assertEqual(([int(open_pr)], [int(lost)], True),
                             ([int(i) for i in totals["unmerged"]], [int(i) for i in totals["unread"]], totals["floor"]))
            self.assertNotIn("4", asked, "a merge record naming the PR costs no lookup")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["--root", self.path, "okrs", "cadastro-rapido"])
            text = out.getvalue()
            self.assertIn("at least 2 spec(s)", text)
            self.assertIn("at least 60", text)

            # past the limit nothing is asked and nothing is taken as delivered: newest first
            asked.clear()
            with mock.patch.object(okrs_cmd, "LOOKUPS", 1, create=True):
                states, totals = self.agreed()
            self.assertEqual({merged: "unread", open_pr: "unread", lost: "unread", recorded: "done"}, states)
            self.assertEqual({"3"}, set(asked))
            self.assertEqual((30, True), (totals["measured"], totals["floor"]))

    def test_both_screens_have_words_for_every_reason_to_leave_a_row_out(self):
        assets = pathlib.Path(__file__).resolve().parents[1] / "assets"
        schema = json.loads((assets / "specs" / "management" / "v1" / "schema.json").read_text("utf-8"))
        reasons = schema["$defs"]["contribution"]["properties"]["left"]["enum"]
        for screen_js, name in (("okrs.js", "LEFT"), ("tarefas/detail.js", "OKR_LEFT")):
            text = (assets / "portal" / "shell" / "screens" / screen_js).read_text("utf-8")
            words = re.search(rf"const {name} = \{{(.*?)\}};", text, re.DOTALL)[1]
            self.assertEqual(set(reasons), set(re.findall(r"(\w+): tr\(", words)), screen_js)


if __name__ == "__main__":
    unittest.main()
