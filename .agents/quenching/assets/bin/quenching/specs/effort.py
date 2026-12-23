"""A spec's effort: the agent's time and the human attention it asks for, two records never added.

`agentEffort: {minutes, via, by, why, date}` and `humanEffort: {decide, review, act, via, by, why,
date}`. A part of the human attention is the ceiling of a closed band (`BANDS`), so its total is a
sum of ceilings. `via` says who fixed the value, `human` or `agent`. The value that stands is the
fixed one (a person's, which no agent replaces, else an agent's), else the history's estimate,
else none ("no basis"). Pure and stdlib only; nothing here reads the store."""
from __future__ import annotations

AGENT_RECORD, HUMAN_RECORD = "agentEffort", "humanEffort"
RECORDS = (AGENT_RECORD, HUMAN_RECORD)
PARTS = ("decide", "review", "act")
BANDS = (0, 5, 15, 30, 60, 120)
# A week of work without a pause: past it, the item is not one spec.
AGENT_MAX = 7 * 24 * 60
# The one authority an agent may claim: a person said the value in the conversation.
SPOKEN_BY = "human-in-context"
NO_BASIS = "no basis"


def minutes_of(value) -> int | None:
    """A whole number of minutes, or None."""
    text = str(value).strip() if value is not None else ""
    return int(text) if text.isascii() and text.isdigit() else None


def band_of(value) -> int | None:
    """The band a part of the attention holds, or None when it is off the scale."""
    minutes = minutes_of(value)
    return minutes if minutes in BANDS else None


def fixed(rec) -> dict:
    """The record as a fixed value: empty when absent or carrying no known `via`."""
    return rec if isinstance(rec, dict) and rec.get("via") in ("human", "agent") else {}


def pinned(rec) -> bool:
    """A person fixed it."""
    return fixed(rec).get("via") == "human"


def _provenance(rec: dict, origin: str | None) -> dict:
    return {"origin": origin, **{k: rec.get(k) or None for k in ("by", "why", "date")}}


def agent_view(rec, history: dict | None = None) -> dict:
    """`{minutes, origin, by, why, date}`; `origin` None is no basis."""
    held = fixed(rec)
    if minutes_of(held.get("minutes")) is not None:
        return {"minutes": minutes_of(held["minutes"]), **_provenance(held, held["via"])}
    if history and history.get("minutes") is not None:
        return {"minutes": history["minutes"], **_provenance({}, "history")}
    return {"minutes": None, **_provenance({}, None)}


def human_view(rec, history: dict | None = None) -> dict:
    """`{decide, review, act, total, origin, by, why, date}`; `total` is None while a part is."""
    held = fixed(rec)
    parts = {k: band_of(held.get(k)) for k in PARTS}
    if any(v is not None for v in parts.values()):
        provenance = _provenance(held, held["via"])
    elif history and any(history.get(k) is not None for k in PARTS):
        parts = {k: history.get(k) for k in PARTS}
        provenance = _provenance({}, "history")
    else:
        provenance = _provenance({}, None)
    whole = all(v is not None for v in parts.values())
    return {**parts, "total": sum(parts.values()) if whole else None, **provenance}


def effort_of(info: dict, history: dict | None = None) -> dict:
    """`{agent, human}` of one spec. `history` is `{agent: …, human: …}`, the estimate that
    stands where nothing is fixed."""
    fm = info.get("frontmatter") or {}
    history = history or {}
    return {"agent": agent_view(fm.get(AGENT_RECORD), history.get("agent")),
            "human": human_view(fm.get(HUMAN_RECORD), history.get("human"))}


def agent_text(view: dict) -> str:
    if view["origin"] is None:
        return NO_BASIS
    return f"{view['minutes']} min ({view['origin']})"


def human_text(view: dict) -> str:
    if view["origin"] is None:
        return NO_BASIS
    parts = ", ".join(f"{k} {'?' if view[k] is None else view[k]}" for k in PARTS)
    total = "" if view["total"] is None else f" = {view['total']} min"
    return f"{parts}{total} ({view['origin']})"


def effort_line(effort: dict) -> str:
    """The two fields side by side, never summed."""
    return f"agent {agent_text(effort['agent'])} · attention {human_text(effort['human'])}"
