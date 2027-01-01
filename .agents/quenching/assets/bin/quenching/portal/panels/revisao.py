"""The `revisao` panel, shown as Triagem: what a tech lead or the PO has to settle for work to move.

Three lists (spec 3363): the requests waiting for a triage, the open questions and decisions (notes and the items of
`## Open Decisions`) and the open specs lacking data. The panel id and its address stay `revisao`, so old links open it.

Every read and write is a verb run in this process through the `portal.store` loan (`notes`, `note`, `note-read`,
`list`, `schedule`, `projects`). The panel keeps no rule of its own about what is unread, what is open or who
closes a question: it shows the flags the verbs answer. Opening marks nothing, and no write marks a note as read but
an answer to it: the PO flow is what marks.

The reader is who runs the server, resolved by the verbs; the loan keys its kept answers by that identity.
"""
from __future__ import annotations

from typing import Any, Mapping

from quenching.common.lent import borrow
from quenching.portal.panel import Action, InboxItem, Link, Metric, Panel, PortalContext, Refused, Summary
from quenching.portal.panels import marcos, portfolio, projetos, solicitacoes, tarefas
from quenching.portal.panels.reading import LANES, lane, marked, person_of, spec_ref
from quenching.portal.words import noted, shown_day, tr, trn
from quenching.specs.config import RESERVED_TYPES

STORE = "portal.store"
CQ = "cq specs"
SUBJECTS = {"milestone": noted("Marco"), "dependency": noted("Dependência"), "effort": noted("Esforço"),
            "risk": noted("Risco"), "question": noted("Pergunta"), "decision": noted("Decisão")}
KINDS = {"spec": noted("Spec"), "milestone": noted("Marco"), "project": noted("Projeto")}
PERIODS = ("7d", "30d", "90d")
#: The note subjects that ask a person for something.
ASKING = ("question", "decision")
DECISIONS = ("accept", "ask", "abandon")
#: The situations of a request that still waits for a triage.
WAITING = ("requested", "waiting-information")
#: The refusals of `notes` that mean this store keeps none.
NO_NOTES = ("sp-note-unsupported", "sp-note-no-store")
#: The levels listed as lacking something: an epic has no bar or effort of its own.
LISTED_LEVELS = ("story", "feature")


class Revisao(Panel):
    id = "revisao"
    title = noted("Triagem")
    section = "work"
    order = 3
    icon = "notes"
    screen = True
    source = noted("os pedidos, as notas e o que falta às specs abertas no store de specs")
    cli = f"{CQ} notes --unread --json"
    links = (Link("", noted("Triagem"), "notes"),)

    def __init__(self, loan=None) -> None:
        self._loan = loan

    # ── plumbing ─────────────────────────────────────────────────────────────────────────
    def loan(self):
        if self._loan is None:
            self._loan = borrow(STORE)
        return self._loan

    def _verb(self, ctx: PortalContext, *argv: str) -> dict:
        code, payload = self.loan().verb(ctx.root, list(argv), None)
        if code != 0 or payload.get("ok") is False:
            tarefas.Tarefas._refuse(payload)
        return payload

    def _notes(self, ctx: PortalContext, *flags: str) -> dict | None:
        """The answer of `notes`, or None for a store that keeps none."""
        try:
            return self._verb(ctx, "notes", *flags)
        except Refused as error:
            if error.code not in NO_NOTES:
                raise
            return None

    def _open_notes(self, ctx: PortalContext) -> list[dict]:
        """The `question` and `decision` notes no person has answered."""
        return [n for n in (self._notes(ctx) or {"notes": []})["notes"] if n["open"] and n["subject"] in ASKING]

    def _counted_elsewhere(self, ctx: PortalContext, notes: list[dict]) -> set[str]:
        """The open notes Decidir already lists: an open question or decision is one thing to count."""
        if not notes:
            return set()
        listed = {i.get("note") for g in self._verb(ctx, "waiting")["groups"] for i in g["items"]}
        return {n["id"] for n in notes} & listed

    def _to_triage(self, ctx: PortalContext) -> tuple[list[dict], int, list[dict]]:
        """What waits here: the requests, how many items of `## Open Decisions`, and the open notes."""
        listed = self._verb(ctx, "list", "--full", "--phase=plans")
        requests = [r for r in listed.get("requests") or () if r.get("situation") in WAITING]
        choices = sum(len(r.get("openDecisions") or ()) for r in listed.get("specs") or ())
        return requests, choices, self._open_notes(ctx)

    def summary(self, ctx: PortalContext) -> Summary:
        requests, choices, notes = self._to_triage(ctx)
        count = len(requests) + choices + len(notes)
        text = trn("{n} item para triar", "{n} itens para triar", count)
        return Summary("attention" if count else "ok", waiting=count, text=text, source=self.source,
                       metrics=(Metric(tr("Para triar"), str(count), href="#/revisao", waits=bool(count),
                                       source=tr(self.source)),),
                       overlap=len(self._counted_elsewhere(ctx, notes)))

    def inbox(self, ctx: PortalContext) -> list[InboxItem]:
        requests, choices, notes = self._to_triage(ctx)
        counted = self._counted_elsewhere(ctx, notes)
        notes = [n for n in notes if n["id"] not in counted]
        count = len(requests) + choices + len(notes)
        if not count:
            return []
        since = [str(r.get("date") or "") for r in requests] + [n["at"] for n in notes]
        return [InboxItem(panel=self.id, id="triagem", title=trn("{n} item para triar", "{n} itens para triar", count),
                          href="#/revisao", kind="note", since=min(since, default=""),
                          text=tr("Pedidos, perguntas e decisões em aberto."))]

    def available(self, ctx: PortalContext) -> str | None:
        if self.loan() is None or not hasattr(self.loan(), "verb"):
            return tr("o módulo quenching-specs não está ligado aqui: não há store para ler")
        try:
            self._notes(ctx)
        except Refused as error:
            return error.message
        return None

    def reads(self):
        return {"items": self.items, "notes": self.notes, "cited": self.cited, "options": self.options}

    def writes(self):
        return {"message": Action(self.message, "capture", runs=("note", "note-read")), "triage": Action(self.triage, "triage", runs=("triage",),
                                                                                  when={"owner": "scope", "team": "scope",
                                                                                        "milestone": "plan"})}

    # ── reads ────────────────────────────────────────────────────────────────────────────
    def _names(self, ctx: PortalContext) -> dict[str, Any]:
        """The words for the ids a note carries: people, milestones, projects and spec titles."""
        config = self._verb(ctx, "config")
        return {
            "people": marcos.people_names(config),
            "milestone": {str(m["id"]): m for m in self._verb(ctx, "milestones").get("milestones") or ()},
            "project": {str(p["id"]): p for p in self._verb(ctx, "projects").get("projects") or ()},
            "spec": {str(s["id"]): s for s in self._verb(ctx, "list", "--phase=all").get("specs") or ()},
        }

    @staticmethod
    def _item(names: Mapping[str, Any], kind: str, ident: str) -> dict[str, Any]:
        """One cited item, with its title; `missing` when the store no longer holds it."""
        found = names[kind].get(ident)
        label = str((found or {}).get("title" if kind == "spec" else "name") or "")
        return {"kind": kind, "id": ident, "label": label or (f"#{ident}" if kind == "spec" else ident),
                "word": tr(KINDS[kind]), "missing": found is None}

    def _ref(self, names: Mapping[str, Any], raw: str) -> dict[str, Any]:
        head, sep, tail = raw.partition(":")
        if sep and head in KINDS:
            return self._item(names, head, tail.removeprefix("#"))
        ident = raw.removeprefix("#")
        for kind in ("spec", "milestone", "project"):
            if ident in names[kind]:
                return self._item(names, kind, ident)
        return {"kind": "", "id": raw, "label": raw, "word": tr("Item"), "missing": False}

    def _row(self, names: Mapping[str, Any], note: Mapping[str, Any]) -> dict[str, Any]:
        target = note["target"]
        author = note.get("author")
        kind = target["kind"] if target["kind"] in KINDS else "spec"
        return {
            "id": note["id"], "at": note["at"], "text": note["text"], "subject": note["subject"],
            "subject_word": tr(SUBJECTS[note["subject"]]) if note["subject"] in SUBJECTS else note["subject"],
            "author": names["people"].get(author, author) if author else None, "agent": note["agent"],
            "spoken": bool(note.get("by")), "reply_to": note.get("replyTo"),
            "target": self._item(names, kind, str(target["id"])),
            "refs": [self._ref(names, r) for r in note["refs"]],
            "unread": note["unread"], "open": note["open"],
        }

    def notes(self, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
        """The notes, unread first then newest; the filters are the verb's own flags."""
        flags = []
        if query.get("since"):
            if query["since"] not in PERIODS:
                raise Refused(422, "sp-portal-bad-input", tr("período desconhecido"))
            flags.append(f"--since={query['since']}")
        if query.get("subject"):
            if query["subject"] not in SUBJECTS:
                raise Refused(422, "sp-portal-bad-input", tr("assunto desconhecido"))
            flags.append(f"--subject={query['subject']}")
        if query.get("author"):
            flags.append(f"--author={query['author']}")
        if query.get("spec"):
            flags.append(f"--spec={spec_ref(query['spec'], 'spec')}")
        for kind in ("milestone", "project"):
            if query.get(kind):
                flags.append(f"--{kind}={marcos.element_id(query[kind])}")
        answer = self._notes(ctx, *flags)
        if answer is None:
            # a store that keeps no notes: the card of a spec, milestone or project has nothing to show
            return {"notes": [], "writable": False, "agent": False,
                    "reader": {"known": False, "single": False, "name": None}}
        every = self._verb(ctx, "notes") if flags else answer
        names = self._names(ctx)
        texts = {n["id"]: n["text"] for n in every["notes"]}
        rows = [{**self._row(names, n), "parent": texts.get(n.get("replyTo"))} for n in answer["notes"]]
        rows.sort(key=lambda r: (r["at"], r["id"]), reverse=True)
        rows.sort(key=lambda r: not r["unread"])
        reader = answer["reader"]
        who = reader["id"]
        authors = sorted({n["author"] for n in every["notes"] if n.get("author")})
        return {
            "notes": rows,
            "reader": {"known": who is not None, "single": reader["single"],
                       "name": names["people"].get(who, who) if who and not reader["single"] else None},
            "agent": bool(self.loan().agent_run()), "writable": not ctx.read_only,
            "skipped": answer.get("skipped") or 0,
            "subjects": [(k, tr(word)) for k, word in SUBJECTS.items()],
            "authors": [[a, names["people"].get(a, a)] for a in authors],
            "milestones": [[i, str(m.get("name") or i)] for i, m in names["milestone"].items()],
            "projects": [[i, str(p.get("name") or i)] for i, p in names["project"].items()],
            "cli": f"{CQ} notes --json",
        }

    def options(self, ctx: PortalContext, _query: Mapping[str, str]) -> dict[str, Any]:
        """What the accept of a request offers."""
        config = self._verb(ctx, "config")
        milestones = self._verb(ctx, "milestones").get("milestones") or ()
        return {
            "types": [[k, v] for k, v in marcos.type_names(config).items() if k not in RESERVED_TYPES],
            "teams": [[k, v] for k, v in marcos.team_names(config).items()],
            "people": [[k, v] for k, v in marcos.people_names(config).items()],
            "milestones": [[str(m["id"]), str(m.get("name") or m["id"])] for m in milestones],
        }

    def items(self, ctx: PortalContext, _query: Mapping[str, str]) -> dict[str, Any]:
        """The three lists of the screen, each row with what every grouping reads."""
        answer = self._notes(ctx)
        names = self._names(ctx)
        config = self._verb(ctx, "config")
        teams, kinds = marcos.team_names(config), marcos.type_names(config)
        listed = self._verb(ctx, "list", "--full", "--phase=all")
        specs = {str(s["id"]): s for s in listed.get("specs") or ()}
        asked = {str(r["id"]): r for r in listed.get("requests") or ()}
        # the effective ones, inherited included, as the detail panel reads them: once per milestone, not per spec
        served = marcos.Milestones(self._verb, ctx, config).by_spec
        projects = {i: projetos.scope(self._verb, ctx, i) for i in names["project"]}
        dated = {str(n["id"]) for n in self._verb(ctx, "schedule", "--all").get("nodes") or ()
                 if portfolio._span(n) is not None}
        named = {i: str(m.get("name") or i) for i, m in names["milestone"].items()}

        def person(ident: object) -> str | None:
            return names["people"].get(ident, ident) if ident else None

        def row(ident: str) -> dict[str, Any]:
            """One spec or pending request, as a card and its groups read it."""
            found = asked.get(ident) or specs.get(ident) or {}
            kind = found.get("type") or found.get("workItemType")
            team = found.get("team")
            open_work = ident not in asked and found.get("phase") == "plans"
            return {
                "id": ident, "title": str(found.get("title") or ""), "type": marcos.type_label(kinds, kind),
                "type_id": kind or "", "team": teams.get(team, team) if team else None,
                "person": person(person_of(found)),
                "step": lane(found.get("stage"), marked(found.get("records"))) if open_work else None,
                "milestones": [named.get(m, m) for m in served.get(ident, [])],
                "projects": [str(names["project"][i].get("name") or i)
                             for i, held in projects.items() if ident in held],
            }

        def missing(found: Mapping[str, Any]) -> list[str]:
            if found.get("phase", "plans") != "plans" or found.get("level") not in LISTED_LEVELS:
                return []
            records = found.get("records") or {}
            ident = str(found["id"])
            lacks = (("dates", ident not in dated),
                     ("place", not (served.get(ident) or found.get("due"))),
                     ("effort", not (records.get("agentEffort") or records.get("humanEffort"))),
                     ("owner", not person_of(found)))
            return [word for word, lacking in lacks if lacking]

        requests = [{**row(i), "by": person(r.get("by")) or "", "by_team": self._team_of(config, r.get("by")),
                     "date": str(r.get("date") or ""), "desired": r.get("desired"), "situation": r["situation"],
                     "need": r.get("need") or ""}
                    for i, r in asked.items() if r.get("situation") in WAITING]
        requests.sort(key=lambda r: (r["date"], int(r["id"]) if r["id"].isdigit() else 0), reverse=True)

        questions = []
        for note in (answer or {}).get("notes") or ():
            if not (note["open"] and note["subject"] in ASKING):
                continue
            about = self._row(names, note)
            target = about["target"]
            base = row(target["id"]) if target["kind"] == "spec" else {
                "id": target["id"], "title": target["label"], "type": target["word"], "type_id": "", "team": None,
                "person": None, "step": None,
                "milestones": [target["label"]] if target["kind"] == "milestone" else [],
                "projects": [target["label"]] if target["kind"] == "project" else []}
            questions.append({**base, "key": note["id"], "note": note["id"], "kind": target["kind"],
                              "subject": note["subject"], "text": note["text"], "author": about["author"],
                              "agent": about["agent"], "at": note["at"]})
        questions.sort(key=lambda q: (q["at"], q["key"]), reverse=True)
        for ident, found in specs.items():
            for n, text in enumerate(found.get("openDecisions") or ()):
                questions.append({**row(ident), "key": f"{ident}:{n}", "note": None, "kind": "spec",
                                  "subject": "open-decision", "text": text, "author": None, "agent": False, "at": ""})

        lacking = [{**row(i), "missing": found} for i, s in specs.items()
                   for found in [missing(s)] if {"dates", "place", "owner"} & set(found)]
        return {"requests": requests, "questions": questions, "missing": lacking, "kept": answer is not None,
                "writable": not ctx.read_only, "agent": bool(self.loan().agent_run()),
                "skipped": (answer or {}).get("skipped") or 0, "cli": f"{CQ} list --full --json"}

    @staticmethod
    def _team_of(config: Mapping[str, Any], member: object) -> str:
        return solicitacoes.team_of_member(config, str(member or ""))

    def cited(self, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
        """One item a note cites, to show beside it."""
        kind = query.get("kind")
        if kind not in KINDS:
            raise Refused(422, "sp-portal-bad-input", tr("tipo de item desconhecido"))
        ident = spec_ref(query.get("id")) if kind == "spec" else marcos.element_id(query.get("id"))
        out = {"kind": kind, "id": ident, "word": tr(KINDS[kind]), "facts": [], "text": ""}
        if kind == "spec":
            status = self._verb(ctx, "status", ident)
            tasks = status.get("tasks") or {}
            # exit 1 is a heading the spec does not have: the answer still carries the others
            _code, read = self.loan().verb(ctx.root, ["section", ident, "Proposal", "Problem"], None)
            sections = {s["heading"]: s["body"] for s in read.get("sections") or () if s["state"] == "filled"}
            out.update(title=status.get("title", ""), text=sections.get("Proposal") or sections.get("Problem") or "",
                       href=f"#/tarefas?d=spec:{ident}",
                       facts=[tr("etapa: {step}",
                                 step=tr(dict(LANES)[lane(status.get("stage"), marked(status.get("records")))])),
                              trn("{done} de {total} tasks@@one", "{done} de {total} tasks", tasks.get("total", 0),
                                  done=tasks.get("checked", 0), total=tasks.get("total", 0))])
        elif kind == "milestone":
            found = self._verb(ctx, "milestones", ident)
            item, totals = found.get("milestone") or {}, found.get("totals") or {}
            out.update(title=item.get("name") or ident, text=item.get("motive") or item.get("text") or "",
                       href=f"#/portfolio/marcos/{ident}?d=milestone:{ident}",
                       facts=[tr("data: {date}", date=shown_day(str(item["due"]))) if item.get("due") else tr("sem data"),
                              trn("faltam {left} de {n} stories@@one", "faltam {left} de {n} stories",
                                  totals.get("total", 0), left=totals.get("remaining", 0))])
        else:
            found = self._verb(ctx, "projects", ident)
            item, totals = found.get("project") or {}, found.get("totals") or {}
            out.update(title=item.get("name") or ident, text=item.get("goal") or "",
                       href=f"#/portfolio/projeto/{ident}?d=project:{ident}",
                       facts=[trn("faltam {left} de {n} stories@@one", "faltam {left} de {n} stories",
                                  totals.get("total", 0), left=totals.get("remaining", 0))])
        return out

    # ── writes ───────────────────────────────────────────────────────────────────────────
    def _writable(self, ctx: PortalContext) -> None:
        if ctx.read_only:
            raise Refused(403, "sp-read-only", tr("o portal está em modo só leitura"))

    def triage(self, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
        """The decision on one request. The verb refuses one another person already decided."""
        self._writable(ctx)
        tarefas.text_fields(body, "decision", "type", "team", "owner", "milestone", "question", "why")
        decision = body.get("decision")
        if decision not in DECISIONS:
            raise Refused(422, "sp-portal-bad-input", tr("decisão desconhecida"))
        ident = spec_ref(body.get("spec"), "spec")
        names = {"accept": ("type", "team", "owner", "milestone"), "ask": ("question",), "abandon": ("why",)}[decision]
        flags = [f"--{name}={value}" for name in names if (value := body.get(name))]
        try:
            with tarefas.Tarefas._naming_leak(ctx, body, (("question", tr("Pergunta")), ("why", tr("Motivo")))):
                done = self._verb(ctx, "triage", ident, decision, *flags)
        except Refused as error:
            if error.code in ("sp-request-decided", "sp-request-not-requested"):
                raise Refused(409, error.code, error.message) from None
            raise
        return {"spec": ident, "action": done["action"]}

    def message(self, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
        """One note or reply. It is a person's note unless the server itself runs inside an agent: the verb reads
        that from the environment, and no `by` is ever sent from the browser."""
        self._writable(ctx)
        tarefas.text_fields(body, "kind", "subject", "text", "reply")
        kind, ident = body.get("kind"), body.get("id")
        if ident is not None and (isinstance(ident, bool) or not isinstance(ident, (str, int))):
            raise Refused(400, "sp-portal-bad-type", tr("`id` é texto ou número"))
        if kind not in KINDS:
            raise Refused(422, "sp-portal-bad-input", tr("o destino é uma spec, um marco ou um projeto"))
        ident = spec_ref(ident) if kind == "spec" else marcos.element_id(ident)
        subject = body.get("subject")
        if subject not in SUBJECTS:
            raise Refused(422, "sp-portal-bad-input", tr("assunto desconhecido"))
        text = body.get("text")
        if not isinstance(text, str) or not text.strip():
            raise Refused(422, "sp-portal-bad-input", tr("escreva o texto"))
        reply = body.get("reply")
        flags = [f"--subject={subject}"]
        if reply:
            flags.append(f"--reply={reply}")
        note = self._verb(ctx, "note", *flags, "--", f"{kind}:{ident}", text)["note"]
        if reply and not note["agent"]:
            # who answers has read it: the item leaves "Para ler" too. No person to mark for is no failure.
            self.loan().verb(ctx.root, ["note-read", str(reply)], None)
        return {"note": note["id"], "agent": note["agent"]}


PANEL = Revisao()
