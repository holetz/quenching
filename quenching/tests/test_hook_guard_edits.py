"""`guard-edits.py` — the PreToolUse guard over the editing tools.

It denies a write to the generated surface (as the deploy's `rules.json` lists it), to `.specs/` under
the git backend, the two safety rules of the plugin sources and a generic leak pattern; everything else, a malformed event
included, prints `{}`.
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
HANDLER = PLUGIN_ROOT / "assets" / "hooks" / "guard-edits.py"

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _hook_rules import install, rules  # noqa: E402,F401
import _paths  # noqa: E402,F401
from _timing import assert_linear  # noqa: E402
from test_hook_conformance import load  # noqa: E402
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
from quenching.common.config import user_config_path  # noqa: E402

SKILL = "quenching/skills/quenching-git/SKILL.md"
CYCLE = "quenching/skills/" + "quenching-specs-cycle/SKILL.md"
NEW = "quenching/skills/" + "new/SKILL.md"
MEMORY = "quenching/skills/quenching-knowledge/references/import-memory.md"
ROUTING = "quenching/skills/quenching-knowledge/references/knowledge-import-memory/memory-routing.md"
HEAD = "---\nname: x\n---\n\nBody.\n"
FORKED = "---\nname: x\ncontext: fork\n---\n\nBody.\n"


class GuardEdits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = pathlib.Path(tmp.name)
        self.root = self.tmp / "repo"
        (self.root / ".git").mkdir(parents=True)
        install(self.root, generated={
            "prefixes": [".agents/quenching/", ".claude/skills/quenching-git/"],
            "files": [".claude/rules/context-fork.md"]})
        self.put(".agents/quenching.json", '{"backend": "git"}')
        self.put(SKILL, HEAD)
        self.put(MEMORY, "Executors run on the session model.\n")

    def put(self, rel, text):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def run_raw(self, raw, cwd=None):
        done = subprocess.run([sys.executable, str(HANDLER)], input=raw, capture_output=True,
                              text=True, cwd=cwd or self.tmp)
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def call(self, tool, **args):
        return self.run_raw(json.dumps({"tool_name": tool, "tool_input": args,
                                        "cwd": str(self.root)}))

    def reason(self, out):
        inner = out.get("hookSpecificOutput", {})
        self.assertEqual("deny", inner.get("permissionDecision"), out)
        return inner["permissionDecisionReason"]

    def edit(self, rel, old="Body.", new="Text."):
        return self.call("Edit", file_path=str(self.root / rel), old_string=old, new_string=new)

    def test_the_generated_surface_is_denied_and_its_source_passes(self):
        for rel in (".claude/skills/quenching-git/SKILL.md", ".claude/rules/context-fork.md",
                    ".agents/quenching/bin/cq"):
            with self.subTest(rel=rel):
                reason = self.reason(self.edit(rel))
                self.assertIn(f"`{rel}`", reason)
                self.assertIn("cq deploy --write", reason)
                self.assertNotIn(str(self.root), reason)
        for rel in (SKILL, ".claude/skills/mine/SKILL.md", ".claude/settings.json",
                    ".claude/rules/context-fork.md.bak"):
            with self.subTest(rel=rel):
                self.assertEqual({}, self.edit(rel))

    def test_the_root_judged_is_the_edited_file_s_and_a_relative_path_follows_the_event(self):
        self.reason(self.call("Write", file_path=".claude/rules/context-fork.md", content="x"))
        sibling = self.tmp / "sibling"
        (sibling / ".git").mkdir(parents=True)
        self.assertEqual({}, self.call("Write", content="x",
                                       file_path=str(sibling / ".claude/rules/context-fork.md")))

    def test_without_rules_the_surface_is_not_judged(self):
        (self.root / rules.PATH).unlink()
        self.assertEqual({}, self.edit(".claude/skills/quenching-git/SKILL.md"))

    def test_specs_is_denied_where_a_configuration_file_names_no_other_store(self):
        for document in ('{"backend": "git"}', "{}", '{"backend": null}'):
            with self.subTest(document):
                self.put(".agents/quenching.json", document)
                self.assertIn("the spec store is the `quenching` branch",
                              self.reason(self.edit(".specs/plans/a.md")))
        self.put(".agents/quenching.json", '{"backend": "postgres"}')
        self.assertIn("the spec store is the Postgres database", self.reason(self.edit(".specs/plans/a.md")))
        self.assertEqual({}, self.edit("src/a.txt"))
        for document in ('{"backend": "github"}', '{"backend": ["git"]}', "[]", "{"):
            with self.subTest(document):
                self.put(".agents/quenching.json", document)
                self.assertEqual({}, self.edit(".specs/plans/a.md"))
        (self.root / ".agents/quenching.json").unlink()
        self.assertEqual({}, self.edit(".specs/plans/a.md"))

    def test_context_fork_is_denied_in_a_skill_source_outside_the_allowlist(self):
        target = str(self.root / SKILL)
        self.assertIn("context: fork", self.reason(self.call("Write", file_path=target,
                                                             content=FORKED)))
        self.reason(self.edit(SKILL, old="name: x", new="name: x\ncontext: fork"))
        self.assertEqual({}, self.call("Write", file_path=str(self.root / CYCLE), content=FORKED))
        # The body may quote the key, and a file that already carries it stays editable.
        self.assertEqual({}, self.edit(SKILL, new="Never write\ncontext: fork\nhere."))
        self.put(SKILL, FORKED)
        self.assertEqual({}, self.edit(SKILL))

    def test_a_fragment_with_no_file_to_apply_to_is_judged_by_itself(self):
        self.reason(self.edit(NEW, old="a", new="context: fork"))
        self.assertEqual({}, self.edit(NEW, old="context: fork",
                                       new="context: fork"))

    def test_haiku_is_denied_in_the_import_memory_sources_only(self):
        for rel in (MEMORY, ROUTING):
            with self.subTest(rel=rel):
                self.assertIn("haiku", self.reason(self.edit(rel, old="session", new="model: haiku")))
        self.assertEqual({}, self.edit(MEMORY, old="session", new="never haiku"))
        self.assertEqual({}, self.edit(SKILL, new="model: haiku"))

    def test_multi_edit_is_judged_over_the_resulting_file(self):
        out = self.call("MultiEdit", file_path=str(self.root / SKILL),
                        edits=[{"old_string": "Body.", "new_string": "Text."},
                               {"old_string": "name: x", "new_string": "context: fork"}])
        self.reason(out)

    def test_the_copilot_shapes_are_read(self):
        generated = str(self.root / ".claude/rules/context-fork.md")
        for args in ({"path": generated, "old_str": "a", "new_str": "b"},
                     json.dumps({"path": generated, "file_text": "x"})):
            with self.subTest(args=type(args).__name__):
                self.reason(self.run_raw(json.dumps({"toolName": "edit", "toolArgs": args})))
        self.reason(self.call("replace_string_in_file", filePath=generated, oldString="a",
                              newString="b"))
        self.reason(self.call("multi_replace_string_in_file",
                              replacements=[{"filePath": generated, "oldString": "a",
                                             "newString": "b"}]))
        self.reason(self.call("create_file", filePath=str(self.root / SKILL), content=FORKED))
        patch = f"*** Begin Patch\n*** Update File: {SKILL}\n@@\n+context: fork\n*** End Patch\n"
        self.reason(self.run_raw(json.dumps({"toolName": "apply_patch", "toolArgs": patch,
                                             "cwd": str(self.root)})))

    def test_an_opencode_patch_under_patch_text_is_judged(self):
        patch = (f"*** Begin Patch\n*** Add File: {self.root / 'quenching/skills/quenching-specs/SKILL.md'}\n"
                 "+---\n+context: fork\n+---\n*** End Patch")
        self.assertIn("context: fork", self.reason(self.call("apply_patch", patchText=patch)))

    def test_a_tool_that_does_not_edit_passes(self):
        generated = str(self.root / ".claude/rules/context-fork.md")
        self.assertEqual({}, self.call("Read", file_path=generated))
        self.assertEqual({}, self.call("str_replace_editor", command="view", path=generated))

    def test_a_generic_leak_pattern_is_denied_by_label_and_only_marked_examples_pass_in_fixtures(self):
        key = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
        out = self.call("Write", file_path=str(self.root / "src/a.py"), content=f"k = '{key}'\n")
        reason = self.reason(out)
        self.assertIn("aws-access-key-id", reason)
        self.assertNotIn(key, reason)
        edit = self.edit(SKILL, new=key)
        self.assertIn("aws-access-key-id", self.reason(edit))
        sample = "AK" + "IA" + "IOSFODNN7EXAMPLE"
        for rel in ("/".join(("quenching", "tests", "test_a.py")), "/".join(("x", "fixtures", "a.json"))):
            with self.subTest(rel=rel):
                self.assertIn("aws-access-key-id", self.reason(self.call(
                    "Write", file_path=str(self.root / rel), content=f"k = '{key}'\n")))
                self.assertEqual({}, self.call("Write", file_path=str(self.root / rel),
                                               content=f"k = '{sample}'\n"))
        self.assertEqual({}, self.call("Write", file_path=str(self.root / "src/b.py"),
                                       content="k = 'AKIA'\n"))

    def test_it_fails_open(self):
        for raw in ("{garbage", "[]", '{"tool_name": "Edit", "tool_input": {"file_path": 3}}'):
            with self.subTest(raw=raw):
                self.assertEqual({}, self.run_raw(raw))

    def test_the_file_cq_reads_as_the_user_layer_is_refused(self):
        # The guard imports no `cq`, so its names are held to the function that reads the layer.
        home = str(self.tmp / "home")
        for override in ("", str(self.tmp / "own.json")):
            with self.subTest(override=override), mock.patch.dict(
                    os.environ, {"HOME": home, "USERPROFILE": home, "QUENCHING_USER_CONFIG": override}):
                self.assertIn("cq config set", self.reason(
                    self.call("Write", file_path=user_config_path(), content="{}")))

    @unittest.skipUnless(hasattr(os, "link"), "no hard links")
    def test_a_second_name_of_the_user_configuration_is_refused(self):
        own, other = self.tmp / "own.json", self.tmp / "other.json"
        own.write_text("{}", encoding="utf-8")
        os.link(own, other)
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(own)}):
            self.reason(self.call("Write", file_path=str(other), content="{}"))

    def test_a_long_patch_costs_what_its_length_says(self):
        # Past the harness timeout the call is let through, so a quadratic read opens what a rule refuses.
        body, head = load("guard-edits"), "*** Begin Patch\n"
        shapes = {"blank lines": ("\n", ""), "CRLF": ("\r\n", ""), "a blank and a line": (" \n", ""),
                  "separators": ("\u2028", ""), "one line": (" ", "x"), "stars": ("***", ""), "star lines": ("***\n", ""),
                  "after stars": ("\n", "", "***"), "blanks in a path": (" ", "b", "*** Add File: a")}
        for name, (unit, tail, *before) in shapes.items():
            with self.subTest(name):
                assert_linear(self, body.decide, lambda size: json.dumps({
                    "tool_name": "apply_patch", "cwd": str(self.root),
                    "tool_input": {"patchText": head + "".join(before) + unit * size + tail}}), 1250)

    def test_a_crash_of_another_rule_does_not_open_the_user_configuration(self):
        body, own = load("guard-edits"), str(self.tmp / "own.json")
        event = json.dumps({"tool_name": "Write", "tool_input": {"file_path": own, "content": "{}"}})
        with mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": own}), \
                mock.patch.object(body, "judge", side_effect=RuntimeError):
            self.reason(body.decide(event))


class SlotsInBothPlaces(unittest.TestCase):
    """A session in a slot writes to its own slot, wherever it sits, and never to the primary
    outside it or to a neighbouring slot."""

    def test_the_own_slot_passes_and_the_primary_and_neighbours_do_not(self):
        with tempfile.TemporaryDirectory() as holder:
            base = pathlib.Path(holder).resolve()
            primary = base / "repo"
            (primary / ".git").mkdir(parents=True)
            places = {"inside": primary / ".worktrees", "sibling": base}
            for label, folder in places.items():
                own, other = folder / "repo-slot-1", folder / "repo-slot-2"
                for slot in (own, other):
                    gitdir = primary / ".git" / "worktrees" / f"{label}-{slot.name}"
                    gitdir.mkdir(parents=True)
                    (gitdir / "quenching-primary").write_text(str(primary))
                    slot.mkdir(parents=True)
                    (slot / ".git").write_text(f"gitdir: {gitdir}\n")
                for path, denied in ((own / "a.py", False), (primary / "a.py", True),
                                     (primary / ".worktrees" / "a.py", True),
                                     (other / "a.py", label == "inside")):
                    event = {"tool_name": "Write", "cwd": str(own),
                             "tool_input": {"file_path": str(path), "content": "x = 1\n"}}
                    done = subprocess.run([sys.executable, str(HANDLER)], input=json.dumps(event),
                                          capture_output=True, text=True, cwd=own, check=True)
                    decision = json.loads(done.stdout).get("hookSpecificOutput", {})
                    with self.subTest(place=label, path=str(path)):
                        self.assertEqual(denied, decision.get("permissionDecision") == "deny", done.stdout)


if __name__ == "__main__":
    unittest.main()
