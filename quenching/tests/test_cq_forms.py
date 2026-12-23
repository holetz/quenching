"""Each accepted form of a `cq` call means exactly what the canonical one does.

One table per pillar of (accepted form, canonical form); both run through the pillar's `main` and
must give the same exit and output.
"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _paths  # noqa: F401 — must precede the `quenching` import; see its docstring
from quenching.components.commands import cli as components_cli
from quenching.components.commands.cli import main as components_main
from quenching import git
from quenching.git import pull
from quenching.session.commands import cli as session_cli
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import fields, granular, task
from quenching.specs.commands import cli as specs_cli


def run(main, argv):
    """`(exit, stdout, stderr)` of one call."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(argv)
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), err.getvalue()


class Forms(unittest.TestCase):
    def assert_same(self, main, pairs):
        for form, canonical in pairs:
            with self.subTest(form=form):
                self.assertEqual(run(main, form), run(main, canonical))

    def assert_usage(self, main, argv, *named):
        code, out, err = run(main, argv)
        self.assertEqual((code, out), (3, ""), err)
        for text in named:
            self.assertIn(text, err)


class ComponentsRead(Forms):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.doc = str(Path(tmp.name) / "d.md")
        Path(self.doc).write_text("# T\n\n## A\n\none\n\n## B\n\ntwo\n", encoding="utf-8")

    def test_positional_sections_and_the_singular_flag(self):
        d, both = self.doc, ["--sections", "§A", "--sections", "§B"]
        self.assert_same(components_main, [
            (["read", d, "§A", "§B"], ["read", d, *both]),
            (["read", d, "--section", "§A", "--section=§B"], ["read", d, *both]),
            (["read", d, "§A", "--json"], ["read", d, "--sections", "§A", "--json"]),
            (["read", d, "A,B"], ["read", d, "--sections", "A,B"]),
            (["read", d, "§A", "--sections", "§A"], ["read", d, "--sections", "§A"]),
            (["read", d, "§A", "§A"], ["read", d, "--sections", "§A"]),
            (["read", d, "§Z"], ["read", d, "--sections", "§Z"]),
        ])
        self.assertIn("two", run(components_main, ["read", d, "§A", "§B"])[1])

    def test_what_follows_a_double_dash_stays(self):
        self.assert_usage(components_main, ["read", self.doc, "--", "§A"], "§A")


class SessionReads(Forms):
    """The handlers only print what they were handed, so equal output is an equal call."""

    def setUp(self):
        def seen(args):
            print(sorted((k, v) for k, v in vars(args).items() if k != "func"))
            return 0

        for verb in components_cli.SESSION_VERBS:
            patch = mock.patch.object(session_cli, f"cmd_{verb}", seen)
            patch.start()
            self.addCleanup(patch.stop)

    def test_joined_verbs_and_the_transcript_flag(self):
        pairs = []
        for verb in components_cli.SESSION_VERBS:
            pairs += [([f"session-{verb}"], ["session", verb]),
                      ([f"session_{verb}", "--json"], ["session", verb, "--json"])]
        for verb in ("list", "digest", "cost", "context"):
            pairs += [(["session", verb, "--transcript", "ses_1"], ["session", verb, "ses_1"]),
                      (["session", verb, "--transcript=ses_1", "ses_1"], ["session", verb, "ses_1"])]
        pairs.append((["session", "--json", "digest", "--transcript", "s"],
                      ["session", "--json", "digest", "s"]))
        pairs.append((["session-digest", "--transcript", "s", "--cap", "3"],
                      ["session", "digest", "s", "--cap", "3"]))
        self.assert_same(components_main, pairs)
        self.assertIn("ses_1", run(components_main, ["session", "list", "--transcript", "ses_1"])[1])

    def test_two_transcripts_refuse(self):
        self.assert_usage(components_main, ["session", "digest", "a", "--transcript", "b"],
                          "a", "b")


def printing(main_args):
    """A handler that only prints what it was handed, so equal output is an equal call."""
    print(sorted((k, v) for k, v in vars(main_args).items() if k != "func"))
    return 0


class GitTargets(Forms):
    URL = "https://github.com/o/r/pull/12"

    def test_positional_targets(self):
        url = self.URL
        with mock.patch.dict(git.DISPATCH, {"pr": printing, "push": printing}):
            self.assert_same(git.main, [
                (["pr", "view", "12"], ["pr", "view", "--number", "12"]),
                (["pr", "view", url, "--json"], ["pr", "view", "--url", url, "--json"]),
                (["pr", "checks", "12"], ["pr", "checks", "--number", "12"]),
                (["pr", "checks", url], ["pr", "checks", "--url", url]),
                (["pr", "merge", url, "--wait", "9"], ["pr", "merge", "--url", url, "--wait", "9"]),
                (["push", "plan/x"], ["push", "--branch", "plan/x"]),
                (["push", "--remote", "up", "plan/x"], ["push", "--branch", "plan/x", "--remote", "up"]),
                (["pr", "view", "12", "--number=12"], ["pr", "view", "--number", "12"]),
                (["push", "b", "--branch", "b"], ["push", "--branch", "b"]),
            ])

    def test_two_targets_refuse(self):
        for argv in (["pr", "view", "1", "--number", "2"], ["push", "a", "b"],
                     ["pr", "merge", "u1", "--url", "u2"]):
            with self.subTest(argv=argv):
                code, out, err = run(git.main, argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("given twice and differs", err)

    def view(self, argv, url=URL):
        read = {"ok": True, "provider": "github", "number": 12, "url": url, "state": "OPEN",
                "base": "develop", "head": "plan/x"}
        with mock.patch.object(pull, "_read_pr", return_value=read):
            return run(git.main, ["pr", "view", *argv])

    def test_a_url_reads_the_pr_its_number_reads(self):
        self.assertEqual(self.view([self.URL, "--json"]), self.view(["--number", "12", "--json"]))
        self.assertEqual(self.view([self.URL])[0], 0)

    def test_view_refuses_a_foreign_url_and_neither_or_both(self):
        for argv, message in ((["https://github.com/o/other/pull/12"], "not a pull request of this"),
                              (["nope"], "not a pull-request URL"),
                              ([], "exactly one of"), (["12", self.URL], "exactly one of")):
            with self.subTest(argv=argv):
                code, out, err = self.view(argv)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, err)

    def test_azure_urls_match_across_their_spellings(self):
        here = "https://dev.azure.com/org/My%20P/_git/r/pullrequest/12"
        self.assertEqual(self.view(["https://org.visualstudio.com/My%20P/_git/r/pullrequest/12"],
                                   here)[0], 0)


class Specs(Forms):
    """The handlers only print what they were handed, so equal output is an equal call."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        patch = mock.patch.dict(specs_cli.DISPATCH, {
            verb: lambda args, root, out: printing(args)
            for verb in ("record", "section", "discover", "show", "status")})
        patch.start()
        self.addCleanup(patch.stop)

    def main(self, argv):
        return specs_cli.main(["--root", self.root, *argv])


class SpecsWrites(Specs):
    def test_record_pairs(self):
        base = ["record", "5", "refined"]
        self.assert_same(self.main, [
            ([*base, "--by", "me"], [*base, "--set", "by=me"]),
            ([*base, "--by=me", "--json"], [*base, "--set", "by=me", "--json"]),
            ([*base, "mode=compose", "date=2026-01-01"],
             [*base, "--set", "mode=compose", "--set", "date=2026-01-01"]),
            ([*base, "--field", "mode=compose", "--field=a=b=c"],
             [*base, "--set", "mode=compose", "--set", "a=b=c"]),
            ([*base, "--set", "mode=x", "mode=x"], [*base, "--set", "mode=x"]),
            ([*base, "--set=mode=x", "--field", "mode=x"], [*base, "--set", "mode=x"]),
            (["record", "--spec", "5", "refined", "mode=x"], [*base, "--set", "mode=x"]),
            ([*base, "--supersede", "a=b", "work=w"],
             [*base, "--supersede", "a=b", "--set", "work=w"]),
        ])

    def test_section_headings(self):
        both = ["section", "5", "Problem,Proposal"]
        self.assert_same(self.main, [
            (["section", "5", "--heading", "Problem"], ["section", "5", "Problem"]),
            (["section", "5", "--headings=Problem,Proposal"], both),
            (["section", "5", "--heading", "Problem", "--heading", "Proposal"], both),
            (["section", "5", "Problem", "Proposal"], both),
            (["section", "5", "Problem", "Proposal", "--write"], [*both, "--write"]),
            (["section", "5", "--json", "Problem", "Proposal"], [*both, "--json"]),
            (["section", "--spec", "5", "Problem", "Proposal"], both),
            (["section", "--spec", "5", "--heading", "Problem"], ["section", "5", "Problem"]),
            (["section", "5", "Problem", "--heading", "Problem"], ["section", "5", "Problem"]),
        ])

    def test_discover_text(self):
        plain = ["discover", "5", "a finding"]
        self.assert_same(self.main, [
            (["discover", "5", "--text", "a finding"], plain),
            (["discover", "5", "--text=a finding", "--json"], [*plain, "--json"]),
            (["discover", "--spec", "5", "--text", "a finding"], plain),
            (["discover", "5", "a finding", "--text", "a finding"], plain),
            (["discover", "5", "--text=-x"], ["discover", "5", "--", "-x"]),
        ])

    def test_two_values_refuse(self):
        for argv in (["record", "5", "refined", "--by", "a", "--set", "by=b"],
                     ["record", "5", "refined", "mode=a", "--field", "mode=b"],
                     ["section", "5", "Problem", "--heading", "Proposal"],
                     ["discover", "5", "one", "--text", "two"],
                     ["section", "5", "--spec", "6", "Problem", "Proposal"]):
            with self.subTest(argv=argv):
                self.assert_usage(self.main, argv, "differ")


class SpecsReadAliases(Specs):
    def test_read_and_epic_progress(self):
        self.assert_same(self.main, [
            (["read", "5"], ["show", "5"]),
            (["read", "--spec", "5", "--full", "--json"], ["show", "--spec", "5", "--full", "--json"]),
            (["epic", "progress", "5"], ["status", "5"]),
            (["epic-progress", "5", "--json"], ["status", "5", "--json"]),
        ])

    def test_no_write_verb_has_a_second_name(self):
        for verb in ("create", "section-write", "pr-create"):
            with self.subTest(verb=verb):
                self.assertNotEqual(run(self.main, [verb, "5"])[0], 0)


class NoOptionAsValue(Forms):
    """A flag followed by another option has no value: the call is refused and writes nothing."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.backend = MemoryBackend()
        self.backend.create_spec(
            "plans", "---\ntitle: probe\n---\n\n# probe\n\n## Problem\n\nold\n")
        self.id = str(max(self.backend.docs))
        for module in (fields, granular, task):
            patch = mock.patch.object(module, "open_backend",
                                      lambda _root: (self.backend, {}))
            patch.start()
            self.addCleanup(patch.stop)

    def main(self, argv, stdin=""):
        stream = io.StringIO(stdin)
        with mock.patch("sys.stdin", stream):
            return run(lambda a: specs_cli.main(["--root", self.root, *a]), argv)

    def assert_nothing_written(self, argv, code, stdin=""):
        before = repr(self.backend.docs)
        got, out, err = self.main(argv, stdin)
        self.assertEqual(got, code, (argv, out, err))
        self.assertEqual(repr(self.backend.docs), before, argv)

    def test_discover(self):
        for argv in (["discover", self.id, "--text", "--json"],
                     ["discover", "--spec", "--json", "a finding"],
                     ["discover", "--spec=--json", "a finding"]):
            with self.subTest(argv=argv):
                self.assert_nothing_written(argv, 3)
        self.assertEqual(self.main(["discover", self.id, "--text=--json"])[0], 0)
        self.assertIn("- --json", repr(self.backend.docs))

    def test_record(self):
        base = ["record", self.id, "refined"]
        for argv in ([*base, "--by", "--json"], [*base, "--field", "--json"],
                     [*base, "mode=x", "--by", "--json"]):
            with self.subTest(argv=argv):
                self.assert_nothing_written(argv, 3)

    def test_section(self):
        for flag in ("--heading", "--headings"):
            with self.subTest(flag=flag):
                self.assert_nothing_written(["section", self.id, flag, "--write"], 3, "new\n")

    def test_task(self):
        self.assert_nothing_written(["task", "--spec", "--json", "--check", "1.1"], 3)

    def test_two_titles_with_a_wrong_one_or_a_short_stream_write_nothing(self):
        both = "## Problem\n\nnew\n\n## Proposal\n\nmore\n"
        self.assert_nothing_written(["section", self.id, "Problem", "Nope", "--write"], 2, both)
        self.assert_nothing_written(["section", self.id, "Problem", "Proposal", "--write"], 2,
                                    "## Problem\n\nnew\n")
        self.assertEqual(self.main(["section", self.id, "Problem", "Proposal", "--write"], both)[0],
                         0)


class GitNoOptionAsValue(Forms):
    """The git verbs that write: the handler is never reached."""

    def test_specs_push_and_merge(self):
        for verb, argv in (("specs", ["specs", "--branch", "--json", "--add", "1"]),
                           ("push", ["push", "--branch", "--json"]),
                           ("pr", ["pr", "merge", "--url", "--json"])):
            handler = mock.Mock(return_value=0)
            with self.subTest(argv=argv), mock.patch.dict(git.DISPATCH, {verb: handler}):
                self.assertNotEqual(run(git.main, argv)[0], 0)
                handler.assert_not_called()


class SessionNoOptionAsValue(Forms):
    def test_transcript(self):
        self.assert_usage(components_main, ["session", "digest", "--transcript", "--json"],
                          "--transcript")


if __name__ == "__main__":
    unittest.main()
