"""A creation on Azure Boards that fails after the item may exist: the refusal names it, and the
command it prints, taken from the message and executed, finishes that item and makes no other."""
import json
import os
import pathlib
import re
import shlex
import stat
import subprocess
import sys
import unittest
from unittest import mock

import _fake_az
from _azure_case import TAG, AzureCase
from quenching.specs import sync
from quenching.specs.backends.azure import AZ_DESCRIPTION_MAX

PROBLEM = "## Problem\n\nO texto que não pode se perder.\n"
NEW = ("new", "Alpha", "--tags", "um, dois")
CQ = pathlib.Path(__file__).resolve().parents[1] / "assets" / "bin" / "cq"


class CreateCase(AzureCase):
    def printed(self, payload) -> list[str]:
        """The command the MESSAGE prints, as the arguments after `cq specs`."""
        commands = re.findall(r"`cq specs (new --resume [^`]+)`", payload["message"])
        self.assertEqual(1, len(set(commands)), payload["message"])
        self.assertEqual(f"cq specs {commands[0]}", payload["resume"])
        return shlex.split(commands[0])

    def journal(self) -> list[pathlib.Path]:
        return list((self.tmp / "cache").glob("quenching/azure-create/*/*.json"))

    def assertFinished(self, number=101, title="Alpha"):
        board = self.read_board()
        self.assertEqual([str(number)], list(board["items"]))
        self.assertEqual(1, board["creates"])
        fields = board["items"][str(number)]["fields"]
        self.assertEqual({TAG, "um", "dois"}, set(fields["System.Tags"].split("; ")))
        self.assertIn("O texto que não pode se perder.", fields["System.Description"])
        self.assertNotIn("--resume", fields["System.Description"])
        code, listed = self.specs("list", "--full")
        self.assertEqual(0, code)
        self.assertEqual([(number, title)], [(s["id"], s["title"]) for s in listed["specs"]])
        self.assertEqual([], self.journal())


class TheRefusalFinishesWhatItNames(CreateCase):
    def test_every_failure_of_the_patch_names_the_item_and_its_command_finishes_it(self):
        for fault in ("429", "503", "empty", "garbage", "timeout", "timeout-before"):
            with self.subTest(fault=fault):
                self.board(patch=[fault])
                code, refusal = self.specs(*NEW, stdin=PROBLEM)
                self.assertEqual(2, code)
                self.assertIn("ALREADY created", refusal["message"])
                self.assertNotIn("nothing was written", refusal["message"])
                self.assertEqual(101, refusal["item"])
                self.assertTrue(refusal["url"].endswith("/_workitems/edit/101"))
                self.assertIn(refusal["url"], refusal["message"])
                command = self.printed(refusal)
                self.assertEqual(["new", "--resume", "101"], command)
                code, done = self.specs(*command)
                self.assertEqual((0, 101), (code, done.get("id")), done)
                self.assertFinished()

    def test_a_create_whose_answer_is_lost_is_found_by_its_token(self):
        for fault in ("empty", "garbage", "timeout"):
            with self.subTest(fault=fault):
                self.board(create=[fault])
                code, refusal = self.specs(*NEW, stdin=PROBLEM)
                self.assertEqual(2, code)
                self.assertIn("MAY already exist", refusal["message"])
                self.assertNotIn("nothing was written", refusal["message"])
                code, done = self.specs(*self.printed(refusal))
                self.assertEqual((0, 101), (code, done.get("id")), done)
                self.assertFinished()

    def test_a_title_changed_on_the_board_does_not_hide_the_item(self):
        self.board(create=["timeout"])
        _, refusal = self.specs(*NEW, stdin=PROBLEM)
        self.edit(101, System_Title="Outro")
        self.assertEqual(0, self.specs(*self.printed(refusal))[0])
        self.assertFinished(title="Outro")

    def test_a_lost_create_that_made_nothing_is_created_once(self):
        for fault in ("timeout-before", "503"):
            with self.subTest(fault=fault):
                self.board(create=[fault])
                code, refusal = self.specs(*NEW, stdin=PROBLEM)
                self.assertEqual((2, {}), (code, self.read_board()["items"]))
                self.assertEqual(0, self.specs(*self.printed(refusal))[0])
                self.assertFinished()

    def test_a_resume_that_fails_prints_the_command_again_and_it_still_finishes(self):
        self.board(create=["timeout"], patch=["429", "timeout"])
        _, refusal = self.specs(*NEW, stdin=PROBLEM)
        for _ in range(2):
            code, refusal = self.specs(*self.printed(refusal))
            self.assertEqual(2, code)
            self.assertIn("ALREADY created", refusal["message"])
        self.assertEqual(0, self.specs(*self.printed(refusal))[0])
        self.assertFinished()

    def test_running_the_command_twice_changes_nothing(self):
        self.board(patch=["429"])
        command = self.printed(self.specs(*NEW, stdin=PROBLEM)[1])
        self.specs(*command)
        before = self.item(101)
        self.assertEqual((0, 101), (lambda r: (r[0], r[1]["id"]))(self.specs(*command)))
        self.assertEqual(before, self.item(101))
        self.assertFinished()

    def test_the_resumed_item_carries_assignee_dates_column_parent_and_predecessors(self):
        self.configure(team="Team", boardColumn="Doing", iterationPath="Proj\\S1")
        self.board(patch=["429"])
        from quenching.specs.backends.azure import open_azure_backend
        from quenching.specs.backends.base import BackendRefusal
        doc = ("---\ntitle: Alpha\ndate: 2026-01-01\nverification: per-section\n"
               "tags: [\"um\", \"dois\"]\nassignee: dev@example.test\nstart: 2026-01-02\n"
               "target: 2026-02-03\ndependsOn: [5, 6]\n---\n\n# Alpha\n\n" + PROBLEM)
        backend, _ = open_azure_backend(str(self.repo))
        backend.parent_id = 77
        with self.assertRaises(BackendRefusal) as caught:
            backend.create_spec("plans", doc)
        self.assertEqual(0, self.specs(*self.printed(caught.exception.err))[0])
        item = self.item(101)
        fields = item["fields"]
        self.assertEqual("dev@example.test", fields["System.AssignedTo"]["uniqueName"])
        self.assertEqual("2026-01-02", fields["Microsoft.VSTS.Scheduling.StartDate"][:10])
        self.assertEqual("2026-02-03", fields["Microsoft.VSTS.Scheduling.TargetDate"][:10])
        self.assertEqual("Doing", fields["WEF_1_Kanban.Column"])
        self.assertEqual(77, fields["System.Parent"])
        self.assertEqual(["77", "5", "6"],
                         [r["url"].rsplit("/", 1)[1] for r in item["relations"]])
        self.assertFinished()


class RepeatingNew(CreateCase):
    def test_new_again_creates_nothing_and_prints_the_same_command(self):
        for faults in ({"patch": ["429"]}, {"create": ["timeout"]}):
            with self.subTest(faults=faults):
                self.board(**faults)
                _, first = self.specs(*NEW, stdin=PROBLEM)
                code, again = self.specs(*NEW, stdin=PROBLEM)
                self.assertEqual((2, "sp-az-create-pending"), (code, again["code"]))
                self.assertEqual(self.printed(first), self.printed(again))
                self.assertEqual(1, self.read_board()["creates"])
                self.specs(*self.printed(again))
                self.assertFinished()

    def test_another_title_is_not_held_back(self):
        self.board(patch=["429"])
        self.specs(*NEW, stdin=PROBLEM)
        self.assertEqual(0, self.specs("new", "Beta", stdin=PROBLEM)[0])

    def test_a_create_the_service_turned_down_leaves_nothing_pending(self):
        for fault in ("429", "rejected"):
            with self.subTest(fault=fault):
                self.board(create=[fault])
                code, refusal = self.specs(*NEW, stdin=PROBLEM)
                self.assertEqual(2, code)
                self.assertNotIn("resume", refusal)
                self.assertEqual([], self.journal())
                self.assertEqual(0, self.specs(*NEW, stdin=PROBLEM)[0])
                self.assertFinished()


@unittest.skipUnless(os.name == "posix", "SIGKILL and an executable script on PATH")
class AKilledProcess(CreateCase):
    """The real `cq`, in a process of its own, killed at the instant `az` finished its call."""

    def cq(self, *argv, stdin=""):
        folder = self.tmp / "bin"
        folder.mkdir(exist_ok=True)
        script = folder / "az"
        # `exec` keeps the parent of the fake the `cq` process itself.
        script.write_text(f"#!/bin/sh\nexec {shlex.quote(sys.executable)} "
                          f"{shlex.quote(_fake_az.__file__)} \"$@\"\n", encoding="utf-8")
        script.chmod(script.stat().st_mode | stat.S_IXUSR)
        env = {**os.environ, **self.env, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"}
        return subprocess.run([sys.executable, str(CQ), "specs", "--root", str(self.repo), *argv,
                               "--json"], input=stdin, env=env, capture_output=True, text=True,
                              encoding="utf-8", timeout=60, check=False)

    def test_killed_between_the_create_and_the_patch(self):
        self.board(create=["kill"])
        killed = self.cq(*NEW, stdin=PROBLEM)
        self.assertEqual((-9, ""), (killed.returncode, killed.stdout))
        self.assertEqual(["101"], list(self.read_board()["items"]))
        again = self.cq(*NEW, stdin=PROBLEM)
        self.assertEqual(2, again.returncode, again.stderr)
        done = self.cq(*self.printed(json.loads(again.stdout)))
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertFinished()

    def test_killed_after_the_patch_landed(self):
        self.board(patch=["kill"])
        self.assertEqual(-9, self.cq(*NEW, stdin=PROBLEM).returncode)
        command = self.printed(json.loads(self.cq(*NEW, stdin=PROBLEM).stdout))
        rev = self.item(101)["rev"]
        self.assertEqual(0, self.cq(*command).returncode)
        self.assertEqual(rev, self.item(101)["rev"])
        self.assertFinished()


class WhatRefusesBeforeTheCreate(CreateCase):
    def refused(self, code, **kwargs):
        got, refusal = self.specs(*NEW, stdin=kwargs.get("stdin", PROBLEM))
        self.assertEqual((2, code), (got, refusal["code"]))
        self.assertEqual((0, []), (self.read_board()["creates"], self.journal()))

    def test_a_board_field_that_does_not_resolve(self):
        self.configure(boardColumn="Doing")
        self.refused("sp-az-no-team")
        self.configure(boardColumn="Doing", team="Team")
        self.board(boards=["rejected"])
        self.refused("sp-az-api-error")

    def test_a_document_over_the_ceiling(self):
        self.refused("sp-az-description-too-large",
                     stdin="## Problem\n\n" + "x" * AZ_DESCRIPTION_MAX + "\n")

    def test_a_cache_that_cannot_be_written(self):
        with mock.patch("quenching.specs.backends.azure_pending.save", side_effect=OSError("ro")):
            self.refused("sp-az-create-no-journal")


class WhatTheResumeWillNotDo(CreateCase):
    def pending(self, **faults) -> list[str]:
        self.board(**(faults or {"patch": ["429"]}))
        return self.printed(self.specs(*NEW, stdin=PROBLEM)[1])

    def refused(self, command, code) -> dict:
        before = self.read_board()["items"]
        got, refusal = self.specs(*command)
        self.assertEqual((2, code), (got, refusal.get("code")))
        self.assertEqual(before, self.read_board()["items"])
        return refusal

    def test_erase_a_description_somebody_wrote(self):
        command = self.pending()
        self.edit(101, System_Description="<div>notas da reunião</div>")
        self.refused(command, "sp-az-create-edited")
        self.edit(101, System_Description="")
        self.assertEqual(0, self.specs(*command)[0])
        self.assertFinished()

    def test_recreate_an_item_that_was_deleted(self):
        command = self.pending()
        state = self.read_board()
        state["items"] = {}
        _fake_az.dump(self.state, state)
        refusal = self.refused(command, "sp-az-create-gone")
        self.assertIn(str(self.journal()[0]), refusal["message"])

    def test_pick_between_two_items_with_the_same_token(self):
        command = self.pending(create=["timeout"])
        state = self.read_board()
        state["items"]["102"] = {**state["items"]["101"], "id": 102}
        _fake_az.dump(self.state, state)
        self.assertEqual([101, 102], self.refused(command, "sp-az-create-duplicated")["items"])

    def test_accept_a_reference_this_machine_does_not_hold_or_a_name_beside_it(self):
        self.refused(["new", "--resume", "qp-000000000000"], "sp-az-create-unknown")
        self.refused(["new", "Alpha", "--resume", "101"], "sp-resume-takes-no-name")
        self.refused(["new"], "sp-new-no-name")


class AroundIt(CreateCase):
    def test_doctor_shows_it_here_and_on_another_machine(self):
        self.board(patch=["429"])
        _, refusal = self.specs(*NEW, stdin=PROBLEM)

        def found():
            return [f for f in self.specs("doctor")[1]["findings"]
                    if f["code"] == "sp-az-create-incomplete"]
        here = found()
        self.assertEqual(["101"], [f["path"] for f in here])
        self.assertIn(refusal["resume"], here[0]["remedy"])
        os.unlink(self.journal()[0])
        there = found()
        self.assertEqual(["101"], [f["path"] for f in there])
        self.assertIn("another machine", there[0]["message"])

    def test_it_works_behind_the_sync_cache(self):
        with mock.patch.dict(os.environ, {sync.ENV_ENABLE: "1"}):
            self.specs("list")
            self.board(patch=["429"])
            _, refusal = self.specs(*NEW, stdin=PROBLEM)
            self.assertEqual(0, self.specs(*self.printed(refusal))[0])
            self.assertFinished()

    def test_the_journal_is_readable_by_its_owner_alone(self):
        self.board(patch=["429"])
        self.specs(*NEW, stdin=PROBLEM)
        if os.name == "posix":
            self.assertEqual(0o600, stat.S_IMODE(self.journal()[0].stat().st_mode))


if __name__ == "__main__":
    unittest.main()
