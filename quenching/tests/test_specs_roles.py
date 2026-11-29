"""The role policy over the write verbs (spec 756): the policy read, the action a verb takes, the
decision, the override, the guard every guarded write passes, the feed's `override`, and the
`roles` read.

A role guards against mistakes; it is not access control. Every test here fixes the agent
environment, because a session run by an agent is allowed out of role by default."""
from __future__ import annotations

import argparse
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
from quenching.specs import activity, contract, roles
from quenching.specs.backends.git import GitBackend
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
                            ("iteration", "plan"), ("milestone", "plan"), ("team", "scope"),
                            ("area", "scope"), ("owner", "scope"), ("assignees", "assign")):
            self.assertEqual(action, action_of(cmd, ns(value="x", clear=False)), cmd)
            self.assertEqual(action, action_of(cmd, ns(value=None, clear=True)), cmd)
            self.assertIsNone(action_of(cmd, ns(value=None, clear=False)), cmd)
        self.assertEqual("scope", action_of("area", ns(value=None, clear=False, infer=True)))

    def test_capture_and_the_unguarded(self):
        self.assertEqual("capture", action_of("new", ns(name="x")))
        for cmd in ("task", "section", "promote", "tags", "assignee", "list", "status", None):
            self.assertIsNone(action_of(cmd, ns(value="x", set=["a=b"], name="priority")), cmd)

    def test_every_guarded_verb_carries_the_override(self):
        self.assertEqual({"new", "record", *roles.SETTER_ACTIONS}, set(roles.OVERRIDE_VERBS))
        self.assertEqual(set(ACTIONS), set(roles.COVERS))
        self.assertEqual(set(ACTIONS), set(DEFAULT_POLICY["actions"]))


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


if __name__ == "__main__":
    unittest.main()
