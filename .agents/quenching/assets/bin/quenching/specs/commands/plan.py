"""`milestone` — which milestone a spec delivers.

The setter writes ONE frontmatter key, through the backend, in the mold of `cmd_scope_field`: no
value reads (the declared value and the spec's plan), a value writes after checking it against
`specs.milestones`, `--clear` removes the key. The git store's write path turns each write into a
`field` event. Iterations (sprints) left with spec 2613: there is no `iteration` setter any more.

`milestones` lists the declared milestones with their state on today's UTC day, or, given an id,
shows that one with the specs whose frontmatter names it."""
from __future__ import annotations

import json

from quenching.specs.areas import spec_scope
from quenching.specs.backends import open_backend
from quenching.specs.commands.output import Emitter, display_locator, read_one
from quenching.specs.config import load_config
from quenching.specs.contract import CONTRACTS, envelope
from quenching.specs.iterations import milestone_state, spec_plan
from quenching.specs.parse import derive_info
from quenching.specs.parse.tasks import malformed_field, spec_progress
from quenching.specs.parse.fields import (scalar_break, set_frontmatter_key,
                                          strip_frontmatter_keys)

PLAN_FIELDS = ("milestone",)


def _refuse(args, out: Emitter, code: str, message: str, **extra) -> int:
    out.emit(args.json, {"ok": False, "code": code, "field": args.field, "message": message,
                         **extra}, f"error: {message}")
    return 2


def unknown(field: str, value: str, cfg: dict) -> dict:
    """The refusal for an id `specs.milestones` does not declare."""
    known = [i["id"] for i in cfg.get(f"{field}s") or []]
    return {"ok": False, "code": f"sp-unknown-{field}", "given": value, "known": known,
            "message": f"`{value}` is no {field} of the store — declare it in "
                       f"`specs.{field}s` (known: {', '.join(known) or 'none'})"}


def _resolve(field: str, value: str, info: dict, cfg: dict) -> tuple[dict | None, dict | None]:
    """`(the milestone, None)` or `(None, refusal)`."""
    items = cfg.get(f"{field}s") or []
    item = next((i for i in items if i["id"] == value), None)
    return (item, None) if item else (None, unknown(field, value, cfg))


def cmd_plan_field(args, root: str, out: Emitter) -> int:
    """Read or set the spec's `milestone`. `args.field` names it."""
    key = args.field
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    cfg = load_config(root)
    current = info["frontmatter"].get(key) or None
    clear = getattr(args, "clear", False)
    if args.value is not None and clear:
        return _refuse(args, out, "sp-scope-conflict", "give a value or --clear — one of them")

    if args.value is None and not clear:
        plan = spec_plan(info, cfg)
        shown = current or "(none)"
        if key == "milestone" and plan["milestoneDue"]:
            shown += f"  (due {plan['milestoneDue']})"
        out.emit(args.json, {"ok": True, "id": info["id"], key: current, "plan": plan},
                 f"{info['id']} — {key}: {shown}")
        return 0

    if clear:
        if current is not None:
            backend.write_spec(info, strip_frontmatter_keys(info["text"], (key,)))
        out.emit(args.json, {"ok": True, "id": info["id"], key: None, "previous": current},
                 f"{info['id']} — {key}: cleared" + (f"  (was {current})" if current else ""))
        return 0

    value = args.value.strip()
    bad = scalar_break(value)
    if bad or not value:
        return _refuse(args, out, "sp-bad-scalar", f"`{key}:` is one non-empty line — "
                                                   f"got {bad or 'nothing'}")
    item, refusal = _resolve(key, value, info, cfg)
    if refusal:
        out.emit(args.json, {**refusal, "field": key}, f"error: {refusal['message']}")
        return 2
    stored = item["id"]
    backend.write_spec(info, set_frontmatter_key(info["text"], key, stored))
    obj = {"ok": True, "id": info["id"], key: stored, "previous": current}
    out.emit(args.json, obj,
             f"{info['id']} — {key}: {stored}"
             + (f"  (was {current})" if current and current != stored else ""))
    return 0


def _committed(root: str, field: str, ident: str, cfg: dict, out: Emitter,
               as_json: bool) -> tuple[list[dict] | None, int | None]:
    """The rows of every spec, archived included, whose `field:` is `ident`."""
    backend, err = open_backend(root)
    if err:
        return None, out.emit_err(as_json, err)
    specs = backend.list_specs(None)
    batch = backend.read_specs([s["id"] for s in specs])
    rows = []
    for s in specs:
        info = batch.get(str(s["id"])) or derive_info(s, "")
        if (info["frontmatter"].get(field) or None) != ident:
            continue
        checked, blocked, total = spec_progress(info)
        plan = spec_plan(info, cfg)
        rows.append({"id": s["id"], "title": info["frontmatter"].get("title", ""),
                     "phase": s["phase"], "path": display_locator(s["path"], root),
                     "stage": info["stage"],
                     "tasks": {"checked": checked, "blocked": blocked, "total": total},
                     **malformed_field(info),
                     "team": spec_scope(info, cfg)["team"],
                     "milestone": plan["milestone"]})
    return rows, None


def _emit_json(obj: dict, kind: str, args) -> int:
    name = getattr(args, "contract", None)
    print(json.dumps(envelope(obj, kind, name) if name in CONTRACTS else obj,
                     indent=2, ensure_ascii=False))
    return 0


def _plan_view(args, root: str, out: Emitter, field: str) -> int:
    """`milestones`: the list, or one milestone and its specs. `field` is the singular."""
    cfg = load_config(root)
    items = [{**i, "state": milestone_state(i)} for i in cfg[f"{field}s"]]
    ident = getattr(args, field, None)
    kind = f"{field}List"
    if ident:
        item = next((i for i in items if i["id"] == ident), None)
        if item is None:
            refusal = unknown(field, ident, cfg)
            out.emit(args.json, refusal, f"error: {refusal['message']}")
            return 2
        rows, code = _committed(root, field, ident, cfg, out, args.json)
        if rows is None:
            return code
        obj = {"ok": True, field: item, "count": len(rows), "specs": rows}
        if args.json:
            return _emit_json(obj, f"{field}Detail", args)
        print(_line(field, item))
        for r in rows:
            print(f"  {r['id']}  {r['title'][:50]}  [{r['phase']} · {r['stage']}]  "
                  f"{r['tasks']['checked']}/{r['tasks']['total']}"
                  + (f" · {len(r['malformedTasks'])} malformed (sp-task-malformed)"
                     if r.get("malformedTasks") else ""))
        if not rows:
            print(f"  no spec names {field} {ident}")
        return 0
    team = getattr(args, "team", None)
    if team:
        items = [i for i in items if i.get("team") == team]
    obj = {"ok": True, "count": len(items), f"{field}s": items}
    if args.json:
        return _emit_json(obj, kind, args)
    if not items:
        print(f"no {field}s" + (" match" if team else
                                f" declared — `specs.{field}s` in the store's quenching.json"))
        return 0
    print(f"{field}s ({len(items)})")
    for i in items:
        print("  " + _line(field, i))
    return 0


def _line(field: str, item: dict) -> str:
    return (f"{item['id']}  team: {item.get('team') or '—'}  due: {item.get('due') or '—'}  "
            f"[{item['state']}]")


def cmd_milestones(args, root: str, out: Emitter) -> int:
    """The declared milestones (`--team` narrows), or one and the specs that deliver it."""
    return _plan_view(args, root, out, "milestone")
