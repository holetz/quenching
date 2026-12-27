"""The next milestone the Gantt gives an epic group is the one the Portfólio gives it (spec 3244): a finished story
holds no date for the epic. The screen's own `groupsOf` runs under node over the panel's own answer."""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_portal_shell import _as_files


def item(ident, level="story", state="design", features=(), epics=("1",)):
    return {"id": ident, "title": ident, "level": level, "state": state, "features": list(features),
            "epics": list(epics), "team": None, "start": None, "end": None, "tasks": None, "person": None}


def milestone(ident, due, stories, done=False):
    return {"id": ident, "name": ident, "due": due, "stories": stories, "done": done, "situation": None,
            "totals": {"total": len(stories), "remaining": 1, "done": 0, "blocked": 0}}


class GanttMilestone(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_finished_story_holds_no_date_for_the_epic(self):
        data = {"epics": [{"id": "1", "title": "Frente"}],
                "items": {i["id"]: i for i in (
                    item("2", state="done"), item("3"), item("4", state="dropped"),
                    item("5", level="feature"), item("6", state="done", features=["5"], epics=()),
                    item("7", state="unmerged", features=["5"], epics=()))},
                "milestones": [milestone("feito", "2027-01-10", ["2", "6"]),
                               milestone("abandonado", "2027-01-20", ["4"]),
                               milestone("pela-feature", "2027-02-01", ["7"]),
                               milestone("depois", "2027-03-01", ["3"])]}
        with tempfile.TemporaryDirectory() as tmp:
            _as_files(tmp)
            screen = pathlib.Path(tmp, "screens", "portfolio", "gantt.mjs")
            script = """
            globalThis.window = {};
            const { groupsOf } = await import(%s);
            const data = %s;
            const due = () => groupsOf(data, "epicos", {}).find((g) => g.key === "1").due || null;
            const first = due();
            data.items["7"].state = "done";
            const second = due();
            data.items["3"].state = "done";
            console.log(JSON.stringify([first, second, due()]));""" % (json.dumps(screen.as_uri()), json.dumps(data))
            run = subprocess.run(["node", "--input-type=module"], input=script, capture_output=True, text=True,
                                 encoding="utf-8")
        self.assertEqual(0, run.returncode, run.stderr)
        self.assertEqual(["2027-02-01", "2027-03-01", None], json.loads(run.stdout))


if __name__ == "__main__":
    unittest.main()
