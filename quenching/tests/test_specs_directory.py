"""The store's directory of people and teams (spec 751): the read, its issues, and the actor.

`read_directory` never refuses — every malformed shape comes back as an issue — and never serves
an e-mail. `match_actor` is the pure core of `resolve_actor`, the helper later members call."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.specs import directory
from quenching.specs import contract
from quenching.specs.commands.doctor import cmd_config, cmd_doctor
from quenching.specs.commands import scope as scope_mod
from quenching.specs.commands.people import cmd_people, cmd_teams, cmd_whoami
from quenching.specs.commands.output import Emitter
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.config import load_config
from quenching.specs.directory import ROLES, match_actor, read_directory, resolve_actor

ANA = {"id": "ana", "name": "Ana Souza", "handles": {"github": "ana-gh", "azure": "Ana Souza"},
       "roles": ["po", "reviewer"]}
BIA = {"id": "bia", "name": "Bia Lima", "handles": {"github": "bialima"}, "roles": ["dev"]}
TEAM = {"id": "core", "name": "Core", "members": ["ana", "bia"], "areas": ["cli"],
        "scale": "t-shirt"}


def codes(issues: list[dict]) -> list[str]:
    return [i["code"] for i in issues]


def write_repo(tmp: str, specs: dict, backend: str | None = None) -> str:
    os.makedirs(os.path.join(tmp, ".agents"))
    document = {"specs": specs, **({"backend": backend} if backend else {})}
    with open(os.path.join(tmp, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
        json.dump(document, fh)
    return tmp


class NobodyMatches(unittest.TestCase):
    """`unmatched_person`: an entry the read drops, or leaves with nothing of its own to be matched by."""

    def test_the_first_entry_nobody_can_be_matched_to_is_named_and_no_e_mail_is_repeated(self):
        mail = "b@x.test"
        for label, entry, said in (
                ("no name", {"id": "bia", "roles": ["dev"]}, "`name`"), ("no id", {"name": "Bia"}, "`id`"),
                ("blank id", {**BIA, "id": " "}, "`id`"), ("null id", {**BIA, "id": None}, "`id`"),
                ("null name", {**BIA, "name": None}, "`name`"), ("nothing", {}, "`id`"),
                ("e-mail id", {**BIA, "id": mail}, "`id`"), ("e-mail name", {**BIA, "name": mail}, "`name`"),
                ("an id already used", {**BIA, "id": " ana "}, "earlier")):
            with self.subTest(label):
                found = directory.unmatched_person([ANA, entry])
                self.assertIn("people[1]", found or "")
                self.assertIn(said, found)
                self.assertNotIn(mail, found)

    def test_a_person_with_only_e_mails_as_handles_is_told_apart(self):
        entry = {**BIA, "handles": {"github": "b@x.test", "azure": ""}}
        self.assertIsNone(directory.unmatched_person([ANA, entry]))
        self.assertEqual("`people[1]` has only e-mails as handles", directory.handles_all_mail([ANA, entry]))
        self.assertIsNone(directory.handles_all_mail([ANA, {**BIA, "handles": {"github": "b", "azure": "b@x.test"}}]))

    def test_an_entry_somebody_can_be_matched_to_is_none(self):
        for label, raw in (("clean", [ANA, BIA]), ("nothing declared", None), ("empty", []),
                           ("one entry twice", [ANA, ANA]),
                           ("no handles", [{"id": "a", "name": "A"}]),
                           ("blank handle", [{**BIA, "handles": {"github": ""}}]),
                           ("an e-mail beside a handle", [{**BIA, "handles": {"github": "b", "azure": "b@x.test"}}]),
                           ("an e-mail elsewhere", [{**BIA, "contact": "b@x.test"}])):
            with self.subTest(label):
                self.assertIsNone(directory.unmatched_person(raw))


class TheRead(unittest.TestCase):
    def test_a_clean_directory_reads_as_declared_with_no_issue(self):
        people, teams, issues = read_directory({"people": [ANA, BIA], "teams": [TEAM]})
        self.assertEqual([ANA, BIA], people)
        self.assertEqual([TEAM], teams)
        self.assertEqual([], issues)

    def test_nothing_declared_is_empty_and_silent(self):
        self.assertEqual(([], [], []), read_directory({}))

    def test_the_roles_are_the_four_the_epic_names(self):
        self.assertEqual(("po", "agilist", "dev", "reviewer"), ROLES)

    def test_a_duplicate_id_keeps_the_first_and_is_reported(self):
        people, _, issues = read_directory({"people": [ANA, {**BIA, "id": "ana"}]})
        self.assertEqual([ANA], people)
        self.assertEqual(["sp-directory-duplicate-id"], codes(issues))

    def test_a_member_who_is_no_person_is_kept_and_reported(self):
        _, teams, issues = read_directory({"people": [ANA],
                                           "teams": [{**TEAM, "members": ["ana", "zé"]}]})
        self.assertEqual(["ana", "zé"], teams[0]["members"])
        self.assertEqual(["sp-directory-unknown-member"], codes(issues))
        self.assertEqual("zé", issues[0]["member"])

    def test_an_unknown_role_is_kept_and_reported(self):
        people, _, issues = read_directory({"people": [{**ANA, "roles": ["po", "boss"]}]})
        self.assertEqual(["po", "boss"], people[0]["roles"])
        self.assertEqual(["sp-directory-unknown-role"], codes(issues))

    def test_a_malformed_shape_is_dropped_and_reported(self):
        people, teams, issues = read_directory({"people": [ANA, {"id": "x"}, "bia"],
                                                "teams": {"core": TEAM}})
        self.assertEqual([ANA], people)
        self.assertEqual([], teams)
        self.assertEqual(["sp-directory-malformed"] * 3, codes(issues))

    def test_an_email_is_never_served(self):
        people, _, issues = read_directory({"people": [
            {**ANA, "handles": {"github": "ana-gh", "azure": "ana@contoso.com"},
             "note": "write to ana@contoso.com"},
            {**BIA, "name": "bia@contoso.com"}]})
        self.assertEqual(1, len(people))
        self.assertEqual({"github": "ana-gh"}, people[0]["handles"])
        self.assertNotIn("note", people[0])
        self.assertNotIn("@", json.dumps(people))
        self.assertEqual(["sp-directory-email"] * 3, codes(issues))

    def test_an_unknown_key_survives_because_the_entity_is_open(self):
        people, _, _ = read_directory({"people": [{**ANA, "timezone": "America/Sao_Paulo"}]})
        self.assertEqual("America/Sao_Paulo", people[0]["timezone"])


class TheWeeklyLoad(unittest.TestCase):
    def test_a_person_keeps_a_weekly_load_that_fits_a_week(self):
        people, _, issues = read_directory({"people": [{**ANA, "weeklyHours": 20}, {**BIA, "weeklyHours": 7.5}]})
        self.assertEqual([20, 7.5], [p["weeklyHours"] for p in people])
        self.assertEqual([], issues)

    def test_a_bad_one_of_a_person_is_left_out_and_reported(self):
        for bad in (0, -1, 169, "20", True, None):
            with self.subTest(bad=bad):
                people, _, issues = read_directory({"people": [{**ANA, "weeklyHours": bad}]})
                self.assertNotIn("weeklyHours", people[0])
                self.assertEqual(["sp-directory-weekly-hours"], codes(issues))

    def test_the_project_declares_its_own_and_30_is_the_default(self):
        self.assertEqual((30, []), directory.read_weekly_hours({}))
        self.assertEqual((36, []), directory.read_weekly_hours({"weeklyHours": 36}))
        hours, issues = directory.read_weekly_hours({"weeklyHours": 200})
        self.assertEqual((30, ["sp-directory-weekly-hours"]), (hours, codes(issues)))

    def test_the_config_reads_it_and_the_doctor_warns_of_a_bad_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(36, load_config(write_repo(tmp, {"weeklyHours": 36}))["weeklyHours"])
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"weeklyHours": 0})
            self.assertEqual(30, load_config(root)["weeklyHours"])
            _, raw = run_verb(cmd_doctor, root, as_json=True)
        found = [f for f in json.loads(raw)["findings"] if f["code"] == "sp-directory-weekly-hours"]
        self.assertEqual(["warn"], [f["severity"] for f in found])
        self.assertIn("specs.weeklyHours", found[0]["remedy"])


class TheConfig(unittest.TestCase):
    def test_the_repository_file_declares_the_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(write_repo(tmp, {"people": [ANA, ANA], "teams": [TEAM]}))
        self.assertEqual([ANA], cfg["people"])
        self.assertEqual([TEAM], cfg["teams"])
        self.assertEqual(["sp-directory-duplicate-id", "sp-directory-unknown-member"],
                         codes(cfg["directoryIssues"]))

    def test_the_branch_store_replaces_the_repository_value(self):
        from quenching.specs import backends as backends_mod
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"people": [ANA]}, backend="git")
            with mock.patch.object(backends_mod, "branch_config",
                                   return_value={"people": [BIA], "teams": [TEAM]}):
                cfg = load_config(root)
        self.assertEqual([BIA], cfg["people"])
        self.assertEqual(["sp-directory-unknown-member"], codes(cfg["directoryIssues"]))

    def test_an_absent_config_has_an_empty_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = load_config(tmp)
        self.assertEqual(([], [], []), (cfg["people"], cfg["teams"], cfg["directoryIssues"]))


def run_verb(func, root: str, as_json: bool = False, **flags) -> tuple[int, str]:
    """One `cmd_*` against `root`: its exit and its stdout."""
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": as_json, "contract": None, "role": None, "team": None,
                                 **flags})
    with contextlib.redirect_stdout(buf):
        code = func(args, root, Emitter())
    return code, buf.getvalue()


class TheOwnerSeen(unittest.TestCase):
    def test_expect_writes_only_over_the_owner_that_was_seen(self):
        backend = MemoryBackend()
        backend.create_spec("plans", "---\nid: 1\ntitle: A\ndate: 2026-12-01\n---\n\n## Problem\n\nx\n")
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"people": [ANA, BIA]})

            def owner(value, expect):
                with mock.patch.object(scope_mod, "open_backend", return_value=(backend, None)):
                    code, raw = run_verb(scope_mod.cmd_scope_field, root, as_json=True, field="owner",
                                         spec="1", value=value, expect=expect, clear=False, infer=False)
                return code, json.loads(raw)

            self.assertEqual(0, owner("ana", "")[0])
            code, obj = owner("bia", "")
            self.assertEqual((2, "sp-owner-changed", "ana"), (code, obj["code"], obj["current"]))
            self.assertEqual("ana", backend.read_spec(1)[0]["frontmatter"]["owner"])
            self.assertEqual(0, owner("bia", "ana")[0])
            self.assertEqual("bia", backend.read_spec(1)[0]["frontmatter"]["owner"])


class TheConfigAndDoctorVerbs(unittest.TestCase):
    def test_config_shows_the_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"people": [ANA, BIA], "teams": [TEAM]})
            code, text = run_verb(cmd_config, root)
            _, raw = run_verb(cmd_config, root, as_json=True)
        self.assertEqual(0, code)
        self.assertIn("people: ana, bia", text)
        self.assertIn("teams: core", text)
        self.assertEqual([ANA, BIA], json.loads(raw)["people"])

    def test_config_says_none_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, text = run_verb(cmd_config, write_repo(tmp, {}))
        self.assertIn("people: (none declared)", text)
        self.assertIn("teams: (none declared)", text)

    def test_doctor_turns_every_issue_into_a_warning(self):
        declared = {"people": [ANA, ANA, {**BIA, "roles": ["boss"],
                                          "handles": {"azure": "bia@example.com"}}, {"id": "x"}],
                    "teams": [{**TEAM, "members": ["ana", "nobody"]}]}
        with tempfile.TemporaryDirectory() as tmp:
            code, raw = run_verb(cmd_doctor, write_repo(tmp, declared), as_json=True)
        found = [f for f in json.loads(raw)["findings"] if f["code"].startswith("sp-directory-")]
        # `{"id": "x"}` is an entry nobody can be matched to: the guarded writes refuse, an error of its own
        self.assertEqual(1, code)
        self.assertEqual({"sp-directory-duplicate-id", "sp-directory-unknown-role",
                          "sp-directory-email", "sp-directory-malformed",
                          "sp-directory-unknown-member"}, {f["code"] for f in found})
        self.assertEqual({"warn"}, {f["severity"] for f in found})
        self.assertTrue(all(f["remedy"] for f in found))
        self.assertNotIn("bia@example.com", raw)

    def test_doctor_is_silent_on_a_clean_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, raw = run_verb(cmd_doctor, write_repo(tmp, {"people": [ANA, BIA],
                                                           "teams": [TEAM]}), as_json=True)
        self.assertFalse([f for f in json.loads(raw)["findings"]
                          if f["code"].startswith("sp-directory-")])


class TheReadVerbs(unittest.TestCase):
    DECLARED = {"people": [ANA, BIA, {"id": "caio", "name": "Caio", "roles": ["dev"]}],
                "teams": [TEAM]}

    def _payload(self, func, **flags) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            code, raw = run_verb(func, write_repo(tmp, self.DECLARED), as_json=True, **flags)
        self.assertEqual(0, code)
        return json.loads(raw)

    def test_people_lists_and_filters(self):
        self.assertEqual(["ana", "bia", "caio"],
                         [p["id"] for p in self._payload(cmd_people)["people"]])
        self.assertEqual(["bia", "caio"],
                         [p["id"] for p in self._payload(cmd_people, role="dev")["people"]])
        self.assertEqual(["ana", "bia"],
                         [p["id"] for p in self._payload(cmd_people, team="core")["people"]])

    def test_people_and_teams_validate_under_the_contract(self):
        for func, kind, key, entity in ((cmd_people, "personList", "people", "person"),
                                        (cmd_teams, "teamList", "teams", "team")):
            payload = self._payload(func, contract=contract.DEFAULT)
            self.assertEqual(kind, payload["kind"])
            self.assertEqual([], contract.validate(payload))
            for row in payload[key]:
                self.assertEqual([], contract.validate(row, entity))

    def test_without_the_flag_there_is_no_envelope(self):
        for func in (cmd_people, cmd_teams):
            self.assertNotIn("schema", self._payload(func))

    def test_whoami_validates_and_names_the_actor(self):
        env = {"GIT_AUTHOR_NAME": "Nobody", "GIT_AUTHOR_EMAIL": "n@example.com",
               directory.ACTOR_ENV: "bialima"}
        with mock.patch.dict(os.environ, env):
            payload = self._payload(cmd_whoami, contract=contract.DEFAULT)
        self.assertEqual(("actor", "bia", "env"),
                         (payload["kind"], payload["actor"]["id"], payload["via"]))
        self.assertEqual([], contract.validate(payload))
        self.assertEqual([], contract.validate(payload["actor"], "person"))

    def test_whoami_without_a_match_is_still_exit_zero(self):
        env = {"GIT_AUTHOR_NAME": "Nobody", "GIT_AUTHOR_EMAIL": "n@example.com"}
        with mock.patch.dict(os.environ, env):
            os.environ.pop(directory.ACTOR_ENV, None)
            payload = self._payload(cmd_whoami, contract=contract.DEFAULT)
        self.assertIsNone(payload["actor"])
        self.assertEqual([], contract.validate(payload))

    def test_the_verbs_are_dispatched_by_the_cli(self):
        from quenching.specs.commands.cli import DISPATCH, build_parser
        parser, _ = build_parser()
        for verb in ("people", "teams", "whoami"):
            self.assertTrue(callable(DISPATCH[verb]), verb)
            args = parser.parse_args([verb, "--json", "--contract", contract.DEFAULT])
            self.assertEqual(contract.DEFAULT, args.contract)


class TheMcpRows(unittest.TestCase):
    def test_the_three_verbs_are_published_as_reads_of_specs_read(self):
        from quenching.mcp import catalog
        for verb in ("people", "teams", "whoami"):
            row = catalog.CATALOG[f"specs_{verb}"]
            self.assertEqual(("specs", (verb,), "read"), (row.pillar, row.path, row.cls))
            self.assertEqual(["specs_read"], catalog.tool_names(("specs", verb)))
            self.assertTrue(catalog.annotations(row)["readOnlyHint"])
        props = catalog.describe("specs_people", catalog.CATALOG["specs_people"])["inputSchema"]
        self.assertTrue({"role", "team", "contract"} <= set(props["properties"]))

    def test_a_call_answers_with_the_payload(self):
        from quenching.mcp import catalog
        with tempfile.TemporaryDirectory() as tmp:
            root = write_repo(tmp, {"people": [ANA]})
            payload, failed = catalog.call("specs_people", {"contract": contract.DEFAULT}, root)
        self.assertFalse(failed)
        self.assertEqual(("personList", ["ana"]),
                         (payload["kind"], [p["id"] for p in payload["people"]]))


class TheActor(unittest.TestCase):
    PEOPLE = [ANA, BIA]

    def test_the_override_wins_by_id_or_handle(self):
        self.assertEqual(("bia", "env"), self._who(override="bia", name="Ana Souza"))
        self.assertEqual(("bia", "env"), self._who(override="BiaLima"))

    def test_a_github_noreply_email_names_the_handle(self):
        self.assertEqual(("ana", "github-noreply"),
                         self._who(email="123+ana-gh@users.noreply.github.com", name="Someone"))
        self.assertEqual(("bia", "github-noreply"),
                         self._who(email="bialima@users.noreply.github.com"))

    def test_the_git_name_matches_an_id_a_handle_or_the_name(self):
        self.assertEqual(("ana", "git-name"), self._who(name="ana souza"))
        self.assertEqual(("bia", "git-name"), self._who(name="bialima"))
        self.assertEqual(("ana", "git-name"), self._who(name="ana"))

    def test_an_ordinary_email_never_matches(self):
        self.assertEqual((None, None), self._who(email="ana-gh@example.com"))

    def test_two_matches_in_one_step_are_ambiguous(self):
        twin = {**BIA, "id": "ana2", "name": "Ana Souza", "handles": {}}
        found = match_actor([ANA, twin], name="Ana Souza")
        self.assertIsNone(found["actor"])
        self.assertEqual(["ana", "ana2"], found["ambiguous"])

    def test_nothing_known_resolves_nobody(self):
        self.assertEqual({"actor": None, "via": None, "ambiguous": []}, match_actor(self.PEOPLE))

    def test_resolve_actor_reads_the_git_identity_and_the_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            cfg = {"people": self.PEOPLE}
            env = {"GIT_AUTHOR_NAME": "Bia Lima", "GIT_AUTHOR_EMAIL": "bia@example.com"}
            with mock.patch.dict(os.environ, env):
                os.environ.pop(directory.ACTOR_ENV, None)
                self.assertEqual("bia", resolve_actor(tmp, cfg)["actor"]["id"])
                os.environ[directory.ACTOR_ENV] = "ana"
                self.assertEqual("env", resolve_actor(tmp, cfg)["via"])

    def _who(self, **identity) -> tuple:
        found = match_actor(self.PEOPLE, **identity)
        return (found["actor"]["id"] if found["actor"] else None), found["via"]


if __name__ == "__main__":
    unittest.main()
