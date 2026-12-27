"""What leaves when a finding is returned to quenching (spec 3132): seven closed values, checked
again on the way out, and nothing a person or an agent wrote. No store and no git."""

import contextlib
import io
import json
import os
import pathlib
import re
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import _paths  # noqa: F401
from quenching.common import home, leak
from quenching.common.output import USAGE
from quenching.deploy import tree
from quenching.specs import elements
from quenching.specs import finding_return as model
from quenching.specs import findings
from quenching.specs.commands.cli import main

PAYLOAD = pathlib.Path(tree.__file__).resolve().parents[1]
ID, AT = "20261224-3f9a1c2b", "2026-12-24T18:31:07Z"
NOW = datetime(2026, 12, 26, 22, tzinfo=timezone(timedelta(hours=-3)))
VALUES = {"id": ID, "severity": "high", "flow": "specs/execute", "step": "5i",
          "code": "sp-git-stale-write", "defect": "wrong-refusal", "version": "12.2.0"}
PLANTED = ("Projeto Girassol", "/srv/girassol/app.py", "https://girassol.example/x",
           "ana@girassol.example", "she said to skip the review today")
EVERY = " | ".join(PLANTED)
FREE = {"title": EVERY, "effect": EVERY, "recommendation": EVERY, "theme": EVERY,
        "where": [{"path": EVERY, "line": 3}],
        "source": {"stage": "session", "spec": 77, "commit": "9817bd515", "key": EVERY},
        "repro": {"command": EVERY, "output": EVERY},
        "status": {"state": "waiting", "at": AT, "by": EVERY, "agent": True, "answer": EVERY,
                   "question": {"text": EVERY, "options": [EVERY, "no"], "recommended": 1}},
        "history": [{"at": AT, "by": EVERY, "why": EVERY}], "note": EVERY}


def known(code):
    return code == VALUES["code"]


def origin(**about):
    return {**FREE, "id": ID, "severity": "high", "about": {
        **{k: VALUES[k] for k in ("flow", "step", "code", "defect", "version")}, "note": EVERY,
        **about}}


def built(**values):
    return model.build({**VALUES, **values}, NOW, known)


class WhatLeaves(unittest.TestCase):
    def test_the_whole_file_is_made_of_the_seven_values(self):
        taken = model.values_of(origin())
        self.assertEqual(VALUES, taken)
        self.assertEqual({
            "id": ID,
            "title": "wrong-refusal in specs/execute at step 5i with sp-git-stale-write",
            "severity": "high",
            "effect": "quenching refuses what it should accept, for whoever runs specs/execute in "
                      "version 12.2.0",
            "recommendation": "Reproduce it from these values and correct it; the text of the "
                              "finding stayed in the store where it was seen, under the same id",
            "source": {"stage": "return", "spec": None, "commit": None, "key": None},
            "about": {"flow": "specs/execute", "step": "5i", "code": "sp-git-stale-write",
                      "defect": "wrong-refusal", "version": "12.2.0"},
            "status": {"state": "open", "at": "2026-12-27T00:00:00Z", "by": None, "agent": False},
            "history": [],
        }, model.build(taken, NOW, known))

    def test_no_planted_text_is_in_the_file_and_each_is_in_the_origin(self):
        said = elements.render(model.build(model.values_of(origin()), NOW, known))
        for text in PLANTED:
            with self.subTest(text=text):
                self.assertIn(text, elements.render(origin()))
                self.assertNotIn(text, said)
        for hidden in ("9817bd515", "77", AT[11:]):
            self.assertNotIn(hidden, said)

    def test_the_day_is_the_utc_one(self):
        self.assertEqual(26, NOW.day)
        self.assertEqual("2026-12-27T00:00:00Z", built()["status"]["at"])

    def test_a_value_that_is_absent_is_absent_in_the_file(self):
        about = built(step=None, code=None)["about"]
        self.assertEqual({"flow", "defect", "version"}, set(about))

    def test_values_that_say_nothing(self):
        for changed, nothing in (({}, False), ({"step": None}, False), ({"code": None}, False),
                                 ({"step": None, "code": None}, True), ({"defect": "other"}, True)):
            with self.subTest(changed=changed):
                self.assertIs(nothing, model.says_nothing({**VALUES, **changed}))


class RefusedValues(unittest.TestCase):
    def stays(self, field, value):
        with self.assertRaises(model.Stays) as caught:
            built(**{field: value})
        self.assertEqual(field, caught.exception.field)
        self.assertIn(f"`{field}`", str(caught.exception))
        return str(caught.exception)

    def test_free_text_in_each_value_is_refused_by_the_name_of_its_field(self):
        self.assertEqual(set(VALUES), set(model.values_of(origin())))
        for field, good in VALUES.items():
            for text in (*PLANTED, f"{good} {PLANTED[0]}", good + "\n", "\n" + good, "", 7, [good],
                         {"a": good}):
                with self.subTest(field=field, text=text):
                    said = self.stays(field, text)
                    for planted in PLANTED:
                        self.assertNotIn(planted, said)

    def test_a_missing_value_is_refused_but_for_step_and_code(self):
        for field in ("id", "severity", "flow", "defect", "version"):
            with self.subTest(field=field):
                self.stays(field, None)

    def test_a_version_that_is_none(self):
        for version in ("5511987654321.0.0", "12.2.5511987654321", "1234.0.0", "12.2", "12.2.0.1",
                        "12.2.0-rc1", "v12.2.0", "١٢.٢.٠", "１２.2.0", "12.2.0\n"):
            with self.subTest(version=version):
                self.stays("version", version)

    def test_an_id_that_is_no_day_and_no_random_part(self):
        for ident in ("20261324-3f9a1c2b", "20260230-3f9a1c2b", "00000101-3f9a1c2b",
                      "٢٠٢٦١٢٢٤-3f9a1c2b", "20261224-3F9A1C2B", "20261224-3f9a1c2", "20261224",
                      ID + "0", ID + "\n"):
            with self.subTest(ident=ident):
                self.stays("id", ident)

    def test_digits_of_another_alphabet_in_a_step(self):
        self.stays("step", "٥i")

    def test_a_code_this_version_no_longer_has(self):
        self.assertIn("the defect may be gone", self.stays("code", "sp-gone-code"))


class Rules(unittest.TestCase):
    """The built finding against the rules of the registry (`quenching.specs.findings`)."""

    def test_every_defect_and_flow_gives_a_finding_the_registry_would_make(self):
        codes = {code for path in PAYLOAD.rglob("*.py")
                 for code in re.findall(r'"([a-z]{2,12}(?:-[a-z0-9]+){1,8})"',
                                        path.read_text(encoding="utf-8"))}
        longest = max(codes, key=len)
        flows = [f"{pillar}/{name}" for pillar, names in findings.ABOUT_FLOWS.items()
                 for name in names]
        for defect in findings.DEFECTS:
            for flow in (min(flows, key=len), max(flows, key=len)):
                for step, code in ((None, None), ("12ab", longest)):
                    with self.subTest(defect=defect, flow=flow, code=code):
                        item = model.build({**VALUES, "defect": defect, "flow": flow, "step": step,
                                            "code": code}, NOW, codes.__contains__)
                        as_session = findings.new(
                            {**{k: item[k] for k in ("title", "severity", "effect",
                                                     "recommendation", "about")},
                             "stage": "session"}, at=item["status"]["at"], by=None, agent=False)
                        as_session["source"]["stage"] = "return"
                        self.assertEqual(item, {"id": ID, **as_session})
                        self.assertTrue(findings.readable(
                            {**item, "source": {**item["source"], "stage": "session"}}, False))

    def test_finding_new_refuses_the_stage_of_a_return(self):
        self.assertNotIn(model.STAGE, findings.STAGES)
        said = io.StringIO()
        with contextlib.redirect_stderr(said), self.assertRaises(SystemExit) as caught:
            main(["finding-new", "--title", "a title", "--severity", "low", "--effect", "an effect",
                  "--recommendation", "a fix", "--stage", model.STAGE])
        self.assertEqual(USAGE, caught.exception.code)
        self.assertIn("argument --stage: invalid choice: 'return'", said.getvalue())


class LeakGate(unittest.TestCase):
    """The gate of the repository the finding was seen in, its own denylist included."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="quenching-return-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "origin"
        (self.root / ".git").mkdir(parents=True)
        (self.root / ".agents").mkdir()
        self.terms = self.tmp / "terms.txt"
        patcher = mock.patch.dict(os.environ, {"HOME": str(self.tmp / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(leak.DENYLIST_ENV, None)

    def declare(self):
        (self.root / ".agents" / "quenching.local.json").write_text(
            json.dumps({"shared": {"denylistFile": str(self.terms)}}), encoding="utf-8")

    def test_a_clean_finding_comes_back_as_the_bytes_of_its_file(self):
        self.assertEqual(elements.render(built()), model.cleared(built(), str(self.root)))

    def test_the_denylist_of_the_origin_refuses_without_the_term(self):
        self.terms.write_text("stale-write\n", encoding="utf-8")
        self.declare()
        with self.assertRaises(model.Stays) as caught:
            model.cleared(built(), str(self.root))
        self.assertIn("[denylist:1]", str(caught.exception))
        self.assertNotIn("stale-write", str(caught.exception))

    def test_a_denylist_that_cannot_be_read_refuses(self):
        self.declare()
        for text in (None, "[\n", ""):
            with self.subTest(text=text):
                if text is not None:
                    self.terms.write_text(text, encoding="utf-8")
                with self.assertRaises(leak.DenylistRefused):
                    model.cleared(built(), str(self.root))

    def test_a_text_the_gate_would_rewrite_stays(self):
        item = {**built(), "title": f"{self.tmp / 'home'}/x"}
        with self.assertRaises(model.Stays):
            model.cleared(item, str(self.root))


class Address(unittest.TestCase):
    def test_the_address_is_one_constant_that_the_deploy_reads(self):
        self.assertEqual("holetz/quenching", home.REPOSITORY)
        for shim in tree._uvx_shim("1.2.3"):
            self.assertIn(b'"git+https://github.com/holetz/quenching@1.2.3#subdirectory=quenching"',
                          shim)
        holders = [path.relative_to(PAYLOAD).as_posix() for path in PAYLOAD.rglob("*.py")
                   if home.REPOSITORY in path.read_text(encoding="utf-8")]
        self.assertEqual(["common/home.py"], holders)


if __name__ == "__main__":
    unittest.main()
