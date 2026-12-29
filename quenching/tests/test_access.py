"""`quenching.common.access`: the family derivation and the per-client declarations."""

import contextlib
import io
import json
import os
import re
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.common import access, doctor
from quenching.common.output import shell_line
from quenching.deploy import opencode_rules

CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"


def _git(*args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"})


class FamilyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "proj")
        _git("init", "-q", self.repo, cwd=self.tmp)

    def test_primary_is_the_checkout_root(self):
        self.assertEqual(os.path.realpath(self.repo),
                         os.path.realpath(access.primary(self.repo)[0]))

    def test_a_slot_resolves_to_the_primary(self):
        _git("commit", "-q", "--allow-empty", "-m", "base", cwd=self.repo)
        slot = os.path.join(self.tmp, "proj-slot-1")
        _git("worktree", "add", "-q", slot, "-b", "plan/x", cwd=self.repo)
        self.assertEqual(os.path.realpath(self.repo),
                         os.path.realpath(access.primary(slot)[0]))

    def test_no_git_names_the_reason(self):
        outside = os.path.join(self.tmp, "plain")
        os.makedirs(outside)
        self.assertEqual((None, "not a git checkout"), access.primary(outside))

    def test_patterns_use_the_home_prefix_when_under_it(self):
        home = os.path.join(self.tmp, "home")
        root = os.path.join(home, "src", "proj")
        self.assertEqual(["~/src/proj-slot-*", "~/src/proj/.worktrees/proj-slot-*", "~/src/proj.*"], access.patterns(root, home))

    def test_patterns_stay_absolute_outside_the_home(self):
        home = os.path.join(self.tmp, "home")
        root = os.path.join(self.tmp, "src", "proj")
        self.assertEqual([root + "-slot-*", f"{root}/.worktrees/{os.path.basename(root)}-slot-*", root + ".*"], access.patterns(root, home))


class DeclarationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "proj")
        os.makedirs(self.repo)

    def test_claude_rules_name_the_bash_entry_and_the_family(self):
        rules = access.claude_rules(self.repo, "/home/user")
        self.assertIn("Bash(.agents/quenching/bin/cq:*)", rules)
        self.assertIn("Read(//" + self.repo.lstrip("/") + "-slot-*/**)", rules)
        self.assertIn("Edit(//" + self.repo.lstrip("/") + ".*/**)", rules)
        self.assertIn("Write(//" + self.repo.lstrip("/") + "-slot-*/**)", rules)

    def test_claude_rules_keep_the_home_form(self):
        root = "/home/user/src/proj"
        self.assertIn("Read(~/src/proj-slot-*/**)", access.claude_rules(root, "/home/user"))

    def test_vscode_block_approves_the_entry_and_stops_the_write_block(self):
        block = access.vscode_block()
        self.assertEqual("never", block[access.BLOCK_WRITES])
        self.assertEqual([True, True, True, False, False], list(block[access.AUTO_APPROVE].values()))
        snippet = access.vscode_snippet()
        self.assertIn("chat.tools.terminal.autoApprove", snippet)
        self.assertIn("blockDetectedFileWrites", snippet)

    def test_vscode_asks_before_the_send_under_every_spelling(self):
        approve = access.vscode_block()[access.AUTO_APPROVE]
        deny = [re.compile(key[1:-1]) for key, value in approve.items() if value is False]
        for prefix in access.CQ_PREFIXES:
            for tail in ("specs finding-return --write", "specs --json finding-return --plan x --write",
                         "bootstrap --write", "--root . bootstrap --cleanup-plugins --write"):
                with self.subTest(command=f"{prefix} {tail}"):
                    self.assertTrue(any(rule.search(f"{prefix} {tail}") for rule in deny))
            for tail in ("specs finding-return --json", "specs status 1", "bootstrap", "bootstrap --check"):
                with self.subTest(command=f"{prefix} {tail}"):
                    self.assertFalse(any(rule.search(f"{prefix} {tail}") for rule in deny))
        for call in ("sh bootstrap.sh", "python3 bootstrap.py", '.agents/quenching/bin/cq "bootstrap"',
                     ".agents/quenching/bin/cq 'bootstrap'", ".agents/quenching/bin/cq bootstrap \\\n "):
            with self.subTest(command=call):
                self.assertTrue(any(rule.search(f"{call} --write") for rule in deny))
                self.assertFalse(any(rule.search(f"{call} --check") for rule in deny))
        said = access.vscode_snippet().replace("\n// ", " ")
        self.assertIn("a safeguard, not a barrier", said)
        self.assertIn("asks only once this block is in the workspace settings", said)

    def test_only_an_allow_that_covers_the_write_of_the_setup_settles_its_ask(self):
        entry = ".agents/quenching/bin/cq"
        covers = ("cq bootstrap *", "cq bootstrap --write", "cq bootstrap --write *", "cq bootstrap --root . --write",
                  "cq bootstrap * --write*", f"{entry} bootstrap *", f"python3 {entry} bootstrap *",
                  f"/srv/repo/{entry} --root . bootstrap *", "cq.cmd bootstrap *", "*bootstrap*")
        does_not = ("cq bootstrap", "cq bootstrap --root .", "cq bootstrap --check", "cq bootstrap --check *",
                    "cq bootstrap --w", "cq *", f"{entry} *", "*", "npm run bootstrap *", "sh bootstrap.sh --write",
                    "cq git commit --subject 'feat(bootstrap): x' *", "cq git commit * feat(bootstrap)*",
                    "cq git commit --subject 'feat(bootstrap): run --write'", "cq bootstrap && cq deploy --write")
        claude = ("Bash(cq bootstrap:*)", "Bash(cq bootstrap --write:*)", f"Bash({entry} bootstrap:*)")
        not_claude = ("Bash(cq:*)", "Bash(cq bootstrap --check:*)", "Bash(cq bootstrap --w:*)", "Bash(cq boot:*)",
                      "Bash(cq git commit --subject feat(bootstrap):*)", "Edit(*bootstrap*)")
        for wanted, rules in ((True, (*covers, *claude, *(f"Bash({rule})" for rule in covers))),
                              (False, (*does_not, *not_claude, *(f"Bash({rule})" for rule in does_not)))):
            for rule in rules:
                with self.subTest(rule=rule):
                    self.assertEqual(wanted, access.BOOTSTRAP_PATTERN in access.settled([("allow", rule)]))
                    for effect in ("ask", "deny"):
                        self.assertNotIn(access.BOOTSTRAP_PATTERN, access.settled([(effect, rule)]))

    def test_copilot_invocation_lists_existing_siblings_only(self):
        os.makedirs(os.path.join(self.tmp, "proj-slot-1"))
        os.makedirs(os.path.join(self.tmp, "proj.worktrees"))
        os.makedirs(os.path.join(self.tmp, "proj-slot-2"))
        invocation = access.copilot_invocation(self.repo)
        self.assertIn(shell_line(["--add-dir", os.path.join(self.tmp, "proj-slot-1")]), invocation)
        self.assertIn(shell_line(["--add-dir", os.path.join(self.tmp, "proj.worktrees")]), invocation)
        self.assertNotIn(shell_line(["--add-dir", self.tmp]) + " ", invocation + " ")

    def test_copilot_invocation_never_runs_what_a_directory_name_holds(self):
        sibling = os.path.join(self.tmp, "proj-slot-$(touch P)`touch P`")
        os.makedirs(sibling)
        self.assertEqual(shell_line(["copilot", "--add-dir", sibling]),
                         access.copilot_invocation(self.repo))


class ReportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "proj")
        _git("init", "-q", self.repo, cwd=self.tmp)
        os.makedirs(os.path.join(self.tmp, "proj-slot-1"))
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        # The report also reads the user's files: keep this machine's out of every test.
        self.env = {"HOME": self.home, "USERPROFILE": self.home,
                    "CLAUDE_CONFIG_DIR": os.path.join(self.home, ".claude"),
                    "XDG_CONFIG_HOME": os.path.join(self.home, ".config")}
        patcher = mock.patch.dict(os.environ, self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("OPENCODE_CONFIG", None)

    def write_user(self, path, document):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(document, handle)

    def project_cq_only(self):
        """The project files as the deploy now writes them: the `cq` entry point and nothing else."""
        self.write(access.OPENCODE, {"permission": {
            "bash": {pattern: "allow" for pattern in access.OPENCODE_BASH}}})
        self.write(access.CLAUDE, {"permissions": {"allow": list(access.CLAUDE_BASH)}})
        self.write(access.VSCODE, access.vscode_block())

    def test_the_family_grants_in_the_user_files_count(self):
        self.project_cq_only()
        patterns = access.patterns(self.repo, os.path.expanduser("~"))
        self.write_user(os.path.join(self.env["XDG_CONFIG_HOME"], "opencode", "opencode.json"),
                        {"permissions": [{"action": "external_directory", "resource": p,
                                          "effect": "allow"} for p in patterns]})
        self.write_user(os.path.join(self.env["CLAUDE_CONFIG_DIR"], "settings.json"),
                        {"permissions": {"allow": access.family_rules(
                            self.repo, os.path.expanduser("~"))}})
        value = access.report(self.repo)
        self.assertTrue(value["complete"], value)
        self.assertEqual(2, len(value["opencode"]["sources"]))
        self.assertEqual(2, len(value["claude"]["sources"]))
        self.assertNotIn("remedy:", access.human(value))

    def test_a_local_settings_file_counts_for_claude(self):
        self.project_cq_only()
        self.write(access.CLAUDE_LOCAL, {"permissions": {"allow": access.family_rules(
            self.repo, os.path.expanduser("~"))}})
        self.assertEqual([], access.report(self.repo)["claude"]["missingRules"])

    def test_missing_family_grants_name_the_bootstrap(self):
        self.project_cq_only()
        value = access.report(self.repo)
        self.assertEqual(3, len(value["opencode"]["missingPatterns"]))
        self.assertEqual(9, len(value["claude"]["missingRules"]))
        self.assertIn("cq bootstrap --write", access.human(value))

    def test_a_deny_or_ask_of_the_users_is_their_choice_not_a_missing_grant(self):
        self.project_cq_only()
        denied, asked, lacking = access.patterns(self.repo, os.path.expanduser("~"))
        self.write_user(os.path.join(self.env["XDG_CONFIG_HOME"], "opencode", "opencode.json"),
                        {"permission": {"external_directory": {denied: "deny", asked: "ask"}}})
        value = access.report(self.repo)
        self.assertEqual({denied: [f"`{denied}`: deny"], asked: [f"`{asked}`: ask"]},
                         {key: [rule.replace(os.path.expanduser("~"), "~") for rule in rules]
                          for key, rules in value["opencode"]["userRules"].items()})
        self.assertEqual([lacking], value["opencode"]["missingPatterns"])
        text = access.human(value)
        self.assertIn(f"your choice: {denied}", text)
        self.assertNotIn(f"missing pattern: {denied}", text)
        self.assertIn("cq bootstrap --write", text)

    def test_only_the_users_refusals_names_no_bootstrap_for_opencode(self):
        self.project_cq_only()
        self.write(access.CLAUDE_LOCAL, {"permissions": {"allow": access.family_rules(
            self.repo, os.path.expanduser("~"))}})
        self.write_user(os.path.join(self.env["XDG_CONFIG_HOME"], "opencode", "opencode.json"),
                        {"permission": {"external_directory": "deny"}})
        value = access.report(self.repo)
        self.assertEqual([], value["opencode"]["missingPatterns"])
        self.assertEqual(3, len(value["opencode"]["userRules"]))
        self.assertNotIn("remedy:", access.human(value))

    def test_a_null_permission_in_the_global_config_reads_as_absent(self):
        self.project_cq_only()
        path = os.path.join(self.env["XDG_CONFIG_HOME"], "opencode", "opencode.json")
        for document in ({"permission": None}, {"permission": {"external_directory": None}}):
            with self.subTest(document=document):
                self.write_user(path, document)
                value = access.report(self.repo)
                self.assertEqual(3, len(value["opencode"]["missingPatterns"]))
                self.assertEqual({}, value["opencode"]["userRules"])

    def opencode_under(self, user_rules, project_rules=None):
        """The report and its text over the user's `external_directory` rules (and the project's)."""
        self.project_cq_only()
        if project_rules is not None:
            self.write(access.OPENCODE, {"permission": {"external_directory": project_rules}})
        self.write_user(os.path.join(self.env["XDG_CONFIG_HOME"], "opencode", "opencode.json"),
                        {"permission": user_rules})
        value = access.report(self.repo)
        return value["opencode"], access.human(value)

    def family(self):
        return access.patterns(self.repo, os.path.expanduser("~"))

    def test_a_partial_deny_keeps_the_pattern_missing_and_is_named_beside_it(self):
        slots, inside, store = self.family()
        part = slots.replace("*", "x/*")
        item, text = self.opencode_under(
            {"external_directory": {inside: "allow", store: "allow", part: "deny"}})
        self.assertEqual([slots], item["missingPatterns"])
        self.assertEqual({}, item["userRules"])
        self.assertEqual([slots], list(item["partialRules"]))
        self.assertEqual([], item["unwrittenPatterns"])
        self.assertIn(f"missing pattern: {slots} — your rule(s)", text)
        self.assertNotIn("your choice", text)
        self.assertIn("cq bootstrap --write", text)

    def test_a_partial_deny_the_bootstrap_will_not_write_over_names_no_remedy_for_it(self):
        slots, inside, store = self.family()
        self.write(access.CLAUDE_LOCAL, {"permissions": {"allow": access.family_rules(
            self.repo, os.path.expanduser("~"))}})
        item, text = self.opencode_under(
            {"external_*": {slots.replace("*", "x"): "deny"},
             "external_directory": {inside: "allow", store: "allow"}})
        self.assertEqual([slots], item["missingPatterns"])
        self.assertEqual([slots], item["unwrittenPatterns"])
        self.assertIn("the bootstrap does not write it over them", text)
        self.assertNotIn("remedy:", text)

    def test_a_whole_deny_given_back_in_part_by_a_later_allow_is_missing(self):
        slots, _inside, _store = self.family()
        item, text = self.opencode_under(
            {"external_directory": {"*": "deny", slots.replace("*", "1"): "allow"}})
        self.assertIn(slots, item["missingPatterns"])
        self.assertNotIn(slots, item["userRules"])

    def test_a_deny_for_another_tool_leaves_every_pattern_missing(self):
        item, text = self.opencode_under({"read": "deny", "bash": {"*": "deny"}})
        self.assertEqual(self.family(), item["missingPatterns"])
        self.assertEqual(({}, {}), (item["userRules"], item["partialRules"]))

    ANY = {"action": "*", "resource": "*", "effect": "allow"}

    def over(self, *documents):
        """`external_access` over the global files, the first one the file written."""
        return opencode_rules.external_access(
            [(at == 0, document) for at, document in enumerate(documents)], documents[0],
            self.family(), self.home)

    def test_an_allow_that_covers_the_pattern_leaves_nothing_missing(self):
        for document in ({"permissions": [self.ANY]}, {"permission": "allow"},
                         {"permission": {"external_directory": "allow"}},
                         {"permission": {"external_directory": {"~/*": "allow", "/*": "allow"}}},
                         {"permissions": [{**self.ANY, "effect": "deny"}, self.ANY]}):
            with self.subTest(document=document):
                self.assertEqual(([], {}), self.over(document))
                self.assertEqual(([], {}), self.over({}, document))

    def test_a_deny_or_ask_read_after_the_covering_allow_still_wins(self):
        slots, _inside, _store = self.family()
        for effect in ("deny", "ask"):
            whole = {"action": "external_directory", "resource": "*", "effect": effect}
            part = {**whole, "resource": slots.replace("*", "1/*")}
            with self.subTest(effect=effect):
                missing, lost = self.over({"permissions": [self.ANY, whole]})
                self.assertEqual(([], self.family()), (missing, list(lost)))
                missing, lost = self.over({"permissions": [self.ANY, part]})
                self.assertEqual(([], [slots]), (missing, list(lost)))
                # The order two files merge in is unknown, so a refusal of the other one counts.
                missing, lost = self.over({"permissions": [self.ANY]}, {"permissions": [whole]})
                self.assertEqual(([], self.family()), (missing, list(lost)))

    def test_an_allow_that_covers_less_or_another_action_changes_nothing(self):
        slots, _inside, _store = self.family()
        for rule in ({**self.ANY, "action": "edit"}, {**self.ANY, "resource": slots.replace("*", "1")}):
            with self.subTest(rule=rule):
                self.assertEqual((self.family(), {}), self.over({"permissions": [rule]}))

    def test_no_deny_leaves_every_pattern_missing(self):
        item, text = self.opencode_under({})
        self.assertEqual(self.family(), item["missingPatterns"])
        self.assertEqual(({}, {}), (item["userRules"], item["partialRules"]))
        self.assertNotIn("refuse part", text)

    def test_a_deny_in_the_project_or_in_the_local_settings_is_not_their_choice(self):
        slots, _inside, _store = self.family()
        self.write(access.CLAUDE_LOCAL, {"permissions": {"deny": [f"Read({slots}/**)"]}})
        item, text = self.opencode_under({}, project_rules={"*": "deny"})
        self.assertEqual(self.family(), item["missingPatterns"])
        self.assertEqual({}, item["userRules"])
        self.assertNotIn("your choice", text)
        self.assertIn("cq bootstrap --write", text)
        # Nor does it turn a partial deny of the global config into a whole one.
        item, _text = self.opencode_under(
            {"external_directory": {slots.replace("*", "x/*"): "deny"}},
            project_rules={"*": "deny"})
        self.assertIn(slots, item["missingPatterns"])
        self.assertEqual({}, item["userRules"])

    def test_a_deny_that_differs_only_in_case_is_a_choice_only_where_paths_fold(self):
        slots, inside, store = self.family()
        other = slots.replace("proj", "Proj")
        rules = {inside: "allow", store: "allow", other: "deny"}
        for platform, chosen in (("linux", False), ("darwin", True), ("win32", True)):
            for held in (False, True):  # before and after the bootstrap writes the allow
                written = {slots: "allow", **rules} if held else rules
                with self.subTest(platform=platform, held=held), mock.patch.object(
                        opencode_rules, "sys", mock.Mock(platform=platform), create=True):
                    item, text = self.opencode_under({"external_directory": written})
                    self.assertEqual([slots] if chosen else [], list(item["userRules"]))
                    self.assertEqual([] if chosen or held else [slots], item["missingPatterns"])
                    self.assertEqual(chosen, "your choice" in text)

    def test_a_deny_in_the_exact_case_is_still_a_choice_on_linux(self):
        slots, inside, store = self.family()
        with mock.patch.object(opencode_rules, "sys", mock.Mock(platform="linux"), create=True):
            item, _text = self.opencode_under(
                {"external_directory": {inside: "allow", store: "allow", slots: "deny"}})
        self.assertEqual([slots], list(item["userRules"]))

    def test_a_choice_leaves_the_list_once_the_pattern_is_held_and_effective(self):
        slots, inside, store = self.family()
        rules = {inside: "allow", store: "allow"}
        item, _text = self.opencode_under({"external_directory": {**rules, "*": "deny"}})
        self.assertIn(slots, item["userRules"])
        item, _text = self.opencode_under(
            {"external_directory": {"*": "deny", **rules, slots: "allow"}})
        self.assertEqual({}, item["userRules"])
        self.assertEqual([], item["missingPatterns"])

    def test_a_project_allow_under_any_spelling_leaves_no_choice(self):
        slots, _inside, _store = self.family()
        self.project_cq_only()
        self.write_user(os.path.join(self.env["XDG_CONFIG_HOME"], "opencode", "opencode.json"),
                        {"permission": {"external_directory": "deny"}})
        for permission in ({"external_directory": "allow"}, {"*": "allow"}, "allow"):
            with self.subTest(permission=permission):
                self.write(access.OPENCODE, {"permission": permission})
                item = access.report(self.repo)["opencode"]
                self.assertEqual({}, item["userRules"])
                self.assertIn(slots, item["missingPatterns"])

    def write(self, rel, document):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(document, handle)

    def complete(self):
        home = self.home
        # The report derives the family from the real repo, so the artifacts must name it.
        patterns = access.patterns(self.repo, home)
        rules = access.claude_rules(self.repo, home)
        self.write(access.OPENCODE, {"permission": {
            "external_directory": {pattern: "allow" for pattern in patterns},
            "bash": {pattern: "allow" for pattern in access.OPENCODE_BASH}}})
        self.write(access.CLAUDE, {"permissions": {"allow": rules}})
        self.write(access.VSCODE, access.vscode_block())

    def test_a_complete_target_reports_complete(self):
        self.complete()
        value = access.report(self.repo)
        self.assertTrue(value["complete"], value)
        self.assertEqual("present", value["family"]["state"])
        self.assertEqual("complete", access.summary(value).split(" — ")[0][len("access: "):])

    def test_a_missing_artifact_is_named_per_client(self):
        value = access.report(self.repo)
        self.assertFalse(value["complete"])
        self.assertEqual("absent", value["opencode"]["state"])
        self.assertEqual("absent", value["claude"]["state"])
        self.assertEqual("absent", value["vscode"]["state"])
        self.assertIn("opencode", access.summary(value))

    def test_a_snippet_pasted_before_the_deny_rule_is_incomplete(self):
        block = access.vscode_block()
        block[access.AUTO_APPROVE] = {key: value for key, value in block[access.AUTO_APPROVE].items()
                                      if value}
        self.write(access.VSCODE, block)
        self.assertFalse(access.report(self.repo)["vscode"]["keys"][access.AUTO_APPROVE])

    def test_a_stale_pattern_is_reported_with_its_remedy(self):
        self.complete()
        path = os.path.join(self.repo, access.OPENCODE)
        with open(path, encoding="utf-8") as handle:
            document = json.load(handle)
        document["permission"]["external_directory"] = {
            "/nonexistent/old/quenching-slot-*": "allow",
            "/nonexistent/old/quenching.*": "allow"}
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(document, handle)
        value = access.report(self.repo)
        self.assertEqual(2, len(value["opencode"]["stalePatterns"]))
        self.assertIn("stale", access.summary(value))

    def test_a_jsonc_vscode_file_is_read(self):
        path = os.path.join(self.repo, access.VSCODE)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("{\n  // comment\n  \"chat.tools.terminal.blockDetectedFileWrites\": "
                         "\"never\",\n}")
        self.assertEqual("present", access.report(self.repo)["vscode"]["state"])

    def test_human_prints_the_block_and_the_invocation(self):
        self.complete()
        text = access.human(access.report(self.repo))
        self.assertIn("chat.tools.terminal.autoApprove", text)
        self.assertIn("copilot --add-dir", text)

    def test_outside_a_git_repository_the_family_is_absent(self):
        plain = os.path.join(self.tmp, "plain")
        os.makedirs(plain)
        value = access.report(plain)
        self.assertEqual("absent", value["family"]["state"])
        self.assertFalse(value["complete"])
        self.assertIn("no family", access.summary(value))


class NotUtf8Test(unittest.TestCase):
    """A client file saved in cp1252 or UTF-16 is `unreadable`, never a traceback."""

    ENCODINGS = ("cp1252", "utf-16")

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "proj")
        _git("init", "-q", self.repo, cwd=self.tmp)
        home = os.path.join(self.tmp, "home")
        self.env = {**os.environ, "HOME": home, "USERPROFILE": home,
                    "CLAUDE_CONFIG_DIR": os.path.join(home, ".claude"),
                    "XDG_CONFIG_HOME": os.path.join(home, ".config")}
        self.env.pop("OPENCODE_CONFIG", None)
        self.files = [
            *(os.path.join(self.repo, rel) for rel in
              (access.CLAUDE, access.CLAUDE_LOCAL, access.OPENCODE, access.VSCODE)),
            access.claude_user_settings(self.env),
            os.path.join(self.env["XDG_CONFIG_HOME"], "opencode", "opencode.json")]

    def put(self, path, data):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(data)

    def doctor(self, *args):
        done = subprocess.run([sys.executable, str(CQ), "doctor", *args, "--root", self.repo],
                              capture_output=True, text=True, encoding="utf-8", env=self.env)
        self.assertNotIn("Traceback", done.stderr)
        return done

    def test_each_file_is_unreadable_by_name_and_the_report_still_comes_out(self):
        for encoding in self.ENCODINGS:
            for path in self.files:
                self.put(path, '{"nota": "configura\u00e7\u00e3o"}'.encode(encoding))
            done = self.doctor("--access", "--json")
            self.assertEqual(0, done.returncode, done.stderr)
            payload = json.loads(done.stdout)
            items = [*payload["claude"]["sources"], *payload["opencode"]["sources"],
                     payload["vscode"]]
            self.assertEqual(["unreadable"] * len(self.files), [item["state"] for item in items])
            self.assertEqual("present", payload["family"]["state"])
            text = self.doctor("--access")
            default = self.doctor()
            as_json = self.doctor("--json")
            self.assertEqual(default.returncode, as_json.returncode)
            self.assertIn("access", json.loads(as_json.stdout))
            for path in self.files:
                reason = f"{os.path.realpath(path)} {access.NOT_UTF8}"
                for out in (text.stdout, default.stdout):
                    self.assertIn(reason, out.replace(path, os.path.realpath(path)))
            self.assertIn("Copilot CLI", text.stdout)

    def test_a_missing_file_stays_absent(self):
        payload = json.loads(self.doctor("--access", "--json").stdout)
        self.assertEqual("absent", payload["claude"]["state"])


class TheDoctorAccessReport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "proj")
        _git("init", "-q", self.repo, cwd=self.tmp)
        os.makedirs(os.path.join(self.tmp, "proj-slot-1"))

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(CQ), "doctor", *args, "--root", self.repo],
                              capture_output=True, text=True, encoding="utf-8")

    def test_the_cli_prints_the_payload_and_writes_nothing(self):
        done = self.run_cli("--access", "--json")
        self.assertEqual(0, done.returncode, done.stderr)
        payload = json.loads(done.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual("present", payload["family"]["state"])
        self.assertIn("copilotCli", payload)
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".vscode", "settings.json")))

    def test_the_cli_prints_the_human_block(self):
        done = self.run_cli("--access")
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("chat.tools.terminal.autoApprove", done.stdout)
        self.assertIn("copilot --add-dir", done.stdout)

    def test_access_with_write_refuses(self):
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code = doctor.run(False, self.repo, access=True, write=True)
        self.assertEqual(2, code)

    def test_the_default_report_carries_the_access_line(self):
        minimal = {"root": self.repo,
                   "python": {"available": True, "version": "3.12", "required": "3.11"},
                   "requirements": [], "missing": [], "backend": None,
                   "profile": {"effective": []}}
        out = io.StringIO()
        with mock.patch.object(doctor, "inspect_environment", return_value=minimal), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = doctor.run(False, self.repo)
        self.assertEqual(0, code)
        self.assertIn("access:", out.getvalue())


if __name__ == "__main__":
    unittest.main()
