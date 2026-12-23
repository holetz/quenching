"""Store elements — one JSON file each, beside the artifacts that belong to no spec:

    specs/artifacts/_<kind>s/<id>.json

The area is the standalone artifact one, so every sync path carries an element, an older `cq`
sharing the clone included. An element is `{"id": …, <fields>, "history": [...]}`; a history row
is `{at, actor, agent, field, from, to, why}`. JSON and not markdown because the store's
frontmatter holds flat scalars only.

This module is the part every kind shares: where an element lives, how it is parsed and rendered,
how a change is recorded and how two writers are merged. A kind is one entry of `KINDS`; the git
store reads and writes it (`list_elements`, `update_element`).

Stdlib only: the backend imports this module."""
from __future__ import annotations

import json
import re

ELEMENTS_ROOT = "specs/artifacts"
KINDS = {"milestone": "_milestones"}
# An id is a file name: what `ARTIFACT_NAME` admits, less the room `.json` takes.
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,114}$")
_SUFFIX = ".json"


def valid_id(ident: str) -> bool:
    return bool(ID_RE.match(ident or ""))


def prefix(kind: str) -> str:
    return f"{ELEMENTS_ROOT}/{KINDS[kind]}/"


def element_path(kind: str, ident: str) -> str:
    return prefix(kind) + ident + _SUFFIX


def ident_of(kind: str, path: str) -> str | None:
    """The id of an element of `kind` stored at `path`, or None when the path is no such one."""
    start = prefix(kind)
    if not path.startswith(start) or not path.endswith(_SUFFIX):
        return None
    ident = path[len(start):-len(_SUFFIX)]
    return ident if valid_id(ident) else None


def is_element_path(path: str) -> bool:
    return any(ident_of(kind, path) for kind in KINDS)


def parse(text: str | None, ident: str) -> dict | None:
    """The element of one file, its `id` taken from the file name, or None when unreadable."""
    try:
        value = json.loads(text) if text else None
    except ValueError:
        return None
    return {**value, "id": ident} if isinstance(value, dict) else None


def render(element: dict) -> str:
    return json.dumps(element, indent=2, ensure_ascii=False) + "\n"


def revise(before: dict, changes: dict, *, at: str, actor: str | None, agent: bool,
           why: str | None = None) -> tuple[dict, dict]:
    """`(element, replaced)`: `before` with `changes` applied (None clears a field), one history
    row per field whose value really changes, and the previous value of each field that held one.
    """
    out = dict(before)
    history = list(out.get("history") or [])
    replaced: dict = {}
    for field, value in changes.items():
        old = before.get(field)
        if old == value:
            continue
        if value is None:
            out.pop(field, None)
        else:
            out[field] = value
        if old is not None:
            replaced[field] = old
        history.append({"at": at, "actor": actor, "agent": agent, "field": field, "from": old,
                        "to": value, "why": why})
    if history:
        out["history"] = history
    return out, replaced


def absorb(element: dict, entries: list[dict], *, at: str, actor: str | None,
           agent: bool) -> tuple[dict, dict]:
    """`(element, discarded)` for a write that drops the configuration `entries` of an element:
    the element wins, and each value of an entry that differs from it gets a history row
    (`from` the entry's, `to` the element's). `discarded` is field -> those values."""
    discarded: dict[str, list] = {}
    for entry in entries:
        for k, v in entry.items():
            if k not in ("id", "history") and v not in (None, "", []) and v != element.get(k) \
                    and v not in discarded.get(k, []):
                discarded.setdefault(k, []).append(v)
    if not discarded:
        return element, {}
    rows = [{"at": at, "actor": actor, "agent": agent, "field": k, "from": v,
             "to": element.get(k), "why": "configuration entry dropped, the element wins"}
            for k, values in discarded.items() for v in values]
    return {**element, "history": [*(element.get("history") or []), *rows]}, discarded


def _union(*histories) -> list:
    rows: dict[str, object] = {}
    for history in histories:
        for row in history if isinstance(history, list) else []:
            rows.setdefault(json.dumps(row, sort_keys=True, ensure_ascii=False), row)
    return sorted(rows.values(),
                  key=lambda r: str(r.get("at") or "") if isinstance(r, dict) else "")


def merge(base: dict | None, mine: dict, theirs: dict) -> tuple[dict, list[dict]]:
    """`(element, conflicts)` of two writes over `base` (None when both created it), field by
    field: the side that changed a field wins; when both did, `mine` wins and the conflict names
    the value it replaced. `history` is the union of the rows of both."""
    base = base or {}
    out: dict = {}
    conflicts: list[dict] = []
    for field in {**theirs, **mine}:
        if field == "history":
            continue
        was, held, now = base.get(field), mine.get(field), theirs.get(field)
        value = now if held == was else held
        if held != was and now != was and held != now:
            conflicts.append({"field": field, "kept": held, "replaced": now})
        if value is not None:
            out[field] = value
    history = _union(base.get("history"), theirs.get("history"), mine.get("history"))
    if history:
        out["history"] = history
    return out, conflicts


def unite(entries, elements: list[dict]) -> list:
    """The declared list and the elements as one list: an element replaces the entry of its id,
    in place; the rest follow, by id. `entries` that is no list is returned as it stands when
    there is no element, so its reader still reports it."""
    if not elements:
        return entries
    by_id = {e["id"]: e for e in elements}
    out: list = []
    for entry in entries if isinstance(entries, list) else []:
        ident = str(entry.get("id") or "").strip() if isinstance(entry, dict) else ""
        if ident not in by_id:
            out.append(entry)
        elif by_id[ident] is not None:
            out.append(by_id[ident])
            by_id[ident] = None          # a repeated entry is the element's too
    return out + [by_id[i] for i in sorted(by_id) if by_id[i] is not None]


def shadowed(entries, elements: list[dict]) -> list[str]:
    """The ids declared both as an element and in the list."""
    ids = {e["id"] for e in elements}
    return sorted({str(e.get("id") or "").strip() for e in entries
                   if isinstance(e, dict)} & ids) if isinstance(entries, list) else []
