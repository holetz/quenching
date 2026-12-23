"""The MCP surface's shorter answers (spec 2766): what is cut is said, every call given fits one
answer, and running the calls yields what was left out, exactly once."""
import ast
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import catalog, server, shorten
from quenching.specs import backends, mcp
from quenching.specs.backends.memory import MemoryBackend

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


class History(unittest.TestCase):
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
        self.assert_nothing_lost("history_show", ["HEAD"])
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
            self.assertTrue(write("a cut leaves `(omitted: 1234 chars, see `rest`)` behind\n")["ok"])
