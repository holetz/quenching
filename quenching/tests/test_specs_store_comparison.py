"""The git store and the Postgres store, filled with the same things through `cq`, answer every reading
verb the same. The verbs are the ones `test_specs_git_read_only.py` classifies, so a new one is compared
as soon as it is classified there. What differs is listed here, each by name and reason."""
from __future__ import annotations

import json
import os
import re
import unittest
from unittest import mock

import _paths  # noqa: F401
from _pg_repo import PgRepo
from test_specs_git_read_only import OTHER, READS

#: Verbs whose whole answer is about where the specs are kept, and why the two stores differ.
DIFFERENT = {
    "tracker-store": "its answer names the declared store",
    "doctor": "each store has checks of its own: the branch's queue, the database's shape and grants",
}
#: Keys that differ between the stores in any answer, and why.
ONLY_ONE_STORE = {
    "backend": "the name of the store",
    "path": "the locator of a document is the store's own",
    "pending": "only git has writes that wait to be sent",
    "version": "a version is the store's own",
    "store": "where the database is; git has no address",
}
#: Keys that differ in the answer of one verb, and why.
ONLY_IN_VERB = {"claim": {"scope": "where the leases are kept: refs of `origin`, or the database"}}
#: Verbs that end on a no proven for every clone. Here `origin` is a folder, which proves none for git, while
#: the database answers for itself.
PROVEN_BY_THE_DATABASE = ("card-choice", "findings-log", "findings-backlog")
#: Verbs whose rows come in another order, and why. Their rows are compared as a set, ids left out.
UNORDERED = {
    verb: "Postgres lands `promote` in one commit, so the record and the move of it come in the other order"
    for verb in ("activity", "context")
}
#: Verbs of `OTHER` that read the store and answer here; the rest of `OTHER` read no store or write one.
ALSO_READ = {"export": ["export", "--all", "--out", "out"], "delegate": ["delegate", "1"],
             "test-cost": ["test-cost", "1", "--check", "--specs", "1"]}
NOT_COMPARED = {
    "move-store": "takes one store to the other, which must both be there",
    "migrate": "moves a tracker onto the branch", "database status": "asks about a database alone",
    "database prepare": "writes a database", "database rebuild": "writes the derived rows of a database",
    "database rename-repository": "renames the repository in a database", "mcp": "a server", "serve": "a server",
    "verify-ran": "opens no repository",
}

DOCUMENT = ("## Problem\n\nSomething.\n\n## Tasks\n\n- [ ] 1.1 fixture task\n      files: a.py\n\n"
            "## Outcome\n\n- abandoned\n")
PEOPLE = [{"id": "ana", "name": "Ana", "roles": ["po", "dev"]}]
CONFIGURATION = {"people": PEOPLE, "teams": [{"id": "core", "name": "Core", "members": ["ana"]}],
                 "areas": [{"id": "app", "name": "App", "globs": ["app/**"], "team": "core"}],
                 "workItemTypes": {"incidente": {"description": "d"}}}


class BothStores(PgRepo):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana", "QUENCHING_AGENT": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.git_repo = self.top / "git-repo"
        origin = self.top / "git-origin.git"
        self.git("init", "-q", "--bare", "-b", "main", str(origin), cwd=self.top)
        self.git("init", "-q", "-b", "main", str(self.git_repo), cwd=self.top)
        for argv in (("config", "user.name", "Ana"), ("config", "user.email", "ana@example.com"),
                     ("remote", "add", "origin", str(origin))):
            self.git(*argv, cwd=self.git_repo)
        (self.git_repo / ".agents").mkdir()
        (self.git_repo / ".agents" / "quenching.json").write_text('{"backend": "git"}', encoding="utf-8")
        self.git("add", "-A", cwd=self.git_repo)
        self.git("commit", "-q", "-m", "Declare the store", cwd=self.git_repo)
        self.git("push", "-q", "origin", "main", cwd=self.git_repo)
        self.stores = {"git": self.git_repo, "postgres": self.repo}

    def on(self, store: str, *argv, stdin=None) -> tuple[int, object]:
        done = self.raw(*argv, "--json", stdin=stdin, cwd=self.stores[store])
        self.assertNotIn("Traceback", done.stderr, (store, argv, done.stderr))
        try:
            return done.returncode, json.loads(done.stdout)
        except ValueError:
            return done.returncode, done.stdout + done.stderr

    def both(self, *argv, stdin=None, expect: int = 0) -> dict:
        answers = {}
        for store in self.stores:
            code, said = self.on(store, *argv, stdin=stdin)
            self.assertEqual(expect, code, (store, argv, said))
            answers[store] = said
        return answers

    def fill(self) -> None:
        for name, value in CONFIGURATION.items():
            self.both("config", "set", "--layer", "branch", f"specs.{name}", json.dumps(value))
        for ident, title in (("one", "One"), ("two", "Two"), ("three", "Three"), ("four", "Four")):
            self.both("specs", "new", ident, "--title", title)
        for spec in ("1", "2", "3", "4"):
            for heading, body in (("Problem", "Something."), ("Outcome", "- abandoned"), ("Tasks", "- [ ] 1.1 fixture task\n"
                                                                     "      files: a.py")):
                self.both("specs", "section", spec, heading, "--write", stdin=body + "\n")
        self.both("specs", "milestone-set", "m1", "--name", "One", "--due", "2027-03-01")
        self.both("specs", "okr-set", "o1", "--name", "One")
        self.both("specs", "project-set", "p1", "--name", "One", "--add-milestones", "m1")
        self.both("specs", "level", "3", "epic")
        self.both("specs", "level", "2", "epic")
        self.both("specs", "link", "add", "3", "1")
        self.both("specs", "milestone", "1", "m1")
        self.both("specs", "team", "1", "core")
        self.both("specs", "area", "1", "app")
        self.both("specs", "owner", "1", "ana")
        self.both("specs", "step-set", "s1", "--name", "One", "--add", "1", "--owner", "ana")
        self.both("specs", "finding-new", "--title", "One", "--severity", "low", "--effect", "it breaks",
                  "--recommendation", "repair it", "--stage", "session")
        self.both("specs", "note", "1", "--subject", "risk", "seeded")
        note = self.stores["git"] / "note.md"
        for repo in self.stores.values():
            (repo / "note.md").write_text("a note\n", encoding="utf-8")
        self.assertTrue(note.exists())
        self.both("specs", "artifact", "write", "1", "--name", "note.md", "--from", "note.md")
        self.both("specs", "claim", "acquire", "2")
        self.both("specs", "promote", "4", "--to", "archive", "--outcome", "abandoned", "--force")
        self.both("specs", "push")

    def normal(self, value, store: str):
        """`value` without what is of one run or of one store."""
        text = json.dumps(value, sort_keys=True, ensure_ascii=False)
        for found in (os.path.realpath(self.stores[store]), str(self.stores[store])):
            text = text.replace(found, "<repo>")
        text = re.sub(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)?", "<time>", text)
        text = re.sub(r"\d{8}T\d{6,}Z", "<time>", text)
        seen: dict[str, str] = {}
        text = re.sub(r"\b(\d{8}-[0-9a-f]{8}|[0-9a-f]{12,64})\b",
                      lambda m: seen.setdefault(m[0], f"<id{len(seen)}>"), text)

        def strip(node):
            if isinstance(node, dict):
                return {k: strip(v) for k, v in node.items() if k not in ONLY_ONE_STORE}
            return [strip(v) for v in node] if isinstance(node, list) else node
        return strip(json.loads(text))

    def test_every_verb_of_the_list_is_accounted_for(self):
        self.assertEqual(set(OTHER), set(ALSO_READ) | set(NOT_COMPARED))

    def test_every_reading_verb_answers_the_same(self):
        self.fill()
        for argv in (*READS, *ALSO_READ.values()):
            verb = argv[0]
            with self.subTest(verb=" ".join(argv)):
                (git_code, git), (pg_code, pg) = (self.on(store, "specs", *argv) for store in self.stores)
                if verb in PROVEN_BY_THE_DATABASE:
                    self.assertEqual((2, 0, "sp-clone-unsure", True), (git_code, pg_code, git["code"], pg["ok"]),
                                     (git, pg))
                    continue
                self.assertEqual(git_code, pg_code, (git, pg))
                if verb in DIFFERENT:
                    self.assertNotIn('"ok": false', json.dumps(pg))
                    continue
                git, pg = self.normal(git, "git"), self.normal(pg, "postgres")
                for key in ONLY_IN_VERB.get(verb, ()):
                    git.pop(key)
                    pg.pop(key)
                if verb in UNORDERED:
                    git, pg = self.unordered(git), self.unordered(pg)
                self.assertEqual(git, pg)

    def unordered(self, node):
        if isinstance(node, dict):
            return {k: self.unordered(v) for k, v in node.items() if k != "id" or not str(v).startswith("<")}
        if isinstance(node, list):
            return sorted((self.unordered(v) for v in node), key=lambda v: json.dumps(v, sort_keys=True))
        return node

    def milestone_read_back(self, store: str) -> None:
        for argv in (("new", "one", "--title", "One"), ("milestone-set", "k1", "--name", "K", "--due", "2027-03-01")):
            self.assertEqual(0, self.on(store, "specs", *argv)[0])
        self.assertEqual(["k1"], [m["id"] for m in self.on(store, "specs", "milestones")[1]["milestones"]])
        code, said = self.on(store, "specs", "milestone", "1", "k1")
        self.assertEqual(0, code, said)

    def test_a_milestone_of_postgres_is_read_back_and_cited(self):
        self.milestone_read_back("postgres")

    def test_a_milestone_of_git_is_read_back_and_cited(self):
        self.milestone_read_back("git")

    def test_tracker_store_answers_on_a_healthy_postgres_store(self):
        code, said = self.on("postgres", "specs", "tracker-store")
        self.assertEqual((0, False, "postgres"), (code, said.get("inUse"), said.get("reason")), said)
        self.assertIn("names the Postgres store", self.raw("specs", "tracker-store").stdout)

    def test_a_postgres_file_git_does_not_track_proves_nothing_for_other_clones(self):
        self.git("rm", "-q", "--cached", ".agents/quenching.json")
        code, said = self.on("postgres", "specs", "tracker-store")
        self.assertEqual((2, "sp-clone-unsure"), (code, said.get("code")), said)

    def test_a_tracker_named_by_no_store_is_still_said(self):
        self.declare({"backend": "github"})
        code, said = self.on("postgres", "specs", "tracker-store")
        self.assertEqual((1, True, "declared"), (code, said.get("inUse"), said.get("reason")), said)

    def test_the_configuration_is_created_listed_cited_changed_and_removed(self):
        self.both("specs", "new", "one", "--title", "One")
        for name, value in CONFIGURATION.items():
            self.both("config", "set", "--layer", "branch", f"specs.{name}", json.dumps(value))

        def listed(*argv) -> list:
            answers = self.both("specs", *argv)
            normal = [self.normal(answers[store], store) for store in self.stores]
            self.assertEqual(normal[0], normal[1], argv)
            return answers["postgres"]

        elements = (  # listing, write, id, cite, uncite, change, remove
            ("milestones", "milestone-set", "k1", ("milestone", "1", "k1"), ("milestone", "1", "--clear"),
             ("--name", "Two"), ("--remove",)),
            ("okrs", "okr-set", "o1", None, None, ("--name", "Two"), None),        # no verb removes an objective
            ("projects", "project-set", "p1", None, None, ("--name", "Two"), ("--remove-project",)),
        )
        for listing, write, ident, cite, uncite, change, remove in elements:
            with self.subTest(listing):
                self.both("specs", write, ident, "--name", "One")
                self.assertEqual([ident], [row["id"] for row in listed(listing)[listing]])
                if cite:
                    self.both("specs", *cite)
                    listed(listing, ident)
                    self.assertIn(ident, json.dumps(listed("status", "1")))
                    self.both("specs", *uncite)
                self.both("specs", write, ident, *change)
                self.assertEqual("Two", listed(listing)[listing][0]["name"])
                if remove:
                    self.both("specs", write, ident, *remove)
                    self.assertEqual([], listed(listing)[listing])
        with self.subTest("directory"):
            for listing in ("people", "teams", "areas"):
                self.assertEqual(1, listed(listing)["count"], listing)
            self.both("specs", "team", "1", "core")
            listed("status", "1")
            self.both("config", "set", "--layer", "branch", "specs.teams",
                      json.dumps([{"id": "core", "name": "Two", "members": ["ana"]}]))
            self.assertEqual("Two", listed("teams")["teams"][0]["name"])
            self.both("config", "unset", "--layer", "branch", "specs.teams")
            self.assertEqual(0, listed("teams")["count"])


if __name__ == "__main__":
    unittest.main()
