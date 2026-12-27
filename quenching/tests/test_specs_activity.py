"""The management activity feed (spec 755): append-only events the git store's write path records.

`cq specs push` collapses the store branch into one parentless commit, so the feed lives in the
tree (`specs/events/<day>/<writer>.jsonl`); these tests push and re-read it from a fresh clone."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import unittest
from unittest import mock

try:
    import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
except ModuleNotFoundError:  # package-qualified unittest invocation from the repository root
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from test_specs_git_backend import GitStoreFixture
from quenching.specs import activity, contract
from quenching.specs.parse.execution import decision_key
from quenching.specs.commands.activity import cmd_activity
from quenching.specs.commands.output import Emitter
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.git import GitBackend
from quenching.specs.backends.memory import MemoryBackend
from quenching.specs import store_loan as _store_loan  # noqa: F401  — takes `open_backend` by name
import _preimport

_preimport.command_modules()  # before `backends.open_backend` is patched

DOC = ("---\ntitle: Feed\ndate: 2026-11-29\n---\n\n# Feed\n\n## Problem\n\n"
       "A secret problem body.\n")
ANA = {"id": "ana", "name": "Ana Souza", "handles": {"github": "ana-gh"}, "roles": ["po"]}


def _fm(text: str, line: str) -> str:
    head, rest = text.split("\n---\n", 1)
    return f"{head}\n{line}\n---\n{rest}"


class DiffEvents(unittest.TestCase):
    """Only names leave the diff: keys and headings, never values or bodies."""

    def kinds(self, before, after, b_phase="plans", a_phase="plans"):
        return [(k, f) for k, f, _ in activity.diff_events(before, after, b_phase, a_phase)]

    def test_create_remove_and_the_phase_moves(self):
        self.assertEqual([("create", [])], self.kinds(None, DOC, None))
        self.assertEqual([("remove", [])], self.kinds(DOC, None, "plans", None))
        self.assertEqual([("archive", [])], self.kinds(DOC, DOC, "plans", "archive"))
        self.assertEqual([("restore", [])], self.kinds(DOC, DOC, "archive", "plans"))
        self.assertEqual([], self.kinds(DOC, DOC))

    def test_records_links_fields_and_sections_are_one_event_each(self):
        after = _fm(DOC, "approved: {date: 2026-11-29, by: session}\nepic: 749\n"
                         "tags: [\"x\"]\nstart: 2026-11-30")
        after = after.replace("A secret problem body.", "Another body.") + "\n## Tasks\n\n- [ ] 1.1 T\n"
        self.assertEqual([("record", ["approved"]), ("link", ["epic"]),
                          ("field", ["start", "tags"]), ("section", ["Problem", "Tasks"])],
                         self.kinds(DOC, after))

    def test_a_section_event_holds_the_hashes_of_the_decision_lines_the_write_added(self):
        old = DOC + "\n## Discoveries\n\n- decision: kept as it was\n"
        moved = DOC + "\n## Design\n\n- 2026-11-29 — decision: kept   as it was\n"
        self.assertNotIn("decisions", activity.diff_events(old, moved, "plans", "plans")[0][2])
        grown = moved + "- 2026-11-29 — decision: B is now in scope\n"
        [(_, _, scope)] = activity.diff_events(moved, grown, "plans", "plans")
        self.assertEqual([decision_key("- decision: B is now in scope")], scope["decisions"])
        self.assertRegex(scope["decisions"][0], "^[0-9a-f]{12}$")

    def test_team_and_area_come_from_the_frontmatter_when_declared(self):
        after = _fm(DOC, "team: core\narea: cli")
        [(_, _, scope)] = activity.diff_events(None, after, None, "plans")
        self.assertEqual({"team": "core", "area": "cli"}, scope)

    def test_a_malformed_line_is_skipped_and_counted(self):
        events, skipped = activity.parse_lines('{"id": "a", "at": "t", "kind": "create"}\nnot json\n[1]\n')
        self.assertEqual((["a"], 2), ([e["id"] for e in events], skipped))

    def test_union_and_keep_compare_lines_by_id(self):
        line = lambda i, s: json.dumps({"id": i, "at": "t", "kind": "field", "spec": s})  # noqa: E731
        base = line("a", 1) + "\n"
        local = base + line("b", 1) + "\n" + line("c", 2) + "\n"
        remote = base + line("z", 3) + "\n"
        self.assertEqual(remote + line("b", 1) + "\n" + line("c", 2) + "\n",
                         activity.union_lines(base, local, remote))
        self.assertEqual(base + line("c", 2) + "\n", activity.keep_lines(base, local, {2}))


class Recording(GitStoreFixture):
    """The store's own write path records every spec write; no command calls a logger."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, {"QUENCHING_ACTOR": ""})
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("QUENCHING_ACTOR", None)

    def build(self, backend: GitBackend) -> None:
        backend.create_spec("plans", DOC, push=False)
        info, _ = backend.read_spec(1)
        backend.write_spec(info, info["text"] + "\n## Proposal\n\nThe proposal body.\n")
        info, _ = backend.read_spec(1)
        backend.write_spec(info, _fm(info["text"], "approved: {date: 2026-11-29, by: session}"))
        info, _ = backend.read_spec(1)
        backend.write_spec(info, _fm(info["text"], "tags: [\"contract\"]\ndependsOn: [2]"))
        info, _ = backend.read_spec(1)
        backend.move_spec(info, "archive")

    def test_every_write_lands_as_events_with_names_only(self):
        backend = GitBackend(self.clone("a"))
        self.build(backend)
        events, skipped = backend.list_events()
        self.assertEqual(0, skipped)
        self.assertEqual([("create", []), ("section", ["Proposal"]), ("record", ["approved"]),
                          ("link", ["dependsOn"]), ("field", ["tags"]), ("archive", [])],
                         [(e["kind"], e["fields"]) for e in events])
        self.assertTrue(all(e["spec"] == 1 and e["actor"] is None and e["via"] is None
                            for e in events))
        raw = json.dumps(events)
        for leaked in ("fixture@example.test", "body", "session", "contract"):
            self.assertNotIn(leaked, raw)

    def test_an_added_decision_is_traced_by_hash_alone_with_who_wrote_it(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", DOC, push=False)
        for agent, text in (("1", "ship the zebra"), ("0", "drop the walrus")):
            info, _ = backend.read_spec(1)
            held = info["text"] if "## Design" in info["text"] else info["text"] + "\n## Design\n\n"
            with mock.patch.dict(os.environ, {"QUENCHING_AGENT": agent}):
                backend.write_spec(info, held + f"- decision: {text}\n")
        traced = backend.list_events()[0][1:]
        self.assertEqual([([decision_key("- decision: ship the zebra")], True),
                          ([decision_key("- decision: drop the walrus")], False)],
                         [(e["decisions"], e["agent"]) for e in traced])
        backend.push()
        files = subprocess.run(["git", "ls-tree", "-r", "--name-only", "quenching", "--",
                                activity.EVENTS_DIR], cwd=self.remote, capture_output=True,
                               text=True, check=True).stdout.split()
        raw = "".join(self.remote_file(path) for path in files)
        for leaked in ("zebra", "walrus", "ship", "drop"):
            self.assertNotIn(leaked, raw)

    def test_the_events_survive_the_collapsing_push_and_a_fresh_clone_reads_them(self):
        backend = GitBackend(self.clone("a"))
        self.build(backend)                 # the archive is a sync: one parentless commit
        backend.push()
        self.assertEqual(1, len(self.remote_log()))
        files = subprocess.run(["git", "ls-tree", "-r", "--name-only", "quenching", "--",
                                activity.EVENTS_DIR], cwd=self.remote, capture_output=True,
                               text=True, check=True).stdout.split()
        self.assertEqual(1, len(files))
        fresh = GitBackend(self.clone("b"))
        self.assertEqual(6, len(fresh.list_events()[0]))
        info, _ = fresh.read_spec(1)
        fresh.write_spec(info, info["text"] + "\n## Outcome\n\n- done\n")   # a local write
        self.assertEqual("collapsed", fresh.push()["history"])
        self.assertEqual(1, len(self.remote_log()))
        again = GitBackend(self.clone("c")).list_events()[0]
        self.assertEqual([("archive", []), ("section", ["Outcome"])],
                         [(e["kind"], e["fields"]) for e in again][-2:])
        self.assertEqual(2, len({activity.event_path(e["at"], e["id"].split("-")[1])
                                 for e in again}))

    def test_two_clones_write_their_own_files_and_both_survive(self):
        first = GitBackend(self.clone("a"))
        first.create_spec("plans", DOC)
        second = GitBackend(self.clone("b"))
        second.create_spec("plans", DOC)
        info, _ = first.read_spec(1)
        first.write_spec(info, info["text"] + "\n## Risks\n\n- one\n")
        first.push()
        info, _ = second.read_spec(2)
        second.write_spec(info, info["text"] + "\n## Risks\n\n- two\n")
        second.push()
        events = GitBackend(self.clone("c")).list_events()[0]
        self.assertEqual([(1, "create"), (2, "create"), (1, "section"), (2, "section")],
                         sorted(((e["spec"], e["kind"]) for e in events),
                                key=lambda pair: (pair[1] != "create", pair[0])))
        self.assertEqual(2, len({e["id"].split("-")[1] for e in events}))

    def test_a_dropped_spec_takes_its_events_with_it(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", DOC)
        backend.create_spec("plans", DOC)
        for spec_id in (1, 2):
            info, _ = backend.read_spec(spec_id)
            backend.write_spec(info, info["text"] + f"\n## Risks\n\n- {spec_id}\n")
        backend.push(drop=(2,))
        events = GitBackend(self.clone("b")).list_events()[0]
        self.assertEqual([(1, "create"), (2, "create"), (1, "section")],
                         [(e["spec"], e["kind"]) for e in events])

    def _lines(self) -> list[dict]:
        """Every line of the feed as the remote holds it, what no reader is given included."""
        paths = subprocess.run(["git", "ls-tree", "-r", "--name-only", "quenching", "--",
                                activity.EVENTS_DIR], cwd=self.remote, capture_output=True,
                               text=True, check=True).stdout.split()
        return [json.loads(line) for p in paths for line in self.remote_file(p).splitlines()]

    def _blob(self, path: str) -> str:
        return subprocess.run(["git", "rev-parse", f"quenching:{path}"], cwd=self.remote,
                              capture_output=True, text=True, check=True).stdout.strip()

    def test_every_write_leaves_the_trace_of_its_paths_and_no_reader_sees_it(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", DOC)
        backend.write_artifact(1, "client-name.md", "text\n")
        backend.push()
        doc, art = "specs/1.md", "specs/artifacts/1/client-name.md"
        rows = self._lines()
        self.assertEqual([("create", {activity.path_key(doc): self._blob(doc)}),
                          ("artifact", {activity.path_key(art): self._blob(art)})],
                         [(r["kind"], r["wrote"]) for r in rows])
        self.assertNotIn("client-name", json.dumps(rows))
        backend.remove_artifact(1, "client-name.md")
        info, _ = backend.read_spec(1)
        backend.move_spec(info, "archive")
        self.assertEqual([("artifact", {activity.path_key(art): None}),
                          ("archive", {activity.path_key(doc): None, activity.path_key(
                              "specs/archive/1.md"): self._blob("specs/archive/1.md")})],
                         [(r["kind"], r["wrote"]) for r in self._lines()[2:]])
        listed, skipped = GitBackend(self.clone("b")).list_events()
        self.assertEqual((["create", "archive"], 0), ([e["kind"] for e in listed], skipped))
        self.assertFalse([e for e in listed if "wrote" in e])

    def test_a_change_no_heading_shows_leaves_a_trace_and_a_write_put_back_leaves_none(self):
        backend = GitBackend(self.clone("a"))
        backend.create_spec("plans", DOC)
        info, _ = backend.read_spec(1)
        backend.write_spec(info, DOC.replace("# Feed\n", "# Feed, renamed\n"))
        backend.push()
        self.assertEqual(["create", "artifact"], [r["kind"] for r in self._lines()])
        sent = self.remote_tip()
        backend.write_artifact(1, "h.md", "text\n")
        backend.remove_artifact(1, "h.md")
        self.assertIsNone(backend.pending_state())
        self.assertEqual("unchanged", backend.push()["history"])
        self.assertEqual(sent, self.remote_tip())

    def test_the_actor_is_the_directory_person_never_the_email(self):
        backend = GitBackend(self.clone("a"))
        backend.write_config({"people": [ANA]})
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            backend.create_spec("plans", DOC, push=False)
        with mock.patch.dict(os.environ, {"GIT_AUTHOR_NAME": "Ana Souza"}):
            other = GitBackend(backend.repo_root)
            info, _ = other.read_spec(1)
            other.write_spec(info, info["text"] + "\n## Risks\n\n- r\n")
        events = GitBackend(backend.repo_root).list_events()[0]
        self.assertEqual([("ana", "env"), ("ana", "git-name")],
                         [(e["actor"], e["via"]) for e in events])

    def test_a_backend_without_a_store_refuses_the_feed(self):
        with self.assertRaises(BackendRefusal) as caught:
            MemoryBackend().list_events()
        self.assertEqual("sp-activity-unsupported", caught.exception.err["code"])



class DamagedFeed(GitStoreFixture):
    """A byte that is not UTF-8 in a feed file: no reader ends in a traceback, and the store
    keeps the bytes as they were (spec 3139)."""

    BAD = b'{"at": "2026-01-01T00:00:00Z", "id": "bad-\xff", "kind": "field", "spec": 7}\n'

    def setUp(self):
        super().setUp()
        os.environ.pop("QUENCHING_ACTOR", None)
        self.backend = GitBackend(self.clone("a"))
        self.backend.create_spec("plans", DOC)
        self.backend.push()
        [self.path] = subprocess.run(
            ["git", "ls-tree", "-r", "--name-only", "quenching", "--", activity.EVENTS_DIR],
            cwd=self.remote, capture_output=True, text=True, check=True).stdout.split()

    def held(self) -> bytes:
        return subprocess.run(["git", "cat-file", "blob", f"quenching:{self.path}"],
                              cwd=self.remote, capture_output=True, check=True).stdout

    def damage(self) -> bytes:
        """Append a damaged line to the feed file on the remote, as a hand edit would."""
        data = self.held() + self.BAD
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(self.tmp, "index")}

        def git(*args, stdin=None):
            return subprocess.run(["git", *args], cwd=self.remote, env=env, input=stdin,
                                  capture_output=True, check=True).stdout.decode().strip()
        git("read-tree", "quenching")
        blob = git("hash-object", "-w", "--stdin", stdin=data)
        git("update-index", "--add", "--cacheinfo", f"100644,{blob},{self.path}")
        tree = git("write-tree")
        git("update-ref", "refs/heads/quenching",
            git("commit-tree", tree, "-p", self.remote_tip(), "-m", "damaged"))
        return data

    def add_section(self, backend: GitBackend, heading: str) -> None:
        info, _ = backend.read_spec(1)
        backend.write_spec(info, info["text"] + f"\n## {heading}\n\n- one\n")

    def test_the_read_skips_and_counts_the_damaged_line_and_changes_nothing(self):
        data = self.damage()
        reader = GitBackend(self.clone("b"))
        events, skipped = reader.list_events()
        self.assertEqual((["create"], 1), ([e["kind"] for e in events], skipped))
        with mock.patch("quenching.specs.backends.open_backend", return_value=(reader, {})):
            code, raw = run_activity(reader.repo_root, since=None)
        self.assertEqual((0, 1), (code, json.loads(raw)["skipped"]), raw)
        self.assertEqual(data, self.held())

    def test_the_merge_at_push_keeps_the_bytes_of_the_remote_file(self):
        self.add_section(self.backend, "Risks")
        data = self.damage()
        self.backend.push()
        self.assertTrue(self.held().startswith(data), self.held())
        events, skipped = GitBackend(self.clone("b")).list_events()
        self.assertEqual((["create", "section"], 1), ([e["kind"] for e in events], skipped))

    def test_a_write_appends_to_a_damaged_file_and_keeps_its_bytes(self):
        data = self.damage()
        writer = GitBackend(self.backend.repo_root)
        writer.fetch_now()
        self.add_section(writer, "Risks")
        writer.push()
        self.assertTrue(self.held().startswith(data), self.held())
        self.assertEqual(2, len(writer.list_events()[0]))

    def test_a_write_put_back_on_a_damaged_file_leaves_nothing_to_send(self):
        data = self.damage()
        writer = GitBackend(self.backend.repo_root)
        writer.fetch_now()
        writer.write_artifact(1, "h.md", "text\n")
        writer.remove_artifact(1, "h.md")
        self.assertIsNone(writer.pending_state())
        writer.push()
        self.assertEqual(data, self.held())


def run_activity(root: str, as_json: bool = True, **flags) -> tuple[int, str]:
    buf = io.StringIO()
    args = argparse.Namespace(**{"json": as_json, "contract": None, "since": "7d", "until": None,
                                 "spec": None, "actor": None, "team": None, "area": None,
                                 "kind": None, "limit": None, **flags})
    with contextlib.redirect_stdout(buf):
        code = cmd_activity(args, root, Emitter())
    return code, buf.getvalue()


class FeedStore(GitStoreFixture):
    """A store holding three events: spec 1 created by `ana` (team core, area cli), spec 2
    created and approved by nobody of the directory."""

    def setUp(self):
        super().setUp()
        os.environ.pop("QUENCHING_ACTOR", None)
        self.backend = GitBackend(self.clone("a"))
        with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
            self.backend.write_config({"people": [ANA]})
            self.backend.create_spec("plans", _fm(DOC, "team: core\narea: cli"), push=False)
        self.backend = GitBackend(self.backend.repo_root)
        self.backend.create_spec("plans", DOC, push=False)
        info, _ = self.backend.read_spec(2)
        self.backend.write_spec(info, _fm(info["text"], "approved: {date: 2026-11-29, by: session}"))
        patcher = mock.patch("quenching.specs.backends.open_backend",
                             return_value=(self.backend, {}))
        patcher.start()
        self.addCleanup(patcher.stop)

    def payload(self, **flags) -> dict:
        code, raw = run_activity(self.backend.repo_root, **flags)
        self.assertEqual(0, code, raw)
        return json.loads(raw)


class TheReadVerb(FeedStore):
    """`cq specs activity` over a real store, every filter and the contract."""

    def test_the_contract_envelope_and_every_row_validate(self):
        obj = self.payload(contract="management/v1")
        self.assertEqual("activity", obj["kind"])
        self.assertEqual([], contract.validate(obj))
        self.assertEqual(3, obj["count"])
        for event in obj["events"]:
            self.assertEqual([], contract.validate(event, "event"))
            self.assertLessEqual({"actor", "via", "fields", "team", "area"}, set(event))

    def test_each_filter_narrows_the_feed(self):
        self.assertEqual([2], [e["spec"] for e in self.payload(kind="record")["events"]])
        self.assertEqual(["create", "record"], [e["kind"] for e in self.payload(spec="2")["events"]])
        self.assertEqual([1], [e["spec"] for e in self.payload(actor="ana")["events"]])
        self.assertEqual([1], [e["spec"] for e in self.payload(area="cli")["events"]])
        self.assertEqual([1], [e["spec"] for e in self.payload(team="core")["events"]])
        self.assertEqual(["record"], [e["kind"] for e in self.payload(limit=1)["events"]])
        self.assertEqual(0, self.payload(since="2999-01-01")["count"])
        self.assertEqual(0, self.payload(since="2000-01-01", until="2000-12-31")["count"])

    def test_the_actor_filter_takes_a_handle_or_me_like_the_other_person_filters(self):
        cfg = {"teams": [], "people": [ANA]}
        with mock.patch("quenching.specs.config.load_config", return_value=cfg):
            self.assertEqual([1], [e["spec"] for e in self.payload(actor="ana-gh")["events"]])
            with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "ana"}):
                self.assertEqual([1], [e["spec"] for e in self.payload(actor="@me")["events"]])
            with mock.patch.dict(os.environ, {"QUENCHING_ACTOR": "nobody"}):
                code, raw = run_activity(self.backend.repo_root, actor="@me")
        self.assertEqual((2, "sp-unknown-person"), (code, json.loads(raw)["code"]))

    def test_a_team_also_matches_its_members_by_the_directory(self):
        with mock.patch("quenching.specs.config.load_config",
                        return_value={"teams": [{"id": "web", "members": ["ana"]}]}):
            self.assertEqual([1], [e["spec"] for e in self.payload(team="web")["events"]])

    def test_a_bad_bound_refuses_and_the_text_names_each_event(self):
        code, raw = run_activity(self.backend.repo_root, since="yesterday")
        self.assertEqual((2, "sp-activity-bad-date"), (code, json.loads(raw)["code"]))
        code, text = run_activity(self.backend.repo_root, as_json=False)
        self.assertEqual(0, code)
        self.assertIn("record  approved  by —", text)
        self.assertIn("create  by ana  team: core  area: cli", text)


def _event(n: int) -> dict:
    """Event `n` of a busy minute: two events share each second, as one write's do."""
    return {"id": f"e{n}", "at": f"2026-12-01T10:{n // 120:02d}:{n // 2 % 60:02d}Z",
            "kind": "field", "spec": n, "actor": None, "via": None, "fields": ["tags"]}


class ABusyPeriod(FeedStore):
    """A period above the default limit keeps its newest events and declares the cut (spec 2521)."""

    EVENTS = 1000

    def setUp(self):
        super().setUp()
        rows = [_event(n) for n in range(self.EVENTS)]
        patcher = mock.patch.object(self.backend, "list_events", return_value=(rows, 0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def cli(self, *argv: str) -> dict:
        from quenching.specs.commands.cli import build_parser
        args = build_parser()[0].parse_args(["activity", "--since", "2026-12-01", "--json", *argv])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(0, cmd_activity(args, self.backend.repo_root, Emitter()))
        return json.loads(buf.getvalue())

    def test_the_default_keeps_the_newest_in_order_and_counts_the_rest(self):
        obj = self.cli("--contract", contract.DEFAULT)
        self.assertEqual(list(range(900, 1000)), [e["spec"] for e in obj["events"]])
        self.assertEqual((100, 900), (obj["count"], obj["omitted"]))
        self.assertEqual([], contract.validate(obj))

    def test_the_mcp_answer_holds_the_newest_event_whole(self):
        from quenching.mcp import catalog
        obj, failed = catalog.call("specs_activity", {"since": "2026-12-01"},
                                   self.backend.repo_root)
        self.assertFalse(failed, obj)
        self.assertNotIn("truncated", obj)
        self.assertEqual((999, 900), (obj["events"][-1]["spec"], obj["omitted"]))

    def test_both_calls_the_hint_names_reach_the_older_events(self):
        hint = self.cli()["hint"]
        until = hint.split("`--until ")[1].split("`")[0]
        whole = hint.split("`--limit ")[1].split("`")[0]
        self.assertEqual(self.EVENTS, len(self.cli("--limit", whole)["events"]))
        seen, obj = {e["spec"] for e in self.cli()["events"]}, self.cli("--until", until)
        while True:
            seen |= {e["spec"] for e in obj["events"]}
            if not obj["omitted"]:
                break
            obj = self.cli("--until", obj["events"][0]["at"])
        self.assertEqual(set(range(self.EVENTS)), seen)

    def test_a_period_inside_the_limit_declares_nothing_left_out(self):
        obj = self.cli("--limit", str(self.EVENTS))
        self.assertEqual(0, obj["omitted"])
        self.assertNotIn("hint", obj)

    def test_the_text_names_the_cut_even_with_no_event_shown(self):
        for limit, shown in ((2, "(2)"), (0, "(0)")):
            _, text = run_activity(self.backend.repo_root, as_json=False, since="2026-12-01",
                                   limit=limit)
            with self.subTest(limit=limit):
                self.assertIn(shown, text.splitlines()[0])
                self.assertIn(f"{self.EVENTS - limit} older event(s) left out", text)
                self.assertNotIn("no activity recorded", text)

    def test_the_chat_snapshot_still_counts_the_whole_period(self):
        obj, err = activity.activity_payload(self.backend.repo_root, since="2026-12-01")
        self.assertEqual(({}, self.EVENTS, 0), (err, obj["count"], obj["omitted"]))


class TheMcpToolAndThePortal(FeedStore):
    """`specs_read(verb="activity")` and the verb the portal borrows serve the same payload."""

    def test_the_mcp_row_is_a_read_and_answers_in_the_contract(self):
        from quenching.mcp import catalog
        row = catalog.CATALOG["specs_activity"]
        self.assertEqual(("specs", ("activity",), "read"), (row.pillar, row.path, row.cls))
        self.assertEqual(["specs_read"], catalog.tool_names(("specs", "activity")))
        props = catalog.describe("specs_activity", row)["inputSchema"]["properties"]
        self.assertTrue({"since", "until", "spec", "actor", "team", "area", "kind", "limit",
                         "contract"} <= set(props))
        payload, failed = catalog.call("specs_activity", {"contract": contract.DEFAULT,
                                                          "kind": "create"},
                                       self.backend.repo_root)
        self.assertFalse(failed, payload)
        self.assertEqual(("activity", [1, 2]),
                         (payload["kind"], [e["spec"] for e in payload["events"]]))
        self.assertEqual([], contract.validate(payload))

    def test_the_verb_the_portal_borrows_filters_and_envelopes(self):
        # The old portal's `GET /api/activity` left with it (spec 2695); the project portal reads
        # the store only through the verbs it borrows (`quenching.specs.store_loan.verb`).
        from quenching.common.output import USAGE
        from quenching.specs import store_loan

        def get(*argv):
            code, body = store_loan.verb(self.backend.repo_root, ["activity", *argv])
            return code, body
        code, body = get("--contract", "management/v1", "--spec", "2")
        self.assertEqual(0, code, body)
        self.assertEqual(("activity", ["create", "record"]),
                         (body["kind"], [e["kind"] for e in body["events"]]))
        self.assertEqual([], contract.validate(body))
        self.assertEqual((2, "sp-activity-bad-date"), (get("--since", "soon")[0],
                                                       get("--since", "soon")[1]["code"]))
        self.assertEqual(USAGE, get("--limit", "x")[0])
        self.assertEqual(USAGE, get("--contract", "management/v9")[0])

class Bounds(unittest.TestCase):
    def test_relative_days_and_iso_forms(self):
        now = activity.datetime(2026, 11, 29, 12, 0, tzinfo=activity.timezone.utc)
        self.assertEqual("2026-11-22T12:00:00Z", activity.parse_when("7d", now))
        self.assertEqual("2026-11-15T12:00:00Z", activity.parse_when("2w", now))
        self.assertEqual("2026-11-01T00:00:00Z", activity.parse_when("2026-11-01", now))
        self.assertEqual("2026-11-01T23:59:59Z", activity.parse_when("2026-11-01", now, end=True))
        self.assertEqual("2026-11-01T10:00:00Z",
                         activity.parse_when("2026-11-01T12:00:00+02:00", now))
        with self.assertRaises(ValueError):
            activity.parse_when("soon", now)


if __name__ == "__main__":
    unittest.main()
