"""The frontmatter writers — `verification`, the four state fields, and the records.

Three verbs that write ONE declared key each, through the backend and never by editing a path:
the verification policy (a declared scalar with a closed value set), `tags`/`assignee`/`start`/
`target` (state a backend reassembles on read), and the schema's records (judgments with their
own `writtenBy`/`writeOnce` rules)."""
from __future__ import annotations

import datetime
import json
import re

from quenching.common.output import flag_value, say as print, shell_line
from quenching.common.config import GitFlowRefusal, declared_promotion
from quenching.common.config import load_config as load_repo_config
from quenching.common.git import _git_run
from quenching.common.workspace import CQ
from quenching.specs import claims
from quenching.specs.backends import open_backend
from quenching.specs.backends.base import ApprovalRead, BackendRefusal
from quenching.specs.commands.output import Emitter, read_one, stderr
from quenching.specs.config import load_config, resolve_type_key
from quenching.specs.parse import derive_info, execution
from quenching.specs.parse.epics import (DECLARED_LEVELS, declared_level, is_declared_epic,
                                         presentation_level)
from quenching.specs.parse.fields import (drop_frontmatter_record, has_email, scalar_break,
                                          set_frontmatter_key,
                                          set_frontmatter_record, set_frontmatter_title,
                                          set_heading_title, strip_frontmatter_keys)
from quenching.specs.parse.records import is_revoked, record_keys, unreadable_reason
from quenching.specs.parse.sections import (approval_changes, approval_version, filled_bodies,
                                            is_approval_version, ready_report, approval_not_ready,
                                             untasked_note)
from quenching.specs.schema import (DEFAULT_VERIFICATION, MERGE_NO_PR_STRATEGIES,
                                    VERIFICATION_POLICIES, load_schema)

RUN_VERDICTS = ("pass", "fail")
# Whose word takes an approval back, and whose approves again after that: a person's alone.
PERSON_BY = ("human", "human-in-context")


def cmd_verification(args, root: str, out: Emitter) -> int:
    """Read ONE spec's verification policy, or set it — through the backend, after capture.

    THE ONLY WRITER USED TO BE `new --verification`, and that is the one moment nobody has an
    opinion: the policy answers how long THIS repo's suite takes and whether a section is the
    smallest safe unit, which is what `/quenching-specs develop`'s gate bank exists to ask.
    With no writer after capture that bank could only land its answer by editing the
    frontmatter by hand — which needs a file, and an external backend has none. So under
    `github` the policy was decidable exactly once, before anyone knew the answer, and
    unchangeable afterwards.

    It is NOT a `record`: the seven records are `{field: value}` judgments with their own
    write-once rules, and this is a declared scalar with a closed value set. Folding it into
    `record` would have meant inventing a one-field record and a `value=` field name for it."""
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    declared = str(info["frontmatter"].get("verification", "")).strip().lower()

    if not args.policy:
        out.emit(args.json,
                 {"ok": True, "id": info["id"], "verification": info["verification"],
                  "declared": declared or None, "default": DEFAULT_VERIFICATION},
                 f"{info['id']} — verification: {info['verification']}"
                 + ("" if declared else "  (the default — nothing declared)"))
        return 0

    policy = args.policy.strip().lower()
    if policy not in VERIFICATION_POLICIES:
        out.emit(args.json,
                 {"ok": False, "code": "sp-bad-verification", "id": info["id"],
                  "given": args.policy, "policies": list(VERIFICATION_POLICIES),
                  "message": f"'{args.policy}' is not one of "
                         f"{', '.join(VERIFICATION_POLICIES)}"},
                 f"error: '{args.policy}' is not one of {', '.join(VERIFICATION_POLICIES)}")
        return 2
    backend.write_spec(info, set_frontmatter_key(info["text"], "verification", policy))
    out.emit(args.json,
             {"ok": True, "id": info["id"], "verification": policy,
              "previous": declared or None},
             f"{info['id']} — verification: {policy}"
             + (f"  (was {declared})" if declared and declared != policy else ""))
    return 0


def cmd_level(args, root: str, out: Emitter) -> int:
    """Read ONE spec's level, declare it (`level <id> epic`) or withdraw it (`--clear`).

    Only `epic` is declarable: a feature and a story are read off the composition."""
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    current = declared_level(info) or None
    clear = getattr(args, "clear", False)
    if args.value is not None and clear:
        message = "give a value or --clear — one of them"
        out.emit(args.json, {"ok": False, "code": "sp-scope-conflict", "id": info["id"],
                             "message": message}, f"refused: {message}")
        return 2
    if args.value is not None and args.value not in DECLARED_LEVELS:
        message = (f"'{args.value}' is not a declarable level — only `epic` is; a feature and a "
                   "story are read off the composition")
        out.emit(args.json, {"ok": False, "code": "sp-bad-level", "id": info["id"],
                             "given": args.value, "levels": list(DECLARED_LEVELS),
                             "message": message}, f"refused: {message}")
        return 2
    if clear and current is not None:
        text = strip_frontmatter_keys(info["text"], ("level",))
    elif args.value is not None and args.value != current:
        text = set_frontmatter_key(info["text"], "level", args.value)
    else:
        text = None
    if text is not None:
        backend.write_spec(info, text)
        info = derive_info(info, text)
    declared = declared_level(info) or None
    level = presentation_level(info)
    out.emit(args.json, {"ok": True, "id": info["id"], "declared": declared, "level": level,
                         "previous": current},
             f"{info['id']} — level: {level}" + ("  (declared)" if declared else ""))
    return 0


def cmd_title(args, root: str, out: Emitter) -> int:
    """Read ONE spec's `title`, or set it — quoted when the text needs it, through the backend.

    The repair path for a `title` an older `new` stamped unquoted: a ` #` read as a comment
    erased it, and nothing else writes the key. The write keeps the first `title:` line's place
    and drops later ones, which is what a corrupted file carries."""
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    current = str(info["frontmatter"].get("title") or "")
    if args.title is None:
        out.emit(args.json, {"ok": True, "id": info["id"], "title": current or None},
                 f"{info['id']} — title: {current or '(none)'}")
        return 0
    title = args.title.strip()
    bad = scalar_break(title)
    if not title or bad:
        message = ("a title is one non-empty line with no control character"
                   + (f" — got {bad}" if bad else ""))
        out.emit(args.json,
                 {"ok": False, "code": "sp-bad-title", "id": info["id"], "char": bad,
                  "message": message},
                 f"error: {message}")
        return 2
    backend.write_spec(info, set_heading_title(set_frontmatter_title(info["text"], title),
                                               current, title))
    out.emit(args.json,
             {"ok": True, "id": info["id"], "title": title, "previous": current or None},
             f"{info['id']} — title: {title}")
    return 0


def cmd_type(args, root: str, out: Emitter) -> int:
    """Read ONE spec's `workItemType`, set it to a key of `workItemTypes`, or `--clear` it —
    through the backend. The value passes the same check as `new --type`; the item's type in a
    tracker is left as it is."""
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    current = str(info["frontmatter"].get("workItemType") or "") or None
    clear = getattr(args, "clear", False)
    if args.value is not None and clear:
        message = "give a value or --clear — one of them"
        out.emit(args.json, {"ok": False, "code": "sp-scope-conflict", "id": info["id"],
                             "message": message}, f"error: {message}")
        return 2
    if args.value is None and not clear:
        out.emit(args.json, {"ok": True, "id": info["id"], "workItemType": current},
                 f"{info['id']} — type: {current or '(none)'}")
        return 0
    value = None
    if not clear:
        value, refusal = resolve_type_key(load_config(root), args.value.strip())
        if refusal:
            return out.emit_err(args.json, refusal)
    if value != current:
        text = strip_frontmatter_keys(info["text"], ("workItemType",)) if value is None \
            else set_frontmatter_key(info["text"], "workItemType", value)
        backend.write_spec(info, text)
    obj = {"ok": True, "id": info["id"], "workItemType": value, "previous": current}
    out.emit(args.json, obj, f"{info['id']} — type: {value or 'cleared'}"
             + (f"  (was {current})" if current and current != value else ""))
    return 0


def _release_work_refusal(root: str, work: str) -> dict | None:
    """Why `branch.work` may not be `work`, or `None` when it may.

    Under the integration flow the primary only receives the promote, so a checkout standing on it
    is not isolated: adopting it would build the spec straight onto the release branch."""
    from quenching.git.base import branch_flow   # deferred: `quenching.git` imports `cmd_record`

    try:
        flow = branch_flow(root)
    except GitFlowRefusal as exc:
        return {**exc.err, "work": work}   # unreadable is never "not the release branch"
    primary = flow["releaseBranch"]
    if flow["flow"] != "integration" or work != primary:
        return None
    return {"code": "sp-record-branch-release", "work": work, "base": flow["base"],
            "releaseBranch": primary,
            "message": f"`{primary}` is the release branch and never a spec's work ref — cut a "
                       f"worktree from `origin/{flow['base']}` (`/quenching-git branch <id>`)"}


def _released_refusal(root: str, spec: str, current, merged: dict,
                      remote: str = "origin") -> dict | None:
    """Why a new or changed `released.date` is not written, or `None` when it may be.

    Under `shared.git.promotion: selective` the date says the spec is in production, so the
    inventory is asked first, on the two branches just fetched: a spec it still lists as missing
    from the primary, or in doubt, is not (spec 3304). What cannot be read refuses too.
    `remote` is the one the promotion used."""
    day = merged.get("date")
    if not day or day == (current.get("date") if isinstance(current, dict) else current):
        return None
    # deferred: `quenching.git` imports `cmd_record`
    from quenching.git.base import branch_flow
    from quenching.git.inventory import InventoryRefusal, build_inventory, named_in, waits_for

    def unread(why: str, **extra) -> dict:
        return {**extra, "code": "sp-released-unread",
                "message": f"`released` is not stamped on spec {spec}: what the primary lacks "
                           f"could not be read — {why}"}

    try:
        cfg = load_repo_config(root, detect_provider_info=False)
        if declared_promotion(cfg) != "selective":
            return None
        flow = branch_flow(root, cfg, remote)
        if flow["flow"] == "integration":
            refs = [f"+refs/heads/{b}:refs/remotes/{remote}/{b}"
                    for b in (flow["releaseBranch"], flow["base"])]
            code, _out, err = _git_run(root, "fetch", "--quiet", "--no-tags", "--", remote, *refs)
            if code != 0:
                return unread(f"git fetch {remote} failed: {err.strip() or f'exit {code}'}")
        inventory = build_inventory(root, cfg, flow, remote)
    except (GitFlowRefusal, InventoryRefusal) as exc:
        return unread(exc.err["message"], cause=exc.err["code"], remedy=exc.err.get("remedy"))
    rows = [row for key in ("specs", "doubtful", "reverted")
            for row in inventory[key] if row["spec"] == spec]
    rows += [row for row in inventory["undone"] if spec in named_in(row)]
    rows += [row for row in inventory["undoneDoubtful"] if spec in row["specs"]]
    parts = waits_for(inventory, spec)
    if not rows and not parts:
        return None
    own = "; ".join(row["remedy"] for row in rows if row.get("remedy")) or (
        "promote it (/quenching-git promote); a copy discarded in a conflict counts only "
        "by a person's answer to `cq git promotion-branch --resume --delivered`")
    listing = shell_line(["cq", "git", "inventory",
                          *([] if remote == "origin" else flag_value("--remote", remote))])
    return {"code": "sp-released-not-on-primary",
            "message": f"`released` is not stamped on spec {spec}: the inventory still lists it, or "
                       f"a merge that names it, as missing from `{flow['releaseBranch']}` or in doubt (`{listing}`)",
            "remedy": "; ".join([*([own] if rows else []), *parts])}


def record_field_value_error(rspec: dict, k: str, v: str) -> str | None:
    """The one per-field value rule: a field declaring `levels:` admits only those.

    `priority.complexity` is the first field to declare one — the scale the orchestrator
    derives the gears plan from — but the rule is generic: a field without a `levels:`
    block stays unrestricted, exactly as every field was before this one. `writtenBy` on
    the block is the schema's declaration of who may write the field, read by the command
    bodies that call `record`; the tool itself cannot know who calls it, so the value rule
    is the only half it enforces."""
    fspec = rspec.get(k)
    if isinstance(fspec, dict) and fspec.get("levels") and v not in fspec["levels"]:
        return (f"`{k}:` must be one of {', '.join(fspec['levels'])} — got '{v}'")
    return None


def parse_field_date(value: str) -> str | None:
    """`value` as an ISO date, or `None` — REAL calendar validation, not a digit-shaped
    regex: `^\\d{4}-\\d{2}-\\d{2}$` accepts `2026-13-99`, which `date.fromisoformat` refuses."""
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def cmd_field(args, root: str, out: Emitter) -> int:
    """Read or set ONE declared scalar — `tags`/`assignee`/`start`/`target`/`end` —
    through the backend. The ONE deterministic verb `## Design` requires for each: an agent
    (or a human) may choose WHAT to write, a tag from `tagCatalog`, an assignee or a date,
    but never HOW. `args.field` is set by the subparser that dispatched here.

    **Not all of them are `FIELD_KEYS`.** That tuple is the four with a faithful native
    counterpart in a tracker, read back by the migration of an old store.
    None of them is a `record`: these are state, not a judgment with a `writtenBy`/`writeOnce`
    rule of its own — `cmd_verification` argues the same distinction for the one scalar that
    came before them."""
    key = args.field
    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    current = info["frontmatter"].get(key)

    if args.value is None:
        out.emit(args.json, {"ok": True, "id": info["id"], key: current},
                 f"{info['id']} — {key}: {current if current else '(none)'}")
        return 0

    bad = scalar_break(args.value)
    if bad:
        message = f"`{key}:` carries no line break or control character — got {bad}"
        out.emit(args.json, {"ok": False, "code": "sp-bad-scalar", "field": key, "char": bad,
                             "message": message},
                 f"error: {message}")
        return 2
    if key == "tags":
        items = [t.strip() for t in args.value.split(",") if t.strip()]
        rendered = "[" + ", ".join(json.dumps(t, ensure_ascii=False) for t in items) + "]"
        stored: object = items
    elif key in ("start", "target", "end"):
        value = parse_field_date(args.value.strip())
        if value is None:
            out.emit(args.json, {"ok": False, "code": f"sp-bad-{key}", "given": args.value,
                                 "message": f"'{args.value}' is not a real YYYY-MM-DD date"},
                     f"error: '{args.value}' is not a real YYYY-MM-DD date")
            return 2
        rendered = stored = value
    else:   # assignee
        rendered = stored = args.value.strip()

    backend.write_spec(info, set_frontmatter_key(info["text"], key, rendered))
    out.emit(args.json, {"ok": True, "id": info["id"], key: stored, "previous": current},
             f"{info['id']} — {key}: {stored}"
             + (f"  (was {current})" if current and current != stored else ""))
    return 0


def _supersede_refusal(args, current, reason: str) -> dict | None:
    """Why `record branch --supersede <reason>` may not move `work`, or `None` when it may.

    The one audited exception to `branch:`'s write-once: a rebuilt branch (the human's decision,
    or an epic's policy) records its new head with the previous one and the why beside it. Every
    other record, and a plain `--set` over a present `branch`, keep refusing."""
    if args.name != "branch":
        return {"code": "sp-record-supersede-not-branch",
                "message": f"--supersede moves only `branch.work`; `{args.name}:` has no "
                           f"supersede route"}
    if not reason.strip():
        return {"code": "sp-record-supersede-reason",
                "message": "--supersede needs the reason the branch was rebuilt"}
    bad = scalar_break(reason)
    if bad:
        return {"code": "sp-bad-scalar", "field": "reason",
                "message": f"`branch.reason` carries no line break or control character — "
                           f"got {bad}"}
    if not isinstance(current, dict) or not str(current.get("work") or "").strip():
        return {"code": "sp-record-supersede-nothing",
                "message": "`branch:` is not recorded yet — stamp it with a plain --set; "
                           "there is nothing to supersede"}
    new = [p.partition("=")[2].strip() for p in (args.set or [])
           if p.partition("=")[0].strip() == "work"]
    old = str(current["work"]).strip()
    if not new or not new[-1] or new[-1] == old:
        return {"code": "sp-record-supersede-same", "current": old,
                "message": f"--supersede needs --set work=<the rebuilt branch>, different from "
                           f"{old}"}
    return None


def _restates(current, pairs: list[str]) -> bool:
    """Whether every `field=value` pair is what the record already holds: a resumed run stamping
    the same fact again, which is done already, not a disagreement."""
    return isinstance(current, dict) and all(
        sep and str(current.get(k.strip())) == v.strip()
        for k, sep, v in (pair.partition("=") for pair in pairs))


def _unapprovable(args, info: dict, expect: str, root: str) -> dict | None:
    """Why `approved` cannot be stamped by who read `expect` (an `approval_version`, as JSON): the
    title or a section says something else now, or the ready gate is not met."""
    try:
        read = json.loads(expect)
    except ValueError:
        read = None
    if args.name != "approved" or not args.set or not is_approval_version(read):
        return {"code": "sp-bad-expect", "record": args.name,
                "message": "--expect goes with `approved --set` and is the version a read answered"}
    now = approval_version(info["id"], info["frontmatter"].get("title"), filled_bodies(info["sections"]), root)
    if changed := approval_changes(read, now):
        return {"code": "sp-approve-changed", "changed": changed,
                "message": f"changed after it was read ({', '.join(changed)}); nothing was approved"}
    ready = ready_report(info)
    if info["phase"] == "plans" and not ready["ok"]:
        return {"code": "sp-approve-not-ready", "missing": ready["missing"],
                "untasked": ready.get("untasked", []),
                "message": "the ready gate is not met; fill the missing sections first"
                           + untasked_note(ready)}
    return None


def _reviewed_refusal(given: dict, fields: list[str]) -> dict | None:
    """Why a `reviewed` stamp is refused: the date alone, or every field with its own shape."""
    if set(given) == {"date"}:
        return None
    missing = [f for f in fields if not given.get(f)]
    if missing:
        return {"code": "sp-reviewed-partial", "missing": missing,
                "message": "`reviewed` takes `date` alone or every field, since each stamp "
                           f"replaces the last — missing: {', '.join(missing)}"}
    for name in fields[2:]:
        shape, what = (r"[0-9a-fA-F]{7,40}", "7 to 40 hex digits") if name == "commit" \
            else (r"[0-9]{1,6}", "a whole number")
        if not re.fullmatch(shape, given[name]):
            return {"code": "sp-invalid-record-value", "field": name, "given": given[name],
                    "message": f"`reviewed.{name}` is {what} — got '{given[name]}'"}
    return None


def _agent_says_human(by: str) -> bool:
    """`by=human` from an agent's shell, which has nothing that asks the person."""
    from quenching.mcp.server import in_tool_call
    from quenching.specs.roles import env_agent
    return by == "human" and env_agent() and not in_tool_call()


def _revoke_refusal(args, info: dict, reason: str, by: str) -> dict | None:
    """Why the approval of `info` cannot be revoked as asked, judged on the document alone."""
    def no(code: str, message: str) -> dict:
        return {"code": code, "message": message}

    if args.name != "approved":
        return no("sp-revoke-not-approval", f"--revoke takes back only `approved:`, not `{args.name}:`")
    if args.supersede is not None or args.expect is not None:
        return no("sp-revoke-flags", "--revoke goes with no --supersede and no --expect")
    if any(pair.partition("=")[0].strip() != "by" for pair in args.set or []) or by not in PERSON_BY:
        return no("sp-revoke-by", f"a revocation is a person's: --set takes only `by`, one of "
                                  f"{', '.join(PERSON_BY)}")
    from quenching.specs.roles import MAX_REASON
    if not reason or scalar_break(reason) or len(reason) > MAX_REASON or has_email(reason):
        return no("sp-revoke-reason", f"a revocation needs its reason: one line of at most "
                                      f"{MAX_REASON} characters, with no e-mail")
    if _agent_says_human(by):
        return no("sp-approved-agent-human",
                  f"an agent does not revoke as a person: they run `{CQ} specs record {info['id']} "
                  "approved --revoke \"<reason>\"` in their own terminal; use "
                  "`--set by=human-in-context` only if they already said so in this conversation")
    if not info["frontmatter"].get("approved"):
        return no("sp-revoke-not-approved", f"spec {info['id']} has no approval to revoke")
    return None


def _actor_id(root: str) -> str:
    """The directory id of who runs this, or `""`."""
    cfg = load_config(root)
    if not cfg.get("people"):
        return ""
    from quenching.specs.directory import resolve_actor
    return str((resolve_actor(root, cfg).get("actor") or {}).get("id") or "")


def revoked_document(info: dict, reason: str, by: str, person: str, day: str) -> tuple[str, dict]:
    """`(text, record)` of `info` with its approval revoked: `approved:` gone, `revoked:` holding
    this revocation and one more line in `## Execution`."""
    held = info["frontmatter"]["approved"]
    held = held if isinstance(held, dict) else {"date": held}
    record = {"date": day, "by": by, **({"person": person} if person else {}), "reason": reason,
              "approvedDate": str(held.get("date") or ""), "approvedBy": str(held.get("by") or "human")}
    text = set_frontmatter_record(info["text"], "revoked", record)
    text = strip_frontmatter_keys(text, ("approved",))
    line = (f"approval revoked: {day} by {person or by} — {reason} (the approval of "
            f"{record['approvedDate'] or 'no date'} by {record['approvedBy']})")
    return execution.append(derive_info(info, text), "Execution", line), record


def _started_refusal(info: dict) -> dict | None:
    """Why the document of `info` says its build started, or cannot say it did not."""
    unreadable = unreadable_reason(info, "approved", "branch", "pr", "merge")
    if unreadable:
        return {"code": "sp-record-unreadable", "message": unreadable}
    if info["phase"] == "archive":
        sign = "the spec is archived"
    elif held := [n for n in ("branch", "pr", "merge") if info["frontmatter"].get(n)]:
        sign = f"it carries a `{held[0]}:` record"
    elif any(t["checked"] or t["blocked"] for t in info["tasks"]):
        sign = "a task is ticked or blocked"
    else:
        return None
    return _started(sign)


def _started(sign: str) -> dict:
    return {"code": "sp-revoke-started", "sign": sign,
            "message": f"the build started ({sign}), so the approval stays: stop the build, then "
                       "abandon the spec or replan it"}


def _unreachable(why: str) -> dict:
    return {"code": "sp-revoke-remote",
            "message": "the remote could not be reached, and without it no lease keeps a build "
                       f"from starting meanwhile, so nothing was revoked: {why}"}


def _revoke_under_lease(args, root: str, backend, info: dict, reason: str, by: str) -> dict:
    """The record written, with the spec's lease held from before the read to after the push;
    raises `BackendRefusal`."""
    try:
        store = claims.open_store(root)
        if store.scope not in ("remote", "store"):
            raise BackendRefusal(_unreachable("there is no `origin`"))
        me = claims.holder_of(claims.machine_id(root), claims.session_id())
        sha, lease = store.read(info["id"])
        at = store.now()
        current = claims.view(lease, me, at) if sha else None
        if current and current["live"]:
            raise BackendRefusal(_started(f"{current['holder']} holds a live lease until "
                                          f"{current['expires']}"))
        mine = claims.new_lease(info["id"], me, None, claims.REVOKE_MINUTES, at,
                                stage=claims.REVOKE_STAGE)
        if not store.swap(info["id"], mine, sha):
            raise BackendRefusal(_started("another writer just took the lease"))
    except claims.ClaimError as refused:
        raise BackendRefusal(_unreachable(str(refused))) from None
    person, day, seen = _actor_id(root), datetime.date.today().isoformat(), {}

    def judge(fresh: dict) -> str:
        # A second attempt follows a push refused as stale: the spec itself must not have moved.
        if seen.setdefault("text", fresh["text"]) != fresh["text"]:
            raise BackendRefusal({"code": "sp-revoke-changed",
                                  "message": "the spec changed while the revocation was being "
                                             "sent, so nothing was revoked; read it again"})
        refusal = _revoke_refusal(args, fresh, reason, by) or _started_refusal(fresh)
        if refusal:
            raise BackendRefusal(refusal)
        text, seen["record"] = revoked_document(fresh, reason, by, person, day)
        return text

    try:
        backend.write_spec_now(int(info["id"]), judge)
    finally:
        try:
            store.swap(info["id"], None, mine.held)
        except claims.ClaimError as refused:
            print(f"warning: the revocation's lease stays until it expires: {refused}",
                  file=stderr())
    return seen["record"]


def _cmd_revoke(args, root: str, out: Emitter, backend, info: dict) -> int:
    reason = args.revoke.strip()
    given = [pair.partition("=")[2].strip() for pair in args.set or []]
    by = given[-1] if given else "human"
    try:
        # Judged on what the remote holds: an approval or a build of another machine counts.
        try:
            info = backend.read_spec_fetched(int(info["id"])) or info
        except BackendRefusal as refused:
            raise BackendRefusal(_unreachable(str(refused.err.get("message")))) from None
        refusal = _revoke_refusal(args, info, reason, by) or _started_refusal(info)
        if refusal:
            raise BackendRefusal(refusal)
        record = _revoke_under_lease(args, root, backend, info, reason, by)
    except BackendRefusal as refused:
        out.emit(args.json, {"ok": False, "id": info["id"], "record": args.name, **refused.err},
                 f"refused: {refused.err.get('message')}")
        return 2
    out.emit(args.json, {"ok": True, "id": info["id"], "record": "revoked", "value": record},
             f"{info['id']} — approval revoked: {reason}")
    return 0


def read_before_approval(args, root: str) -> None:
    """Make the one read of the remote of `record <id> approved` and leave it in `args`, before the
    command reads anything of the store. A plain read makes it only in a clone that was told a
    revocation is under way."""
    spec = str(args.spec).lstrip("#")
    backend, err = open_backend(root)
    if err or not spec.isdigit():
        return
    told = getattr(backend, "told_of_revocation", None)
    if args.set or (told and told(int(spec))):
        args.approval_read = _approval_read(root, backend, spec)


def _approval_read(root: str, backend, spec: str) -> ApprovalRead:
    """A store with no copy in this clone answers its lease alone: the document is read after it, so
    a revocation that ends between the two shows there."""
    if own := getattr(backend, "read_for_approval", None):
        read = own(int(spec))
    else:
        try:
            store = claims.open_store(root)
            sha, lease = store.read(spec)
            read = ApprovalRead(revoking=bool(sha) and claims.revoking(claims.view(lease, "", store.now())),
                                lease_unread=bool(sha) and not lease)
        except claims.ClaimError as refused:
            read = ApprovalRead(unread=str(refused))
    if read.unread:
        print(f"warning: whether the approval of spec {spec} was taken back, or is being, was not "
              f"checked, and the answer is from what this machine holds: {read.unread}", file=stderr())
    return read


def _approval_refusal(read: ApprovalRead, info: dict, expect: str | None) -> dict | None:
    """Why `approved` is not stamped on what the one read of the remote found."""
    if read.revoking:
        return REVOKING
    if read.lease_unread:
        return {"code": "sp-record-lease-unread",
                "message": f"spec {info['id']} has a lease that could not be read, so nobody can say "
                           "whether its approval is being revoked, and nothing was approved; run it again, "
                           f"and if it stays so, replace the lease with `{CQ} specs claim acquire "
                           f"{info['id']}` and free it with `{CQ} specs claim release {info['id']}`"}
    told, held = read.told, info["frontmatter"].get("revoked")
    # Who answers with `--expect` already said what they read, this revocation included.
    if not told or (expect is not None and held == told):
        return None
    told = told if isinstance(told, dict) else {}
    again = "a person who still wants the build approves it again" if held == read.told else \
        f"this clone holds unsent writes on the spec that conflict with it: `{CQ} specs push` names them"
    return {"code": "sp-record-revoked", "revoked": read.told,
            "message": f"the approval of spec {info['id']} was revoked on {told.get('date') or 'no date'} by "
                       f"{told.get('person') or told.get('by') or 'nobody recorded'}: "
                       f"{told.get('reason') or 'no reason recorded'}. This clone did not hold that until "
                       f"now, so nothing was written; {again}"}


def _reapproval_refusal(shared: dict | None, info: dict, by: str) -> dict | None:
    """After a revocation only a person approves, so no autonomous run undoes it. A stamp that
    claims none is judged on everybody's document too: this clone's may conflict with it."""
    if by in PERSON_BY:
        return None
    if not info["frontmatter"].get("revoked"):
        info = shared or info
    if not info["frontmatter"].get("revoked"):
        return None
    return {"code": "sp-approved-revoked",
            "message": f"the approval of spec {info['id']} was revoked once, so only a person "
                       f"approves it: by={' or by='.join(PERSON_BY)}, not by={by}"}


REVOKING = {"code": "sp-record-revoking",
            "message": "the approval is being revoked now; read the spec again"}


def _revoking_refusal(root: str, info: dict) -> dict | None:
    """Why `branch:` is not stamped while a revocation is under way. A remote
    that does not answer refuses nothing, as an unreserved build goes on."""
    if str(info["id"]).isdigit():
        try:
            store = claims.open_store(root)
            sha, lease = store.read(info["id"])
            at = store.now()
        except claims.ClaimError:
            return None
        if sha and claims.revoking(claims.view(lease, "", at)):
            return REVOKING
    return None


def _branch_after_revocation(root: str, backend, info: dict) -> dict | None:
    """Why `branch:` is not stamped: a revocation under way, or one that stands."""
    if refusal := _revoking_refusal(root, info):
        return refusal
    if str(info["id"]).isdigit():
        try:
            info = backend.read_spec_fetched(int(info["id"])) or info
        except (AttributeError, BackendRefusal):
            pass
    return revoked_refusal(info)


def revoked_refusal(info: dict) -> dict | None:
    """Why nothing of a build is written on `info`: its approval stands taken back."""
    if not is_revoked(info["frontmatter"]):
        return None
    return {"code": "sp-record-revoked",
            "message": f"the approval of spec {info['id']} was revoked, so no build starts on "
                       "it: a person approves it again first"}


def _outside_error(value: str) -> str | None:
    """What `effort --outside` takes, asked of `record` too."""
    from quenching.specs.effort import AGENT_MAX, minutes_of
    minutes = minutes_of(value)
    if minutes is None or minutes > AGENT_MAX:
        return f"`humanTime.outside` takes whole minutes, at most {AGENT_MAX} — got '{value}'"
    return None


def cmd_record(args, root: str, out: Emitter) -> int:
    """Read or merge ONE frontmatter record, through the backend.

    The seven records were the last thing the command surface wrote by editing the file at
    its path — the autopilot stamping `priority`, `isolate` stamping `branch`, `conclude`
    stamping `merge`. That is a path write, so it worked only while the backend happened to
    be `files`; against GitHub there is no file to edit.

    Which records exist, which fields each declares and which are write-once all come from
    the schema, so adding a record stays a schema edit. A record declaring no `fields:` is
    not writable here at all — that is `outcome`, whose one writer is `promote --outcome`,
    and it falls out of the declaration rather than being named in the code."""
    schema = load_schema()
    declared = schema.get("frontmatter", {}).get("records", {})
    if args.name not in record_keys(schema):
        out.emit(args.json,
                 {"ok": False, "code": "sp-unknown-record", "record": args.name,
                  "declared": record_keys(schema),
                  "message": f"'{args.name}' is not a declared record — the declared ones are "
                         f"{', '.join(record_keys(schema))}"},
                 f"error: '{args.name}' is not a declared record")
        return 2
    rspec = declared.get(args.name, {})
    fields = list(rspec.get("fields", []))

    verb = rspec.get("verb")
    revoke = getattr(args, "revoke", None)
    if verb and (args.set or getattr(args, "supersede", None) is not None or revoke is not None):
        message = f"`{args.name}:` is written only by `cq specs {verb}`"
        out.emit(args.json, {"ok": False, "code": "sp-record-not-writable", "record": args.name,
                             "writtenBy": verb, "message": message}, f"refused: {message}")
        return 2

    remote = getattr(args, "remote", None)
    if remote is not None and args.name != "released":
        message = f"`--remote` is read only by `released`, never by `{args.name}:`"
        out.emit(args.json, {"ok": False, "code": "sp-record-remote-not-released",
                             "record": args.name, "message": message}, f"refused: {message}")
        return 2

    backend, err = open_backend(root)
    if err:
        return out.emit_err(args.json, err)
    info, err = read_one(backend, args.spec, out)
    if err:
        return out.emit_err(args.json, err)
    # Judged on the `info` written below, so the store's compare-and-swap covers whatever
    # changes after it.
    expect = None if revoke is not None else getattr(args, "expect", None)
    if expect is not None and (refusal := _unapprovable(args, info, expect, root)):
        out.emit(args.json, {"ok": False, **refusal}, f"refused: {refusal['message']}")
        return 2
    if args.name == "approved" and fields and is_declared_epic(info):
        message = (f"spec {info['id']} is a declared epic — it has no design approval; approve "
                   "its members")
        out.emit(args.json, {"ok": False, "code": "sp-epic-level-no-approval", "id": info["id"],
                             "record": args.name, "message": message}, f"refused: {message}")
        return 2
    unreadable = unreadable_reason(info, args.name) if fields else None
    if unreadable:
        out.emit(args.json, {"ok": False, "code": "sp-record-unreadable", "id": info["id"],
                             "record": args.name, "message": unreadable},
                 f"refused: {unreadable}")
        return 2
    if revoke is not None:
        return _cmd_revoke(args, root, out, backend, info)
    current = info["frontmatter"].get(args.name) or None

    supersede = getattr(args, "supersede", None)
    if supersede is not None:
        refusal = _supersede_refusal(args, current, supersede)
        if refusal:
            out.emit(args.json, {"ok": False, "record": args.name, **refusal},
                     f"refused: {refusal['message']}")
            return 2

    read = getattr(args, "approval_read", None)
    if not args.set:
        if read and read.unread and read.revoking:
            message = ("the approval was being revoked when the remote last answered, and it does not "
                       "answer now, so this clone's copy does not say whether the approval stands")
            out.emit(args.json, {"ok": False, "record": args.name, **REVOKING, "message": message},
                     f"refused: {message}")
            return 2
        if args.json:
            print(json.dumps({"ok": current is not None, "id": info["id"],
                              "record": args.name, "value": current},
                             indent=2, ensure_ascii=False))
        else:
            print(f"{args.name}: {current}" if current is not None
                  else f"({args.name}: is unset)")
        return 0 if current is not None else 1

    if not fields:
        out.emit(args.json,
                 {"ok": False, "code": "sp-record-not-writable", "record": args.name,
                  "writtenBy": rspec.get("writtenBy", ""),
                  "message": f"`{args.name}:` declares no fields — its one writer is "
                         f"{rspec.get('writtenBy', 'another command')}"},
                 f"refused: `{args.name}:` is not written through this command")
        return 2
    # Before the write-once answer: the approval being taken back still reads as given.
    if args.name == "approved":
        if read is None:
            read = _approval_read(root, backend, str(info["id"])) if str(info["id"]).isdigit() else ApprovalRead()
        if refusal := _approval_refusal(read, info, expect):
            out.emit(args.json, {"ok": False, "record": args.name, **refusal},
                     f"refused: {refusal['message']}")
            return 2
    unchecked = {"notChecked": read.unread} if read and read.unread else {}
    if rspec.get("writeOnce") and current and supersede is None:
        if _restates(current, args.set):
            out.emit(args.json, {"ok": True, "id": info["id"], "record": args.name, "value": current,
                                 **unchecked},
                     f"{info['id']} — {args.name}: {current}  (unchanged)")
            return 0
        out.emit(args.json,
                 {"ok": False, "code": "sp-record-write-once", "record": args.name,
                  "current": current,
                  "message": f"`{args.name}:` is write-once and already reads {current} — a "
                         f"record that disagrees with reality is a finding to report, "
                         f"never a value to overwrite"},
                 f"refused: `{args.name}:` is already set to {current}")
        return 2

    # A review is one event: its stamp replaces the last one whole.
    merged = dict(current) if isinstance(current, dict) and args.name != "reviewed" else {}
    for pair in args.set:
        k, sep, v = pair.partition("=")
        k, v = k.strip(), v.strip()
        if not sep or k not in fields:
            out.emit(args.json,
                     {"ok": False, "code": "sp-unknown-record-field", "record": args.name,
                      "given": pair, "fields": fields,
                      "message": f"expected `field=value` with field one of "
                             f"{', '.join(fields)} — got '{pair}'"},
                     f"error: expected `field=value` for `{args.name}:` — got '{pair}'")
            return 2
        if args.name == "branch" and k in ("supersedes", "reason"):
            message = f"`branch.{k}` is written only by --supersede <reason>"
            out.emit(args.json, {"ok": False, "code": "sp-record-supersede-only",
                                 "record": args.name, "field": k, "message": message},
                     f"refused: {message}")
            return 2
        bad = scalar_break(v)
        if bad:
            message = f"`{args.name}.{k}` carries no line break or control character — got {bad}"
            out.emit(args.json,
                     {"ok": False, "code": "sp-bad-scalar", "record": args.name, "field": k,
                      "char": bad, "message": message},
                     f"refused: {message}")
            return 2
        err = record_field_value_error(rspec, k, v)
        if not err and (args.name, k) == ("humanTime", "outside"):
            err = _outside_error(v)
        if err:
            out.emit(args.json,
                     {"ok": False, "code": "sp-invalid-record-value", "record": args.name,
                      "field": k, "given": v, "levels": rspec.get(k, {}).get("levels", []),
                      "message": err},
                     f"refused: {err}")
            return 2
        merged[k] = v
        if args.name == "branch" and k == "work":
            refusal = _release_work_refusal(root, v)
            if refusal:
                out.emit(args.json, {"ok": False, "record": args.name, **refusal},
                         f"refused: {refusal['message']}")
                return 2
    if args.name == "reviewed" and (refusal := _reviewed_refusal(merged, fields)):
        out.emit(args.json, {"ok": False, "record": args.name, **refusal},
                 f"refused: {refusal['message']}")
        return 2
    if (args.name == "merge" and merged.get("pr")
            and merged.get("strategy") in MERGE_NO_PR_STRATEGIES):
        out.emit(args.json,
                 {"ok": False, "code": "sp-merge-pr-no-route", "record": args.name,
                  "strategy": merged.get("strategy"), "noPr": list(MERGE_NO_PR_STRATEGIES),
                  "message": f"`pr:` has no `gh pr merge` equivalent under "
                         f"`{merged.get('strategy')}` — the PR route is never offered "
                         f"under it, so there is nothing for `pr:` to record"},
                 f"refused: `pr:` is set but `{merged.get('strategy')}` has no PR route")
        return 2
    if args.name == "run":
        verdict = [pair.partition("=")[2].strip() for pair in args.set
                   if pair.partition("=")[0].strip() == "verifier"]
        attested = any(pair.replace(" ", "") == "by=verifier" for pair in args.set)
        if verdict and verdict[-1] in RUN_VERDICTS and not attested:
            out.emit(args.json,
                     {"ok": False, "code": "sp-run-verdict-unattested", "record": args.name,
                      "given": verdict[-1],
                      "message": f"`verifier={verdict[-1]}` is the verdict of the `verifier` agent: "
                             f"state it with `--set by=verifier` in the same call, or write "
                             f"`verifier=not-run`"},
                     "refused: a verifier verdict needs `--set by=verifier`")
            return 2
        if verdict and verdict[-1] not in RUN_VERDICTS:
            merged.pop("by", None)
    if args.name == "integrationDecision":
        if merged.get("decision") != "defer":
            merged.pop("until", None)
        elif parse_field_date(str(merged.get("until") or "")) is None:
            message = ("`decision=defer` needs `until=<YYYY-MM-DD>`, the day the alert comes "
                       "back after")
            out.emit(args.json,
                     {"ok": False, "code": "sp-integration-decision-until", "record": args.name,
                      "given": merged.get("until"), "message": message},
                     f"refused: {message}")
            return 2
    if args.name == "approved" and (refusal := _reapproval_refusal(read.shared, info,
                                                                   merged.get("by", "human"))):
        out.emit(args.json, {"ok": False, "record": args.name, **refusal},
                 f"refused: {refusal['message']}")
        return 2
    if args.name == "released" and (refusal := _released_refusal(root, str(info["id"]),
                                                                 current, merged,
                                                                 remote or "origin")):
        out.emit(args.json, {"ok": False, "id": info["id"], "record": args.name, **refusal},
                 f"refused: {refusal['message']}"
                 + (f"\n{refusal['remedy']}" if refusal.get("remedy") else ""))
        return 2
    # A `pr` is judged on the document read above, with no fetch of its own.
    if ((args.name == "branch" and (refusal := _branch_after_revocation(root, backend, info)))
            or (args.name == "pr" and (refusal := revoked_refusal(info)))):
        out.emit(args.json, {"ok": False, "record": args.name, **refusal},
                 f"refused: {refusal['message']}")
        return 2
    if supersede is not None:
        merged["supersedes"] = str(current.get("work", "")).strip()
        merged["reason"] = supersede.strip()
    if args.name == "approved":
        # The MCP asks the client before `human`; an agent's shell has nothing that asks.
        if _agent_says_human(merged.get("by", "human")):
            message = (f"an agent does not approve as a person: they run `{CQ} specs record "
                       f"{info['id']} approved --set=by=human` in their own terminal or use their "
                       "portal; use `by=human-in-context` only if they already said yes in this "
                       "conversation")
            out.emit(args.json,
                     {"ok": False, "code": "sp-approved-agent-human", "id": info["id"],
                      "record": args.name, "message": message}, f"refused: {message}")
            return 2
        # Last of the refusals, so each of the others keeps its own code.
        if refusal := approval_not_ready(info["phase"], ready_report(info)):
            out.emit(args.json, {"ok": False, "id": info["id"], "record": args.name, **refusal},
                     f"refused: {refusal['message']}")
            return 2
        merged.setdefault("date", datetime.date.today().isoformat())
    # The schema's field order, so a record reads the same however it was assembled and a
    # re-stamp never reshuffles what a human wrote.
    ordered = {k: merged[k] for k in fields if k in merged}
    text = set_frontmatter_record(info["text"], args.name, ordered)
    if supersede is not None:
        # A rebuilt branch carries a new diff: the old head's review signature does not cover it,
        # so the conclude reads the diff again and re-stamps `reviewed`.
        text = drop_frontmatter_record(text, "reviewed")
    backend.write_spec(info, text)
    out.emit(args.json,
             {"ok": True, "id": info["id"], "record": args.name, "value": ordered, **unchecked},
             f"{info['id']} — {args.name}: "
             f"{{{', '.join(f'{k}: {v}' for k, v in ordered.items())}}}")
    return 0
