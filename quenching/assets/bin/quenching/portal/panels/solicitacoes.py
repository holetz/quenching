"""The `solicitacoes` panel: whoever needs something asks for it, and reads what became of every request.

The page is one form and one table. The form is the verb `request`, which no role covers: asking is open to anyone the
store lets write, and under a host to who it opens `request` to. The table is every request the store holds, the pending ones (`list` answers them apart) and the
accepted ones (their row carries `request`), so nothing here decides what a request is."""
from __future__ import annotations

from typing import Any, Mapping

from quenching.common.dates import today
from quenching.common.lent import borrow
from quenching.portal.panel import Action, Link, Panel, PortalContext, Refused
from quenching.portal.panels import marcos, tarefas
from quenching.portal.panels.reading import abandoned, checking, lane, marked, person_of
from quenching.portal.words import noted, tr
from quenching.specs.config import RESERVED_TYPES

STORE = "portal.store"
CQ = "cq specs"


def team_of_member(config: Mapping[str, Any], person: str) -> str:
    """The name of the first team `specs.teams` lists the person in, else ""."""
    for team in config.get("teams") or ():
        if person in (team.get("members") or ()):
            return str(team.get("name") or team["id"])
    return ""


class Solicitacoes(Panel):
    id = "solicitacoes"
    title = noted("Solicitações")
    section = "work"
    order = 2
    icon = "inbox"
    screen = True
    source = noted("os pedidos do store de specs")
    cli = f"{CQ} list --json"
    links = (Link("", noted("Solicitações"), "inbox"),)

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
        return {"solicitacoes": self.solicitacoes}

    def writes(self):
        return {"send": Action(self.send, action="", runs=("request",), opens="request")}

    # ── the screen ───────────────────────────────────────────────────────────────────────
    def solicitacoes(self, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:  # noqa: ARG002
        """Every request, the newest first, and what the form offers."""
        listed = self._verb(ctx, "list", "--full", "--phase", "all")
        config = self._verb(ctx, "config")
        people, teams, kinds = marcos.people_names(config), marcos.team_names(config), marcos.type_names(config)
        rows = [self._pending_row(r, config, people, teams, kinds) for r in listed.get("requests") or ()]
        rows += [self._accepted_row(r, config, people, teams, kinds)
                 for r in listed.get("specs") or () if r.get("request")]
        rows.sort(key=lambda r: (r["date"], int(r["id"]) if r["id"].isdigit() else 0), reverse=True)
        subjects, default_subject = tarefas.Tarefas._subjects(self, ctx, config)
        return {
            "rows": rows, "teams": sorted(teams.values(), key=str.lower), "today": today(),
            "types": [{"id": k, "name": v} for k, v in kinds.items() if k not in RESERVED_TYPES],
            "subjects": subjects, "default_subject": default_subject,
            "me": self._me(ctx), "writable": not ctx.read_only,
            "checking": checking(self.loan()), "cli": self.cli,
        }

    def _me(self, ctx: PortalContext) -> str:
        """Who a request sent from here is said to be by: the directory's name, else git's, never an e-mail."""
        found = getattr(self.loan(), "person_name", None)
        if ctx.caller is not None:      # a host names the person, and git's identity is the server's
            shown = found(ctx.root, "", "", ctx.caller.person) if found and ctx.caller.person else ""
            return "" if "@" in shown else shown
        configured = getattr(self.loan(), "configured_identity", None)
        if configured is None:
            return ""
        name, email = configured(ctx.root)
        shown = (found(ctx.root, name, email) if found else "") or name
        return "" if "@" in shown else shown

    @staticmethod
    def _row(ident: object, title: object, kind: object, request: Mapping[str, Any], config: Mapping[str, Any],
             people: Mapping[str, str], teams: Mapping[str, str], kinds: Mapping[str, str]) -> dict[str, Any]:
        by = str(request.get("by") or "")
        return {"id": str(ident), "title": str(title or ""), "type_id": kind,
                "type": marcos.type_label(kinds, kind), "by": people.get(by, by),
                "by_team": team_of_member(config, by), "date": str(request.get("date") or ""),
                "situation": request.get("situation"), "step": None, "team": None, "team_suggested": False,
                "person": None}

    def _pending_row(self, row: Mapping[str, Any], config, people, teams, kinds) -> dict[str, Any]:
        out = self._row(row["id"], row.get("title"), row.get("type"), row, config, people, teams, kinds)
        if team := row.get("team"):
            out.update(team=teams.get(team, team), team_suggested=out["situation"] != "abandoned")
        if who := row.get("owner"):
            out["person"] = people.get(who, who)
        return out

    def _accepted_row(self, row: Mapping[str, Any], config, people, teams, kinds) -> dict[str, Any]:
        out = self._row(row["id"], row.get("title"), row.get("workItemType"), row["request"], config, people, teams,
                        kinds)
        if abandoned(row):
            step = "dropped"
        elif row.get("phase") == "archive":
            step = "done"
        else:
            step = "blocked" if tarefas.blocked(row) else lane(row.get("stage"), marked(row.get("records")))
        out["step"] = step
        if team := row.get("team"):
            out["team"] = teams.get(team, team)
        if who := person_of(row):
            out["person"] = people.get(who, who)
        return out

    # ── the write ────────────────────────────────────────────────────────────────────────
    def send(self, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
        """One request. Sending the same form again after a lost answer creates nothing: the server replays the first
        answer by its `form_key`."""
        tarefas.Tarefas._writable(ctx)
        tarefas.text_fields(body, "title", "type", "subject", "desired", "today", "need")
        title = " ".join(tarefas._text(body, "title", tarefas.MAX_TITLE).split())
        said = tarefas._text(body, "today", tarefas.MAX_TEXT)
        need = tarefas._text(body, "need", tarefas.MAX_TEXT)
        argv = ["request", f"--today={said}", f"--need={need}"]
        argv += [f"--{name}={value}" for name in ("type", "subject", "desired") if (value := body.get(name))]
        with tarefas.Tarefas._naming_leak(ctx, body, (("title", tr("Título")),
                                                      ("today", tr("O que acontece hoje")),
                                                      ("need", tr("O que você precisa")))):
            made = self._verb(ctx, *argv, "--", title)
        return {"spec": str(made["id"])}


PANEL = Solicitacoes()
