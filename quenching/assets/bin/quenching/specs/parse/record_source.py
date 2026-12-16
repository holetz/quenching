"""Whether the frontmatter lines behind ONE record say what the reader returned for it.

`parse_frontmatter` answers with its last copy of a key and skips a line it cannot place, so a
filled dict is not proof that the document's record was read. These checks read the lines
themselves; `parse/records.py` turns an answer into a refusal (spec 2519)."""
from __future__ import annotations

import re

from quenching.common.frontmatter import BLOCK_SCALAR_RE, _split_comment, parse_frontmatter
from quenching.specs.schema import load_schema

# Records once stamped as a bare date (`approved: 2026-07-27`); archived specs still carry them.
DATED_RECORDS = ("approved", "refined", "reviewed")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
# What a record key may hold and still hold nothing. `null` is not here: the reader returns the word.
_NOTHING = ("", "{}", "{ }", '""', "''")


def _fields(name: str | None) -> list[str]:
    spec = load_schema().get("frontmatter", {}).get("records", {}).get(name)
    return (spec.get("fields") or []) if isinstance(spec, dict) else []


def _block(text: str) -> tuple[list[str], list[str]]:
    """The lines `parse_frontmatter` reads, and the ones above the first `## ` heading that it does
    not: a fence broken, moved or never closed leaves records there."""
    lines = text.splitlines()
    end = next((i for i, ln in enumerate(lines) if ln.startswith("## ")), len(lines))
    close = None
    if text.startswith("---") and lines[0].strip() == "---":
        close = next((i for i, ln in enumerate(lines) if i and ln.strip() == "---"), None)
    if close is None:
        return [], lines[:end]
    return lines[1:close], lines[close + 1:end]


def _entries(body: list[str]) -> list[tuple[str | None, str, list[str]]]:
    """`(line, value, lines beneath)` per unindented line, blanks and comments dropped. Indented
    lines above the first one come under a None line."""
    out: list[tuple[str | None, str, list[str]]] = [(None, "", [])]
    for line in body:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[:1] in (" ", "\t"):
            out[-1][2].append(line)
        else:
            out.append((line, line.partition(":")[2].strip(), []))
    return out


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _misnamed(line: str, value: str, run: list[str], name: str) -> bool:
    """An unindented line that is the record under a spelling the reader does not take: `"branch":`,
    `Branch:`, `branch {…}`, `branch plan/x`. Indentation is what continues a value, so an
    unindented line is never another key's prose."""
    m = re.match(rf"""["']?{re.escape(name)}["']?(?![\w-])\s*(.*)""", line, re.IGNORECASE)
    if not m:
        return False
    if m.group(1).startswith(":"):
        return bool(run) or _split_comment(value)[0] not in _NOTHING
    return m.group(1)[:1] in ("{", "[", "=") or ":" not in line


def _shaped(held: str, below: str, name: str) -> bool:
    """Whether a value is the record's own form, a map or a field on the line beneath: what tells it
    from prose that only opens with the same word."""
    return (held.startswith("{") and held not in _NOTHING) or (
        held == "" and below.strip().partition(":")[0].strip() in _fields(name))


def _nested(line: str | None, value: str, run: list[str], name: str) -> str | None:
    """The record written indented, under a key it does not belong to. Text a block scalar declares
    (`|`, `>`) is prose and never answers; beneath a list, a quoted value or a value ending in a
    comma, only a line shaped as the record does."""
    key = line.partition(":")[0].strip() if line is not None else None
    if BLOCK_SCALAR_RE.match(value) or name in _fields(key):
        return None
    plain = _split_comment(value)[0]
    stray = (line is None or bool(_fields(key))
             or (plain != "" and plain[0] not in "\"'[{" and not plain.endswith(",")))
    inner = re.compile(rf"""["']?{re.escape(name)}["']?\s*:(?:\s+(.*)|(\{{.*))?$""", re.IGNORECASE)
    for i, ln in enumerate(run):
        m = inner.match(ln.strip())
        if not m:
            continue
        held = _split_comment((m.group(1) or m.group(2) or "").strip())[0]
        below = run[i + 1] if i + 1 < len(run) and _indent(run[i + 1]) > _indent(ln) else ""
        if _shaped(held, below, name) or (stray and (held not in _NOTHING or below)):
            return " ".join([ln.strip(), *([below.strip()] if below else [])])
    return None


def _misread(value: str, run: list[str]) -> bool:
    """Whether the reader returned less than these lines hold: a key set twice, a map part with no
    key, or a line it stopped at."""
    rest = [ln.strip() for ln in run]
    if value:
        while rest and value.endswith(","):
            value = f"{value} {_split_comment(rest.pop(0))[0]}"
        if rest:
            return True
        parts = [p for p in value[1:-1].split(",") if p.strip()]
    else:
        base = _indent(run[0])
        if any(_indent(ln) < base for ln in run):
            return True
        parts = [ln for ln in run if _indent(ln) == base]
    keys = [p.partition(":")[0].strip() for p in parts if ":" in p]
    return len(keys) != len(parts) or len(set(keys)) != len(keys)


def record_defect(text: str, name: str) -> str | None:
    """The raw lines of a record the document holds and the reader did not return whole, or None
    when it was read, or there is none."""
    if name.casefold() not in text.casefold():
        return None
    body, outside = _block(text)
    for line, value, run in _entries(outside)[1:]:
        if line.partition(":")[0].strip() == name and _shaped(value, run[0] if run else "", name):
            return " ".join([line.strip(), *(ln.strip() for ln in run)])
    entries = _entries(body)
    copies = []
    for at, (line, value, run) in enumerate(entries):
        if line is not None and line.partition(":")[0].strip() == name and ":" in line:
            copies.append((at, line, _split_comment(value)[0], run))
        elif line is not None and _misnamed(line, value, run, name):
            return " ".join([line.strip(), *(ln.strip() for ln in run)])
        elif hidden := _nested(line, value, run, name):
            return hidden
    held = [c for c in copies if c[2] not in _NOTHING or c[3]]
    if not held:
        return _unindented(entries, copies, name)
    raw = " ".join(p.strip() for _, line, _, run in copies for p in [line, *run])
    if len(copies) > 1:
        return raw
    _, _, value, run = held[0]
    got = parse_frontmatter(text).get(name)
    if isinstance(got, dict) and got:
        return raw if _misread(value, run) else None
    if name in DATED_RECORDS and not run and _DATE_RE.fullmatch(str(got)):
        return None
    return raw


def _unindented(entries: list, copies: list, name: str) -> str | None:
    """A blank record key whose value follows it without indentation: the map itself, or its fields,
    each a key of its own. A field that is also a top-level key (`date`) does not prove it."""
    fmspec = load_schema().get("frontmatter", {})
    known = {*fmspec.get("required", []), *fmspec.get("optional", [])}
    for at, line, _, _ in copies:
        after = entries[at + 1][0] if at + 1 < len(entries) else ""
        if after.startswith(("{", "[")):
            return f"{line.strip()} {after.strip()}"
        below = []
        for nxt, _, _ in entries[at + 1:]:
            if nxt.partition(":")[0].strip() not in _fields(name):
                break
            below.append(nxt.strip())
        if any(b.partition(":")[0].strip() not in known for b in below):
            return " ".join([line.strip(), *below])
    return None
