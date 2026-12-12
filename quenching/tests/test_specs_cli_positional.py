"""`show`, `status` and `parallel` take the spec id positionally as well as through `--spec`.

`section` and `promote` already took it positionally; callers mixed the two forms and bounced off
`required: --spec`. Both forms must mean the same, a conflict must refuse, and `status` keeps
working with `--epic` and no id.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import _paths  # must precede the `quenching` import; see its docstring
from quenching.specs.commands.cli import SPEC_POSITIONAL, build_parser


def parse(*argv):
    parser, _ = build_parser()
    return parser.parse_args(list(argv))


class PositionalSpecId(unittest.TestCase):
    def test_the_three_verbs_accept_the_id_positionally(self):
        for verb in SPEC_POSITIONAL:
            self.assertEqual(parse(verb, "1192").spec_id, "1192")

    def test_the_spec_flag_still_parses(self):
        for verb in SPEC_POSITIONAL:
            args = parse(verb, "--spec", "1192")
            self.assertEqual(args.spec, "1192")
            self.assertIsNone(args.spec_id)

    def test_status_keeps_its_epic_alternative(self):
        args = parse("status", "--epic", "1197")
        self.assertIsNone(args.spec_id)
        self.assertEqual(args.epic, "1197")

    def test_show_options_follow_the_positional(self):
        self.assertEqual(parse("show", "1192", "--task", "1.1").task, ["1.1"])


class Folding(unittest.TestCase):
    """`main` folds the positional into `args.spec`; exercised through the entry point."""

    def run_main(self, *argv):
        import contextlib
        import io
        from quenching.specs.commands.cli import main
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            try:
                code = main(["--root", "/nonexistent-root", *argv])
            except SystemExit as e:
                code = e.code
        return code, err.getvalue()

    def test_a_missing_id_refuses_naming_both_forms(self):
        code, err = self.run_main("show")
        self.assertNotEqual(code, 0)
        self.assertIn("--spec", err)

    def test_two_different_ids_refuse(self):
        code, err = self.run_main("parallel", "1", "--spec", "2")
        self.assertNotEqual(code, 0)
        self.assertIn("differs", err)


if __name__ == "__main__":
    unittest.main()


class RootOption(unittest.TestCase):
    """`--root` after the verb: `status`, `show` and `section` read that repository from any cwd."""

    def test_the_three_read_verbs_parse_a_verb_level_root(self):
        for verb in ("status", "show", "section"):
            self.assertEqual(parse(verb, "1192", "--root", "/r").root, "/r")

    def test_a_verb_level_root_wins_over_the_global_one(self):
        self.assertEqual(parse("--root", "/a", "status", "1", "--root", "/b").root, "/b")

    def test_the_global_root_survives_when_the_verb_has_none(self):
        self.assertEqual(parse("--root", "/a", "status", "1").root, "/a")

    def test_no_root_at_all_leaves_the_cwd_to_decide(self):
        self.assertIsNone(parse("status", "1").root)

    def test_status_reads_the_named_repository_from_another_cwd(self):
        cq = os.path.join(os.path.dirname(os.path.abspath(_paths.__file__)),
                          "..", "assets", "bin", "cq")
        repo = os.path.abspath(os.path.join(os.path.dirname(cq), "..", "..", ".."))

        def code(*extra, cwd):
            proc = subprocess.run([sys.executable, cq, "specs", "status", "--spec", "1", *extra,
                                   "--json"], cwd=cwd, capture_output=True, text=True)
            self.assertNotIn("unrecognized arguments", proc.stderr)
            return json.loads(proc.stdout).get("code")

        with tempfile.TemporaryDirectory() as other:
            subprocess.run(["git", "init", "-q", other], check=True)
            self.assertEqual(code(cwd=other), "sp-provider-unknown")
            self.assertNotEqual(code("--root", repo, cwd=other), "sp-provider-unknown")


def folded(*argv):
    """What `main` parses: `--spec` folded into the positional of the verbs that take it so."""
    from quenching.common.output import fold_option
    from quenching.specs.commands.cli import _id_first
    parser, sub = build_parser()
    return parser.parse_args(fold_option(list(argv), parser, _id_first(sub), "--spec", r"\d+"))


class OneShapeForTheId(unittest.TestCase):
    """bricksmith #460: every verb that takes the spec id takes it positionally and as `--spec`."""

    def test_the_spec_flag_reaches_the_verbs_that_take_the_id_positionally(self):
        args = folded("record", "--spec", "440", "refined", "--set", "mode=compose")
        self.assertEqual((args.spec, args.name, args.set), ("440", "refined", ["mode=compose"]))
        args = folded("section", "--spec=440", "Problem")
        self.assertEqual((args.spec, args.heading), ("440", "Problem"))
        args = folded("--root", "/r", "discover", "--spec", "440", "a finding")
        self.assertEqual((args.spec, args.text), ("440", "a finding"))
        self.assertEqual(folded("promote", "--spec", "440", "--to", "plans").spec, "440")

    def test_the_same_id_both_ways_counts_once(self):
        args = folded("record", "440", "run", "--spec", "440")
        self.assertEqual((args.spec, args.name), ("440", "run"))
        args = folded("section", "440", "--spec", "440")
        self.assertEqual((args.spec, args.heading), ("440", None))

    def test_two_different_ids_refuse_as_a_usage_error(self):
        import contextlib
        import io
        for argv in (("record", "441", "run", "--spec", "440"), ("promote", "441", "--spec", "440")):
            with contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as stop:
                folded(*argv)
            self.assertEqual(stop.exception.code, 3)
            self.assertIn("differs", err.getvalue())

    def test_the_flag_only_verbs_take_the_id_positionally(self):
        self.assertEqual(folded("validate", "440").spec_id, "440")
        args = folded("task", "440", "--check", "1.1")
        self.assertEqual((args.spec_id, args.check), ("440", "1.1"))
        self.assertEqual(folded("artifact", "read", "440", "--name", "n").spec_id, "440")
        self.assertEqual(folded("handoff", "write", "440", "--from", "h.md").spec_id, "440")

    def test_a_verb_without_the_id_is_left_as_given(self):
        self.assertEqual(folded("list", "--phase", "plans").phase, "plans")
        self.assertEqual(folded("link", "add", "1", "2").spec, "2")


class IdWithSeveralPositionals(unittest.TestCase):
    """`discover` has two positionals (id, text): a conflicting id still refuses, and a lone
    positional beside `--spec` is the text, never a second id."""

    def test_two_different_ids_refuse_when_every_slot_is_given(self):
        with self.assertRaises(SystemExit):
            folded("discover", "5", "finding", "--spec", "6")

    def test_equal_ids_count_once(self):
        args = folded("discover", "5", "finding", "--spec", "5")
        self.assertEqual((args.spec, args.text), ("5", "finding"))

    def test_a_lone_positional_beside_the_flag_is_the_text(self):
        args = folded("discover", "finding", "--spec", "6")
        self.assertEqual((args.spec, args.text), ("6", "finding"))

    def test_an_id_shaped_positional_beside_a_different_flag_refuses(self):
        import contextlib
        import io
        for argv in (("section", "560", "--spec", "585"), ("discover", "5", "--spec", "6")):
            with contextlib.redirect_stderr(io.StringIO()) as err, \
                    self.assertRaises(SystemExit) as stop:
                folded(*argv)
            self.assertEqual(stop.exception.code, 3)
            self.assertIn("differs", err.getvalue())

    def test_a_digits_only_text_takes_the_explicit_form(self):
        args = folded("discover", "6", "5")
        self.assertEqual((args.spec, args.text), ("6", "5"))
