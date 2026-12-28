"""Provider-backed specs tests: GitHub Issues and Azure Boards share the canonical
transport contract, while unknown and legacy local providers refuse without creating a store.

The transport fixtures are strict and offline. They record every native request so parity means
both the canonical observations and the provider-specific wire shape remain covered.
"""

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.common.frontmatter import parse_frontmatter
from quenching.git.pr import labelled_links, normalize_pull_request
from quenching.specs.backends import github as gh_mod
from quenching.specs.backends.base import BackendRefusal, SpecBackend
from quenching.specs.backends.github import GH_MISSING, GH_NOT_AUTHENTICATED, gh_refusal
from quenching.specs.legacy.azure import AzureReader
from quenching.specs.legacy.github import GitHubReader
from quenching.specs.legacy.hybrid import (hybrid_join, hybrid_title_join, hybrid_unwrap,
                                           hybrid_unwrap_part)
from quenching.specs import backends as backends_mod
from quenching.specs import config as config_mod
from quenching.specs.parse import derive_info
from quenching.specs.parse.edit import upsert_section
from quenching.specs.parse.fields import (legacy_marker_fold, set_frontmatter_key)
from quenching.specs.parse.tasks import parse_tasks
from quenching.specs.schema import capture_form
from _legacy_hybrid import (GH_BODY_MAX, GH_PART_MAX, HYBRID_TITLE_MAX, hybrid_project, hybrid_short_title,
                            hybrid_split, hybrid_title_split, hybrid_wrap, hybrid_wrap_part)
from _tools import fake_sleep


def _case_doc(title: str = "Alpha") -> str:
    # A FIXED date, never `today()`: it is the fact the case asserts travels intact through
    # each store, and one computed at call time would compare equal to itself no matter what
    # either backend did with it.
    return (capture_form().replace("<TITLE>", title)
            .replace("<DATE>", "2026-01-01").replace("<VERIFICATION>", "per-task"))


def _external_case_doc(title: str = "Alpha") -> str:
    """One small, discriminant document for the sequence below.

    The document carries every value whose storage is split between the canonical body and
    native tracker fields: title, declared tag, assignee, work-item type, one section and one
    task.  The sequence below owns the order; each transport fixture owns its wire shape and
    remote state.
    """
    doc = _case_doc(title)
    close = doc.index("\n---\n")
    doc = (doc[:close]
           + '\ntags: ["fixture"]\nassignee: fixture@example.test\n'
           + 'workItemType: incidente'
           + doc[close:])
    info = derive_info({"phase": "plans"}, doc)
    doc, _ = upsert_section(info, "Problem", "## Problem\n\nA discriminant fixture.\n")
    info = derive_info({"phase": "plans"}, doc)
    doc, _ = upsert_section(info, "Tasks", "## Tasks\n\n- [ ] 1.1 fixture task\n")
    return doc


def _external_updated_doc(text: str) -> str:
    """Make one write that changes both canonical content and native-backed fields."""
    info = derive_info({"phase": "plans"}, text)
    text, _ = upsert_section(info, "Problem", "## Problem\n\nUpdated by the fixture.\n")
    for key, value in (("tags", '["fixture", "updated"]'),
                       ("assignee", "updated@example.test"),
                       ("start", "2026-01-01"), ("target", "2026-02-01")):
        text = set_frontmatter_key(text, key, value)
    return text


# THE ID IS NATIVE, so the two transports cannot agree on its VALUE and must agree on
# everything else — GitHub's fixture allocates 101, Azure's 201, and demanding they match
# would be demanding one of them invent an identity it does not own. The equivalence
# normalises the value to this sentinel and `IdentityIsAllocatedByTheStore` separately
# asserts what the value has to satisfy: allocated by the store, and the same one at every
# step of the sequence.
NATIVE_ID = "<allocated-by-the-store>"


def _listing(backend: SpecBackend) -> list[dict]:
    """A provider-neutral listing, excluding the native locator and the native ID's value."""
    return [{key: (NATIVE_ID if key == "id" else value)
             for key, value in row.items() if key != "path"}
            for row in backend.list_specs()]


def _external_observable(info: dict | None) -> dict:
    """Canonical read result, excluding locators, parser-only positions and transport state.

    A LEADING UNDERSCORE MEANS "what this transport already had in hand", never a derived
    answer — `github` carries `_github_parts` and `_github_labels` off the read so its next
    write costs no second round trip. `spec-backend.md` §The interface is the document
    forbids a backend DERIVING anything, and none of these do; they are also not part of what
    the two classes must agree on, because one transport having cached what the other cannot
    is exactly the difference between them. Excluding them by prefix keeps the equivalence
    over the canonical fields alone, where a real disagreement would show."""
    if info is None:
        return {}
    result = {key: (NATIVE_ID if key == "id" else value)
              for key, value in info.items()
              if key not in ("path", "text", "sections", "tasks")
              and not key.startswith("_")}
    result["sections"] = {
        heading: {key: section[key] for key in ("filled", "body")}
        for heading, section in info["sections"].items()
    }
    positional = {"lineno", "blockEndLineno", "subjectLineno", "commitLineno",
                  "metaInsertAt", "metaIndent"}
    result["tasks"] = [{key: value for key, value in task.items() if key not in positional}
                       for task in info["tasks"]]
    return result


def _external_sequence(backend: SpecBackend) -> dict:
    """Exercise the five primitives in one shared order against a real backend class.

    The return value is deliberately transport-blind: the later GitHub and Azure tests compare
    these observations while their fixtures separately assert every request they consumed.
    """
    result = {"empty": _listing(backend)}
    backend.create_spec("plans", _external_case_doc())
    result["after_create"] = _listing(backend)

    # THE ID COMES FROM THE LISTING, never from a name the fixture chose. That is the
    # property under test: a spec is resolved by what the store allocated, and the two
    # transports must agree on it without either inventing one.
    spec_id = backend.list_specs()[0]["id"]
    result["allocatedId"] = spec_id
    info, error = backend.read_spec(spec_id)
    if error or info is None:
        raise AssertionError(f"fixture could not read created spec: {error}")
    result["read"] = _external_observable(info)

    backend.write_spec(info, _external_updated_doc(info["text"]))
    updated, error = backend.read_spec(spec_id)
    if error or updated is None:
        raise AssertionError(f"fixture could not read written spec: {error}")
    result["after_write"] = _external_observable(updated)

    backend.move_spec(updated, "archive")
    moved, error = backend.read_spec(spec_id)
    if error or moved is None:
        raise AssertionError(f"fixture could not read moved spec: {error}")
    result["after_move"] = _external_observable(moved)
    result["archive_listing"] = _listing(backend)
    return result


class AzureShortBatch(unittest.TestCase):
    def test_a_batch_that_returns_fewer_items_than_queried_refuses(self):
        backend = AzureReader("org", "proj", {"plans": "Active", "archive": "Closed"},
                                     os.getcwd(), discovery_tag="quenching-spec")
        with mock.patch.object(backend, "_az", return_value=[{"id": 7}, {"id": 8}]), \
                mock.patch.object(backend, "_show_many", return_value=[{"id": 7}]):
            with self.assertRaises(BackendRefusal) as ctx:
                backend._load()
        self.assertEqual(ctx.exception.err.get("code"), "sp-az-batch-short")
        self.assertEqual(ctx.exception.err.get("missing"), [8])


class PullRequestAdapterFixture(unittest.TestCase):
    """A provider-shaped Azure PR response must keep its two URLs in separate fields."""

    AZURE_RESPONSE = {
        "pullRequestId": 314,
        "title": "Normalize review URLs",
        "url": "https://dev.azure.com/example-org/proj/_apis/git/repositories/repo/pullRequests/314",
        "repository": {
            "id": "repo-id",
            "name": "repo",
            "webUrl": "https://dev.azure.com/example-org/proj/_git/repo",
        },
    }

    def test_azure_fixture_has_a_navigable_review_link_and_a_labeled_api_url(self):
        snapshot = normalize_pull_request("azure-boards", self.AZURE_RESPONSE)
        self.assertEqual(snapshot, {
            "id": 314,
            "webUrl": "https://dev.azure.com/example-org/proj/_git/repo/pullrequest/314",
            "apiUrl": self.AZURE_RESPONSE["url"],
        })
        labels = labelled_links(snapshot)
        self.assertEqual(labels["Link para revisão"], snapshot["webUrl"])
        self.assertEqual(labels["API URL"], snapshot["apiUrl"])
        self.assertNotIn("/_apis/", labels["Link para revisão"])


# --------------------------------------------------------------------------- #
# gh_refusal — the classifier, asserted against gh's real output
# --------------------------------------------------------------------------- #
# (label, gh exit, stdout, stderr, expected code) — the literal streams `gh` 2.97 produces,
# captured by running it. Every one is exit 2: a refusal, never a finding.
GH_REFUSAL_CASES = (
    ("no binary on PATH", GH_MISSING, "", "", "sp-gh-missing"),
    ("no host authenticated", GH_NOT_AUTHENTICATED, "",
     "To get started with GitHub CLI, please run:  gh auth login\n",
     "sp-gh-unauthenticated"),
    ("a revoked token", 1, '{"message":"Bad credentials","status":"401"}',
     "gh: Bad credentials (HTTP 401)\n", "sp-gh-unauthenticated"),
    ("a repository that is not there", 1, '{"message":"Not Found","status":"404"}',
     "gh: Not Found (HTTP 404)\n", "sp-gh-api-error"),
    ("rate limited", 1,
     '{"message":"API rate limit exceeded for user ID 1.","status":"403"}',
     "gh: API rate limit exceeded (HTTP 403)\n", "sp-gh-api-error"),
)


class GhRefusal(unittest.TestCase):
    """`gh_refusal`, asserted against gh's real output, and the two marker round trips it
    guards on the way past.

    THE ONE THING THIS BACKEND PROMISES BEFORE IT PROMISES ANYTHING ELSE is that no failure
    reaches a human as a traceback and that each one arrives with the remedy that fixes it.
    That promise is decided by string matching on another program's stderr, so the cases hold
    the literal streams rather than a paraphrase of them — a `gh` release that reworded one
    line would break it silently otherwise.

    Self-contained: no network, no `gh`, no repository."""

    DOC = "---\ntitle: Alpha\n---\n\n## Problem\n\nUm problema.\n"

    def test_every_case_classifies_as_an_exit_2_refusal_with_a_message(self):
        for label, code, out, err, want in GH_REFUSAL_CASES:
            with self.subTest(case=label):
                got = gh_refusal("reading a spec", code, out, err)
                self.assertEqual(got.get("code"), want)
                self.assertEqual(got.get("exit"), 2)
                self.assertTrue(str(got.get("message") or "").strip())

    def test_missing_binary_and_unauthenticated_name_gh_auth_login(self):
        # A missing binary or a missing login that did not name the remedy would leave the
        # reader installing the CLI and stopping there.
        for code in (GH_MISSING, GH_NOT_AUTHENTICATED):
            with self.subTest(code=code):
                msg = gh_refusal("reading a spec", code, "", "")["message"]
                self.assertIn("gh auth login", msg)

    def test_comment_marker_round_trip_survives_gh_and_its_crlf(self):
        for label, body in (("as written", hybrid_wrap(self.DOC)),
                            ("as GitHub returns it",
                             hybrid_wrap(self.DOC).replace("\n", "\r\n"))):
            with self.subTest(case=label):
                self.assertEqual(hybrid_unwrap(body), (self.DOC, 1))

    def test_the_marker_this_tool_writes_carries_no_payload(self):
        # Identity is the issue number. A marker that also named the spec was a second
        # answer to the same question, and the one that had to be kept in sync by hand.
        self.assertTrue(hybrid_wrap(self.DOC).startswith("<!-- quenching-spec -->\n"))
        self.assertTrue(hybrid_wrap(self.DOC, fmt="div").startswith(
            '<div style="display:none;">quenching-spec </div>\n'))

    def test_a_marker_with_no_parts_reads_as_a_single_part_document(self):
        # A marker written WITHOUT `parts=` is the form every spec but a spilled one is stored
        # in, and the form every issue already in a repository carries.
        self.assertEqual(hybrid_unwrap("<!-- quenching-spec -->\n" + self.DOC)[1], 1)

    def test_a_legacy_payload_still_reads_and_is_discarded_unread(self):
        # The 154 specs captured before the native ID landed carry `: <slug>.md` in their
        # marker, and none of them is rewritten. The reader accepts the shape and hands back
        # the document alone — the payload is not a third return value any more, because
        # nothing may resolve identity from it.
        for body in ("<!-- quenching-spec: x.md -->\n" + self.DOC,
                     '<div style="display:none;">quenching-spec: x.md </div>\n' + self.DOC):
            with self.subTest(body=body[:40]):
                self.assertEqual(hybrid_unwrap(body), (self.DOC, 1))

    def test_an_issue_with_no_marker_is_not_read_as_a_spec(self):
        self.assertEqual(hybrid_unwrap("An ordinary bug report.\n"), ("", 0))

    def test_div_marker_round_trip_survives_az_and_its_own_normalisation(self):
        # `azure-boards`'s own marker (task 6.1): a comment does not survive
        # `System.Description`, a `display:none` div does. Round-tripped as written, and as
        # the org's own `az` gives it back — the `style` attribute gets a trailing `;` and the
        # marker text a trailing space, measured on the real board.
        for label, body in (
            ("as written", hybrid_wrap(self.DOC, fmt="div")),
            ("as az returns it",
             '<div style="display:none;">quenching-spec </div>\n' + self.DOC),
        ):
            with self.subTest(case=label):
                self.assertEqual(hybrid_unwrap(body), (self.DOC, 1))


# --------------------------------------------------------------------------- #
# GitHubReader._native_fields
# --------------------------------------------------------------------------- #
GH_NATIVE_FIELD_CASES = (
    ({}, {}, "no labels and no assignees reassembles nothing"),
    ({"labels": [{"name": "bug"}, {"name": "Vertical: Example"}]},
     {"tags": ["bug", "Vertical: Example"]}, "every label becomes a tag, in order"),
    ({"assignees": [{"login": "holetz"}, {"login": "second"}]},
     {"assignee": "holetz"},
     "only the FIRST assignee is reflected — the canonical field is singular"),
    ({"labels": [{"name": "bug"}], "assignees": [{"login": "holetz"}]},
     {"tags": ["bug"], "assignee": "holetz"}, "both together"),
)


class GithubNativeFields(unittest.TestCase):
    """`GitHubReader._native_fields`, over fake issue payloads shaped exactly like the REST
    API's own (`labels: [{name}, …]`, `assignees: [{login}, …]`) — no network, no repository."""

    def test_reassembles_tags_and_assignee_from_labels_and_assignees(self):
        gh = GitHubReader("owner/repo", ".")
        for issue, want, label in GH_NATIVE_FIELD_CASES:
            with self.subTest(case=label):
                self.assertEqual(gh._native_fields(issue), want)


# --------------------------------------------------------------------------- #
# the gh transport's bounded retry contract
# --------------------------------------------------------------------------- #
class GhTransport(unittest.TestCase):
    """Transient transport failures retry three times at most and keep the final attempt."""

    def test_timeout_retries_then_becomes_a_named_refusal(self):
        timeout = subprocess.TimeoutExpired(["gh", "api"], 30)
        with mock.patch("subprocess.run", side_effect=timeout), \
                fake_sleep(gh_mod) as sleep:
            result = gh_mod._gh_run(os.getcwd(), "api")

        self.assertEqual(result[0], gh_mod.GH_TIMEOUT)
        self.assertEqual(result[3], 3)
        self.assertEqual(len(sleep.call_args_list), 2)
        refusal = gh_mod.gh_refusal("reading a spec", *result[:3], attempts=result[3])
        self.assertEqual(refusal["code"], "sp-gh-timeout")
        self.assertEqual(refusal["attempts"], 3)

    def test_rate_limit_retries_and_success_keeps_attempt_count(self):
        failed = subprocess.CompletedProcess(
            ["gh", "api"], 1, stdout='{"message":"rate limit"}',
            stderr="gh: API rate limit exceeded (HTTP 429)\n")
        passed = subprocess.CompletedProcess(["gh", "api"], 0, stdout="{}", stderr="")
        with mock.patch("subprocess.run", side_effect=[failed, passed]), \
                fake_sleep(gh_mod) as sleep:
            result = gh_mod._gh_run(os.getcwd(), "api")

        self.assertEqual(result[:3], (0, "{}", ""))
        self.assertEqual(result[3], 2)
        sleep.assert_called_once_with(gh_mod.GH_RETRY_BACKOFF[0])

    def test_permanent_api_error_is_not_retried(self):
        failed = subprocess.CompletedProcess(
            ["gh", "api"], 1, stdout='{"message":"Not Found"}',
            stderr="gh: Not Found (HTTP 404)\n")
        with mock.patch("subprocess.run", return_value=failed), \
                fake_sleep(gh_mod) as sleep:
            result = gh_mod._gh_run(os.getcwd(), "api")

        self.assertEqual(result[0], 1)
        self.assertEqual(result[3], 1)
        sleep.assert_not_called()

    def _server_error(self):
        return subprocess.CompletedProcess(
            ["gh", "api"], 1, stdout='{"message":"Server Error"}',
            stderr="gh: Server Error (HTTP 500)\n")

    def test_idempotent_write_retries_a_500(self):
        passed = subprocess.CompletedProcess(["gh", "api"], 0, stdout="{}", stderr="")
        with mock.patch("subprocess.run", side_effect=[self._server_error(), passed]), \
                fake_sleep(gh_mod):
            patch = gh_mod._gh_run(os.getcwd(), "api", "-X", "PATCH", "repos/o/r/issues/1",
                                   "--input", "-", stdin="{}")
        self.assertEqual(patch[:3], (0, "{}", ""))
        self.assertEqual(patch[3], 2)

    def test_issue_edit_retries_a_500(self):
        passed = subprocess.CompletedProcess(["gh"], 0, stdout="", stderr="")
        with mock.patch("subprocess.run", side_effect=[self._server_error(), passed]), \
                fake_sleep(gh_mod):
            result = gh_mod._gh_run(os.getcwd(), "issue", "edit", "1", "--type", "Bug")
        self.assertEqual(result[3], 2)

    def test_post_is_sent_once_even_on_a_500(self):
        with mock.patch("subprocess.run", return_value=self._server_error()) as run, \
                fake_sleep(gh_mod) as sleep:
            result = gh_mod._gh_run(os.getcwd(), "api", "-X", "POST", "repos/o/r/issues",
                                    "--input", "-", stdin="{}")
        self.assertEqual(result[3], 1)
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()


# --------------------------------------------------------------------------- #
# the hybrid serialisation both external backends share
# --------------------------------------------------------------------------- #
# The fields `parse_tasks` derives, minus the ones a rebuild reproduces only because the
# document does: `lineno`/`blockEndLineno`/`metaInsertAt`/`metaIndent`/`subjectLineno`/
# `commitLineno` are POSITIONS. They are covered by the byte-for-byte equality checks
# elsewhere in this class — a document that comes back identical necessarily reparses to the
# same line numbers — so this tuple stays what it is: the semantic comparison that names WHICH
# task drifted when the stricter check has already said the document did.
HYBRID_TASK_SEMANTIC_KEYS = ("id", "state", "checked", "blocked", "reason", "text", "parallel",
                             "files", "pattern", "verify", "subject", "commit")


class HybridSerialization(unittest.TestCase):
    """The one obligation `spec-backend.md` puts on an external backend: it reassembles the
    canonical document on read, BYTE FOR BYTE.

    It used to be a hard claim, because `## Tasks` was stored apart from the rest and the
    document had to be rebuilt from an anchored pile of blocks. With the whole document in one
    body the claim is nearly free — which is most of why the mapping was retired — and what is
    left to prove is the part that is still real:

    - a document under the ceiling is ONE part, stored and returned unchanged;
    - a document over it splits, and the parts JOIN BACK to exactly what went in;
    - both survive the CRLF a tracker really stores bodies with, applied per part, because
      that is how the parts come back — separately, each normalised on its own;
    - `parse_tasks` reads the same tasks out the other end, since that shared derivation is the
      only thing that ever decides a task is checked or blocked.

    The fixture stays grouped under `### N.` headings with a line of prose inside `## Tasks`. It
    was written for the loss that motivated it — the shell used to empty that section, and 47 of
    this repository's 66 specs came back a structure short with no error anywhere — and it stays
    because a split is still free to cut through a group heading.

    Self-contained: no network, no `gh`."""

    DOC = ("---\ntitle: Alpha\nverification: per-task\n---\n\n"
          "## Problem\n\nAlgo.\n\n"
          "## Tasks\n\n"
          "### 1. Primeiro grupo\n\n"
          "Uma linha de prosa dentro de `## Tasks`, que tambem tem de voltar.\n\n"
          "- [ ] 1.1 primeira\n      files: a.py, b.py\n      verify: pytest\n"
          "- [x] 1.2 segunda\n\n"
          "### 2. Segundo grupo\n\n"
          "- [!] 2.1 terceira — blocked: esperando review\n\n"
          "- [ ] [P] quarta sem id\n\n"
          "## Outcome\n\n")

    # THE FIXTURE IS THE SHAPE OF A REAL DOCUMENT, not a minimal one. Three properties, each
    # from a way this repository's own specs really look: an accented title, because the
    # harness language is pt-BR and an accent is where a title projection loses bytes if it
    # ever re-encodes; `### N.` groups with prose inside `## Tasks`, because 49 of 68 specs
    # carry groups and that is precisely the structure the retired sub-issue mapping dropped;
    # and task metadata lines, because they are what a split is most likely to cut through.
    CANONICAL = (
        "---\nslug: alpha\ntitle: Avaliar o fluxo de criação de specs\ndate: 2026-01-01\n"
        "verification: per-section\n---\n\n"
        "# Avaliar o fluxo de criação de specs\n\n"
        "## Problem\n\nO documento não volta como entrou.\n\n"
        "## Tasks\n\n"
        "### 1. Primeiro grupo\n\n"
        "Uma linha de prosa dentro de `## Tasks`, que também tem de voltar.\n\n"
        "- [ ] 1.1 primeira\n      files: a.py, b.py\n      verify: pytest\n"
        "- [x] 1.2 segunda\n\n"
        "### 2. Segundo grupo\n\n"
        "- [!] 2.1 terceira — blocked: esperando revisão\n\n"
        "## Outcome\n\n")

    # The same document over GitHub's 65,536 ceiling. This is the case the title projection
    # makes newly interesting: the frontmatter and the `# <TITLE>` heading it removes both
    # live in the HEAD chunk, which is exactly the chunk a spill cuts. Two of this
    # repository's specs are over the ceiling as whole documents, one of them an active plan.
    BIG = CANONICAL.replace(
        "## Outcome\n\n",
        "### 3. Grupo grande\n\n"
        + "".join(f"- [ ] 3.{i} tarefa com acentuação — número {i}\n"
                  for i in range(1, 2600))
        + "\n## Outcome\n\n")

    def _store(self, chunks: list[tuple[str, bool]]) -> str:
        """What comes back after a store-and-reload, with each part CRLF'd on its own."""
        wrapped = [hybrid_wrap(chunks[0][0], len(chunks))] + [
            hybrid_wrap_part(i, len(chunks), c, eol)
            for i, (c, eol) in enumerate(chunks[1:], start=2)]
        stored = [w.replace("\n", "\r\n") for w in wrapped]
        head, parts = hybrid_unwrap(stored[0])
        self.assertEqual(parts, len(chunks),
                         "the marker declared a different part count than the document has "
                         "— a reader would stop early or ask for one too many")
        back = [(head, False)]
        for body in stored[1:]:
            index, chunk, eol = hybrid_unwrap_part(body)
            self.assertTrue(index, "a continuation comment did not read back as one")
            back.append((chunk, eol))
        return hybrid_join(back)

    def test_a_one_part_document_round_trips_byte_for_byte(self):
        # ONE PART — the case every spec in this repository but two takes.
        whole = hybrid_split(self.DOC, GH_PART_MAX)
        self.assertEqual(len(whole), 1)
        self.assertEqual(self._store(whole), self.DOC)

    def test_a_spilled_document_joins_back_byte_for_byte(self):
        # MANY PARTS, forced with a ceiling small enough that this fixture spills. A real
        # spill is a 70 KB document and would make the check unreadable; what a split has to
        # survive is the same either way, and a small ceiling exercises MORE boundaries per
        # character, including cuts that land inside a group and inside a task's own metadata
        # block.
        spilled = hybrid_split(self.DOC, 90)
        self.assertGreaterEqual(len(spilled), 3,
                                "a 90-character ceiling did not exercise the multi-part path")
        for chunk, _ in spilled:
            self.assertLessEqual(len(chunk), 90,
                                 "a chunk came back over the ceiling it was split to")
        self.assertEqual(self._store(spilled), self.DOC)

    def test_a_line_longer_than_one_part_survives_the_split_without_hanging(self):
        # The pathological single line longer than a whole part. It must not hang and it must
        # not lose a byte; nothing in this repository takes this branch, and a split that
        # could not make progress would take it as an infinite loop rather than as an error.
        long_line = "x" * 250 + "\n"
        cut = hybrid_split(long_line, 90)
        self.assertEqual(hybrid_join(cut), long_line)

    def test_a_rebuilt_document_reparses_to_the_same_tasks(self):
        # A part joined back must reparse to the same tasks — the shared derivation is the
        # only thing that reads state, so this is what "identical" means to every caller
        # downstream.
        tasks = parse_tasks(self.DOC)
        tasks2 = parse_tasks(self._store(hybrid_split(self.DOC, 90)))
        self.assertEqual(len(tasks2), len(tasks))
        for before, after in zip(tasks, tasks2):
            with self.subTest(task=before["id"] or before["index"]):
                b = {k: before[k] for k in HYBRID_TASK_SEMANTIC_KEYS}
                a = {k: after[k] for k in HYBRID_TASK_SEMANTIC_KEYS}
                self.assertEqual(a, b)

    def test_an_ordinary_comment_is_not_read_as_a_continuation_part(self):
        # A comment a human left on a spec issue is not a document part. The reverse of the
        # marker rule one level up: a repo's issues belong to its humans, and a backend that
        # read every comment as its own storage would splice a note into the middle of the
        # spec.
        index, _, _ = hybrid_unwrap_part("Concordo, mas a task 2.1 depende da 1.2.\n")
        self.assertFalse(index)

    def test_hybrid_short_title_cuts_on_a_word_boundary_and_marks_the_cut(self):
        # THE TITLE IS CUT, THE DOCUMENT IS NOT. The tracker caps a title; the body is the
        # only half `parse_tasks` ever reads. This repository's own longest task line is 946
        # characters, so the cut is exercised on a length it really carries.
        long_text = "9.9 " + " ".join(f"palavra{i:03d}" for i in range(120))
        short = hybrid_short_title(long_text)
        self.assertLessEqual(len(short), HYBRID_TITLE_MAX)
        self.assertTrue(short.endswith("…"))
        self.assertTrue(long_text.startswith(short[:-1].rstrip()),
                        "a cut title is not a prefix of the line it came from")

    def test_hybrid_short_title_leaves_a_title_that_already_fits_untouched(self):
        self.assertEqual(hybrid_short_title("9.9 curta"), "9.9 curta")

    def test_the_big_fixture_actually_crosses_the_github_body_ceiling(self):
        self.assertGreater(len(self.BIG), GH_BODY_MAX,
                           "the over-ceiling fixture does not reach the ceiling it exists "
                           "to cross")

    def test_title_projection_removes_the_duplicated_title_and_is_reversible(self):
        # THE TITLE PROJECTION, on the shape `new` actually stamps. What the store holds must
        # carry neither `title:` nor the `# <TITLE>` heading, and putting the native title
        # back must return the document byte for byte — the same obligation the body is held
        # to, on the one field that is no longer inside it.
        proj = hybrid_title_split(self.CANONICAL)
        self.assertIsNotNone(
            proj, "the capture form's own shape was refused by the title projection — every "
                  "spec `new` creates would be stored with a duplicated title")
        stored, native = proj
        self.assertNotIn("title:", stored)
        self.assertNotIn(f"# {native}", stored)
        self.assertEqual(native, str(parse_frontmatter(self.CANONICAL).get("title", "")).strip())
        self.assertEqual(hybrid_title_join(stored, native), self.CANONICAL)

    def test_title_projection_refuses_a_document_outside_the_capture_shape(self):
        # A document the projection REFUSES is stored whole, and a read must not then graft a
        # second title onto it. `DOC` is exactly that shape: no `slug:`, no heading.
        self.assertIsNone(hybrid_title_split(self.DOC))
        self.assertEqual(hybrid_title_join(self.DOC, "whatever the tracker says"), self.DOC)

    def test_round_trip_is_identical_across_github_and_azure_boards_ceilings(self):
        # THE SAME ROUND TRIP, AGAINST BOTH EXTERNAL BACKENDS — each with the ceiling it
        # really passes to `hybrid_split`: `github` splits at GH_PART_MAX, `azure-boards`
        # hands None and gets one chunk. Two stores that serialise a title differently is the
        # drift `spec-backend.md` forbids, and it is cheap to refute here: the projection, the
        # wrap, the split and the reassembly are the whole write path, and none of it needs a
        # network.
        for backend_name, ceiling in (("github", GH_PART_MAX), ("azure-boards", None)):
            for label, source in (("one part", self.CANONICAL), ("over the ceiling", self.BIG)):
                with self.subTest(backend=backend_name, doc=label):
                    stored, native = hybrid_project(source)
                    self.assertEqual(native,
                                     str(parse_frontmatter(source).get("title", "")).strip())
                    self.assertNotIn("title:", stored.split("\n---\n", 1)[0])
                    rebuilt = hybrid_title_join(self._store(hybrid_split(stored, ceiling)),
                                               native)
                    self.assertEqual(rebuilt, source)

    def test_a_quoted_title_is_refused_by_the_projection(self):
        # A QUOTED title is refused, and this one was found by the corpus rather than by
        # reasoning. `title: "…"` parses to the same string with the quotes gone, so a rebuild
        # from the value writes an unquoted line and the document comes back two characters
        # short — 4 of this repository's 73 specs quote their title, and all four failed the
        # byte-for-byte round trip before the raw line was checked instead of the parsed value.
        quoted = self.CANONICAL.replace(
            "title: Avaliar o fluxo de criação de specs\n",
            'title: "Avaliar o fluxo de criação de specs"\n', 1)
        self.assertIsNone(hybrid_title_split(quoted))

    def test_a_title_over_the_trackers_ceiling_is_refused(self):
        # A title the tracker would cut is refused, because a cut title is now a renamed spec.
        long_title = ("---\nslug: alpha\ntitle: " + "t" * (HYBRID_TITLE_MAX + 1) +
                     "\ndate: 2026-01-01\n---\n\n# " + "t" * (HYBRID_TITLE_MAX + 1) +
                     "\n\n## Problem\n\nAlgo.\n")
        self.assertIsNone(hybrid_title_split(long_title))

    def test_the_marker_fold_moves_the_capture_date_out_of_the_basename(self):
        # The marker fold is the only thing that moves a capture date out of a basename.
        folded = legacy_marker_fold("2026-07-25-alpha.md", self.CANONICAL)
        self.assertIsNotNone(folded)
        self.assertEqual(folded[0], "alpha.md")
        # The basename's copy is never allowed to win over a `date:` the document already
        # declares.
        self.assertEqual(str(parse_frontmatter(folded[1]).get("date", "")), "2026-01-01")

    def test_the_marker_fold_carries_the_basenames_date_when_the_document_has_none(self):
        # The prefix is the only copy of the capture date, so dropping it without moving it
        # would lose it outright.
        undated = self.CANONICAL.replace("date: 2026-01-01\n", "", 1)
        folded = legacy_marker_fold("2026-07-25-alpha.md", undated)
        self.assertIsNotNone(folded)
        self.assertEqual(str(parse_frontmatter(folded[1]).get("date", "")), "2026-07-25")

    def test_the_marker_fold_does_not_fire_on_an_already_folded_basename(self):
        undated = self.CANONICAL.replace("date: 2026-01-01\n", "", 1)
        self.assertIsNone(legacy_marker_fold("alpha.md", undated))


class StoreSelection(unittest.TestCase):
    def setUp(self):
        backends_mod._BACKEND_CACHE.clear()
        self.addCleanup(backends_mod._BACKEND_CACHE.clear)

    def test_repository_hosts_select_the_external_provider(self):
        cases = (
            ("git@github.com:owner/repo.git", "github", "github.com"),
            ("https://dev.azure.com/org/project/_git/repo", "azure-boards", "dev.azure.com"),
            ("https://forge.example.test/org/repo.git", None, "forge.example.test"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            for remote, provider, host in cases:
                with self.subTest(remote=remote):
                    def current_git(_cwd, *argv, remote=remote):
                        if argv == ("rev-parse", "--show-toplevel"):
                            return tmp
                        if argv == ("remote", "get-url", "origin"):
                            return remote
                        return ""
                    with mock.patch.object(config_mod, "_git", side_effect=current_git):
                        self.assertEqual(config_mod.detect_provider(tmp), (provider, host))

    def test_the_factory_opens_the_git_store_whatever_the_host(self):
        store = mock.Mock(undecided=None)
        for provider in ("github", "azure-boards", None):
            backends_mod._BACKEND_CACHE.clear()
            with self.subTest(provider), mock.patch.object(
                    backends_mod, "load_config", return_value={
                        "provider": provider, "unknownProvider": None if provider else "forge.example.test",
                        "document": {"backend": "git"}}), \
                    mock.patch.object(backends_mod, "open_git_backend", return_value=(store, {})) as opener:
                self.assertEqual((store, {}), backends_mod.open_backend("/repo"))
                opener.assert_called_once_with("/repo")

    def test_legacy_files_configuration_refuses_before_any_local_store_is_created(self):
        with mock.patch.object(backends_mod, "load_config", return_value={
                "backend": None, "unknownBackend": "files"}):
            backend, error = backends_mod.open_backend("/repo")
        self.assertIsNone(backend)
        self.assertEqual(error["code"], "sp-backend-removed")
        self.assertEqual(error["exit"], 2)
        self.assertIn("no local store", error["message"])


class GithubResolutionCache(unittest.TestCase):
    """The cross-process resolution cache is keyed, bounded and non-authoritative."""

    def test_ssh_scp_and_https_remotes_share_one_normalized_key(self):
        keys = {
            gh_mod.normalize_github_remote(remote)
            for remote in (
                "git@github.com:Owner/Repo.git",
                "ssh://git@github.com/Owner/Repo.git",
                "https://github.com/Owner/Repo.git",
            )
        }
        self.assertEqual(keys, {"https://github.com/owner/repo"})

    def test_resolution_is_cached_and_second_process_skips_gh_repo_view(self):
        with tempfile.TemporaryDirectory() as raw:
            remote = "git@github.com:owner/repo.git"
            response = (0, json.dumps({"nameWithOwner": "owner/repo",
                                       "issues": {"totalCount": 38}}), "")
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": raw}), \
                    mock.patch.object(gh_mod, "_git", return_value=remote), \
                    mock.patch.object(gh_mod, "_gh_run", return_value=response) as gh_run:
                self.assertEqual(gh_mod.resolve_github_repo(raw)[:2], ("owner/repo", 38))
                self.assertTrue(pathlib.Path(gh_mod.github_cache_path(remote)).is_file())

                gh_run.reset_mock()
                self.assertEqual(gh_mod.resolve_github_repo(raw)[:2], ("owner/repo", 38))
                gh_run.assert_not_called()

    def test_cache_miss_is_safe_for_a_different_or_expired_remote(self):
        with tempfile.TemporaryDirectory() as raw:
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": raw}):
                remote = "https://github.com/owner/repo.git"
                gh_mod.github_cache_write(remote, "owner/repo", 38)
                self.assertEqual(gh_mod.github_cache_read("https://github.com/other/repo.git"), {})
                with mock.patch.object(gh_mod.time, "time",
                                       return_value=time.time() + gh_mod.GH_CACHE_TTL_S + 1):
                    self.assertEqual(gh_mod.github_cache_read(remote), {})

    def test_ten_cached_status_resolutions_ask_gh_nothing_and_spawn_nothing(self):
        with tempfile.TemporaryDirectory() as raw:
            # A status resolves inside a repository, whose top is found once per process; a bare
            # folder would spawn one `git rev-parse` per call and count that.
            subprocess.run(["git", "init", "-q", raw], check=True)
            remote = "git@github.com:owner/repo.git"
            response = (0, json.dumps({"nameWithOwner": "owner/repo",
                                       "issues": {"totalCount": 38}}), "")
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": raw}), \
                    mock.patch.object(gh_mod, "_git", return_value=remote), \
                    mock.patch.object(gh_mod, "_gh_run", return_value=response) as gh_run:
                gh_mod.resolve_github_repo(raw)
                gh_run.reset_mock()
                # `Popen` is what every `subprocess` call goes through; counted, not timed.
                with mock.patch.object(subprocess, "Popen", wraps=subprocess.Popen) as spawned:
                    results = [gh_mod.resolve_github_repo(raw) for _ in range(10)]
        self.assertEqual(results, [("owner/repo", 38, {})] * 10)
        self.assertEqual((gh_run.call_count, spawned.call_count), (0, 0))


if __name__ == "__main__":
    unittest.main()
