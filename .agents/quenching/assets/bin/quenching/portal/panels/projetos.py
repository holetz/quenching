"""A project as the portal's screens read and write it, over `cq specs projects`, `milestones <id>`, `status <epic>`
and `project-set`.

The scope of a project and its counts are what `cq specs projects <id>` answers, and those of each of its milestones
what `cq specs milestones <id>` answers; nothing here walks the links or counts stories again. One `projects <id>`
read says which milestones every spec of the project serves. No forecast is asked: a milestone here is only
"Entregue" or "Atrasado", the two words that need none. A date is the schedule's own; a spec with none has none.
No panel of its own: the `portfolio` and `tarefas` panels use it. A read takes the panel's `verb`
(`verb(ctx, *argv)`); a write takes the `tarefas` panel (`board`), for its retry and refusals. The portal writes a
project by `project-set` alone, with `--expect` carrying what the screen showed."""
from __future__ import annotations

import json
from functools import partial
from typing import Any, Mapping

from quenching.common.output import shell_line
from quenching.portal.panel import PortalContext, Refused
from quenching.portal.panels import marcos
from quenching.portal.panels.reading import lane, marked, person_of, pr_verdicts, progress, read_whole, spec_ref, unproven
from quenching.portal.words import noted, order, tr
from quenching.specs.parse.fields import has_email


def listing(verb: marcos.Verb, ctx: PortalContext) -> list[dict[str, Any]]:
    """`[{id, name, state}]` of every project; none where the store cannot say."""
    try:
        found = verb(ctx, "projects").get("projects") or []
    except Refused:
        return []
    return [{"id": str(p["id"]), "name": str(p.get("name") or p["id"]), "state": p.get("state")} for p in found]


def by_milestone(verb: marcos.Verb, ctx: PortalContext) -> dict[str, list[dict[str, str]]]:
    """`{milestone id: [{id, name}]}` of the projects that link it, by name; none where the store cannot say."""
    try:
        found = verb(ctx, "projects").get("projects") or []
    except Refused:
        return {}
    held: dict[str, list[dict[str, str]]] = {}
    for p in sorted(found, key=lambda p: order(str(p.get("name") or p["id"]))):
        for ident in p.get("milestones") or ():
            held.setdefault(str(ident), []).append({"id": str(p["id"]), "name": str(p.get("name") or p["id"])})
    return held


def _detail(verb: marcos.Verb, ctx: PortalContext, ident: str) -> dict:
    # The id comes from the address: it must be an id, never a flag of the verb.
    wanted = marcos.element_id(ident)
    try:
        return verb(ctx, "projects", wanted)
    except Refused as error:
        if error.code == "sp-unknown-project":
            if not read_whole(partial(verb, ctx), ("projects",)):
                raise Refused(422, "sp-element-unreadable", tr("o projeto `{id}` não pôde ser lido do store, e pode "
                                                               "existir: rode `cq specs doctor`", id=wanted)) from None
            raise Refused(404, error.code, tr("não há projeto `{id}`", id=wanted)) from None
        raise


def scope(verb: marcos.Verb, ctx: PortalContext, ident: str) -> set[str] | None:
    """The ids of every spec the project reaches, or None when no project is asked for."""
    if not ident:
        return None
    return {str(r["id"]) for r in _detail(verb, ctx, ident).get("specs") or ()}


def known_ids(verb: marcos.Verb, ctx: PortalContext, rows: list[Mapping[str, Any]]) -> set[str] | None:
    """The ids of the store's projects, unreadable ones included, when a row names one; else, or where the store
    cannot say, None."""
    if not any(r.get("project") or r.get("projects") for r in rows):
        return None
    try:
        found = verb(ctx, "projects")
    except Refused:
        return None
    if found.get("storeRead"):
        return None
    return {str(p["id"]) for p in found.get("projects") or ()} | {str(i) for i in found.get("unreadable") or ()}


def gone_projects(verb: marcos.Verb, ctx: PortalContext, rows: object) -> dict[str, list[str]]:
    """`{step id: [ids]}`: the projects an open step among `rows` names and the store no longer holds. The rows of a
    spec and of the schedule carry no link, so the steps are asked for theirs."""
    if not any(s["state"] in ("proposed", "open") for s in rows or ()):
        return {}
    try:
        steps = verb(ctx, "steps", "--open").get("steps") or []
    except Refused:
        return {}
    known = known_ids(verb, ctx, steps)
    if known is None:
        return {}
    return {str(s["id"]): [str(p) for p in s.get("projects") or () if str(p) not in known] for s in steps}


def step_rows(found: object, people: Mapping[str, str],
              gone: Mapping[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """The human steps a verb answered, with the owner's name and the day each is drawn on: its due, or the day it
    was closed. `gone` is what `gone_projects` answered."""
    return [{"id": str(s["id"]), "name": str(s.get("name") or s["id"]), "state": s["state"],
             "owner": people.get(str(s["owner"]), s["owner"]) if s.get("owner") else None,
             "due": s.get("due") or None, "day": s.get("date") or s.get("due") or None,
             "by": people.get(str(s["by"]), s["by"]) if s.get("by") else None,
             "result": s.get("result") or None, "specs": [str(i) for i in s.get("specs") or ()],
             "gone": (gone or {}).get(str(s["id"]), []),
             "dependsOn": s.get("dependsOn") or None}
            for s in found or ()]


def step_ids(verb: marcos.Verb, ctx: PortalContext, ident: str) -> set[str]:
    """The human steps of one project, as `cq specs projects <id>` answers them."""
    return {str(s["id"]) for s in _detail(verb, ctx, ident).get("steps") or ()}


def effort_totals(verb: marcos.Verb, ctx: PortalContext, ident: str) -> dict[str, Any]:
    """The effort totals `cq specs projects <id>` answers, asked apart from the screen."""
    found = _detail(verb, ctx, ident)
    return {"effort": found.get("effort"), "cli": shell_line(["cq", "specs", "projects", found["project"]["id"], "--json"])}


def _state(row: Mapping[str, Any], full: Mapping[str, Any]) -> str:
    if row.get("done"):
        return "done"
    if row.get("verdict"):
        return row["verdict"]
    if row.get("blocked"):
        return "blocked"
    return "build" if lane(row.get("stage"), marked(full.get("records"))) in ("build", "review") else "design"


STATES = ("active", "paused", "done")     # `specs/projects.py`, repeated: this pillar never imports `specs`
_FIELDS = ("name", "goal", "owner", "state")
_MAX_GOAL, _MAX_LINKS = 20_000, 200
_FIELD = {"name": noted("nome"), "goal": noted("objetivo"), "owner": noted("dono"), "state": noted("estado")}
_STATE = {"active": noted("Ativo"), "paused": noted("Pausado"), "done": noted("Concluído")}
_KIND = {"epics": noted("épicos"), "milestones": noted("marcos"), "specs": noted("specs"),
         "steps": noted("etapas humanas")}
#: The `via` of a scope that composition gives: linking the spec again would say nothing new.
_COVERED = ("epic", "feature")


def _state_word(state: object) -> str:
    return tr(_STATE[state]) if state in _STATE else str(state or "")


def index(verb: marcos.Verb, ctx: PortalContext) -> dict[str, Any]:
    """Every project with its owner, state and stories, active ones first: the list of the screen, asked apart from
    the screen itself (one `projects <id>` for each)."""
    listed = verb(ctx, "projects").get("projects") or []
    if not listed:
        return {"projects": []}
    people = marcos.people_names(verb(ctx, "config"))
    details = [verb(ctx, "projects", str(p["id"])) for p in listed]
    everything = {str(r["id"]): r for r in verb(ctx, "list", "--full", "--phase", "all")["specs"]}
    verdicts = pr_verdicts(partial(verb, ctx), everything,
                           (r["id"] for d in details for r in d.get("specs") or ()))
    found = []
    for item, detail in zip(listed, details):
        owner, state = item.get("owner"), item.get("state") or "active"
        found.append({"id": str(item["id"]), "name": str(item.get("name") or item["id"]), "state": state,
                      "owner": people.get(str(owner), owner) if owner else None,
                      "totals": unproven(detail.get("totals") or {}, detail.get("specs") or (), verdicts)})
    found.sort(key=lambda p: (STATES.index(p["state"]) if p["state"] in STATES else len(STATES), order(p["name"])))
    return {"projects": found}


def options(verb: marcos.Verb, ctx: PortalContext) -> dict[str, Any]:
    """What a project may link and who may own it, asked when a dialog opens: the open specs, the epics and
    features among them, the milestones and the people."""
    open_ = [r for r in verb(ctx, "list", "--full")["specs"] if r.get("phase", "plans") == "plans"]

    def rows(found: list) -> list[dict[str, str]]:
        return [{"id": str(r["id"]), "title": str(r.get("title") or "")} for r in found]

    composite = [r for r in open_ if r.get("level") in ("epic", "feature")]
    return {"people": [{"id": k, "name": v} for k, v in marcos.people_names(verb(ctx, "config")).items()],
            "epics": rows(composite), "specs": rows([r for r in open_ if r not in composite]),
            "milestones": [{"id": str(m["id"]), "title": str(m.get("name") or m["id"])}
                           for m in verb(ctx, "milestones").get("milestones") or ()]}


def holding(verb: marcos.Verb, ctx: PortalContext, asked: str) -> dict[str, Any]:
    """Every project and, for each spec of `asked` (comma-separated) it reaches, why: `direct` is its own link."""
    wanted = [spec_ref(i, "specs") for i in str(asked or "").split(",") if i.strip()]
    found = []
    for item in verb(ctx, "projects").get("projects") or []:
        detail = verb(ctx, "projects", str(item["id"]))
        direct = _direct(detail["project"])
        holds = {str(r["id"]): {"via": r.get("via"), "because": str(r.get("because") or ""),
                                "direct": str(r["id"]) in direct}
                 for r in detail.get("specs") or () if str(r["id"]) in wanted}
        holds.update({i: {"via": "direct", "because": "", "direct": True} for i in wanted
                      if i in direct and i not in holds})
        found.append({"id": str(item["id"]), "name": str(item.get("name") or item["id"]),
                      "state": item.get("state") or "active", "holds": holds})
    found.sort(key=lambda p: (STATES.index(p["state"]) if p["state"] in STATES else len(STATES), order(p["name"])))
    return {"projects": found}


def of_specs(verb: marcos.Verb, ctx: PortalContext, ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """`{spec id: [{id, name, state, direct}]}`: the projects that reach each spec, active ones first; `direct` is its
    own link. None where the store cannot say."""
    try:
        found = holding(verb, ctx, ",".join(ids))["projects"]
    except Refused:
        return {}
    return {spec: [{**{k: p[k] for k in ("id", "name", "state")}, "direct": p["holds"][spec]["direct"]}
                   for p in found if spec in p["holds"]] for spec in ids}


def _direct(project: Mapping[str, Any]) -> set[str]:
    return {str(i) for key in ("epics", "specs") for i in project.get(key) or ()}


def _goal(body: Mapping[str, Any]) -> str:
    value = body.get("goal")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise Refused(422, "sp-portal-bad-input", tr("`goal` é texto"))
    if len(value) > _MAX_GOAL:
        raise Refused(422, "sp-portal-bad-input", tr("o objetivo passa de {n} caracteres", n=_MAX_GOAL))
    return value.strip()


def _optional(body: Mapping[str, Any], name: str) -> str:
    value = body.get(name)
    return " ".join(value.split()) if isinstance(value, str) else ""


def _ids(body: Mapping[str, Any], name: str, read=spec_ref) -> list[str]:
    value = body.get(name)
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > _MAX_LINKS:
        raise Refused(422, "sp-portal-bad-input", tr("`{name}` é uma lista", name=name))
    found = [read(v, name) if read is spec_ref else read(v) for v in value]
    return list(dict.fromkeys(found))


def _write(board, ctx: PortalContext, argv: list[str], body: Mapping[str, Any]) -> dict[str, Any]:
    """One `project-set`: a lost race, an id in use and a link that remains are said with what is there now."""
    with board._naming_leak(ctx, body, (("name", tr("Nome")), ("goal", tr("Objetivo")))):
        code, payload = board._retried(ctx, argv)
        refusal = payload.get("code")
        if refusal == "sp-project-invalid":
            for name, word in (("name", tr("Nome")), ("goal", tr("Objetivo"))):
                if has_email(body.get(name)):
                    raise Refused(422, "sp-project-email", tr(
                        "o campo {field} tem um e-mail, que o store não grava: remova e envie de novo; nada foi gravado",
                        field=word))
        if refusal == "sp-project-exists":
            raise Refused(409, refusal, tr("já existe o projeto `{id}` ({name}), e nada foi gravado: escolha outro "
                                           "nome, ou abra o projeto para editar", id=payload.get("id"),
                                           name=payload.get("name") or payload.get("id")))
        if refusal == "sp-project-changed":
            current = payload.get("current") or {}
            people = marcos.people_names(board._verb(ctx, "config"))
            said = {"name": lambda v: f"“{v}”", "goal": lambda v: f"“{v}”", "owner": lambda v: people.get(v, v),
                    "state": _state_word}
            now = "; ".join(f"{tr(_FIELD[k])}: {said[k](current[k]) if current.get(k) else '—'}"
                            for k in payload.get("changed") or () if k in said)
            raise Refused(409, refusal, tr("o projeto mudou depois que esta tela o leu, e nada foi gravado. "
                                           "Agora está assim: {now}. Confira e envie de novo", now=now),
                          {"current": current})
        if refusal == "sp-unknown-project":
            raise _removed(argv[1])
        if refusal == "sp-project-linked":
            linked = "; ".join(f"{tr(_KIND[k])}: {', '.join('#' + i if k in ('epics', 'specs') else i for i in v)}"
                               for k, v in (payload.get("linked") or {}).items() if k in _KIND)
            raise Refused(409, refusal, tr("o projeto ainda liga {linked}, e nada foi removido: desligue antes, ou "
                                           "conclua ou pause o projeto", linked=linked))
        if refusal == "sp-not-linked":
            raise Refused(409, refusal, tr("a ligação já não existe no projeto, e nada foi gravado: recarregue e "
                                           "confira"))
        if code != 0 or payload.get("ok") is False:
            board._refuse(payload)
    return payload


def _removed(ident: str) -> Refused:
    """A write names a project the screen showed and the store no longer holds."""
    return Refused(404, "sp-project-removed", tr("o projeto `{id}` foi removido, e nada foi gravado: recarregue a "
                                                 "página", id=ident))


def _known(board, ctx: PortalContext, value: object) -> dict:
    """The project a write names, as `projects <id>` answers it; an unknown id is a 404."""
    wanted = str(value or "")
    try:
        return _detail(board._verb, ctx, wanted)
    except Refused as error:
        if error.code == "sp-unknown-project":
            raise _removed(marcos.element_id(wanted)) from None
        raise


def _seen(body: Mapping[str, Any]) -> str:
    """`was`, what the screen showed, as the `--expect` of `project-set`."""
    was = body.get("was")
    if not isinstance(was, dict) or set(was) != set(_FIELDS) \
            or not all(v is None or isinstance(v, str) for v in was.values()):
        raise Refused(409, "sp-project-shown-missing", tr("esta tela não informa o projeto que mostrou, e nada foi "
                      "gravado: recarregue a página, confira e envie de novo"))
    return json.dumps(was, ensure_ascii=False)


def create(board, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
    """A new project, with what it links: its id comes from the name, and one in use refuses."""
    name, goal, owner = marcos._value(body, "name"), _goal(body), _optional(body, "owner")
    ident = marcos.slug(name)
    if not ident:
        raise Refused(422, "sp-portal-bad-input", tr("o nome precisa ter ao menos uma letra ou um número"))
    specs = [*_ids(body, "epics"), *_ids(body, "specs")]
    milestones = _ids(body, "milestones", marcos.milestone_id)
    argv = ["project-set", ident, f"--name={name}", "--expect=none",
            *([f"--goal={goal}"] if goal else []), *([f"--owner={owner}"] if owner else []),
            *([f"--add={','.join(specs)}"] if specs else []),
            *([f"--add-milestones={','.join(milestones)}"] if milestones else [])]
    _write(board, ctx, argv, body)
    return {"project": ident}


def edit(board, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
    """The fields that differ from `was`, the values the screen showed; a value that moved since refuses."""
    ident = str(_known(board, ctx, body.get("project"))["project"]["id"])
    expect = _seen(body)
    was = body["was"]
    state = str(body.get("state") or "")
    if state not in STATES:
        raise Refused(422, "sp-portal-bad-input", tr("`state` é active, paused ou done"))
    now = {"name": marcos._value(body, "name"), "goal": _goal(body), "owner": _optional(body, "owner"),
           "state": state}
    flags = [f"--{key}={value}" for key, value in now.items() if value != (was.get(key) or "")]
    if not flags:
        return {"project": ident, "unchanged": True}
    why = _optional(body, "why")
    _write(board, ctx, ["project-set", ident, *flags, f"--expect={expect}", *([f"--why={why}"] if why else [])],
           body)
    return {"project": ident}


def link(board, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
    """Link and unlink specs, epics, features and milestones. A spec the project already reaches by composition is
    not linked again (`already`), and one it holds only that way is not unlinked (`kept`)."""
    detail = _known(board, ctx, body.get("project"))
    ident = str(detail["project"]["id"])
    direct = _direct(detail["project"])
    reached = {str(r["id"]): r for r in detail.get("specs") or ()}

    def why(spec: str) -> dict[str, str]:
        row = reached.get(spec) or {}
        return {"spec": spec, "via": "direct" if spec in direct else str(row.get("via") or ""),
                "because": "" if spec in direct else str(row.get("because") or "")}

    add, remove = _ids(body, "add"), _ids(body, "remove")
    add_milestones = _ids(body, "add_milestones", marcos.milestone_id)
    remove_milestones = _ids(body, "remove_milestones", marcos.milestone_id)
    if not (add or remove or add_milestones or remove_milestones):
        raise Refused(422, "sp-portal-bad-input", tr("escolha o que ligar ou desligar"))
    already = [why(i) for i in add if i in direct or (reached.get(i) or {}).get("via") in _COVERED]
    skipped = {row["spec"] for row in already}
    add = [i for i in add if i not in skipped]
    kept = [why(i) for i in remove if i not in direct]
    remove = [i for i in remove if i in direct]
    flags = [f"--{flag}={','.join(ids)}" for flag, ids in
             (("add", add), ("remove", remove), ("add-milestones", add_milestones),
              ("remove-milestones", remove_milestones)) if ids]
    if flags:
        _write(board, ctx, ["project-set", ident, *flags, "--expect=exists"], body)
    return {"project": ident, "added": add, "removed": remove, "already": already, "kept": kept}


def remove(board, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
    """Remove a project that links nothing, over the values the screen showed."""
    ident = str(_known(board, ctx, body.get("project"))["project"]["id"])
    done = _write(board, ctx, ["project-set", ident, "--remove-project", f"--expect={_seen(body)}"], body)
    return {"project": ident, "removed": True,
            **({"openQuestions": done["openQuestions"]} if done.get("openQuestions") else {})}


def view(verb: marcos.Verb, ctx: PortalContext, ident: str, everything: Mapping[str, Mapping[str, Any]],
         spans: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """One project: its progress, each of its milestones with the stories still missing, the ones in no milestone and
    its epics and features. `everything` is `{id: row}` of the full list, `spans` `{id: {start, end}}` of the schedule."""
    detail = _detail(verb, ctx, ident)
    item = detail["project"]
    config = verb(ctx, "config")
    people, labels = marcos.people_names(config), marcos.type_names(config)

    def spec(row: Mapping[str, Any]) -> dict[str, Any]:
        spec_id = str(row["id"])
        full = everything.get(spec_id) or {}
        kind, who, span = full.get("workItemType"), person_of(full), spans.get(spec_id) or {}
        tasks = row.get("tasks") or {}
        return {"id": spec_id, "title": str(row.get("title") or ""), "type": marcos.type_label(labels, kind),
                "state": _state(row, full), "person": people.get(who, who) if who else None,
                "tasks": progress({"total": tasks.get("total"), "checked": tasks.get("checked")}),
                "start": span.get("start"), "end": span.get("end")}

    rows = detail.get("specs") or []
    declared = {str(m["id"]): m for m in verb(ctx, "milestones").get("milestones") or ()}
    wanted = {str(i) for i in item.get("milestones") or ()}
    wanted |= {str(i) for r in rows for i in r.get("otherMilestones") or ()}
    names = sorted(wanted & set(declared), key=lambda i: (declared[i].get("due") or "9999-12-31", i))
    views = {name: verb(ctx, "milestones", name) for name in names}
    # One read for the project's specs and those of its milestones, which may reach further.
    verdicts = pr_verdicts(partial(verb, ctx), everything,
                           (r["id"] for held in (rows, *(v.get("specs") or () for v in views.values())) for r in held))
    totals = unproven(detail.get("totals") or {}, rows, verdicts)
    missing = [r for r in rows if r.get("story") and not r.get("done")]
    found = []
    for name in names:
        meta = declared[name]
        counts = unproven(views[name].get("totals") or {}, views[name].get("specs") or (), verdicts)
        word = marcos.situation(meta, counts, None)
        own = [spec(r) for r in missing if name in (r.get("otherMilestones") or ())]
        # A delivered milestone is in no `otherMilestones`: nothing of it is missing here.
        found.append({
            "id": name, "name": str(meta.get("name") or name), "due": meta.get("due") or None,
            "delivered": meta.get("delivered") or None, "totals": counts, "specs": own,
            "outside": 0 if meta.get("delivered") else max(counts["remaining"] - len(own), 0),
            "situation": {"key": word, "word": tr(marcos.SITUATION[word][0]), "tone": marcos.SITUATION[word][1]}
            if word in ("delivered", "late") else None,
        })
    shown = {m["id"] for m in found}
    loose = [spec(r) for r in missing if not shown.intersection(r.get("otherMilestones") or ())]
    finished = [spec(r) for r in rows if r.get("story") and r.get("done")]
    composites = []
    for row in rows:
        spec_id = str(row["id"])
        full = everything.get(spec_id) or {}
        if row.get("story") or full.get("level") not in ("epic", "feature"):
            continue
        counts = (verb(ctx, "status", spec_id).get("composition") or {}).get("progress") or {}
        composites.append({**spec(row), "level": full["level"],
                           "progress": {k: int(counts.get(k, 0)) for k in ("done", "total")}})
    composites.sort(key=lambda c: (c["level"] != "epic", order(c["title"])))
    owner = item.get("owner")

    def linked(*keys: str) -> list[dict[str, str]]:
        return [{"id": str(i), "title": str((everything.get(str(i)) or {}).get("title") or "")}
                for key in keys for i in item.get(key) or ()]

    return {
        "id": str(item["id"]), "name": str(item.get("name") or item["id"]), "goal": item.get("goal") or None,
        "owner": people.get(str(owner), owner) if owner else None, "state": item.get("state") or "active",
        "owner_id": owner or None,
        "linked": {"epics": linked("epics"), "specs": linked("specs"),
                   "milestones": [{"id": str(i), "title": str((declared.get(str(i)) or {}).get("name") or i)}
                                  for i in item.get("milestones") or ()]},
        "totals": totals,
        "milestones": found, "loose": loose, "done": finished, "composites": composites,
        "steps": step_rows(detail.get("steps"), people),
        "unresolved": [str(i) for i in detail.get("unresolved") or ()],
        "foreign": [str(i) for i in detail.get("foreign") or ()],
        "cli": shell_line(["cq", "specs", "projects", item["id"], "--json"]),
    }
