"""What every spec store answers, as one list of cases: `CASES` runs over each store of
`test_specs_store_equality.py`, and a new store joins by adding itself there.

A case takes a `Bench` with a store that is empty, says what it expects of it, and returns what it
saw, which has to be the same on every store."""
import json
from dataclasses import dataclass, field
from typing import Callable
from unittest import TestCase

from quenching.specs.backends.base import BackendRefusal
from quenching.specs.backends.tree import TreeBackend, blob_id

AT = "2027-01-01T12:00:00Z"
F1, F2 = "20270101-00000001", "20270101-00000002"


@dataclass
class Bench:
    test: TestCase
    store: TreeBackend
    #: The store as somebody else sees it, once the writes of `store` were sent.
    other: Callable[[], TreeBackend]
    #: How messages of this store name it, and how its locators start: each becomes `<store>`.
    called: tuple[str, ...] = field(default=())
    #: The code this store gives a write over a document that moved.
    stale: str = "sp-git-stale-write"

    def said(self, value) -> str:
        """`value` with the words that are the store's own taken out."""
        text = json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)
        for word in self.called:
            text = text.replace(word, "<store>")
        return text

    def refused(self, code: str, call) -> str:
        with self.test.assertRaises(BackendRefusal) as caught:
            call()
        self.test.assertEqual(code, caught.exception.err["code"])
        return self.said(caught.exception.err)

    def info(self, spec_id: int, store: TreeBackend | None = None) -> dict:
        info, err = (store or self.store).read_spec(spec_id)
        self.test.assertEqual({}, err)
        return info


def document(title: str, problem: str = "x", records: str = "", more: str = "") -> str:
    return (f"---\ntitle: {title}\ndate: 2027-01-01\n{records}---\n\n# {title}\n\n"
            f"## Problem\n\n{problem}\n{more}")


def finding(ident: str, **more) -> dict:
    return {"id": ident, "title": f"Finding {ident}", "severity": "low", "effect": "e",
            "recommendation": "r", "source": {"stage": "session"},
            "status": {"state": "open", "at": AT, "agent": False}, **more}


def _rows(store, **asked) -> list[dict]:
    return [{k: v for k, v in row.items() if k != "path"} for row in store.list_specs(**asked)]


def documents(b: Bench):
    """Created, read, listed, rewritten, archived and restored."""
    t, s = b.test, b.store
    t.assertEqual([], s.list_specs())
    for title in ("One", "Two", "Três"):
        s.create_spec("plans", document(title))
    t.assertEqual([1, 2, 3], [r["id"] for r in s.list_specs()])
    one, two = b.info(1), b.info(2)
    s.write_specs([(one, one["text"] + "\none\n"), (two, two["text"] + "\ntwo\n")])
    s.write_spec(one, one["text"] + "\nagain\n")        # its `info` followed the first write
    t.assertTrue(b.info(1)["text"].endswith("\nagain\n"))
    s.move_spec(b.info(1), "archive")
    s.move_spec(b.info(3), "archive")
    s.move_spec(b.info(3), "plans")
    t.assertEqual([(2, "plans"), (3, "plans"), (1, "archive")],
                  [(r["id"], r["phase"]) for r in s.list_specs()])
    t.assertEqual([1], [i["id"] for i in s.read_archived_marked("again")])
    t.assertEqual([], s.read_archived_marked("nowhere"))
    t.assertEqual(["1", "9"], list(s.read_specs([1, 9])))
    t.assertIsNone(s.read_specs([9])["9"])
    s.rewrite_specs(lambda docs: {"2": docs["2"]["text"] + "\nmoved\n"})
    return b.said([_rows(s), _rows(s, lean=True), _rows(s, phase="archive"), sorted(s.documents()),
                   s.archive_key(), s.read_spec(9)[1],
                   {i: info["_version"] for i, info in s.read_specs([1, 2, 3]).items()}])


def refusals_of_a_document(b: Bench):
    """A write over what moved, over nothing, and with an id that is taken."""
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    first, second = b.info(1), b.info(1)
    s.write_spec(first, document("One", "mine"))
    stale = b.refused(b.stale, lambda: s.write_spec(second, document("One", "late")))
    t.assertIn("read the spec", stale)
    said = [stale] if b.stale == "sp-git-stale-write" else []       # the other stores say it in their own words
    t.assertIn("mine", b.info(1)["text"])
    ghost = {**first, "id": 7}
    said.append(b.refused("sp-unknown-id", lambda: s.write_spec(ghost, document("x"))))
    said.append(b.refused("sp-unknown-id", lambda: s.move_spec(ghost, "archive")))
    said.append(b.refused("sp-git-id-taken", lambda: s.create_spec("plans", document("x"), 1)))
    s.create_spec("plans", document("Nine"), 9)
    s.create_spec("plans", document("Next"))
    t.assertEqual([1, 9, 10], [r["id"] for r in s.list_specs()])
    return said


def a_refused_write_leaves_nothing(b: Bench):
    """A text that no store can hold (half of a surrogate pair) refuses, and what was there stays."""
    t, s = b.test, b.store
    s.write_config({"k": "held"})
    s.write_artifact(None, "a.md", "held")
    s.create_spec("plans", document("One"))
    for call in (lambda: s.write_config({"k": "\udcff"}), lambda: s.write_artifact(None, "a.md", "\udcff"),
                 lambda: s.write_spec(b.info(1), document("One", "\udcff")),
                 lambda: s.create_spec("plans", document("Two", "\udcff"))):
        with t.assertRaises(UnicodeEncodeError):
            call()
    return b.said([s.read_config(), s.read_artifact(None, "a.md"), b.info(1)["text"], _rows(s),
                   [e["kind"] for e in s.list_events()[0]]])


def an_archive_with_its_outcome(b: Bench):
    """One write moves the spec and says how it ended, only over what was read."""
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    late, read = b.info(1), b.info(1)
    s.move_spec(read, "archive", read["text"].replace("---\n\n# One", "outcome: done\n---\n\n# One"))
    t.assertEqual(("archive", "done"), (b.info(1)["phase"], b.info(1)["frontmatter"]["outcome"]))
    b.refused(b.stale, lambda: s.move_spec(late, "archive", late["text"] + "\nmine\n"))
    b.refused(b.stale, lambda: s.move_spec(late, "plans", late["text"] + "\nmine\n"))
    return b.said([b.info(1)["text"], [e["kind"] for e in s.list_events()[0]]])


def pending_requests(b: Bench):
    """A request nobody triaged is out of the list, is read by its id, and takes no write."""
    t, s = b.test, b.store
    s.create_spec("plans", document("Asked", records="requested: {by: ana, date: 2027-01-01}\n"))
    t.assertEqual(([], [1]), (s.list_specs(), [r["id"] for r in s.list_specs(requests=True)]))
    t.assertEqual(([], [1]), (s.list_specs(lean=True),
                              [r["id"] for r in s.list_specs(lean=True, requests=True)]))
    info = b.info(1)
    return [b.refused("sp-spec-requested", call) for call in (
        lambda: s.write_spec(info, document("Other")), lambda: s.move_spec(info, "archive"),
        lambda: s.write_spec_now(1, lambda _: document("Other")),
        lambda: s.rewrite_specs(lambda _: {"1": document("Other")}))]


def imports(b: Bench):
    """Many documents under their own ids, the configuration and the record of the move."""
    t, s = b.test, b.store
    t.assertIsNone(s.migration_record())
    items = [(4, "plans", document("Four")), (2, "archive", document("Two"))]
    record = {"provider": "github", "date": "2027-01-01", "specs": {"4": "h4"}}
    written = s.import_specs(items, config={"card": "none"}, record=record)
    t.assertEqual(["specs/4.md", "specs/archive/2.md"], written)
    t.assertEqual([], s.import_specs(items))
    other = [(4, "plans", document("Changed"))]
    t.assertEqual([4], s.import_conflicts(other))
    said = b.refused("sp-git-id-taken", lambda: s.import_specs(other))
    s.create_spec("plans", document("Five"))
    t.assertEqual([4, 5, 2], [r["id"] for r in s.list_specs()])
    return [said, s.migration_record(), s.read_config()]


def sections(b: Bench):
    """A section holds what its reader cut from the document, fences and sub-headings included."""
    more = "\n## Design\n\n```\n## not a heading\n```\n\n### Sub\n\ny\n\n## Tasks\n\n- [ ] 1.1 Do\n"
    b.store.create_spec("plans", document("One", more=more))
    info = b.info(1)
    b.test.assertEqual(["Problem", "Design", "Tasks"], list(info["sections"]))
    return b.said([info["sections"], info["tasks"], info["stage"], info["frontmatter"]])


def chosen_sections(b: Bench):
    """A few sections of every spec, with no document handed over."""
    t, s = b.test, b.store
    s.create_spec("plans", document("One", "first", more="\n## Risks\n\n\n## Design\n\n    code\n\n### S\n"))
    s.create_spec("plans", document("Two", "second"))
    s.create_spec("plans", document("Asked", records="requested: {by: ana, date: 2027-01-01}\n"))
    s.move_spec(b.info(2), "archive")
    everything = s.read_sections(["Problem", "Design", "Risks"])
    t.assertEqual({1: {"Problem": "first", "Design": "    code\n\n### S", "Risks": ""},
                   2: {"Problem": "second"}}, everything)
    t.assertEqual({2: {"Problem": "second"}}, s.read_sections(["Problem"], "archive"))
    t.assertEqual({1: {}}, s.read_sections(["Nowhere"], "plans"))
    return b.said(everything)


def artifacts(b: Bench):
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    s.write_artifact(1, "b.md", "b\n")
    s.write_artifact(1, "a.md", "a\n")
    s.write_artifact(1, "a.md", "ação\n")
    s.write_artifact(None, "loose.md", "l\n")
    t.assertEqual(["a.md", "b.md"], [r["name"] for r in s.list_artifacts(1)])
    t.assertEqual((["loose.md"], "ação\n"),
                  ([r["name"] for r in s.list_artifacts()], s.read_artifact(1, "a.md")))
    s.remove_artifact(1, "b.md")
    t.assertEqual({1: "ação\n"}, s.read_spec_artifacts("a.md"))
    return [b.refused("sp-artifact-unknown", lambda: s.read_artifact(1, "b.md")),
            b.refused("sp-artifact-unknown", lambda: s.remove_artifact(1, "b.md")),
            b.refused("sp-unknown-id", lambda: s.list_artifacts(5)),
            b.refused("sp-artifact-name", lambda: s.write_artifact(1, "../a", "x")),
            b.said(s.list_artifacts(1)[0]["spec"])]


def an_artifact_with_its_document(b: Bench):
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    s.update_element("okr", "o1", lambda _, specs: ({"id": "o1", "name": "O"}, None))
    seen = []

    def change(doc, artifact, held, specs):
        seen.append([artifact, [o["id"] for o in held], specs])
        return doc + "\nlinked\n", '{"rows": []}\n'

    s.update_spec_artifact(1, "okr.json", change)
    s.update_spec_artifact(1, "okr.json", lambda doc, artifact, held, specs:
                           seen.append(artifact))
    t.assertEqual((True, '{"rows": []}\n'),
                  (b.info(1)["text"].endswith("linked\n"), s.read_artifact(1, "okr.json")))
    return [seen, b.refused("sp-unknown-id", lambda: s.update_spec_artifact(8, "okr.json", change))]


def element_writes(b: Bench):
    """One, several, and one whose write changes the configuration too."""
    t, s = b.test, b.store
    t.assertEqual(([], []), s.list_elements("milestone"))
    s.update_element("milestone", "m1", lambda held, specs: (
        {"id": "m1", "name": "First", "held": held}, {**specs, "card": "none"}))
    s.update_elements("milestone", lambda held, specs: (
        {"m1": {**held["m1"], "name": "1st"}, "m2": {"id": "m2", "name": "Second"}}, specs), "two")
    s.update_element("project", "p1", lambda held, specs: ({"id": "p1", "name": "P"}, None))
    t.assertEqual(["1st", "Second"], [e["name"] for e in s.list_elements("milestone")[0]])
    t.assertEqual({"card": "none"}, s.read_config())
    return [s.list_elements(kind) for kind in ("milestone", "project", "okr")] + [
        s.read_elements("milestone")]


def a_batch_is_whole_or_nothing(b: Bench):
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    s.create_spec("plans", document("Two"))
    s.move_spec(b.info(2), "archive")
    project = {"p1": lambda held, specs: ({"id": "p1", "name": "P"}, None)}
    with t.assertRaises(BackendRefusal) as caught:
        s.write_batch({1: lambda text: text + "\nq\n", 9: lambda text: text}, project, "place")
    t.assertEqual(([], False), (s.list_elements("project")[0], "\nq\n" in b.info(1)["text"]))
    seen = []
    s.write_batch({1: lambda text: text + "\nq\n"}, project, "place",
                  check=lambda specs, milestones: seen.append([specs, sorted(milestones)]))
    t.assertIn("\nq\n", b.info(1)["text"])
    return [b.said(caught.exception.err), s.list_elements("project"), seen]


def findings(b: Bench):
    """Filed, taken by a spec, closed with it, opened again and dismissed."""
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    t.assertEqual({}, s.add_findings({F1: finding(F1), F2: finding(F2)}, lambda _: True))
    t.assertEqual([F1], list(s.add_findings({F1: finding(F1)}, lambda _: False)))
    seen = [s.list_findings()]

    def to(state, closed=False, **more):
        return lambda held, left, phases, proof: (
            seen.append([left, phases, proof]) or {**held, "status": {"state": state, "at": AT, "agent": False, **more}},
            closed)

    s.update_finding(F1, to("spec", ref=1))
    seen.append(s.list_findings(spec=1))
    near = s.near_findings(finding(F2))
    near.pop("more", None)                          # said only where no local index answers
    seen.append(near)
    s.write_spec(info := b.info(1), info["text"].replace("---\n\n# One", "outcome: done\n---\n\n# One"))
    s.move_spec(b.info(1), "archive")
    t.assertEqual([F1], [f["id"] for f in s.ended_findings])
    seen.append([s.ended_findings, s.unsettled_findings])
    s.update_finding(F2, to("dismissed", closed=True, why="no"), proof=1)
    seen.append(s.list_findings(closed=True, log=True, before_log=True))
    t.assertEqual([], s.list_findings()["open"])
    s.update_findings([F2], lambda ident, *view: to("open")(*view))
    t.assertEqual([F2], [f["id"] for f in s.list_findings()["open"]])
    with t.assertRaises(ValueError):                # a change that refuses leaves the finding alone
        s.update_finding(F2, lambda *_: (_ for _ in ()).throw(ValueError()))
    return b.said([*seen, s.end_findings(), s.list_findings(ident=F2)])


def a_repair_takes_its_findings(b: Bench):
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    s.add_findings({F1: finding(F1)}, lambda _: True)
    seen = []

    def change(doc, held, phases, look):
        seen.append([held, phases, look(7)])
        return doc + "\nrepaired\n", {F1: {**held[F1][0], "status": {"state": "spec", "ref": 1}}}

    s.open_repair(1, change)
    t.assertTrue(b.info(1)["text"].endswith("repaired\n"))
    return b.said([seen, s.list_findings(spec=1),
                   b.refused("sp-unknown-id", lambda: s.open_repair(7, change))])


def notes(b: Bench):
    """Two logs of lines that are only ever added, a damaged byte among them."""
    t, s = b.test, b.store
    t.assertEqual([], s.read_log("notes"))
    for ident in ("n1", "n2"):
        s.append_log("notes", AT, lambda writer, ident=ident: [{"id": ident, "text": "é\udcff"}])
    s.append_log("reads", AT, lambda writer: [{"id": "r1"}])
    lines = "".join(s.read_log("notes")).splitlines()
    t.assertEqual(["n1", "n2"], [json.loads(line)["id"] for line in lines])
    return b.said([lines, s.read_log("reads")])


def events(b: Bench):
    """Every write leaves the events of what it changed, and a refused one leaves none."""
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    s.write_spec(info := b.info(1), info["text"].replace("x\n", "y\n"))
    s.write_artifact(1, "h.md", "h\n")
    s.update_element("milestone", "m1", lambda *_: ({"id": "m1", "name": "M"}, None))
    with t.assertRaises(BackendRefusal):
        s.write_artifact(1, "../h", "h\n")
    s.move_spec(b.info(1), "archive")
    held, skipped = s.list_events()
    t.assertEqual(0, skipped)
    t.assertEqual(["create", "section", "archive"],
                  [e["kind"] for e in held if e["kind"] in ("create", "section", "archive")])
    t.assertEqual(held, s.list_events(since="2027-01-01", until="2027-01-01")[0])
    t.assertEqual([], s.list_events(since="2027-01-02")[0])
    return b.said([held, s.events_key()])


def configuration(b: Bench):
    t, s = b.test, b.store
    t.assertEqual(({}, {}), (s.read_config(), s.held_config()))
    s.write_config({"card": "none", "people": [{"id": "ana", "name": "Ana"}]})
    s.update_config(lambda specs: {**specs, "flow": {"wip": 2}})
    t.assertEqual({"wip": 2}, s.read_config()["flow"])
    t.assertEqual(s.read_config(), s.held_config())
    return [s.read_config(), s.config_read]


def the_newest_state(b: Bench):
    """What one writer sent is what the other reads and writes over."""
    t, s = b.test, b.store
    s.create_spec("plans", document("One"))
    other = b.other()
    other.write_spec_now(1, lambda info: info["text"] + "\ntheirs\n")
    t.assertIn("theirs", s.read_spec_fetched(1)["text"])
    s.write_spec_now(1, lambda info: info["text"] + "\nmine\n")
    t.assertTrue(other.read_spec_fetched(1)["text"].endswith("\ntheirs\n\nmine\n"))
    t.assertIsNone(s.read_spec_fetched(5))
    s.fetch_now()
    t.assertEqual(s.read_spec_fetched(1)["text"], b.info(1)["text"])
    return [b.info(1)["text"], b.refused("sp-unknown-id", lambda: s.write_spec_now(5, lambda i: ""))]


def a_store_taken_whole(b: Bench):
    """Read whole, replaced whole and marked, each in one attempt over what was read."""
    t, s = b.test, b.store
    s.create_spec("plans", document("One", "ação"))
    s.create_spec("plans", document("Two"))
    s.move_spec(b.info(2), "archive")
    s.write_artifact(1, "a.md", "a\n")
    s.append_log("notes", AT, lambda writer: [{"id": f"{writer}-1", "at": AT, "text": "n"}])
    s.update_element("milestone", "m1", lambda held, specs: ({"id": "m1", "name": "First"}, {"card": "none"}))
    mover = b.other()
    mover.heeds_mark = False            # as the instance that moves a store is opened
    first = mover.read_whole()
    t.assertEqual(("open", {}), (first.state, first.mark))
    t.assertEqual({path: blob_id(raw) for path, raw in first.files.items()}, first.versions)
    t.assertEqual(first.versions, mover.read_whole(texts=False).versions)
    filling = {"state": "receiving", "from": "git", "move": "m"}
    fewer = {path: raw for path, raw in first.files.items() if path != "specs/1.md"}
    fewer["specs/archive/1.md"] = first.files["specs/1.md"] + b"\nmore\n"
    t.assertTrue(mover.put_once(first, filling, fewer))
    t.assertFalse(mover.put_once(first, filling, first.files), "written over a newer state")
    second = mover.read_whole()
    t.assertEqual(("receiving", filling, fewer), (second.state, second.mark, second.files))
    t.assertTrue(mover.put_once(second, None))
    third = mover.read_whole()
    t.assertEqual(("open", {}, fewer), (third.state, third.mark, third.files))
    return [first.versions, second.versions]


CASES = (documents, refusals_of_a_document, a_refused_write_leaves_nothing, an_archive_with_its_outcome,
         pending_requests, imports, sections, chosen_sections, artifacts,
         an_artifact_with_its_document, element_writes, a_batch_is_whole_or_nothing, findings,
         a_repair_takes_its_findings, notes, events, configuration, the_newest_state,
         a_store_taken_whole)
