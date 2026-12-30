"""A requested spec: one somebody asked for that nobody has accepted yet (spec 3361).

The document carries `requested: {by, date, desired?, reason?}` and `requestLog`, a list of
`<day> <asked|accepted|abandoned> <note id|-> <who>`. A request is **pending** until a line says
`accepted`: its stage is `requested`, the store listing leaves it out unless asked, and every write
but its triage refuses. Pure: the caller reads the store."""
from __future__ import annotations

from quenching.common.frontmatter import parse_frontmatter

KEY, LOG = "requested", "requestLog"
# `info[TRIAGE]` marks the one document write a pending request takes besides its capture.
TRIAGE = "_triage"
ACTIONS = ("asked", "accepted", "abandoned")
TODAY, NEED = "Today", "Need"


def log_of(fm: dict) -> list[dict]:
    """The entries of `requestLog`, oldest first; a line a hand edit broke is skipped."""
    held = fm.get(LOG)
    rows = []
    for line in held if isinstance(held, list) else []:
        parts = str(line).split(" ", 3)
        if len(parts) == 4 and parts[1] in ACTIONS:
            day, action, note, who = parts
            rows.append({"date": day, "action": action, "note": None if note == "-" else note,
                         "by": None if who == "-" else who})
    return rows


def log_line(day: str, action: str, note: str | None, who: str | None) -> str:
    return f"{day} {action} {note or '-'} {who or '-'}"


def is_request(fm: dict) -> bool:
    """Whether the spec was ever asked for, accepted or not."""
    return bool(fm.get(KEY))


def pending(fm: dict) -> bool:
    """Whether it is still a request: asked for and not accepted."""
    return is_request(fm) and not any(e["action"] == "accepted" for e in log_of(fm))


def pending_text(text: str | None) -> bool:
    """`pending` of one document, parsed only when it names the key."""
    return f"\n{KEY}:" in (text or "") and pending(parse_frontmatter(text))


def refusal(spec_id) -> dict:
    """What every act on a pending request but its triage answers."""
    return {"code": "sp-spec-requested", "exit": 2, "id": spec_id,
            "message": f"spec {spec_id} is a request waiting for triage, not work yet: nothing "
                       "was written — its `triage` decides whether it becomes one"}


def situation(fm: dict, open_notes=frozenset()) -> str:
    """`requested`, `waiting-information` (asked and not yet replied), `accepted` or
    `abandoned`."""
    log = log_of(fm)
    last = log[-1] if log else None
    if any(e["action"] == "accepted" for e in log):
        return "accepted"
    if last and last["action"] == "abandoned":
        return "abandoned"
    if last and last["action"] == "asked" and last["note"] in open_notes:
        return "waiting-information"
    return "requested"


def asked_text(problem: str, heading: str) -> str:
    """What the requester wrote under `### <heading>` of `## Problem`, out of its blockquote."""
    lines = problem.splitlines()
    start = next((n + 1 for n, line in enumerate(lines) if line.strip() == f"### {heading}"), None)
    if start is None:
        return ""
    block: list[str] = []
    for line in lines[start:]:
        if line.startswith("### "):
            break
        block.append(line[2:] if line.startswith("> ") else "" if line == ">" else line)
    return "\n".join(block).strip()


def view(info: dict, open_notes=frozenset(), texts: dict | None = None) -> dict | None:
    """The request behind one spec, or None; `texts` maps a note id to its text."""
    fm = info.get("frontmatter") or {}
    if not is_request(fm):
        return None
    held = fm[KEY] if isinstance(fm[KEY], dict) else {}
    log = log_of(fm)
    asked = next((e for e in reversed(log) if e["action"] == "asked"), None)
    return {"by": held.get("by"), "date": held.get("date"), "desired": held.get("desired"),
            "situation": situation(fm, open_notes),
            "question": (texts or {}).get(asked["note"]) if asked else None,
            "reason": held.get("reason"), "log": log}
