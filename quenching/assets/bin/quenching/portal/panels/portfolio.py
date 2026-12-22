"""The `portfolio` panel: the open epics with progress per wave, and the calendar of the work over its dates.

Ported from bricksmith (`src/bricksmith/portal/panels/portfolio.py`). Bricksmith read the store through a work source
that ran `cq specs ... --json` per request; here the reads are the same verbs (`list`, `status <epic>`, `schedule`)
run in this process through the `portal.store` loan, so a panel read answers what the verb answers. The panel is
read-only and invents nothing: a date is the schedule's own `start`, `target` or `end`, a spec with none of them is
listed apart and never placed on the calendar, and the critical path and the slip are the schedule's, not derived here. There is no tag filter: although `list --full`
and `status` carry a spec's tags, the panel does not offer one.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Mapping

from quenching.common.lent import borrow
from quenching.portal.panel import Panel, PortalContext, Refused, Summary

STORE = "portal.store"
CQ = "cq specs"
ZOOMS = ("week", "month")


def _day(value: object) -> str | None:
    """`value` when it is an ISO calendar date, else None (an unreadable date is no date)."""
    if not value:
        return None
    try:
        date.fromisoformat(str(value)[:10])
    except ValueError:
        return None
    return str(value)[:10]


def _span(node: Mapping[str, Any]) -> dict[str, Any] | None:
    """The bar of one schedule node from its own dates, or None when it has none."""
    start, target, end = _day(node.get("start")), _day(node.get("target")), _day(node.get("end"))
    first, last = start or target or end, end or target or start
    if first is None or last is None:
        return None
    first, last = min(first, last), max(first, last)
    return {"start": first, "end": last, "milestone": start is None and end is None}


def _blocked(member: Mapping[str, Any]) -> bool:
    return member["stage"] == "blocked" or bool(member["waiting_on"])


def _member(item: Mapping[str, Any]) -> dict[str, Any]:
    return {"label": str(item["label"]), "title": str(item.get("title", "")),
            "spec": None if item.get("spec") is None else str(item["spec"]), "group": item.get("group"),
            "status": item.get("status"), "stage": item.get("stage"),
            "waiting_on": [str(a) for a in item.get("waitingOn") or ()]}


def _waves(groups: list[str], members: list[dict]) -> list[dict[str, Any]]:
    """Done, blocked and total members per wave, titled from the epic's groups."""
    waves = []
    for group in sorted({m["group"] for m in members if m["group"] is not None}):
        of = [m for m in members if m["group"] == group]
        waves.append({
            "wave": group, "title": groups[group - 1] if 0 < group <= len(groups) else f"Onda {group}",
            "done": sum(1 for m in of if m["status"] == "done"),
            "blocked": sum(1 for m in of if m["status"] != "done" and _blocked(m)),
            "total": len(of),
        })
    return waves


def _mix(members: list[dict]) -> dict[str, int]:
    mix: dict[str, int] = {}
    for m in members:
        key = m["stage"] or "unknown"
        mix[key] = mix.get(key, 0) + 1
    return mix


def _risk(members: list[dict], slips: Mapping[str, int]) -> list[dict[str, Any]]:
    """The open members that are blocked or slipping, each with the reason in words."""
    found = []
    for m in members:
        if m["status"] == "done":
            continue
        reasons = []
        if _blocked(m):
            reasons.append(f"bloqueado por {', '.join(m['waiting_on'])}" if m["waiting_on"] else "bloqueado")
        if m["spec"] and m["spec"] in slips:
            reasons.append(f"atrasado {slips[m['spec']]} dias")
        if reasons:
            found.append({"label": m["label"], "title": m["title"], "spec": m["spec"], "reason": "; ".join(reasons)})
    return found


class Portfolio(Panel):
    """Epics as rows with wave progress, and the Gantt of the store's schedule."""

    id = "portfolio"
    title = "Portfólio"
    section = "work"
    order = 20
    screen = True
    source = "o store de specs deste projeto (cronograma e épicos, só leitura)"
    cli = f"{CQ} schedule --all --json"

    def __init__(self, loan=None) -> None:
        """Use `loan` (tests), or borrow `portal.store` on first use."""
        self._loan = loan

    # ── plumbing ─────────────────────────────────────────────────────────────────────────
    def loan(self):
        if self._loan is None:
            self._loan = borrow(STORE)
        return self._loan

    def available(self, ctx: PortalContext) -> str | None:  # noqa: ARG002
        if self.loan() is None or not hasattr(self.loan(), "verb"):
            return "o módulo quenching-specs não está ligado aqui: não há store para ler"
        return None

    def _verb(self, ctx: PortalContext, *argv: str) -> dict:
        code, payload = self.loan().verb(ctx.root, list(argv), None)
        if code != 0 or payload.get("ok") is False:
            name = str(payload.get("code") or "sp-portal-verb")
            raise Refused(422, name, str(payload.get("message") or payload.get("error") or name))
        return payload

    def _open_epics(self, ctx: PortalContext) -> list[dict]:
        return [r for r in self._verb(ctx, "list", "--full")["specs"]
                if r.get("workItemType") == "epic" and r.get("phase", "plans") == "plans"]

    def _epic(self, ctx: PortalContext, epic_id: str) -> dict[str, Any]:
        status = self._verb(ctx, "status", epic_id)
        comp = status.get("composition")
        if not comp:
            raise Refused(422, "sp-portal-not-epic", f"a spec {epic_id} não lista membros")
        progress = comp.get("progress") or {}
        return {"groups": [str(g.get("title", "")) for g in comp.get("groups") or ()],
                "members": [_member(i) for i in comp.get("items") or ()],
                "progress": {k: int(progress.get(k, 0)) for k in ("done", "total", "blocked", "ready")}}

    def _nodes(self, ctx: PortalContext) -> list[dict]:
        return list(self._schedule(ctx).get("nodes") or ())

    def _schedule(self, ctx: PortalContext) -> dict:
        """`schedule --all`: the default selection keeps only the specs with an edge of their own, which would drop
        a spec that has a date and no dependency."""
        return self._verb(ctx, "schedule", "--all")

    @staticmethod
    def _slips(nodes: list[dict]) -> dict[str, int]:
        return {str(n["id"]): int(n.get("slipDays") or 0) for n in nodes if int(n.get("slipDays") or 0) > 0}

    @staticmethod
    def _spans(nodes: list[dict]) -> dict[str, dict]:
        return {str(n["id"]): span for n in nodes if (span := _span(n)) is not None}

    def _checking(self) -> int:
        """PRs the loan is still asking the provider about: their members read unverified meanwhile."""
        pending = getattr(self.loan(), "pending_lookups", None)
        return int(pending()) if pending else 0

    def _row(self, ctx: PortalContext, summary: Mapping[str, Any], spans: Mapping[str, dict],
             slips: Mapping[str, int]) -> dict[str, Any]:
        epic_id, title = str(summary["id"]), str(summary.get("title", ""))
        try:
            epic = self._epic(ctx, epic_id)
        except Refused as error:  # one unreadable epic is its own row, never the page's failure
            return {"id": epic_id, "title": title, "error": error.message, "waves": [], "mix": {},
                    "at_risk": [], "dates": None, "progress": None}
        members = epic["members"]
        dated = [spans[m["spec"]] for m in members if m["spec"] and m["spec"] in spans]
        dates = {"start": min(s["start"] for s in dated), "end": max(s["end"] for s in dated)} if dated else None
        return {"id": epic_id, "title": title, "error": None, "waves": _waves(epic["groups"], members),
                "mix": _mix(members), "at_risk": _risk(members, slips), "dates": dates,
                "progress": epic["progress"]}

    # ── summary ──────────────────────────────────────────────────────────────────────────
    def summary(self, ctx: PortalContext) -> Summary:
        data = self.portfolio(ctx, {})
        rows = data["rows"]
        risk = sum(len(r["at_risk"]) for r in rows)
        text = f"{len(rows)} épicos · {risk} membros em risco"
        if data["checking"]:
            text += f" · consultando {data['checking']} PRs"
        return Summary("attention" if risk else "ok", risk, text, self.source)

    # ── reads ────────────────────────────────────────────────────────────────────────────
    def reads(self):
        return {"portfolio": self.portfolio, "gantt": self.gantt}

    def portfolio(self, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
        """Every open epic as a row."""
        nodes = self._nodes(ctx)
        spans, slips = self._spans(nodes), self._slips(nodes)
        rows = [self._row(ctx, e, spans, slips) for e in self._open_epics(ctx)]
        return {"rows": rows, "checking": self._checking(), "cli": f"{CQ} status <épico> --json"}

    def gantt(self, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
        """The dated bars, the edges between them, the critical path and the specs without dates, narrowed by `epic`."""
        zoom = query.get("zoom", "week") or "week"
        if zoom not in ZOOMS:
            raise Refused(422, "sp-portal-bad-input", f"zoom deve ser {' ou '.join(ZOOMS)}")
        epic_id = query.get("epic", "").lstrip("#")
        schedule = self._schedule(ctx)
        nodes_all = list(schedule.get("nodes") or ())
        path = [str(c) for c in schedule.get("criticalPath") or ()]
        members = {m["spec"] for m in self._epic(ctx, epic_id)["members"] if m["spec"]} if epic_id else None
        epics = [{"id": str(e["id"]), "title": str(e.get("title", ""))} for e in self._open_epics(ctx)]
        nodes = [n for n in nodes_all if members is None or str(n["id"]) in members]
        shown = {str(n["id"]) for n in nodes}
        bars, undated = [], []
        for node in nodes:
            span = _span(node)
            node_id = str(node["id"])
            if span is None:
                if node.get("phase", "plans") == "plans":
                    undated.append({"id": node_id, "title": str(node.get("title") or "")})
                continue
            bars.append({
                "id": node_id, "title": str(node.get("title") or ""), **span,
                "critical": node_id in path or bool(node.get("critical")), "slip_days": int(node.get("slipDays") or 0),
                "phase": str(node.get("phase") or "plans"),
                "depends_on": [str(d) for d in node.get("dependsOn") or () if str(d) in shown],
            })
        bar_ids = {b["id"] for b in bars}
        reason = None
        if not nodes_all:
            reason = "o store não deriva cronograma"
        elif not bars:
            reason = "nenhuma spec desta vista tem data de início, meta ou fim"
        return {
            "bars": bars,
            "edges": [{"from": d, "to": b["id"]} for b in bars for d in b["depends_on"] if d in bar_ids],
            "critical_path": path, "undated": undated,
            "today": datetime.now(timezone.utc).date().isoformat(),
            "zoom": zoom, "epics": epics, "filters": {"epic": epic_id}, "reason": reason,
            "cli": f"{CQ} schedule --all --json",
        }


PANEL = Portfolio()
