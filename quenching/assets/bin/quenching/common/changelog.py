"""The changelog entry as the one source of a release's notes (spec 2630).

A `CHANGELOG.md` keeps one `## <version>` heading per release, optionally preceded by an
`## Unreleased` heading where merges accumulate. The annotated tag, the GitHub Release and the
Azure tag all read the same body: the lines from an entry's heading to the next `## ` line of any
kind (`###` stays inside). `## X.Y.Z - date` and `## [X.Y.Z] - date` are the entry of X.Y.Z; what
this module writes stays `## X.Y.Z`."""
from __future__ import annotations

import re

HEADING_RE = re.compile(r"^##[ \t]+([^\n]*)", re.MULTILINE)
_NAME_RE = re.compile(r"(?:\[([^\]\s]+)\]|([^\s#\[\]]+))(?:[ \t]+[-–—][ \t]+\d{4}-\d{2}-\d{2})?")
_VERSIONED_RE = re.compile(r"\[?v?\d+\.\d+")
UNRELEASED = "Unreleased"


def _name(heading: re.Match) -> str | None:
    """What a `## ` line is the entry of; None for a heading that only ends the entry above it."""
    found = _NAME_RE.fullmatch(heading.group(1).strip())
    return (found.group(1) or found.group(2)) if found else None


def _span(text: str, name: str) -> tuple[int, int, int] | None:
    """(heading start, body start, body end) of the `## <name>` entry, or None."""
    headings = list(HEADING_RE.finditer(text))
    for i, m in enumerate(headings):
        if (_name(m) or "").lower() == name.lower():
            end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
            return m.start(), m.end(), end
    return None


def has_entry(text: str, version: str) -> bool:
    return any(_name(m) == version for m in HEADING_RE.finditer(text))


def entry_body(text: str, name: str) -> str | None:
    """The body of `## <name>`, stripped; None when the heading is absent."""
    span = _span(text, name)
    return None if span is None else text[span[1]:span[2]].strip()


def unreleased_body(text: str) -> str:
    return entry_body(text, UNRELEASED) or ""


def insert_entry(text: str, version: str, body: str) -> str:
    """`text` with `## <version>` carrying `body`, idempotent.

    An existing `## <version>` is left as it is. An `## Unreleased` heading is promoted in place
    (its body replaced by `body`, which the caller built from it); otherwise the entry goes before
    the first version heading, else before the first one-word `## ` heading, or at the end."""
    if has_entry(text, version):
        return text
    block = f"## {version}\n\n{body.strip()}\n\n" if body.strip() else f"## {version}\n\n"
    span = _span(text, UNRELEASED)
    if span is not None:
        return text[:span[0]] + block + text[span[2]:].lstrip("\n")
    headings = list(HEADING_RE.finditer(text))
    first = next((m for m in headings if _VERSIONED_RE.match(m.group(1))),
                 next((m for m in headings if _name(m)), None))
    if first is not None:
        return text[:first.start()] + block + text[first.start():]
    head = text.rstrip("\n")
    return (head + "\n\n" if head else "") + block


def tag_message(subject: str, body: str | None) -> str:
    """The annotated tag's message: the subject line, then the entry's body when it has one."""
    return f"{subject}\n\n{body.strip()}\n" if body and body.strip() else f"{subject}\n"
