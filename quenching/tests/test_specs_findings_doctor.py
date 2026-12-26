"""What `cq specs doctor` says of the registry of findings (spec 3122): the ones nobody can read and
the ids in both folders, the closed ones by their path alone."""

import unittest
from unittest import mock

import _paths  # noqa: F401
import test_specs_findings as findings_test
from quenching.specs import elements
from quenching.specs.backends.git import GitBackend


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


if __name__ == "__main__":
    unittest.main()
