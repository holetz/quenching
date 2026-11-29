"""`iteration` and `milestone` — which iteration a spec is committed to and which milestone it
delivers.

The two setters write ONE frontmatter key each, through the backend, in the mold of
`cmd_scope_field`: no value reads (the declared value and the spec's plan), a value writes after
checking it against `specs.iterations`/`specs.milestones`, `--clear` removes the key.
`iteration @current` resolves the current iteration of the spec's effective team. The git store's
write path turns each write into a `field` event."""
from __future__ import annotations

from quenching.specs.areas import spec_scope
from quenching.specs.backends import open_backend
from quenching.specs.commands.output import Emitter, read_one
from quenching.specs.config import load_config
from quenching.specs.iterations import CURRENT, current_iterations, spec_plan
from quenching.specs.parse.fields import (scalar_break, set_frontmatter_key,
                                          strip_frontmatter_keys)

PLAN_FIELDS = ("iteration", "milestone")


def _refuse(args, out: Emitter, code: str, message: str, **extra) -> int:
    out.emit(args.json, {"ok": False, "code": code, "field": args.field, "message": message,
                         **extra}, f"error: {message}")
    return 2


def unknown(field: str, value: str, cfg: dict) -> dict:
    """The refusal for an id `specs.iterations`/`specs.milestones` does not declare."""
    known = [i["id"] for i in cfg.get(f"{field}s") or []]
    return {"ok": False, "code": f"sp-unknown-{field}", "given": value, "known": known,
            "message": f"`{value}` is no {field} of the store — declare it in "
                       f"`specs.{field}s` (known: {', '.join(known) or 'none'})"}


def _resolve(field: str, value: str, info: dict, cfg: dict) -> tuple[dict | None, dict | None]:
    """`(the iteration or milestone, None)` or `(None, refusal)`."""
    items = cfg.get(f"{field}s") or []
    if field == "iteration" and value == CURRENT:
        team = spec_scope(info, cfg)["team"]
        found = current_iterations(items, team=team)
        if len(found) != 1:
            ids = [i["id"] for i in found]
            return None, {"ok": False, "code": "sp-iteration-not-current", "team": team,
                          "candidates": ids,
                          "message": f"{'team ' + team if team else 'no team'} has "
                                     + (f"{len(ids)} current iterations ({', '.join(ids)})"
                                        if ids else "no current iteration")}
        return found[0], None
    item = next((i for i in items if i["id"] == value), None)
    return (item, None) if item else (None, unknown(field, value, cfg))


def cmd_plan_field(args, root: str, out: Emitter) -> int:
    """Read or set ONE of `iteration`/`milestone`. `args.field` names it."""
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
        if key == "iteration" and plan["iterationState"]:
            shown += f"  ({plan['iterationStart']}..{plan['iterationEnd']}, " \
                     f"{plan['iterationState']})"
        elif key == "milestone" and plan["milestoneDue"]:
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
    team = spec_scope(info, cfg)["team"]
    mismatch = bool(key == "iteration" and item.get("team") and team and item["team"] != team)
    backend.write_spec(info, set_frontmatter_key(info["text"], key, stored))
    obj = {"ok": True, "id": info["id"], key: stored, "previous": current}
    if mismatch:
        obj.update({"teamMismatch": True, "team": team, "iterationTeam": item["team"]})
    out.emit(args.json, obj,
             f"{info['id']} — {key}: {stored}"
             + (f"  (was {current})" if current and current != stored else "")
             + (f"\n  warning: iteration {stored} belongs to team {item['team']}, the spec to "
                f"team {team}" if mismatch else ""))
    return 0
