"""The type of a spec (`workItemType`): the catalogue's optional `name` and `classOfService`, the
reserved `epic`, and the `default` entry a new spec is born with."""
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
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs.commands import create as create_mod
from quenching.specs.commands import doctor as doctor_mod
from quenching.specs.commands import fields as fields_mod
from quenching.specs.commands import read as read_mod
from quenching.specs.commands import service as service_mod
from quenching.specs.commands.output import Emitter
from quenching.specs.config import default_type_key, load_config, resolve_type_key
from quenching.specs.service import class_of, rank_key, spec_service

# Names a project might pick: nothing in the code may care what they are called.
TYPES = {
    "melhoria": {"description": "a better way to do it", "default": True},
    "urgencia": {"description": "production is down", "name": "Hotfix",
                 "classOfService": "expedite"},
    "torto": {"description": "a bad class", "classOfService": "soon"},
    "epic": {"description": "the old level", "azure": "Epic"},
}


def write_repo(tmp: str, types: dict = TYPES) -> str:
    os.makedirs(os.path.join(tmp, ".agents"))
    with open(os.path.join(tmp, ".agents", "quenching.json"), "w", encoding="utf-8") as fh:
        json.dump({"backend": "git", "specs": {"workItemTypes": types}}, fh)
    return tmp


def run_verb(func, root: str, **flags) -> tuple[int, dict]:
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": True, "contract": None, **flags})
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
        code = func(args, root, Emitter())
    return code, json.loads(buf.getvalue())


class Repo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = write_repo(tmp.name)
        self.store = MemoryBackend()
        patcher = mock.patch.object(create_mod, "open_backend", lambda _root: (self.store, None))
        patcher.start()
        self.addCleanup(patcher.stop)

    def new(self, type_key=None) -> tuple[int, dict]:
        flags = {k: None for k in ("title", "verification", "subject", "tags", "complexity",
                                   "team", "area", "card")}
        with mock.patch.object(sys, "stdin", io.StringIO("")):
            return run_verb(create_mod.cmd_new, self.root, name="a-spec", type=type_key, **flags)


class TheCatalogue(Repo):
    def test_an_entry_carries_its_label_and_its_class(self):
        types = load_config(self.root)["workItemTypes"]
        self.assertEqual(("Hotfix", "expedite"),
                         (types["urgencia"]["name"], types["urgencia"]["classOfService"]))

    def test_a_class_that_is_none_is_dropped_and_reported(self):
        cfg = load_config(self.root)
        self.assertNotIn("classOfService", cfg["workItemTypes"]["torto"])
        self.assertEqual(["sp-type-class-unknown"], [i["code"] for i in cfg["typeIssues"]])

    def test_epic_reads_but_no_new_write_takes_it(self):
        cfg = load_config(self.root)
        self.assertIn("epic", cfg["workItemTypes"])
        self.assertEqual("sp-type-reserved", resolve_type_key(cfg, "epic")[1]["code"])
        self.assertIsNone(default_type_key(
            {"workItemTypes": {"epic": {"description": "x", "default": True}}}))

    def test_the_doctor_points_at_the_level(self):
        with mock.patch.object(doctor_mod, "_service_findings", lambda *_: []):
            _, payload = run_verb(doctor_mod.cmd_doctor, self.root)
        found = {f["code"]: f["message"] for f in payload["findings"]}
        self.assertIn("level: epic", found["sp-type-epic-reserved"])
        self.assertIn("sp-type-class-unknown", found)


class TheCapture(Repo):
    def test_no_type_takes_the_default_entry(self):
        code, payload = self.new()
        self.assertEqual((0, "melhoria"), (code, payload["workItemType"]))

    def test_a_named_type_wins(self):
        self.assertEqual("urgencia", self.new("urgencia")[1]["workItemType"])

    def test_epic_is_refused(self):
        code, payload = self.new("epic")
        self.assertEqual((2, "sp-type-reserved"), (code, payload["code"]))

class TheEffectiveClass(Repo):
    def service(self, **fm) -> dict:
        info = {"id": 1, "date": "2026-11-01", "frontmatter": fm}
        return spec_service(info, load_config(self.root), "2026-11-29")

    def test_the_type_gives_the_class_of_a_spec_that_declares_none(self):
        got = self.service(workItemType="urgencia")
        self.assertEqual(("expedite", "type"), (got["classOfService"], got["classVia"]))
        policy = load_config(self.root)["classesOfService"]
        self.assertEqual(0, rank_key(got, policy, None, "2026-11-01", 1)[0])

    def test_the_declared_class_wins(self):
        got = self.service(workItemType="urgencia", classOfService="intangible")
        self.assertEqual(("intangible", "declared"), (got["classOfService"], got["classVia"]))

    def test_a_type_with_no_class_or_out_of_the_catalogue_reads_standard(self):
        for kind in ("melhoria", "hotfix", None):
            self.assertEqual(("standard", "default"), class_of(
                {"workItemType": kind}, load_config(self.root)), kind)

class TheVerb(Repo):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(fields_mod, "open_backend", lambda _root: (self.store, None))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.spec = self.new("melhoria")[1]["id"]

    def type_of(self, value=None, clear=False) -> tuple[int, dict]:
        return run_verb(fields_mod.cmd_type, self.root, spec=self.spec, value=value,
                        clear=clear)

    def test_it_reads_sets_and_clears(self):
        self.assertEqual("melhoria", self.type_of()[1]["workItemType"])
        code, payload = self.type_of("urgencia")
        self.assertEqual((0, "urgencia", "melhoria"),
                         (code, payload["workItemType"], payload["previous"]))
        self.assertEqual("urgencia", self.type_of()[1]["workItemType"])
        self.assertIsNone(self.type_of(clear=True)[1]["workItemType"])
        self.assertIsNone(self.type_of()[1]["workItemType"])

    def test_a_value_out_of_the_catalogue_is_refused_and_nothing_changes(self):
        for value, refused in (("hotfix", "sp-type-unknown"), ("epic", "sp-type-reserved")):
            code, payload = self.type_of(value)
            self.assertEqual((2, refused), (code, payload["code"]))
        self.assertEqual("melhoria", self.type_of()[1]["workItemType"])

    def test_a_value_beside_clear_is_refused(self):
        self.assertEqual("sp-scope-conflict", self.type_of("urgencia", clear=True)[1]["code"])

class TheFilters(Repo):
    def setUp(self):
        super().setUp()
        for module in (read_mod, service_mod):
            patcher = mock.patch.object(module, "open_backend",
                                        lambda _root: (self.store, None))
            patcher.start()
            self.addCleanup(patcher.stop)
        claims = mock.patch.object(read_mod.claims, "snapshot", lambda *_, **__: None)
        claims.start()
        self.addCleanup(claims.stop)
        self.kinds = {self.new(kind)[1]["id"]: kind
                      for kind in ("melhoria", "urgencia", "melhoria")}

    def listed(self, **flags) -> dict:
        base = {k: None for k in ("phase", "limit", "offset", "team", "area", "owner",
                                  "assignee", "milestone", "type")}
        return run_verb(read_mod.cmd_list, self.root,
                        **{**base, "lean": False, "full": False, "no_fetch": False, **flags})[1]

    def test_list_keeps_one_type_before_the_page_is_cut(self):
        wanted = sorted(i for i, k in self.kinds.items() if k == "melhoria")
        for shape in ({}, {"full": True}):
            got = self.listed(type="melhoria", limit=1, offset=1, **shape)
            self.assertEqual((2, [wanted[1]], ["melhoria"]),
                             (got["count"], [r["id"] for r in got["specs"]],
                              [r["workItemType"] for r in got["specs"]]), shape)
        self.assertEqual([], self.listed(type="nothing")["specs"])

    def test_rank_keeps_one_type_and_puts_it_in_each_row(self):
        flags = {k: None for k in ("team", "area", "owner", "assignee", "milestone",
                                   "service", "limit")}
        rows = run_verb(service_mod.cmd_rank, self.root, type=None, **flags)[1]["specs"]
        self.assertEqual(("urgencia", "expedite"),
                         (rows[0]["workItemType"], rows[0]["classOfService"]))
        only = run_verb(service_mod.cmd_rank, self.root, type="urgencia", **flags)[1]
        self.assertEqual((1, ["urgencia"]),
                         (only["count"], [r["workItemType"] for r in only["specs"]]))


if __name__ == "__main__":
    unittest.main()
