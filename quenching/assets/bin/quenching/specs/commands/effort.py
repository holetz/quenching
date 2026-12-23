"""`effort` — read, fix or withdraw a spec's agent time and human attention.

A value is fixed with a reason. One a person fixed is not replaced by an agent run, unless the
person said it in the conversation (`--by human-in-context`)."""
from __future__ import annotations

from quenching.common.frontmatter import parse_frontmatter
from quenching.mcp import server
from quenching.specs import effort, iterations, roles
from quenching.specs.backends import open_backend
from quenching.specs.commands.output import Emitter, read_one
from quenching.specs.config import load_config
from quenching.specs.parse.fields import (drop_frontmatter_record, scalar_break,
                                          set_frontmatter_record)
from quenching.specs.parse.records import unreadable_reason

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
            return _refuse(args, out, "sp-effort-pinned",
                           f"`{name}` was fixed by a person ({held.get('by')}, "
                           f"{held.get('date')}): {held.get('why')}. An agent does not replace "
                           f"it; with that person's word in the conversation, pass --by "
                           f"{effort.SPOKEN_BY}", id=info["id"], record=name,
                           by=held.get("by"), why=held.get("why"), date=held.get("date"))
    return None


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
    if (why and not writes) or (args.by and not (writes or clear)):
        return _refuse(args, out, "sp-effort-conflict",
                       "--why goes with a value, --by with a value or --clear")
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    writes = args.agent is not None or bool(parts)
    if not writes and not args.clear:
        held = effort.effort_of(info)
        out.emit(args.json, {"ok": True, "id": info["id"], "effort": held},
                 f"{info['id']} — {effort.effort_line(held)}")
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

    # A tool call is an agent run whatever the server's environment says.
    agent = server.in_tool_call() or roles.is_agent_run()
    spoken = args.by == effort.SPOKEN_BY
    if agent and not spoken:
        refused = _pinned_refusal(args, out, info, touched)
        if refused is not None:
            return refused

    text = info["text"]
    if args.clear:
        for name in touched:
            text = drop_frontmatter_record(text, name)
    else:
        if why and scalar_break(why):
            return _refuse(args, out, "sp-bad-scalar", "`--why` is one line")
        stamp = {"via": "human" if spoken or not agent else "agent",
                 "by": effort.SPOKEN_BY if spoken else _author(root, agent),
                 "why": why, "date": iterations.today()}
        if args.agent is not None:
            minutes = effort.minutes_of(args.agent)
            if minutes is None:
                return _refuse(args, out, "sp-effort-bad-value",
                               f"`--agent` takes whole minutes — got '{args.agent}'")
            text = set_frontmatter_record(text, effort.AGENT_RECORD,
                                          {"minutes": minutes, **stamp})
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
