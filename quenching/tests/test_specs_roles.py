"""The role policy over the write verbs (spec 756): the policy read, the action a verb takes, the
decision, the override, the guard every guarded write passes, the feed's `override`, and the
`roles` read.

A role guards against mistakes; it is not access control. Every test here fixes the agent
environment, because a session run by an agent is allowed out of role by default."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture
from quenching.portal.panels import all_panels
from quenching.specs import activity, contract, roles
from quenching.specs import mcp as specs_mcp
from quenching.specs.schema import load_schema
from quenching.specs import backends as backends_mod
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands import cli
from quenching.specs.config import load_config
from quenching.specs.roles import (ACTIONS, DEFAULT_POLICY, action_of, check_override, decide,
                                   guard_action, is_agent_run, read_role_policy)

PEOPLE = [{"id": "ana", "name": "Ana Souza", "roles": ["po"]},
          {"id": "bruno", "name": "Bruno Lima", "roles": ["dev"]},
          {"id": "caio", "name": "Caio Reis", "roles": []}]
HUMAN = {roles.AGENT_ENV: "0"}


def write_repo(tmp: str, specs: dict) -> str:
    os.makedirs(os.path.join(tmp, ".agents"), exist_ok=True)
    with open(os.path.join(tmp, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
        json.dump({"specs": specs}, fh)
    return tmp


def found(person_id: str | None = None, ambiguous: list | None = None) -> dict:
    person = next((p for p in PEOPLE if p["id"] == person_id), None)
    return {"actor": person, "via": "env" if person else None, "ambiguous": ambiguous or []}


def ns(**kw) -> argparse.Namespace:
    return argparse.Namespace(**kw)


class ThePolicy(unittest.TestCase):
    def test_nothing_declared_reads_the_defaults(self):
        self.assertEqual((DEFAULT_POLICY, []), read_role_policy({}))

    def test_a_declared_action_replaces_its_default_only(self):
        policy, issues = read_role_policy({"rolePolicy": {"mode": "warn",
                                                          "actions": {"plan": ["dev"]}}})
        self.assertEqual(([], "warn", ["dev"], ["po", "agilist"]),
                         (issues, policy["mode"], policy["actions"]["plan"],
                          policy["actions"]["approve"]))

    def test_a_malformed_policy_keeps_the_default_and_is_reported(self):
        policy, issues = read_role_policy({"rolePolicy": {
            "mode": "strict", "agents": "never", "extra": 1,
            "actions": {"deploy": ["po"], "approve": ["po", "boss"], "plan": "po"}}})
        self.assertEqual({"sp-role-policy-malformed"}, {i["code"] for i in issues})
        self.assertEqual(6, len(issues))
        self.assertEqual(("enforce", "allow", ["po"], ["po", "agilist"]),
                         (policy["mode"], policy["agents"], policy["actions"]["approve"],
                          policy["actions"]["plan"]))

    def test_not_an_object_is_one_issue(self):
        self.assertEqual(1, len(read_role_policy({"rolePolicy": ["po"]})[1]))

    def test_load_config_reads_it_from_the_repository_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_repo(tmp, {"rolePolicy": {"mode": "off"}}))
        self.assertEqual(("off", []), (cfg["rolePolicy"]["mode"], cfg["roleIssues"]))

    def test_load_config_without_a_file_carries_the_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(tmp)
        self.assertEqual((DEFAULT_POLICY, []), (cfg["rolePolicy"], cfg["roleIssues"]))


class TheAction(unittest.TestCase):
    def test_records(self):
        self.assertEqual("prioritize", action_of("record", ns(name="priority", set=["level=1"])))
        self.assertEqual("prioritize", action_of("record", ns(name="costOfDelay",
                                                               set=["risk=3"])))
        self.assertEqual("approve", action_of("record", ns(name="approved", set=["by=human"])))
        self.assertIsNone(action_of("record", ns(name="refined", set=["mode=compose"])))
        self.assertIsNone(action_of("record", ns(name="priority", set=None, supersede=None)))

    def test_setters_write_only_with_a_value_or_a_clear(self):
        for cmd, action in (("service", "prioritize"), ("due", "prioritize"),
                            ("milestone", "plan"), ("team", "scope"),
                            ("area", "scope"), ("owner", "scope"), ("assignees", "assign")):
            self.assertEqual(action, action_of(cmd, ns(value="x", clear=False)), cmd)
            self.assertEqual(action, action_of(cmd, ns(value=None, clear=True)), cmd)
            self.assertIsNone(action_of(cmd, ns(value=None, clear=False)), cmd)
        self.assertEqual("scope", action_of("area", ns(value=None, clear=False, infer=True)))

    def test_the_order_verb_always_asks_the_role_of_prioritizing(self):
        self.assertEqual("prioritize", action_of("milestone-order", ns(ids="b,a")))
        self.assertIn("milestone-order", roles.OVERRIDE_VERBS)

    def test_the_return_of_findings_is_a_capture_only_when_it_sends(self):
        self.assertEqual("capture", action_of("finding-return", ns(write=True)))
        self.assertIsNone(action_of("finding-return", ns(write=False)))
        self.assertIn("finding-return", roles.COVERS["capture"])

    def test_effort_is_an_assignment_to_write_or_clear_and_nothing_to_read(self):
        def effort(**given):
            return action_of("effort", ns(**{"agent": None, "decide": None, "review": None,
                                             "act": None, "clear": False, **given}))

        for given in ({"agent": "5"}, {"decide": "5"}, {"review": "0"}, {"act": "5"},
                      {"clear": True}):
            self.assertEqual("assign", effort(**given), given)
        self.assertIsNone(effort())

    def test_capture_and_the_unguarded(self):
        self.assertEqual("capture", action_of("new", ns(name="x")))
        for cmd in ("task", "section", "promote", "tags", "assignee", "list", "status", None):
            self.assertIsNone(action_of(cmd, ns(value="x", set=["a=b"], name="priority")), cmd)

    def test_only_the_move_of_a_link_is_planning(self):
        self.assertEqual("plan", action_of("link", ns(link_cmd="move")))
        for cmd in ("add", "remove"):
            self.assertIsNone(action_of("link", ns(link_cmd=cmd)), cmd)

    def test_every_write_flag_of_step_set_asks_the_role_of_capturing(self):
        """Walks the parser, so a flag added to `step-set` is guarded or named here as one that writes nothing."""
        writes_nothing = {"help", "json", "root", "why", "by", "as_role", "reason", "contract"}
        parser, sub = cli.build_parser()
        flags = [a for a in sub.choices["step-set"]._actions if a.option_strings and a.dest not in writes_nothing]
        self.assertIn("depends_on", {a.dest for a in flags})
        for flag in flags:
            option = flag.option_strings[-1]
            for given in ([option],) if flag.nargs == 0 else ([f"{option}=2099-01-01"], [f"{option}="]):
                with self.subTest(given=given):
                    self.assertEqual("capture", action_of("step-set", parser.parse_args(["step-set", "s", *given])))

    def test_step_set_without_a_write_flag_is_not_guarded(self):
        parser, _ = cli.build_parser()
        for given in ([], ["--why=x"], ["--by=human-in-context"], ["--json"]):
            with self.subTest(given=given):
                self.assertIsNone(action_of("step-set", parser.parse_args(["step-set", "s", *given])))

    def test_effort_outside_is_an_assignment_to_write_or_withdraw(self):
        parser, _ = cli.build_parser()
        for minutes in ("45", "0"):
            with self.subTest(minutes=minutes):
                args = parser.parse_args(["effort", "1", "--outside", minutes])
                self.assertEqual("assign", action_of("effort", args))

    def test_an_effort_qualifier_alone_is_not_guarded(self):
        parser, _ = cli.build_parser()
        for given in ([], ["--why=x"], ["--by=human-in-context"], ["--expect=v"], ["--only=agent"]):
            with self.subTest(given=given):
                self.assertIsNone(action_of("effort", parser.parse_args(["effort", "1", *given])))

    def test_every_write_flag_of_every_guarded_verb_asks_a_role(self):
        """Walks the parser, so a flag added to a guarded verb is guarded or named here as one that writes nothing."""
        common = {"help", "json", "root", "as_role", "reason", "contract"}
        writes_nothing = {
            "record": {"expect", "remote"}, "effort": {"why", "by", "expect", "only"},
            "team": {"expect"}, "owner": {"expect"}, "due": {"expect"},
            "milestone-set": {"expect_due", "expect_owner"}, "okr-set": {"expect"},
            "project-set": {"expect"}, "step-set": {"why", "by"}, "finding-return": {"plan", "by"},
        }
        _, sub = cli.build_parser()
        self.assertLessEqual(set(writes_nothing), set(roles.OVERRIDE_VERBS))
        for verb in roles.OVERRIDE_VERBS:
            actions = sub.choices[verb]._actions
            exempt = writes_nothing.get(verb, set())
            self.assertLessEqual(exempt, {a.dest for a in actions}, f"{verb}: a stale exemption")
            names = sorted(roles.RECORD_ACTIONS) if verb == "record" else [None]
            for flag in (a for a in actions if a.option_strings and a.dest not in common | exempt):
                value = True if flag.nargs == 0 else 0 if flag.type in (int, "int") else "x"
                for name in names:
                    with self.subTest(verb=verb, flag=flag.option_strings[-1], name=name):
                        given = {a.dest: a.default for a in actions}
                        given.update({"name": name} if name else {}, **{flag.dest: value})
                        self.assertIsNotNone(action_of(verb, ns(**given)))

    def test_a_person_s_number_asks_its_role_through_record_too(self):
        parser, _ = cli.build_parser()
        for given in (["outside=45"], ["outside=0"], ["outside="], [" outside =45"], ["minutes=1", "outside=45"]):
            with self.subTest(given=given):
                argv = ["record", "1", "humanTime", *(f"--set={pair}" for pair in given)]
                self.assertEqual("assign", action_of("record", parser.parse_args(argv)))

    def test_the_measured_part_of_the_record_stays_free(self):
        parser, _ = cli.build_parser()
        for given in ([], ["--set=minutes=12.0", "--set=scope=session"], ["--set=date=2026-12-28"],
                      ["--set=bySession=a:1"]):
            with self.subTest(given=given):
                self.assertIsNone(action_of("record", parser.parse_args(["record", "1", "humanTime", *given])))

    def test_every_record_the_command_writes_is_judged_guarded_or_free(self):
        """Walks the schema, so a new record says here whether `record` asks a role for it."""
        free = {"card", "refined", "branch", "pr", "reviewed", "merge", "buildCost", "agentTime", "run", "swept",
                "released", "testCost", "integrationDecision"}
        declared = load_schema()["frontmatter"]["records"]
        writable = {name for name, spec in declared.items()
                    if isinstance(spec, dict) and spec.get("fields") and not spec.get("verb")}
        self.assertEqual(writable, free | set(roles.RECORD_ACTIONS) | set(roles.RECORD_PERSON_FIELDS))
        for name, fields in roles.RECORD_PERSON_FIELDS.items():
            self.assertLessEqual(set(fields), set(declared[name]["fields"]))

    def test_every_guarded_verb_carries_the_override(self):
        self.assertEqual({"new", "note", "record", *roles.SETTER_ACTIONS}, set(roles.OVERRIDE_VERBS))
        self.assertEqual(set(ACTIONS), set(roles.COVERS))
        self.assertEqual(set(ACTIONS), set(DEFAULT_POLICY["actions"]))

    def test_every_portal_write_names_an_action_and_the_action_covers_it(self):
        self.assertLessEqual({"capture", "approve", "note"}, set(roles.PORTAL_ACTIONS))
        self.assertEqual(("prioritize", "capture"),
                         (roles.PORTAL_ACTIONS["milestone-new"], roles.PORTAL_ACTIONS["note"]))
        self.assertEqual(("prioritize", "prioritize", "assign"),
                         tuple(roles.PORTAL_ACTIONS[r] for r in ("objective", "result", "contribution")))
        for route, action in roles.PORTAL_ACTIONS.items():
            with self.subTest(route=route):
                self.assertIn(action, ACTIONS)
                self.assertIn(f"portal {route}", roles.COVERS[action])


    def test_every_write_of_every_panel_has_its_entry_in_the_portal_actions(self):
        writes = [(panel.id, name, action.action) for panel in all_panels()
                  for name, action in panel.writes().items() if action.action]
        self.assertGreater(len({panel for panel, _, _ in writes}), 3)
        for panel, name, action in writes:
            with self.subTest(panel=panel, write=name):
                self.assertEqual(action, roles.PORTAL_ACTIONS.get(name))


class TheAgentRun(unittest.TestCase):
    def test_declared_wins_over_implied(self):
        self.assertTrue(is_agent_run({roles.AGENT_ENV: "1"}))
        self.assertFalse(is_agent_run({roles.AGENT_ENV: "0", "CLAUDECODE": "1"}))
        self.assertTrue(is_agent_run({"CLAUDECODE": "1"}))
        self.assertTrue(is_agent_run({"AI_AGENT": "x"}))
        self.assertFalse(is_agent_run({}))


class TheDecision(unittest.TestCase):
    def decide(self, who, action="prioritize", agent=False, policy=None, people=PEOPLE, **kw):
        return decide(action, policy or DEFAULT_POLICY, people, who, agent=agent, **kw)

    def test_in_role_allows_silently(self):
        verdict = self.decide(found("ana"))
        self.assertEqual(("allow", None), (verdict["decision"], verdict["why"]))

    def test_out_of_role_refuses(self):
        verdict = self.decide(found("bruno"))
        self.assertEqual(("refuse", ["dev"], ["po", "agilist"]),
                         (verdict["decision"], verdict["actorRoles"], verdict["allowed"]))

    def test_no_directory_allows_silently(self):
        verdict = self.decide(found(), people=[])
        self.assertEqual(("allow", None), (verdict["decision"], verdict["why"]))

    def test_degrades_to_allow_with_a_warning(self):
        self.assertEqual("unknown-actor", self.decide(found())["why"])
        self.assertEqual("ambiguous-actor", self.decide(found(ambiguous=["ana", "bruno"]))["why"])
        self.assertEqual("no-roles", self.decide(found("caio"))["why"])

    def test_an_agent_run_is_allowed_unless_enforced(self):
        self.assertEqual(("allow", "agent"),
                         tuple(self.decide(found("bruno"), agent=True)[k]
                               for k in ("decision", "why")))
        enforce = {**DEFAULT_POLICY, "agents": "enforce"}
        self.assertEqual("refuse", self.decide(found("bruno"), agent=True,
                                               policy=enforce)["decision"])

    def test_warn_mode_never_refuses(self):
        verdict = self.decide(found("bruno"), policy={**DEFAULT_POLICY, "mode": "warn"})
        self.assertEqual(("allow", "warn"), (verdict["decision"], verdict["why"]))

    def test_override_allows_and_carries_role_and_reason(self):
        verdict = self.decide(found("bruno"), override={"role": "po", "reason": "PO de férias"})
        self.assertEqual(("allow", "override", "po", "PO de férias"),
                         (verdict["decision"], verdict["why"], verdict["role"],
                          verdict["reason"]))

    def test_assign_admits_a_dev(self):
        self.assertIsNone(self.decide(found("bruno"), action="assign")["why"])


class TheOverride(unittest.TestCase):
    def check(self, role, reason, action="approve"):
        bad = check_override(role, reason, action, DEFAULT_POLICY)
        return bad and bad["code"]

    def test_a_whole_override(self):
        self.assertIsNone(self.check("po", "PO de férias"))

    def test_refusals(self):
        self.assertEqual("sp-role-bad-override", self.check("po", None))
        self.assertEqual("sp-role-bad-override", self.check(None, "x"))
        self.assertEqual("sp-role-bad-override", self.check("boss", "x"))
        self.assertEqual("sp-role-bad-override", self.check("dev", "x"))
        self.assertEqual("sp-role-bad-override", self.check("po", "a\nb"))
        self.assertEqual("sp-role-bad-override", self.check("po", "x" * 201))
        self.assertEqual("sp-role-bad-override", self.check("po", "ask ana@example.com"))


class TheGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, HUMAN)
        env.start()
        self.addCleanup(env.stop)

    def guard(self, specs: dict, actor: str | None, action="approve", **kw):
        root = write_repo(self.tmp.name, specs)
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": actor or ""}):
            return guard_action(action, root, **kw)

    def test_no_people_is_unchanged(self):
        self.assertEqual((None, None), self.guard({}, "bruno"))

    def test_in_role_is_silent(self):
        self.assertEqual((None, None), self.guard({"people": PEOPLE}, "ana"))

    def test_out_of_role_refuses(self):
        warning, refusal = self.guard({"people": PEOPLE}, "bruno")
        self.assertIsNone(warning)
        self.assertEqual(("sp-role-forbidden", 2, "bruno", roles.OVERRIDE_HINT),
                         (refusal["code"], refusal["exit"], refusal["actor"],
                          refusal["override"]))

    def test_override_turns_the_refusal_into_a_warning(self):
        warning, refusal = self.guard({"people": PEOPLE}, "bruno", role="po", reason="urgente")
        self.assertEqual((None, "override", "po"), (refusal, warning["why"], warning["role"]))

    def test_a_bad_override_refuses_even_in_role(self):
        self.assertEqual("sp-role-bad-override",
                         self.guard({"people": PEOPLE}, "ana", role="po")[1]["code"])

    def test_an_override_without_a_directory_is_still_logged(self):
        warning, _ = self.guard({}, None, role="po", reason="sem diretório")
        self.assertEqual(("override", None), (warning["why"], warning["actor"]))

    def test_mode_off_checks_nothing(self):
        self.assertEqual((None, None), self.guard({"people": PEOPLE,
                                                   "rolePolicy": {"mode": "off"}}, "bruno"))

    def test_an_unknown_actor_writes_with_a_warning(self):
        warning, refusal = self.guard({"people": PEOPLE}, "zed")
        self.assertEqual((None, "unknown-actor"), (refusal, warning["why"]))


DOC = "---\ntitle: Roles\ndate: 2026-11-29\n---\n\n# Roles\n\n## Problem\n\nA problem.\n"


class TheEvent(unittest.TestCase):
    def test_make_event_carries_the_override_only_when_given(self):
        base = {"event_id": "x", "at": "2026-11-29T00:00:00Z", "kind": "record", "spec": 1,
                "actor": {"actor": None}, "fields": ["priority"], "scope": {}}
        self.assertNotIn("override", activity.make_event(**base))
        event = activity.make_event(**base, override={"role": "po", "reason": "urgente"})
        self.assertEqual({"role": "po", "reason": "urgente"}, event["override"])
        self.assertEqual([], contract.validate(contract.envelope(
            {"ok": True, "since": None, "until": None, "count": 1, "skipped": 0,
             "events": [event]}, "activity")))


class TheFeed(GitStoreFixture):
    """A write made under an override records the role and the reason in every event."""

    def tearDown(self):
        activity.set_override(None)

    def test_the_override_reaches_the_store_events(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", DOC, push=False)
        activity.set_override({"role": "po", "reason": "PO de férias"})
        info, _ = backend.read_spec(1)
        backend.write_spec(info, info["text"].replace(
            "date: 2026-11-29\n", "date: 2026-11-29\npriority: {level: \"1\"}\n"))
        activity.set_override(None)
        info, _ = backend.read_spec(1)
        backend.write_spec(info, info["text"] + "\n## Proposal\n\nP.\n")
        events = backend.list_events()[0]
        self.assertEqual([("create", None), ("record", {"role": "po", "reason": "PO de férias"}),
                          ("section", None)],
                         [(e["kind"], e.get("override")) for e in events])


class TheChokePoint(GitStoreFixture):
    """Every guarded write passes `cli.main`'s one check: the CLI, the MCP that runs it, and
    the project portal's writes."""

    def setUp(self):
        super().setUp()
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".agents"))
        self.configure({"people": PEOPLE})
        backend = GitBackend(self.path)
        backend.create_spec("plans", DOC)
        backend.push()
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        env = mock.patch.dict(os.environ, {**HUMAN, "QUENCHING_ACTOR": "bruno"})
        env.start()
        self.addCleanup(env.stop)

    def configure(self, specs: dict) -> None:
        with open(os.path.join(self.path, ".agents", "quenching.json"), "w") as handle:
            json.dump({"backend": "git", "specs": specs}, handle)
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()

    def run_cli(self, *argv: str) -> tuple[int, dict, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--root", self.path, *argv])
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        text = out.getvalue()
        return code, (json.loads(text) if text.startswith("{") else {}), err.getvalue() + text

    def priority(self) -> dict | None:
        return GitBackend(self.path).read_spec(1)[0]["frontmatter"].get("priority")

    def test_depends_on_alone_is_refused_out_of_role_and_admitted_in_role(self):
        self.configure({"people": PEOPLE, "rolePolicy": {"actions": {"capture": ["po"]},
                                                         "agents": "enforce"}})
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            code, obj, _ = self.run_cli("step-set", "s", "--name", "n", "--add", "1", "--json")
        self.assertEqual(0, code, obj)
        for value in ("Outra area", ""):
            code, obj, _ = self.run_cli("step-set", "s", f"--depends-on={value}", "--json")
            self.assertEqual((2, "sp-role-forbidden", "capture"), (code, obj.get("code"), obj.get("action")), obj)
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            code, obj, _ = self.run_cli("step-set", "s", "--depends-on=Outra area", "--json")
        self.assertEqual((0, "Outra area"), (code, obj["step"]["dependsOn"]), obj)

    def test_the_outside_minutes_are_refused_out_of_role_and_write_nothing(self):
        self.configure({"people": PEOPLE, "rolePolicy": {"actions": {"assign": ["po"]},
                                                         "agents": "enforce"}})
        code, obj, _ = self.run_cli("effort", "1", "--outside", "45", "--json")
        self.assertEqual((2, "sp-role-forbidden", "assign"), (code, obj.get("code"), obj.get("action")), obj)
        self.assertIsNone(GitBackend(self.path).read_spec(1)[0]["frontmatter"].get("humanTime"))

    def test_the_outside_minutes_through_record_are_refused_out_of_role_and_write_nothing(self):
        self.configure({"people": PEOPLE, "rolePolicy": {"actions": {"assign": ["po"]},
                                                         "agents": "enforce"}})
        code, obj, _ = self.run_cli("record", "1", "humanTime", "--set", "outside=45", "--json")
        self.assertEqual((2, "sp-role-forbidden", "assign"), (code, obj.get("code"), obj.get("action")), obj)
        self.assertIsNone(GitBackend(self.path).read_spec(1)[0]["frontmatter"].get("humanTime"))
        code, obj, _ = self.run_cli("record", "1", "humanTime", "--set", "minutes=12.0", "--json")
        self.assertEqual(0, code, obj)
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            code, obj, _ = self.run_cli("record", "1", "humanTime", "--set", "outside=45", "--json")
        self.assertEqual((0, "45"), (code, obj["value"]["outside"]), obj)

    def test_the_mcp_record_verb_does_not_take_human_time(self):
        with self.assertRaises(specs_mcp.ToolArgs):
            specs_mcp._w_record({"spec": 1, "name": "humanTime", "fields": {"outside": 45}})

    def test_a_note_is_a_capture(self):
        self.configure({"people": PEOPLE, "rolePolicy": {"actions": {"capture": ["po"]},
                                                         "agents": "enforce"}})
        code, obj, _ = self.run_cli("note", "1", "--subject", "risk", "--json", "--", "x")
        self.assertEqual((2, "sp-role-forbidden", "capture"), (code, obj["code"], obj["action"]))

    def test_out_of_role_refuses_and_writes_nothing(self):
        code, obj, _ = self.run_cli("record", "1", "priority", "--set", "level=1", "--json")
        self.assertEqual((2, "sp-role-forbidden", "prioritize"),
                         (code, obj["code"], obj["action"]))
        self.assertIsNone(self.priority())

    def test_a_read_is_never_guarded(self):
        code, obj, _ = self.run_cli("record", "1", "priority", "--json")
        self.assertEqual((1, None), (code, obj["value"]), obj)    # absent, not refused
        code, obj, _ = self.run_cli("milestone", "1", "--json")
        self.assertEqual(0, code, obj)

    def test_milestone_set_asks_the_role_of_prioritizing_and_writes_to_the_store(self):
        code, obj, _ = self.run_cli("milestone-set", "v1", "--due", "2027-01-01", "--json")
        self.assertEqual((2, "sp-role-forbidden", "prioritize"),
                         (code, obj["code"], obj["action"]))
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            code, obj, _ = self.run_cli("milestone-set", "v1", "--due", "2027-01-01", "--json")
        self.assertEqual((0, True, "2027-01-01"),
                         (code, obj["created"], obj["milestone"]["due"]), obj)
        code, obj, _ = self.run_cli("milestones", "--json")
        self.assertEqual(["v1"], [m["id"] for m in obj["milestones"]])

    def test_milestone_order_is_refused_out_of_role_and_writes_nothing(self):
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            self.run_cli("milestone-set", "v1", "--due", "2027-01-01", "--json")
        code, obj, _ = self.run_cli("milestone-order", "v1", "--json")
        self.assertEqual((2, "sp-role-forbidden", "prioritize"),
                         (code, obj["code"], obj["action"]))
        self.assertNotIn("order", self.run_cli("milestones", "--json")[1]["milestones"][0])
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            code, obj, _ = self.run_cli("milestone-order", "v1", "--json")
        self.assertEqual((0, [1]), (code, [r["order"] for r in obj["order"]]), obj)

    def test_in_role_writes_without_a_roles_block(self):
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            code, obj, _ = self.run_cli("record", "1", "priority", "--set", "level=1", "--json")
        self.assertEqual(0, code, obj)
        self.assertNotIn("roles", obj)

    def test_the_override_writes_and_the_feed_keeps_role_and_reason(self):
        code, obj, _ = self.run_cli("record", "1", "priority", "--set", "level=1",
                                    "--as-role", "po", "--reason", "PO de férias", "--json")
        self.assertEqual(0, code, obj)
        self.assertEqual(("override", "po", "bruno"),
                         (obj["roles"]["why"], obj["roles"]["role"], obj["roles"]["actor"]))
        self.assertEqual("1", str(self.priority()["level"]))
        events = GitBackend(self.path).list_events()[0]
        self.assertEqual(("record", "bruno", {"role": "po", "reason": "PO de férias"}),
                         (events[-1]["kind"], events[-1]["actor"], events[-1]["override"]))
        self.assertIsNone(activity.current_override())

    def test_a_half_override_refuses(self):
        code, obj, _ = self.run_cli("service", "1", "expedite", "--as-role", "po", "--json")
        self.assertEqual((2, "sp-role-bad-override"), (code, obj["code"]))

    def test_an_agent_run_writes_with_a_warning(self):
        with mock.patch.dict(os.environ, {roles.AGENT_ENV: "1"}):
            code, obj, _ = self.run_cli("milestone", "1", "--clear", "--json")
            self.assertEqual((0, "agent"), (code, obj["roles"]["why"]))
            self.configure({"people": PEOPLE, "rolePolicy": {"agents": "enforce"}})
            code, obj, _ = self.run_cli("milestone", "1", "--clear", "--json")
            self.assertEqual((2, "sp-role-forbidden"), (code, obj["code"]))

    def test_no_people_is_unchanged(self):
        self.configure({})
        code, obj, _ = self.run_cli("record", "1", "priority", "--set", "level=1", "--json")
        self.assertEqual(0, code, obj)
        self.assertNotIn("roles", obj)

    def test_the_text_output_prints_the_warning_line(self):
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "zed"}):
            code, _, text = self.run_cli("due", "1", "2026-12-24")
        self.assertEqual(0, code, text)
        self.assertIn("roles: prioritize allowed (unknown-actor)", text)

    def test_capture_admits_every_role_and_assign_a_dev(self):
        code, obj, _ = self.run_cli("assignees", "1", "bruno", "--json")
        self.assertEqual(0, code, obj)

    def test_effort_asks_the_role_of_assigning_and_reading_asks_none(self):
        self.configure({"people": [*PEOPLE, {"id": "dora", "name": "Dora Luz",
                                             "roles": ["reviewer"]}]})
        fix = ("effort", "1", "--agent", "30", "--why", "w", "--json")
        clear = ("effort", "1", "--clear", "--why", "redo", "--json")
        code, obj, _ = self.run_cli(*fix)                               # bruno, a dev
        self.assertEqual(0, code, obj)
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "dora"}):
            for argv in (fix, clear):
                code, obj, _ = self.run_cli(*argv)
                self.assertEqual((2, "sp-role-forbidden", "assign"),
                                 (code, obj["code"], obj["action"]), obj)
            code, obj, _ = self.run_cli("effort", "1", "--json")
            self.assertEqual((0, 30), (code, obj["effort"]["agent"]["minutes"]), obj)
            self.assertNotIn("roles", obj)
        code, obj, _ = self.run_cli(*clear)
        self.assertEqual((0, None), (code, obj["effort"]["agent"]["minutes"]), obj)

    def test_effort_writes_nothing_under_a_policy_that_could_not_be_read(self):
        from quenching.specs import config as config_mod
        unread = {"code": "sp-git-config-unread", "exit": 2, "message": "the policy was not read"}
        real = config_mod.load_config
        with mock.patch.object(config_mod, "load_config",
                               lambda root, **kw: {**real(root, **kw), "configUnread": unread}):
            code, obj, _ = self.run_cli("effort", "1", "--agent", "30", "--why", "w", "--json")
        self.assertEqual((2, unread["code"]), (code, obj["code"]), obj)
        code, obj, _ = self.run_cli("effort", "1", "--json")
        self.assertIsNone(obj["effort"]["agent"]["minutes"], obj)

    def test_the_mcp_carries_the_override(self):
        from quenching.specs import mcp as specs_mcp
        payload, failed = specs_mcp.call_tool("specs_record", {
            "spec": 1, "name": "priority", "fields": {"level": "2"}}, self.path)
        self.assertEqual((True, "sp-role-forbidden"), (failed, payload["code"]))
        payload, failed = specs_mcp.call_tool("specs_record", {
            "spec": 1, "name": "priority", "fields": {"level": "2"}, "as_role": "po",
            "reason": "PO de férias"}, self.path)
        self.assertFalse(failed, payload)
        self.assertEqual("override", payload["roles"]["why"])
        schema = specs_mcp.WRITES["specs_create"][1]["properties"]
        self.assertEqual(list(roles.ROLES), schema["as_role"]["enum"])
        from quenching.mcp import catalog
        props = catalog.describe("specs_milestone", catalog.CATALOG["specs_milestone"])
        self.assertTrue({"as_role", "reason"} <= set(props["inputSchema"]["properties"]))

    def test_the_portal_refuses_a_reorder_out_of_role(self):
        from quenching.portal import server as srv
        from quenching.portal.panels import portfolio
        from quenching.specs import store_loan
        portal = srv.Portal(self.path, "t0ken", lender=store_loan, port=4321,
                            panels=[portfolio.Portfolio(loan=store_loan)])
        headers = {"Host": "127.0.0.1:4321", "X-Quenching-Token": "t0ken",
                   "Origin": "http://127.0.0.1:4321", "Content-Type": "application/json"}
        move = json.dumps({"name": "Marco", "due": "2099-01-01"}).encode()
        for agent in ("0", "1"):   # whoever runs the server, the portal's role check is a person's
            with mock.patch.dict(os.environ, {roles.AGENT_ENV: agent}):
                status, _, body = portal.handle("POST", "/api/panels/portfolio/milestone-new", headers, move)
            self.assertEqual((403, "sp-role-forbidden"), (status, json.loads(body)["code"]), agent)
        self.assertIsNone(self.priority())

class TheReadVerb(unittest.TestCase):
    """`cq specs roles`: the policy and what the current actor may do, in the contract."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {**HUMAN, "QUENCHING_ACTOR": "bruno"})
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, specs: dict, *argv: str) -> tuple[int, str]:
        root = write_repo(self.tmp.name, specs)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(["--root", root, *argv])
        return code, out.getvalue()

    def test_the_contract_and_what_a_dev_may_do(self):
        code, raw = self.run_cli({"people": PEOPLE}, "roles", "--json",
                                 "--contract", "management/v1")
        obj = json.loads(raw)
        self.assertEqual((0, "rolePolicy", []), (code, obj["kind"], contract.validate(obj)))
        self.assertEqual(("bruno", ["dev"], False, True),
                         (obj["actor"]["id"], obj["actor"]["roles"], obj["actor"]["agent"],
                          obj["directory"]))
        allowed = {r["action"]: r["allowed"] for r in obj["actions"]}
        self.assertEqual({"capture": True, "prioritize": False, "approve": False,
                          "plan": False, "scope": False, "assign": True, "triage": True}, allowed)

    def test_one_action_and_the_text(self):
        code, raw = self.run_cli({"people": PEOPLE}, "roles", "approve", "--json")
        self.assertEqual((0, ["approve"]), (code, [r["action"] for r in
                                                   json.loads(raw)["actions"]]))
        code, text = self.run_cli({}, "roles")
        self.assertIn("no people declared", text)
        self.assertIn("approve", text)
        code, raw = self.run_cli({}, "roles", "deploy", "--json")
        self.assertEqual((2, "sp-unknown-action"), (code, json.loads(raw)["code"]))

    def test_the_doctor_reports_a_malformed_policy_and_config_shows_it(self):
        code, raw = self.run_cli({"rolePolicy": {"mode": "strict"}}, "doctor", "--json")
        self.assertIn("sp-role-policy-malformed", raw)
        code, text = self.run_cli({}, "config")
        self.assertIn("rolePolicy: mode enforce · agents allow", text)

    def test_the_doctor_says_a_declared_host_write_has_no_effect(self):
        _code, raw = self.run_cli({"hostWrites": ["rank"]}, "doctor", "--json")
        self.assertIn("sp-host-writes-no-effect", raw)
        _code, raw = self.run_cli({}, "doctor", "--json")
        self.assertNotIn("sp-host-writes-no-effect", raw)

    def test_the_mcp_row_is_a_read(self):
        from quenching.mcp import catalog
        row = catalog.CATALOG["specs_roles"]
        self.assertEqual(("specs", ("roles",), "read"), (row.pillar, row.path, row.cls))
        root = write_repo(self.tmp.name, {"people": PEOPLE})
        payload, failed = catalog.call("specs_roles", {"contract": contract.DEFAULT}, root)
        self.assertFalse(failed, payload)
        self.assertEqual("rolePolicy", payload["kind"])


if __name__ == "__main__":
    unittest.main()
