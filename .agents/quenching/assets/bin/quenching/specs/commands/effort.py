"""`effort` — read, fix or withdraw a spec's agent time and human attention.

A read carries the history's range (spec 2801) beside what stands, and the default attention
(spec 2887) where none is fixed. A value is fixed with a
reason; where the history has a base, an agent's minutes also cite, as `#<id>`, a spec with a
measured time, and where it has none they are recorded with `basis: none`.
`--outside` stores the minutes a person says they spent outside the sessions, in `humanTime`.
One a person fixed is not replaced by an agent run, unless the
person said it in the conversation (`--by human-in-context`), and it is withdrawn only with a
reason, leaving in `## Execution` who, when, why and the value removed."""
from __future__ import annotations

import re

from quenching.common.frontmatter import parse_frontmatter
from quenching.specs import effort, forecast, iterations, roles
from quenching.specs.backends import open_backend
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.commands.output import Emitter, read_one
from quenching.specs.config import load_config
from quenching.specs.parse import execution
from quenching.specs.parse.derive import derive_info
from quenching.specs.parse.fields import (drop_frontmatter_record, has_email, redact_email,
                                          scalar_break, set_frontmatter_record)
from quenching.specs.parse.records import unreadable_reason
from quenching.specs.parse.sections import approval_version, filled_bodies
from quenching.specs.schema import is_done

FIELDS = {"agent": effort.AGENT_RECORD, "human": effort.HUMAN_RECORD}


def _refuse(args, out: Emitter, code: str, message: str, **extra) -> int:
    out.emit(args.json, {"ok": False, "code": code, "message": message, **extra},
             f"error: {message}")
    return 2


def _author(root: str, agent: bool) -> str:
    """The directory person's id, else which kind of run wrote it."""
    cfg = load_config(root)
    person = None
    if cfg.get("people"):
        from quenching.specs.directory import resolve_actor
        person = resolve_actor(root, cfg).get("actor")
    return (person or {}).get("id") or ("agent" if agent else "human")


def _pinned_refusal(args, out: Emitter, info: dict, records: list[str]) -> int | None:
    fm = info["frontmatter"]
    for name in records:
        held = fm.get(name)
        if effort.pinned(held):
            by, why = _shown(held.get("by")), _shown(held.get("why"))
            return _refuse(args, out, "sp-effort-pinned",
                           f"`{name}` was fixed by a person ({by}, {held.get('date')}): {why}. "
                           f"An agent does not replace it; with that person's word in the "
                           f"conversation, pass --by {effort.SPOKEN_BY}", id=info["id"],
                           record=name, by=by, why=why, date=held.get("date"))
    return None


def _shown(value):
    """A stored text as it is repeated: a value written before the e-mail check may hold one."""
    return redact_email(value) if isinstance(value, str) else value


def _removal(name: str, held: dict, by: str, why: str) -> str:
    """One line of the trail: the value removed, who had fixed it, who withdrew it and why."""
    fields = ("minutes",) if name == effort.AGENT_RECORD else effort.PARTS
    value = ", ".join(f"{k} {held.get(k)}" for k in fields)
    return (f"- effort: withdrew `{name}` ({value}; fixed via {held.get('via')} by "
            f"{_shown(held.get('by'))} on {held.get('date')}: {_shown(held.get('why'))}) — "
            f"by {by} on {iterations.today()}: {why}")


def _with_trail(info: dict, lines: list[str]) -> str:
    for line in lines:
        info = derive_info(info, execution.append(info, "Execution", line.removeprefix("- ")))
    return info["text"]


class _Unkept(Exception):
    """A history that answers this call and is not to be kept: `kept` stores nothing when `make`
    raises."""

    def __init__(self, made: tuple[list[dict], dict]) -> None:
        super().__init__()
        self.made = made


def _history_key(backend):
    archive = backend.archive_key()
    return None if archive is None else (archive, backend.events_key())


def _events(backend) -> tuple[dict, bool]:
    """`(events by spec, read)`: a refused feed is an empty one, and `read` is False."""
    try:
        return forecast.feed_events(backend), True
    except BackendRefusal:
        return {}, False


def _held_history(backend, infos: dict | None = None) -> tuple[list[dict], dict]:
    """`(rows, replay memo)`: the measured specs and what their backtest answered. A long-lived
    reader makes them once per content of the archive and of the feed, and keeps only a complete
    read of one content. `infos` are documents already read, the whole archive among them; with
    none, the documents that carry a measured time are parsed, and the rest of the archive only
    when those name one builder: the builders count the specs with no measure too, and nothing
    else of them changes the answer."""
    key = _history_key(backend)

    def make():
        events, complete = _events(backend)
        if infos is None:
            archived = backend.read_archived_marked("agentTime")
            if len(effort.done_builders(archived, events)) == 1:
                timed = {str(i["id"]) for i in archived}
                rest = backend.read_specs([s["id"] for s in backend.list_specs("archive")
                                           if str(s["id"]) not in timed])
                archived += [i for i in rest.values() if i]
        else:
            archived = [i for i in infos.values() if i.get("phase") == "archive"]
        made = effort.measured(archived, events), {}
        if key is None:
            return made
        # Documents handed in were read before the key: kept only if they are what it names.
        if complete and infos is not None:
            complete = {(str(i["id"]), i.get("_git_blob")) for i in archived} \
                == {(str(spec_id), blob) for spec_id, blob in key[0]}
        try:
            complete = complete and _history_key(backend) == key
        except BackendRefusal:
            complete = False
        if not complete:
            raise _Unkept(made)
        return made

    try:
        return backend.kept("history", key, make, always=True)
    except _Unkept as unkept:
        return unkept.made


def _history(backend) -> list[dict]:
    """The measured specs of the store."""
    return _held_history(backend)[0]


def agent_history(backend):
    """The `history` of `service.order_front`: the store is read only if a spec asks."""
    return effort.estimator(lambda: _history(backend))


def store_history(store: dict):
    """`agent_history` over a `forecast.read_store` already held, so nothing is read again."""
    return effort.estimator(lambda: effort.measured(store["archived"], store["events"]))


def scope_effort(backend, infos: dict, stories: list[str]) -> tuple[dict, dict]:
    """`(total, {id: spec_minutes})` of the stories of one scope, over the documents already read:
    the history is the archived ones among them, made only if an open spec needs it and shared by
    every scope of the same content."""
    made: list = []

    def history(info: dict) -> dict:
        if not made:
            made.append(effort.estimator(*_held_history(backend, infos)))
        return made[0](info)

    held = {key: effort.spec_minutes(infos[key], history) for key in stories}
    return effort.totals(list(held.items())), held


def _read(backend, info: dict) -> tuple[dict, dict | None]:
    """`(effort, concluded)` of one spec, over one reading of the history."""
    rows = _history(backend)
    held = effort.effort_of(info, {"agent": effort.estimate(rows, info),
                                   "human": effort.default_attention(info)})
    if info.get("phase") != "archive" or not is_done(info.get("frontmatter") or {}):
        return held, None
    mine = _events(backend)[0].get(str(info["id"]), [])
    return held, effort.concluded(rows, info, mine)


def _basis(args, out: Emitter, backend, info: dict, why: str) -> tuple[dict, int | None]:
    """`(fields, refusal)` of an agent's minutes: a measured spec cited passes; with none, a
    history with a base refuses, and one without records that there was none."""
    rows = _history(backend)
    known = {str(r["spec"]) for r in rows} - {str(info["id"])}
    if known.intersection(re.findall(r"#(\d+)", why)):
        return {}, None
    if not effort.has_base(rows, info):
        return {"basis": "none"}, None
    got = effort.estimate(rows, info)
    latest = ", ".join(f"#{e['id']} ({e['minutes']} min)" for e in got["examples"])
    return {}, _refuse(args, out, "sp-effort-no-comparables",
                       f"an agent's minutes cite in --why, as #<id>, a spec with a measured time. "
                       f"The range here is method {got['method']}; its latest specs: {latest}",
                       id=info["id"], examples=got["examples"])


def _concluded_line(done: dict | None) -> str:
    if not done:
        return ""
    got = effort.NO_BASIS if done["measured"] is None else f"{done['measured']} min"
    before = done["before"]
    said = effort.NO_BASIS if not before or before["p50"] is None \
        else f"p50 {before['p50']} · p85 {before['p85']} min as of {before['asOf']}"
    times = "" if done["times"] is None else f" ({done['times']}x)"
    apart = "" if done["background"] is None else f" + {done['background']:g} min of background jobs"
    if done["backgroundOpen"]:
        apart += f" ({done['backgroundOpen']} with no result)"
    fixed = ""
    recorded = done["recorded"]
    if recorded:
        fixed = f"; recorded estimate {recorded['minutes']} min"
        if recorded["notCounted"] == "after-start":
            fixed += ", changed after the build started: not a forecast"
        elif recorded["notCounted"]:
            fixed += ", the store does not say when the build started: not a forecast"
        elif done["ratio"] is not None:
            fixed += f", measured {done['ratio']:g}x of it"
    return f"\n  measured {got} active{times}{apart}{fixed}; before it was written: {said}"


def _attention(info: dict) -> dict:
    """`{measured, minutes, reason, outside, scope, estimate}` of a spec's `humanTime`, beside the
    recorded estimate. With no measure `measured` is False and `minutes` None, never 0; `reason` is
    why the agent's time has none either, where that is stored."""
    fm = info.get("frontmatter") or {}
    rec = fm.get("humanTime")
    rec = rec if isinstance(rec, dict) else {}
    got = {}
    for name, kind in (("minutes", float), ("outside", int)):
        try:
            got[name] = kind(rec[name])
        except (KeyError, TypeError, ValueError, OverflowError):
            got[name] = None
    held = effort.fixed(fm.get(effort.HUMAN_RECORD))
    agent = fm.get("agentTime")
    measured = got["minutes"] is not None
    reason = None if measured or not isinstance(agent, dict) else agent.get("reason")
    return {"measured": measured, **got, "reason": reason, "scope": "session",
            "estimate": effort.human_view(held)["total"]}


def _attention_line(got: dict) -> str:
    said = [f"not measured{' (' + got['reason'] + ')' if got['reason'] else ''}" if not got["measured"]
            else f"{got['minutes']:g} min (those only, a floor)"]
    if got["outside"] is not None:
        said.append(f"{got['outside']} min outside, as a person added")
    if got["estimate"] is not None:
        said.append(f"estimated {got['estimate']} min")
    return "\n  attention in the sessions: " + "; ".join(said)


def _write_outside(args, out: Emitter, backend, info: dict) -> int:
    minutes = effort.minutes_of(args.outside)
    if minutes is None or minutes > effort.AGENT_MAX:
        return _refuse(args, out, "sp-effort-bad-value",
                       f"`--outside` takes whole minutes, at most {effort.AGENT_MAX} — got "
                       f"'{args.outside}'")
    unreadable = unreadable_reason(info, "humanTime")
    if unreadable:
        return _refuse(args, out, "sp-record-unreadable", unreadable, id=info["id"],
                       record="humanTime")
    held = dict((info.get("frontmatter") or {}).get("humanTime") or {})
    held.pop("outside", None)
    if minutes:
        held.update(outside=minutes, date=iterations.today())
    text = info["text"]
    if held.keys() & {"minutes", "outside"}:
        text = set_frontmatter_record(text, "humanTime", held)
    elif "humanTime" in info["frontmatter"]:
        text = drop_frontmatter_record(text, "humanTime")
    if text != info["text"]:
        backend.write_spec(info, text)
    got = _attention({"frontmatter": parse_frontmatter(text)})
    out.emit(args.json, {"ok": True, "id": info["id"], "attention": got},
             f"{info['id']}{_attention_line(got)}")
    return 0


def cmd_effort(args, root: str, out: Emitter) -> int:
    parts = {k: getattr(args, k) for k in effort.PARTS if getattr(args, k) is not None}
    clear, only = args.clear, args.only
    writes = args.agent is not None or bool(parts)
    if clear and writes:
        return _refuse(args, out, "sp-effort-conflict", "give values or --clear — one of them")
    if only and not clear:
        return _refuse(args, out, "sp-effort-conflict", "--only goes with --clear")
    why = (args.why or "").strip()
    if writes and not why:
        return _refuse(args, out, "sp-effort-no-why", "a fixed value carries its reason: --why")
    outside = getattr(args, "outside", None)
    if outside is not None and (writes or clear or why or args.by or getattr(args, "expect", None)):
        return _refuse(args, out, "sp-effort-conflict", "--outside goes alone")
    if (why or args.by) and not (writes or clear):
        return _refuse(args, out, "sp-effort-conflict",
                       "--why and --by go with a value or with --clear")
    if why and scalar_break(why):
        return _refuse(args, out, "sp-bad-scalar", "`--why` is one line")
    # The address is never repeated back.
    if has_email(why):
        return _refuse(args, out, "sp-effort-bad-why",
                       "`--why` carries no e-mail: it is stored in the spec and is public where "
                       "the store is")
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    writes = args.agent is not None or bool(parts)
    if outside is not None:
        return _write_outside(args, out, backend, info)
    if not writes and not args.clear:
        held, done = _read(backend, info)
        attention = _attention(info)
        out.emit(args.json, {"ok": True, "id": info["id"], "effort": held, "concluded": done,
                             "attention": attention, "bands": list(effort.BANDS)},
                 f"{info['id']} — {effort.effort_line(held)}{_concluded_line(done)}"
                 f"{_attention_line(attention)}")
        return 0

    if args.clear:
        touched = [FIELDS[args.only]] if args.only else list(effort.RECORDS)
    else:
        touched = ([effort.AGENT_RECORD] if args.agent is not None else []) \
            + ([effort.HUMAN_RECORD] if parts else [])
    for name in touched:
        unreadable = unreadable_reason(info, name)
        if unreadable:
            return _refuse(args, out, "sp-record-unreadable", unreadable, id=info["id"],
                           record=name)

    expect = getattr(args, "expect", None)
    if expect is not None and expect != effort.version_of(effort.effort_of(info)):
        return _refuse(args, out, "sp-effort-changed",
                       "the fixed effort changed after it was read; nothing was written", id=info["id"])

    agent = roles.is_agent_run()
    spoken = args.by == effort.SPOKEN_BY
    if agent and not spoken:
        refused = _pinned_refusal(args, out, info, touched)
        if refused is not None:
            return refused

    text = info["text"]
    if args.clear:
        fm = info["frontmatter"]
        if not why and any(effort.pinned(fm.get(name)) for name in touched):
            return _refuse(args, out, "sp-effort-no-why",
                           "withdrawing a value a person fixed carries its reason: --why")
        by = effort.SPOKEN_BY if spoken else _author(root, agent)
        trail = [_removal(name, fm[name], by, why) for name in touched
                 if effort.fixed(fm.get(name)) and (why or effort.pinned(fm[name]))]
        if trail:
            text = _with_trail(info, trail)
        for name in touched:
            text = drop_frontmatter_record(text, name)
    else:
        stamp = {"via": "human" if spoken or not agent else "agent",
                 "by": effort.SPOKEN_BY if spoken else _author(root, agent),
                 "why": why, "date": iterations.today()}
        if args.agent is not None:
            minutes = effort.minutes_of(args.agent)
            if minutes is None:
                return _refuse(args, out, "sp-effort-bad-value",
                               f"`--agent` takes whole minutes — got '{args.agent}'")
            if minutes > effort.AGENT_MAX:
                return _refuse(args, out, "sp-effort-bad-value",
                               f"`--agent` takes at most {effort.AGENT_MAX} minutes, a week of "
                               "work without a pause: past it this is not one spec, split it")
            basis = {}
            if stamp["via"] == "agent":
                basis, refused = _basis(args, out, backend, info, why)
                if refused is not None:
                    return refused
            text = set_frontmatter_record(text, effort.AGENT_RECORD,
                                          {"minutes": minutes, **stamp, **basis})
        if parts:
            held = effort.fixed(info["frontmatter"].get(effort.HUMAN_RECORD))
            # A part is kept only from the same hand: a person's stamp never adopts an agent's.
            if held.get("via") != stamp["via"]:
                held = {}
            merged = {}
            for part in effort.PARTS:
                given = parts.get(part, held.get(part))
                if given is None:
                    return _refuse(args, out, "sp-effort-incomplete",
                                   f"a first value of yours carries --decide, --review and "
                                   f"--act (0 is a value) — `{part}` is missing")
                merged[part] = effort.band_of(given)
                if merged[part] is None:
                    bands = ", ".join(str(b) for b in effort.BANDS)
                    return _refuse(args, out, "sp-effort-bad-band",
                                   f"`--{part}` is one of {bands} minutes — got '{given}'; past "
                                   f"{effort.BANDS[-1]}, split the spec or record "
                                   f"{effort.BANDS[-1]} and say so in --why",
                                   bands=list(effort.BANDS))
            text = set_frontmatter_record(text, effort.HUMAN_RECORD, {**merged, **stamp})

    if text != info["text"]:
        backend.write_spec(info, text)
    after = effort.effort_of({"frontmatter": parse_frontmatter(text)})
    out.emit(args.json, {"ok": True, "id": info["id"], "effort": after},
             f"{info['id']} — {effort.effort_line(after)}")
    return 0


def _person(args, cfg: dict, root: str) -> tuple[str | None, str | None]:
    """`(person id, refusal message)` of `--person`: an id, a handle or `@me`."""
    value = (args.person or "").strip()
    if not value:
        return None, None
    from quenching.specs.areas import resolve_person
    from quenching.specs.directory import resolve_actor
    actor = resolve_actor(root, cfg)["actor"] if value == "@me" and cfg["people"] else None
    pid = resolve_person(value, cfg["people"], actor)
    if pid in {p["id"] for p in cfg["people"]}:
        return pid, None
    # The value is not repeated: it may be an address.
    return None, ("`--person` takes a person of `specs.people` (id, handle or @me); "
                  + ("none matches" if cfg["people"] else "this store declares no people"))


def _open_steps(backend) -> list[dict]:
    from quenching.specs import steps
    from quenching.specs.commands.steps import read_steps
    return steps.holding(read_steps(backend)[0])


def _open_findings(backend) -> list[dict]:
    """The rows of the open findings; none on a store that keeps none."""
    from quenching.specs import activity, findings
    try:
        held = findings.sift(backend.list_findings())
    except BackendRefusal:
        return []
    now = activity.now_utc()
    return [findings.row(f, False, held["phases"], now) for f in held["open"]]


def _finding_lines(item: dict) -> list[str]:
    """What an agent wrote in a finding, each text quoted."""
    from quenching.specs.findings import quoted
    said = item["reported"]
    asks = said["question"]
    return [f"title: {quoted(said['title'])}", f"question: {quoted(asks['text'])}",
            *(f"  {n}. {quoted(o)}{' (recommended)' if n == asks.get('recommended') else ''}"
              for n, o in enumerate(asks["options"], 1)),
            f"recommendation: {quoted(said['recommendation'])}"]


def cmd_waiting(args, root: str, out: Emitter) -> int:
    """What waits for each person, with the attention it asks for (`quenching.specs.waiting`)."""
    from quenching.specs import notes as notes_model, waiting
    from quenching.specs.parse import derive_info
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    if backend is None:
        return _refuse(args, out, "sp-waiting-no-store", "this repository declares no specs store")
    cfg = load_config(root)
    person, refusal = _person(args, cfg, root)
    if refusal:
        return _refuse(args, out, "sp-unknown-person", refusal)
    try:
        notes = notes_model.parse_notes(backend.read_log("notes"))
    except BackendRefusal:
        notes = []      # only the git store holds notes
    from quenching.specs.members import open_blocks
    listed = backend.list_specs("plans")
    held = {str(s["id"]): s for s in listed}
    # A question may sit on a spec already archived.
    named = {str(n["target"].get("id")) for n in notes
             if n["id"] in notes_model.open_ids(notes) and n["target"].get("kind") == "spec"}
    if named - set(held):
        held.update({str(s["id"]): s for s in backend.list_specs("archive")
                     if str(s["id"]) in named})
    batch = backend.read_specs([s["id"] for s in held.values()])
    infos = {key: batch.get(str(s["id"])) or derive_info(s, "") for key, s in held.items()}
    found = waiting.groups(waiting.entries(infos, notes, cfg, _open_steps(backend),
                                           _open_findings(backend), open_blocks(backend)),
                           cfg, person)
    if getattr(args, "versions", False):
        for item in (i for group in found for i in group["items"] if i["kind"] == "approval"):
            info = infos[str(item["spec"])]
            item["version"] = approval_version(item["spec"], info["frontmatter"].get("title"),
                                               filled_bodies(info["sections"]), root)
    obj = {"ok": True, "people": len(cfg["people"]), "groups": found}
    lines = []
    if any(i["kind"] == "finding" for group in found for i in group["items"]):
        from quenching.specs.findings import NOTICE
        obj["notice"] = NOTICE
        lines.append(NOTICE)
    if not cfg["people"]:
        obj["hint"] = "declare `specs.people` in the store's quenching.json to split by person"
    for group in found:
        minutes = effort.NO_BASIS if group["minutes"] is None else f"{group['minutes']} min"
        lines.append(f"{group['name']} — {group['specs']} specs, attention {minutes} "
                     f"({effort.NO_BASIS} in {group['noBasis']})")
        for item in group["items"]:
            target = item.get("spec") or item.get("milestone") or item.get("project") \
                or (f"step {item['step']}" if item.get("step") else "")
            held_minutes = effort.NO_BASIS if item["minutes"] is None else f"{item['minutes']} min"
            lines.append(f"  {target + '  ' if target else ''}[{item['kind']}] {item['title'][:48]} · {held_minutes}\n"
                         f"       {item['reason']}")
            if item["kind"] == "finding":
                lines += [f"       {line}" for line in _finding_lines(item)]
    if not found:
        lines.append("nothing waits for anyone")
    if "hint" in obj:
        lines.append(obj["hint"])
    out.emit(args.json, obj, "\n".join(lines))
    return 0
