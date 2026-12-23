"""`okrs` and `okr-set` — the store's objectives and their key results (`quenching.specs.okrs`).

`okrs` lists them or, given an id, shows one. `okr-set` creates or edits one objective, and one of
its key results per call (`--kr`), writing the store element with its history."""
from __future__ import annotations

import json

from quenching.specs import activity
from quenching.specs.areas import resolve_person
from quenching.specs.backends import open_backend
from quenching.specs.backends.base import BackendRefusal
from quenching.specs.commands.output import Emitter
from quenching.specs.config import load_config
from quenching.specs.contract import CONTRACTS, envelope
from quenching.specs.directory import resolve_actor
from quenching.specs.elements import render, revise, valid_id
from quenching.specs.okrs import (STATES, apply_result, described, objective_problems, printable,
                                  result_problems, results_of, with_elements, writable)
from quenching.specs.parse.fields import scalar_break
from quenching.specs.roles import is_agent_run

_SET_FLAGS = ("name", "start", "end", "owner", "state", "text", "kr")


def _refusal(code: str, message: str, **extra) -> dict:
    return {"ok": False, "code": code, "exit": 2, "message": message, **extra}


def _objectives(root: str, cfg: dict) -> tuple[list[dict], list[str], dict | None]:
    """`(objectives, unreadable ids, err)`; a store that holds no elements has the list alone."""
    backend, err = open_backend(root)
    if err:
        return [], [], err
    try:
        held, unreadable = backend.list_elements("okr")
    except BackendRefusal as refused:
        if refused.err.get("code") != "sp-element-unsupported":
            raise
        held, unreadable = [], []
    return with_elements(cfg["okrs"], held), unreadable, None


def _line(item: dict) -> str:
    period = item.get("period")
    period = period if isinstance(period, dict) else {}
    return (f"{item['id']}  [{item['state']}]  {period.get('start') or '—'} → "
            f"{period.get('end') or '—'}  owner: {item.get('owner') or '—'}  "
            f"{item.get('name') or ''}")


def _result_line(result: dict) -> str:
    measure = (f" · {result.get('direction')} {result.get('baseline', '—')} → "
               f"{result.get('target', '—')} {result.get('unit')} ({result.get('combine')})"
               if result.get("kind") == "measure" else
               f" · target {result['target']} specs" if result.get("target") else "")
    return (f"  {result.get('id')}  {result.get('name')}  [{result.get('kind')}]{measure}\n"
            f"      when: {result.get('when')}"
            + (f"\n      how: {result['how']}" if result.get("how") else ""))


def _emit(args, out: Emitter, obj: dict, kind: str, human: str) -> int:
    if getattr(args, "contract", None) in CONTRACTS and args.json:
        print(json.dumps(envelope(obj, kind, args.contract), indent=2, ensure_ascii=False))
        return 0
    out.emit(args.json, obj, human)
    return 0


def _unknown(ident: str, items: list[dict]) -> dict:
    known = [o["id"] for o in items]
    ident = printable(ident)
    return _refusal("sp-unknown-okr", f"`{ident}` is no objective of the store (known: "
                    f"{', '.join(known) or 'none'})", given=ident, known=known)


def cmd_okrs(args, root: str, out: Emitter) -> int:
    """Every objective, or one with its key results."""
    items, unreadable, err = _objectives(root, load_config(root))
    if err:
        return out.emit_err(args.json, err)
    extra = {"unreadable": unreadable} if unreadable else {}
    ident = getattr(args, "okr", None)
    if ident:
        item = next((o for o in items if o["id"] == ident), None)
        if item is None:
            return out.emit_err(args.json, _unknown(ident, items))
        return _emit(args, out, {"ok": True, "okr": item, **extra}, "okrDetail",
                     "\n".join([_line(item)] + [_result_line(r) for r in results_of(item)]))
    return _emit(args, out, {"ok": True, "count": len(items), "okrs": items, **extra}, "okrList",
                 "\n".join(_line(o) for o in items) or "no objectives — `cq specs okr-set`")


def cmd_okr_set(args, root: str, out: Emitter) -> int:
    """Create or edit one objective; no flag reads it. A blank `--start`, `--end`, `--owner` or
    `--text` clears that field. `--kr` adds or edits ONE key result, joined by its `id`: the
    fields given replace those, null clears one."""
    ident = args.okr.strip()
    cfg = load_config(root)
    given = {k: getattr(args, k, None) for k in _SET_FLAGS}
    given = {k: v.strip() for k, v in given.items() if v is not None}
    why = (getattr(args, "why", None) or "").strip() or None
    if why and not given:
        return out.emit_err(args.json, _refusal("sp-scope-conflict",
                            "--why explains a change: give the field that changes"))
    if not given:
        args.contract = None
        return cmd_okrs(args, root, out)
    bad = [k for k, v in {**given, "why": why or ""}.items() if not writable(v)]
    if bad:
        return out.emit_err(args.json, _refusal("sp-okr-invalid", f"`--{bad[0]}` holds a lone "
                                                "surrogate, which is no text"))
    if not valid_id(ident):
        return out.emit_err(args.json, _refusal("sp-bad-scalar", "an objective id is one word "
                            "of letters, digits, `.`, `_` and `-`: it names a file"))
    bad = [k for k in ("name", "owner") if k in given and scalar_break(given[k])]
    if bad or (why and scalar_break(why)) or "@" in (why or ""):
        return out.emit_err(args.json, _refusal("sp-bad-scalar", "`--name`, `--owner` and "
                            "`--why` take one line, `--why` with no e-mail"))
    if given.get("state") not in (None, *STATES):
        return out.emit_err(args.json, _refusal("sp-okr-invalid",
                            f"`state` is one of {', '.join(STATES)}"))
    patch = None
    if "kr" in given:
        try:
            patch = json.loads(given["kr"])
        except (ValueError, RecursionError):
            patch = None
        # The id is trimmed here and nowhere else: the join and the check read this one.
        if isinstance(patch, dict) and isinstance(patch.get("id"), str):
            patch["id"] = patch["id"].strip()
        if not isinstance(patch, dict) or not patch.get("id"):
            return out.emit_err(args.json, _refusal("sp-okr-invalid", "`--kr` takes ONE key "
                                "result as a JSON object with its `id`, not blank"))
    if given.get("owner") and cfg["people"]:
        actor = resolve_actor(root, cfg)["actor"] if given["owner"] == "@me" else None
        person = resolve_person(given["owner"], cfg["people"], actor)
        if person not in {p["id"] for p in cfg["people"]}:
            return out.emit_err(args.json, _refusal("sp-unknown-person",
                                f"`{given['owner']}` is no person of `specs.people`",
                                given=given["owner"]))
        given["owner"] = person
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    at = activity.stamp(activity.now_utc())
    said: dict = {}

    def write(current: dict | None, specs: dict):
        # Runs again over a newer view after a lost push: everything is read from it.
        listed = specs.get("okrs")
        listed = listed if isinstance(listed, list) else cfg["okrs"]
        entry = next((e for e in listed if isinstance(e, dict) and e.get("id") == ident), None)
        # An objective declared only in the list becomes an element here; one that is already
        # both is left for `doctor` (`sp-okr-both`), so no value of the list is dropped unsaid.
        moved = current is None and entry is not None
        before = current or (dict(entry) if moved else {"id": ident})
        changes = {k: given[k] or None for k in ("name", "owner", "state", "text")
                   if k in given}
        if "start" in given or "end" in given:
            period = before.get("period")
            # A stored period that is no object is replaced, and `replaced` names it.
            period = dict(period) if isinstance(period, dict) else {}
            for key in ("start", "end"):
                if key in given:
                    period[key] = given[key] or None
            changes["period"] = {k: v for k, v in period.items() if v} or None
        if current is None and not before.get("state"):
            changes.setdefault("state", "active")
        missing, wrong = objective_problems({**before, **changes})
        stored = before.get("keyResults")
        if patch is not None and not isinstance(stored, (list, type(None))):
            wrong.append("the stored `keyResults` is no list: fix it where it is declared")
        elif patch is not None:
            changes["keyResults"] = apply_result(stored, patch)
            result = next(r for r in changes["keyResults"]
                          if isinstance(r, dict) and r.get("id") == patch["id"])
            more_missing, more_wrong = result_problems(result)
            missing, wrong = missing + more_missing, wrong + more_wrong
        if missing or wrong:
            raise BackendRefusal(_refusal(
                "sp-okr-invalid", f"objective `{ident}` was not written: "
                f"{described(missing, wrong)}", missing=missing))
        item, replaced = revise(before, changes, at=at, actor=backend.author(),
                                agent=is_agent_run(), why=why)
        if not writable(render(item)):     # a value kept from the list, not one given now
            raise BackendRefusal(_refusal("sp-okr-invalid", f"objective `{ident}` was not "
                                          "written: a stored value holds a lone surrogate"))
        said.update(created=current is None and entry is None, replaced=replaced, item=item)
        if not moved:
            return item, None
        if item == entry:
            return None, None              # nothing changes: the entry stays where it is
        return item, {**specs, "okrs": [e for e in listed if e is not entry
                                        and not (isinstance(e, dict) and e.get("id") == ident)]}

    backend.update_element("okr", ident, write)
    item = with_elements([], [said.pop("item")])[0]
    return _emit(args, out, {"ok": True, "okr": item, **said}, "okrDetail",
                 "\n".join([_line(item)] + [f"  replaced {k}: {v}"
                                            for k, v in said["replaced"].items()]))
