"""Shorter MCP answers for the reads that pass 10 thousand characters (spec 2766).

It lives on the MCP surface only: the verbs, the CLI and its `--json` answer as before. Every cut
says so (`truncated`, the original size, what left) and names the one call that returns the rest,
which is never cut in turn, so a reader pays at most one call more and reads no text twice.
"""
from __future__ import annotations

import json
import re

DOC_LIMIT = 10_000
# A reviewer reads a whole diff, so only the outliers are cut.
DIFF_LIMIT = 20_000
# The sections a build rarely reads, in the order they leave a document above the limit. Problem,
# Proposal, Validation, Design and Tasks always stay.
DROPPABLE = ("Handoff", "Outcome", "Discoveries", "Alternatives Considered", "Risks",
             "Out of Scope", "Impact", "Open Decisions")

_HEADING = re.compile(r"(?m)^## (.+?)[ \t]*$")
_FENCE = re.compile(r"(?m)^(```+|~~~+).*?^\1[ \t]*$", re.S)
_DIFF = re.compile(r"(?m)^(?=diff --git )")
_DIFF_PATHS = re.compile(r"diff --git a/(.+?) b/(.+)")


def _call(tool: str, verb: str, **args) -> str:
    said = "".join(f", {key}={json.dumps(value, ensure_ascii=False)}"
                   for key, value in args.items() if value is not None)
    return f'{tool}(verb="{verb}"{said})'


def one_section(payload: dict) -> dict:
    """A read of one heading carries its body flat and again in `sections`: keep the list, the
    shape every read answers in."""
    if "body" in payload and len(payload.get("sections") or ()) == 1:
        return {k: v for k, v in payload.items() if k != "body"}
    return payload


def _sections(document: str) -> list[tuple[str, int, int]]:
    """`(heading, start, end)` of each `## ` section; a `## ` line inside a fence opens none."""
    masked = _FENCE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), document)
    heads = list(_HEADING.finditer(masked))
    ends = [h.start() for h in heads[1:]] + [len(document)]
    return [(h.group(1), h.start(), end) for h, end in zip(heads, ends)]


def document(payload: dict, root: str | None) -> dict:
    """`show` of a whole document above `DOC_LIMIT`, without the sections a build rarely reads."""
    text = payload.get("document")
    if not isinstance(text, str) or len(text) <= DOC_LIMIT:
        return payload
    spans = _sections(text)
    left, gone = len(text), []
    for name in DROPPABLE:
        if left <= DOC_LIMIT:
            break
        for heading, start, end in spans:
            # A section smaller than its own notice would not pay for the second call.
            if heading == name and end - start > 200:
                gone.append((heading, start, end))
                left -= end - start
    if not gone:
        return payload
    kept = text
    for heading, start, end in sorted(gone, key=lambda span: span[1], reverse=True):
        kept = f"{kept[:start]}## {heading}\n\n(omitted: {end - start} chars, see `rest`)\n\n{kept[end:]}"
    omitted = [{"heading": h, "chars": end - start}
               for h, start, end in sorted(gone, key=lambda span: span[1])]
    return {**payload, "document": kept, "truncated": True, "chars": len(text),
            "kept": len(kept), "omitted": omitted,
            "rest": _call("specs_read", "section", spec=payload.get("id"),
                          headings=[o["heading"] for o in omitted], root=root)}


def diff(verb: str, args: dict, payload: dict) -> dict:
    """A `history_diff` or `history_show` above `DIFF_LIMIT`, cut between files. A call that
    already names `path` or `name_only` is left whole, so the rest is asked for only once."""
    text = payload.get("output")
    if args.get("path") or args.get("name_only") or not isinstance(text, str) \
            or len(text) <= DIFF_LIMIT:
        return payload
    head, *files = _DIFF.split(text)
    kept, omitted, size = [], [], len(head)
    for chunk in files:
        found = _DIFF_PATHS.match(chunk)
        if not found:   # a quoted name has no pathspec to ask for it by
            return payload
        if size + len(chunk) <= DIFF_LIMIT:
            kept.append(chunk)
            size += len(chunk)
        else:
            omitted.append(found.groups())
    if not omitted:
        return payload
    paths = sorted({path for pair in omitted for path in pair})
    rest = _call("git_read", verb, revs=args.get("revs"), path=paths, root=args.get("root"))
    if size + len(rest) > len(text) * 0.8:
        return payload
    return {**payload, "output": head + "".join(kept), "truncated": True, "chars": len(text),
            "kept": size, "omitted_files": len(omitted), "rest": rest}
