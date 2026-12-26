"""What the Azure Boards card and the reader of the old store use: work-item type resolution, tags and
board state, the `az` transport's refusal shapes, and the board's column field."""

import json
import os
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.specs.backends import azure as az_mod
from quenching.specs.backends.azure import (AZ_MISSING, AZ_SPEC_TYPE, _az_is_read, _az_run, az_refusal,
                                            azure_board_field)
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.legacy.azure import AzureReader, azure_query_wiql, azure_restore_trailing_newline
from quenching.specs.config import (azure_workitemtype_retirement, resolve_type_key,
                                    resolve_work_item_type)
from quenching.specs.parse import (
    FIELD_KEYS,
    board_state_of,
    declared_tags,
    reconcile_label_set,
    strip_frontmatter_keys,
)

# The one `azureStates` mapping every case below constructs a backend against — none of
# these cases exercises state resolution itself, so the mapping only needs to satisfy the
# constructor.
AZ_STATES = {"plans": "Active", "archive": "Closed"}


class WorkItemTypeResolution(unittest.TestCase):
    """`resolve_work_item_type` against one case per link in its own chain."""

    INCIDENTE = {"description": "d", "azure": "Bug"}
    TAREFA = {"description": "d", "azure": "Task", "default": True}
    GITHUB_ONLY = {"description": "d", "github": "Incident"}

    CASES = (
        ({"workItemTypes": {"incidente": INCIDENTE}}, "incidente",
         "an explicit key with an azure name resolves it", "Bug"),
        ({"workItemTypes": {"incidente": INCIDENTE, "tarefa": TAREFA}}, None,
         "no explicit key falls back to the default entry", "Task"),
        ({"workItemTypes": {"incidente": GITHUB_ONLY}}, "incidente",
         "an explicit key with no azure name falls through to the floor", AZ_SPEC_TYPE),
        ({"workItemTypes": {"tarefa": GITHUB_ONLY}}, None,
         "a default entry with no azure name falls through to the floor", AZ_SPEC_TYPE),
        ({}, None, "nothing declared falls through to the floor", AZ_SPEC_TYPE),
    )

    def test_each_link_in_the_chain(self):
        for cfg, key, label, want in self.CASES:
            with self.subTest(case=label):
                self.assertEqual(resolve_work_item_type(cfg, key), want)


class TypeKeyResolution(unittest.TestCase):
    """`resolve_type_key` against the two refusals `## Design` shares with `--subject`, and
    the one non-refusal that keeps `--type` optional."""

    INCIDENTE = {"description": "d", "azure": "Bug"}

    CASES = (
        ({"workItemTypes": {}}, None, "no key asked is not a refusal", None, None),
        ({"workItemTypes": {}}, "incidente",
         "an explicit key against nothing declared refuses", None, "sp-type-unknown"),
        ({"workItemTypes": {"incidente": INCIDENTE}}, "incidente",
         "an explicit key that exists resolves it", "incidente", None),
        ({"workItemTypes": {"incidente": INCIDENTE}}, "ghost",
         "a declared key that does not exist refuses", None, "sp-type-unknown"),
    )

    def test_each_case_resolves_or_refuses_as_declared(self):
        for cfg, key, label, want_key, want_code in self.CASES:
            with self.subTest(case=label):
                got, err = resolve_type_key(cfg, key)
                self.assertEqual(got, want_key)
                self.assertEqual(err.get("code"), want_code)


class AzureWorkItemTypeRetirement(unittest.TestCase):
    """One case per branch: nothing declared, declared beside a catalog that already
    resolves, and declared as the only entry that would have answered."""

    TAREFA = {"description": "d", "azure": "Task", "default": True}

    CASES = (
        ({"azurePlacement": {}}, None, "nothing declared is not a finding"),
        ({"azurePlacement": {"workItemType": "Issue"}, "workItemTypes": {"tarefa": TAREFA}},
         "sp-az-workitemtype-retired-unused",
         "declared beside a catalog that resolves is dead configuration"),
        ({"azurePlacement": {"workItemType": "Issue"}}, "sp-az-workitemtype-only-answer",
         "declared as the only answer refuses"),
    )

    def test_each_branch_names_its_own_code(self):
        for cfg, want_code, label in self.CASES:
            with self.subTest(case=label):
                got = azure_workitemtype_retirement(cfg, None)
                code = got["code"] if got else None
                self.assertEqual(code, want_code)


class BoardState(unittest.TestCase):
    """The three-way precedence, each rung checked against the other two: `archived`
    outranks `reviewed`, `reviewed` outranks the derived stage, and the derived stage is
    the floor."""

    CASES = (
        ({"phase": "archive", "frontmatter": {"reviewed": {"date": "x"}}, "stage": "executing"},
         "archived", "archived outranks reviewed"),
        ({"phase": "plans", "frontmatter": {"reviewed": {"date": "x"}}, "stage": "executing"},
         "reviewed", "reviewed outranks the derived stage"),
        ({"phase": "plans", "frontmatter": {}, "stage": "executing"},
         "executing", "the derived stage is the floor"),
    )

    def test_the_precedence(self):
        for info, want, label in self.CASES:
            with self.subTest(case=label):
                self.assertEqual(board_state_of(info), want)


class AzRefusal(unittest.TestCase):
    """Every `az` failure must arrive as its own exit-2 refusal, carrying the remedy that
    fixes THAT failure — never a traceback, and never the wrong remedy stated confidently.

    Self-contained: no network and no `az`. Asserted against the literal streams the CLI
    produces, because the split into remedies is made on what it said."""

    # (label, az exit, stdout, stderr, expected code). `az` reports almost everything as
    # exit 1 and explains in stderr, so these are the literal stderr shapes its 2.6x
    # releases produce — a reworded release breaks the check rather than the refusal.
    CASES = (
        ("no binary on PATH", AZ_MISSING, "", "", "sp-az-missing"),
        ("the azure-devops extension is not installed", 2, "",
         "ERROR: 'boards' is not in the 'az' command group. Run `az extension add --name "
         "azure-devops`.\n", "sp-az-extension-missing"),
        ("nobody logged in", 1, "",
         "ERROR: Before you can run Azure DevOps commands, you need to run the login command "
         "(az login if using AAD/MSA identity...).\n", "sp-az-unauthenticated"),
        ("an identity without access", 1, "",
         "ERROR: TF400813: The user 'x' is not authorized to access this resource.\n",
         "sp-az-unauthenticated"),
        ("a work item that is not there", 1, "",
         "ERROR: TF401232: Work item 4242 does not exist, or you do not have permissions to "
         "read it.\n", "sp-az-api-error"),
        # Captured VERBATIM from az 2.88 on 2026-08-01, by running `az boards query` in a
        # checkout with no defaults configured. It is the failure a first-time user actually
        # hits, and it is not an API error: nothing was asked of Azure DevOps at all.
        ("no organization configured", 1, "",
         "ERROR: --organization must be specified. The value should be the URI of your Azure "
         "DevOps organization, for example: https://dev.azure.com/MyOrganization/. You can set "
         "a default value by running: az devops configure --defaults "
         "organization=https://dev.azure.com/MyOrganization/.\n", "sp-az-no-project"),
        # A fifth outcome, `code == 0`: this org's `az boards work-item show/create/update`
        # never legitimately prints nothing on success, so an empty response is a cut-short
        # transport failure rather than a shape to accept.
        ("az exits 0 with empty stdout on a single-item call", 0, "", "", "sp-az-empty-response"),
        # The PATCH endpoint's own two, which `az boards work-item update` never produced.
        ("a format op sent without its own value", 1, "",
         "ERROR: VS403319: The type changed without a value for field System.Description.\n",
         "sp-az-format-uncoupled"),
        ("a column value the process refuses", 1, "",
         "ERROR: TF401320: Rule Error for field WEF_a_Kanban.Column. Error code: "
         "AllowedValues.\n", "sp-az-rule-error"),
    )

    def test_every_shape_names_its_own_code_and_is_always_exit_2_with_a_message(self):
        for label, code, out, err, want in self.CASES:
            with self.subTest(case=label):
                got = az_refusal("reading a spec", code, out, err)
                self.assertEqual(got.get("code"), want)
                self.assertEqual(got.get("exit"), 2, "every refusal is 2")
                self.assertTrue(str(got.get("message", "")).strip(),
                                "refused with an empty message")


class AzureQueryWiql(unittest.TestCase):
    """The literal-project-name fix and the two optional scopes, pure and self-contained."""

    CASES = (
        ("Proj", None, None,
         "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = 'Proj'"),
        ("Proj", "Proj\\Area", None,
         "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = 'Proj' AND "
         "[System.AreaPath] = 'Proj\\Area'"),
        ("Proj", None, "quenching-spec",
         "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = 'Proj' AND "
         "[System.Tags] CONTAINS 'quenching-spec'"),
        ("Proj", "Proj\\Area", "quenching-spec",
         "SELECT [System.Id] FROM WorkItems WHERE [System.TeamProject] = 'Proj' AND "
         "[System.AreaPath] = 'Proj\\Area' AND [System.Tags] CONTAINS 'quenching-spec'"),
    )

    def test_the_query_built_for_each_scope(self):
        for project, area, tag, want in self.CASES:
            with self.subTest(project=project, area=area, tag=tag):
                got = azure_query_wiql(project, area, tag)
                self.assertEqual(got, want)

    def test_the_project_is_never_the_at_project_macro(self):
        # Measured on this org (az 2.89.0 + azure-devops 1.0.6): the macro resolves to
        # nothing and the query exits 0 with byte-empty stdout AND stderr — identical to a
        # query that legitimately matches zero work items.
        for project, area, tag, _ in self.CASES:
            with self.subTest(project=project, area=area, tag=tag):
                self.assertNotIn("@project", azure_query_wiql(project, area, tag))


class FieldStrip(unittest.TestCase):
    """`strip_frontmatter_keys` drops exactly the four stored keys and nothing else — the
    WRITE half of the same round trip `AzureNativeField` checks the pairs for."""

    TEXT = ("---\nslug: x\ntitle: X\ndate: 2026-01-01\nverification: per-section\n"
           'tags: ["a", "b"]\nassignee: someone\nstart: 2026-01-01\ntarget: 2026-02-01\n'
           "---\n\n# X\n")

    def test_azure_strips_the_four_native_keys_and_keeps_the_rest(self):
        got = strip_frontmatter_keys(self.TEXT, FIELD_KEYS)
        for key in FIELD_KEYS:
            with self.subTest(dropped=key):
                self.assertNotIn(f"{key}:", got)
        for kept in ("slug: x", "title: X", "date: 2026-01-01", "verification: per-section"):
            with self.subTest(kept=kept):
                self.assertIn(kept, got)


class AzureTrailingNewline(unittest.TestCase):
    """The one case that matters (a stripped newline restored) and the two it must leave
    alone (already-terminated, and genuinely empty)."""

    CASES = (("x", "x\n"), ("x\n", "x\n"), ("", ""))

    def test_each_case(self):
        for given, want in self.CASES:
            with self.subTest(given=given):
                self.assertEqual(azure_restore_trailing_newline(given), want)


class AzureTitleAtSign(unittest.TestCase):
    """`az` reads `@file` as the file's content for any value: a title opening with `@`
    would publish a local file as the work item's title. Refused before `az` runs."""

    def test_a_title_opening_with_at_refuses_before_az_runs(self):
        for argv in (("boards", "work-item", "create", "--title", "@/etc/hostname"),
                     ("boards", "work-item", "update", "--id", "1", "--title", "@x")):
            with self.subTest(argv=argv), mock.patch("subprocess.run") as run:
                with self.assertRaises(BackendRefusal) as ctx:
                    _az_run(".", *argv)
                self.assertEqual(ctx.exception.err.get("code"), "sp-az-bad-title")
                self.assertEqual(ctx.exception.err.get("exit"), 2)
                run.assert_not_called()

    def test_the_joined_title_form_is_refused_too(self):
        with mock.patch("subprocess.run") as run:
            with self.assertRaises(BackendRefusal) as ctx:
                _az_run(".", "boards", "work-item", "create", "--title=@x")
            self.assertEqual(ctx.exception.err.get("code"), "sp-az-bad-title")
            run.assert_not_called()

    def test_an_embedded_equals_at_in_a_joined_title_is_not_refused(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            _az_run(".", "boards", "work-item", "create",
                    "--title=Suportar --description=@README.md")

    def test_an_at_sign_elsewhere_is_not_refused(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            _az_run(".", "boards", "work-item", "create", "--title", "a @b")


class AzureNativeFieldsRead(unittest.TestCase):
    """`AzureReader._native_fields`, over fake `System.AssignedTo` shapes — no
    network. The one rule measured on this org (task 6.1): `uniqueName` (the UPN), never
    `displayName` — `--assigned-to` refuses a display name outright, so reading one back
    would give a value no one can write back."""

    CASES = (
        ({"fields": {"System.AssignedTo": {"displayName": "Israel Holetz",
                                           "uniqueName": "israel@x.com"}}},
         "israel@x.com", "uniqueName wins over displayName"),
        ({"fields": {"System.AssignedTo": {"displayName": "Israel Holetz"}}},
         "Israel Holetz", "no uniqueName falls back to displayName"),
        ({"fields": {}}, None, "no assignee at all reassembles nothing"),
    )

    def test_each_case(self):
        az = AzureReader("org", "proj", AZ_STATES, ".", discovery_tag="quenching-spec")
        for item, want, label in self.CASES:
            with self.subTest(case=label):
                self.assertEqual(az._native_fields(item).get("assignee"), want)


class AzureBoardFieldType(unittest.TestCase):
    """The board's column field is kept between processes by team and TYPE: a card of another type must
    never get the answer of the last one."""

    BOARDS = {"1": {"allowedMappings": {"x": ["Bug"]},
                    "fields": {"columnField": {"referenceName": "WEF_bugs_Kanban.Column"}}},
              "2": {"allowedMappings": {"x": ["User Story"]},
                    "fields": {"columnField": {"referenceName": "WEF_stories_Kanban.Column"}}}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.asked = []
        for patch in (mock.patch.dict(os.environ, {"XDG_CACHE_HOME": tmp.name}),
                      mock.patch.object(az_mod, "_az_run", self.answer)):
            patch.start()
            self.addCleanup(patch.stop)

    def answer(self, cwd, *argv, stdin=None):
        self.asked.append(argv)
        board = next((a[3:] for a in argv if a.startswith("id=")), None)
        rows = {"value": [{"id": "1", "name": "Bugs"}, {"id": "2", "name": "Stories"}]}
        return 0, json.dumps(self.BOARDS[board] if board else rows), ""

    def field(self, type_name, team="Example Team"):
        return azure_board_field(".", "https://dev.azure.com/o", "proj", team, type_name)

    def test_each_type_has_its_own_field_and_is_asked_about_once(self):
        self.assertEqual("WEF_bugs_Kanban.Column", self.field("Bug"))
        self.assertEqual("WEF_stories_Kanban.Column", self.field("User Story"))
        asked = len(self.asked)
        self.assertEqual("WEF_bugs_Kanban.Column", self.field("Bug"))
        self.assertEqual(asked, len(self.asked))
        self.assertTrue(all(_az_is_read(argv) for argv in self.asked))

    def test_no_team_and_no_board_refuse_by_name(self):
        for team, type_name, code in ((None, "Bug", "sp-az-no-team"), ("T", "Epic", "sp-az-no-board")):
            with self.subTest(code), self.assertRaises(BackendRefusal) as caught:
                self.field(type_name, team)
            self.assertEqual((code, 2), (caught.exception.err["code"], caught.exception.err["exit"]))

    def test_an_answer_that_is_empty_or_no_json_refuses(self):
        for out, code in (("", "sp-az-empty-response"), ("<html>", "sp-az-bad-response")):
            with self.subTest(code), mock.patch.object(az_mod, "_az_run", return_value=(0, out, "")), \
                    self.assertRaises(BackendRefusal) as caught:
                self.field("Bug")
            self.assertEqual(code, caught.exception.err["code"])


class DeclaredTag(unittest.TestCase):
    """Both halves of the reserved prefix: a rendered name and the discovery tag are
    filtered out, and an ordinary tag that merely CONTAINS the prefix is not."""

    CASES = (
        (["a", "spec:built", "quenching-spec"], "quenching-spec", ["a"],
         "the rendering and the discovery tag are both the tool's, never the spec's"),
        (["a", "b"], None, ["a", "b"], "no discovery tag declared filters only the prefix"),
        (["not-spec:built"], None, ["not-spec:built"],
         "the prefix is a PREFIX — a name merely containing it is the spec's own"),
        ([], "quenching-spec", [], "nothing declared filters to nothing"),
    )

    def test_each_case(self):
        for names, tag, want, label in self.CASES:
            with self.subTest(case=label):
                self.assertEqual(declared_tags(names, tag), want)


class LabelReconciliation(unittest.TestCase):
    """`reconcile_label_set` against the cases that decide whether it may ship: a label
    outside the `spec:` prefix survives untouched — a human's own label is never this
    tool's to touch — a stale `spec:` label a stage regression left behind is dropped, and
    one the document newly earns is added, all in the one pass a PATCH can afford."""

    CASES = {
        "foreign label survives, spec: labels replaced": (
            ["bug", "spec:ranked"], ["spec:ranked", "spec:approved"],
            ["bug", "spec:ranked", "spec:approved"]),
        "stale spec: label dropped": (
            ["spec:ranked", "spec:built"], ["spec:ranked"],
            ["spec:ranked"]),
        "nothing under the prefix is a no-op": (
            ["help wanted"], [], ["help wanted"]),
        "every spec: label sheds when the document sheds every record": (
            ["spec:ranked", "spec:approved"], [], []),
    }

    def test_each_case(self):
        for label, (current, desired, want) in self.CASES.items():
            with self.subTest(case=label):
                self.assertEqual(reconcile_label_set(current, desired), want)


if __name__ == "__main__":
    unittest.main()
