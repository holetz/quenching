"""Flow metrics and the probabilistic forecast over the store's own history — throughput, the
Monte Carlo of "when" and "how many", the forecast against a due date, the service level
expectation (SLE) and the aging of the work in progress. The capacity of an iteration left with
the iterations (spec 2613).

No hours anywhere: the unit is the item (a spec) and the local day. A **departure** is a spec
archived with `outcome: done`, dated by its last `archive` event in the activity feed (spec 755)
or, for the history before the feed, by its `reviewed`/`pr` record. A spec archived `abandoned`
is never throughput. The policy lives in `specs.flow` (`read_flow`), completed with the defaults.

Every block that needs a sample says `status: "insufficient-history"` below `minSamples`, with
the count it has and the count it needs, and carries no number: a percentile drawn from three
items is a fabrication.

Stdlib only (`random`, never numpy): the commands import this module per call."""
from __future__ import annotations

import datetime as _dt
import random

from quenching.common.dates import local_day
from quenching.specs.iterations import _day
from quenching.specs.schema import is_done

FLOW = {"minSamples": 10, "historyDays": 90, "cycleStart": "commitment", "slePercentile": 85,
        "trials": 2000}
CYCLE_STARTS = ("commitment", "execute", "captured")
PERCENTILES = (50, 85, 95)
INSUFFICIENT = "insufficient-history"
MAX_TRIALS = 100000
# A trial that has not reached its items in ten years is counted as never reaching them.
HORIZON_DAYS = 3650
ON_TRACK, AT_RISK = 0.85, 0.5
# What a forecast by queue position takes for granted; every payload that uses one says it.
ASSUMPTION = "the scope pulls its open front in `rank` order, one queue"
_BOUNDS = {"minSamples": (1, None), "historyDays": (1, None), "slePercentile": (1, 99),
           "trials": (1, MAX_TRIALS)}


def _issue(message: str, **extra) -> dict:
    return {"code": "sp-flow-malformed", "message": message, "key": "flow", **extra}


def read_flow(values: dict) -> tuple[dict, list[dict]]:
    """`(policy, issues)`: `specs.flow` completed with `FLOW`. An unknown knob, an integer out of
    its bounds or a `cycleStart` outside `CYCLE_STARTS` is dropped and reported; the default
    stands in its place. Never refuses."""
    policy = dict(FLOW)
    raw = values.get("flow")
    if raw is None:
        return policy, []
    if not isinstance(raw, dict):
        return policy, [_issue("`flow` must be an object of knobs")]
    issues: list[dict] = []
    for name, value in raw.items():
        if name not in FLOW:
            issues.append(_issue(f"`flow.{name}` is read by nothing (known: {', '.join(FLOW)})",
                                 knob=name))
        elif name == "cycleStart":
            if value in CYCLE_STARTS:
                policy[name] = value
            else:
                issues.append(_issue(f"`flow.cycleStart` must be one of "
                                     f"{', '.join(CYCLE_STARTS)}; the default applies",
                                     knob=name))
        else:
            low, high = _BOUNDS[name]
            if isinstance(value, bool) or not isinstance(value, int) or value < low \
                    or (high is not None and value > high):
                bound = f"{low}..{high}" if high is not None else f">= {low}"
                issues.append(_issue(f"`flow.{name}` must be an integer {bound}; the default "
                                     f"{FLOW[name]} applies", knob=name))
            else:
                policy[name] = value
    return policy, issues


# -- days --------------------------------------------------------------------- #
def add_days(day: str, n: int) -> str:
    return (_dt.date.fromisoformat(day) + _dt.timedelta(days=n)).isoformat()


def days_between(start: str, end: str) -> int:
    return (_dt.date.fromisoformat(end) - _dt.date.fromisoformat(start)).days


def percentile(values: list, p: int):
    """The nearest-rank percentile `p` (1..100) of `values`; None when empty."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-p * len(ordered) // 100))
    return ordered[rank - 1]


def _record_day(fm: dict, name: str) -> str | None:
    rec = fm.get(name)
    return _day(rec.get("date")) if isinstance(rec, dict) else None


# -- the store's history ------------------------------------------------------- #
def events_by_spec(events: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for e in sorted(events, key=lambda e: (e["at"], e["id"])):
        if e.get("spec") is not None:
            out.setdefault(str(e["spec"]), []).append(e)
    return out


def departure_of(info: dict, evs: list[dict]) -> tuple[str | None, str | None]:
    """`(day, via)` of an archived spec: its last `archive` event (`event`), else its
    `reviewed.date` (`reviewed`), else its `pr.date` (`pr`), else `(None, None)`."""
    archived = [e for e in evs if e["kind"] == "archive"]
    if archived:
        return local_day(archived[-1]["at"]), "event"
    fm = info.get("frontmatter") or {}
    for name in ("reviewed", "pr"):
        day = _record_day(fm, name)
        if day:
            return day, name
    return None, None


def _earliest(candidates: list[tuple[str | None, str]]) -> tuple[str | None, str | None]:
    found = [(d, via) for d, via in candidates if d]
    return min(found) if found else (None, None)


def cycle_start(info: dict, evs: list[dict], mode: str) -> tuple[str | None, str | None]:
    """`(day, startVia)`: the earliest start signal of the mode. `captured` is the spec's date;
    `commitment` the earliest of an `approved` record event and `approved.date`, of the approval in
    force alone (the events up to the last revocation are left out); `execute` the
    earliest of a `branch`/`run` record event, a `## Tasks` write after the approval event and
    `run.date`, falling back to `commitment` when none exists."""
    fm = info.get("frontmatter") or {}
    if mode == "captured":
        day = _day(info.get("date") or fm.get("date"))
        return (day, "captured") if day else (None, None)
    records = [e for e in evs if e["kind"] == "record"]
    taken = [n for n, e in enumerate(records) if "revoked" in (e.get("fields") or [])]
    approvals = [e for e in records[taken[-1] + 1 if taken else 0:]
                 if "approved" in (e.get("fields") or [])]
    commitment = _earliest([(local_day(approvals[0]["at"]) if approvals else None, "approved-event"),
                            (_record_day(fm, "approved"), "approved")])
    if mode != "execute":
        return commitment
    approved_at = approvals[0]["at"] if approvals else None
    starts = [(local_day(e["at"]), "branch-event" if "branch" in e["fields"] else "run-event")
              for e in evs if e["kind"] == "record"
              and {"branch", "run"} & set(e.get("fields") or [])]
    if approved_at:
        starts += [(local_day(e["at"]), "tasks-event") for e in evs
                   if e["kind"] == "section" and "Tasks" in (e.get("fields") or [])
                   and e["at"] > approved_at]
    starts.append((_record_day(fm, "run"), "run"))
    found = _earliest(starts)
    return found if found[0] else commitment


def _scope(info: dict, cfg: dict) -> dict:
    from quenching.specs.areas import spec_scope
    return spec_scope(info, cfg)


def in_scope(info: dict, cfg: dict, team: str | None, area: str | None) -> bool:
    if team is None and area is None:
        return True
    from quenching.specs.areas import scope_matches
    return scope_matches(_scope(info, cfg), team=team, area=area)


def departures(archived: list[dict], evs: dict[str, list[dict]], cfg: dict,
               mode: str) -> tuple[list[dict], dict]:
    """`(rows, counts)`: one row per archived `done` spec with a departure day —
    `{spec, title, day, via, team, area, classOfService, jobSize, jobSizeVia, start, startVia,
    cycleDays}` —
    and the counts of what did not enter (`abandoned`, `undated`)."""
    from quenching.specs.service import class_of, job_size
    rows, counts = [], {"abandoned": 0, "undated": 0}
    for info in archived:
        fm = info.get("frontmatter") or {}
        if not is_done(fm):
            counts["abandoned"] += 1
            continue
        mine = evs.get(str(info["id"]), [])
        day, via = departure_of(info, mine)
        if not day:
            counts["undated"] += 1
            continue
        start, start_via = cycle_start(info, mine, mode)
        cycle = days_between(start, day) + 1 if start and start <= day else None
        scope = _scope(info, cfg)
        size = job_size(fm, attention=False)     # one unit for every departure
        rows.append({"spec": info["id"], "title": fm.get("title", ""), "day": day, "via": via,
                     "team": scope["team"], "area": scope["area"],
                     "classOfService": class_of(fm, cfg)[0], "jobSize": size["jobSize"],
                     "jobSizeVia": size["jobSizeVia"],
                     "start": start, "startVia": start_via if cycle else None,
                     "cycleDays": cycle})
    rows.sort(key=lambda r: (r["day"], str(r["spec"])))
    return rows, counts


def daily_samples(rows: list[dict], since: str, span: int) -> list[int]:
    """The departures of each of the `span` days from `since`, zeros included."""
    per_day: dict[str, int] = {}
    for r in rows:
        per_day[r["day"]] = per_day.get(r["day"], 0) + 1
    return [per_day.get(add_days(since, n), 0) for n in range(span)]


def history(rows: list[dict], day: str, policy: dict, counts: dict | None = None) -> dict:
    """The throughput window: `historyDays` up to `day`, cut at the first departure known, so
    days before any history never enter as zeros. `samples` is the departures of each day of
    the window, zeros included; `status` is `insufficient-history` below `minSamples`."""
    counts = counts or {}
    since = add_days(day, -(policy["historyDays"] - 1))
    if rows:
        since = max(since, rows[0]["day"])
    inside = [r for r in rows if since <= r["day"] <= day]
    span = days_between(since, day) + 1 if since <= day else 0
    samples = daily_samples(inside, since, span)
    vias = {r["via"] for r in inside}
    source = ("events+records" if "event" in vias and len(vias) > 1
              else "events" if vias == {"event"} else "records" if vias else None)
    status = "ok" if len(inside) >= policy["minSamples"] else INSUFFICIENT
    return {"status": status, "since": since if rows else None, "until": day, "days": span,
            "departures": len(inside), "minSamples": policy["minSamples"], "source": source,
            "abandoned": counts.get("abandoned", 0), "undated": counts.get("undated", 0),
            "perDay": round(len(inside) / span, 2) if span and inside else 0.0,
            "samples": samples, "rows": inside}


def public_history(hist: dict) -> dict:
    """The history block a payload carries: everything but the per-day list and the rows."""
    return {k: v for k, v in hist.items() if k not in ("samples", "rows")}


def _insufficient(hist: dict, **extra) -> dict:
    return {"status": INSUFFICIENT, "samples": hist["departures"],
            "minSamples": hist["minSamples"], **extra}


# -- the Monte Carlo ----------------------------------------------------------- #
def simulate_when(samples: list[int], n: int, trials: int, rng: random.Random,
                  beyond: tuple[int, random.Random] | None = None) -> list[list]:
    """Per trial, the day (1 = tomorrow) each position 1..n is reached, drawing one day of the
    history per future day; a position not reached within `HORIZON_DAYS` is None.

    `beyond` is `(top, extra)`: the trials go on to position `top` with days drawn from `extra`,
    so `rng` is consumed exactly as without it and positions 1..n come out the same."""
    top, extra = max(n, beyond[0]) if beyond else n, beyond[1] if beyond else rng
    out = []
    for _ in range(trials):
        reached, total, d = [], 0, 0
        while len(reached) < top and d < HORIZON_DAYS:
            d += 1
            total += (rng if len(reached) < n else extra).choice(samples)
            while len(reached) < top and total > len(reached):
                reached.append(d)
        out.append(reached + [None] * (top - len(reached)))
    return out


def simulate_howmany(samples: list[int], days: int, trials: int,
                     rng: random.Random) -> list[int]:
    """Per trial, the items done over the next `days` days."""
    return [sum(rng.choices(samples, k=days)) for _ in range(trials)] if days > 0 else \
        [0] * trials


def _rng(seed) -> random.Random:
    return random.Random(seed)


def risk_of(probability: float, late: bool = False) -> str:
    if late:
        return "late"
    return "on-track" if probability >= ON_TRACK else \
        "at-risk" if probability >= AT_RISK else "off-track"


def _when_percentiles(column: list, day: str) -> dict:
    reached = [d if d is not None else HORIZON_DAYS + 1 for d in column]
    out = {}
    for p in PERCENTILES:
        d = percentile(reached, p)
        out[str(p)] = {"days": d, "date": add_days(day, d)} if d <= HORIZON_DAYS else \
            {"days": None, "date": None}
    return out


def against_due(column: list, day: str, due: str | None) -> dict:
    """`{due, daysToDue, probabilityByDue, risk}` of one simulated column; `{}` with no due."""
    if not due:
        return {}
    left = days_between(day, due)
    if left < 0:
        return {"due": due, "daysToDue": left, "probabilityByDue": 0.0, "risk": "late"}
    hit = sum(1 for d in column if d is not None and d <= left)
    probability = round(hit / len(column), 3)
    return {"due": due, "daysToDue": left, "probabilityByDue": probability,
            "risk": risk_of(probability)}


def forecast_when(hist: dict, n: int, day: str, *, due: str | None = None, seed=None,
                  trials: int) -> dict:
    """"When are `n` items done": the 50/85/95 percentiles in days and dates, `suggestedDue`
    (the p85 date) and, with a due, the probability of meeting it and the risk."""
    if n <= 0:
        return {"status": "done", "items": 0, **({"due": due} if due else {})}
    if hist["status"] != "ok":
        return _insufficient(hist, items=n, **({"due": due} if due else {}))
    column = [t[-1] for t in simulate_when(hist["samples"], n, trials, _rng(seed))]
    pct = _when_percentiles(column, day)
    return {"status": "ok", "items": n, "trials": trials, "seed": seed, "percentiles": pct,
            "suggestedDue": pct["85"]["date"], **against_due(column, day, due)}


def forecast_howmany(hist: dict, until: str, day: str, *, seed=None, trials: int) -> dict:
    """"How many items by `until`": at the percentile p, at least that many with p% confidence
    (the 100−p percentile of the simulated counts)."""
    days = days_between(day, until)
    if hist["status"] != "ok":
        return _insufficient(hist, until=until, days=days)
    counts = simulate_howmany(hist["samples"], days, trials, _rng(seed))
    return {"status": "ok", "until": until, "days": days, "trials": trials, "seed": seed,
            "percentiles": {str(p): percentile(counts, 100 - p) for p in PERCENTILES}}


def due_risk(hist: dict, items: list[dict], day: str, *, seed=None, trials: int) -> dict:
    """Each item (in pull order) forecast at its position in the queue against its own due:
    `{status, assumption, specs: [{position, id, title, due, dueVia, p50, p85, probabilityByDue,
    risk}]}` — the rows of items with no due are skipped after counting their place."""
    assumption = ASSUMPTION
    if hist["status"] != "ok":
        return _insufficient(hist, assumption=assumption, specs=[])
    dated = [(n, it) for n, it in enumerate(items, 1) if it.get("due")]
    if not dated:
        return {"status": "ok", "assumption": assumption, "trials": trials, "seed": seed,
                "specs": []}
    sims = simulate_when(hist["samples"], dated[-1][0], trials, _rng(seed))
    rows = []
    for n, it in dated:
        column = [t[n - 1] for t in sims]
        pct = _when_percentiles(column, day)
        rows.append({"position": n, **it, "p50": pct["50"]["date"], "p85": pct["85"]["date"],
                     **{k: v for k, v in against_due(column, day, it["due"]).items()
                        if k != "due"}})
    return {"status": "ok", "assumption": assumption, "trials": trials, "seed": seed,
            "specs": rows}


# -- the what-if ---------------------------------------------------------------- #
def _side(row: dict, sims: list[list], day: str) -> dict:
    column = [t[row["position"] - 1] for t in sims]
    pct = _when_percentiles(column, day)
    return {"position": row["position"], "items": row["items"], "due": row["due"],
            "p50": pct["50"]["date"], "p85": pct["85"]["date"],
            **{k: v for k, v in against_due(column, day, row["due"]).items() if k != "due"}}


def _worse(before: dict, after: dict) -> bool:
    """Whether the milestone lost: less chance of the same question, or a later p85 (none at all
    being the latest). A side with no chance to compare is judged by its date."""
    was, now = before.get("probabilityByDue"), after.get("probabilityByDue")
    if was is not None and now is not None and now != was:
        return now < was
    return (after["p85"] or "9999") > (before["p85"] or "9999")


def compare_queues(hist: dict, before: list[dict], after: list[dict], day: str, *, base: int,
                   seed=None, trials: int) -> dict:
    """Each milestone before and after a scenario, judged at the place of its last spec in the
    queue, over ONE draw: `before` and `after` are `{id, position, items, due}` rows. Separate
    draws would differ by chance alone, since what is drawn depends on how far the queue goes.
    `base` is the last dated place of the queue as it stands, the one `due_risk` draws to, so the
    places up to it read what `--dues` reads under the same seed.

    `{status, assumption, milestones: [{id, before, after, moved, riskChanged, worse}], worse}`;
    a side is None where the milestone has nothing to do, `moved` counts places later (positive)
    or sooner, `delta` is the change of the chance when both sides have one."""
    if hist["status"] != "ok":
        return _insufficient(hist, assumption=ASSUMPTION, milestones=[])
    top = max((r["position"] for r in (*before, *after)), default=0)
    base = base or max((r["position"] for r in before), default=top)
    extra = _rng(None if seed is None else f"{seed}/beyond")
    sims = simulate_when(hist["samples"], base, trials, _rng(seed), (top, extra))
    was = {r["id"]: _side(r, sims, day) for r in before}
    now = {r["id"]: _side(r, sims, day) for r in after}
    rows = []
    for ident in dict.fromkeys([*was, *now]):
        a, b = was.get(ident), now.get(ident)
        row = {"id": ident, "before": a, "after": b, "moved": None, "riskChanged": False,
               "worse": False}
        if a and b:
            row.update(moved=b["position"] - a["position"],
                       riskChanged=a.get("risk") != b.get("risk"), worse=_worse(a, b))
            if "probabilityByDue" in a and "probabilityByDue" in b:
                row["delta"] = round(b["probabilityByDue"] - a["probabilityByDue"], 3)
        rows.append(row)
    return {"status": "ok", "assumption": ASSUMPTION, "trials": trials, "seed": seed,
            "milestones": rows, "worse": [r["id"] for r in rows if r["worse"]]}


# -- the SLE and the aging ------------------------------------------------------ #
def sle(hist: dict, policy: dict) -> dict:
    """The cycle-time percentiles of the window's departures: `{status, cycleStart, count,
    percentiles, slePercentile, sleDays, unstarted}`."""
    cycles = [r["cycleDays"] for r in hist["rows"] if r["cycleDays"] is not None]
    base = {"cycleStart": policy["cycleStart"], "slePercentile": policy["slePercentile"],
            "unstarted": sum(1 for r in hist["rows"] if r["cycleDays"] is None)}
    if len(cycles) < policy["minSamples"]:
        return {"status": INSUFFICIENT, "samples": len(cycles),
                "minSamples": policy["minSamples"], **base}
    return {"status": "ok", "count": len(cycles), **base,
            "percentiles": {str(p): percentile(cycles, p) for p in PERCENTILES},
            "sleDays": percentile(cycles, policy["slePercentile"])}


def aging(open_infos: list[dict], evs: dict[str, list[dict]], sle_block: dict, policy: dict,
          day: str, cfg: dict | None = None) -> list[dict]:
    """Every open spec with a start signal, oldest first: `{id, title, stage, start, startVia,
    ageDays, sleDays, flag, classOfService}` — `flag` is `over-sle` (older than the SLE at
    `slePercentile`), `near-sle` (older than its p50), `ok`, or `insufficient-history`."""
    from quenching.specs.service import class_of
    ok = sle_block["status"] == "ok"
    rows = []
    for info in open_infos:
        start, via = cycle_start(info, evs.get(str(info["id"]), []), policy["cycleStart"])
        if not start or start > day:
            continue
        age = days_between(start, day) + 1
        if not ok:
            flag = INSUFFICIENT
        elif age > sle_block["sleDays"]:
            flag = "over-sle"
        elif age > sle_block["percentiles"]["50"]:
            flag = "near-sle"
        else:
            flag = "ok"
        fm = info.get("frontmatter") or {}
        rows.append({"id": info["id"], "title": fm.get("title", ""), "stage": info.get("stage"),
                     "start": start, "startVia": via, "ageDays": age,
                     "sleDays": sle_block.get("sleDays"), "flag": flag,
                     "classOfService": class_of(fm, cfg)[0]})
    rows.sort(key=lambda r: (-r["ageDays"], str(r["id"])))
    return rows


# -- the lead time to production ------------------------------------------------- #
def _stretch(start: str | None, end: str | None) -> int | None:
    """The days from `start` to `end`, or None when an end is missing or they are reversed."""
    if not start or not end or start > end:
        return None
    return days_between(start, end)


def _done_rows(archived: list[dict], evs: dict[str, list[dict]]) -> list[dict]:
    """The dates of every archived `done` spec with a departure day."""
    found = []
    for info in archived:
        fm = info.get("frontmatter") or {}
        if not is_done(fm):
            continue
        mine = evs.get(str(info["id"]), [])
        departed, _ = departure_of(info, mine)
        if not departed:
            continue
        captured = _day(info.get("date") or fm.get("date"))
        approved, _ = cycle_start(info, mine, "commitment")
        found.append({"id": info["id"], "title": fm.get("title", ""), "captured": captured,
                      "approved": approved, "departed": departed,
                      "released": _record_day(fm, "released")})
    return found


def production(archived: list[dict], evs: dict[str, list[dict]], policy: dict, day: str) -> dict:
    """Where the specs done in the integration branch stand against production, the release
    branch (spec 2594): the `leadTime` from capture to the `released` record with its three
    stretches (capture → approval, approval → archive, archive → released), and the `awaiting`
    list — done, archived after the first `released` stamp known and not stamped — each with the
    days it has waited for the promote. A done spec archived before that first stamp is only
    counted (`unreleased`): the promote carried no per-spec record then, and the old backlog never
    reads as a pile waiting. Below `minSamples` the lead time carries no number."""
    since = add_days(day, -(policy["historyDays"] - 1))
    done_rows = _done_rows(archived, evs)
    released = [r for r in done_rows if r["released"] and since <= r["released"] <= day]
    first = min((r["released"] for r in done_rows if r["released"]), default=None)
    waiting = [r for r in done_rows if not r["released"] and first and r["departed"] > first]
    leads = [v for r in released if (v := _stretch(r["captured"], r["released"])) is not None]
    block = {"status": "ok", "count": len(leads), "minSamples": policy["minSamples"]} \
        if len(leads) >= policy["minSamples"] else \
        {"status": INSUFFICIENT, "samples": len(leads), "minSamples": policy["minSamples"]}
    if block["status"] == "ok":
        stretches = {"toApproval": ("captured", "approved"), "build": ("approved", "departed"),
                     "promoteWait": ("departed", "released")}
        block["percentiles"] = {str(p): percentile(leads, p) for p in PERCENTILES}
        block["segments"] = {}
        for name, (a, b) in stretches.items():
            vals = [v for r in released if (v := _stretch(r[a], r[b])) is not None]
            block["segments"][name] = {"count": len(vals),
                                       "percentiles": {str(p): percentile(vals, p)
                                                       for p in PERCENTILES} if vals else None}
    specs = sorted(({"id": r["id"], "title": r["title"], "departed": r["departed"],
                     "waitDays": days_between(r["departed"], day)} for r in waiting),
                   key=lambda r: (-r["waitDays"], str(r["id"])))
    return {"leadTime": block, "firstReleased": first,
            "unreleased": sum(1 for r in done_rows if not r["released"]) - len(waiting),
            "awaiting": {"count": len(specs), "maxWaitDays": specs[0]["waitDays"] if specs else 0,
                         "specs": specs}}


# -- the weekly series of the indicators ------------------------------------------ #
SERIES_WEEKS = 12


def series(open_infos: list[dict], archived: list[dict], evs: dict[str, list[dict]],
           rows: list[dict], sle_block: dict, policy: dict, day: str) -> dict:
    """`{weeks, deliveries, leadTime, cycleTime, decisionWait, overSle}`: one point per week of
    the last `SERIES_WEEKS`, `weeks` naming the last day of each, the newest `day`; a week the
    store says nothing about is None. `leadTime` and `cycleTime` are the medians over the history
    window that ends that week, the rule of the number shown today. `decisionWait` counts the
    specs between their `refined` and their approval: no past readiness is kept. `overSle`
    rebuilds, from each start and departure, the open specs then older than today's SLE."""
    from quenching.specs.parse.epics import presentation_level
    ends = [add_days(day, -7 * n) for n in reversed(range(SERIES_WEEKS))]
    done = _done_rows(archived, evs)
    lives = []       # (refined, approved, started, departed) of each spec that was open
    for info, closed in [*((i, False) for i in open_infos), *((i, True) for i in archived)]:
        mine = evs.get(str(info["id"]), [])
        departed = departure_of(info, mine)[0] if closed else None
        if closed and not departed:
            continue
        refined = None if presentation_level(info) == "epic" else \
            _record_day(info.get("frontmatter") or {}, "refined")
        lives.append((refined, cycle_start(info, mine, "commitment")[0],
                      cycle_start(info, mine, policy["cycleStart"])[0], departed))
    first_refined = min((r for r, *_ in lives if r), default=None)
    first_start = min((s for _, _, s, _ in lives if s), default=None)

    def lead(end: str):
        since = add_days(end, -(policy["historyDays"] - 1))
        leads = [v for r in done if r["released"] and since <= r["released"] <= end
                 and (v := _stretch(r["captured"], r["released"])) is not None]
        return percentile(leads, 50) if len(leads) >= policy["minSamples"] else None

    def cycle(end: str):
        block = sle(history(rows, end, policy), policy)
        return block["percentiles"]["50"] if block["status"] == "ok" else None

    def there(departed, end: str) -> bool:
        return departed is None or departed > end

    return {
        "weeks": ends,
        "deliveries": [sum(1 for r in rows if add_days(end, -6) <= r["day"] <= end)
                       if rows and rows[0]["day"] <= add_days(end, -6) else None for end in ends],
        "leadTime": [lead(end) for end in ends],
        "cycleTime": [cycle(end) for end in ends],
        "decisionWait": [sum(1 for refined, approved, _, departed in lives
                             if refined and refined <= end and there(departed, end)
                             and not (approved and approved <= end))
                         if first_refined and first_refined <= end else None for end in ends],
        "overSle": [sum(1 for _, _, start, departed in lives
                        if start and start <= end and there(departed, end)
                        and days_between(start, end) + 1 > sle_block["sleDays"])
                    if sle_block["status"] == "ok" and first_start and first_start <= end else None
                    for end in ends],
    }


# -- the age on the integration branch and the release cadence (spec 2700) ---------- #
def _over_age(waiting: list[dict], infos: list[dict], max_age: int, day: str) -> dict:
    """The `awaiting` rows older than `max_age` days, less the ones decided `revert` and the ones
    a `defer` still covers (through its `until`, that day included); each carries its decision."""
    decisions = {str(i["id"]): (i.get("frontmatter") or {}).get("integrationDecision")
                 for i in infos}
    rows = []
    for row in waiting:
        if row["waitDays"] <= max_age:
            continue
        rec = decisions.get(str(row["id"]))
        rec = rec if isinstance(rec, dict) else {}
        decision, until = rec.get("decision"), _day(rec.get("until"))
        if decision == "revert" or (decision == "defer" and until and until >= day):
            continue
        rows.append({**row, "decision": decision, "decided": _day(rec.get("date"))})
    return {"maxAgeDays": max_age, "count": len(rows), "specs": rows}


def _release_dates(cadence: dict, infos: list[dict], day: str) -> dict:
    """`{nextRelease, releaseDue}` of the dates `anchor + k·days`: the first one from `day` on,
    and whether the last one up to `day` is later than the newest `released` of the store."""
    past = days_between(cadence["anchor"], day)
    if past < 0:
        return {"nextRelease": cadence["anchor"], "releaseDue": False}
    last = add_days(day, -(past % cadence["days"]))
    newest = max((d for i in infos if (d := _record_day(i.get("frontmatter") or {}, "released"))),
                 default=None)
    return {"nextRelease": last if last == day else add_days(last, cadence["days"]),
            "releaseDue": newest is None or last > newest}


def integration_alert(calendar: dict, archived: list[dict], store: dict, policy: dict,
                      day: str) -> dict:
    """What `specs.release` adds to `production`: `overAge` over the `archived` in scope when
    `maxAgeDays` is declared, `nextRelease` and `releaseDue` over the whole store when `cadence`
    is. Empty when neither is, so nothing changes for a target that declares none. The first
    `released` that starts the count is the store's, never the scope's: a team or a person with
    nothing released yet still has specs waiting."""
    out: dict = {}
    if calendar["maxAgeDays"] is not None:
        scope = {str(i["id"]) for i in archived}
        block = production(store["archived"], store["events"], policy, day)
        waiting = [r for r in block["awaiting"]["specs"] if str(r["id"]) in scope]
        out["overAge"] = _over_age(waiting, archived, calendar["maxAgeDays"], day)
    if calendar["cadence"] is not None:
        out.update(_release_dates(calendar["cadence"], store["archived"], day))
    return out


# -- reading the store once -------------------------------------------------------- #
class _Moved(Exception):
    """A read the feed changed under: it answers this call and `kept` stores nothing."""

    def __init__(self, events: dict) -> None:
        super().__init__()
        self.events = events


def feed_events(backend) -> dict[str, list[dict]]:
    """`events_by_spec` of the whole activity feed: the one read of it, made once per content of
    the feed (`SpecBackend.kept`), for every forecast and every history. A refused read raises
    and keeps nothing."""
    key = backend.events_key()

    def make():
        events = events_by_spec(backend.list_events(None, None)[0])
        if key is not None and backend.events_key() != key:
            raise _Moved(events)
        return events

    try:
        return backend.kept("events", key, make, always=True)
    except _Moved as moved:
        return moved.events


def read_store(backend) -> dict:
    """`{open, archived, events, feed}`: every spec document of both phases in one batch each
    and the whole activity feed; a store with no feed reads `feed: "unsupported"` and only the
    records date its history."""
    from quenching.specs.backends.base import BackendRefusal
    from quenching.specs.parse import derive_info
    phases = {}
    for phase in ("plans", "archive"):
        listed = backend.list_specs(phase)
        batch = backend.read_specs([s["id"] for s in listed])
        phases[phase] = [batch.get(str(s["id"])) or derive_info(s, "") for s in listed]
    try:
        events = feed_events(backend)
        feed = "events"
    except BackendRefusal:
        events, feed = {}, "unsupported"
    return {"open": phases["plans"], "archived": phases["archive"],
            "events": events, "feed": feed}
