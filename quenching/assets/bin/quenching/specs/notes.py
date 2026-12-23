"""Notes between the agents and the people who manage the work — the pure half.

A note is `{id, at, author, agent, subject, target, refs, text, replyTo}`; `target` is
`{kind: spec|milestone|project, id}`. A read mark is `{id, at, note, reader}`: a note is unread
for a reader who has no mark of it, so a note that arrives late is still new. Both are lines of
the store's append-only logs (`GitBackend.append_log`); a note is never edited or deleted.

A `question` or a `decision` stays open until a person replies to it: a mark does not close it,
and neither does an agent's reply.

Stdlib only and imported where a note is read or written: `status` pays for it only when the
store holds one."""
from __future__ import annotations

import json

SUBJECTS = ("milestone", "dependency", "effort", "risk", "question", "decision")
ASKS = ("question", "decision")
TARGETS = ("spec", "milestone", "project")
MAX_TEXT = 600
MAX_REF = 80
# The one reader of a store with no person in `specs.people`.
STORE_READER = "store"


def _objects(texts: list[str], keys: tuple) -> list[dict]:
    """The lines of `texts` that are objects with the string `keys`, one per `id`, by
    `(at, id)`. A line a hand edit broke is skipped, never fatal."""
    rows: dict[str, dict] = {}
    for text in texts:
        for line in text.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and all(isinstance(row.get(k), str) for k in keys):
                rows.setdefault(row["id"], row)
    return sorted(rows.values(), key=lambda r: (r.get("at", ""), r["id"]))


def parse_notes(texts: list[str]) -> list[dict]:
    return [n for n in _objects(texts, ("id", "at", "subject", "text"))
            if isinstance(n.get("target"), dict) and {"kind", "id"} <= set(n["target"])]


def read_marks(texts: list[str], reader: str | None) -> set[str]:
    """The ids of the notes `reader` has a mark of; an unknown reader (None) has none."""
    return {m["note"] for m in _objects(texts, ("id", "note", "reader"))
            if reader and m["reader"] == reader}


def answered(notes: list[dict]) -> set[str]:
    """The ids a person replied to."""
    return {n["replyTo"] for n in notes if n.get("replyTo") and not n.get("agent")}


def open_ids(notes: list[dict]) -> set[str]:
    held = answered(notes)
    return {n["id"] for n in notes if n["subject"] in ASKS and n["id"] not in held}


def is_target(note: dict, kind: str, ident: str) -> bool:
    target = note["target"]
    return target.get("kind") == kind and str(target.get("id")) == str(ident)


def spec_summary(texts: list[str], spec_id) -> dict:
    """What `status` shows of one spec: the questions and decisions still open, and the replies
    its notes received. Both empty: `{}`."""
    notes = parse_notes(texts)
    mine = [n for n in notes if is_target(n, "spec", spec_id)]
    unanswered = open_ids(notes)
    out = {"open": [n for n in mine if n["id"] in unanswered],
           "answers": [n for n in mine if n.get("replyTo")]}
    return out if any(out.values()) else {}


def line_of(note: dict) -> str:
    who = note.get("author") or ("agent" if note.get("agent") else "—")
    reply = f" ↳ {note['replyTo']}" if note.get("replyTo") else ""
    return (f"{note['id']}  {note['subject']}  by {who}"
            f"{' (agent)' if note.get('agent') and note.get('author') else ''}{reply}: "
            + " ".join(note["text"].split()))
