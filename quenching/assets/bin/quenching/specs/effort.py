"""A spec's effort: the agent's time and the human attention it asks for, two records never added.

`agentEffort: {minutes, via, by, why, date}` and `humanEffort: {decide, review, act, via, by, why,
date}`. A part of the human attention is the ceiling of a closed band (`BANDS`), so its total is a
sum of ceilings. `via` says who fixed the value, `human` or `agent`. The value that stands is the
fixed one (a person's, which no agent replaces, else an agent's), else the history's estimate,
else none ("no basis").

The history's estimate (spec 2801) is the agent's time only: a p50/p85 range from the latest
measured specs of the same complexity and task count, each end scaled by the error its own
backtest observed. Human attention has no measure and no history. Pure and stdlib only; nothing
here reads the store."""
from __future__ import annotations

import bisect
import math

from quenching.specs.forecast import departure_of, percentile
from quenching.specs.schema import is_done

AGENT_RECORD, HUMAN_RECORD = "agentEffort", "humanEffort"
RECORDS = (AGENT_RECORD, HUMAN_RECORD)
PARTS = ("decide", "review", "act")
BANDS = (0, 5, 15, 30, 60, 120)
# A week of work without a pause: past it, the item is not one spec.
AGENT_MAX = 7 * 24 * 60
# The one authority an agent may claim: a person said the value in the conversation.
SPOKEN_BY = "human-in-context"
NO_BASIS = "no basis"
# The history: the latest measured specs, and the fewest of them that make a group.
RECENT, MIN_GROUP = 200, 10
BUCKETS = ((1, 3, "1-3"), (4, 7, "4-7"), (8, None, "8+"))
# What an estimate adds to the agent's view, beside `minutes`.
RANGE = ("p50", "p85", "method", "group", "samples", "examples", "backtest")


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


def complexity_of(info: dict) -> str | None:
    rec = (info.get("frontmatter") or {}).get("priority")
    value = rec.get("complexity") if isinstance(rec, dict) else None
    return str(value).strip().lower() or None if value else None


def bucket_of(info: dict) -> str | None:
    """The band of the spec's task count; None with no task."""
    count = sum(1 for t in info.get("tasks") or []
                if t.get("kind") == "task" and not t.get("dropped"))
    for low, high, name in BUCKETS:
        if count >= low and (high is None or count <= high):
            return name
    return None


def measured(archived: list[dict], events: dict) -> list[dict]:
    """The history: one row per `done` spec with a measured agent time and a departure, oldest
    first. `start`/`end` bound the instant it left, a bare day covering the whole day."""
    rows = []
    for info in archived:
        fm = info.get("frontmatter") or {}
        rec = fm.get("agentTime")
        try:
            minutes = float(rec.get("total")) if isinstance(rec, dict) else 0.0
        except (TypeError, ValueError):
            continue
        if not (is_done(fm) and 0 < minutes < math.inf):
            continue
        mine = events.get(str(info["id"]), [])
        day, via = departure_of(info, mine)
        if not day:
            continue
        at = [e["at"] for e in mine if e["kind"] == "archive"]
        rows.append({"spec": info["id"], "minutes": minutes, "complexity": complexity_of(info),
                     "tasks": bucket_of(info), "start": at[-1] if via == "event" else day,
                     "end": at[-1] if via == "event" else f"{day}T~"})
    rows.sort(key=lambda r: (r["end"], str(r["spec"])))
    return rows


def similar(rows: list[dict], complexity: str | None, tasks: str | None) -> tuple:
    """`(group, rows)`: the same complexity and task band, else the same complexity, each with at
    least `MIN_GROUP`; else `(None, [])`. It never widens to every spec."""
    same = [r for r in rows if complexity and r["complexity"] == complexity]
    narrow = [r for r in same if tasks and r["tasks"] == tasks]
    if len(narrow) >= MIN_GROUP:
        return {"complexity": complexity, "tasks": tasks}, narrow
    if len(same) >= MIN_GROUP:
        return {"complexity": complexity, "tasks": None}, same
    return None, []


def _quantiles(rows: list[dict]) -> tuple:
    values = [r["minutes"] for r in rows]
    return percentile(values, 50), percentile(values, 85)


def _scaled(quantiles: tuple, factors: tuple = (1.0, 1.0)) -> tuple[int, int]:
    """`(p50, p85)` in whole minutes, each multiplied by its factor."""
    low = max(1, round(quantiles[0] * factors[0]))
    return low, max(low, math.ceil(quantiles[1] * factors[1] - 1e-9))


def _factors(ratios: list[tuple]) -> tuple:
    """What the p50 and the p85 are multiplied by so that half and 85% of the recent cases fall
    under them; 1 with fewer than `MIN_GROUP` cases."""
    recent = ratios[-RECENT:]
    if len(recent) < MIN_GROUP:
        return 1.0, 1.0
    return tuple(percentile([r[n] for r in recent], p) for n, p in enumerate((50, 85)))


def _share(hits: list[bool]) -> float | None:
    return round(sum(hits) / len(hits), 3) if hits else None


def _replay(cases: list[tuple]) -> dict:
    """One method over the cases `(actual, (p50, p85))`, oldest first, each scaled by the factors
    the earlier cases gave."""
    ratios, p50, p85, raw50, raw85, near = [], [], [], [], [], []
    for actual, quantiles in cases:
        low, high = _scaled(quantiles, _factors(ratios))
        plain = _scaled(quantiles)
        p50.append(actual <= low)
        p85.append(actual <= high)
        raw50.append(actual <= plain[0])
        raw85.append(actual <= plain[1])
        near.append(low / 2 <= actual <= low * 2)
        ratios.append((actual / quantiles[0], actual / quantiles[1]))
    return {"factors": _factors(ratios), "p50Coverage": _share(p50), "p85Coverage": _share(p85),
            "p50RawCoverage": _share(raw50), "p85RawCoverage": _share(raw85),
            "within2x": _share(near)}


def backtest(rows: list[dict]) -> dict:
    """Each spec predicted from the ones that left before it. The similar group stands only if
    more specs fall within 2x of its p50 than of the median of all; a tie keeps the median."""
    ends = [r["end"] for r in rows]
    similar_cases, median_cases = [], []
    for row in rows:
        prior = rows[:bisect.bisect_left(ends, row["start"])][-RECENT:]
        group, peers = similar(prior, row["complexity"], row["tasks"])
        if group:
            similar_cases.append((row["minutes"], _quantiles(peers)))
            median_cases.append((row["minutes"], _quantiles(prior)))
    own, general = _replay(similar_cases), _replay(median_cases)
    method = "similar" if (own["within2x"] or 0) > (general["within2x"] or 0) else "median"
    chosen = own if method == "similar" else general
    factors = chosen.pop("factors")
    return {"method": method, "samples": len(similar_cases),
            "calibration": {"p50": round(factors[0], 3), "p85": round(factors[1], 3)},
            **chosen, "similarWithin2x": own["within2x"], "medianWithin2x": general["within2x"]}


def estimate(rows: list[dict], info: dict) -> dict:
    """The agent history of one spec. `minutes` is the p50; with fewer than `MIN_GROUP` similar
    specs every number is None."""
    others = [r for r in rows if str(r["spec"]) != str(info.get("id"))]
    pool = others[-RECENT:]
    group, peers = similar(pool, complexity_of(info), bucket_of(info))
    if not group:
        return {"minutes": None, **dict.fromkeys(RANGE), "samples": 0, "examples": []}
    test = backtest(others)
    if test["method"] == "median":
        group, peers = {"complexity": None, "tasks": None}, pool
    p50, p85 = _scaled(_quantiles(peers),
                       (test["calibration"]["p50"], test["calibration"]["p85"]))
    examples = [{"id": r["spec"], "minutes": round(r["minutes"])} for r in peers[-3:][::-1]]
    return {"minutes": p50, "p50": p50, "p85": p85, "method": test["method"], "group": group,
            "samples": len(peers), "examples": examples, "backtest": test}


def agent_view(rec, history: dict | None = None) -> dict:
    """`{minutes, origin, by, why, date}`; `origin` None is no basis. A history adds its
    `RANGE`, also beside a fixed value."""
    held = fixed(rec)
    spread = {k: history.get(k) for k in RANGE} if history else {}
    if minutes_of(held.get("minutes")) is not None:
        return {"minutes": minutes_of(held["minutes"]), **_provenance(held, held["via"]),
                **spread}
    if history and history.get("minutes") is not None:
        return {"minutes": history["minutes"], **_provenance({}, "history"), **spread}
    return {"minutes": None, **_provenance({}, None), **spread}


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


def range_text(view: dict) -> str:
    """The history's range with what it came from; empty without one."""
    if view.get("p50") is None:
        return ""
    group = view["group"]
    named = " ".join(f"{k} {v}" for k, v in group.items() if v) or "median of all"
    like = ", ".join(f"#{e['id']} {e['minutes']}" for e in view["examples"])
    return f"p50 {view['p50']} · p85 {view['p85']} min, {view['samples']} specs ({named}): {like}"


def agent_text(view: dict) -> str:
    spread = range_text(view)
    tail = f" [{spread}]" if spread else ""
    if view["origin"] is None:
        return NO_BASIS
    return f"{view['minutes']} min ({view['origin']}){tail}"


def human_text(view: dict) -> str:
    if view["origin"] is None:
        return NO_BASIS
    parts = ", ".join(f"{k} {'?' if view[k] is None else view[k]}" for k in PARTS)
    total = "" if view["total"] is None else f" = {view['total']} min"
    return f"{parts}{total} ({view['origin']})"


def effort_line(effort: dict) -> str:
    """The two fields side by side, never summed."""
    return f"agent {agent_text(effort['agent'])} · attention {human_text(effort['human'])}"
