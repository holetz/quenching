"""The extraction of old findings: the rules with no model, the three `findings-*` verbs and the
upgrade action. Every line, spec and finding here is invented."""

import contextlib
import io
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_projects as projects_test
import test_specs_steps as steps_test
from _ssh_origin import SshOrigin
from quenching.common import upgrade
from quenching.deploy import upgrade as deploy_upgrade
from quenching.specs import findings_import as model
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.parse.sections import parse_sections
from quenching.specs.parse.text import body_after_frontmatter
from _bare_store import BareStore

SECTION = """- a defect in `src/a.py`: it breaks
  on the second run

  and still belongs to the first
- blocked: waiting for the person
  with its reason
- decision: kept as it is
```
- not a bullet of the section
```

prose of nobody
"""


class Splitting(unittest.TestCase):
    def test_an_item_is_a_top_level_bullet_with_its_continuation(self):
        chunks = model.split(SECTION)
        blocks = [text for item, text in chunks if item]
        self.assertEqual(3, len(blocks))
        self.assertTrue(blocks[0].endswith("and still belongs to the first"), blocks[0])
        self.assertIn("- not a bullet of the section", blocks[2])
        self.assertEqual(["prose of nobody"], [text for item, text in chunks if not item])

    def test_block_lines_are_no_old_line(self):
        items = model.old_items(f"---\ntitle: x\n---\n\n## Discoveries\n\n{SECTION}")
        self.assertEqual(2, len(items), items)
        self.assertTrue(items[0].startswith("a defect"))
        self.assertEqual([], model.old_items("## Discoveries\n\n- unblocked: go\n"))


class Rules(unittest.TestCase):
    def test_what_each_rule_drops(self):
        for name, lines in (
                ("decision", ("decision: x", "2026-01-02 — decision: x", "**Decision:** x",
                              "decisão (2.1): x", "decision — x")),
                ("record", ("RED: t fails", "files-added: a.py", "task 2.1 unchecked: x",
                            "medição: 3 s", "reopened from the archive", "handoff: x",
                            "release window abandoned", "effort: 3")),
                ("destination", ("promoted: 12", "declined: x", "resolved — x", "Descartado: x")),
                ("none", ("none — nothing seen", "nenhum — nada")),
                ("mark", ("~~an old one~~", "it breaks → #12", "it breaks, promoted: #3",
                          "it breaks; fixed in 9817bd515", "it breaks, fixed in #44"))):
            for line in lines:
                with self.subTest(line=line):
                    self.assertEqual(name, model.rule(line))

    def test_a_doubtful_line_stays(self):
        for line in ("BASE-RED: x fails on develop", "follow-up: x", "tension: a and b",
                     "the decision of step 3 is wrong", "proof that nothing runs it is missing",
                     "it was fixed in the wrong place", "a ~~struck~~ word only",
                     "none of the checks run", "redirect: lost"):
            with self.subTest(line=line):
                self.assertIsNone(model.rule(line))


class KeyOrderAndWindow(unittest.TestCase):
    def test_the_key_ignores_whitespace(self):
        key = model.line_key(7, "a  line\n  of two")
        self.assertRegex(key, r"^import:7:[0-9a-f]{12}$")
        self.assertEqual(key, model.line_key(7, "a line of two"))
        self.assertNotEqual(key, model.line_key(8, "a line of two"))

    def test_the_files_a_line_names(self):
        self.assertEqual(["src/a.py", "wiki/x.md", ".agents/y.json"],
                         model.paths("`src/a.py:3`, /wiki/x.md and .agents/y.json, not a.py"))
        self.assertEqual([0, 0, 1, 2], [model.file_class(text, {"src/a.py"}.__contains__) for text in
                                        ("src/a.py", "src/a.py src/b.py", "no path", "src/b.py")])

    def test_open_first_then_the_files_then_the_newest(self):
        def line(name, phase, date, spec, text, at=0):
            return {"name": name, "phase": phase, "date": date, "spec": spec, "text": text, "at": at}
        lines = [line("gone", "archive", "2026-03-01", 9, "src/b.py"),
                 line("old", "archive", "2026-01-01", 3, "src/a.py"),
                 line("new", "archive", "2026-02-01", 4, "src/a.py"),
                 line("none", "archive", "2026-02-01", 5, "x"),
                 line("second", "plans", "2025-01-01", 1, "x", 1),
                 line("first", "plans", "2025-01-01", 1, "y", 0)]
        lines.sort(key=lambda one: model.order_key(one, {"src/a.py"}.__contains__))
        self.assertEqual(["first", "second", "new", "old", "none", "gone"],
                         [one["name"] for one in lines])

    def test_the_window_is_anchored_on_the_newest_archived_spec(self):
        start = model.window_start(["2026-06-30", "2026-01-01", None])
        self.assertEqual("2026-04-01", start)
        self.assertEqual([True, False, True, False], [
            model.inside("archive", "2026-04-01", start), model.inside("archive", "2026-03-31", start),
            model.inside("plans", "2020-01-01", start), model.inside("archive", None, start)])
        self.assertEqual("2020-01-01", model.window_start(["2026-06-30"], "2020-01-01"))
        self.assertIsNone(model.window_start([]))

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
OLD = ("a defect in `src/a.py`: the retry never stops", "the label is cut off in the list",
       "decision: kept as it is")


def document(*lines, date="2026-03-01", extra=""):
    held = "".join(f"- {line}\n" for line in lines)
    return (f"---\ntitle: t\ndate: {date}\n---\n\n## Problem\n\np\n\n{extra}"
            f"## Discoveries\n\n{held}")


class Store(SshOrigin, projects_test.VerbFixture):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(git_mod, "FETCH_TTL_S", -1),
                      mock.patch.dict(os.environ, steps_test.AGENT)):
            patch.start()
            self.addCleanup(patch.stop)

    def add(self, *lines, phase="plans", **kw) -> int:
        locator = GitBackend(self.path).create_spec(phase, document(*lines, **kw))
        return int(locator.rsplit("/", 1)[1].split(".")[0])

    def ok(self, *argv, root=None, exit_code=0):
        code, said = self.fresh(*argv, root=root)
        self.assertEqual(exit_code, code, said)
        return said

    def refused(self, expected, *argv, root=None):
        code, said = self.fresh(*argv, root=root)
        self.assertEqual((2, expected), (code, said.get("code")), said)

    def backlog(self, *argv, exit_code=1):
        return self.ok("findings-backlog", *argv, exit_code=exit_code)

    def register(self, line: dict, severity="low", theme=None) -> str:
        return self.ok("finding-new", "--title", line["text"][:100], "--severity", severity,
                       "--effect", "it breaks for the person", "--recommendation", "repair it",
                       "--stage", "import", "--spec", str(line["spec"]), "--key", line["key"],
                       *(("--theme", theme) if theme else ()), "--where",
                       f"src/{line['hash']}.py:1")["id"]


class Backlog(Store):
    def test_a_store_with_nothing_old_has_nothing_to_do(self):
        self.assertEqual(0, self.backlog(exit_code=0)["remaining"])
        self.add()
        self.assertEqual(0, self.backlog(exit_code=0)["remaining"])

    def test_the_lines_pending_in_order_and_what_is_counted(self):
        newest = self.add("newest one", phase="archive", date="2026-06-30")
        older = self.add("too old one", phase="archive", date="2026-01-01")
        opened = self.add(*OLD, "blocked: waiting")
        kept = self.add("decision: a", "files-added: b.py")
        self.add("unblocked: go")
        said = self.backlog("--batch", "10")
        self.assertEqual([opened, opened, newest], [line["spec"] for line in said["lines"]])
        self.assertEqual((3, 1, "2026-01-01", "2026-04-01"),
                         (said["remaining"], said["older"], said["oldest"], said["since"]))
        self.assertEqual({"count": 1, "ids": [kept]}, said["left"])
        self.assertEqual((2, 1), (said["dropped"]["decision"], said["dropped"]["record"]))
        self.assertEqual(said["lines"][0]["key"], model.line_key(opened, OLD[1]))
        self.assertEqual(4, self.backlog("--since", "2025-01-01")["remaining"])
        self.assertEqual(1, len(self.backlog("--batch", "1")["lines"]))
        self.assertNotIn("lines", self.backlog())
        self.refused("sp-import-invalid", "findings-backlog", "--since", "yesterday")
        self.assertEqual(4, self.ok("findings-backlog", "--since", "2025-01-01",
                                    exit_code=1)["remaining"], older)

    def test_a_registered_line_is_not_pending_and_the_theme_is_read_back(self):
        self.add(*OLD)
        first, second = self.backlog("--batch", "2")["lines"]
        ident = self.register(first, theme="retry")
        said = self.backlog()
        self.assertEqual((1, 1, 1), (said["remaining"], said["registered"], said["openImported"]))
        self.assertEqual([{"theme": "retry", "open": 1}], said["themes"])
        self.assertEqual([ident], [f["id"] for f in
                                   self.ok("findings", "--theme", "retry")["findings"]])
        with_no_cap = self.backlog("--batch", "5")
        self.assertEqual((False, None, 1), (with_no_cap["capped"], with_no_cap["cap"],
                                            len(with_no_cap["lines"])))
        capped = self.backlog("--cap", "1", "--batch", "5", exit_code=0)
        self.assertEqual((True, 1, []), (capped["capped"], capped["remaining"], capped["lines"]))

    def test_sixty_open_imported_findings_stop_nothing_without_a_cap(self):
        self.add(*(f"defect number {n} stays" for n in range(61)))
        for line in self.backlog("--batch", "60")["lines"]:
            self.ok("finding-new", "--title", f"t{line['hash']}", "--severity", "low", "--effect",
                    f"e{line['hash']} x{line['hash'][::-1]}", "--recommendation", "repair it",
                    "--stage", "import", "--spec", str(line["spec"]), "--key", line["key"])
        said = self.backlog("--batch", "5")
        self.assertEqual((60, False, 1, 1), (said["openImported"], said["capped"],
                                             said["remaining"], len(said["lines"])))

    def test_a_spec_being_built_is_deferred(self):
        ident = self.add(*OLD)
        with contextlib.redirect_stdout(io.StringIO()):
            self.ok("claim", "acquire", str(ident))
        said = self.backlog(exit_code=2)
        self.assertEqual((0, 2, 0), (said["remaining"], said["deferred"], said["left"]["count"]))
        self.assertEqual("sp-import-deferred", said["code"])

    def test_a_store_that_is_not_git_cannot_know(self):
        with mock.patch("quenching.specs.commands.findings.open_backend",
                        return_value=(BareStore(), None)):
            self.refused("sp-element-unsupported", "findings-backlog")
        self.refused("sp-import-invalid", "findings-backlog", "--cap", "0")

    def test_a_fetch_that_fails_cannot_know(self):
        self.add(*OLD)
        self.ok("push")
        os.rename(self.remote, self.remote + ".gone")
        code, said = self.fresh("findings-backlog")
        self.assertEqual(2, code, said)

    def test_a_store_that_was_not_reached_gives_no_counts(self):
        self.add(*OLD)
        notice = {"code": "sp-store-read-refused", "refusal": "sp-git-fetch-failed",
                  "message": "the remote was not reached"}
        with mock.patch.object(GitBackend, "read_notice", return_value=notice):
            self.refused("sp-store-read-refused", "findings-backlog")

    def test_the_mcp_answers_the_same(self):
        self.add(*OLD)
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        failed, said = self.mcp("specs_read", "findings_backlog", batch=1)
        self.assertFalse(failed, said)
        self.assertEqual((2, 1), (said["remaining"], len(said["lines"])))

class Marking(Store):
    def test_a_marked_line_is_judged_and_the_run_is_recorded(self):
        spec = self.add(*OLD)
        first, second = self.backlog("--batch", "2")["lines"]
        ident = self.register(first)
        said = self.ok("findings-mark", "--mark", f"{spec}:{second['hash']}=duplicate:{ident}",
                       "--held", "1", "--tokens", "900")
        self.assertEqual((1, 2, 1), (said["marked"], said["run"]["lines"], said["run"]["duplicate"]))
        self.assertEqual("sp-clone-unsure", self.backlog(exit_code=2)["code"], "the mark was not sent")
        self.ok("push")
        after = self.backlog(exit_code=0)
        self.assertEqual((0, 1, 1), (after["remaining"], after["judged"], after["registered"]))
        self.assertEqual({"count": 1, "lines": 2, "held": 1, "measured": 1, "tokens": 900}, after["runs"])
        self.ok("findings-mark", "--held", "3")
        self.ok("push")
        self.assertEqual({"count": 2, "lines": 5, "held": 4, "measured": 1, "tokens": 900},
                         self.backlog(exit_code=0)["runs"])

    def test_what_is_wrong_is_refused_and_nothing_is_written(self):
        spec = self.add(*OLD)
        line = self.backlog("--batch", "1")["lines"][0]
        before = GitBackend(self.path)._view().blobs
        for code, argv in (
                ("sp-import-invalid", ("--mark", "x")),
                ("sp-import-invalid", ("--mark", f"{spec}:{line['hash']}=holds")),
                ("sp-import-invalid", ("--held", "-1")),
                ("sp-import-unknown-line", ("--mark", f"{spec}:{'0' * 12}=noise")),
                ("sp-import-unknown-line", ("--mark", f"99:{line['hash']}=noise")),
                ("sp-unknown-finding", ("--mark", f"{spec}:{line['hash']}=duplicate:nope"))):
            with self.subTest(argv=argv):
                self.refused(code, "findings-mark", *argv)
        self.assertEqual(before, GitBackend(self.path)._view().blobs)

    def test_two_clones_keep_both_marks_and_both_runs(self):
        spec = self.add(*OLD)
        first, second = self.backlog("--batch", "2")["lines"]
        self.ok("push")
        other = self._repo("other", {})
        self.ok("findings-mark", "--mark", f"{spec}:{first['hash']}=noise")
        self.ok("findings-mark", "--mark", f"{spec}:{second['hash']}=stale", root=other)
        self.ok("push")
        self.ok("push", root=other)
        said = self.ok("findings-backlog", root=other)
        self.assertEqual((2, 0, 2), (said["judged"], said["remaining"], said["runs"]["count"]))

class Moving(Store):
    def text(self, spec) -> str:
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        return GitBackend(self.path).read_spec(spec)[0]["text"]

    def sections(self, spec) -> dict:
        return {name: held["body"].strip() for name, held in
                parse_sections(body_after_frontmatter(self.text(spec))).items()}

    def test_the_lines_go_to_their_sections_and_block_lines_stay(self):
        design = "## Design\n\n- a choice of the design\n\n"
        spec = self.add(*OLD, "blocked: waiting", "files-added: b.py", "a twin of one",
                        extra=design)
        lines = {one["text"]: one for one in self.backlog("--batch", "9")["lines"]}
        ident = self.register(lines[OLD[0]])
        self.assertEqual([], self.backlog()["movable"])
        self.refused("sp-import-unjudged", "findings-move", str(spec))
        self.ok("findings-mark", "--mark", f"{spec}:{lines[OLD[1]]['hash']}=noise",
                "--mark", f"{spec}:{lines['a twin of one']['hash']}=duplicate:{ident}")
        self.assertEqual([spec], self.backlog(exit_code=2)["movable"], "the counts go with the refusal")
        said = self.ok("findings-move", str(spec))
        self.assertEqual({"decisions": 1, "removed": 2, "blocks": 1, "execution": 2},
                         said["moved"])
        held = self.sections(spec)
        self.assertEqual("- blocked: waiting", held["Discoveries"])
        self.assertEqual(f"- {OLD[1]}\n- files-added: b.py", held["Execution"])
        self.assertIn("- a choice of the design", held["Design"])
        self.assertIn(f"### Decisions during the build\n\n- {OLD[2]}", held["Design"])
        self.ok("push")
        self.assertEqual(0, self.backlog(exit_code=0)["remaining"])

    def test_the_heading_goes_with_no_block_line(self):
        spec = self.add("files-added: b.py")
        self.ok("findings-move", str(spec))
        held = self.sections(spec)
        self.assertNotIn("Discoveries", held)
        self.assertEqual("- files-added: b.py", held["Execution"])
        self.assertTrue(self.ok("findings-move", str(spec))["already"])

    def test_an_archived_a_claimed_and_a_foreign_store_are_refused(self):
        old = self.add("files-added: b.py", phase="archive")
        claimed = self.add("files-added: b.py")
        with contextlib.redirect_stdout(io.StringIO()):
            self.ok("claim", "acquire", str(claimed))
        before = [self.text(old), self.text(claimed)]
        self.refused("sp-import-archived", "findings-move", str(old))
        self.refused("sp-import-building", "findings-move", str(claimed))
        self.assertEqual(before, [self.text(old), self.text(claimed)])
        with mock.patch("quenching.specs.commands.findings.open_backend",
                        return_value=(BareStore(), None)):
            self.refused("sp-element-unsupported", "findings-move", str(old))

class UpgradeAction(Store):
    def answers(self, path=None) -> list:
        action = upgrade.load(PLUGIN_ROOT)["3127-extract-old-findings"]
        return [deploy_upgrade.run_check(check, pathlib.Path(path or self.path))
                for check in (action.done, action.applies)]

    def test_empty_pending_and_not_migrated(self):
        self.assertEqual([("yes", 0), ("no", 0)], self.answers())
        self.add(*OLD)
        self.ok("push")
        self.assertEqual([("no", 1), ("yes", 1)], self.answers())
        tracker = self._repo("b", {}, backend="github")
        self.assertEqual([("unknown", 2), ("unknown", 2)], self.answers(tracker))


if __name__ == "__main__":
    unittest.main()
