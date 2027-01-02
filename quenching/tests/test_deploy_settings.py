"""The pure merge of quenching's hooks and `attribution` into `.claude/settings.json`."""

import _paths  # noqa: F401
import fnmatch
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.common import modules  # noqa: E402
from quenching.common import access  # noqa: E402
from quenching.deploy import mcpfiles, settings  # noqa: E402

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from _hook_rules import install  # noqa: E402
from _tools import bash  # noqa: E402

# The shells a hook command may land in, resolved once. `bash` is `_tools.bash()`: on Windows the
# bare name reaches the WSL launcher, which runs nothing when no distribution is installed.
SHELLS = {"bash": bash(), "sh": shutil.which("sh"), "pwsh": shutil.which("pwsh")}

COAUTHOR = {"name": "deny-claude-coauthor", "event": "PreToolUse", "matcher": "Bash", "timeout": 30}
WARN = {"name": "warn-git-add-all", "event": "PreToolUse", "matcher": "Bash", "timeout": 30}
USER_HOOK = {"type": "command", "command": "guard.sh"}


def want(*declared):
    return settings.desired_entries(list(declared))


def load(merged):
    return json.loads(merged.text)


class TheSettingsMerge(unittest.TestCase):
    def test_a_missing_file_gets_the_hook_and_the_empty_attribution(self):
        merged = settings.merge(None, want(COAUTHOR), settings.ATTRIBUTION)
        doc = load(merged)
        entry = doc["hooks"]["PreToolUse"][0]
        self.assertEqual("Bash", entry["matcher"])
        self.assertEqual(30, entry["hooks"][0]["timeout"])
        self.assertIn("'.agents/quenching/assets/hooks/dispatch.py'", entry["hooks"][0]["command"])
        self.assertTrue(entry["hooks"][0]["command"].startswith("python3 -I -c "))
        self.assertTrue(entry["hooks"][0]["command"].endswith('" --deadline=25 --merged=PreToolUse deny-claude-coauthor'))
        self.assertEqual({"commit": "", "pr": ""}, doc["attribution"])
        self.assertEqual(["commit", "pr"], merged.attribution)

    def test_it_is_idempotent(self):
        first = settings.merge(None, want(COAUTHOR, WARN), settings.ATTRIBUTION, [])
        second = settings.merge(first.text, want(COAUTHOR, WARN), settings.ATTRIBUTION, first.attribution)
        self.assertEqual(first.text, second.text)
        self.assertEqual(["commit", "pr"], second.attribution)

    def test_the_users_entries_and_keys_survive_in_order(self):
        current = json.dumps({"enabledPlugins": {"context7": True},
                              "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [USER_HOOK]}],
                                        "Stop": [{"hooks": [USER_HOOK]}]}})
        doc = load(settings.merge(current, want(COAUTHOR)))
        self.assertEqual({"context7": True}, doc["enabledPlugins"])
        self.assertEqual(USER_HOOK, doc["hooks"]["PreToolUse"][0]["hooks"][0])
        self.assertEqual(2, len(doc["hooks"]["PreToolUse"]))
        self.assertEqual([{"hooks": [USER_HOOK]}], doc["hooks"]["Stop"])

    def test_an_own_entry_is_updated_in_place(self):
        first = load(settings.merge(json.dumps({"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [USER_HOOK]}]}}), want(COAUTHOR)))
        first["hooks"]["PreToolUse"][1]["hooks"][0]["timeout"] = 99
        first["hooks"]["PreToolUse"].insert(0, {"matcher": "Edit", "hooks": [USER_HOOK]})
        doc = load(settings.merge(json.dumps(first), want(COAUTHOR)))
        self.assertEqual(30, doc["hooks"]["PreToolUse"][2]["hooks"][0]["timeout"])
        self.assertEqual(3, len(doc["hooks"]["PreToolUse"]))

    def test_a_mixed_group_loses_only_the_own_hook(self):
        own = {"type": "command", "command": settings.dispatch_command(["deny-claude-coauthor"]), "timeout": 5}
        current = json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [USER_HOOK, own]}]}})
        merged = settings.merge(current, [])
        self.assertEqual({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [USER_HOOK]}]}}, load(merged))

    def test_removal_drops_the_emptied_group_event_and_hooks_key(self):
        added = settings.merge(None, want(COAUTHOR, WARN), settings.ATTRIBUTION)
        removed = settings.merge(added.text, [], None, added.attribution)
        self.assertEqual({}, load(removed))

    def test_a_narrower_selection_removes_only_the_module_that_left(self):
        added = settings.merge(None, want(COAUTHOR, WARN))
        narrowed = load(settings.merge(added.text, want(COAUTHOR)))
        commands = [h["command"] for g in narrowed["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertEqual(1, len(commands))
        self.assertTrue(commands[0].endswith('" --deadline=25 --merged=PreToolUse deny-claude-coauthor'))

    def test_one_matcher_gets_one_entry_running_every_body(self):
        doc = load(settings.merge(None, want({**COAUTHOR, "timeout": 7}, WARN)))
        group, = doc["hooks"]["PreToolUse"]
        hook, = group["hooks"]
        self.assertTrue(hook["command"].endswith('" --deadline=25 --merged=PreToolUse deny-claude-coauthor warn-git-add-all'))
        self.assertEqual(30, hook["timeout"])
        other = want(COAUTHOR, {**WARN, "matcher": "Edit"})
        self.assertEqual(["Bash", "Edit"], [e["matcher"] for e in other])

    def test_the_old_one_entry_per_hook_layout_converges_in_one_pass(self):
        legacy = {"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "timeout": 5, "command": (
                "python3 -I -c \"import os,runpy,sys;p=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR') "
                f"or os.getcwd(),'.agents/quenching/assets/hooks/{name}.py');runpy.run_path(p)\"")}]}
            for name in ("deny-claude-coauthor", "warn-git-add-all")]}}
        first = settings.merge(json.dumps(legacy), want(COAUTHOR, WARN))
        group, = load(first)["hooks"]["PreToolUse"]
        self.assertEqual([settings.dispatch_command(["deny-claude-coauthor", "warn-git-add-all"], deadline=25,
                                                    merged="PreToolUse")],
                         [h["command"] for h in group["hooks"]])
        self.assertEqual(first.text, settings.merge(first.text, want(COAUTHOR, WARN)).text)

    def test_a_shell_pair_of_several_rules_gets_one_handler_with_no_if(self):
        git, pr = "Bash(git *)", "Bash(gh pr *)"
        plain = {**COAUTHOR, "name": "plain"}
        doc = load(settings.merge(None, want({**COAUTHOR, "if": [git, pr, git]},
                                             {**WARN, "if": [git], "timeout": 40}, plain)))
        group, = doc["hooks"]["PreToolUse"]
        hook, = group["hooks"]
        self.assertNotIn("if", hook)
        self.assertEqual(40, hook["timeout"])
        self.assertTrue(hook["command"].endswith(
            '" --deadline=35 --merged=PreToolUse deny-claude-coauthor warn-git-add-all plain'))

    def test_a_pair_of_one_rule_and_a_pair_that_is_not_a_shell_keep_their_rules(self):
        git = "Bash(git *)"
        hook, = load(settings.merge(None, want({**COAUTHOR, "if": [git]})))["hooks"]["PreToolUse"][0]["hooks"]
        self.assertEqual(git, hook["if"])
        self.assertNotIn("--merged", hook["command"])
        edits = load(settings.merge(None, want({**COAUTHOR, "matcher": "Edit",
                                                "if": ["Edit(*.py)", "Edit(*.ts)"]})))
        self.assertEqual(["Edit(*.py)", "Edit(*.ts)"],
                         [h["if"] for h in edits["hooks"]["PreToolUse"][0]["hooks"]])

    def test_a_narrower_shell_matcher_joins_the_shared_handler(self):
        wide = {**COAUTHOR, "matcher": "Bash|PowerShell"}
        body = {**COAUTHOR, "name": "tools/x.py", "if": ["Bash(pytest *)"]}
        entry, = want(wide, body)
        self.assertEqual(("Bash|PowerShell", ["deny-claude-coauthor", "tools/x.py"]),
                         (entry["matcher"], entry["hooks"]))
        self.assertEqual({"PreToolUse": {"tools/x.py": {"if": ["Bash(pytest *)"], "tools": ["bash"]}}},
                         settings.body_filters([wide, body]))
        alone = {**body, "matcher": "Bash"}
        self.assertEqual({}, settings.body_filters([alone]))  # one rule: it stays on the handler

    def test_an_older_deploy_s_filtered_handlers_give_way_keeping_what_the_user_added(self):
        def old(rule, **extra):
            return {"type": "command", "timeout": 30, "if": rule, **extra,
                    "command": settings.dispatch_command(["guard-shell"], deadline=25)}
        current = json.dumps({"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
            USER_HOOK, old("Bash(git *)", statusMessage="mine", once=True),
            old("Bash(gh *)", note="too", **{"async": True})]}]}})
        wanted = want({**COAUTHOR, "if": ["Bash(git *)", "Bash(gh *)"]})
        first = settings.merge(current, wanted)
        theirs, hook = load(first)["hooks"]["PreToolUse"][0]["hooks"]
        self.assertEqual(USER_HOOK, theirs)
        self.assertEqual(("mine", "too"), (hook["statusMessage"], hook["note"]))
        for key in ("if", "async", "once"):
            self.assertNotIn(key, hook)
        self.assertEqual(first.text, settings.merge(first.text, wanted).text)

    def test_an_entry_of_a_left_rule_or_module_leaves_no_stale_handler(self):
        first = settings.merge(None, want({**COAUTHOR, "if": ["Bash(git *)", "Bash(gh pr *)"]}))
        narrowed, = load(settings.merge(first.text, want({**COAUTHOR, "if": ["Bash(gh pr *)"]}))
                         )["hooks"]["PreToolUse"][0]["hooks"]
        self.assertEqual("Bash(gh pr *)", narrowed["if"])
        self.assertEqual({}, load(settings.merge(first.text, [])))

    def test_a_name_a_shell_could_expand_is_refused(self):
        for name in ("a b", "x;rm", "$x", "dispatch"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                settings.dispatch_command([name])

    def test_a_repository_body_joins_the_entry_of_its_pair(self):
        body = {"name": "tools/hooks/deny-rm.py", "event": "PreToolUse", "matcher": "Bash",
                "timeout": 40}
        doc = load(settings.merge(None, want(COAUTHOR, WARN, body)))
        group, = doc["hooks"]["PreToolUse"]
        hook, = group["hooks"]
        self.assertTrue(hook["command"].endswith(
            '" --deadline=35 --merged=PreToolUse deny-claude-coauthor warn-git-add-all tools/hooks/deny-rm.py'))
        self.assertEqual(40, hook["timeout"])
        alone = want({**body, "matcher": "Edit"})
        self.assertEqual(["Edit"], [e["matcher"] for e in alone])

    def test_a_repository_path_outside_the_root_or_shell_unsafe_is_refused(self):
        for name in ("../x.py", "/abs/x.py", "a/../../x.py", "a b.py", "x;rm.py", "C:\\x.py",
                     "x.sh", "$HOME/x.py"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                settings.dispatch_command([name])

    def test_the_deadline_sits_under_the_timeout(self):
        self.assertEqual(25, settings.deadline_for(30))
        self.assertEqual(295, settings.deadline_for(300))
        self.assertEqual(1, settings.deadline_for(5))

    def test_attribution_keeps_a_value_the_user_set_and_warns(self):
        current = json.dumps({"attribution": {"commit": "Co-authored by me"}})
        merged = settings.merge(current, [], settings.ATTRIBUTION, [])
        doc = load(merged)
        self.assertEqual({"commit": "Co-authored by me", "pr": ""}, doc["attribution"])
        self.assertEqual(["pr"], merged.attribution)
        self.assertEqual(1, len(merged.warnings))

    def test_removal_keeps_attribution_the_user_owns(self):
        current = json.dumps({"attribution": {"commit": "", "pr": "mine"}})
        merged = settings.merge(current, [], None, ["commit", "pr"])
        self.assertEqual({"attribution": {"pr": "mine"}}, load(merged))
        untouched = settings.merge(json.dumps({"attribution": {"commit": ""}}), [], None, [])
        self.assertEqual({"attribution": {"commit": ""}}, json.loads(untouched.text))

    def test_a_semantically_equal_file_is_returned_byte_for_byte(self):
        current = '{"a":1}'
        self.assertEqual(current, settings.merge(current, []).text)
        self.assertIsNone(settings.merge(None, []).text)

    def test_it_refuses_what_it_cannot_merge_safely(self):
        for text in ("{not json", "[]", '{"hooks": []}', '{"hooks": {"PreToolUse": {}}}',
                     '{"attribution": "x"}'):
            with self.subTest(text=text):
                with self.assertRaises(settings.SettingsRefusal):
                    settings.merge(text, want(COAUTHOR), settings.ATTRIBUTION)

    def test_a_legacy_shell_entry_is_rewritten_in_place(self):
        legacy = ('test -f "$CLAUDE_PROJECT_DIR/.agents/quenching/assets/hooks/deny-claude-coauthor.sh" '
                  '|| exit 0; bash "$CLAUDE_PROJECT_DIR/.agents/quenching/assets/hooks/deny-claude-coauthor.sh"')
        current = json.dumps({"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [USER_HOOK, {"type": "command", "command": legacy, "timeout": 5}]}]}})
        doc = load(settings.merge(current, want(COAUTHOR)))
        group, = doc["hooks"]["PreToolUse"]
        self.assertEqual([USER_HOOK["command"], settings.dispatch_command(["deny-claude-coauthor"], deadline=25, merged="PreToolUse")],
                         [h["command"] for h in group["hooks"]])

    def test_a_widened_matcher_moves_the_entry_instead_of_duplicating_it(self):
        added = settings.merge(None, want(COAUTHOR))
        widened = load(settings.merge(added.text, want({**COAUTHOR, "matcher": "Bash|PowerShell"})))
        self.assertEqual(["Bash|PowerShell"], [g["matcher"] for g in widened["hooks"]["PreToolUse"]])


class TheManifestIf(unittest.TestCase):
    """`owned.hooks[].if`, validated when the deploy manifest is loaded."""

    def load(self, hook):
        root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        manifest = json.loads((PLUGIN_ROOT / "assets" / "modules.json").read_text(encoding="utf-8"))
        manifest["modules"] = [{"name": "m", "owned": {"hooks": [hook], "packages": [],
                                                       "agents": False, "skills": []},
                                "generatedSupport": {"packages": [], "references": []}}]
        path = root / modules.MANIFEST
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(manifest), encoding="utf-8")
        (path.parent / "hooks").mkdir()
        (path.parent / "hooks" / f"{hook['name']}.py").write_text("", encoding="utf-8")
        return modules.load_manifest(root)

    def test_a_list_of_rules_is_accepted(self):
        self.load({**COAUTHOR, "event": "PreToolUse",
                   "if": ["Bash(git *)", "Bash(*cq git *)", "PowerShell(gh pr *)", "Bash"]})

    def test_a_shell_expandable_rule_or_a_bad_shape_is_refused(self):
        for value in ([], "Bash(git *)", ["Bash(git $X)"], ["Bash(`id`)"], ["Bash(%X%)"],
                      ["Bash(!x)"], ['Bash("x")'], ["Bash("]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.load({**COAUTHOR, "if": value})

    def test_if_on_posttooluse_is_accepted(self):
        self.load({**COAUTHOR, "event": "PostToolUse", "if": ["Bash(*cq deploy *)"]})

    def test_if_outside_pretooluse_and_posttooluse_is_refused(self):
        for event in ("SessionStart", "Stop", "SubagentStop"):
            with self.subTest(event=event), self.assertRaises(ValueError):
                self.load({**COAUTHOR, "event": event, "if": ["Bash(git *)"]})

    def test_an_unknown_field_is_still_refused(self):
        with self.assertRaises(ValueError):
            self.load({**COAUTHOR, "when": ["Bash(git *)"]})


class TheHooksPrefix(unittest.TestCase):
    """A hook runs on every shell call, so its prefix never goes through uv."""

    def test_a_direct_prefix_is_kept_without_a_warning(self):
        for prefix in (["python3"], ["py", "-3"], ["C:/Python312/python.exe"]):
            with self.subTest(prefix=prefix):
                self.assertEqual((prefix, None), mcpfiles.direct_prefix(prefix, None, "."))

    def test_uv_and_uvx_give_way_to_the_recorded_direct_prefix(self):
        for prefix in (["uv", "run", "python"], ["uvx", "python"], ["C:\\bin\\UV.EXE", "run", "python"]):
            with self.subTest(prefix=prefix):
                chosen, warning = mcpfiles.direct_prefix(prefix, ["python"], ".")
                self.assertEqual(["python"], chosen)
                self.assertIn("runs through uv", warning)

    def test_without_a_record_the_probe_picks_an_interpreter(self):
        chosen, warning = mcpfiles.direct_prefix(["uv", "run", "python"], ["uv", "run", "python"], ".")
        self.assertNotIn(chosen[0], ("uv", "uvx"))
        self.assertIsNotNone(warning)


class ThePolyglotCommand(unittest.TestCase):
    """The same line must reach Python unchanged from bash, PowerShell and cmd."""

    def setUp(self):
        self.root = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        hooks = self.root / settings.MARKER
        hooks.mkdir(parents=True)
        for name in ("dispatch", "_rules", "deny-claude-coauthor", "warn-git-add-all"):
            shutil.copy(PLUGIN_ROOT / "assets" / "hooks" / f"{name}.py", hooks)
        install(self.root)

    def run_in(self, shell, command, payload, **env):
        argv = {"bash": [SHELLS["bash"], "-c", command], "sh": [SHELLS["sh"], "-c", command],
                "pwsh": [SHELLS["pwsh"], "-NoProfile", "-Command", command]}[shell]
        done = subprocess.run(argv, input=payload, capture_output=True, text=True, cwd=self.root,
                              env={**os.environ, "QUENCHING_ALLOW_CLAUDE_COAUTHOR": "", **env})
        self.assertEqual(0, done.returncode, done.stderr)
        return json.loads(done.stdout)

    def test_the_code_holds_nothing_a_shell_would_expand(self):
        command = settings.dispatch_command(["deny-claude-coauthor", "warn-git-add-all"])
        code = command.split(" -I -c ", 1)[1].rsplit(" deny-claude-coauthor", 1)[0]
        self.assertTrue(code.startswith('"') and code.endswith('"'))
        for char in ('"', "$", "`", "%", "!"):
            self.assertNotIn(char, code[1:-1], char)

    def test_the_declared_prefix_leads_the_command(self):
        command = settings.dispatch_command(["x"], ["py", "-3"])
        self.assertTrue(command.startswith("py -3 -I -c "))

    def test_it_runs_the_body_and_fails_open_without_it_in_every_available_shell(self):
        # The interpreter in its `/` spelling: bash would eat the `\` of `C:\...\python.exe`, and
        # every shell here reads `C:/.../python.exe` as the same program.
        python = pathlib.Path(sys.executable).as_posix()
        command = settings.dispatch_command(["deny-claude-coauthor", "warn-git-add-all"], [python],
                                            deadline=25, merged="PreToolUse")
        attributed = json.dumps({"tool_name": "Bash", "tool_input": {
            "command": 'git add -A; git commit -m x -m "Co-Authored-By: Claude <noreply@anthropic.com>"'}})
        shells = [shell for shell, path in SHELLS.items() if path]
        self.assertIn("bash", shells)
        for shell in shells:
            with self.subTest(shell=shell):
                out = self.run_in(shell, command, attributed, CLAUDE_PROJECT_DIR=str(self.root))
                self.assertEqual("deny", out["hookSpecificOutput"]["permissionDecision"])
                self.assertIn("/quenching-git commit", out["systemMessage"])  # both bodies, one process
                fallback = self.run_in(shell, command, attributed, CLAUDE_PROJECT_DIR="")  # the working directory
                self.assertEqual("deny", fallback["hookSpecificOutput"]["permissionDecision"])
                self.assertEqual({}, self.run_in(shell, command, attributed,
                                                 CLAUDE_PROJECT_DIR=str(self.root / "absent")))


class TheMcpjsonApproval(unittest.TestCase):
    def test_the_registered_server_is_approved_beside_the_users_names(self):
        merged = settings.merge('{"enabledMcpjsonServers": ["mine"]}', [], None, [], mcpjson=True)
        self.assertEqual(["mine", "quenching"], load(merged)["enabledMcpjsonServers"])
        self.assertTrue(merged.mcpjson)

    def test_an_approval_the_user_wrote_is_not_claimed(self):
        text = '{"enabledMcpjsonServers": ["quenching"]}'
        merged = settings.merge(text, [], None, [], mcpjson=True)
        self.assertEqual(text, merged.text)
        self.assertFalse(merged.mcpjson)

    def test_a_disabled_server_stays_off_with_a_warning(self):
        text = '{"disabledMcpjsonServers": ["quenching"]}'
        merged = settings.merge(text, [], None, [], mcpjson=True)
        self.assertEqual(text, merged.text)
        self.assertTrue(any("disabledMcpjsonServers" in w for w in merged.warnings))

    def test_removal_takes_out_only_what_the_deploy_wrote(self):
        text = '{"enabledMcpjsonServers": ["mine", "quenching"]}'
        self.assertEqual(text, settings.merge(text, [], None, [], mcpjson=False).text)
        out = settings.merge(text, [], None, [], mcpjson=False, mcpjson_recorded=True)
        self.assertEqual(["mine"], load(out)["enabledMcpjsonServers"])
        alone = settings.merge('{"enabledMcpjsonServers": ["quenching"]}', [], None, [],
                               mcpjson=False, mcpjson_recorded=True)
        self.assertEqual({}, load(alone))

    def test_a_list_that_is_not_a_list_refuses(self):
        with self.assertRaises(settings.SettingsRefusal):
            settings.merge('{"enabledMcpjsonServers": "quenching"}', [], None, [], mcpjson=True)


class ThePermissionsMerge(unittest.TestCase):
    RULE = "Bash(.agents/quenching/bin/cq:*)"
    OTHER = "Read(~/src/proj-slot-*/**)"

    def test_a_missing_file_gets_allow_with_only_the_wanted_rules(self):
        merged = settings.merge(None, [], settings.ATTRIBUTION, [],
                                permissions=[self.RULE, self.OTHER])
        rules = load(merged)["permissions"]["allow"]
        self.assertEqual([self.RULE, self.OTHER], rules)
        self.assertEqual([self.RULE, self.OTHER], merged.permissions)

    def test_a_user_rule_and_the_deny_list_survive(self):
        text = json.dumps({"permissions": {"allow": ["Bash(git status)"],
                                           "deny": ["Read(~/.ssh/**)"]}})
        merged = settings.merge(text, [], settings.ATTRIBUTION, [], permissions=[self.RULE])
        doc = load(merged)
        self.assertEqual(["Bash(git status)", self.RULE], doc["permissions"]["allow"])
        self.assertEqual(["Read(~/.ssh/**)"], doc["permissions"]["deny"])
        self.assertEqual([self.RULE], merged.permissions)

    def test_a_rule_the_user_already_wrote_is_not_claimed(self):
        text = json.dumps({"permissions": {"allow": [self.RULE]}})
        merged = settings.merge(text, [], None, [], permissions=[self.RULE])
        self.assertEqual(text, merged.text)
        self.assertEqual([], merged.permissions)

    def test_it_is_idempotent_and_reuses_the_recorded_rules(self):
        first = settings.merge(None, [], settings.ATTRIBUTION, [], permissions=[self.RULE])
        second = settings.merge(first.text, [], settings.ATTRIBUTION, first.attribution,
                                permissions=[self.RULE], permissions_recorded=first.permissions)
        self.assertEqual(first.text, second.text)
        self.assertEqual([self.RULE], second.permissions)

    def test_a_recorded_rule_no_longer_wanted_leaves_and_a_user_rule_stays(self):
        text = json.dumps({"permissions": {"allow": ["Bash(git status)", self.RULE, self.OTHER]}})
        merged = settings.merge(text, [], None, [], permissions=[self.RULE],
                                permissions_recorded=[self.RULE, self.OTHER])
        self.assertEqual(["Bash(git status)", self.RULE], load(merged)["permissions"]["allow"])
        self.assertEqual([self.RULE], merged.permissions)

    def test_removal_takes_out_only_the_recorded_rule(self):
        text = json.dumps({"permissions": {"allow": ["Bash(git status)", self.RULE],
                                           "deny": ["Read(~/.ssh/**)"]}})
        out = settings.merge(text, [], None, [], permissions=None,
                             permissions_recorded=[self.RULE])
        doc = load(out)
        self.assertEqual(["Bash(git status)"], doc["permissions"]["allow"])
        self.assertEqual(["Read(~/.ssh/**)"], doc["permissions"]["deny"])
        alone = settings.merge(json.dumps({"permissions": {"allow": [self.RULE]}}), [], None, [],
                               permissions_recorded=[self.RULE])
        self.assertEqual({}, load(alone))

    def test_a_permissions_shape_that_is_not_an_object_refuses(self):
        with self.assertRaises(settings.SettingsRefusal):
            settings.merge('{"permissions": "allow"}', [], None, [], permissions=[self.RULE])

    def test_an_allow_that_is_not_a_list_refuses(self):
        with self.assertRaises(settings.SettingsRefusal):
            settings.merge('{"permissions": {"allow": "all"}}', [], None, [],
                           permissions=[self.RULE])


class TheAskForTheSend(unittest.TestCase):
    """`cq specs finding-return --write` publishes, so the deploy asks for it beside the allow."""

    ASK = list(access.CLAUDE_ASK)

    def merge(self, text, recorded=(), wanted=None):
        return settings.merge(text, [], None, [], permissions=list(access.CLAUDE_BASH),
                              ask=self.ASK if wanted is None else wanted,
                              ask_recorded=list(recorded))

    def test_one_ask_per_allowed_spelling_and_a_second_deploy_changes_nothing(self):
        first = self.merge(None)
        self.assertEqual(self.ASK, load(first)["permissions"]["ask"])
        self.assertEqual(self.ASK, first.ask)
        second = self.merge(first.text, recorded=first.ask)
        self.assertEqual(first.text, second.text)
        self.assertEqual(self.ASK, second.ask)

    def test_it_matches_the_send_and_not_the_dry_run(self):
        def asked(command):
            return any(fnmatch.fnmatchcase(command, pattern) for pattern in access.RETURN_PATTERNS)

        for prefix in access.CQ_PREFIXES:
            self.assertTrue(asked(f"{prefix} specs finding-return --write --plan ab"))
            self.assertTrue(asked(f"{prefix} --root /x specs finding-return --plan ab --write"))
            self.assertFalse(asked(f"{prefix} specs finding-return --json"))
            self.assertFalse(asked(f"{prefix} specs findings --write"))
        self.assertEqual(len(access.CLAUDE_BASH), len(access.RETURN_PATTERNS))

    def test_a_recorded_older_pattern_gives_way_to_the_new_one(self):
        older = [rule.replace("*specs *", "*specs ") for rule in self.ASK if "finding-return" in rule]
        self.assertNotEqual(older, self.ASK)
        text = json.dumps({"permissions": {"ask": ["Bash(git push:*)", *older]}})
        merged = self.merge(text, recorded=older)
        self.assertEqual(["Bash(git push:*)", *self.ASK], load(merged)["permissions"]["ask"])
        self.assertEqual(self.ASK, merged.ask)

    def test_the_users_entries_keep_their_values_and_order(self):
        text = json.dumps({"permissions": {"ask": ["Bash(git push:*)"], "deny": ["Read(~/.ssh/**)"],
                                           "allow": ["Bash(git status)"]}})
        doc = load(self.merge(text))["permissions"]
        self.assertEqual(["ask", "deny", "allow"], list(doc))
        self.assertEqual(["Bash(git push:*)", *self.ASK], doc["ask"])
        self.assertEqual(["Read(~/.ssh/**)"], doc["deny"])
        self.assertEqual(["Bash(git status)", *access.CLAUDE_BASH], doc["allow"])

    def left(self, verb, **rules):
        """Whether the deploy still writes its ask for `verb` beside the user's `rules`, by list name."""
        merged = self.merge(json.dumps({"permissions": rules}))
        return any(verb in rule for rule in merged.ask)

    def test_only_an_allow_of_the_whole_write_settles_the_send(self):
        own = ".agents/quenching/bin/cq specs finding-return"
        for allow in (f"{own}:*", f"{own} --write", f"{own} --write:*", "*finding-return*"):
            self.assertFalse(self.left("finding-return", allow=[f"Bash({allow})"]), allow)
        for allow in (own, f"{own} --plan:*", f"{own} --write --plan ab", f"{own} --write?", f"{own} --[w]rite",
                      f"{own} --write # x", f"{own} --check\n--write", "my-cq specs finding-return --write",
                      ".agents/quenching/bin/cq specs:*"):
            self.assertTrue(self.left("finding-return", allow=[f"Bash({allow})"]), allow)
        for name in ("ask", "deny"):
            self.assertTrue(self.left("finding-return", **{name: [f"Bash({own}:*)"]}), name)

    def test_only_an_allow_of_the_whole_write_settles_the_setup(self):
        for allow in ("cq bootstrap:*", "cq bootstrap --write", ".agents/quenching/bin/cq bootstrap *"):
            self.assertFalse(self.left("bootstrap", allow=[f"Bash({allow})"]), allow)
        for allow in ("cq bootstrap --check", "cq bootstrap --target x --write",
                      "cq bootstrap --write?", "cq bootstrap --check # --write", "cq bootstrap --check\n--write",
                      "my-cq bootstrap --write", "npm run bootstrap",
                      "cq bootstrap --root /home/x/R&D --write", "cq bootstrap --root=/a;b --write",
                      "cq bootstrap --root /a|b --target x --write", "cq bootstrap * --root a&&b --write"):
            self.assertTrue(self.left("bootstrap", allow=[f"Bash({allow})"]), allow)

    def test_an_ask_or_a_deny_of_the_users_keeps_ours_beside_their_allow(self):
        for name in ("ask", "deny"):
            self.assertTrue(self.left("bootstrap", allow=["Bash(cq bootstrap:*)"],
                                      **{name: ["Bash(cq bootstrap --write)"]}), name)
            self.assertTrue(self.left("finding-return", allow=["Bash(cq specs finding-return:*)"],
                                      **{name: ["Bash(cq specs finding-return --write)"]}), name)

    def test_the_per_user_setup_asks_unless_the_user_allows_the_write(self):
        rule = f"Bash({access.BOOTSTRAP_PATTERN})"
        self.assertIn(rule, self.merge(None).ask)
        for name, left in (("allow", False), ("deny", True)):
            merged = self.merge(json.dumps({"permissions": {name: ["Bash(cq bootstrap:*)"]}}))
            self.assertEqual(left, rule in merged.ask, name)

    def test_the_setup_asks_from_its_old_folder_and_with_the_verb_in_quotes(self):
        def asked(command):
            return any(fnmatch.fnmatchcase(command, rule.removeprefix("Bash(").removesuffix(")")) for rule in self.ASK)

        for call in ("sh bootstrap.sh", "./bootstrap.sh", "python3 bootstrap.py", "python3 -m bootstrap",
                     '.agents/quenching/bin/cq "bootstrap"', "cq 'bootstrap'", "cq bootstrap"):
            self.assertTrue(asked(f"{call} --write"), call)
            self.assertTrue(asked(f"{call} --cleanup-plugins --write"), call)
            self.assertFalse(asked(f"{call} --check"), call)
            self.assertFalse(asked(call), call)

    def test_only_a_recorded_ask_leaves(self):
        text = json.dumps({"permissions": {"ask": ["Bash(git push:*)", *self.ASK]}})
        out = settings.merge(text, [], None, [], ask_recorded=self.ASK)
        self.assertEqual({"ask": ["Bash(git push:*)"]}, load(out)["permissions"])
        kept = settings.merge(text, [], None, [], ask_recorded=[])
        self.assertEqual(text, kept.text)

    def test_an_ask_that_is_not_a_list_refuses(self):
        with self.assertRaises(settings.SettingsRefusal):
            self.merge('{"permissions": {"ask": "all"}}')


class TheSettingsPlanCarriesTheAccessRules(unittest.TestCase):
    """`cli._settings_merge`: the deploy writes the `cq` rules only, the same on every machine, and
    takes out a path rule an earlier deploy recorded (the per-user bootstrap owns those)."""

    def setUp(self):
        sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))
        from quenching.deploy import cli
        self.cli = cli
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        subprocess.run(["git", "init", "-q", self.tmp], check=True, capture_output=True)

    def built(self):
        return {"settings": {"hooks": [], "attribution": None, "mcpjson": False},
                "manifest": {"claudeSettings": {}}}

    def test_only_the_cq_rules_land_in_the_file_and_the_manifest(self):
        from quenching.common import access
        built = self.built()
        merged = self.cli._settings_merge(pathlib.Path(self.tmp), built, None)
        rules = json.loads(merged["text"])["permissions"]["allow"]
        self.assertEqual(list(access.CLAUDE_BASH), rules)
        self.assertEqual(sorted(access.CLAUDE_BASH), built["manifest"]["claudeSettings"]["permissions"])

    def test_a_recorded_path_rule_leaves_on_check_and_on_write(self):
        from quenching.common import access
        target = pathlib.Path(self.tmp)
        foreign = ["Read(~/elsewhere/repo-slot-*/**)", "Edit(~/elsewhere/repo.*/**)"]
        (target / ".claude").mkdir(parents=True, exist_ok=True)
        (target / ".claude" / "settings.json").write_text(json.dumps(
            {"permissions": {"allow": ["Bash(mine:*)", *access.CLAUDE_BASH, *foreign]}}),
            encoding="utf-8")
        previous = {"claudeSettings": {"permissions": [*access.CLAUDE_BASH, *foreign]}}
        for keep in (True, False):
            with self.subTest(keep=keep):
                merged = self.cli._settings_merge(target, self.built(), previous, keep=keep)
                self.assertTrue(merged["changed"])
                self.assertEqual(["Bash(mine:*)", *access.CLAUDE_BASH],
                                 json.loads(merged["text"])["permissions"]["allow"])

    def test_write_never_adds_this_machines_path_rules_to_a_file_holding_the_recorded_ones(self):
        # The shape this repository commits: the manifest records only the `cq` rules, and the
        # path rules in the file belong to another machine's home.
        from quenching.common import access
        target = pathlib.Path(self.tmp)
        recorded = list(access.CLAUDE_BASH)
        foreign = ["Read(~/elsewhere/repo-slot-*/**)", "Write(~/elsewhere/repo.*/**)"]
        (target / ".claude").mkdir(parents=True, exist_ok=True)
        (target / ".claude" / "settings.json").write_text(
            json.dumps({"permissions": {"allow": recorded + foreign,
                                        "ask": list(access.CLAUDE_ASK)}}), encoding="utf-8")
        derived = [rule for rule in access.claude_rules(self.tmp, os.path.expanduser("~"))
                   if rule not in recorded]
        self.assertTrue(derived)
        merged = self.cli._settings_merge(
            target, self.built(), {"claudeSettings": {"permissions": recorded,
                                                   "ask": list(access.CLAUDE_ASK)}})
        self.assertFalse(merged["changed"])
        text = merged["text"] or (target / ".claude" / "settings.json").read_text()
        self.assertFalse([rule for rule in derived if rule in text])

    def test_removal_takes_only_the_recorded_rules(self):
        target = pathlib.Path(self.tmp)
        (target / ".claude").mkdir(parents=True, exist_ok=True)
        (target / ".claude" / "settings.json").write_text(json.dumps(
            {"permissions": {"allow": ["Bash(mine:*)", "Bash(ours:*)"]}}), encoding="utf-8")
        previous = {"claudeSettings": {"permissions": ["Bash(ours:*)"]}}
        merged = self.cli._settings_merge(target, {"settings": None, "manifest": {}}, previous)
        self.assertEqual(["Bash(mine:*)"],
                         json.loads(merged["text"])["permissions"]["allow"])


if __name__ == "__main__":
    unittest.main()
