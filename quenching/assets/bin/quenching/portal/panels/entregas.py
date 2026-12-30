"""The `entregas` panel, "Acompanhamento": what is blocked now and what was delivered in a period (spec 3365).

It only reads. One read answers the whole page, so a number and the list it counts come from the same rows. A delivery
is a spec archived as delivered that lists no member (an epic, a release and a feature with stories are containers), on
the local day of its closing as `closings` derives it. A block is a human step nobody has closed, or a blocked open spec
none of them holds. Milestones are `marcos.Milestones`, so their scope is the one of the Marcos screen. The panel keeps
the id `entregas`, so the address of before still opens it."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Iterable, Mapping

from quenching.common.lent import borrow
from quenching.portal.panel import Link, Panel, PortalContext, Refused
from quenching.portal.panels import marcos, projetos, tarefas
from quenching.portal.panels.reading import abandoned, checking, level_of, person_of, released_day
from quenching.portal.words import noted, order, tr
from quenching.specs.forecast import percentile
from quenching.specs.steps import HOLDING

STORE = "portal.store"
CQ = "cq specs"
DAYS = {"7": 7, "14": 14, "30": 30}
PERIODS = (*DAYS, "week", "month")
DEFAULT_PERIOD = "14"
FILTERS = ("owner", "team", "milestone", "project", "type", "epic")
#: The filters a request answers to: it has no owner, milestone, project or epic before it is accepted.
REQUEST_FILTERS = ("team", "type")
#: The value of `owner` and `milestone` for a row that has none.
NONE = "-"
#: The types that are a correction; every other one is planned work.
CORRECTIONS = frozenset({"bug", "defect", "hotfix"})
#: The bounds, in days, of the bars of the time until delivery; the last bar is what passes the last bound.
BOUNDS = (2, 5, 10)
#: The specs ready and out of production the card lists.
WAITING_SHOWN = 5


def period_of(kind: str, today: str) -> dict[str, str]:
    """`{start, end, previous_start, previous_end}` of a period that ends today, and the one before it, of the same
    length: the days just before, the same weekdays of the week before, or the same days of the month before (the days
    just before the 1st where that month is shorter)."""
    end = date.fromisoformat(today)
    if kind == "week":
        length = end.weekday() + 1
        start = end - timedelta(days=end.weekday())
        previous = start - timedelta(days=7)
    elif kind == "month":
        length = end.day
        start = end.replace(day=1)
        previous = (start - timedelta(days=1)).replace(day=1)
        if previous + timedelta(days=length - 1) >= start:
            previous = start - timedelta(days=length)
    else:
        length = DAYS[kind]
        start = end - timedelta(days=length - 1)
        previous = start - timedelta(days=length)
    return {"start": start.isoformat(), "end": end.isoformat(), "previous_start": previous.isoformat(),
            "previous_end": (previous + timedelta(days=length - 1)).isoformat()}


def _day(value: object) -> str | None:
    """The `AAAA-MM-DD` day a stored date starts with, None where it reads as none."""
    try:
        return date.fromisoformat(str(value or "")[:10]).isoformat()
    except ValueError:
        return None


def _between(start: str, end: str) -> int:
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


class Entregas(Panel):
    id = "entregas"
    title = noted("Acompanhamento")
    section = "work"
    order = 1
    icon = "delivery"
    screen = True
    source = noted("as specs, as etapas humanas e os marcos do store (só leitura)")
    cli = f"{CQ} list --full --phase all --json"
    links = (Link("", noted("Acompanhamento"), "delivery"),)

    def __init__(self, loan=None) -> None:
        self._loan = loan

    # ── plumbing ─────────────────────────────────────────────────────────────────────────
    def loan(self):
        if self._loan is None:
            self._loan = borrow(STORE)
        return self._loan

    def available(self, ctx: PortalContext) -> str | None:  # noqa: ARG002
        if self.loan() is None or not hasattr(self.loan(), "verb"):
            return tr("o módulo quenching-specs não está ligado aqui: não há store para ler")
        return None

    def _verb(self, ctx: PortalContext, *argv: str) -> dict:
        code, payload = self.loan().verb(ctx.root, list(argv), None)
        if code != 0 or payload.get("ok") is False:
            tarefas.Tarefas._refuse(payload)
        return payload

    def reads(self):
        return {"entregas": self.entregas}

    # ── the screen ───────────────────────────────────────────────────────────────────────
    def entregas(self, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
        """The blocks of now and the deliveries of `period` (7, 14, 30, `week` or `month`), both under the filters.
        A value no list offers is ignored."""
        kind = query.get("period") or DEFAULT_PERIOD
        if kind not in PERIODS:
            raise Refused(422, "sp-portal-bad-input", tr("`period` é 7, 14, 30, week ou month"))
        today = marcos.today()
        period = period_of(kind, today)
        config = self._verb(ctx, "config")
        milestones = marcos.Milestones(self._verb, ctx, config)
        listed = self._verb(ctx, "list", "--full", "--phase", "all")
        specs = {str(r["id"]): r for r in listed["specs"]}
        composites = self._verb(ctx, "schedule", "--all").get("composites") or {}
        projects = projetos.listing(self._verb, ctx)
        reach = {p["id"]: self._reach(ctx, p["id"]) for p in projects}
        facts = _Facts(config, specs, composites, milestones, projects, reach)

        steps = self._steps(ctx)
        blocks = self._blocks(ctx, facts, steps, today)
        closings, unread = self._closings(ctx)
        delivered, undated = [], 0
        composed = {str(c["epic"]) for found in composites.values() for c in found}
        for ident, row in specs.items():
            if row.get("phase") != "archive" or abandoned(row) or ident in composed \
                    or level_of(row) in ("epic", "release"):
                continue
            day = _day(closings.get(ident))
            if not day:
                undated += 1
                continue
            made = _day(row.get("date"))
            delivered.append({**facts.row(ident), "day": day, "released": released_day(row),
                              "days": max(0, _between(made, day)) if made else None})
        requests = [*listed.get("requests", ()), *({**r["request"], "id": r["id"], "team": r.get("team"),
                                                    "type": r.get("workItemType")}
                                                   for r in listed["specs"] if r.get("request"))]

        offered = facts.offered([*delivered, *blocks], requests)
        chosen = {name: query[name] for name in FILTERS
                  if query.get(name) and any(query[name] == o["id"] for o in offered[name])}
        inside = [r for r in delivered if _passes(r, chosen)]
        now = sorted((r for r in inside if period["start"] <= r["day"] <= period["end"]),
                     key=lambda r: (r["day"], r["name"]), reverse=True)
        before = [r for r in inside if period["previous_start"] <= r["day"] <= period["previous_end"]]
        records_release = any(released_day(r) for r in specs.values())
        return {
            "period": {"kind": kind, **period}, "today": today, "checking": checking(self.loan()),
            "filters": chosen, "offers": offered,
            "blocks": [facts.shown(b) for b in blocks if _passes(b, chosen)],
            "unread": unread, "undated": undated,
            "delivered": None if unread else _summary(now, before),
            "list": [] if unread else [facts.shown(r) for r in now],
            "milestones": facts.progress([] if unread else now, chosen) if milestones.list else None,
            "requests": _requests(requests, chosen, period),
            "waiting": _waiting([facts.shown(r) for r in now if not r["released"]], today)
            if records_release and not unread else None,
        }

    def _closings(self, ctx: PortalContext) -> tuple[dict[str, str], str | None]:
        """`({id: day}, None)`, or `({}, why)` where the store has no activity feed to read: an unread day is never
        a delivery of zero."""
        try:
            return self._verb(ctx, "closings").get("closings") or {}, None
        except Refused as error:
            return {}, error.message

    def _reach(self, ctx: PortalContext, ident: str) -> set[str]:
        try:
            return projetos.scope(self._verb, ctx, ident) or set()
        except Refused:
            return set()

    def _steps(self, ctx: PortalContext) -> list[dict]:
        """Every human step of the store; a store that keeps none refuses the read and has none."""
        try:
            return list(self._verb(ctx, "steps").get("steps") or ())
        except Refused:
            return []

    def _blocks(self, ctx: PortalContext, facts: "_Facts", steps: list[dict], today: str) -> list[dict[str, Any]]:
        """The steps nobody has closed and the blocked open specs none of them holds, the oldest first."""
        holding = [s for s in steps if s["state"] in HOLDING]
        holds = self._verb(ctx, "holds")["holds"] if holding else {}
        found, held = [], set()
        for step in holding:
            reached = [str(i) for i in holds.get(str(step["id"]), ())]
            held.update(reached)
            linked = [str(i) for i in step.get("specs") or () if str(i) in facts.specs]
            shown = linked or [i for i in reached if i in facts.specs]
            rows = [facts.row(i) for i in dict.fromkeys([*shown, *(i for i in reached if i in facts.specs)])]
            names = [facts.people.get(str(step.get("owner")), step.get("owner"))]
            declared = [str(m) for m in step.get("milestones") or () if str(m) in facts.milestones.index]
            opened = _day(step.get("opened"))
            found.append(_block(f"step-{step['id']}", str(step.get("name") or step["id"]),
                                step.get("dependsOn") or (names[0] or None), opened, today, rows, len(shown),
                                declared))
        for ident, row in facts.specs.items():
            if row.get("phase", "plans") != "plans" or ident in held or not tarefas.blocked(row) \
                    or level_of(row) == "epic":
                continue
            item = facts.row(ident)
            found.append(_block(f"spec-{ident}", self._reason(ctx, row), item["owner_name"], None, today,
                                [item], 1, []))
        return sorted(found, key=lambda b: (b["since"] is None, b["since"] or "", b["name"]))

    def _reason(self, ctx: PortalContext, row: Mapping[str, Any]) -> str:
        """What a blocked spec misses: its open block, else the reason of its first blocked task."""
        reason = (row.get("openBlock") or {}).get("reason")
        if not reason:
            try:
                tasks = self._verb(ctx, "status", str(row["id"]))["tasks"].get("blockedTasks") or []
            except Refused:
                tasks = []
            reason = next((t.get("reason") or t.get("text") for t in tasks), None)
        return str(reason or tr("Tarefa bloqueada"))


def _block(ident: str, name: str, who: object, since: str | None, today: str, rows: list[dict], count: int,
           declared: list[str]) -> dict[str, Any]:
    """One block; its filter values are those of every spec it holds, and `first` is the one it is named by."""
    values = {key: sorted({v for r in rows for v in r[key]}) for key in ("milestone", "project", "epic")}
    return {"id": ident, "name": name, "who": str(who) if who else None, "since": since,
            "days": _between(since, today) if since else None,
            "first": rows[0] if rows else None, "more": max(0, count - 1),
            "owner": sorted({r["owner"][0] for r in rows}), "team": sorted({v for r in rows for v in r["team"]}),
            "type": sorted({v for r in rows for v in r["type"]}),
            **{**values, "milestone": sorted({*values["milestone"], *declared} - {NONE}) or [NONE]}}


def _passes(row: Mapping[str, Any], chosen: Mapping[str, str]) -> bool:
    return all(value in row[name] for name, value in chosen.items())


class _Facts:
    """What the store says of each spec, in the words the page shows and in the values the filters take."""

    def __init__(self, config, specs, composites, milestones, projects, reach) -> None:
        self.specs, self.composites, self.milestones = specs, composites, milestones
        self.projects, self.reach = {p["id"]: p["name"] for p in projects}, reach
        self.teams, self.people = marcos.team_names(config), marcos.people_names(config)
        self.types = marcos.type_names(config)

    def epics(self, ident: str) -> list[str]:
        """The epics that list the spec, itself or through a feature."""
        found, seen, todo = [], set(), [ident]
        while todo:
            for c in self.composites.get(todo.pop(), ()):
                parent = str(c["epic"])
                if parent in seen:
                    continue
                seen.add(parent)
                if c.get("level") == "epic":
                    found.append(parent)
                else:
                    todo.append(parent)
        return sorted(found)

    def row(self, ident: str) -> dict[str, Any]:
        spec = self.specs[ident]
        owner, team = person_of(spec), str(spec.get("team") or "")
        kind = str(spec.get("workItemType") or "")
        return {"spec": ident, "name": str(spec.get("title") or ident),
                "owner": [owner or NONE], "owner_name": self.people.get(owner, owner) if owner else None,
                "team": [team] if team else [], "type": [kind] if kind else [],
                "milestone": sorted(self.milestones.by_spec.get(ident, ())) or [NONE],
                "project": sorted(p for p, held in self.reach.items() if ident in held),
                "epic": sorted({*self.epics(ident), *([ident] if level_of(spec) == "epic" else [])})}

    def type_word(self, key: str) -> str:
        return marcos.type_label(self.types, key) or key

    def title(self, ident: str) -> str:
        return str((self.specs.get(ident) or {}).get("title") or ident)

    def shown(self, row: Mapping[str, Any]) -> dict[str, Any]:
        """A row of the list or of the blocks as the screen writes it."""
        first = row.get("first", row)
        due = [self.milestones.index[m] for m in row["milestone"] if m in self.milestones.index]
        due.sort(key=lambda m: (bool(m["delivered"]), _day(m["due"]) is None, _day(m["due"]) or "", m["id"]))
        near = _day(due[0]["due"]) if due else None
        out = {"team_name": self.teams.get(first["team"][0], first["team"][0]) if first and first["team"] else None,
               "owner_name": first["owner_name"] if first else None}
        if "days" in row and "first" in row:
            return {**{k: row[k] for k in ("id", "name", "who", "since", "days", "more")},
                    "spec": first and first["spec"], "title": first and first["name"], **out,
                    "milestones": [m["id"] for m in due],
                    "milestone": {"id": due[0]["id"], "name": due[0]["name"], "due": near,
                                  "days": _between(marcos.today(), near) if near else None}
                    if due else None}
        return {"spec": row["spec"], "name": row["name"], **out, "day": row["day"], "days": row["days"],
                "released": bool(row["released"]),
                "type_name": self.type_word(row["type"][0]) if row["type"] else None,
                "correction": bool(row["type"] and row["type"][0] in CORRECTIONS),
                "milestones": [m["name"] for m in due],
                "projects": [self.projects[p] for p in row["project"]],
                "epics": [self.title(e) for e in row["epic"]]}

    def offered(self, rows: Iterable[Mapping[str, Any]], requests: list[dict]) -> dict[str, list[dict]]:
        """`{filter: [{id, name}]}` over the deliveries and blocks, and the directory and the declarations."""
        rows = list(rows)

        def named(ids: Iterable[str], name) -> list[dict[str, str]]:
            return sorted(({"id": i, "name": name(i)} for i in set(ids)), key=lambda o: order(o["name"].lower()))

        def held(key: str) -> list[str]:
            return [v for r in rows for v in r[key]]

        owners = named((set(self.people) | set(held("owner"))) - {NONE}, lambda i: self.people.get(i, i))
        if NONE in held("owner"):
            owners.append({"id": NONE, "name": tr("Sem responsável")})
        declared = [{"id": m["id"], "name": m["name"]} for m in self.milestones.list]
        return {
            "owner": owners,
            "team": named([*self.teams, *held("team"), *(r["team"] for r in requests if r.get("team"))],
                          lambda i: self.teams.get(i, i)),
            "milestone": [*declared, {"id": NONE, "name": tr("Sem marco")}] if declared else [],
            "project": named(self.projects, lambda i: self.projects[i]),
            "type": named([*(k for k in self.types if k != "epic"), *held("type"),
                           *(r["type"] for r in requests if r.get("type"))], self.type_word),
            "epic": named(held("epic"), self.title),
        }

    def progress(self, delivered: list[dict], chosen: Mapping[str, str]) -> list[dict[str, Any]]:
        """Each milestone still open, or with a delivery in the period: stories done of all, and how many of them the
        period delivered. A milestone filter keeps that one."""
        found = []
        for m in self.milestones.list:
            count = sum(m["id"] in r["milestone"] for r in delivered)
            if (chosen["milestone"] == m["id"]) if chosen.get("milestone") else (not m["delivered"] or count):
                found.append({"id": m["id"], "name": m["name"], "due": _day(m["due"]), "done": m["totals"]["done"],
                              "total": m["totals"]["total"], "in_period": min(count, m["totals"]["done"])})
        return found


def _summary(now: list[dict], before: list[dict]) -> dict[str, Any]:
    """The numbers of the cards over the rows of the period and of the one before it."""
    def days_of(rows):
        return [r["days"] for r in rows if r["days"] is not None]

    def corrections(rows):
        return sum(bool(r["type"] and r["type"][0] in CORRECTIONS) for r in rows)

    days, earlier = days_of(now), days_of(before)
    per_day: dict[str, list[int]] = {}
    for r in now:
        per_day.setdefault(r["day"], [0, 0])[bool(r["type"] and r["type"][0] in CORRECTIONS)] += 1
    bars, low = [], -1
    for high in (*BOUNDS, None):
        bars.append(sum(low < d and (high is None or d <= high) for d in days))
        low = high if high is not None else low
    return {"count": len(now), "previous": len(before), "corrections": corrections(now),
            "median": percentile(days, 50) if days else None, "p85": percentile(days, 85) if days else None,
            "previous_median": percentile(earlier, 50) if earlier else None,
            "bars": bars, "bounds": list(BOUNDS),
            "per_day": {day: {"planned": n[0], "correction": n[1]} for day, n in per_day.items()}}


def _requests(requests: list[dict], chosen: Mapping[str, str], period: Mapping[str, str]) -> dict[str, Any]:
    """The requests received and answered in the period, under the team and type filters only; `open` is today's."""
    def inside(day: object) -> bool:
        return period["start"] <= (_day(day) or "") <= period["end"]

    kept = [r for r in requests
            if all(r.get(name) == chosen[name] for name in REQUEST_FILTERS if name in chosen)]
    received = accepted = dropped = waiting = 0
    response = []
    for request in kept:
        received += inside(request.get("date"))
        answer = next((e for e in reversed(request.get("log") or ()) if e["action"] in ("accepted", "abandoned")),
                      None)
        if answer is None:
            waiting += 1
        elif inside(answer["date"]):
            accepted += answer["action"] == "accepted"
            dropped += answer["action"] == "abandoned"
            asked, answered = _day(request.get("date")), _day(answer["date"])
            if asked and answered:
                response.append(max(0, _between(asked, answered)))
    return {"received": received, "accepted": accepted, "abandoned": dropped, "open": waiting,
            "response": round(sum(response) / len(response), 1) if response else None,
            "any": bool(requests)}


def _waiting(rows: list[dict], today: str) -> dict[str, Any]:
    """The delivered specs of the period with no `released` record, the oldest first."""
    rows = sorted(rows, key=lambda r: (r["day"], r["name"]))
    return {"count": len(rows), "oldest": _between(rows[0]["day"], today) if rows else None,
            "specs": [{"spec": r["spec"], "name": r["name"], "day": r["day"]} for r in rows[:WAITING_SHOWN]]}


PANEL = Entregas()
