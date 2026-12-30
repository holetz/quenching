"""One answer to "is this call an agent's?" (`roles.is_agent_run`): every specs write verb, called
over MCP with no agent variable, records an agent and is judged as one by the role policy — and the
policy's leniency for it grows only where `agents: allow` is declared. Every person, objective and
spec here is invented."""

import contextlib
import io
import json
import os
import pathlib
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
import test_specs_git_backend as store
from quenching.mcp import cli as mcp_cli
from quenching.specs import backends as backends_mod
from quenching.specs import roles
from quenching.specs.backends import git as git_mod
from quenching.specs.backends.git import GitBackend
from quenching.specs.commands.cli import main

PEOPLE = [{"id": "eva", "name": "Eva Exemplo", "roles": ["dev"]}]
NOBODY = {action: [] for action in roles.ACTIONS}
DOC = ("---\ntitle: t\ndate: 2026-01-01\n---\n\n## Problem\n\np\n\n## Tasks\n\n### 1. s\n\n"
       "- [ ] 1.1 t\n      files: a\n")
KR = {"id": "k", "name": "n", "kind": "participation", "when": "w"}
# The calls, in an order each one can succeed in: `{1}`, `{2}` are specs, `{e}` an epic.
CALLS = (
    ("create", {"name": "uma-captura", "sections": [{"heading": "Problem", "body": "p"}]}),
    ("milestone_set", {"milestone": "v1", "due": "2027-01-01", "why": "w"}),
    ("milestone_set", {"milestone": "v2", "due": "2027-02-01"}),
    ("milestone_order", {"ids": "v2,v1", "why": "w"}),
    ("okr_set", {"okr": "o1", "name": "n", "kr": json.dumps(KR)}),
    ("okr_link", {"spec": "{1}", "okr": "o1", "kr": "k", "why": "w"}),
    ("project_set", {"project": "p1", "name": "n", "add": ["{1}"]}),
    ("step_set", {"step": "s1", "name": "n", "add_projects": ["p1"]}),
    ("finding_new", {"title": "a defect", "severity": "low", "effect": "it breaks",
                     "recommendation": "repair it", "stage": "session",
                     "repro_command": "run it", "repro_output": "it broke"}),
    ("finding_set", {"finding": "{finding}", "severity": "medium", "why": "w"}),
    ("findings_mark", {"held": 0}),
    ("findings_move", {"spec": "{1}"}),
    ("findings_settle", {}),
    ("repair_set", {"spec": "{1}", "open": ["{finding}"]}),
    ("place", {"batch": json.dumps([{"spec": 2, "milestones": ["v1"], "project": "p1"}])}),
    ("note", {"target": "{1}", "subject": "question", "text": "x"}),
    ("note", {"target": "{1}", "subject": "question", "text": "y", "reply": "{note}",
              "by": "human-in-context"}),
    ("note_read", {"ids": ["{note}"]}),
    ("request", {"title": "a request", "today": "a", "need": "b"}),
    ("triage", {"spec": "{request}", "decision": "ask", "question": "which?"}),
    ("team", {"spec": "{1}", "value": "t1"}),
    ("area", {"spec": "{1}", "value": "a1"}),
    ("owner", {"spec": "{1}", "value": "eva"}),
    ("assignees", {"spec": "{1}", "value": "eva"}),
    ("milestone", {"spec": "{1}", "value": "v1"}),
    ("level", {"spec": "{e}", "value": "epic"}),
    ("service", {"spec": "{1}", "value": "expedite"}),
    ("due", {"spec": "{1}", "value": "2027-01-01"}),
    ("effort", {"spec": "{1}", "agent": "30", "decide": 5, "review": 5, "act": 5, "why": "w"}),
    ("type", {"spec": "{1}", "value": "defect"}),
    ("tags", {"spec": "{1}", "value": "x"}),
    ("verification", {"spec": "{1}", "policy": "per-task"}),
    ("title", {"spec": "{1}", "title": "outro"}),
    ("depends", {"spec": "{1}", "add": "{2}"}),
    ("record", {"spec": "{1}", "name": "priority", "fields": {"level": "1"}}),
    ("section_write", {"spec": "{1}", "heading": "Proposal", "body": "p"}),
    ("task", {"spec": "{1}", "action": "block", "task": "1.1", "reason": "w"}),
    ("discover", {"spec": "{1}", "text": "achado"}),
    ("epic_add", {"epic": "{e}", "spec": "{1}"}),
    ("link_add", {"epic": "{e}", "spec": "{2}"}),
    ("link_remove", {"epic": "{e}", "spec": "{2}"}),
    ("link_move", {"specs": ["{1}"], "from": "{e}"}),
    ("artifact_write", {"spec": "{1}", "name": "a.json", "from_path": "{file}"}),
    ("artifact_rm", {"spec": "{1}", "name": "a.json"}),
    ("handoff_write", {"from_path": "{file}", "spec": "{2}"}),
    ("agent_time", {"all": True}),
    ("reconcile", {}),
    ("promote", {"spec": "{2}", "dry_run": True}),
    ("claim_acquire", {"claim_id": "1", "session": "s"}),
    ("claim_renew", {"claim_id": "1", "session": "s"}),
    ("claim_release", {"claim_id": "1", "session": "s"}),
    ("test_cost", {}),
    ("push", {}),
)
EXTERNAL = ("claim_acquire", "claim_renew", "claim_release", "test_cost", "push")


def _flags(value) -> list:
    """Every agent flag a stored document holds, `via` of an effort record included."""
    out = []
    if isinstance(value, dict):
        if isinstance(value.get("agent"), bool):
            out.append(value["agent"])
        if value.get("via") in ("human", "agent"):
            out.append(value["via"] == "agent")
        value = list(value.values())
    if isinstance(value, list):
        out += [flag for item in value for flag in _flags(item)]
    return out


class Fixture(store.GitStoreFixture):
    def setUp(self):
        super().setUp()
        # `agent_time` reads every session of the machine: the walk gets none, as on a CI runner.
        env = mock.patch.dict(os.environ, {
            "QUENCHING_ACTOR": "eva",
            "QUENCHING_OPENCODE_DB": os.path.join(self.tmp, "no-opencode.db"),
            "QUENCHING_TRANSCRIPTS_ROOT": os.path.join(self.tmp, "no-transcripts")})
        env.start()
        self.addCleanup(env.stop)
        for name in (roles.AGENT_ENV, *roles.AGENT_ENVS):
            os.environ.pop(name, None)

    def repo(self, policy: dict) -> str:
        self.path = self.clone("a")
        os.makedirs(os.path.join(self.path, ".agents"))
        with open(os.path.join(self.path, ".agents", "quenching.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"backend": "git", "specs": {"workItemTypes": {"defect": {"description": "d"}}}}, fh)
        specs = [GitBackend(self.path).create_spec("plans", DOC) for _ in range(3)]
        GitBackend(self.path).write_config({
            "people": PEOPLE, "rolePolicy": {"actions": NOBODY, **policy},
            "teams": [{"id": "t1", "name": "T", "members": ["eva"], "areas": ["a1"]}],
            "areas": [{"id": "a1", "name": "A", "globs": ["a/**"]}]})
        source = os.path.join(self.path, "doc.md")
        with open(source, "w", encoding="utf-8") as fh:
            fh.write("# h\n\ntexto\n")
        self.ids = dict(zip(("1", "2", "e"), (p.rsplit("/", 1)[1].split(".")[0]
                                              for p in specs)))
        self.ids["file"] = source
        return self.path

    def call(self, verb: str, args: dict):
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        group = "specs_external" if verb in EXTERNAL else "specs_write"
        def fill(value):
            if isinstance(value, list):
                return [fill(item) for item in value]
            if isinstance(value, str) and value[:1] == "{" and value[-1:] == "}":
                return self.ids.get(value[1:-1], value)
            return value

        args = {key: fill(value) for key, value in args.items()}
        payload, failed = mcp_cli.surface().call_tool(group, {"verb": verb, **args},
                                                      self.path, None)
        if verb == "note" and not failed:
            self.ids["note"] = str(payload["note"]["id"])
        if verb == "request" and not failed:
            self.ids["request"] = str(payload["id"])
        if verb == "finding_new" and not failed:
            self.ids["finding"] = payload["id"]
        return failed, payload

    def guarded(self, verb: str) -> bool:
        cmd = verb.replace("_", "-")
        return verb in ("create", "note", "record") or cmd in roles.SETTER_ACTIONS

    def stored(self) -> dict:
        git_mod._STORES.clear()
        backends_mod._BACKEND_CACHE.clear()
        view = GitBackend(self.path)._view()
        out = {}
        for path in view:
            text = view[path][1]
            if path.endswith(".jsonl"):
                out[path] = _flags([json.loads(line) for line in text.splitlines() if line])
            elif path.endswith(".json"):
                out[path] = _flags(json.loads(text))
            elif path.endswith(".md"):
                out[path] = [via == "agent" for via in ("agent", "human")
                             if f"via: {via}" in text]
        return out


class EveryWriteVerb(Fixture):
    def test_the_walk_covers_every_specs_write_verb_the_server_publishes(self):
        groups = mcp_cli.surface().groups()
        published = {name[len("specs_"):] for group in ("specs_write", "specs_external")
                     for name in groups[group]}
        self.assertEqual(published, {verb for verb, _ in CALLS})

    def authorship(self):
        stored = self.stored()
        self.assertEqual([], [path for path, flags in stored.items() if False in flags])
        ident = self.ids["1"]
        for part in ("_okrs/o1.json", "_projects/p1.json", "_steps/s1.json", "_milestones/v1.json",
                     f"artifacts/{ident}/okr.json", f"{ident}.md"):
            self.assertTrue(any(path.endswith(part) and flags for path, flags in stored.items()),
                            (part, sorted(stored)))
        self.assertTrue([1 for path, flags in stored.items() if path.endswith(".jsonl") and flags],
                        sorted(stored))

    def walk(self, env: dict):
        self.repo({"agents": "allow"})
        with mock.patch.dict(os.environ, env):
            for verb, args in CALLS:
                failed, said = self.call(verb, args)
                self.assertNotEqual("sp-role-forbidden", said.get("code"), (verb, said))
                if self.guarded(verb):
                    self.assertFalse(failed, (verb, said))
                if self.guarded(verb) and verb != "note":     # `note` prints no warning
                    self.assertEqual(("agent", True),
                                     (said.get("roles", {}).get("why"), said.get("roles", {}).get("agent")), (verb, said))
        self.authorship()

    def test_with_no_agent_variable(self):
        self.walk({})

    def test_with_the_variable_saying_a_person(self):
        self.walk({roles.AGENT_ENV: "0"})

    def test_the_authorship_is_an_agents_where_no_role_is_checked(self):
        self.repo({"mode": "off"})
        for verb, args in CALLS:
            self.call(verb, args)
        self.authorship()


class NoNewLeniency(Fixture):
    """Without `agents: allow` declared, a tool call from a server with no agent variable is judged
    as it was: out of role, refused."""

    def refused(self, policy: dict):
        self.repo(policy)
        for verb, args in (("service", {"spec": "{1}", "value": "expedite"}),
                           ("okr_set", {"okr": "o1", "name": "n"}),
                           ("note", {"target": "{1}", "subject": "risk", "text": "x"})):
            failed, said = self.call(verb, args)
            self.assertEqual((True, "sp-role-forbidden"), (failed, said.get("code")),
                             (verb, said))

    def test_no_agents_key(self):
        self.refused({})

    def test_agents_enforce(self):
        self.refused({"agents": "enforce"})

    def test_a_value_that_is_no_agent_mode(self):
        self.refused({"agents": "deny"})

    def test_the_variable_of_an_agent_still_passes_with_no_key(self):
        self.repo({})
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            failed, said = self.call("service", {"spec": "{1}", "value": "expedite"})
        self.assertEqual((False, "agent"), (failed, said["roles"]["why"]), said)

    def test_the_read_of_roles_answers_as_the_write_does(self):
        self.repo({})
        payload, _ = mcp_cli.surface().call_tool("specs_read", {"verb": "roles"}, self.path, None)
        self.assertEqual((True, False), (payload["actor"]["agent"],
                                         any(row["allowed"] for row in payload["actions"])))

    def test_the_command_line_of_a_person_is_no_agent(self):
        self.repo({"agents": "allow"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--root", self.path, "service", self.ids["1"], "expedite", "--json"])
        self.assertEqual((2, "sp-role-forbidden"), (code, json.loads(out.getvalue())["code"]))


if __name__ == "__main__":
    unittest.main()
