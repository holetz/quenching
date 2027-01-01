"""A deploy never turns a `deny` or an `ask` the user wrote in `opencode.json` into `allow`.

`decide` below is OpenCode's own rule (v2.4.5): `tools`, then `permission` in key order, then
`permissions`; `*` is any run, `?` one character, a final ` *` is optional; the last match wins.
The build agent allows `*` before any of them."""

import _paths  # noqa: F401
import json
import pathlib
import re
import sys
import tempfile
import unittest

PLUGIN_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN_ROOT / "assets" / "bin"))

from quenching.common import access  # noqa: E402
from quenching.deploy import cli, mcpfiles  # noqa: E402

ARGV = ["python3", ".agents/quenching/assets/bin/cq", "mcp"]
OURS = list(access.OPENCODE_BASH)
ASKS = list(access.ASK_PATTERNS)
CQ = ".agents/quenching/bin/cq"
# The old files called from their own folder, and the verb in quotes: how a plain line reaches the setup.
FROM_THE_FOLDER = ("sh bootstrap.sh", "./bootstrap.sh", "python3 bootstrap.py", 'python3 "bootstrap.py"',
                   "python3 -m bootstrap", "bootstrap.cmd", ".\\bootstrap")
QUOTED = (f'{CQ} "bootstrap"', f"{CQ} 'bootstrap'", f'python3 {CQ} --root . "bootstrap"', f"{CQ}\tbootstrap")
COMMANDS = [CQ, f"{CQ} specs list", f"{CQ} git push origin main", f"./{CQ} git push",
            f"python3 {CQ} git push", f"python {CQ} doctor", f"{CQ} rm -rf x",
            "git status", "git push origin main", "rm -rf x"]
RANK = {"allow": 0, "ask": 1, "deny": 2}
RENAMED = {"bash": "shell"}


def wildcard(value, pattern):
    body = re.escape(pattern).replace(r"\*", ".*").replace(r"\?", ".")
    if body.endswith(r"\ .*"):
        body = body[:-4] + "( .*)?"
    return re.fullmatch(body, value, re.S) is not None


def decide(document, command):
    rules = [("*", "*", "allow")]
    rules += [(RENAMED.get(k, k), "*", "allow" if v else "deny")
              for k, v in document.get("tools", {}).items()]
    permission = document.get("permission", {})
    if isinstance(permission, str):
        permission = {"*": permission}
    for key, value in permission.items():
        entries = value.items() if isinstance(value, dict) else [("*", value)]
        rules += [(RENAMED.get(key, key), resource, effect) for resource, effect in entries]
    rules += [(r["action"], r["resource"], r["effect"]) for r in document.get("permissions", [])]
    return [effect for action, resource, effect in rules
            if wildcard("shell", action) and wildcard(command, resource)][-1]


class Target:
    """A target's `opencode.json` and the manifest block the deploy keeps for it."""

    def __init__(self, case, text=None):
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.path = self.root / mcpfiles.OPENCODE
        self.env = {"XDG_CONFIG_HOME": str(self.root / "xdg"), "HOME": str(self.root)}
        self.recorded = None
        if text is not None:
            self.path.write_text(text, encoding="utf-8")

    def plan(self, check=False):
        previous = {"mcpFiles": [mcpfiles.OPENCODE], "opencodeConfig": self.recorded}
        return cli._mcp_merge(self.root, {mcpfiles.OPENCODE: ARGV}, previous, env=self.env,
                              keep_patterns=check)

    def deploy(self):
        out = self.plan()
        for file in out["files"]:
            self.path.write_text(file["text"], encoding="utf-8")
        self.recorded = out["opencode"]
        return out

    @property
    def text(self):
        return self.path.read_text(encoding="utf-8")

    @property
    def doc(self):
        return json.loads(self.text)


def keys(document):
    """Every permission rule of the file, in the order it is read."""
    permission = document.get("permission")
    if not isinstance(permission, dict):
        return []
    return [(key, inner) for key, value in permission.items()
            for inner in (value if isinstance(value, dict) else [None])]


def with_bash(document, pattern, effect, at):
    """The user writes `pattern: effect` at index `at` of `permission.bash` (None: the end)."""
    bash = document.setdefault("permission", {}).setdefault("bash", {})
    if pattern in bash:
        bash[pattern] = effect
        return document
    items = list(bash.items())
    items.insert(len(items) if at is None else at, (pattern, effect))
    bash.clear()
    bash.update(items)
    return document


PATTERNS = {"narrower": f"{CQ} git push*", "wider": "*cq*", "anything": "*", "push": "*git push*",
            "identical": f"{CQ} *", "other": "git status"}
PLACES = {"before": 0, "between": 2, "after": None}


class NothingTheUserRefusedIsAllowed(unittest.TestCase):
    def check(self, target):
        """Deploy once over what the user holds, then prove the invariants of a second one."""
        before = target.doc
        planned = target.plan(check=True)["files"]
        out = target.deploy()
        self.assertEqual(planned, out["files"], "--check differs from the write")
        after = target.doc
        for command in COMMANDS:
            was, is_now = decide(before, command), decide(after, command)
            self.assertFalse(RANK[was] > 0 and is_now == "allow", f"{command}: {was} -> {is_now}")
            self.assertFalse(was == "deny" and is_now == "ask", f"{command}: deny -> ask")
        held = [rule for rule in keys(before) if rule in keys(after)]
        self.assertEqual(held, [rule for rule in keys(after) if rule in held], "a rule moved")
        text, recorded = target.text, target.recorded
        self.assertEqual([], target.plan(check=True)["files"])
        self.assertEqual([], target.deploy()["files"], "a second deploy changed the file")
        self.assertEqual((text, recorded), (target.text, target.recorded))
        return out

    def test_a_rule_added_to_an_installed_file(self):
        for name, pattern in PATTERNS.items():
            for place, at in PLACES.items():
                for effect in RANK:
                    with self.subTest(pattern=name, place=place, effect=effect):
                        target = Target(self)
                        target.deploy()
                        target.path.write_text(json.dumps(with_bash(target.doc, pattern, effect, at),
                                                          indent=2) + "\n", encoding="utf-8")
                        written = target.text
                        self.check(target)
                        self.assertEqual(written, target.text, "a complete file was rewritten")

    def test_a_rule_written_before_the_first_deploy(self):
        for name, pattern in PATTERNS.items():
            for effect in RANK:
                with self.subTest(pattern=name, effect=effect):
                    target = Target(self, json.dumps({"permission": {"bash": {pattern: effect}}}))
                    self.check(target)
                    self.assertEqual(effect, target.doc["permission"]["bash"][pattern])

    def test_rules_outside_the_bash_object(self):
        cases = {
            "top star before bash": {"permission": {"*": "deny", "bash": {"git status": "allow"}}},
            "top star after bash": {"permission": {"bash": {"git status": "allow"}, "*": "ask"}},
            "top star, no bash": {"permission": {"*": "ask"}},
            "top star object": {"permission": {"*": {"*push*": "deny"}, "bash": {}}},
            "the shell alias": {"permission": {"shell": {"*push*": "deny"}}},
            "tools off": {"tools": {"bash": False}},
            "tools off with bash": {"tools": {"bash": False}, "permission": {"bash": {}}},
            "v2 list": {"permissions": [{"action": "shell", "resource": "*push*", "effect": "deny"}]},
            "another action": {"permission": {"edit": "deny", "webfetch": {"*": "ask"}}},
            "per agent": {"agent": {"build": {"permission": {"bash": "deny"}}},
                          "permission": {"bash": {"*push*": "deny"}}},
        }
        for name, document in cases.items():
            with self.subTest(name):
                target = Target(self, json.dumps(document))
                self.check(target)
                self.assertEqual(document.get("agent"), target.doc.get("agent"))
                self.assertIn("quenching", target.doc["mcp"])

    def test_a_permission_string_leaves_the_file_as_it_is(self):
        for effect in RANK:
            for document in ({"permission": effect}, {"permission": {"bash": effect}}):
                with self.subTest(document=document):
                    target = Target(self, json.dumps(document))
                    text = target.text
                    out = target.deploy()
                    self.assertEqual((text, []), (target.text, out["files"]))
                    self.assertIn("not a file this deploy can merge", out["warnings"][-1])

    def test_a_file_with_comments_and_a_jsonc_beside_it_are_not_touched(self):
        text = '{\n  // mine\n  "permission": {"bash": {"*": "deny"}}\n}\n'
        target = Target(self, text)
        self.assertEqual([], target.deploy()["files"])
        self.assertEqual(text, target.text)
        target = Target(self)
        beside = target.root / "opencode.jsonc"
        beside.write_text(text, encoding="utf-8")
        target.deploy()
        self.assertEqual(text, beside.read_text(encoding="utf-8"))


class TheAllowsTheDeployOwns(unittest.TestCase):
    def test_a_removed_allow_comes_back_before_the_users_rules(self):
        target = Target(self)
        target.deploy()
        document = with_bash(target.doc, f"{CQ} git push*", "deny", 0)
        del document["permission"]["bash"][f"{CQ} *"]
        target.path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        self.assertTrue(target.plan(check=True)["files"])
        target.deploy()
        self.assertEqual(f"{CQ} *", next(iter(target.doc["permission"]["bash"])))
        self.assertEqual("deny", decide(target.doc, f"{CQ} git push"))
        self.assertIn(f"{CQ} *", target.recorded["bash"])

    def test_an_allow_no_longer_shipped_leaves_and_the_users_stays(self):
        target = Target(self)
        target.deploy()
        document = with_bash(with_bash(target.doc, "old-cq *", "allow", 1), "mine *", "allow", None)
        target.path.write_text(json.dumps(document), encoding="utf-8")
        target.recorded = {**target.recorded, "bash": [*target.recorded["bash"], "old-cq *"]}
        self.assertTrue(target.plan(check=True)["files"])
        target.deploy()
        self.assertEqual([*OURS, *ASKS, "mine *"], list(target.doc["permission"]["bash"]))
        self.assertEqual(OURS, target.recorded["bash"])

    def test_an_ask_on_an_installed_allow_is_the_users(self):
        target = Target(self)
        target.deploy()
        document = with_bash(target.doc, f"{CQ} *", "ask", None)
        target.path.write_text(json.dumps(document), encoding="utf-8")
        target.deploy()
        self.assertEqual("ask", target.doc["permission"]["bash"][f"{CQ} *"])
        self.assertNotIn(f"{CQ} *", target.recorded["bash"])

    def test_the_send_asks_after_the_allows_and_the_dry_run_stays_free(self):
        target = Target(self)
        target.deploy()
        self.assertEqual([*OURS, *ASKS], list(target.doc["permission"]["bash"]))
        for command in (f"{CQ} specs finding-return --write --plan ab",
                        f"python3 {CQ} specs finding-return --plan ab --write"):
            self.assertEqual("ask", decide(target.doc, command))
        self.assertEqual("allow", decide(target.doc, f"{CQ} specs finding-return --json"))
        self.assertEqual(ASKS, target.recorded["ask"])
        before = target.text
        self.assertEqual([], target.plan(check=True)["files"])
        target.deploy()
        self.assertEqual(before, target.text)

    def test_an_installed_file_gains_the_ask_and_keeps_the_users_order(self):
        target = Target(self, json.dumps({"permission": {"edit": "ask", "bash": {
            **dict.fromkeys(OURS, "allow"), "mine *": "allow"}}}))
        target.recorded = {"subagentDepth": None, "denyTools": [], "externalDirectory": [],
                           "bash": OURS}
        target.deploy()
        self.assertEqual(["edit", "bash"], list(target.doc["permission"]))
        self.assertEqual([*OURS, *ASKS, "mine *"], list(target.doc["permission"]["bash"]))

    def test_only_an_allow_of_the_write_settles_the_send(self):
        own = f"{CQ} specs finding-return*"
        rest = [pattern for pattern in ASKS if pattern not in access.RETURN_PATTERNS]
        target = Target(self, json.dumps({"permission": {"bash": {own: "allow"}}}))
        target.deploy()
        self.assertEqual([*OURS, *rest, own], list(target.doc["permission"]["bash"]))
        self.assertEqual(rest, target.recorded["ask"])
        for rule, effect in ((own, "ask"), (own, "deny"), (f"{CQ} specs finding-return --json", "allow"),
                             (f"{CQ} specs finding-return --write?", "allow")):
            target = Target(self, json.dumps({"permission": {"bash": {rule: effect}}}))
            target.deploy()
            # Their rule comes after ours, so what it refused stays refused.
            self.assertEqual([*OURS, *ASKS, rule], list(target.doc["permission"]["bash"]), (rule, effect))
            if effect == "deny":
                self.assertEqual("deny", decide(target.doc, f"{CQ} specs finding-return --write"))

    def test_the_per_user_setup_asks_under_every_spelling_and_the_check_stays_free(self):
        target = Target(self)
        target.deploy()
        for call in ("cq", CQ, f"python3 {CQ}", f"/srv/repo/{CQ}", f'"C:/my repo/{CQ}.cmd"', "cq.cmd",
                     "cq --root /srv/repo", f"HOME=/x {CQ} --root=."):
            for tail in ("--write", "--cleanup-plugins --write", "--root . --write --with-plugin quenching-quota"):
                self.assertEqual("ask", decide(target.doc, f"{call} bootstrap {tail}"), call)
            self.assertNotEqual("ask", decide(target.doc, f"{call} bootstrap --check"), call)
        for old in ("python3 .quenching/bootstrap/bootstrap.py", "/srv/repo/.quenching/bootstrap/bootstrap.sh",
                    ".quenching\\bootstrap\\bootstrap.cmd", *FROM_THE_FOLDER, *QUOTED):
            self.assertEqual("ask", decide(target.doc, f"{old} --write"), old)
            self.assertNotEqual("ask", decide(target.doc, f"{old} --check"), old)
        for unrelated in ("sh bootstrap.sh", "./scripts/bootstrap.sh --yes", "npm run bootstrap", "prettier --write a.css"):
            self.assertNotEqual("ask", decide(target.doc, unrelated), unrelated)
        for free in (f"{CQ} deploy --target . --write", f"{CQ} git commit --subject 'feat(bootstrap): 1.1 x'"):
            self.assertEqual("allow", decide(target.doc, free), free)

    def test_a_rule_of_the_users_for_the_setup_settles_it_and_one_for_the_check_does_not(self):
        for own, effect, left in ((f"{CQ} bootstrap *", "allow", False), (f"{CQ} bootstrap *", "deny", True),
                                  (f"{CQ} bootstrap --check*", "allow", True), ("npm run bootstrap*", "allow", True),
                                  (".quenching/bootstrap/bootstrap.sh *", "allow", True)):
            target = Target(self, json.dumps({"permission": {"bash": {own: effect}}}))
            target.deploy()
            self.assertEqual(left, access.BOOTSTRAP_PATTERN in target.doc["permission"]["bash"], (own, effect))
            self.assertEqual("ask" if left else "allow", decide(target.doc, f'{CQ} "bootstrap" --write'), (own, effect))
        # A rule of theirs comes after ours, so the old script they allowed still runs unasked.
        self.assertEqual("allow", decide(target.doc, ".quenching/bootstrap/bootstrap.sh --write"))

    def test_an_earlier_deny_never_becomes_an_ask(self):
        target = Target(self, json.dumps({"permission": {"*": "deny", "bash": {}}}))
        target.deploy()
        self.assertEqual("deny", decide(target.doc, f"{CQ} specs finding-return --write"))

    def test_leaving_opencode_takes_the_recorded_ask_out(self):
        target = Target(self)
        target.deploy()
        left = mcpfiles.opencode_strip(target.text, target.recorded)
        self.assertNotIn("finding-return", left)

    def test_an_empty_file_records_every_ask_it_got(self):
        extras = {"bash": OURS, "ask": ASKS}
        self.assertEqual(ASKS, mcpfiles.written_extras(None, extras)["ask"])

    def test_a_record_without_ask_reads_and_removal_takes_only_what_was_written(self):
        older = {"subagentDepth": None, "denyTools": [], "externalDirectory": [], "bash": OURS}
        held = json.dumps({"permission": {"bash": {**dict.fromkeys(OURS, "allow"), ASKS[0]: "ask",
                                                   "mine *": "ask"}}})
        left = json.loads(mcpfiles.opencode_strip(held, older))["permission"]["bash"]
        self.assertEqual([ASKS[0], "mine *"], list(left))
        target = Target(self, json.dumps({"permission": {"bash": {
            **dict.fromkeys(OURS, "allow"), "mine *": "ask"}}}))
        target.recorded = older
        target.deploy()
        self.assertEqual(ASKS, target.recorded["ask"])
        left = json.loads(mcpfiles.opencode_strip(target.text, target.recorded))
        self.assertEqual({"mine *": "ask"}, left["permission"]["bash"])

    def test_a_recorded_older_pattern_gives_way_to_the_new_one(self):
        older = [pattern.replace("*specs *", "*specs ") for pattern in ASKS]
        self.assertNotEqual(older, ASKS)
        target = Target(self, json.dumps({"permission": {"bash": {
            **dict.fromkeys(OURS, "allow"), **dict.fromkeys(older, "ask"), "mine *": "allow"}}}))
        target.recorded = {"subagentDepth": None, "denyTools": [], "externalDirectory": [],
                           "bash": OURS, "ask": older}
        target.deploy()
        self.assertEqual([*OURS, *ASKS, "mine *"], list(target.doc["permission"]["bash"]))
        self.assertEqual(ASKS, target.recorded["ask"])

    def test_the_output_names_the_rule_and_the_allows_without_effect(self):
        target = Target(self, json.dumps({"permission": {"bash": {f"{CQ} git push*": "deny"}}}))
        warnings = [line for line in target.deploy()["warnings"] if "prevail" in line]
        self.assertEqual(1, len(warnings))
        self.assertIn(f"`bash` `{CQ} git push*`: deny", warnings[0])
        self.assertIn(f"`{CQ} *`", warnings[0])
        self.assertNotIn(f"`python3 {CQ} *`", warnings[0])
        clean = Target(self)
        self.assertEqual([], [line for line in clean.deploy()["warnings"] if "prevail" in line])

    def test_the_output_names_the_global_refusals_an_allow_prevails_over(self):
        def warned(permission):
            target = Target(self)
            path = target.root / "xdg" / "opencode" / "opencode.jsonc"
            path.parent.mkdir(parents=True)
            path.write_text("// mine\n" + json.dumps({"permission": permission}), encoding="utf-8")
            out = target.deploy()
            self.assertNotIn("git push*", target.text)
            return str(path), [line for line in out["warnings"] if "prevail" in line]

        path, (line,) = warned({"bash": {f"{CQ} git push*": "deny"}})
        self.assertIn(f"`bash` `{CQ} git push*`: deny", line)
        self.assertIn(path, line)
        self.assertIn(f"`{CQ} *`", line)
        self.assertIn("`*` `*`: ask", warned("ask")[1][0])
        self.assertEqual([], warned({"bash": {"git push*": "deny"}})[1])
        self.assertEqual([], warned({"bash": {"*": "ask", **dict.fromkeys(OURS, "allow")}})[1])


if __name__ == "__main__":
    unittest.main()
