"""The four layers a key is written in (`quenching.config.layers`, spec 3250): each key only in its own, several changes
judged together, and a layer that changed after it was read refused before anything is written."""
import contextlib
import io
import json
import os
import pathlib
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
import test_specs_okrs as okrs
from quenching.config import layers, main as config_main, schema_payload, write_layer
from quenching.config.effective import effective
from quenching.specs.backends.git import GitBackend

SUBJECTS = {"core": {"name": "Core", "description": "the library"}}


class Case(okrs.VerbFixture):
    """A repository over a temporary git store, with a user file of its own and a person at the terminal."""

    def setUp(self):
        super().setUp()
        self.user = pathlib.Path(self.path, "home", "config.json")
        env = mock.patch.dict(os.environ, {"QUENCHING_USER_CONFIG": str(self.user), "QUENCHING_AGENT": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.project = pathlib.Path(self.path, ".agents", "quenching.json")
        self.local = pathlib.Path(self.path, ".agents", "quenching.local.json")

    def config(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = config_main(["--root", self.path, *argv, "--json"])
        return code, json.loads(out.getvalue())

    def set(self, key, value, layer):
        return self.config("set", key, json.dumps(value), "--layer", layer)

    def in_force(self, key):
        return next(row for row in effective(self.path)["values"] if row["key"] == key)

    def plan(self, *changes):
        return layers.plan(self.path, [{"action": "set", **item} for item in changes])


class OneKey(Case):
    def test_a_declaration_the_local_file_should_not_hold_can_be_removed_and_not_written(self):
        self.local.parent.mkdir(parents=True, exist_ok=True)
        self.local.write_text(json.dumps({"shared": {"ci": {"enforce": "off"}}}), encoding="utf-8")
        self.assertEqual("cq-config-scope-project", self.set("shared.ci.enforce", "off", "local")[1]["code"])
        self.assertEqual(0, self.config("unset", "shared.ci.enforce", "--layer", "local")[0])
        self.assertEqual({}, json.loads(self.local.read_text()))

    def test_the_project_file_is_not_written_while_another_provider_answers_for_it(self):
        self.project.parent.mkdir(parents=True, exist_ok=True)
        before = self.project.read_text() if self.project.exists() else None
        other = mock.Mock()
        other.name = "svc"
        with mock.patch.object(layers, "active_provider", return_value=(other, None)):
            _, errors = self.plan({"key": "shared.ci.enforce", "layer": "project", "value": "off"})
        self.assertEqual(["cq-config-provider-not-file"], [e["code"] for e in errors])
        self.assertEqual(before, self.project.read_text() if self.project.exists() else None)

    def test_the_user_layer_takes_a_preference_and_the_project_wins_over_it(self):
        key = "shared.autonomy.merge"
        code, said = self.set(key, "never", "user")
        self.assertEqual((0, True, str(self.user)), (code, said["changed"], said["path"]), said)
        self.assertEqual({"shared": {"autonomy": {"merge": "never"}}}, json.loads(self.user.read_text()))
        self.assertEqual(("never", "user"), (self.in_force(key)["value"], self.in_force(key)["source"]))
        self.assertEqual(0, self.set(key, "all", "project")[0])
        self.assertEqual(("all", "repository"), (self.in_force(key)["value"], self.in_force(key)["source"]))
        self.assertEqual(0, self.config("unset", key, "--layer", "project")[0])
        self.assertEqual("user", self.in_force(key)["source"])

    def test_the_branch_layer_takes_a_specs_key_and_keeps_the_others(self):
        self.assertEqual(0, self.set("specs.tagCatalog", {"a": "what a means"}, "branch")[0])
        code, said = self.set("specs.subjects", SUBJECTS, "branch")
        self.assertEqual((0, "quenching:quenching.json"), (code, said["path"]), said)
        held = GitBackend(self.clone("reader")).read_config()       # another clone: it was sent
        self.assertEqual({"tagCatalog": {"a": "what a means"}, "subjects": SUBJECTS}, held)
        self.assertEqual("branch", self.in_force("specs.subjects")["source"])
        self.assertEqual(0, self.config("unset", "specs.subjects", "--layer", "branch")[0])
        self.assertNotIn("subjects", GitBackend(self.clone("again")).read_config())

    def test_a_secret_never_reaches_the_branch(self):
        token = "ghp_" + "a1B2" * 9
        code, said = self.set("specs.tagCatalog", {"a": f"use {token}"}, "branch")
        self.assertEqual((2, "sp-leak"), (code, said["code"]), said)
        self.assertNotIn(token, json.dumps(said))
        code, said = self.set("specs.tagCatalog", {token: "the name of an entry is text too"}, "branch")
        self.assertEqual((2, "sp-leak"), (code, said["code"]), said)
        self.assertEqual({}, GitBackend(self.clone("reader")).read_config())

    def test_a_layer_the_key_does_not_accept_is_refused_and_no_file_changes(self):
        held = self.project.read_text(encoding="utf-8")
        for key, value, layer, code in (
                ("shared.ci.enforce", "off", "local", "cq-config-scope-project"),
                ("shared.ci.enforce", "off", "user", "cq-config-scope"),
                ("shared.ci.enforce", "off", "branch", "cq-config-scope"),
                ("shared.denylistFile", "~/t.txt", "project", "cq-config-scope-private"),
                ("specs.release.run", "make", "branch", "cq-config-scope"),
                ("specs.milestones", [{"id": "r1", "name": "R1"}], "branch", "cq-config-elements"),
                ("specs.subjects", {"core": {}}, "branch", "cq-config-value-invalid")):
            with self.subTest(key=key, layer=layer):
                self.assertEqual((2, code), (self.set(key, value, layer)[0], self.set(key, value, layer)[1]["code"]))
        self.assertEqual(held, self.project.read_text(encoding="utf-8"))
        self.assertFalse(self.user.exists() or self.local.exists())

    def test_an_agent_never_writes_who_may_do_what(self):
        with mock.patch.dict(os.environ, {"QUENCHING_AGENT": "1"}):
            for layer in ("project", "branch"):
                for key, value in (("specs.rolePolicy", {"mode": "off"}), ("specs.people", [])):
                    code, said = self.set(key, value, layer)
                    self.assertEqual((2, "cq-config-role-agent"), (code, said["code"]))
            self.assertEqual("cq-config-role-agent", self.config("unset", "specs.people", "--layer", "project")[1]["code"])
        self.assertEqual(0, self.set("specs.rolePolicy", {"mode": "warn"}, "branch")[0])

    def test_a_repository_with_no_store_branch_says_so(self):
        self.project.write_text(json.dumps({"backend": "github"}), encoding="utf-8")
        code, said = self.set("specs.subjects", SUBJECTS, "branch")
        self.assertEqual((2, "cq-config-no-branch"), (code, said["code"]))

    def test_what_an_extension_keeps_is_known_and_left_alone(self):
        self.project.write_text(json.dumps({"backend": "git", "extensions": {"acme": {"limit": 3}}}), encoding="utf-8")
        self.assertEqual([], self.config("check")[1]["unknown"])
        self.assertEqual(0, self.set("shared.ci.enforce", "off", "project")[0])
        self.assertEqual({"acme": {"limit": 3}}, json.loads(self.project.read_text())["extensions"])
        self.assertEqual("cq-config-key-unknown", self.set("extensions.acme.limit", 4, "project")[1]["code"])


class WhatEachLayerDeclares(Case):
    def test_a_key_in_two_layers_shows_both_and_the_one_in_force(self):
        key = "shared.worktreeSlots.max"
        for layer, value in (("user", 5), ("project", 6), ("local", 7)):
            self.assertEqual(0, self.set(key, value, layer)[0])
        body, _ = schema_payload(self.path, None, key, values=True)
        self.assertEqual({"user": 5, "project": 6, "local": 7}, body["declared"][key])
        self.assertEqual((7, "local"), (body["values"][key]["value"], body["values"][key]["source"]))
        self.assertEqual(["user", "project", "local"], body["keys"][0]["layers"])
        self.assertEqual({"user", "project", "branch", "local"}, set(body["layerPaths"]))

    def test_a_private_key_in_the_versioned_file_is_not_repeated(self):
        self.project.write_text(json.dumps({"shared": {"denylistFile": "/secret/terms.txt"}}), encoding="utf-8")
        body, _ = schema_payload(self.path, values=True)
        self.assertEqual({"project": "(private)"}, body["declared"]["shared.denylistFile"])
        self.assertNotIn("/secret/terms.txt", json.dumps(body))


class SeveralAtOnce(Case):
    def test_each_layer_gets_one_diff_and_one_version(self):
        found, errors = self.plan({"key": "shared.ci.enforce", "layer": "project", "value": "off"},
                                  {"key": "shared.git.promotion", "layer": "project", "value": "merge"},
                                  {"key": "shared.autonomy.merge", "layer": "user", "value": "never"},
                                  {"key": "specs.subjects", "layer": "branch", "value": SUBJECTS})
        self.assertEqual(([], ["branch", "user", "project"]), (errors, [layer.name for layer in found]))
        rows = layers.diff(found[2])
        self.assertEqual([], [row for row in rows if row["op"] not in "+- @"])
        self.assertTrue(any(row["op"] == "+" and "promotion" in row["text"] for row in rows))
        self.assertFalse(self.user.exists())
        for layer in found:
            write_layer(self.path, layer)
        self.assertEqual("off", json.loads(self.project.read_text())["shared"]["ci"]["enforce"])
        self.assertEqual(SUBJECTS, GitBackend(self.clone("reader")).read_config()["subjects"])

    def test_every_error_is_named_and_a_layer_with_no_change_is_left_out(self):
        self.set("shared.ci.enforce", "off", "project")
        found, errors = self.plan({"key": "shared.ci.enforce", "layer": "project", "value": "off"},
                                  {"key": "no.such.key", "layer": "project", "value": 1},
                                  {"key": "shared.worktreeSlots.max", "layer": "local", "value": 0},
                                  {"key": "shared.ci.enforce", "layer": "local", "value": "off"})
        self.assertEqual([], found)
        self.assertEqual([("no.such.key", "cq-config-key-unknown"), ("shared.worktreeSlots.max", "cq-config-value-invalid"),
                          ("shared.ci.enforce", "cq-config-scope-project")], [(e["key"], e["code"]) for e in errors])

    def test_a_layer_that_changed_after_it_was_read_is_refused(self):
        found, _ = self.plan({"key": "shared.ci.enforce", "layer": "project", "value": "off"},
                             {"key": "specs.subjects", "layer": "branch", "value": SUBJECTS})
        self.project.write_text(json.dumps({"backend": "git", "shared": {"language": "en"}}), encoding="utf-8")
        GitBackend(self.clone("other")).update_config(lambda specs: {**specs, "tagCatalog": {"b": "came first"}})
        for layer in found:
            with self.subTest(layer=layer.name), self.assertRaises(layers.Refused) as refused:
                layers.save(self.path, layer)
            self.assertEqual("cq-config-changed", refused.exception.err["code"])
        self.assertNotIn("ci", json.loads(self.project.read_text())["shared"])
        self.assertEqual({"tagCatalog": {"b": "came first"}}, GitBackend(self.clone("reader")).read_config())

    def test_a_private_value_leaving_the_versioned_file_is_not_shown(self):
        self.project.write_text(json.dumps({"shared": {"denylistFile": "/secret/terms.txt"}}, indent=2), encoding="utf-8")
        found, errors = layers.plan(self.path, [{"key": "shared.denylistFile", "layer": "project", "action": "unset"}])
        self.assertEqual([], errors)
        self.assertNotIn("/secret", json.dumps(layers.diff(found[0])))
        self.assertIn("(private)", json.dumps(layers.diff(found[0])))

    def test_a_private_value_staying_in_the_versioned_file_is_not_shown_beside_another_change(self):
        self.project.write_text(json.dumps({"shared": {"denylistFile": "/secret/terms.txt", "ci": {"enforce": "required"}}}, indent=2),
                                encoding="utf-8")
        found, errors = self.plan({"key": "shared.ci.enforce", "layer": "project", "value": "off"})
        self.assertEqual([], errors)
        lines = layers.diff(found[0])
        self.assertNotIn("/secret", json.dumps(lines))
        self.assertEqual(['      "enforce": "required"', '      "enforce": "off"'], [row["text"] for row in lines if row["op"] in "+-"])
        layers.save(self.path, found[0])
        self.assertEqual("/secret/terms.txt", json.loads(self.project.read_text())["shared"]["denylistFile"])


if __name__ == "__main__":
    unittest.main()
