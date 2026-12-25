"""A create that the tracker may have accepted before failing is reported as `uncertain`, with the
title, the way to look for it and the candidates found; a clear refusal is not (spec 2939). The
real GitHub and Azure backends run over a fake `gh` / `az` runner: no process, no network."""

import argparse
import contextlib
import io
import json
import unittest
from datetime import datetime, timezone
from unittest import mock

import _paths  # noqa: F401
from test_specs_migrate_azure import front
from quenching.specs.backends import azure as az_mod
from quenching.specs.backends import github as gh_mod
from quenching.specs.commands import migrate as migrate_mod
from quenching.specs.commands.output import Emitter

ORDER = (20, 10, 30, 40)
STATES = {"plans": "Active", "archive": "Closed"}


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Tracker:
    """Fails the `at`-th create with `kind`; the item is born first unless `born` is off."""

    def __init__(self, at, kind, born=True):
        self.at, self.kind, self.born = at, kind, born
        self.items, self.calls, self.searches = [], 0, []

    def create(self, title):
        self.calls += 1
        failing = self.calls == self.at
        number = 900 + self.calls
        if not failing or self.born:
            self.items.append({"number": number, "title": title, "created": now()})
        return number, failing


class GitHub(Tracker):
    FAILURES = {"502": (1, '{"message":"Server Error"}', "gh: Server Error (HTTP 502)"),
                "timeout": (gh_mod.GH_TIMEOUT, "", "timed out"),
                "reset": (1, "", "error connecting to api.github.com"),
                "422": (1, '{"message":"Validation Failed"}', "gh: Validation Failed (HTTP 422)"),
                "login": (gh_mod.GH_NOT_AUTHENTICATED, "", "run gh auth login")}

    def run(self, cwd, *argv, stdin=None):
        if "POST" in argv:
            number, failing = self.create(json.loads(stdin)["title"])
            if failing:
                return (*self.FAILURES[self.kind], 1)
            return 0, json.dumps({"number": number}), "", 1
        self.searches.append(argv)
        rows = [{"number": i["number"], "title": i["title"], "created_at": i["created"]}
                for i in self.items]
        old = {"number": 1, "title": rows[-1]["title"] if rows else "",
               "created_at": "2020-01-01T00:00:00Z"}
        return 0, json.dumps(rows + [old]), "", 1

    def open(self):
        return gh_mod.GitHubBackend("owner/repo", ".", types={}, open_issues=0)

    @contextlib.contextmanager
    def patched(self, backend):
        with mock.patch.object(gh_mod, "_gh_run", self.run), \
                mock.patch.object(backend, "list_specs", return_value=[]), \
                mock.patch.object(backend, "_finish_create", lambda phase, number, url,
                                  fresh, chunks: url):
            yield


class Azure(Tracker):
    FAILURES = {"502": (1, "", "ERROR: 502 Server Error: Bad Gateway"),
                "timeout": (az_mod.AZ_TIMEOUT, "", "timed out"),
                "reset": (1, "", "ERROR: ('Connection aborted.', RemoteDisconnected())"),
                "422": (1, "", "ERROR: TF401320: Rule Error for field Title"),
                "login": (1, "", "ERROR: Please run 'az login' to setup account.")}

    def run(self, cwd, *argv, stdin=None):
        if "create" in argv:
            title = next(a for a in argv if a.startswith("--title=")).removeprefix("--title=")
            number, failing = self.create(title)
            if failing:
                return self.FAILURES[self.kind]
            return 0, json.dumps({"id": number}), ""
        self.searches.append(argv)
        return 0, json.dumps([{"id": i["number"], "fields": {"System.CreatedDate": i["created"]}}
                              for i in self.items
                              if f"[System.Title] = '{i['title']}'" in argv[argv.index("--wiql") + 1]
                              ]), ""

    def open(self):
        return az_mod.AzureBoardsBackend("https://dev.azure.com/org", "proj", STATES, ".",
                                         area_path="proj\\area")

    @contextlib.contextmanager
    def patched(self, backend):
        with mock.patch.object(az_mod, "_az_run", self.run), \
                mock.patch.object(backend, "list_specs", return_value=[]), \
                mock.patch.object(backend, "_az_patch", return_value={}), \
                mock.patch.object(backend, "_resolve_board_field", return_value="System.State"):
            yield


class Unknown(unittest.TestCase):
    def run_migrate(self, tracker, as_json=True):
        to = "github" if isinstance(tracker, GitHub) else "azure"
        backend = tracker.open()
        args = argparse.Namespace(json=as_json, to=to, write=True, thin_open_cards=False,
                                  accept_loss=False)
        out = io.StringIO()
        with tracker.patched(backend), \
                mock.patch.object(migrate_mod, "load_config", lambda _r: {"backend": "git"}), \
                mock.patch.object(migrate_mod, "open_git_backend", lambda _r: (front(), {})), \
                mock.patch.object(migrate_mod, f"open_{to}_backend", lambda _r: (backend, {})), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = migrate_mod.cmd_migrate(args, ".", Emitter())
        return code, json.loads(out.getvalue()) if as_json else out.getvalue()

    def test_a_502_or_a_timeout_names_the_spec_and_the_candidate(self):
        for kind_of in (GitHub, Azure):
            for kind in ("502", "timeout", "reset"):
                for at in (1, 2, 4):
                    with self.subTest(tracker=kind_of.__name__, kind=kind, at=at):
                        tracker = kind_of(at, kind)
                        code, payload = self.run_migrate(tracker)
                        entry = payload["uncertain"]
                        self.assertEqual((1, at - 1, ORDER[at - 1], [900 + at]),
                                         (code, payload["created"], entry["spec"],
                                          entry["candidates"]), payload)
                        self.assertEqual(tracker.items[-1]["title"], entry["title"])
                        self.assertIn(entry["title"], entry["find"])
                        self.assertEqual(at, tracker.calls)      # nothing was retried

    def test_an_item_never_born_has_no_candidate(self):
        for kind_of in (GitHub, Azure):
            _, payload = self.run_migrate(kind_of(2, "502", born=False))
            self.assertEqual([], payload["uncertain"]["candidates"], kind_of.__name__)

    def test_a_clear_refusal_is_not_uncertain(self):
        for kind_of in (GitHub, Azure):
            for kind in ("422", "login"):
                with self.subTest(tracker=kind_of.__name__, kind=kind):
                    tracker = kind_of(2, kind, born=False)
                    code, payload = self.run_migrate(tracker)
                    self.assertEqual((1, 1), (code, payload["created"]), payload)
                    self.assertNotIn("uncertain", payload)
                    self.assertEqual([], tracker.searches)

    def test_the_text_answer_says_what_may_exist(self):
        for kind_of in (GitHub, Azure):
            _, said = self.run_migrate(kind_of(1, "timeout"), as_json=False)
            self.assertIn("migrated 0 of 4 specs", said)
            self.assertIn("MAY hold an item", said)
            self.assertIn("#901", said)
            self.assertIn("look for it with: ", said)


if __name__ == "__main__":
    unittest.main()
