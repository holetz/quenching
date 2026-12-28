"""The `entregas` panel: each delivery (a milestone or an epic) as a manager reads it, and where they can act.

It only reads. The milestones are `marcos.Milestones`, so their date, forecast and situation are the ones of the Marcos
screen and of the detail panel; the epic counts are the Portfólio's (`Portfolio._rows`). Steps come from `cq specs
steps`, the effort of an epic from `cq specs status <epic> --effort`, and the simulation from the forecast's what-if,
which writes nothing. No row carries the title of a spec: an epic is named by its title, the name of the delivery."""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Mapping

from quenching.common.dates import local_day
from quenching.common.lent import borrow
from quenching.common.output import shell_line
from quenching.portal.panel import Link, Panel, PortalContext, Refused
from quenching.portal.panels import marcos, portfolio, tarefas
from quenching.portal.panels.reading import abandoned, checking, level_of
from quenching.portal.words import noted, tr, trn
from quenching.specs.steps import HOLDING

STORE = "portal.store"
CQ = "cq specs"
KINDS = ("milestone", "epic")
#: The most specs a simulation adds to a milestone, the bound of `forecast --what-if`.
MAX_ADD = 1000
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def po_command(request: str) -> str:
    """The request to copy. It names a delivery by its id alone: a name is free text, and an agent reads the paste."""
    return f"/quenching-specs po {request}"


class Entregas(Panel):
    id = "entregas"
    title = noted("Entregas")
    section = "work"
    order = 12
    icon = "delivery"
    screen = True
    source = noted("os marcos, épicos e etapas do store de specs (só leitura)")
    cli = f"{CQ} milestones --json"
    links = (Link("", noted("Entregas"), "delivery"),)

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
        return {"entregas": self.entregas, "simulate": self.simulate}

    # ── the screen ───────────────────────────────────────────────────────────────────────
    def entregas(self, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
        """The rows of `by` (`milestone` or `epic`), where a manager can act and, with `since`, what changed."""
        by = query.get("by") or "milestone"
        if by not in KINDS:
            raise Refused(422, "sp-portal-bad-input", tr("`by` é marco ou épico"))
        since = self._since(query.get("since") or "")
        config = self._verb(ctx, "config")
        milestones = marcos.Milestones(self._verb, ctx, config)
        steps = self._steps(ctx)
        of_milestones = [self._milestone_row(m) for m in milestones.list]
        deliveries: dict[str, list[dict]] = {}
        for m in milestones.list:
            for step in m["steps"]:
                if step.get("state") in HOLDING:
                    deliveries.setdefault(str(step["id"]), []).append(
                        {"kind": "milestone", "id": m["id"], "name": m["name"]})
        waiting = [{"id": str(s["id"]), "name": str(s.get("name") or s["id"]), "depends_on": s["dependsOn"],
                    "opened": s.get("opened"), "due": s.get("due"), "deliveries": deliveries.get(str(s["id"]), [])}
                   for s in steps if s["state"] in HOLDING and s.get("dependsOn")]
        waiting.sort(key=lambda s: (s["opened"] is None, s["opened"] or "", s["id"]))
        return {
            "by": by, "since": since, "today": marcos.today(), "checking": checking(self.loan()),
            "rows": of_milestones if by == "milestone" else self._epic_rows(ctx, milestones, steps),
            "waiting": waiting,
            "at_risk": [r for r in of_milestones
                        if r["situation"] and r["situation"]["key"] in ("late", "risk")],
            "changes": self._changes(ctx, milestones, steps, since) if since else None,
            "milestones": [{"id": m["id"], "name": m["name"]} for m in milestones.list if not m["delivered"]],
            "cli": self.cli,
        }

    @staticmethod
    def _since(text: str) -> str:
        if not text:
            return ""
        try:
            if not _DAY.fullmatch(text):
                raise ValueError(text)
            return date.fromisoformat(text).isoformat()
        except ValueError:
            raise Refused(422, "sp-portal-bad-input", tr("`since` é uma data AAAA-MM-DD")) from None

    def _steps(self, ctx: PortalContext) -> list[dict]:
        """Every human step of the store; a store that keeps none refuses the read and has none."""
        try:
            return list(self._verb(ctx, "steps").get("steps") or ())
        except Refused:
            return []

    @staticmethod
    def _milestone_row(m: Mapping[str, Any]) -> dict[str, Any]:
        open_steps = [s for s in m["steps"] if s.get("state") in HOLDING]
        off = m["forecast_off"]
        if off is None and m["forecast"] is None and not m["delivered"] and m["totals"]["remaining"]:
            off = tr("Sem previsão: marco sem data.") if not m["due"] else \
                tr("Sem previsão: ainda há pouco histórico.")
        return {"kind": "milestone", "id": m["id"], "name": m["name"], "due": m["due"], "situation": m["situation"],
                "forecast": m["forecast"], "forecast_off": off, "command": None,
                "done": m["totals"]["done"], "total": m["totals"]["total"], "effort": _left(m["effort"]),
                "impediments": marcos.blocked_count(m),
                "depends_on": sorted({s["dependsOn"] for s in open_steps if s.get("dependsOn")}),
                "delivered": bool(m["delivered"] or (m["situation"] or {}).get("key") == "delivered")}

    def _epic_rows(self, ctx: PortalContext, milestones: marcos.Milestones, steps: list[dict]) -> list[dict]:
        board = portfolio.Portfolio(loan=self.loan())
        specs, epics, _, _ = board._rows(ctx, milestones)
        composites = board._schedule(ctx).get("composites") or {}
        stories_of = board._stories_of(composites, specs)
        holds = self._verb(ctx, "holds")["holds"] if steps else {}
        rows = [self._epic_row(ctx, e, specs, stories_of, milestones, steps, holds) for e in epics]
        return sorted(rows, key=lambda r: (r["due"] is None, r["due"] or "", r["name"]))

    def _epic_row(self, ctx: PortalContext, epic: Mapping[str, Any], specs: Mapping[str, dict],
                  stories_of: Mapping[str, list[str]], milestones: marcos.Milestones,
                  steps: list[dict], holds: Mapping[str, list[str]]) -> dict[str, Any]:
        ident, name = epic["id"], epic["title"]
        row = {"kind": "epic", "id": ident, "name": name, "due": None, "situation": None, "forecast": None,
               "forecast_off": None, "command": None, "done": 0, "total": 0, "effort": _left({}),
               "impediments": 0, "depends_on": [], "delivered": False}
        if epic["error"]:
            return {**row, "forecast_off": tr("Sem leitura: {error}", error=epic["error"])}
        segments = epic["segments"]
        total, done = sum(segments.values()), segments.get("done", 0)
        unfinished = [s for s in epic["unfinished"] if level_of(specs.get(s) or {}) != "release"]
        leaves = [s for s in unfinished if not stories_of.get(s)]
        undefined = any(m["spec"] is None and m["state"] not in ("done", "dropped") for m in epic["members"])
        within = {ident, *unfinished}
        holding = [s for s in steps if s["state"] in HOLDING and within.intersection(holds.get(str(s["id"]), ()))]
        held = {spec for s in holding for spec in holds.get(str(s["id"]), ())}
        stuck = sum(spec not in held for spec in epic["blocked_specs"])    # a held one is its step, counted once
        row.update(done=done, total=total, impediments=stuck + len(holding),
                   depends_on=sorted({s["dependsOn"] for s in holding if s.get("dependsOn")}),
                   delivered=bool(total) and done == total and not leaves and not undefined)
        try:
            row["effort"] = _left(self._verb(ctx, "status", ident, "--effort").get("effort") or {})
        except Refused:
            pass
        if row["delivered"] or not (leaves or undefined):
            return row
        held, outside = {}, undefined
        for spec in leaves:
            first = next((i for i in milestones.by_spec.get(spec, ()) if not milestones.index[i]["delivered"]), None)
            if first is None:
                outside = True
            else:
                held[first] = milestones.index[first]
        ask = po_command(tr("ponha o épico #{id} em um marco", id=ident))
        if not held:
            return {**row, "command": ask,
                    "forecast_off": tr("Sem previsão: o épico não está em marco, e só os marcos têm lugar na fila.")}
        dues = [m["due"] for m in held.values() if m["due"]]
        row["due"] = max(dues) if len(dues) == len(held) else None
        doubts = tuple(k for k in ("unmerged", "unread") if segments.get(k))
        blind = next((m for m in held.values() if m["forecast"] is None), None)
        seen = None
        if outside:
            row.update(due=None, command=ask, forecast_off=tr("Sem previsão: parte do que falta está fora de marcos."))
        elif doubts:
            row["forecast_off"] = tr(marcos.NO_FORECAST[doubts])
        elif blind is not None:
            row["forecast_off"] = tr('Sem previsão: o marco "{name}" não tem previsão.', name=blind["name"])
        else:
            found = [m["forecast"] for m in held.values()]
            risk = next((f["risk"] for f in found if f["risk"] != "on-track"), "on-track")
            dates = [f["date"] for f in found]
            seen = row["forecast"] = {"date": None if None in dates else max(dates), "risk": risk, "chance": None}
            if None in dates:
                row["forecast_off"] = tr(marcos.BEYOND)
        totals = {"total": total, "done": done, "remaining": total - done, "blocked": segments.get("blocked", 0)}
        word = marcos.situation({"due": row["due"]}, totals, seen) if total > done else None
        if word:
            text, tone = marcos.SITUATION[word]
            row["situation"] = {"key": word, "word": tr(text), "tone": tone}
        return row

    # ── what changed ─────────────────────────────────────────────────────────────────────
    def _changes(self, ctx: PortalContext, milestones: marcos.Milestones, steps: list[dict],
                 since: str) -> dict[str, list[dict]]:
        """What the store records since that day: dates moved, deliveries, impediments opened and closed."""
        moved, delivered = [], []
        for m in milestones.list:
            moved += [{"id": m["id"], "name": m["name"], "day": day, "from": h.get("from"),
                       "to": h.get("to"), "why": h.get("why")}
                      for h in m["history"] if h.get("field") == "due" and h.get("from")
                      and (day := local_day(str(h.get("at") or ""))) >= since]
            if m["delivered"] and str(m["delivered"])[:10] >= since:
                delivered.append({"kind": "milestone", "id": m["id"], "name": m["name"],
                                  "day": str(m["delivered"])[:10]})
        closings = portfolio.Portfolio(loan=self.loan())._closings(ctx)
        for r in self._verb(ctx, "list", "--full", "--phase", "all")["specs"]:
            day = str(closings.get(str(r["id"])) or "")[:10]
            if r.get("level") == "epic" and r.get("phase") == "archive" and not abandoned(r) and day >= since:
                delivered.append({"kind": "epic", "id": str(r["id"]), "name": str(r.get("title") or ""), "day": day})
        opened = [{"name": str(s.get("name") or s["id"]), "day": s["opened"], "depends_on": s.get("dependsOn")}
                  for s in steps if str(s.get("opened") or "") >= since]
        closed = [{"name": str(s.get("name") or s["id"]), "day": str(s["closed"]["date"]),
                   "depends_on": s.get("dependsOn"), "dropped": s["state"] == "dropped"}
                  for s in steps if str((s.get("closed") or {}).get("date") or "") >= since]
        newest = lambda rows: sorted(rows, key=lambda r: (r["day"], r["name"]), reverse=True)  # noqa: E731
        return {"moved": newest(moved), "delivered": newest(delivered), "opened": newest(opened),
                "closed": newest(closed)}

    # ── the simulation ───────────────────────────────────────────────────────────────────
    def simulate(self, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
        """What putting `milestone` ahead (`ahead=1`), or adding `add` specs to it, does to every milestone's date.
        Nothing is written; `command` asks the PO flow for the change."""
        ident = marcos.milestone_id(query.get("milestone"))
        declared = self._verb(ctx, "milestones").get("milestones") or []
        open_ones = {str(m["id"]): m for m in declared if not m.get("delivered")}
        if ident not in open_ones:
            raise Refused(404, "sp-unknown-milestone", tr("não há marco `{id}`", id=ident))
        ahead, text = query.get("ahead") == "1", str(query.get("add") or "")
        add = 0
        if text:
            if not (text.isascii() and text.isdigit() and len(text) <= 4 and 1 <= int(text) <= MAX_ADD):
                raise Refused(422, "sp-portal-bad-input", tr("`add` vai de 1 a {max}", max=MAX_ADD))
            add = int(text)
        if not (ahead or add):
            raise Refused(422, "sp-portal-bad-input", tr("escolha passar o marco à frente ou acrescentar specs"))
        items, asks = [], []
        if ahead:
            ordered = sorted((m for m in open_ones.values() if m.get("order") is not None and str(m["id"]) != ident),
                             key=lambda m: m["order"])
            items.append("order=" + ",".join([ident, *(str(m["id"]) for m in ordered)]))
            asks.append(tr("passe o marco {id} à frente na fila", id=ident))
        if add:
            items.append(f"add:{ident}={add}")
            asks.append(trn("acrescente {n} spec ao marco {id}", "acrescente {n} specs ao marco {id}", add, id=ident))
        block = marcos.what_if(self._verb, ctx, items)
        rows = []
        for row in block.get("milestones") or ():
            before, after = row.get("before"), row.get("after")
            if str(row["id"]) not in open_ones or not after:
                continue
            due = after.get("due")
            late = bool(due) and _past(after, due)
            was_late = bool(due) and bool(before) and _past(before, due)
            rows.append({"id": str(row["id"]), "name": str(open_ones[str(row["id"])].get("name") or row["id"]),
                         "due": due, "before": _side(before), "after": _side(after), "worse": bool(row.get("worse")),
                         "loses": late and not was_late})
        return {"ok": block.get("status") == "ok", "milestone": ident,
                "name": str(open_ones[ident].get("name") or ident), "rows": rows,
                "command": po_command("; ".join(asks)),
                "cli": shell_line(["cq", "specs", "forecast",
                                   *(p for i in items for p in ("--what-if", i)), "--seed", marcos.SEED,
                                   "--json"])}


def _left(total: Mapping[str, Any]) -> dict[str, Any]:
    """The effort still ahead of one scope, in minutes, agent and person apart; None where nothing has a basis."""
    return {side: (total.get(side) or {}).get("ahead") for side in ("agent", "human")}


def _past(side: Mapping[str, Any], due: str) -> bool:
    """Whether one side of a simulation ends after `due`; no date is past the horizon, later than any."""
    return side["p85"] is None or side["p85"] > due


def _side(side: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not side:
        return None
    chance = side.get("probabilityByDue")
    out = {"date": side.get("p85"), "chance": None if chance is None else round(float(chance) * 100)}
    return out if out["date"] else {**out, "off": tr(marcos.BEYOND)}


PANEL = Entregas()
