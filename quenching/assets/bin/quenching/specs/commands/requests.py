"""`request` and `triage` — ask for work, and decide what was asked (spec 3361).

A request is a spec that is not work yet (`quenching.specs.requests`). Asking is open to anyone
the store lets write; the three decisions are the role action `triage`."""
from __future__ import annotations

import re
from datetime import date

from quenching.common.dates import today
from quenching.specs import notes as notes_model, requests as model
from quenching.specs.areas import spec_scope
from quenching.specs.backends import BackendRefusal, open_backend
from quenching.specs.backends.base import require_store_writes
from quenching.specs.commands.granular import refuse_mojibake
from quenching.specs.commands.notes import append_note
from quenching.specs.commands.output import (Emitter, display_locator, read_one,
                                            refuse_omitted)
from quenching.specs.commands.plan import unknown
from quenching.specs.commands.scope import check_value
from quenching.specs.config import load_config, resolve_subject, resolve_type_key
from quenching.specs.parse import derive_info
from quenching.specs.parse.edit import MOJIBAKE_THRESHOLD, mojibake_words, upsert_section
from quenching.specs.parse.fields import (has_email, scalar_break, set_frontmatter_key,
                                          set_frontmatter_record, yaml_title_scalar)
from quenching.specs.schema import DEFAULT_VERIFICATION, capture_form, load_schema

MAX_WHY = 400


def _refuse(args, out: Emitter, code: str, message: str, **extra) -> int:
    out.emit(args.json, {"ok": False, "code": code, "message": message, **extra},
             f"refused: {message}")
    return 2


def _quote(text: str) -> str:
    """The requester's words as a blockquote: no line of theirs can open a heading, a task or a
    fence of the document."""
    return "\n".join(f"> {line}".rstrip() for line in text.strip().splitlines())


def _who(backend) -> str:
    """The directory id, else git's author name; never an e-mail."""
    name = " ".join(str(getattr(backend, "author", lambda: None)() or "").split())
    return name if name and not has_email(name) else "unknown"


def _day(value: str) -> str | None:
    try:
        return date.fromisoformat(value).isoformat() if re.fullmatch(r"\d{4}-\d\d-\d\d", value) \
            else None
    except ValueError:
        return None


def cmd_request(args, root: str, out: Emitter) -> int:
    title, asked_today, need = (str(v or "").strip() for v in (args.title, args.today, args.need))
    if scalar_break(args.title or ""):
        return _refuse(args, out, "sp-bad-title", "a title is one line with no control character")
    if not (title and asked_today and need):
        return _refuse(args, out, "sp-request-missing-field",
                       "a request takes a title, `--today` (what happens today) and `--need` "
                       "(what the person needs)")
    if any(has_email(v) for v in (title, asked_today, need)):
        return _refuse(args, out, "sp-request-email",
                       "a request carries no e-mail address: everyone reads it")
    if len(garbled := mojibake_words(f"{title}\n{asked_today}\n{need}")) >= MOJIBAKE_THRESHOLD:
        return refuse_mojibake(args, out, garbled)
    desired = str(args.desired or "").strip()
    if desired and not _day(desired):
        return _refuse(args, out, "sp-request-bad-date", f"`{desired}` is no day (YYYY-MM-DD)")
    require_store_writes()
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    cfg = load_config(root)
    subject = (args.subject or "").strip()
    if subject:
        _, refusal = resolve_subject(cfg, subject)
        if refusal:
            return out.emit_err(args.json, refusal)
    kind, refusal = resolve_type_key(cfg, args.type)
    if refusal:
        return out.emit_err(args.json, refusal)

    body = re.sub(r"title: <TITLE>|<TITLE>",
                  lambda m: f"title: {yaml_title_scalar(title)}" if m.group(0) != "<TITLE>"
                  else title,
                  capture_form(schema=load_schema()).replace("<DATE>", today())
                  .replace("<VERIFICATION>", DEFAULT_VERIFICATION))
    for key, value in (("subject", subject), ("workItemType", kind)):
        if value:
            body = set_frontmatter_key(body, key, value)
    record = {"by": _who(backend), "date": today(), **({"desired": desired} if desired else {})}
    body = set_frontmatter_record(body, model.KEY, record)
    problem = (f"## Problem\n\n### {model.TODAY}\n\n{_quote(asked_today)}\n\n"
               f"### {model.NEED}\n\n{_quote(need)}\n")
    body, _ = upsert_section(derive_info({"phase": "plans"}, body), "Problem", problem)
    if code := refuse_omitted(args, out, body):
        return code
    path = backend.create_spec("plans", body, **({"push": "alone"} if backend.name == "git"
                                                 else {}))
    found = re.search(r"(\d+)(?:\.md)?/?(?:[?#].*)?$", path or "")
    spec_id = int(found.group(1)) if found else None
    out.emit(args.json,
             {"ok": True, "id": spec_id, "title": title, "stage": "requested",
              "situation": "requested", "path": display_locator(path, root)},
             f"requested '{title}'  id: {spec_id} — it waits for a triage")
    return 0


def _log(text: str, info: dict, action: str, note: str | None, who: str) -> str:
    """`text` with one more line of `requestLog`."""
    held = info["frontmatter"].get(model.LOG)
    lines = [*(held if isinstance(held, list) else []),
             model.log_line(today(), action, note, who)]
    block = "".join(f"\n  - {line}" for line in lines)
    close = text.index("\n---", 3)
    head = re.sub(rf"\n{model.LOG}:[^\n]*(?:\n[ \t]*-[^\n]*)*", "", text[:close])
    return f"{head}\n{model.LOG}:{block}{text[close:]}"


def _accept(args, backend, cfg: dict, root: str, info: dict, text: str) -> tuple[str, dict | None]:
    """The accepted document, or the refusal of what the accept was asked to set."""
    fm = info["frontmatter"]
    kind = (args.type or "").strip() or str(fm.get("workItemType") or "")
    if not kind:
        return text, {"code": "sp-request-missing-field",
                      "message": "an accept sets the type: give `--type <key>`"}
    if args.type:
        _, refusal = resolve_type_key(cfg, kind)
        if refusal:
            return text, refusal
    team = (args.team or "").strip()
    if not team and cfg.get("teams"):
        return text, {"code": "sp-request-missing-field",
                      "message": "an accept sets the team: give `--team <id>`"}
    text = set_frontmatter_key(text, "workItemType", kind)
    for field, value in (("team", team), ("owner", (args.owner or "").strip())):
        if value:
            stored, refusal = check_value(field, value, cfg, root)
            if refusal:
                return text, refusal
            text = set_frontmatter_key(text, field, str(stored))
    milestone = (args.milestone or "").strip()
    if milestone:
        if milestone not in {m["id"] for m in cfg.get("milestones") or []}:
            return text, unknown("milestone", milestone, cfg)
        text = set_frontmatter_key(text, "milestones", f"[{milestone}]")
    return text, None


def cmd_triage(args, root: str, out: Emitter) -> int:
    require_store_writes()
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    cfg = load_config(root)
    ident, fm = info["id"], info["frontmatter"]
    if not model.is_request(fm):
        return _refuse(args, out, "sp-request-not-requested",
                       f"spec {ident} is no request; nothing was written", id=ident)
    state = model.situation(fm)
    if state in ("accepted", "abandoned"):
        return _refuse(args, out, "sp-request-decided",
                       f"the request {ident} was already {state}; nothing was written", id=ident,
                       situation=state)
    who, text, note = _who(backend), info["text"], None
    if args.decision == "accept":
        text, refusal = _accept(args, backend, cfg, root, info, text)
        if refusal:
            return out.emit_err(args.json, {"exit": 2, **refusal})
        action = "accepted"
    elif args.decision == "ask":
        question = " ".join(str(args.question or "").split())
        if not question or len(question) > notes_model.MAX_TEXT \
                or notes_model.only_placeholder(question):
            return _refuse(args, out, "sp-request-missing-field",
                           f"`ask` takes `--question`, 1 to {notes_model.MAX_TEXT} characters")
        if has_email(question):
            return _refuse(args, out, "sp-request-email", "a question carries no e-mail address")
        if code := refuse_omitted(args, out, question):
            return code
        note = append_note(root, cfg, backend, {"kind": "spec", "id": ident}, "question",
                           question)["id"]
        action = "asked"
    else:
        why = " ".join(str(args.why or "").split())
        if not why or len(why) > MAX_WHY or scalar_break(why) or has_email(why):
            return _refuse(args, out, "sp-request-reason",
                           f"`abandon` takes `--why`: the reason, 1 to {MAX_WHY} characters with "
                           "no e-mail; nothing was written")
        held = fm[model.KEY] if isinstance(fm[model.KEY], dict) else {}
        text = set_frontmatter_record(text, model.KEY, {**held, "reason": why})
        action = "abandoned"
    text = _log(text, info, action, note, who)
    info[model.TRIAGE] = True
    try:
        backend.write_spec(info, text)
    except BackendRefusal as refused:
        return out.emit_err(args.json, refused.err)
    done = derive_info({"phase": "plans"}, text)
    out.emit(args.json,
             {"ok": True, "id": ident, "action": action, "stage": done["stage"],
              "situation": model.situation(done["frontmatter"], {note} if note else frozenset()),
              **({"note": note} if note else {})},
             f"request {ident}: {action}")
    return 0


def open_questions(backend) -> tuple[set[str], dict[str, str]]:
    """`(open note ids, {id: text})` of the store's notes; empty where it keeps none."""
    try:
        notes = notes_model.parse_notes(backend.read_log("notes"))
    except BackendRefusal:
        return set(), {}
    return notes_model.open_ids(notes), {n["id"]: n["text"] for n in notes}


def request_of(backend, info: dict) -> dict | None:
    """`requests.view` of one spec, with the question it waits on."""
    if not model.is_request(info.get("frontmatter") or {}):
        return None
    return model.view(info, *open_questions(backend))


def pending_rows(backend, cfg: dict, root: str) -> list[dict]:
    """One row per pending request, oldest first: what `list` answers under `requests`."""
    open_specs = backend.list_specs("plans", lean=True, requests=True)
    infos = backend.read_specs([s["id"] for s in open_specs if s.get("pendingRequest", True)])
    held = {i: info for i, info in infos.items()
            if info and model.pending(info["frontmatter"])}
    if not held:
        return []
    ids, texts = open_questions(backend)
    rows = []
    for s in open_specs:
        info = held.get(str(s["id"]))
        if info is None:
            continue
        fm, scope = info["frontmatter"], spec_scope(info, cfg)
        rows.append({"id": s["id"], "title": fm.get("title", ""),
                     "type": fm.get("workItemType"), "subject": fm.get("subject"),
                     "team": scope["team"], "owner": scope["owner"],
                     "path": display_locator(s["path"], root),
                     "need": model.asked_text(
                         info["sections"].get("Problem", {}).get("body", ""), model.NEED),
                     **model.view(info, ids, texts)})
    return rows
