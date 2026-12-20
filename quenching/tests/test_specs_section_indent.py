"""A section keeps the indentation of its first line on every write path and in every store (spec 2572).

The git cases run the real CLI over a disposable repository whose origin is a local directory; the
GitHub and Azure ones use the offline transports of `test_specs_backends`. No request leaves.
"""
import contextlib
import io
import itertools
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_backends as remotes
from quenching.specs import activity, mcp
from quenching.specs import backends as backends_mod
from quenching.specs import portal as portal_mod
from quenching.specs.backends.azure import AzureBoardsBackend
from quenching.specs.backends.github import GitHubBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.parse.handoff import parse_handoff
from quenching.specs.parse.sections import section_version
from quenching.specs.parse.text import section_text
from quenching.specs.schema import canonical_headings

CQ = pathlib.Path(__file__).resolve().parent.parent / "assets" / "bin" / "cq"
CODE = "    first line of code\n    second line\n\nProse."
DOC = ("---\ntitle: Alpha\ndate: 2026-01-01\ntags: [\"fixture\"]\n"
       "assignee: fixture@example.test\n{extra}---\n\n# Alpha\n\n## Problem\n\nWrong.\n\n"
       "## Tasks\n\n### 1. First\n\n- [ ] 1.1 one\n      files: a.py\n      verify: true\n")
APPROVED = "approved: {date: 2026-01-01, by: human}\n"
TOKEN, PORT = "t0ken", 4321
HEADERS = {"Host": f"127.0.0.1:{PORT}", "X-Quenching-Token": TOKEN,
           "Origin": f"http://127.0.0.1:{PORT}", "Content-Type": "application/json"}


class TheRule(unittest.TestCase):
    def test_only_the_outer_blank_lines_go(self):
        for body, kept in ((f"\n  \n\t\n{CODE}\n\n  ", CODE), ("\r\n\r\n  a\r\n", "  a"),
                           ("- a\n  - b", "- a\n  - b"), (" \n\t", ""), ("", "")):
            with self.subTest(body=body):
                self.assertEqual(kept, section_text("Problem", body))
        for heading in ("Tasks", "Handoff"):
            self.assertEqual("### 1. A", section_text(heading, "\n  ### 1. A\n"))
            for body in ("  ## A", "  ```\n  a\n  ```", CODE, "  - a\n  - b"):
                self.assertEqual(body, section_text(heading, f"\n{body}\n"))
        task = "  - [ ] 1.1 a"
        self.assertEqual((task.strip(), task),
                         tuple(section_text(h, task) for h in ("Tasks", "Handoff")))
        self.assertEqual("    ### a comment", section_text("Handoff", "    ### a comment"))

    def test_the_version_sees_the_indentation_and_not_the_blank_lines(self):
        def version(body, heading="Problem"):
            return section_version({heading: {"body": body}}, heading, "/nowhere")
        self.assertNotEqual(version("    a"), version("a"))
        self.assertEqual(version("\n\n    a\n\n"), version("    a"))
        self.assertEqual(version("  - [ ] 1.1 a", "Tasks"), version("- [ ] 1.1 a", "Tasks"))

    def test_an_event_is_recorded_when_only_the_indentation_changed(self):
        before, after = "## Problem\n\na\n", "## Problem\n\n    a\n"
        self.assertTrue(activity.diff_events(before, after, "plans", "plans"))
        self.assertFalse(activity.diff_events(before, "## Problem\n\n\na\n\n", "plans", "plans"))


class RoundTrip(unittest.TestCase):
    """What `cq specs section` prints, written back, leaves the document as it was."""

    PROSE = (CODE, "  - nested\n  - list\n- top", "  ## Not a section\n\nProse.",
             "    ```\n    quoted fence\n\nProse.", "Plain.", "  ### 1. Indented\n\n    code")
    TASKS = ("  ### 1. First\n\n- [ ] 1.1 one\n      files: a.py\n      verify: true",
             "  - [ ] 1.1 one\n        files: a.py\n- [ ] 1.2 two",
             "    ```\n    quoted fence\n\n### 1. First\n\n- [ ] 1.1 one")
    # Joined as a section write joins them: it drops the blank line before the next heading.
    OTHERS = "".join(f"## {h}\n\n{'- [ ] 1.1 x' if h == 'Tasks' else h + ' text.'}\n"
                     for h in canonical_headings())

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.backend = MemoryBackend()
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = self.backend
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)
        self.backend.create_spec("plans", f"---\ntitle: A\ndate: 2026-01-01\n---\n\n{self.OTHERS}")

    def section(self, *argv, stdin=None):
        from quenching.specs.commands.cli import main
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin or "")), contextlib.redirect_stdout(out):
            code = main(["--root", self.tmp, "section", "1", *argv])
        self.assertEqual(0, code, out.getvalue())
        return out.getvalue()

    def text(self):
        return self.backend.docs[1][1]

    def cases(self):
        for heading in canonical_headings():
            for body in self.TASKS if heading == "Tasks" else self.PROSE:
                yield heading, body

    def test_every_section_returns_as_text_as_json_and_beside_another(self):
        for heading, body in self.cases():
            with self.subTest(heading=heading, body=body):
                self.section(heading, "--write", stdin=f"\n{body}\n\n")
                stored = self.text()
                self.assertIn(f"## {heading}\n\n{section_text(heading, body)}\n", stored)
                other = "Risks" if heading != "Risks" else "Design"
                both = f"{heading},{other}"
                for named, carried in (
                        (heading, self.section(heading)), (both, self.section(both)),
                        (heading, json.loads(self.section(heading, "--json"))["body"])):
                    self.section(named, "--write", stdin=carried)
                    self.assertEqual(stored, self.text())
                self.assertEqual(sorted(canonical_headings()), sorted(
                    self.backend.read_spec(1)[0]["sections"]))  # none opened, none swallowed

    def test_the_whole_document_returns_in_one_call(self):
        for body in self.PROSE:
            for heading in canonical_headings():
                if heading != "Tasks":
                    self.section(heading, "--write", stdin=body)
            stored, every = self.text(), ",".join(canonical_headings())
            self.section(every, "--write", stdin=self.section(every))
            self.assertEqual(stored, self.text())

    def test_an_indented_handoff_is_still_cut_by_its_blocks(self):
        for how in ((), ("--scope", "global")):
            with self.subTest(how):
                self.section("Handoff", "--write", *how, stdin="  ### 1. Um\n\nAntes.\n")
                self.section("Handoff", "--write", "--scope", "current", stdin="Depois.\n")
                blocks = parse_handoff(self.text())["blocks"]
                self.assertEqual([("1. Um", "Depois.")],
                                 [(b["title"], b["body"].strip()) for b in blocks])
                self.section("Handoff", "--write", "--clear", stdin="")

    def handoff(self):
        return self.text().split("## Handoff\n")[1].split("## Tasks\n")[0].strip("\n")

    def test_the_handoff_keeps_what_was_written_in_every_scope_and_state(self):
        bodies = {"code": CODE, "list": "  - a\n  - b", "block": "  ### 1. Um\n\n  novo",
                  "fence": "  ```\n  z\n  ```", "plain": "Texto."}
        states = {"empty": None, "global": CODE, "block": "### 1. Um\n\nAntes."}
        for (kind, body), (state, before) in itertools.product(bodies.items(), states.items()):
            for scope in ("global", "current", None):
                with self.subTest(scope=scope, kind=kind, state=state):
                    how = ("--scope", scope) if scope else ()
                    self.section("Handoff", "--write", *(() if before else ("--clear",)),
                                 stdin=before or "")
                    self.section("Handoff", "--write", *how, stdin=f"{body}\n")
                    # Only the heading of a block moves to column 0.
                    kept = body.lstrip() if kind == "block" else body
                    block, text = states["block"], CODE if state == "global" else ""
                    title = "1. Um" if state == "block" else "1"
                    if scope == "current":
                        parts = [text, f"### {title}\n\n{body}"]
                    else:
                        parts = [kept, block if scope and state == "block" else ""]
                    self.assertEqual("\n\n".join(p for p in parts if p), self.handoff())

                    self.section("Handoff", "--write", "--scope", "current", stdin="Depois.\n")
                    if scope != "current":
                        text = "" if kind == "block" else body
                        title = "1. Um" if "1. Um" in kept + parts[1] else "1"
                    self.assertEqual("\n\n".join(p for p in (text, f"### {title}\n\nDepois.") if p),
                                     self.handoff())

    def test_a_block_heading_stored_with_indentation_is_read_as_its_block(self):
        doc = "---\ntitle: A\n---\n\n## Handoff\n\n  ### 1. Um\n\nAntes.\n"
        self.assertEqual(["1. Um"], [b["title"] for b in parse_handoff(doc)["blocks"]])
        self.assertEqual("", parse_handoff(doc)["global"].strip())

    def test_a_scoped_handoff_returns_as_text(self):
        self.section("Handoff", "--write", stdin="Antes.\n")
        self.section("Handoff", "--write", "--scope", "global", stdin=f"{CODE}\n")
        stored = self.text()
        self.section("Handoff", "--write", stdin=self.section("Handoff"))
        self.assertEqual(stored, self.text())

    def test_the_body_of_a_pull_request_keeps_it(self):
        from quenching.git import pull
        self.section("Problem", "--write", stdin=CODE)
        with mock.patch.object(pull, "find_repo_root", return_value=self.tmp):
            self.assertIn(f"## Problem\n\n{CODE}\n", pull._spec_body("1"))


class OverAStore(unittest.TestCase):
    """The portal and the MCP server over the three transports that need no repository."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)

    def open(self, backend, extra=""):
        backends_mod._BACKEND_CACHE.clear()
        backends_mod._BACKEND_CACHE[self.tmp] = backend
        backend.create_spec("plans", DOC.format(extra=extra))
        self.backend, self.spec = backend, backend.list_specs()[0]["id"]
        self.portal = portal_mod.Portal(self.tmp, TOKEN, False, "127.0.0.1", PORT)

    def stores(self):
        yield "memory", MemoryBackend(), contextlib.nullcontext()
        yield "github", GitHubBackend("owner/repo", self.tmp, open_issues=0), mock.patch.object(
            remotes.gh_mod, "_gh_run", side_effect=remotes.GithubRemoteFixture())
        yield "azure", AzureBoardsBackend(
            "org", "proj", {"plans": "Active", "archive": "Closed"}, self.tmp,
            discovery_tag="quenching-spec"), mock.patch.object(
                remotes.az_mod, "_az_run", side_effect=remotes.AzureRemoteFixture())

    def text(self):
        return self.backend.read_spec(self.spec)[0]["text"]

    def section(self, heading):
        _, _, raw = self.portal.handle("GET", f"/api/specs/{self.spec}?refresh=1", HEADERS)
        return next(s for s in json.loads(raw)["sections"] if s["heading"] == heading)

    def post(self, route, **data):
        status, _, raw = self.portal.handle("POST", f"/api/{route}", HEADERS,
                                            json.dumps(data).encode())
        return status, json.loads(raw)

    def test_the_portal_and_mcp_keep_it_in_each_store(self):
        for name, backend, transport in self.stores():
            with self.subTest(name), transport, contextlib.redirect_stderr(io.StringIO()):
                self.open(backend)
                read = self.section("Problem")
                status, answer = self.post("section", spec=self.spec, heading="Problem",
                                           body=f"\n{CODE}\n", version=read["version"])
                self.assertEqual((200, "replaced"), (status, answer.get("action")), answer)
                self.assertIn(f"## Problem\n\n{CODE}\n", self.text())

                stored, read = self.text(), self.section("Problem")
                status, answer = self.post("section", spec=self.spec, heading="Problem",
                                           body=read["body"], version=read["version"])
                self.assertEqual((200, "unchanged"), (status, answer.get("action")), answer)
                self.assertEqual(stored, self.text())

                payload, failed = mcp.call_tool("specs_section_write", {
                    "spec": self.spec, "sections": [
                        {"heading": "Proposal", "body": f"\n{CODE}"},
                        {"heading": "Design", "body": "  - nested"}]}, self.tmp)
                self.assertFalse(failed, payload)
                self.assertIn(f"## Proposal\n\n{CODE}\n", self.text())
                self.assertIn("## Design\n\n  - nested\n", self.text())

    def test_a_save_that_only_changes_the_indentation_is_written(self):
        self.open(MemoryBackend())
        for body in ("    Wrong.", "Wrong."):
            status, answer = self.post("section", spec=self.spec, heading="Problem", body=body,
                                       version=self.section("Problem")["version"])
            self.assertEqual((200, "replaced"), (status, answer.get("action")), answer)
            self.assertIn(f"## Problem\n\n{body}\n", self.text())

    def test_a_refused_save_shows_the_current_text_with_its_indentation(self):
        self.open(MemoryBackend())
        read = self.section("Problem")["version"]
        self.post("section", spec=self.spec, heading="Problem", body=CODE)
        status, answer = self.post("section", spec=self.spec, heading="Problem", body="Mine.",
                                   version=read)
        self.assertEqual((409, CODE), (status, answer["current"]))

    def test_the_captures_keep_it(self):
        self.open(MemoryBackend())
        status, answer = self.post("capture", title="From the portal", problem=f"\n{CODE}\n")
        self.assertEqual(200, status, answer)
        self.assertIn(f"## Problem\n\n{CODE}\n", self.backend.read_spec(answer["id"])[0]["text"])
        payload, failed = mcp.call_tool("specs_create", {
            "name": "from-mcp", "sections": [{"heading": "Problem", "body": CODE}]}, self.tmp)
        self.assertFalse(failed, payload)
        self.assertIn(f"## Problem\n\n{CODE}\n", self.backend.read_spec(payload["id"])[0]["text"])

    def test_indented_approved_tasks_are_still_the_same_tasks(self):
        self.open(MemoryBackend(), APPROVED)
        tasks = self.section("Tasks")["body"].strip()
        for body in (f"  {tasks}", f"\n   {tasks}\n\n- [ ] 1.2 two\n      files: b.py\n      verify: true"):
            payload, failed = mcp.call_tool("specs_section_write", {
                "spec": self.spec, "heading": "Tasks", "body": body}, self.tmp)
            self.assertFalse(failed, payload)
            self.assertIn("## Tasks\n\n### 1. First\n", self.text())
        self.assertIn("1.2 two", self.text())
        payload, failed = mcp.call_tool("specs_section_write", {
            "spec": self.spec, "heading": "Tasks", "body": tasks.replace("one", "other")}, self.tmp)
        self.assertTrue(failed)
        self.assertEqual("sp-tasks-frozen", payload["code"])


class OverGit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        origin, self.repo = os.path.join(tmp.name, "origin.git"), os.path.join(tmp.name, "repo")
        home = os.path.join(tmp.name, "home")
        os.makedirs(home)
        self.env = {**os.environ, "HOME": home}
        for argv in (("init", "-q", "--bare", origin), ("init", "-q", "-b", "main", self.repo),
                     ("-C", self.repo, "config", "user.email", "test@example.com"),
                     ("-C", self.repo, "config", "user.name", "Test"),
                     ("-C", self.repo, "remote", "add", "origin", origin)):
            subprocess.run(["git", *argv], check=True, env=self.env)
        pathlib.Path(self.repo, ".claude").mkdir()
        pathlib.Path(self.repo, ".claude", "quenching.json").write_text('{"backend": "git"}',
                                                                        encoding="utf-8")

    def cli(self, *argv, stdin=""):
        done = subprocess.run([sys.executable, str(CQ), "specs", "--root", self.repo, *argv],
                              cwd=self.repo, env=self.env, input=stdin, capture_output=True,
                              text=True, timeout=120)
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def read(self, spec, heading):
        return self.cli("section", spec, heading, "--json")["body"].strip("\n")

    def test_the_command_line_keeps_it(self):
        spec = str(self.cli("new", "fixture", "--json", stdin=f"## Problem\n\n{CODE}\n")["id"])
        self.assertEqual(CODE, self.read(spec, "Problem"))
        self.cli("section", spec, "Design", "--write", "--json", stdin=f"\n{CODE}\n")
        self.assertEqual(CODE, self.read(spec, "Design"))
        self.cli("section", spec, "Proposal,Risks", "--write", "--json",
                 stdin=f"## Proposal\n\n{CODE}\n\n## Risks\n\n  - nested\n")
        for heading in ("Design", "Proposal,Risks"):
            printed = subprocess.run([sys.executable, str(CQ), "specs", "--root", self.repo,
                                      "section", spec, heading], cwd=self.repo, env=self.env,
                                     capture_output=True, text=True, check=True).stdout
            self.cli("section", spec, heading, "--write", "--json", stdin=printed)
        self.assertEqual((CODE, CODE, "  - nested"),
                         tuple(self.read(spec, h) for h in ("Design", "Proposal", "Risks")))


if __name__ == "__main__":
    unittest.main()
