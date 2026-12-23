"""The MCP surface's shorter answers (spec 2766): what is cut is said, every call given fits one
answer, and running the calls yields what was left out, exactly once."""
import ast
import json
import os
import pathlib
import random
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import catalog, server, shorten
from quenching.specs import backends, mcp
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.parse.sections import parse_sections, section_spans
from quenching.specs.parse.text import body_after_frontmatter, split_lines

DROPPABLE_NAMES = shorten.DROPPABLE

CHUNK = re.compile(r"(?m)^(?=diff --(?:git|cc) |commit [0-9a-f]{40})")


def run_call(call: str):
    """What the `rest` call written as text answers."""
    node = ast.parse(call).body[0].value
    args = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
    return catalog.call(f"git_{args.pop('verb')}", args, args["root"])[0]


def patches(text: str) -> list[str]:
    text = re.sub(r"(?m)^\(omitted from this commit: .*\)$", "", text)
    return [c.rstrip("\n") for c in CHUNK.split(text) if c.startswith("diff --")]


def _doc(**sizes):
    return "---\nt: 1\n---\n\n# T\n" + "".join(
        f"\n## {h.replace('_', ' ')}\n\n{'x' * n}\n" for h, n in sizes.items())


class Sections(unittest.TestCase):
    def test_one_heading_answers_its_body_once(self):
        row = {"heading": "Design", "state": "filled", "body": "b"}
        out = shorten.one_section({"ok": True, **row, "sections": [row]})
        self.assertEqual([row], out["sections"])
        self.assertNotIn("body", out)
        two = {"ok": True, "sections": [row, row]}
        self.assertEqual(two, shorten.one_section(two))

    def test_a_small_document_is_left_whole(self):
        payload = {"ok": True, "id": 1, "document": _doc(Problem=100, Outcome=5000)}
        self.assertEqual(payload, shorten.document(payload, None))

    def test_a_large_document_drops_whole_sections_and_names_the_rest(self):
        text = _doc(Problem=3000, Tasks=8000, Discoveries=2000, Outcome=2000)
        out = shorten.document({"ok": True, "id": 7, "document": text}, "/w")
        self.assertTrue(out["truncated"])
        self.assertEqual(len(text), out["chars"])
        self.assertEqual(["Discoveries", "Outcome"], [o["heading"] for o in out["omitted"]])
        self.assertIn("x" * 8000, out["document"])
        self.assertEqual(['specs_read(verb="section", spec=7, '
                          'headings=["Discoveries", "Outcome"], root="/w")'], out["rest"])

    def test_the_calls_split_by_size_and_one_too_big_names_the_cli(self):
        text = _doc(Problem=3000, Discoveries=40000, Outcome=40000, Risks=70000)
        out = shorten.document({"ok": True, "id": 7, "document": text}, None)
        self.assertEqual(2, len(out["rest"]))
        (big,) = out["unreadable"]
        self.assertEqual("Risks", big["heading"])
        self.assertGreater(big["chars"], server.MAX_CHARS)
        self.assertEqual("cq specs section 7 Risks", big["cli"])

    def test_a_section_that_never_leaves_leaves_when_the_answer_would_not_fit(self):
        text = _doc(Problem=3000, Design=45000, Tasks=30000)
        out = shorten.document({"ok": True, "id": 7, "document": text}, None)
        self.assertLessEqual(len(server.dump(out)), server.MAX_CHARS)
        self.assertEqual(["Design"], [o["heading"] for o in out["omitted"]])

    def test_a_heading_inside_a_fence_opens_no_section(self):
        text = f"# T\n\n## Problem\n\n```\n## Outcome\n```\n{'x' * 11000}\n"
        payload = {"ok": True, "id": 1, "document": text}
        self.assertEqual(payload, shorten.document(payload, None))


class SectionsAreTheStores(unittest.TestCase):
    """Where `show` cuts is where the store says a section starts (spec 2883)."""

    def generated(self, rng):
        eol = rng.choice(["\n", "\r\n"])
        names = [*DROPPABLE_NAMES, "Problem", "Design", "Tasks", "Stray"]
        lines = ["---", "t: 1", "---", "", "# T"]
        for name in rng.choices(names, k=rng.randint(3, 9)):
            lines += ["", f"## {name}", ""]
            for _ in range(rng.randint(1, 4)):
                if rng.random() < 0.5:
                    mark = rng.choice("`~") * rng.randint(3, 5)
                    closer = mark[0] * (len(mark) + rng.randint(0, 2))
                    short = mark[0] * (len(mark) - 1)
                    lines += [mark, f"## {rng.choice(names)}", short, "y" * rng.randint(1, 900), closer]
                else:
                    lines += ["x" * rng.randint(1, 2500)]
        if rng.random() < 0.2:
            lines += ["````", f"## {rng.choice(names)}", "z" * 3000]   # never closed
        return eol.join(lines) + eol

    def test_what_show_keeps_plus_what_rest_returns_is_the_whole_document(self):
        rng = random.Random(2883)
        cuts = 0
        for _ in range(300):
            text = self.generated(rng)
            out = shorten.document({"ok": True, "id": 1, "document": text}, None)
            if not out.get("truncated"):
                self.assertEqual(text, out["document"])
                continue
            cuts += 1
            stored = parse_sections(body_after_frontmatter(text), compute_filled=False)
            asked = [h for call in out["rest"]
                     for h in ast.literal_eval(call[call.index("headings=") + 9:call.rindex("]") + 1])]
            unread = [u["heading"] for u in out.get("unreadable", ())]
            start = len(text) - len(body_after_frontmatter(text))
            lines = split_lines(text[start:], keepends=True)
            spans = [(h, "".join(lines[a:b])) for h, a, b in section_spans(text[start:])]
            head = text[:start] + "".join(lines[:section_spans(text[start:])[0][1]])
            self.assertEqual(head, out["document"][:len(head)])
            shown, rebuilt = out["document"][len(head):], head
            for heading, block in spans:
                notice = f"## {heading}\n\n(omitted: {len(block)} chars, see `"
                if block in shown and not shown.startswith(notice):
                    rebuilt += block
                    shown = shown.split(block, 1)[1]
                    continue
                self.assertTrue(shown.startswith(notice), (heading, shown[:80]))
                where = shown[len(notice):].split("`", 1)[0]
                shown = shown.split("`)\n\n", 1)[1]
                if where == "rest":
                    self.assertEqual(heading, asked.pop(0))
                    got = "\n".join(stored[heading]["lines"]).strip()
                    self.assertEqual("\n".join(split_lines(block)[1:]).strip(), got)
                else:
                    self.assertEqual(heading, unread.pop(0))
                rebuilt += block
            self.assertEqual(("", [], []), (shown, asked, unread))
            self.assertEqual(text, rebuilt)
        self.assertGreater(cuts, 100)

    def test_a_repeated_copy_says_that_no_mcp_call_returns_it(self):
        text = _doc(Problem=3000, Outcome=9000) + f"\n## Outcome\n\n{'y' * 9000}\n"
        (again,) = shorten.document({"ok": True, "id": 7, "document": text}, None)["unreadable"]
        self.assertIn("no MCP call", again["note"])
        self.assertEqual("cq specs show 7 --full", again["cli"])

    def test_a_longer_closing_fence_loses_no_text(self):
        text = f"# T\n\n## Problem\n\n```\n## Risks\n````\n\n{'x' * 11000}\n"
        payload = {"ok": True, "id": 1, "document": text}
        self.assertEqual(payload, shorten.document(payload, None))

    def test_many_open_fences_take_linear_time(self):
        def seconds(size):
            text = "## Problem\n" + "```x\n" * (size // 5)
            began = time.perf_counter()
            shorten.document({"ok": True, "id": 1, "document": text}, None)
            return time.perf_counter() - began

        self.assertLess(seconds(80_000), 0.5)


class Repo(unittest.TestCase):
    """A real repository: a range with a merge, an empty commit, a message that quotes a diff
    line, a rename, a binary file, a quoted name and a file replaced by a folder."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        cls.git("init", "-q", "-b", "main")
        for key, value in (("user.name", "t"), ("user.email", "t@example.com")):
            cls.git("config", key, value)
        cls.base = cls.commit("base", {"old.txt": "r\n" * 3000, "a": "file\n"})
        cls.commit("first subject\n\nfirst body", {"one.txt": "1\n" * 9000,
                                                   "ação.txt": "2\n" * 9000})
        cls.git("checkout", "-q", "-b", "side")
        cls.commit("on the side", {"side.txt": "s\n" * 9000, "one.txt": "side\n"})
        cls.git("checkout", "-q", "main")
        cls.commit("main moves", {"one.txt": "main\n"})
        cls.git("merge", "-q", "--no-edit", "side", check=False)
        cls.commit("merged by hand", {"one.txt": "both\n" * 100})
        cls.git("commit", "-q", "--allow-empty", "-m", "an empty one\n\nnothing here")
        cls.git("mv", "old.txt", "new.txt")
        os.remove(os.path.join(cls.root, "a"))
        cls.commit("second subject\n\ndiff --git a/fake b/fake\nsecond body",
                   {"a/b.txt": "3\n" * 9000, "blob.bin": "\0\1" * 9000, "z*.txt": "4\n" * 9000,
                    "zz.txt": "5\n" * 9000})
        os.mkdir(os.path.join(cls.root, "sub"))
        for sha, message in ((cls.base, "adds a submodule"), ("1" * 40, "moves it")):
            cls.git("update-index", "--add", "--cacheinfo", f"160000,{sha},sub")
            cls.git("commit", "-q", "-m", message)
        cls.range = f"{cls.base}..HEAD"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def git(cls, *args, check=True):
        return subprocess.run(["git", "-C", cls.root, *args], check=check, capture_output=True,
                              text=True).stdout

    @classmethod
    def commit(cls, message, files):
        for name, body in files.items():
            path = os.path.join(cls.root, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(body)
        cls.git("add", "-A")
        cls.git("commit", "-q", "-m", message)
        return cls.git("rev-parse", "HEAD").strip()

    def ask(self, verb, revs):
        return catalog.call(f"git_{verb}", {"revs": revs, "root": self.root}, self.root)[0]

    def whole(self, verb, revs):
        args = ["show", "--stat", "--patch"] if verb == "history_show" else ["diff"]
        return self.git(*args, "--no-color", *revs)

    def assert_nothing_lost(self, verb, revs):
        whole, out = self.whole(verb, revs), self.ask(verb, revs)
        self.assertTrue(out["truncated"], out)
        self.assertNotIn("unreadable", out)
        got = patches(out["output"])
        for call in out["rest"]:
            answer = run_call(call)
            self.assertNotIn("truncated", answer, call)
            got += patches(answer["output"])
        self.assertEqual(sorted(patches(whole)), sorted(got))
        return whole, out


class History(Repo):
    def test_a_range_keeps_every_commit_header_and_names_its_omitted_files(self):
        whole, out = self.assert_nothing_lost("history_show", [self.range])
        headers = re.findall(r"(?m)^commit [0-9a-f]{40}$", whole)
        self.assertEqual(headers, re.findall(r"(?m)^commit [0-9a-f]{40}$", out["output"]))
        for text in ("first body", "nothing here", "    diff --git a/fake b/fake", "Merge: "):
            self.assertIn(text, out["output"])
        blocks = re.split(r"(?m)^(?=commit [0-9a-f]{40}$)", out["output"])
        second = next(b for b in blocks if "second subject" in b)
        self.assertRegex(second, r"\(omitted from this commit: .*blob|\(omitted .*zz\.txt")

    def test_a_single_commit_and_a_diff_lose_nothing(self):
        second = self.git("log", "--format=%H", "--grep=second subject").strip()
        self.assert_nothing_lost("history_show", [second])
        self.assert_nothing_lost("history_diff", [self.base, "HEAD"])

    def test_a_path_that_alone_passes_the_ceiling_is_named_with_the_cli(self):
        big = self.commit("big", {"huge.txt": "9\n" * 40000})
        try:
            out = self.ask("history_show", [big])
            (item,) = out["unreadable"]
            self.assertEqual(["huge.txt"], item["paths"])
            self.assertGreater(item["chars"], server.MAX_CHARS)
            self.assertIn(f"cq git history show {big} --path huge.txt", item["cli"])
        finally:
            self.git("reset", "-q", "--hard", "HEAD^")

    def test_headers_that_cannot_fit_say_so_and_give_the_cli(self):
        blocks = "".join(f"commit {n:040x}\n\n    {'m' * 900}\n\n" for n in range(90))
        out = shorten.diff("history_show", {"revs": ["x..y"]}, {"ok": True, "output": blocks})
        self.assertLessEqual(len(server.dump(out)), server.MAX_CHARS)
        self.assertIn("cq git history show x..y", out["unreadable"][0]["cli"])


# Every user setting that changes what `git show` / `git diff` print.
SETTINGS = (
    ("log.abbrevCommit", "true"), ("diff.submodule", "diff"), ("color.ui", "always"),
    ("diff.external", "false"), ("diff.up.textconv", "tr a-z A-Z <"), ("log.decorate", "full"),
    ("log.showSignature", "true"), ("log.date", "iso"), ("log.follow", "true"),
    ("diff.renames", "false"), ("diff.renames", "copies"), ("diff.context", "0"),
    ("diff.wordRegex", "."), ("diff.srcPrefix", "x/"), ("diff.dstPrefix", "y/"),
    ("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true"), ("core.quotePath", "false"),
    ("log.diffMerges", "separate"), ("log.showRoot", "false"), ("log.mailmap", "true"),
    ("format.pretty", "oneline"), ("diff.relative", "true"),
)


class UserSettings(Repo):
    def test_no_git_setting_of_the_user_loses_a_header_or_a_patch(self):
        attributes = os.path.join(self.root, ".git", "info", "attributes")
        with open(attributes, "w") as handle:
            handle.write("*.txt diff=up\n")
        self.addCleanup(os.remove, attributes)
        commits = int(self.git("rev-list", "--count", self.range))
        for key, value in SETTINGS:
            with self.subTest(setting=f"{key}={value}"):
                self.git("config", key, value)
                try:
                    for verb, revs in (("history_show", [self.range]),
                                       ("history_diff", [self.base, "HEAD"])):
                        out = self.ask(verb, revs)
                        self.assertTrue(out.get("truncated"), verb)
                        got = patches(out["output"])
                        for call in out["rest"]:
                            got += patches(run_call(call)["output"])
                        whole = self.full(verb, revs)
                        self.assertEqual(sorted(patches(whole)), sorted(got), verb)
                        if verb == "history_show":
                            headers = re.findall(r"(?m)^commit [0-9a-f]{40}\b", out["output"])
                            self.assertEqual(commits, len(set(headers)))
                            self.assertEqual(len(headers), len(set(headers)))
                finally:
                    self.git("config", "--unset", key)

    def full(self, verb, revs):
        """The verb's own whole answer: what the MCP answer and its calls must add up to."""
        _, out, _ = server.dispatch(catalog.router().main,
                                    ["git", "history", verb.split("_")[1], *revs, "--json",
                                     "--root", self.root], cwd=self.root)
        return json.loads(out)["output"]

    def test_a_subdirectory_root_still_gets_the_rest(self):
        folder = os.path.join(self.root, "a")
        self.git("config", "diff.relative", "true")
        self.addCleanup(self.git, "config", "--unset", "diff.relative")
        out = catalog.call("git_history_diff", {"revs": [self.base, "HEAD"], "root": folder},
                           folder)[0]
        got = patches(out["output"])
        for call in out["rest"]:
            got += patches(run_call(call)["output"])
        self.assertEqual(sorted(patches(self.full("history_diff", [self.base, "HEAD"]))),
                         sorted(got))

    def test_the_cli_command_reads_a_name_with_glob_characters_and_only_it(self):
        big = self.commit("odd names", {"br[1].txt": "9\n" * 40000, "br1.txt": "8\n",
                                        ":colon.txt": "7\n" * 40000})
        try:
            out = self.ask("history_show", [big])
            for item in out["unreadable"]:
                argv = shlex.split(item["cli"])[1:]
                _, text, _ = server.dispatch(catalog.router().main, [*argv, "--json"])
                got = patches(json.loads(text)["output"])
                self.assertEqual(1, len(got), item["cli"])
                self.assertIn(item["paths"][0], got[0].split("\n")[0])
        finally:
            self.git("reset", "-q", "--hard", "HEAD^")

    def test_output_that_is_not_recognised_is_answered_whole(self):
        text = "".join(f"commit {n:07x}\n\n    m\n\ndiff --git a/f b/f\n" + "+x\n" * 9000
                       for n in range(3))
        payload = {"ok": True, "output": text}
        self.assertEqual(payload, shorten.diff("history_show", {"revs": ["x..y"]}, payload))


class PastedNotice(unittest.TestCase):
    def test_a_write_holding_the_notice_is_refused_and_names_the_whole_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            subprocess.run(["git", "init", "-q", root], check=True)
            backend = MemoryBackend()
            backends._BACKEND_CACHE.clear()
            backends._BACKEND_CACHE[root] = backend
            self.addCleanup(backends._BACKEND_CACHE.clear)
            backend.create_spec("plans", "---\ntitle: A\n---\n\n# A\n\n## Problem\n\np\n")

            def write(body):
                return mcp.call_tool("specs_section_write",
                                     {"spec": 1, "heading": "Design", "body": body}, root)[0]

            out = write("kept\n\n(omitted: 1234 chars, see `rest`)\n")
            self.assertEqual("sp-write-omitted-notice", out["code"], out)
            self.assertIn('specs_read(verb="section"', out["message"])
            self.assertIn("indent", out["message"])
            self.assertTrue(write("a cut leaves `(omitted: 1234 chars, see `rest`)` behind\n")["ok"])


class LoneCarriageReturn(unittest.TestCase):
    """A `\\r` inside a line is not a line break: read as one, the text after it starts a line,
    and a `diff --git` there was cut as a file of its own, losing what followed."""

    def test_a_diff_above_the_limit_keeps_every_line_of_a_file_with_a_lone_cr(self):
        with tempfile.TemporaryDirectory() as root:
            def git(*args):
                return subprocess.run(["git", "-C", root, *args], check=True,
                                      capture_output=True).stdout
            git("init", "-q", "-b", "main")
            git("config", "user.name", "t")
            git("config", "user.email", "t@example.com")
            git("commit", "-q", "--allow-empty", "-m", "base")
            lines = [f"+kept-{n}\rdiff --git a/ghost-{n} b/ghost-{n}" for n in range(3)]
            for name, body in (("a.txt", "a\n" * 9000),
                               ("r.txt", "".join(line[1:] + "\n" for line in lines) + "tail\r\n")):
                with open(os.path.join(root, name), "wb") as handle:
                    handle.write(body.encode())
            git("add", "-A")
            git("commit", "-q", "-m", "two")
            out = catalog.call("git_history_diff", {"revs": ["HEAD~1", "HEAD"], "root": root},
                               root)[0]
            self.assertTrue(out["truncated"], out)
            got = out["output"] + "".join(run_call(c)["output"] for c in out["rest"])
        for line in lines:
            self.assertIn(line, got)
        self.assertIn("\n+tail\n", got)          # a CRLF ending still reads as one line break


if __name__ == "__main__":
    unittest.main()
