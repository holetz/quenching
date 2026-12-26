"""The age of a spec on the integration branch and the release cadence (spec 2700): the
`integrationDecision` record, `specs.release.maxAgeDays` and `cadence`, and the alert they feed in
`cq specs flow`, `context` and `doctor`."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import
from test_specs_git_backend import GitStoreFixture
from quenching.specs import backends as backends_mod
from quenching.specs import forecast as fc
from quenching.specs import iterations
from quenching.specs.activity import RECORD_KEYS
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import context as context_cmd
from quenching.specs.commands import doctor as doctor_cmd
from quenching.specs.commands import fields as fields_module
from quenching.specs.commands import forecast as forecast_cmd
from quenching.specs.commands.output import Emitter
from quenching.specs.mcp import FREE_RECORDS
from quenching.specs.schema import DEFAULT_SCHEMA
from quenching.specs.selective import (CODE_INVALID, load_release_calendar,
                                       load_release_stages, load_release_test_config,
                                       load_release_window, load_vulnerability_policy,
                                       resolve_cadence, resolve_max_age)

SHIPPED = pathlib.Path(__file__).resolve().parents[1] / "assets" / "specs" / "schema.json"


class TheRecord(unittest.TestCase):
    def setUp(self):
        self.backend = MemoryBackend()
        self.backend.create_spec("archive", "---\ntitle: one\ndate: 2026-10-01\noutcome: done\n"
                                            "---\n\n# one\n\n## Problem\n\nx\n")
        self.spec_id = max(self.backend.docs)

    def record(self, *pairs: str) -> tuple[int, dict]:
        args = argparse.Namespace(json=True, spec=self.spec_id, name="integrationDecision",
                                  set=list(pairs), supersede=None, override=None)
        buf = io.StringIO()
        with mock.patch.object(fields_module, "open_backend", return_value=(self.backend, {})), \
                contextlib.redirect_stdout(buf):
            code = fields_module.cmd_record(args, ".", Emitter())
        return code, json.loads(buf.getvalue())

    def test_declared_alike_in_both_schemas_free_and_in_the_feed(self):
        rec = DEFAULT_SCHEMA["frontmatter"]["records"]["integrationDecision"]
        shipped = json.loads(SHIPPED.read_text(encoding="utf-8"))["frontmatter"]
        self.assertEqual(rec, {k: v for k, v in shipped["records"]["integrationDecision"].items()
                               if k != "why"})
        self.assertEqual(["decision", "until", "by", "date"], rec["fields"])
        self.assertFalse(rec["writeOnce"])
        for names in (shipped["optional"], DEFAULT_SCHEMA["frontmatter"]["optional"],
                      FREE_RECORDS, RECORD_KEYS):
            self.assertIn("integrationDecision", names)

    def test_stamped_on_an_archived_spec_and_rewritten(self):
        code, _ = self.record("decision=defer", "until=2026-12-30", "by=human", "date=2026-12-01")
        self.assertEqual(0, code)
        code, obj = self.record("decision=include", "date=2026-12-02")
        self.assertEqual((0, "include"), (code, obj["value"]["decision"]))

    def test_a_deferral_needs_a_real_date_and_the_other_decisions_drop_it(self):
        for pairs in (["decision=defer"], ["decision=defer", "until=2026-02-30"]):
            code, obj = self.record(*pairs)
            self.assertEqual((2, "sp-integration-decision-until"), (code, obj["code"]))
        self.assertEqual(0, self.record("decision=defer", "until=2026-12-30")[0])
        self.assertNotIn("until", self.record("decision=revert")[1]["value"])

    def test_an_unknown_decision_refuses(self):
        code, obj = self.record("decision=forget")
        self.assertEqual((2, "sp-invalid-record-value"), (code, obj["code"]))


def write_repo(case: unittest.TestCase, release) -> str:
    tmp = tempfile.TemporaryDirectory()
    case.addCleanup(tmp.cleanup)
    folder = pathlib.Path(tmp.name, ".agents")
    folder.mkdir()
    specs = {} if release is None else {"release": release}
    (folder / "quenching.json").write_text(json.dumps({"backend": "git", "specs": specs}),
                                           encoding="utf-8")
    return tmp.name


class TheCalendarKeys(unittest.TestCase):
    def test_a_declared_calendar_resolves_and_an_absent_one_is_none(self):
        cadence = {"days": 14, "anchor": "2026-12-01"}
        root = write_repo(self, {"maxAgeDays": 45, "cadence": cadence})
        self.assertEqual(({"maxAgeDays": 45, "cadence": cadence}, {}), load_release_calendar(root))
        for release in (None, {"testIndex": "t/{id}.txt"}):
            self.assertEqual(({"maxAgeDays": None, "cadence": None}, {}),
                             load_release_calendar(write_repo(self, release)))

    def test_every_bad_shape_refuses(self):
        good = {"days": 14, "anchor": "2026-12-01"}
        cases = [(resolve_max_age, raw) for raw in (0, -1, 1.5, True, "45", {})]
        cases += [(resolve_cadence, raw) for raw in (
            14, {}, {"days": 14}, {**good, "days": 0}, {**good, "days": True},
            {**good, "anchor": "2026-02-30"}, {**good, "anchor": "01/12/2026"},
            {**good, "until": "2027-01-01"})]
        for resolve, raw in cases:
            with self.subTest(resolve=resolve.__name__, raw=raw):
                value, error = resolve(raw)
                self.assertEqual((None, CODE_INVALID, 2), (value, error["code"], error["exit"]))
        self.assertEqual(CODE_INVALID, load_release_calendar(write_repo(self, []))[1]["code"])

    def test_no_reader_takes_an_unreadable_configuration_for_an_undeclared_one(self):
        """Defect 3 of spec 3093: a trailing comma, or `"specs": []`, turned the block off."""
        root = write_repo(self, None)
        path = pathlib.Path(root, ".agents", "quenching.json")
        for text in ('{"specs": {"release": {"blockVulnerabilityFrom": "low"},}}', "[]", "",
                     '{"specs": []}', '{"specs": null}'):
            path.write_text(text, encoding="utf-8")
            for read in (load_vulnerability_policy, load_release_calendar, load_release_window,
                         load_release_test_config, load_release_stages):
                with self.subTest(text=text, read=read.__name__):
                    value, error = read(root)
                    self.assertEqual((None, CODE_INVALID, 2),
                                     (value, error.get("code"), error.get("exit")))
        path.unlink()
        self.assertEqual((None, {}), load_vulnerability_policy(root))

    def test_a_release_key_declared_twice_is_refused(self):
        """Spec 3093: the reader keeps the last one, so the policy went off in silence."""
        root = write_repo(self, None)
        path = pathlib.Path(root, ".agents", "quenching.json")
        policy = '"release": {"blockVulnerabilityFrom": "low"}'
        for text in (f'{{"specs": {{{policy}}}, "specs": {{}}}}',
                     f'{{"specs": {{{policy}, "release": {{}}}}}}',
                     '{"specs": {"release": {"blockVulnerabilityFrom": "low", '
                     '"blockVulnerabilityFrom": null}}}',
                     '{"specs": {"release": {"window": {"open": "a", "open": "b"}}}}'):
            path.write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                value, error = load_vulnerability_policy(root)
                self.assertEqual((None, CODE_INVALID, 2),
                                 (value, error.get("code"), error.get("exit")))
        path.write_text(f'{{"specs": {{{policy}, "releaseNotes": 1, "releaseNotes": 2}}, '
                        '"shared": {}, "shared": {}}', encoding="utf-8")
        self.assertEqual(("low", {}), load_vulnerability_policy(root))

    def test_a_policy_that_was_emptied_or_misspelled_is_not_an_undeclared_one(self):
        """Spec 3098: each of these left the block off with no word."""
        root = write_repo(self, None)
        path = pathlib.Path(root, ".agents", "quenching.json")
        for specs, said in (
                ({"release": None}, "`specs.release` is null"),
                ({"release": {"blockVulnerabilityFrom": None}}, "must be one of"),
                ({"release": {"blockVulnerabiltyFrom": "low"}}, "is read by nothing"),
                ({"release": {"block_vulnerability_from": "low"}}, "is read by nothing"),
                ({"relase": {"blockVulnerabilityFrom": "low"}}, "`specs.relase.blockVulnerabilityFrom`")):
            with self.subTest(specs=specs):
                path.write_text(json.dumps({"specs": specs}), encoding="utf-8")
                value, error = load_vulnerability_policy(root)
                self.assertEqual((None, CODE_INVALID, 2),
                                 (value, error.get("code"), error.get("exit")))
                self.assertIn(said, error["message"])
        for specs in ({}, {"release": {}}, {"release": {"maxAgeDay": 3, "window": None}}):
            with self.subTest(specs=specs):
                path.write_text(json.dumps({"specs": specs}), encoding="utf-8")
                self.assertEqual((None, {}), load_vulnerability_policy(root))
        path.write_text('{"specs": {"release": null}}', encoding="utf-8")
        self.assertEqual({}, load_release_calendar(root)[1], "only the reader of the policy refuses")

    def test_a_leftover_file_does_not_hide_the_policy(self):
        """Spec 3098: `.claude/quenching.json` is the one read while it exists, even with `{}`."""
        root = write_repo(self, {"blockVulnerabilityFrom": "low"})
        legacy = pathlib.Path(root, ".claude", "quenching.json")
        legacy.parent.mkdir()
        legacy.write_text("{}", encoding="utf-8")
        value, error = load_vulnerability_policy(root)
        self.assertEqual((None, CODE_INVALID), (value, error.get("code")))
        self.assertIn(".claude", error["message"])
        legacy.write_text('{"specs": {"release": {"blockVulnerabilityFrom": "high"}}}', encoding="utf-8")
        self.assertEqual(("high", {}), load_vulnerability_policy(root))
        legacy.write_text("{}", encoding="utf-8")
        pathlib.Path(root, ".agents", "quenching.json").write_text("{}", encoding="utf-8")
        self.assertEqual((None, {}), load_vulnerability_policy(root))

    def test_a_leftover_file_hides_no_policy_however_it_is_written(self):
        """Spec 3098: only the exact text of the key was searched in the file the leftover hides."""
        root = write_repo(self, None)
        pathlib.Path(root, ".git").mkdir()
        home, legacy = (pathlib.Path(root, name, "quenching.json") for name in (".agents", ".claude"))
        legacy.parent.mkdir()
        legacy.write_text("{}", encoding="utf-8")

        def refused():
            value, error = load_vulnerability_policy(root)
            self.assertEqual((None, CODE_INVALID), (value, error.get("code")))
            self.assertIn(".claude", error["message"])
        for text in ('{"specs": {"release": {"blockVulnerabiltyFrom": "low"}}}',
                     '{"specs": {"release": {"\\u0062lockVulnerabilityFrom": "low"}}}',
                     '{"specs": {"release": {"\\u0062lockVulnerabilityFrom": "low"}, "release": {}}}',
                     '{"specs": {"release": null}}', "{"):
            with self.subTest(text=text):
                home.write_text(text, encoding="utf-8")
                refused()
        home.write_text('{"specs": {"release": {}, "release": {}}}', encoding="utf-8")
        self.assertEqual((None, {}), load_vulnerability_policy(root))
        if os.name != "nt":     # a symbolic link needs a privilege on Windows
            home.unlink()
            home.parent.rmdir()
            self.assertEqual((None, {}), load_vulnerability_policy(root))
            home.parent.symlink_to("gone")
            with self.subTest("the folder is a broken link"):
                refused()
            legacy.unlink()
            with self.subTest("the folder is a broken link and there is no leftover"):
                self.assertIn("cannot be read", load_vulnerability_policy(root)[1].get("message", ""))

    def test_something_in_the_place_of_the_file_is_not_an_absent_file(self):
        """Spec 3098: a directory, or a broken link, read as a repository with no policy."""
        root = write_repo(self, None)
        path = pathlib.Path(root, ".agents", "quenching.json")
        pathlib.Path(root, ".git").mkdir()     # with no file to find, the repository is its top
        path.unlink()
        path.mkdir()
        makes = [("directory", None)]
        if os.name != "nt":     # a symbolic link needs a privilege on Windows
            makes.append(("broken link", lambda: path.symlink_to(path.parent / "gone.json")))
        for name, make in makes:
            with self.subTest(name):
                if make:
                    path.rmdir()
                    make()
                value, error = load_vulnerability_policy(root)
                self.assertEqual((None, CODE_INVALID, 2),
                                 (value, error.get("code"), error.get("exit")))
                self.assertIn("cannot be read", error["message"])

    def test_each_reader_judges_its_own_keys(self):
        root = write_repo(self, {"maxAgeDays": 0, "testIndex": "t/{id}.txt"})
        self.assertEqual({}, load_release_test_config(root)[1])
        self.assertEqual(CODE_INVALID, load_release_calendar(root)[1]["code"])


TODAY = "2026-12-22"


def shipped(title: str, waited: int, *, released: str | None = None,
            decision: str | None = None, team: str = "core") -> str:
    """A spec done `waited` days before `TODAY`, so on the integration branch since then."""
    lines = [f"title: {title}", "date: 2026-09-01", "outcome: done", f"team: {team}",
             f"reviewed: {{date: {fc.add_days(TODAY, -waited)}}}"]
    lines += [f"released: {{date: {released}}}"] if released else []
    lines += [f"integrationDecision: {{{decision}}}"] if decision else []
    return "---\n" + "\n".join(lines) + f"\n---\n\n# {title}\n\n## Problem\n\nx\n"


class TheAlert(unittest.TestCase):
    """A store whose first `released` is 80 days old, so the age rule counts every spec below."""

    RELEASED = "2026-12-05"
    DOCS = (("base", 90, {"released": "2026-10-03"}),
            ("last", 60, {"released": RELEASED}),
            ("old", 50, {}),
            ("edge", 45, {}),
            ("kept", 51, {"decision": "decision: include, date: 2026-12-20"}),
            ("undone", 52, {"decision": "decision: revert, date: 2026-12-20"}),
            ("later", 53, {"decision": "decision: defer, until: 2026-12-23"}),
            ("lastday", 54, {"decision": "decision: defer, until: 2026-12-22"}),
            ("expired", 55, {"decision": "decision: defer, until: 2026-12-21"}))

    def setUp(self):
        self.backend = MemoryBackend()
        for title, waited, extra in self.DOCS:
            self.backend.create_spec("archive", shipped(title, waited, **extra))
        for patcher in (mock.patch.object(forecast_cmd, "open_backend",
                                          return_value=(self.backend, None)),
                        mock.patch.object(iterations, "today", return_value=TODAY)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def flow(self, release, as_json: bool = True, team: str | None = None):
        args = argparse.Namespace(json=as_json, contract=None, team=team, area=None)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = forecast_cmd.cmd_flow(args, write_repo(self, release), Emitter())
        return code, (json.loads(buf.getvalue()) if as_json else buf.getvalue())

    def test_the_specs_past_the_max_age_come_out_unless_reverted_or_deferred(self):
        code, obj = self.flow({"maxAgeDays": 45})
        over = obj["production"]["overAge"]
        self.assertEqual((0, 45, 3), (code, over["maxAgeDays"], over["count"]))
        self.assertEqual([("expired", 55, "defer"), ("kept", 51, "include"), ("old", 50, None)],
                         [(r["title"], r["waitDays"], r["decision"]) for r in over["specs"]])
        self.assertNotIn("nextRelease", obj["production"])

    def test_nothing_declared_changes_nothing(self):
        plain = self.flow(None)[1]
        self.assertEqual({"leadTime", "firstReleased", "unreleased", "awaiting"},
                         set(plain["production"]))
        self.assertEqual(plain, self.flow({"testIndex": "t/{id}.txt"})[1])

    def test_the_cadence_gives_the_next_date_and_whether_one_is_owed(self):
        for anchor, days, expected in (
                ("2026-12-01", 14, ("2026-12-29", True)),    # 12-15 is after the last release
                ("2026-12-01", 30, ("2026-12-31", False)),   # 12-01 is before it
                ("2026-12-05", 30, ("2027-01-04", False)),   # released on the date itself
                ("2026-12-08", 14, ("2026-12-22", True)),    # today is a date
                ("2027-01-10", 14, ("2027-01-10", False))):  # not started
            with self.subTest(anchor=anchor, days=days):
                prod = self.flow({"cadence": {"days": days, "anchor": anchor}})[1]["production"]
                self.assertEqual(expected, (prod["nextRelease"], prod["releaseDue"]))
                self.assertNotIn("overAge", prod)

    def test_the_cadence_reads_the_whole_store_and_the_age_the_scope(self):
        self.backend.create_spec("archive", shipped("docs one", 70, team="docs",
                                                    released="2026-12-21"))
        prod = self.flow({"maxAgeDays": 45, "cadence": {"days": 14, "anchor": "2026-12-01"}},
                         team="core")[1]["production"]
        self.assertEqual((False, 3), (prod["releaseDue"], prod["overAge"]["count"]))

    def test_a_scope_with_nothing_released_still_alerts(self):
        self.backend.create_spec("archive", shipped("docs old", 70, team="docs"))
        prod = self.flow({"maxAgeDays": 45}, team="docs")[1]["production"]
        self.assertEqual(["docs old"], [r["title"] for r in prod["overAge"]["specs"]])

    def test_the_text_says_what_is_missing(self):
        text = self.flow({"maxAgeDays": 45, "cadence": {"days": 14, "anchor": "2026-12-01"}},
                         as_json=False)[1]
        self.assertIn("over age on integration: 3 past 45d without `released`", text)
        self.assertIn("undecided: include, revert or defer", text)
        self.assertIn("include (2026-12-20)", text)
        self.assertIn("next release: 2026-12-29 — due", text)

    def test_a_bad_shape_refuses(self):
        code, obj = self.flow({"maxAgeDays": "45"})
        self.assertEqual((2, CODE_INVALID), (code, obj["code"]))


class OverAGitStore(GitStoreFixture):
    def test_the_alert_reaches_flow_context_and_doctor(self):
        """The three places of D2, off one real store: a bare remote and a clone."""
        root = self.clone("a")
        store = GitBackend(root)
        for title, waited, extra in TheAlert.DOCS:
            store.create_spec("archive", shipped(title, waited, **extra))
        # A write opens the shared backend of the repository, whose tip is memoized for a second.
        backends_mod._BACKEND_CACHE.clear()
        pathlib.Path(root, ".agents").mkdir()
        pathlib.Path(root, ".agents", "quenching.json").write_text(json.dumps(
            {"backend": "git", "specs": {"release": {
                "maxAgeDays": 45, "cadence": {"days": 14, "anchor": "2026-12-01"}}}}),
            encoding="utf-8")

        def run(func, **flags) -> dict:
            buf = io.StringIO()
            args = argparse.Namespace(**{"json": True, "contract": None, "team": None,
                                         "area": None, **flags})
            with mock.patch.object(iterations, "today", return_value=TODAY), \
                    contextlib.redirect_stdout(buf):
                self.assertEqual(0, func(args, root, Emitter()), buf.getvalue())
            return json.loads(buf.getvalue())

        ids = [r["id"] for r in run(forecast_cmd.cmd_flow)["production"]["overAge"]["specs"]]
        self.assertEqual(3, len(ids))
        risks = run(context_cmd.cmd_context, person=None, budget=None, seed=1, trials=50)["risks"]
        self.assertEqual((ids, True), ([r["id"] for r in risks["overAge"]["items"]],
                                       risks["releaseDue"]))
        found = [f for f in run(doctor_cmd.cmd_doctor)["findings"]
                 if f["code"] == "sp-integration-over-age"]
        self.assertEqual([str(i) for i in ids], [f["path"] for f in found])


if __name__ == "__main__":
    unittest.main()
