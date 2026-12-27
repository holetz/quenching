"""The deploy changes only quenching's own entry in the files it merges into: every other byte of
the user's file survives a write, a second write and a removal, whatever its line endings."""
from __future__ import annotations

import contextlib
import io
import json
import os
import pathlib
import random
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401

from quenching.deploy import tree as deploy_tree  # noqa: E402
from quenching.deploy.cli import main as deploy_main  # noqa: E402

try:
    from quenching.deploy import keep  # noqa: E402
except ImportError:  # the proof base has no such module; the deploy's own tests still run there
    keep = None

MCP, CODEX = ".mcp.json", ".codex/config.toml"
OPENCODE, SETTINGS = "opencode.json", ".claude/settings.json"
# Four-space indentation, an inline array, a blank line, an escape and an unusual number: what a
# rewrite of the whole document would lose.
FILES = {
    MCP: '{\n    "mcpServers": {\n        "mine": {"command": "x", "args": ["a", "b"]}\n    },\n\n'
         '    "note": "caf\\u00e9",\n    "ratio": 1.50\n}\n',
    OPENCODE: '{\n    "$schema": "https://opencode.ai/config.json",\n    "theme": "mine",\n'
              '    "permission": {\n        "bash": {"rm *": "deny"}\n    }\n}\n',
    SETTINGS: '{\n    "permissions": {\n        "allow": ["Bash(ls:*)", "Read(x)"],\n'
              '        "deny": []\n    },\n    "hooks": {\n        "Stop": [\n'
              '            {"hooks": [{"type": "command", "command": "mine.sh"}]}\n        ]\n'
              '    }\n}\n',
    CODEX: '# mine   here\nmodel = "x"\n\n[mcp_servers.mine]\ncommand = "y"  # keep\n',
}
AGENTS = "# Mine\n\nText.\n"


def crlf(text):
    return text.replace("\n", "\r\n")


def mixed(text, every=3):
    """CRLF on most lines, LF on one in `every`."""
    lines = text.split("\n")
    return "".join(line + ("\n" if at % every == 1 else "\r\n") for at, line in enumerate(lines[:-1])) + lines[-1]


def copy_source(source, into):
    """A copy of what the deploy reads: `source` (the `quenching/` folder) and the guard plugin
    beside it. Returns the copied source."""
    skip = shutil.ignore_patterns("__pycache__", "tests", "node_modules")
    copied = into / source.name
    shutil.copytree(source, copied, ignore=skip)
    guard = source.parent / "integrations" / "opencode-guard"
    if guard.is_dir():
        shutil.copytree(guard, into / "integrations" / "opencode-guard", ignore=skip)
    return copied


@contextlib.contextmanager
def frozen_source():
    """The deploy reads a copy of its source, taken once, while this lasts."""
    with tempfile.TemporaryDirectory() as tmp:
        copied = copy_source(deploy_tree.source_root(), pathlib.Path(tmp))
        with mock.patch.object(deploy_tree, "source_root", return_value=copied):
            yield


class TheDeploy(unittest.TestCase):
    """Two deploys of one test must read the same bytes, and the checkout's own source may be
    edited while the suite runs, so these read a frozen copy of it."""

    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(frozen_source())

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = pathlib.Path(tmp.name) / "repo"
        self.target.mkdir()
        subprocess.run(["git", "-C", str(self.target), "init", "-q"], check=True, capture_output=True)
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(pathlib.Path(tmp.name) / "xdg"),
                                           "OPENCODE_CONFIG": ""})
        env.start()
        self.addCleanup(env.stop)
        precompile = mock.patch("quenching.deploy.cli._precompile", return_value=None)
        precompile.start()
        self.addCleanup(precompile.stop)

    def deploy(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = deploy_main(["--target", str(self.target), *argv, "--json"])
        return code, json.loads(out.getvalue() or "{}")

    def put(self, texts):
        for rel, text in texts.items():
            (self.target / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.target / rel).write_bytes(text.encode("utf-8"))

    def read(self, rel):
        return (self.target / rel).read_bytes().decode("utf-8")

    def cycle(self, style):
        files = {rel: style(text) for rel, text in {**FILES, "AGENTS.md": AGENTS}.items()}
        self.put(files)
        self.assertEqual(0, self.deploy("--write")[0])
        after = {rel: self.read(rel) for rel in files}
        self.assertEqual(files["AGENTS.md"], after["AGENTS.md"])
        for rel in FILES:
            with self.subTest(rel=rel):
                self.assertIn("quenching", after[rel])
                lost = self.lost(files[rel], after[rel])
                self.assertEqual([], lost)
        code, report = self.deploy("--check")
        self.assertEqual((0, []), (code, report["changes"]))
        self.assertEqual(0, self.deploy("--write")[0])
        self.assertEqual(after, {rel: self.read(rel) for rel in files})
        self.assertEqual(0, self.deploy("--remove", "--write")[0])
        for rel, text in files.items():
            with self.subTest(removed=rel):
                self.assertEqual(text, self.read(rel))
        return files, after

    @staticmethod
    def lost(before, after):
        """The user's lines, ending included, that are gone; one may only gain a comma or, when it
        is an array or object written on one line, the new members inside it (in an object, before
        the user's too: a permission rule of the deploy is read first)."""
        left = after.split("\n")
        gone = []
        for line in before.split("\n"):
            bare = line.removesuffix("\r")
            tail = line[len(bare):]
            closing = bare.rstrip(",").rstrip("]}")
            head, brace, rest = bare.partition("{")
            found = next((at for at, other in enumerate(left) if other in (line, bare + "," + tail)
                          or (closing != bare.rstrip(",") and closing.strip()
                              and other.startswith(closing) and other.endswith("\r") == bool(tail))
                          or (brace and rest.strip() and other.startswith(head + brace)
                              and other.endswith(rest + tail))), None)
            if found is None:
                gone.append(line)
            else:
                left = left[found + 1:]
        return gone

    def test_crlf_files_keep_crlf_on_every_line(self):
        _files, after = self.cycle(crlf)
        for rel in FILES:
            self.assertEqual(after[rel].count("\n"), after[rel].count("\r\n"), rel)

    def test_an_edit_of_the_live_source_between_two_deploys_is_not_read(self):
        live = copy_source(deploy_tree.source_root(), self.target.parent / "live")
        reference = live / "references" / "align" / "tool-resolution.md"
        with mock.patch.object(deploy_tree, "source_root", return_value=live):
            # Without the copy, `--check` answers for the edit and not for what `--write` did.
            for isolation, expected in ((contextlib.nullcontext, 1), (frozen_source, 0)):
                with isolation():
                    self.assertEqual(0, self.deploy("--write")[0])
                    reference.write_bytes(reference.read_bytes() + b"An edit.\n")
                    self.assertEqual(expected, self.deploy("--check")[0], isolation.__name__)

    def test_lf_files_stay_lf(self):
        _files, after = self.cycle(str)
        for rel in FILES:
            self.assertNotIn("\r", after[rel], rel)

    def test_a_mixed_file_keeps_each_line_and_new_ones_follow_the_majority(self):
        files, after = self.cycle(mixed)
        for rel in FILES:
            def bare(text):
                return text.count("\n") - text.count("\r\n")
            self.assertEqual(bare(files[rel]), bare(after[rel]), rel)

    def test_a_file_without_a_final_line_break_gets_none_in_json(self):
        self.put({MCP: crlf(FILES[MCP]).rstrip()})
        self.deploy("--write")
        self.assertTrue(self.read(MCP).endswith("}"))

    def test_a_file_the_deploy_creates_is_lf_and_removal_deletes_it(self):
        self.assertEqual(0, self.deploy("--write")[0])
        for rel in FILES:
            self.assertNotIn("\r", self.read(rel), rel)
        self.deploy("--remove", "--write")
        for rel in FILES:
            self.assertFalse((self.target / rel).exists(), rel)

    def test_a_rule_the_user_adds_after_the_deploy_survives_the_next_one(self):
        self.put({OPENCODE: crlf(FILES[OPENCODE])})
        self.deploy("--write")
        text = self.read(OPENCODE).replace('"rm *": "deny"', '"rm *": "deny", "mv *": "ask"')
        self.put({OPENCODE: text})
        self.deploy("--write")
        self.assertEqual(text, self.read(OPENCODE))

    def test_a_catch_all_added_below_the_deploys_permissions_moves_nothing(self):
        """OpenCode applies the last rule that matches: an allow moved below the `ask` undoes it."""
        self.put({OPENCODE: crlf(FILES[OPENCODE])})
        self.deploy("--write")
        text = self.read(OPENCODE).replace('"rm *": "deny"', '"rm *": "deny", "*": "ask"')
        self.put({OPENCODE: text})
        code, report = self.deploy("--check")
        self.assertEqual((0, []), (code, report["changes"]))
        self.assertTrue([w for w in report["warnings"] if "prevail" in w])
        self.deploy("--write")
        self.assertEqual(text, self.read(OPENCODE))

    def test_a_drifted_entry_is_repaired_alone(self):
        self.put({MCP: crlf(FILES[MCP]), CODEX: crlf(FILES[CODEX])})
        self.deploy("--write")
        for rel, good in {MCP: self.read(MCP), CODEX: self.read(CODEX)}.items():
            bad = good.replace('"mcp"', '"stale"')
            self.assertNotEqual(good, bad)
            self.put({rel: bad})
            self.assertEqual(1, self.deploy("--check")[0])
            self.deploy("--write")
            self.assertEqual(good, self.read(rel))

    def test_a_file_that_is_not_utf8_is_left_alone_and_named(self):
        raw = b'# configura\xe7\xe3o\r\nmodel = "x"\r\n'
        self.put({CODEX: ""})
        (self.target / CODEX).write_bytes(raw)
        code, report = self.deploy("--write")
        self.assertEqual(0, code)
        self.assertEqual(raw, (self.target / CODEX).read_bytes())
        self.assertTrue([w for w in report["warnings"] if CODEX in w and "UTF-8" in w])

    def test_settings_that_are_not_utf8_refuse_the_write(self):
        self.put({SETTINGS: ""})
        raw = b'{"note": "\xe7"}'
        (self.target / SETTINGS).write_bytes(raw)
        code, _report = self.deploy("--write")
        self.assertEqual(2, code)
        self.assertEqual(raw, (self.target / SETTINGS).read_bytes())


@unittest.skipIf(keep is None, "the module does not exist here")
class TheEdit(unittest.TestCase):
    def test_odd_layouts(self):
        for original, document, expected in (
                ('{"a":1 , "b":2}', {"a": 1, "b": 2, "c": 3}, '{"a":1 , "b":2, "c": 3}'),
                ('{"a":1 , "b":2}', {"b": 2}, '{"b":2}'),
                ('{\n  "a": 1\n, "b": 2\n}', {"a": 1, "b": 3}, '{\n  "a": 1\n, "b": 3\n}'),
                ('{\r\n\t"a": {}\r\n}', {"a": {"k": [1]}},
                 '{\r\n\t"a": {\r\n\t\t"k": [\r\n\t\t\t1\r\n\t\t]\r\n\t}\r\n}'),
                ('{"a": 1, "a": 2}', {"a": 3}, '{"a": 1, "a": 3}'),
                ('{"a": 1, "a": 2, "b": 0}', {"b": 0}, '{"b": 0}'),
                ("[1, 2, 3]", [0, 1, 3], "[0, 1, 3]"),
                ('{"a": true}', {"a": 1}, '{"a": 1}'),
                ('{"b": 1, "a": 2}', {"a": 2, "b": 1}, '{"b": 1, "a": 2}')):
            self.assertEqual(expected, keep.keep_json(original, json.dumps(document)))

    def test_any_edit_holds_the_wanted_document_and_is_stable(self):
        rng = random.Random(2515)

        def value(depth):
            kind = rng.randrange(6 if depth else 4)
            if kind == 4:
                return {rng.choice("abcdef"): value(depth - 1) for _ in range(rng.randrange(4))}
            if kind == 5:
                return [value(depth - 1) for _ in range(rng.randrange(4))]
            return [None, True, rng.randrange(3), 'x"],{ \\'][kind]
        for _ in range(3000):
            old, new = value(3), value(3)
            text = json.dumps(old, indent=rng.choice([None, 1, 4, "\t"]), ensure_ascii=False)
            text = rng.choice([str, crlf, mixed])(text)
            made = keep.keep_json(text, json.dumps(new))
            self.assertEqual(json.dumps(new, sort_keys=True), json.dumps(json.loads(made), sort_keys=True))
            self.assertEqual(made, keep.keep_json(made, json.dumps(new)))
            ordered = keep.keep_json(text, json.dumps({"a": new}), "a")
            self.assertEqual(json.dumps({"a": new}), json.dumps(json.loads(ordered)))

    COMMENTED = ('{\n  // mine\n  "theme": "dark", // the dark one\n  /* two\n     lines */\n'
                 '  "plugins": [\n    // first\n    "a", // about a\n    "b" // about b\n  ],\n'
                 '  "url": "http://x/*y*/" // not a comment inside\n}\n')

    def commented(self, change, text=COMMENTED):
        document = keep._jsonc(text).value
        change(document)
        made = keep.keep_json(text, json.dumps(document), "permission")
        self.assertEqual(document, keep._jsonc(made).value)
        return made

    def test_a_file_with_comments_changes_only_where_the_document_does(self):
        text = self.COMMENTED
        for change, old, new in (
                (lambda d: None, "", ""),
                (lambda d: d["plugins"].append("c"),
                 '"b" // about b\n', '"b", // about b\n    "c"\n'),
                (lambda d: d["plugins"].insert(0, "c"),
                 '[\n    // first', '[\n    "c",\n    // first'),
                (lambda d: d["plugins"].__setitem__(0, "c"), '"a",', '"c",'),
                (lambda d: d.update(depth={"n": 4}), '// not a comment inside\n',
                 '// not a comment inside\n  "depth": {\n    "n": 4\n  }\n'),
                (lambda d: d.update(theme="light"), '"dark"', '"light"')):
            with self.subTest(new=new):
                expected = text.replace(old, new, 1) if old else text
                if "depth" in new:
                    expected = expected.replace('/*y*/" //', '/*y*/", //')
                self.assertEqual(expected, self.commented(change))
                self.assertEqual(crlf(expected), self.commented(change, crlf(text)))

    def test_a_removed_member_leaves_every_comment(self):
        self.assertEqual(
            '{\n  "p": [\n    // one\n    "a"\n    // two\n  ],\n}\n',
            self.commented(lambda d: d["p"].remove("b"),
                           '{\n  "p": [\n    // one\n    "a",\n    // two\n    "b"\n  ],\n}\n'))
        self.assertEqual('["b"] // x', keep.keep_json('["a", "b"] // x', '["b"]'))
        self.assertEqual('["a"] // x', keep.keep_json('["a", "b"] // x', '["a"]'))

    def test_a_trailing_comma_stays_and_an_empty_list_with_a_comment_takes_a_member(self):
        self.assertEqual('{\n  "a": [\n    1,\n    2,\n  ],\n}',
                         self.commented(lambda d: d["a"].append(2), '{\n  "a": [\n    1,\n  ],\n}'))
        self.assertEqual('{\n  "a": [\n    1\n    // none yet\n  ]\n}', self.commented(
            lambda d: d["a"].append(1), '{\n  "a": [\n    // none yet\n  ]\n}'))

    def test_a_rule_order_that_has_a_meaning_is_followed_with_comments_too(self):
        text = '{\n  "permission": {\n    // last wins\n    "edit": "ask"\n  }\n}\n'
        made = keep.keep_json(text, json.dumps(
            {"permission": {"external_directory": {"x": "allow"}, "edit": "ask"}}), "permission")
        self.assertEqual(["external_directory", "edit"], list(keep._jsonc(made).value["permission"]))
        self.assertIn("// last wins", made)

    def test_an_edit_that_would_lose_a_comment_or_a_file_that_does_not_parse_is_refused(self):
        for original, document in (('{"a": {"b": 1 /* why */}}', {"a": 2}),
                                   ('{"a": [1, /* why */ {"k": 1 /* x */}]}', {"a": [1]}),
                                   ('{"a": 1 // open', {"a": 2}), ('{"a": 1} /* open', {"a": 2}),
                                   ('{"a": 1 // x\n} trailing', {"a": 2})):
            with self.subTest(original=original), self.assertRaises(ValueError):
                keep.keep_json(original, json.dumps(document))

    def test_any_edit_of_a_commented_file_holds_the_document_or_is_refused(self):
        rng = random.Random(3138)

        def value(depth):
            kind = rng.randrange(6 if depth else 3)
            if kind > 3:
                return {rng.choice("abcdef"): value(depth - 1) for _ in range(rng.randrange(1, 4))}
            return ([value(depth - 1) for _ in range(rng.randrange(4))] if kind == 3
                    else [None, rng.randrange(3), '// "x"/*],{'][kind])

        kept = 0
        for turn in range(3000):
            old = {"a": value(2), "b": value(2)}
            new = {**old, rng.choice("abc"): value(2)}
            lines = json.dumps(old, indent=rng.choice([2, "\t"])).split("\n")
            text = "\n".join(line + rng.choice(["", "", f" // {turn} {at}", f" /* {at} */", f"\n// {at}"])
                             for at, line in enumerate(lines)) + "\n/* end */\n"
            text = rng.choice([str, crlf])(text)
            try:
                made = keep.keep_json(text, json.dumps(new))
            except ValueError:
                continue
            kept += 1
            self.assertEqual(json.dumps(new, sort_keys=True),
                             json.dumps(keep._jsonc(made).value, sort_keys=True))
            self.assertEqual(keep._comments(text), keep._comments(made))
            self.assertEqual(made, keep.keep_json(made, json.dumps(new)))
            self.assertEqual("\r\n" in text, "\r\n" in made)
        self.assertGreater(kept, 1500)

    def test_lines_keep_their_endings(self):
        self.assertEqual("a\r\nb\nc\r\nd\r\n", keep.keep_lines("a\r\nb\nd\r\n", "a\nb\nc\nd\n"))
        self.assertEqual("a\nb", keep.keep_lines("a\nb", "a\nb\n"))
        self.assertEqual("a\r\nb\r\nc\r\n", keep.keep_lines("a\r\nb", "a\nb\nc\n"))
        self.assertEqual("", keep.keep_lines("a\r\n", ""))
        self.assertTrue(tomllib.loads(keep.keep_lines("a=1\r\n", "a=1\nb=2\n")))


if __name__ == "__main__":
    unittest.main()
