"""The milestones as the portal's screens read them, over `cq specs milestones` and `forecast`.

The scope of a milestone has one computation (`specs/milestone_scope.py`), which `cq specs milestones <id>`
answers; every screen that counts what is missing (Marcos, Gantt, board, portfolio, spec) reads that verb and counts
nothing on its own. The forecast is the `before` side of `cq specs forecast --what-if ""`, each milestone at its place
in the `rank` queue; a store with too little history answers no date and no chance, and no screen then invents one. The
date changes and the priority simulation of the Marcos screen live here too. No panel of its own: the `portfolio`,
`tarefas` and `entregas` panels use it.
Every function takes the panel's `verb` (`verb(ctx, *argv)`).

`today` is the local day of the machine that serves the portal (`common/dates.py`), not the browser's and not UTC."""
from __future__ import annotations

import re
import unicodedata
from datetime import date
from functools import partial
from typing import Any, Callable, Mapping

from quenching.common.dates import local_day, today
from quenching.common.output import shell_line
from quenching.portal.panel import PortalContext, Refused
from quenching.portal.panels.reading import archived_verdicts, level_of, said_whole, unproven
from quenching.portal.words import noted, tr, trn
from quenching.specs.steps import HOLDING

Verb = Callable[..., dict]

#: The words of a milestone's situation, with the tone of the seal.
SITUATION = {"delivered": (noted("Entregue"), "ok"), "late": (noted("Atrasado"), "critical"),
             "risk": (noted("Em risco"), "attention"), "on-time": (noted("No prazo"), "ok")}
#: Why a milestone shows no forecast, by the verdicts its stories carry.
NO_FORECAST = {("unmerged",): noted("Sem previsão: há story com pull request sem merge."),
               ("unread",): noted("Sem previsão: há story ainda não lida."),
               ("unmerged", "unread"): noted("Sem previsão: há story com pull request sem merge e story ainda não "
                                             "lida.")}
UNREAD = noted("Sem previsão: não foi possível ler a previsão.")
#: A forecast with no date: the queue is not done within `forecast.HORIZON_DAYS`.
BEYOND = noted("Sem previsão: além do horizonte de dez anos.")
#: A forecast is asked with one seed, so two screens never disagree.
SEED = "1"
#: The most specs a simulation adds to a milestone, the bound of `forecast --what-if`.
MAX_ADD = 1000
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# The ids the CLI accepts (`specs/elements.py` `ID_RE`).
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,114}$")
#: The fields of a milestone's history in the screen's words.
_FIELD = {"due": noted("Data"), "name": noted("Nome"), "motive": noted("Motivo"), "text": noted("Texto"),
          "order": noted("Ordem"),
          "owner": noted("Dono"), "delivered": noted("Entregue em"), "doneWhen": noted("Pronto quando"),
          "history": noted("Histórico")}


def effort_totals(verb: Verb, ctx: PortalContext, ident: object) -> dict[str, Any]:
    """The effort totals `cq specs milestones <id>` answers, asked apart from the screen."""
    wanted = element_id(ident)
    try:
        found = verb(ctx, "milestones", wanted)
    except Refused as error:
        if error.code == "sp-unknown-milestone":
            raise Refused(404, error.code, tr("não há marco `{id}`", id=wanted)) from None
        raise
    return {"effort": found.get("effort"), "cli": shell_line(["cq", "specs", "milestones", wanted, "--json"])}


def people_names(config: Mapping[str, Any]) -> dict[str, str]:
    return {str(p["id"]): str(p.get("name") or p["id"]) for p in config.get("people") or ()}


def team_names(config: Mapping[str, Any]) -> dict[str, str]:
    return {str(t["id"]): str(t.get("name") or t["id"]) for t in config.get("teams") or ()}


#: The words of the types a store usually declares without a `name`.
_TYPE_WORDS = {"defect": noted("Bug"), "bug": noted("Bug"), "chore": noted("Manutenção"),
               "spike": noted("Investigação"),
               "hotfix": noted("Hotfix"), "epic": noted("Épico"), "spec": noted("Spec")}


def type_word(kind: str) -> str:
    """A readable word for a type key the store declares no `name` for."""
    return tr(_TYPE_WORDS[kind]) if kind in _TYPE_WORDS else kind.replace("-", " ").capitalize()


def type_label(labels: Mapping[str, str], kind: object) -> str | None:
    return (labels.get(str(kind)) or type_word(str(kind))) if kind else None


def type_names(config: Mapping[str, Any]) -> dict[str, str]:
    """`{key: label}` of the types the store declares: the entry's `name`, else a readable word for the key."""
    return {key: str(value.get("name") or type_word(key))
            for key, value in (config.get("workItemTypes") or {}).items()}


def what_if(verb: Verb, ctx: PortalContext, items: list[str]) -> dict[str, Any]:
    """The `forecast --what-if` block of `items`, nothing written: the one call the portal makes of the queue, with
    one seed, so what a simulation shows as before is what every screen shows."""
    flags = [part for item in items for part in ("--what-if", item)]
    return verb(ctx, "forecast", *flags, "--seed", SEED).get("forecast") or {}


def simulate(verb: Verb, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
    """What putting `milestone` ahead (`ahead=1`), or adding `add` specs to it, does to every milestone's date.
    Nothing is written; `command` asks the PO flow for the change."""
    ident = milestone_id(query.get("milestone"))
    declared = verb(ctx, "milestones").get("milestones") or []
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
    block = what_if(verb, ctx, items)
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
                               *(p for i in items for p in ("--what-if", i)), "--seed", SEED,
                               "--json"])}


def _past(side: Mapping[str, Any], due: str) -> bool:
    """Whether one side of a simulation ends after `due`; no date is past the horizon, later than any."""
    return side["p85"] is None or side["p85"] > due


def _side(side: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not side:
        return None
    chance = side.get("probabilityByDue")
    out = {"date": side.get("p85"), "chance": None if chance is None else round(float(chance) * 100)}
    return out if out["date"] else {**out, "off": tr(BEYOND)}


def po_command(request: str) -> str:
    """The request to copy. It names a delivery by its id alone: a name is free text, and an agent reads the paste."""
    return f"/quenching-specs po {request}"


def since_day(text: str) -> str:
    """The `since` of a read: an `AAAA-MM-DD` day, or empty."""
    if not text:
        return ""
    try:
        if not _DAY.match(text) or len(text) != 10:
            raise ValueError(text)
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise Refused(422, "sp-portal-bad-input", tr("`since` é uma data AAAA-MM-DD")) from None


def moved_dates(rows: list[Mapping[str, Any]], since: str) -> list[dict[str, Any]]:
    """The dates of the milestones `rows` (`{id, name, history}`) moved on or after the local day `since`, newest
    first. Declaring a milestone with a date moves none."""
    found = [{"id": str(m["id"]), "name": str(m.get("name") or m["id"]), "day": day, "from": h.get("from"),
              "to": h.get("to"), "why": h.get("why")}
             for m in rows for h in m.get("history") or ()
             if h.get("field") == "due" and h.get("from") and (day := local_day(str(h.get("at") or ""))) >= since]
    return sorted(found, key=lambda r: (r["day"], r["name"]), reverse=True)


def date_changes(verb: Verb, ctx: PortalContext, query: Mapping[str, str]) -> dict[str, Any]:
    """The milestone dates that changed since the day `since`, from the list alone: no scope and no forecast."""
    since = since_day(query.get("since") or "")
    declared = verb(ctx, "milestones").get("milestones") or []
    return {"since": since, "moved": moved_dates(declared, since) if since else []}


def unfinished_of(epic: Mapping[str, Any], specs: Mapping[str, dict]) -> list[str]:
    """What the epic still has to do, a release left out."""
    return [s for s in epic["unfinished"] if level_of(specs.get(s) or {}) != "release"]


def epic_outlook(epic: Mapping[str, Any], specs: Mapping[str, dict], stories_of: Mapping[str, list[str]],
                 milestones: "Milestones") -> dict[str, Any]:
    """What an epic says by its milestones: situation, date, forecast and, with none, why and the request to copy.
    `epic` is a row of the Portfólio, and nothing is read here. It has a forecast only when all its open work is in open
    milestones, each story at its nearest one."""
    found = {"due": None, "situation": None, "forecast": None, "forecast_off": None, "command": None,
             "delivered": False}
    if epic["error"]:
        return {**found, "forecast_off": tr("Sem leitura: {error}", error=epic["error"])}
    segments = epic["segments"]
    total, done = sum(segments.values()), segments.get("done", 0)
    leaves = [s for s in unfinished_of(epic, specs) if not stories_of.get(s)]
    undefined = any(m["spec"] is None and m["state"] not in ("done", "dropped") for m in epic["members"])
    found["delivered"] = bool(total) and done == total and not leaves and not undefined
    if found["delivered"] or not (leaves or undefined):
        return found
    held, outside = {}, undefined
    for spec in leaves:
        first = next((i for i in milestones.by_spec.get(spec, ()) if not milestones.index[i]["delivered"]), None)
        if first is None:
            outside = True
        else:
            held[first] = milestones.index[first]
    ask = po_command(tr("ponha o épico #{id} em um marco", id=epic["id"]))
    if not held:
        return {**found, "command": ask,
                "forecast_off": tr("Sem previsão: o épico não está em marco, e só os marcos têm lugar na fila.")}
    dues = [m["due"] for m in held.values() if m["due"]]
    found["due"] = max(dues) if len(dues) == len(held) else None
    doubts = tuple(k for k in ("unmerged", "unread") if segments.get(k))
    blind = next((m for m in held.values() if m["forecast"] is None), None)
    seen = None
    if outside:
        found.update(due=None, command=ask, forecast_off=tr("Sem previsão: parte do que falta está fora de marcos."))
    elif doubts:
        found["forecast_off"] = tr(NO_FORECAST[doubts])
    elif blind is not None:
        found["forecast_off"] = tr('Sem previsão: o marco "{name}" não tem previsão.', name=blind["name"])
    else:
        sides = [m["forecast"] for m in held.values()]
        risk = next((f["risk"] for f in sides if f["risk"] != "on-track"), "on-track")
        dates = [f["date"] for f in sides]
        seen = found["forecast"] = {"date": None if None in dates else max(dates), "risk": risk, "chance": None}
        if None in dates:
            found["forecast_off"] = tr(BEYOND)
    totals = {"total": total, "done": done, "remaining": total - done, "blocked": segments.get("blocked", 0)}
    word = situation({"due": found["due"]}, totals, seen) if total > done else None
    if word:
        text, tone = SITUATION[word]
        found["situation"] = {"key": word, "word": tr(text), "tone": tone}
    return found


def queue_forecasts(verb: Verb, ctx: PortalContext) -> dict[str, dict[str, Any]]:
    """`{id: {date, risk, chance}}` of the milestones with something to do, each judged at its place in the `rank`
    queue, at 85%; `date` is None past the horizon, and the whole is empty when the store cannot forecast. A refused
    read raises `Refused`."""
    block = what_if(verb, ctx, [""])
    if block.get("status") != "ok":
        return {}
    found = {}
    for row in block["milestones"]:
        side = row["before"]
        if side:
            chance = side.get("probabilityByDue")
            found[str(row["id"])] = {"date": side["p85"], "risk": side.get("risk"),
                                     "chance": None if chance is None else round(float(chance) * 100)}
    return found


def situation(meta: Mapping[str, Any], totals: Mapping[str, int], seen: Mapping[str, Any] | None) -> str | None:
    """`delivered`, `late`, `risk`, `on-time`, or None when nothing tells: no story, or no history."""
    if meta.get("delivered") or (totals["total"] and not totals["remaining"]):
        return "delivered"
    if not totals["remaining"]:
        return None
    due = meta.get("due")
    if due and str(due) < today():
        return "late"
    if totals["blocked"] or (seen and seen.get("risk") not in (None, "on-track")):
        return "risk"
    return "on-time" if seen and seen.get("risk") == "on-track" else None


def done_by_stories(verb: Verb, ctx: PortalContext, idents: list[str]) -> set[str]:
    """Which of the milestones `idents` have stories and none left, as the Marcos screen counts them, from their scopes
    in one read; none when that read is refused."""
    try:
        scopes = verb(ctx, "scopes", *idents)["scopes"]
    except Refused:
        return set()
    verdicts = archived_verdicts(partial(verb, ctx),
                                 [r["id"] for rows in scopes.values() for r in rows if r["phase"] == "archive"],
                                 lambda: {str(r["id"]): r for r in verb(ctx, "list", "--full", "--phase", "all")["specs"]})
    found = set()
    for ident, rows in scopes.items():
        stories = [r for r in rows if r["story"]]
        done = sum(1 for r in stories if r["done"])
        totals = {"total": len(stories), "done": done, "remaining": len(stories) - done, "blocked": 0}
        if situation({}, unproven(totals, rows, verdicts), None) == "delivered":
            found.add(ident)
    return found


class Milestones:
    """Every declared milestone with its scope, read once per request."""

    def __init__(self, verb: Verb, ctx: PortalContext, config: Mapping[str, Any]) -> None:
        self.people = people_names(config)
        listed = verb(ctx, "milestones")
        declared = listed.get("milestones") or []
        self.list: list[dict[str, Any]] = []
        self.by_spec: dict[str, list[str]] = {}
        views = [(meta, verb(ctx, "milestones", str(meta["id"]))) for meta in declared]
        self.whole = all(map(said_whole, (listed, *(view for _, view in views))))     # nothing of them went unread
        archived = [r["id"] for _, view in views for r in view.get("specs") or () if r.get("phase") == "archive"]
        verdicts = archived_verdicts(       # one read for every milestone
            partial(verb, ctx), archived,
            lambda: {str(r["id"]): r for r in verb(ctx, "list", "--full", "--phase", "all")["specs"]})
        queued: dict[str, dict[str, Any]] | None = None     # one read, only if a milestone needs a date
        unread = False
        for meta, view in views:
            ident = str(meta["id"])
            totals = unproven(view.get("totals") or {}, view.get("specs") or (), verdicts)
            doubts = tuple(sorted({r["verdict"] for r in view.get("specs") or ()
                                   if r.get("story") and r.get("verdict")}))
            off = tr(NO_FORECAST[doubts]) if doubts and not meta.get("delivered") else None
            open_due = not meta.get("delivered") and totals["remaining"] and meta.get("due")
            seen = None
            if open_due and not off:
                if queued is None:
                    try:
                        queued = queue_forecasts(verb, ctx)
                    except Refused:
                        queued, unread = {}, True
                seen = queued.get(ident)
                if unread:
                    off = tr(UNREAD)
                elif seen and seen["date"] is None:
                    off = tr(BEYOND)
            word = situation(meta, totals, seen)
            rows = {str(r["id"]): r for r in view.get("specs") or ()}
            self.list.append({
                "forecast_off": off,
                "id": ident, "name": str(meta.get("name") or ident), "due": meta.get("due") or None,
                "delivered": meta.get("delivered") or None, "totals": totals, "forecast": seen,
                "situation": None if word is None else {"key": word, "word": tr(SITUATION[word][0]),
                                                        "tone": SITUATION[word][1]},
                "owner": self.people.get(str(meta.get("owner")), meta.get("owner")) if meta.get("owner") else None,
                "owner_id": str(meta.get("owner") or ""),
                "done_when": list(meta.get("doneWhen") or ()), "rows": rows,
                "motive": meta.get("motive") or None, "text": meta.get("text") or None,
                "history": list(meta.get("history") or ()), "impediments": list(view.get("impediments") or ()),
                "steps": list(view.get("steps") or ()), "effort": view.get("effort") or {},
                "order": meta.get("order"),
            })
            for spec in rows:
                self.by_spec.setdefault(spec, []).append(ident)
        self._hold(verb, ctx)
        self.list.sort(key=lambda m: (m["due"] is None, m["due"] or "", m["id"]))
        self.index = {m["id"]: m for m in self.list}
        for held in self.by_spec.values():
            held.sort(key=lambda i: (self.index[i]["due"] is None, self.index[i]["due"] or "", i))

    def _hold(self, verb: Verb, ctx: PortalContext) -> None:
        """Puts on each milestone what its open or proposed steps hold (`held`). The store is asked once, and only
        where a blocked story and such a step meet."""
        meeting = [(m, [str(s["id"]) for s in m["steps"] if s.get("state") in HOLDING]) for m in self.list
                   if any(r.get("why") == "blocked" for r in m["impediments"])]
        if not any(steps for _, steps in meeting):
            return
        holds = verb(ctx, "holds")["holds"]
        for m, steps in meeting:
            m["held"] = {spec for step in steps for spec in holds.get(step, ())}

    def chip(self, ident: str) -> dict[str, Any]:
        m = self.index[ident]
        return {"id": ident, "name": m["name"], "due": m["due"]}

    def of(self, spec: str) -> list[dict[str, Any]]:
        """The milestones the spec serves, the nearest date first."""
        return [self.chip(i) for i in self.by_spec.get(spec, ())]

    def serving(self, spec: str) -> list[dict[str, Any]]:
        """`of`, with why the spec is in each one; `direct` is its own link."""
        found = []
        for ident in self.by_spec.get(spec, ()):
            row = self.index[ident]["rows"][spec]
            found.append({**self.chip(ident), "why": why(row), "direct": row.get("via") == "direct"})
        return found

    def next_of(self, specs: list[str]) -> dict[str, Any] | None:
        """The nearest open milestone any of `specs` serves, with how many more there are."""
        found = {i for s in specs for i in self.by_spec.get(s, ())}
        open_ones = [m for m in self.list if m["id"] in found and not m["delivered"]]
        return {**self.chip(open_ones[0]["id"]), "more": len(open_ones) - 1} if open_ones else None

    def current(self, wanted: str) -> dict[str, Any] | None:
        """The one asked for, or None when none is: the screen opens no detail of its own choosing."""
        if not wanted:
            return None
        if wanted not in self.index:
            raise Refused(404, "sp-unknown-milestone", tr("não há marco `{id}`", id=wanted))
        return self.index[wanted]



def _said(value: object) -> str:
    """A history value as one short line: a list as its count, nothing as a dash."""
    if value is None or value == "":
        return "—"
    if isinstance(value, list):
        return trn("{n} item", "{n} itens", len(value))
    return " ".join(str(value).split())


def history(m: Mapping[str, Any], people: Mapping[str, str]) -> list[dict[str, Any]]:
    """The changes of one milestone, newest first: what, from and to, who and why."""
    rows = [{"at": str(row.get("at") or ""), "day": local_day(str(row.get("at") or "")), "who": people.get(str(row.get("actor")), row.get("actor")),
             "agent": bool(row.get("agent")), "field": str(row.get("field") or ""),
             "label": tr(_FIELD.get(str(row.get("field") or "").split(".")[0], str(row.get("field") or ""))),
             "from": _said(row.get("from")), "to": _said(row.get("to")), "why": row.get("why") or None}
            for row in m.get("history") or () if isinstance(row, Mapping)]
    return rows[::-1]


def impediments(m: Mapping[str, Any]) -> list[dict[str, Any]]:
    """What holds the milestone back, as `cq specs milestones <id>` answers it."""
    return [{"spec": str(r["id"]), "title": str(r.get("title") or ""), "why": r.get("why"),
             "waiting": [str(w) for w in r.get("waiting") or ()]} for r in m.get("impediments") or ()]


def blocked_count(m: Mapping[str, Any]) -> int:
    """What is blocked in the milestone: its steps nobody has closed and the blocked stories none of them holds. The
    order between specs (a story another one waits for) is not counted."""
    held = m.get("held") or ()
    return (sum(r.get("why") == "blocked" and str(r["id"]) not in held for r in m.get("impediments") or ())
            + sum(s.get("state") in HOLDING for s in m.get("steps") or ()))


def card(m: Mapping[str, Any]) -> dict[str, Any]:
    return {k: m[k] for k in ("id", "name", "due", "situation", "totals")}


def why(row: Mapping[str, Any]) -> str:
    """Why a story is in the milestone, in words, from the scope's `via` and `because`."""
    via = row.get("via")
    if via == "feature":
        return tr("Pela feature")
    if via == "epic":
        return tr("Pelo épico")
    if via == "dependency":
        return tr("Dependência: {because} precisa dela", because=row.get('because'))
    return tr("Ligada direto")


def shared(milestones: Milestones, ident: str) -> list[dict[str, Any]]:
    """The open stories of `ident` that also serve another open milestone, with the one whose date holds."""
    here = milestones.index[ident]
    found = []
    for spec, row in here["rows"].items():
        others = [milestones.index[i] for i in milestones.by_spec.get(spec, ())
                  if i != ident and not milestones.index[i]["delivered"]]
        if not others or not row.get("story") or row.get("done"):
            continue
        first = others[0]
        mine = here["due"] is not None and (first["due"] is None or here["due"] <= first["due"])
        found.append({"spec": spec, "title": str(row.get("title") or ""),
                      "others": [milestones.chip(m["id"]) for m in others],
                      "holds": tr("Vale o prazo deste marco, que vem antes.") if mine else
                               tr("Vale o prazo do outro, que vem antes.")})
    return found


def ready_command(rows: list[Mapping[str, Any]]) -> str:
    """The command that runs what is ready among `rows` (`{id, stage, blocked, done}`): shown to copy, the
    portal starts no process."""
    ready = [str(r["id"]) for r in rows
             if r.get("stage") in ("ready", "approved", "executing") and not r.get("blocked") and not r.get("done")]
    return f"/quenching-specs orchestrate {' '.join(ready)}" if ready else ""


def _value(body: Mapping[str, Any], name: str) -> str:
    value = body.get(name)
    text = " ".join(value.split()) if isinstance(value, str) else ""
    if not text:
        raise Refused(422, "sp-portal-bad-input", tr("`{name}` é obrigatório", name=name))
    if len(text) > 200:
        raise Refused(422, "sp-portal-bad-input", tr("`{name}` passa de 200 caracteres", name=name))
    return text


def _due(body: Mapping[str, Any]) -> str:
    text = _value(body, "due")
    if not _DAY.match(text):
        raise Refused(422, "sp-portal-bad-input", tr("`due` é uma data AAAA-MM-DD"))
    return text


def element_id(value: object) -> str:
    """`value` as the id of a store element, else a 404: an address that names none."""
    text = str(value or "")
    if not _ID.match(text):
        raise Refused(404, "sp-unknown-project", tr("id inválido"))
    return text


def milestone_id(value: object) -> str:
    text = str(value or "").strip()
    if not _ID.match(text):
        raise Refused(422, "sp-portal-bad-input", tr("id de marco inválido"))
    return text


def slug(name: str) -> str:
    plain = unicodedata.normalize("NFD", name.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:60]


def create(verb: Verb, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
    """Declare a new milestone from its name and date; a name already declared refuses."""
    name, due = _value(body, "name"), _due(body)
    ident = milestone_id(slug(name))
    if any(str(m["id"]) == ident for m in verb(ctx, "milestones").get("milestones") or ()):
        raise Refused(422, "sp-portal-bad-input", tr("já existe o marco `{id}`", id=ident))
    verb(ctx, "milestone-set", ident, f"--name={name}", f"--due={due}")
    return {"milestone": ident}


def _unmoved(verb: Verb, ctx: PortalContext, argv: tuple[str, ...], code: str, message: str) -> None:
    """Run a write that names what it expects to find; the store saying otherwise is the 409 `code`."""
    try:
        verb(ctx, *argv)
    except Refused as refused:
        if refused.code != "sp-milestone-changed":
            raise
        raise Refused(409, code, tr(message)) from refused


_DATE_CHANGED = noted("a data deste marco mudou desde que você a carregou; feche, confira a data nova e mude de novo")


def move(verb: Verb, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
    """Move the date of a milestone; the reason goes to its history. `was` is the date the screen showed: a date
    that is no longer that one refuses with 409."""
    ident, due, why = milestone_id(body.get("milestone")), _due(body), _value(body, "why")
    was = body.get("was")
    if not isinstance(was, str) or (was and not _DAY.match(was)):
        raise Refused(422, "sp-portal-bad-input", tr("`was` é a data que a tela mostrava, ou vazio"))
    if not any(str(m["id"]) == ident for m in verb(ctx, "milestones").get("milestones") or ()):
        raise Refused(404, "sp-unknown-milestone", tr("não há marco `{id}`", id=ident))
    _unmoved(verb, ctx, ("milestone-set", ident, f"--due={due}", f"--why={why}", f"--expect-due={was}"),
             "sp-portal-date-changed", _DATE_CHANGED)
    return {"milestone": ident}


_OWNER_CHANGED = noted("o dono deste marco mudou desde que você o carregou; feche, confira quem é e troque de novo")


def set_owner(verb: Verb, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
    """Set the owner of a milestone, "" for none. `was` is the owner the screen showed: one that is no longer that
    person refuses with 409."""
    ident, owner, was = milestone_id(body.get("milestone")), body.get("owner"), body.get("was")
    if not isinstance(owner, str) or not isinstance(was, str):
        raise Refused(422, "sp-portal-bad-input", tr("`owner` e `was` são o dono escolhido e o que a tela mostrava"))
    if owner and owner not in people_names(verb(ctx, "config")):
        raise Refused(422, "sp-portal-bad-input", tr("`owner` não é uma pessoa do store"))
    if not any(str(m["id"]) == ident for m in verb(ctx, "milestones").get("milestones") or ()):
        raise Refused(404, "sp-unknown-milestone", tr("não há marco `{id}`", id=ident))
    _unmoved(verb, ctx, ("milestone-set", ident, f"--owner={owner}", f"--expect-owner={was}"),
             "sp-portal-owner-changed", _OWNER_CHANGED)
    return {"milestone": ident}
