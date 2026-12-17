"""A creation on Azure Boards that fails: before the create it leaves nothing, after it the
refusal names the item, and deleting that item and running `new` again leaves exactly one."""
import unittest
from unittest import mock

import _fake_az
from _azure_case import TAG, AzureCase
from quenching.specs.backends.azure import AZ_DESCRIPTION_MAX

PROBLEM = "## Problem\n\nO texto que não pode se perder.\n"
NEW = ("new", "Alpha", "--tags", "um, dois")


class FailedCreation(AzureCase):
    def new(self, stdin=PROBLEM) -> dict:
        code, refusal = self.specs(*NEW, stdin=stdin)
        self.assertEqual(2, code, refusal)
        return refusal

    def delete_and_run_again(self):
        """What the refusals tell a person to do."""
        state = self.read_board()
        state["items"] = {}
        _fake_az.dump(self.state, state)
        code, done = self.specs(*NEW, stdin=PROBLEM)
        self.assertEqual(0, code, done)
        items = self.read_board()["items"]
        self.assertEqual([str(done["id"])], list(items))
        fields = items[str(done["id"])]["fields"]
        self.assertEqual({TAG, "um", "dois"}, set(fields["System.Tags"].split("; ")))
        self.assertIn("O texto que não pode se perder.", fields["System.Description"])

    def test_a_failure_of_the_patch_names_the_item_that_exists(self):
        for fault in ("429", "503", "empty", "garbage", "timeout", "timeout-before"):
            with self.subTest(fault=fault):
                self.board(patch=[fault])
                refusal = self.new()
                self.assertEqual(101, refusal["item"])
                self.assertTrue(refusal["url"].endswith("/_workitems/edit/101"))
                for said in ("work item 101", refusal["url"], "ALREADY created", "delete it"):
                    self.assertIn(said, refusal["message"])
                self.delete_and_run_again()

    def test_a_create_that_returned_no_id_says_to_look_for_the_title(self):
        for fault in ("empty", "garbage", "no-id", "timeout", "timeout-before"):
            with self.subTest(fault=fault):
                self.board(create=[fault])
                refusal = self.new()
                self.assertNotIn("item", refusal)
                for said in ("MAY already exist", "'Alpha'"):
                    self.assertIn(said, refusal["message"])
                self.assertNotIn("nothing was written", refusal["message"])
                self.delete_and_run_again()

    def test_a_create_that_answered_5xx_says_the_item_may_exist(self):
        named = "ERROR: Operation returned an invalid status code 'Service Unavailable'"
        with mock.patch.dict(_fake_az.ERRORS, {"named": named}):
            for fault in ("503", "named"):
                with self.subTest(fault=fault):
                    self.board(create=[fault])
                    refusal = self.new()
                    for said in ("MAY already exist", "'Alpha'", "Service Unavailable"):
                        self.assertIn(said, refusal["message"])
                    self.delete_and_run_again()

    def test_a_refusal_after_the_create_never_says_nothing_was_written(self):
        errors = {"rule": "ERROR: Rule Error for field Tags",
                  "op": "ERROR: the value at /fields/System.Tags is not valid"}
        with mock.patch.dict(_fake_az.ERRORS, errors):
            for fault in errors:
                with self.subTest(fault=fault):
                    self.board(patch=[fault])
                    message = self.new()["message"]
                    self.assertNotIn("nothing was written", message)
                    for said in ("did not reach the item", "ALREADY created"):
                        self.assertIn(said, message)

    def test_a_create_the_service_turned_down_keeps_its_own_refusal(self):
        for fault in ("429", "rejected"):
            with self.subTest(fault=fault):
                self.board(create=[fault])
                self.assertNotIn("already", self.new()["message"].lower())
                self.assertEqual({}, self.read_board()["items"])

    def assertRefusedBefore(self, code, **kwargs):
        self.assertEqual(code, self.new(**kwargs)["code"])
        self.assertEqual(0, self.read_board()["creates"])

    def test_a_board_field_that_does_not_resolve_refuses_before_the_create(self):
        self.configure(boardColumn="Doing")
        self.assertRefusedBefore("sp-az-no-team")
        self.configure(boardColumn="Doing", team="Team")
        self.board(boards=["rejected"])
        self.assertRefusedBefore("sp-az-api-error")

    def test_a_document_over_the_ceiling_refuses_before_the_create(self):
        self.assertRefusedBefore("sp-az-description-too-large",
                                 stdin="## Problem\n\n" + "x" * AZ_DESCRIPTION_MAX + "\n")


if __name__ == "__main__":
    unittest.main()
