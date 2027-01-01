"""`quenching.config.guide`: each registered key has one place, its words in both languages and an editor that fits its
type, and a structured value is judged by the shape of that editor (spec 3250)."""
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.config import guide
from quenching.config.schema import LAYERS_OF, REGISTRY, SCOPES, layers_of, validate
from quenching.deploy.cli import DISPATCH_MIN_TIMEOUT

LAYOUT = guide.layout()
WORDS = {code: guide.words(code) for code in guide.LANGUAGES}


def placed() -> list[str]:
    return [key for section in LAYOUT["sections"] for part in section["parts"] for key in part["keys"]]


class EveryKeyHasItsPlace(unittest.TestCase):
    def test_each_key_is_in_one_part_of_one_section_and_no_other_is(self):
        self.assertEqual(sorted(REGISTRY), sorted(placed()))
        self.assertEqual(set(REGISTRY), set(LAYOUT["keys"]))

    def test_each_section_is_in_a_group_and_no_id_repeats(self):
        ids = [section["id"] for section in LAYOUT["sections"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(LAYOUT["groups"], list(dict.fromkeys(section["group"] for section in LAYOUT["sections"])))

    def test_both_languages_say_the_same_things(self):
        for code, words in WORDS.items():
            with self.subTest(language=code):
                self.assertEqual(LAYOUT["groups"], list(words["groups"]))
                self.assertEqual({s["id"]: [p["id"] for p in s["parts"]] for s in LAYOUT["sections"]},
                                 {name: list(s["parts"]) for name, s in words["sections"].items()})
                self.assertEqual(set(REGISTRY), set(words["keys"]))
        pt, en = (WORDS[code]["keys"] for code in ("pt-BR", "en"))
        for key in REGISTRY:
            with self.subTest(key=key):
                self.assertEqual(set(pt[key]), set(en[key]))
                self.assertTrue(pt[key]["title"].strip() and pt[key]["text"].strip())
                self.assertTrue(en[key]["title"].strip() and en[key]["text"].strip())
                for named in ("options", "fields"):
                    self.assertEqual(list(pt[key].get(named, {})), list(en[key].get(named, {})))

    def test_a_language_the_guide_does_not_speak_answers_in_portuguese(self):
        self.assertIs(guide.words("fr"), guide.words("pt-BR"))


class TheEditorFitsTheKey(unittest.TestCase):
    def test_each_option_and_each_field_has_words(self):
        for key, entry in REGISTRY.items():
            said, spec = WORDS["en"]["keys"][key], LAYOUT["keys"][key]
            editor = spec.get("editor", {})
            with self.subTest(key=key):
                if entry["type"] == "enum":
                    self.assertEqual(sorted(entry["choices"]), sorted(said["options"]))
                self.assertEqual(editor.get("options", []), list(said["options"]) if editor.get("options") else [])
                self.assertEqual([f["id"] for f in editor.get("fields", [])], list(said.get("fields", {})))
                self.assertEqual(entry["type"] == "object", editor.get("kind") in ("rows", "fields") or "wrap" in editor)
                for field in editor.get("fields", []):
                    self.assertIn(field["kind"], guide.KINDS)
                    self.assertEqual(field["kind"] in ("choice", "choices"), "options" in field)

    def test_the_layers_of_a_key_come_from_its_scope(self):
        self.assertEqual(set(SCOPES), set(LAYERS_OF))
        self.assertEqual(("user", "project", "local"), layers_of("shared.worktreeSlots.max"))
        self.assertEqual(("user", "local", "project"), layers_of("shared.autonomy.merge"))
        self.assertEqual(("user", "local"), layers_of("shared.denylistFile"))
        self.assertEqual(("user",), layers_of("specs.credential.postgres.host"))
        self.assertEqual(("project",), layers_of("shared.ci.enforce"))
        self.assertEqual(("project", "branch"), layers_of("specs.subjects"))
        self.assertEqual(("project",), layers_of("specs.release.run"))
        self.assertEqual(("user", "project"), layers_of("shared.gitIdentity.allowedEmails"))

    def test_the_least_timeout_of_the_dispatcher_is_the_one_the_deploy_takes(self):
        self.assertEqual(DISPATCH_MIN_TIMEOUT, REGISTRY["shared.dispatch.timeout"]["minimum"])


class AStructuredValueIsJudgedByItsShape(unittest.TestCase):
    def fits(self, key, value):
        self.assertEqual((value, None), validate(key, value))

    def misfit(self, key, value, *said):
        why = validate(key, value)[1]
        self.assertIsNotNone(why, value)
        for word in (key, *said):
            self.assertIn(word, why)

    def test_named_rows(self):
        self.fits("specs.subjects", {"core": {"name": "Core", "description": "the library", "tags": ["a"]}})
        self.misfit("specs.subjects", {"core": {"name": "Core"}}, "core", "description")
        self.misfit("specs.subjects", {"core": {"name": " ", "description": "d"}}, "name", "empty")
        self.misfit("specs.subjects", {"core": {"name": "C", "description": "d", "tags": "a"}}, "tags", "list")
        self.misfit("specs.subjects", [], "object")
        self.misfit("specs.subjects", {" ": {}}, "no name")
        self.fits("specs.tagCatalog", {"a": "what it means"})
        self.misfit("specs.tagCatalog", {"a": ""}, "a", "empty")

    def test_a_list_of_rows(self):
        self.fits("specs.people", [{"id": "ana", "name": "Ana", "handles": {"github": "ana"}, "roles": ["po"]}])
        self.misfit("specs.people", [{"id": "ana", "name": "Ana", "handles": {"github": 3}}], "handles.github")
        self.misfit("specs.people", [{"id": "ana", "name": "Ana", "handles": "ana"}], "handles")
        self.misfit("specs.people", [{"id": "a", "name": "A"}, {"id": "a", "name": "B"}], "repeats")
        self.misfit("specs.people", {"id": "ana"}, "list")
        self.misfit("specs.people", ["ana"], "object")
        self.misfit("specs.milestones", [{"id": "r1", "name": "R1", "due": "soon"}], "due", "date")

    def test_a_weekly_load_is_a_number_above_zero_and_up_to_a_week(self):
        for value in (0.5, 30, 168):
            self.fits("specs.weeklyHours", value)
        for value in (0, -1, 169, "30", True):
            self.misfit("specs.weeklyHours", value)
        self.fits("specs.people", [{"id": "ana", "name": "Ana", "weeklyHours": 20}])
        self.misfit("specs.people", [{"id": "ana", "name": "Ana", "weeklyHours": "20"}], "weeklyHours")

    def test_a_wrapped_list_and_rows_under_an_event(self):
        self.fits("shared.git.hotfix", {"preflight": [{"paths": ["jobs/**"], "run": "make check"}]})
        self.misfit("shared.git.hotfix", [{"paths": ["jobs/**"], "run": "make check"}], "preflight")
        self.fits("shared.profiles", {"installed": ["git", "specs"]})
        self.misfit("shared.profiles", {"installed": "git"}, "installed", "list")
        self.fits("shared.hooks", {"after_task": [{"command": "/review", "optional": True}]})
        self.misfit("shared.hooks", {"after_task": [{"optional": True}]}, "command")
        self.misfit("shared.hooks", {"after_task": {"command": "/review"}}, "event")

    def test_a_choice_outside_the_options_and_a_part_the_reader_needs(self):
        self.misfit("shared.profiles", {"installed": ["bogus"]}, "installed", "bogus")
        self.misfit("specs.people", [{"id": "a", "name": "A", "roles": ["boss"]}], "roles", "boss")
        self.fits("specs.rolePolicy", {"actions": {"approve": []}})
        self.fits("specs.release.cadence", {"days": 14, "anchor": "2026-01-05"})
        self.misfit("specs.release.cadence", {"days": 1.5, "anchor": "2026-01-05"}, "days", "whole")
        self.misfit("specs.release.cadence", {"days": 14}, "anchor")
        self.misfit("shared.dispatch.bodies", [{"path": "a.py", "event": "Stop"}], "matcher")

    def test_an_item_with_more_than_its_text_is_kept_where_the_reader_takes_it(self):
        self.fits("specs.milestones", [{"id": "r1", "name": "R1", "doneWhen": ["a, b", {"text": "c", "done": True}]}])

    def test_fields(self):
        self.fits("specs.classesOfService", {"fixed-date": {"leadDays": 7}})
        self.misfit("specs.classesOfService", {"fixed-date": {"leadDays": "7"}}, "fixed-date.leadDays", "number")
        self.misfit("specs.flow", {"cycleStart": "never"}, "cycleStart", "commitment")
        self.misfit("specs.flow", 3, "object")
        self.fits("proof.cost", {"workers": 4})
        self.fits("proof.cost", {"workers": "auto"})

    def test_a_field_the_shape_does_not_know_is_kept(self):
        self.fits("specs.people", [{"id": "ana", "name": "Ana", "note": {"any": 1}}])
        self.fits("specs.flow", {"minSamples": 5, "later": True})


if __name__ == "__main__":
    unittest.main()
