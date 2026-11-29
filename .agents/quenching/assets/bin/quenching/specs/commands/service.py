"""`service` and `due` — a spec's class of service and its committed due date — and `rank`, the
open front in class-of-service order with the WSJF drafted from the cost of delay.

The two setters write ONE frontmatter key each (`classOfService`, `due`) through the backend, in
the mold of `cmd_plan_field`: no value reads (the declared value and the derived service), a value
writes after checking it, `--clear` removes the key. The cost of delay is the `costOfDelay`
record, written by `cq specs record`. The git store's write path turns each write into an event."""
from __future__ import annotations

from quenching.specs.backends import open_backend
from quenching.specs.commands.output import Emitter, read_one
from quenching.specs.commands.fields import parse_field_date
from quenching.specs.config import load_config
from quenching.specs.parse.fields import (scalar_break, set_frontmatter_key,
                                          strip_frontmatter_keys)
from quenching.specs.service import CLASSES, spec_service

# The verb → the frontmatter key it writes.
SERVICE_KEYS = {"service": "classOfService", "due": "due"}


def _refuse(args, out: Emitter, code: str, message: str, **extra) -> int:
    out.emit(args.json, {"ok": False, "code": code, "field": SERVICE_KEYS[args.field],
                         "message": message, **extra}, f"error: {message}")
    return 2


def _shown(key: str, current, service: dict) -> str:
    if key == "due":
        if current:
            return str(current)
        if service["due"]:
            return f"(none declared; effective {service['due']} via milestone " \
                   f"{service['dueMilestone']})"
        return "(none)"
    return current or f"(none; reads {service['classOfService']})"


def cmd_service_field(args, root: str, out: Emitter) -> int:
    """Read or set ONE of `classOfService` (verb `service`) and `due`. `args.field` names the
    verb."""
    key = SERVICE_KEYS[args.field]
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
        service = spec_service(info, cfg)
        out.emit(args.json, {"ok": True, "id": info["id"], key: current, "service": service},
                 f"{info['id']} — {key}: {_shown(key, current, service)}")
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
    if key == "due":
        stored = parse_field_date(value)
        if stored is None:
            return _refuse(args, out, "sp-bad-due", f"'{value}' is not a real YYYY-MM-DD date",
                           given=value)
    else:
        stored = value.lower()
        if stored not in CLASSES:
            return _refuse(args, out, "sp-unknown-class",
                           f"`{value}` is no class of service ({', '.join(CLASSES)})",
                           given=value, known=list(CLASSES))
    text = set_frontmatter_key(info["text"], key, stored)
    backend.write_spec(info, text)
    obj = {"ok": True, "id": info["id"], key: stored, "previous": current}
    after = spec_service({**info, "frontmatter": {**info["frontmatter"], key: stored}}, cfg)
    missing_due = stored == "fixed-date" and not after["due"]
    if missing_due:
        obj["dueMissing"] = True
    out.emit(args.json, obj,
             f"{info['id']} — {key}: {stored}"
             + (f"  (was {current})" if current and current != stored else "")
             + ("\n  warning: fixed-date with no due — set `cq specs due` or a milestone "
                "with a due" if missing_due else ""))
    return 0
