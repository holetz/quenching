"""What `cq specs doctor` says of the registry of findings (spec 3122): the ones nobody can read and
the ids in both folders, the closed ones by their path alone."""

import contextlib
import io
import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as findings_test
import test_specs_findings_log as log_test
from _ssh_origin import SshOrigin
from quenching.specs import elements
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli, promote
from quenching.specs.parse.edit import upsert_section


class Doctor(findings_test.Verbs):
    def found(self):
        return {f["id"]: (f["code"], f["severity"], f["remedy"])
                for f in self.fresh("doctor")[1]["findings"] if "finding" in f["message"]}

    def put(self, path, text):
        GitBackend(self.path)._store(lambda view: ({path: text}, None), "a hand edit")

    def test_a_whole_registry_says_nothing(self):
        self.new("one", "low")
        self.ok("finding-set", self.new("two", "low", "session"), "--dismiss", "by design")
        self.assertEqual({}, self.found())

    def test_an_unreadable_one_is_named_and_the_others_are_not(self):
        good, broken, odd = (self.new(name, "low", "session") for name in ("one", "two", "three"))
        self.put(elements.element_path("finding", broken), "{")
        GitBackend(self.path).update_element("finding", odd, lambda f, _: (
            {**f, "severity": "urgent"}, None))
        found = self.found()
        self.assertEqual({broken, odd}, set(found))
        self.assertEqual({("sp-element-unreadable", "warn")}, {f[:2] for f in found.values()})
        self.assertNotIn(good, found)

    def test_one_in_both_folders_is_named_and_the_remedy_leaves_one_file(self):
        ident = self.new("one", "low", "session")
        text = GitBackend(self.path)._view()
        open_path, closed_path = elements.finding_paths(ident)
        text = GitBackend(self.path)._readable([text.blobs[open_path]])[text.blobs[open_path]]
        self.ok("finding-set", ident, "--dismiss", "by design")
        self.put(open_path, text)
        code, severity, remedy = self.found()[ident]
        self.assertEqual(("sp-finding-both-folders", "warn"), (code, severity))
        self.assertIn(f"cq specs finding-set {ident} --reopen", remedy)
        self.ok("finding-set", ident, "--reopen", "the defect is back")
        view = GitBackend(self.path)._view()
        self.assertEqual((True, False), (open_path in view, closed_path in view))
        self.assertEqual({}, self.found())

    def test_a_closed_one_is_never_read(self):
        self.new("one", "low", "session")
        ident = self.new("two", "low", "session")
        self.ok("finding-set", ident, "--dismiss", "by design")
        view = GitBackend(self.path)._view()
        closed = view.blobs[elements.finding_paths(ident)[1]]
        real, asked = GitBackend._git, []

        def git(this, *argv, **kw):
            if argv[0] == "cat-file":
                asked.extend((kw.get("stdin") or "").split())
            return real(this, *argv, **kw)
        with mock.patch.object(GitBackend, "_git", git):
            self.found()
        self.assertTrue(asked)
        self.assertNotIn(closed, asked)


class UnreadableInTheLog(SshOrigin, log_test.LogVerbs):
    def broken(self, spec="2", title="one"):
        ident = self.taken(title, spec=spec)
        GitBackend(self.path)._store(
            lambda view: ({elements.element_path("finding-log", f"{spec}.{ident}"): "no json"}, None),
            "a hand edit")
        return ident

    def closable(self, spec="2"):
        """Fill what the gate of the archive asks of a spec."""
        backend = GitBackend(self.path)
        for heading in ("Problem", "Outcome"):
            info = backend.read_spec(int(spec))[0]
            backend.write_spec(info, upsert_section(info, heading, f"## {heading}\n\nsaid\n")[0])
        backend.push()

    def named(self):
        return {f["id"] for f in self.fresh("doctor")[1]["findings"]
                if f["code"] == "sp-element-unreadable"}

    def test_doctor_names_one_of_the_log(self):
        lost, good = self.broken(), self.taken("two")
        self.assertIn(lost, self.named())
        self.assertNotIn(good, self.named())

    def test_the_promote_says_which_one_it_did_not_settle(self):
        lost, good = self.broken(), self.taken("two")
        self.closable()
        said = self.ok("promote", "2", "--to", "archive", "--outcome", "abandoned")
        self.assertEqual(1, len([w for w in said["warn"] if lost in w]))
        self.assertEqual("open", self.state(good))

    def test_the_promote_of_another_spec_does_not_name_it(self):
        lost = self.broken(spec="3")
        self.closable()
        said = self.ok("promote", "2", "--to", "archive", "--outcome", "abandoned")
        self.assertEqual([], [w for w in said["warn"] if lost in w])

    def test_the_outcome_recorded_later_says_it_too(self):
        lost = self.broken()
        self.archive("2", outcome=None)
        said = self.ok("promote", "2", "--outcome", "abandoned")
        self.assertEqual(1, len([w for w in said["warn"] if lost in w]))

    def said(self, *argv):
        """`(exit, stdout)` of the verb as a person reads it."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--root", self.path, *argv])
        return code, out.getvalue()

    def test_findings_held_as_text_names_it_and_points_to_doctor(self):
        """Review 1: same store, `cq specs findings --held` as text."""
        lost = self.broken()
        code, said = self.said("findings", "--held")
        self.assertEqual(0, code)
        self.assertIn(f"not read: {lost} — `cq specs doctor`", said)

    def test_findings_held_as_text_of_a_whole_log_names_nothing(self):
        self.taken()
        code, said = self.said("findings", "--held")
        self.assertEqual((0, "#2: 1"), (code, said.strip()))

    def merged(self):
        """Spec 2 isolated and ready to be archived by `reconcile`, its merge taken as proven."""
        self.closable()
        self.ok("record", "2", "branch", "--set", "work=plan/2-x", "--set", "base=main")
        self.enterContext(mock.patch.object(promote, "merge_evidence", return_value=(True, "fixture")))

    def test_reconcile_keeps_the_warning_of_its_promote(self):
        """Review 1: spec 2 merged with an Outcome and an unreadable log finding."""
        lost = self.broken()
        self.merged()
        [row] = self.ok("reconcile", "--write")["specs"]
        self.assertEqual("archived", row["action"])
        self.assertEqual(1, len([w for w in row.get("warn", ()) if lost in w]))

    def test_reconcile_of_a_whole_log_warns_of_no_finding(self):
        self.taken()
        self.merged()
        [row] = self.ok("reconcile", "--write")["specs"]
        self.assertEqual([], [w for w in row.get("warn", ()) if "finding" in w])

    def test_findings_log_names_it_and_owes_nothing(self):
        lost = self.broken()
        self.ok("push")
        said = self.ok("findings-log")
        self.assertEqual(([lost], 0), (said.get("unreadable"), said["findings"]))

    def test_a_whole_log_adds_nothing_to_findings_log(self):
        self.taken()
        self.assertNotIn("unreadable", self.ok("findings-log"))


if __name__ == "__main__":
    unittest.main()
