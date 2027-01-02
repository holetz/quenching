"""`findings`, `finding-new` and `finding-set` — the registry of findings (`quenching.specs.findings`).

`findings` lists the open ones, shows one or counts them; the ones a spec took are read by id, by that
spec or with `--closed`. `finding-new` keeps one as a local pending
write, with no network, after it compared it with what the registry holds. `finding-set` gives one a
destination or a new severity, sent at once: the first to reach the remote stands. What an agent may
not decide takes the person's literal word in this conversation (`--by human-in-context`)."""
from __future__ import annotations

import os
import secrets

from quenching.specs import activity
from quenching.specs import findings as model
from quenching.specs.backends import open_backend
from quenching.specs.backends.base import BackendRefusal, elements_unsupported
from quenching.specs.commands.output import Emitter
from quenching.specs.commands.plan import _ids
from quenching.specs.config import load_config
from quenching.specs.directory import resolve_actor
from quenching.specs.notehint import hint_line, may_hint, note_hint
from quenching.specs.proven_no import prove_no, refuse_unreadable
from quenching.specs.roles import is_agent_run

# `finding-set` flag -> the move it asks for.
_MOVES = {"ask": "waiting", "repair": "repair", "spec": "spec", "resolve": "resolved",
          "dismiss": "dismissed", "reopen": "open", "severity": "severity"}
# The flags whose one value several findings can share.
_SHARED = ("spec", "repair", "resolve", "dismiss")


def _refusal(code: str, message: str, **extra) -> dict:
    return {"ok": False, "code": code, "exit": 2, "message": message, **extra}


def _store(root: str):
    backend, err = open_backend(root)
    if err:
        raise BackendRefusal({"exit": 2, **err})
    if backend is None:
        raise BackendRefusal(elements_unsupported("none"))
    return backend


def _author(backend, root: str) -> str | None:
    """Who answers for the write: the directory person, else git's author name."""
    cfg = load_config(root)
    actor = resolve_actor(root, cfg)["actor"] if cfg["people"] else None
    return actor["id"] if actor else backend.author()


def _no_spec(given) -> BackendRefusal:
    return BackendRefusal(_refusal("sp-unknown-id", f"no spec with id {model.quoted(given)} in "
                                   "this store", id=given))


# -- findings ------------------------------------------------------------------- #
def _held(args, root: str, out: Emitter) -> int:
    """How many findings in state `spec` each open spec holds, which no list of the open ones shows.
    Of the log, only the files of the open specs are read."""
    held = model.sift(_store(root).list_findings(held=True))
    taken = [model.taker(f) for f in held["closed"] if f["status"]["state"] == "spec"]
    said = {str(spec): taken.count(spec) for spec in sorted(set(taken))
            if held["phases"].get(spec) == "plans"}
    unreadable = {"unreadable": held["unreadable"]} if held["unreadable"] else {}
    text = ["  ".join(f"#{spec}: {n}" for spec, n in said.items()) or "no open spec holds a finding"]
    if unreadable:
        text.insert(0, f"not read: {', '.join(held['unreadable'])} — `cq specs doctor`")
    out.emit(args.json, {"ok": True, "held": said, **unreadable}, "\n".join(text))
    return 0


def cmd_findings(args, root: str, out: Emitter) -> int:
    ident, state = args.finding, args.state
    others = [f for f in ("state", "closed", "path", "overdue", "titles") if getattr(args, f)]
    if args.held:
        if ident or others or args.spec or args.theme or args.count:
            return out.emit_err(args.json, _refusal("sp-scope-conflict",
                                                    "`--held` takes no other filter"))
        return _held(args, root, out)
    if args.count and (ident or others) or ident and (others or args.spec or args.theme):
        return out.emit_err(args.json, _refusal(
            "sp-scope-conflict", "`--count` takes `--spec` and `--theme` alone, and one finding "
            "takes no filter"))
    every = args.closed or state in model.LEFT_STATES or bool(ident)
    wanted = model.spec_number(args.spec) if args.spec else None
    held = model.sift(_store(root).list_findings(closed=every and not ident, ident=ident,
                                                 spec=wanted))
    now = activity.now_utc()
    rows = [model.row(f, False, held["phases"], now) for f in held["open"]]
    if not args.count:
        rows += [model.row(f, True, held["phases"], now) for f in held["closed"]
                 if every or wanted is not None and model.taker(f) == wanted]
    if ident and not rows:
        if ident not in held["ids"]:
            raise model.unknown(ident)
        return out.emit_err(args.json, _refusal(
            "sp-element-unreadable", f"finding `{ident}` could not be read: edit or remove "
            f"`specs/artifacts/_findings*/{ident}.json` on the store branch"))
    if args.spec:
        if wanted not in held["phases"]:
            raise _no_spec(args.spec)
        rows = [r for r in rows if wanted in (r["source"]["spec"], r["taken"])]
    if args.theme:
        rows = [r for r in rows if r["theme"] == args.theme]
    unreadable = {"unreadable": held["unreadable"]} if held["unreadable"] else {}
    if args.count:
        obj = {"ok": True, "open": len(rows),
               "waiting": sum(r["status"]["state"] == "waiting" for r in rows),
               "overdue": sum(r["overdue"] for r in rows),
               **({"unreadable": len(held["unreadable"])} if unreadable else {})}
        out.emit(args.json, obj, "  ".join(f"{k}: {v}" for k, v in obj.items() if k != "ok"))
        return 0
    path = (args.path or "").removeprefix("./").rstrip("/")
    rows = model.ranked([
        r for r in rows if (not state or r["status"]["state"] == state)
        and (not args.overdue or r["overdue"])
        and (not path or any(w["path"] == path or w["path"].startswith(path + "/")
                             for w in r["reported"].get("where", ())))])
    if args.titles:
        titles: dict[str, list[str]] = {}
        for r in rows:
            titles.setdefault(r["status"]["state"], []).append(r["reported"]["title"])
        text = [f"{state}: {model.quoted(t)}" for state, held_titles in titles.items() for t in held_titles]
        listed = {"reported": {"titles": titles}}
    else:
        text = [line for r in rows for line in model.lines(r, whole=bool(ident))]
        listed = {"findings": rows}
    if unreadable:
        text.append(f"not read: {', '.join(held['unreadable'])} — `cq specs doctor`")
    out.emit(args.json, {"ok": True, "notice": model.NOTICE, "count": len(rows), **listed,
                         **unreadable},
             "\n".join([model.NOTICE, *text] if rows else [*text, "no findings"]))
    return 0


# -- findings-log and findings-settle --------------------------------------------- #
def _owed(root: str, write: bool) -> dict:
    """`{findings, to}`: how many findings the store owes the log or their outcome, and the state
    each is, or would be, left in; `unreadable` names the ones of the log it cannot read, when any.
    A store with no findings owes none."""
    backend, err = open_backend(root)
    if err:
        raise BackendRefusal({"exit": 2, **err})
    rows = backend.end_findings(write=write) if hasattr(backend, "end_findings") else []
    to = {state: sum(r["state"] == state for r in rows) for state in ("spec", "resolved", "open")}
    lost = getattr(backend, "unsettled_findings", [])
    return {"findings": len(rows), "to": {state: n for state, n in to.items() if n},
            **({"unreadable": lost} if lost else {})}


def _counted(said: dict) -> str:
    return ", ".join(f"{n} {state}" for state, n in said["to"].items())


def _not_read(said: dict) -> str:
    return f"\nnot read: {', '.join(said['unreadable'])} — `cq specs doctor`" if "unreadable" in said \
        else ""


def cmd_findings_log(args, root: str, out: Emitter) -> int:
    """The check of the upgrade action: exit 1 while `findings-settle` has something to write, 0 when
    it is proven for every clone that it has nothing."""
    refuse_unreadable(root)
    try:
        said = _owed(root, write=False)
    except BackendRefusal as refusal:
        if refusal.err.get("code") != "sp-git-no-remote":
            raise
        said = {"findings": 0, "to": {}}
    if not said["findings"]:
        prove_no(root, lambda store: not _owed(root, write=False)["findings"])
    out.emit(args.json, {"ok": not said["findings"], **said},
             f"{said['findings']} finding(s) a spec took to settle ({_counted(said)}): `cq specs "
             "findings-settle`" + _not_read(said) if said["findings"] else
             "every finding a spec took is in the log" + _not_read(said))
    return 1 if said["findings"] else 0


def cmd_findings_settle(args, root: str, out: Emitter) -> int:
    said = _owed(root, write=True)
    out.emit(args.json, {"ok": True, **said}, f"{said['findings']} finding(s) settled: "
             f"{_counted(said)}" + _not_read(said) if said["findings"] else
             "nothing to settle" + _not_read(said))
    return 0


# -- finding-new ------------------------------------------------------------------ #
def _in_payload(code: str) -> bool:
    """Whether the running payload holds `code` as a literal of its own source."""
    package = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    wanted = f'"{code}"'.encode()
    for folder, _, names in os.walk(package):
        for name in names:
            if name.endswith(".py"):
                with open(os.path.join(folder, name), "rb") as handle:
                    if wanted in handle.read():
                        return True
    return False


def _question(args) -> dict | None:
    if args.ask is None:
        if args.option or args.recommended is not None:
            raise model.refuse("sp-scope-conflict", "`--option` and `--recommended` go with `--ask`")
        return None
    return model.question(args.ask, args.option, args.recommended)


def cmd_finding_new(args, root: str, out: Emitter) -> int:
    from quenching.common.version import VERSION
    backend = _store(root)
    if not backend.holds_elements:
        raise BackendRefusal(elements_unsupported(backend.name))
    at = activity.stamp(activity.now_utc())
    item = model.new({
        "title": args.title, "severity": args.severity, "effect": args.effect,
        "recommendation": args.recommendation, "stage": args.stage, "theme": args.theme,
        "where": args.where, "spec": args.spec, "commit": args.commit, "key": args.key,
        "command": args.repro_command, "output": args.repro_output, "question": _question(args),
        "about": model.about(args.about_flow, args.about_step, args.about_code, args.defect,
                             VERSION, _in_payload)},
        at=at, by=_author(backend, root), agent=is_agent_run())
    held = model.sift(backend.near_findings(item))
    known, phases = held["open"] + held["closed"], held["phases"]
    unreadable = {"unreadable": held["unreadable"]} if held["unreadable"] else {}
    spec = item["source"]["spec"]
    if spec is not None and spec not in phases:
        raise _no_spec(args.spec)
    now = activity.now_utc()
    if args.key:
        same = next((f for f in known if f["source"].get("key") == args.key), None)
        if same:
            shown = model.row(same, same["status"]["state"] in model.CLOSED_STATES, phases, now)
            out.emit(args.json, {"ok": True, "id": same["id"], "known": True, "finding": shown},
                     f"already registered: {same['id']}")
            return 0
    distinct = _ids(args.distinct or [])
    for ident in distinct:
        if ident not in held["ids"]:
            raise model.unknown(ident)
    left, more = model.unjudged(model.similar(item, known), distinct)
    if left:
        return _similar(args, out, left, more, unreadable)
    ident = _mint(at)
    while ident in held["ids"]:
        ident = _mint(at)
    item = {"id": ident, **item}
    backend.update_element("finding", ident, lambda *_: (item, None), sync=False)
    hint = _hint(backend, root, item)
    shown = model.row(item, False, phases, now)
    out.emit(args.json, {"ok": True, "id": ident, "known": False, "finding": shown, **unreadable,
                         **hint}, "\n".join(model.lines(shown)) + hint_line(hint))
    return 0


def _mint(at: str) -> str:
    return f"{at[:10].replace('-', '')}-{secrets.token_hex(4)}"


def _similar(args, out: Emitter, left: list[dict], more: int, unreadable: dict) -> int:
    message = (f"{len(left)} finding(s) of the registry may be this one, so nothing was written: "
               "read them; when it is none of them, repeat the call with `--distinct` and every "
               "id shown here and before")
    text = [message, model.NOTICE]
    for entry in left:
        text.append(f"{entry['id']}  {entry['state']}  same {', '.join(entry['matched'])}")
        text += [f"  {key}: {model.quoted(value)}" for key, value in entry["reported"].items()]
    if more:
        text.append(f"and {more} more, farther away")
    out.emit(args.json, {"ok": False, "code": "sp-finding-similar", "message": message,
                         "notice": model.NOTICE, "candidates": left,
                         **({"more": more} if more else {}), **unreadable}, "\n".join(text))
    return 1


def _hint(backend, root: str, item: dict) -> dict:
    """The PO note hint `discover` would give the spec the finding came from. Its document is read
    only when a hint can come of it, and nothing here fails the write."""
    spec = item["source"]["spec"]
    cfg = load_config(root)
    if spec is None or item["source"]["stage"] == "import" or not may_hint(backend, cfg):
        return {}
    try:
        info, _ = backend.read_spec(spec)
    except BackendRefusal:
        return {}
    return note_hint(backend, cfg, root, spec, info["frontmatter"]) if info else {}


# -- finding-set ------------------------------------------------------------------- #
def _commit(root: str, sha: str) -> tuple[str, BackendRefusal | None]:
    """`(full sha, None)` of a commit this repository holds, or `(sha, refusal)`. Nothing is
    fetched, not even by a partial clone."""
    from quenching.common.git import _git_run

    def unchecked(why: str) -> BackendRefusal:
        return model.refuse("sp-finding-proof-unchecked", f"{why}, so nothing says whether commit "
                            f"{sha} exists: {ways}")
    ways = "fetch it, name a spec archived as `done`, or bring the person's word " \
           f"(`--by {model.PERSON}`) and no proof"
    code, said, _ = _git_run(root, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}",
                         env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    full = said.strip()
    if code == 0 and full.startswith(sha):
        return full, None
    if code not in (0, 1):
        return sha, unchecked("git could not look the commit up")
    code, said, _ = _git_run(root, "rev-parse", "--is-shallow-repository")
    if code != 0 or said.strip() != "false":
        return sha, unchecked("this clone is shallow" if said.strip() == "true"
                              else "git did not say whether this clone is whole")
    return sha, model.refuse("sp-finding-proof-unknown", f"no commit {sha} in this repository — "
                             f"{ways}")


def _listed(given: str) -> list[tuple[str, str | None]]:
    """`[(id, from)]` of `ID[=FROM][,ID[=FROM]…]`; `from` is None for an id with none of its own."""
    listed = []
    for part in given.split(","):
        ident, mark, frm = (piece.strip() for piece in part.partition("="))
        if not ident or mark and not frm:
            raise model.refuse("sp-finding-invalid", "several findings are `ID[=FROM]`, "
                               "comma-separated, each with an id and nothing empty after `=`")
        listed.append((ident, frm or None))
    idents = [ident for ident, _ in listed]
    if len(set(idents)) != len(idents):
        raise model.refuse("sp-scope-conflict", "an id is given twice")
    return listed


def cmd_finding_set(args, root: str, out: Emitter) -> int:
    ident = args.finding.strip()
    several = "," in ident or "=" in ident
    moves = [m for m in _MOVES if getattr(args, m) is not None]
    if len(moves) != 1 or args.why is not None and moves != ["severity"]:
        return out.emit_err(args.json, _refusal(
            "sp-scope-conflict", "one of `--ask`, `--repair`, `--spec`, `--resolve`, `--dismiss`, "
            "`--reopen` and `--severity` at a time, `--why` with the last alone; nothing was "
            "written"))
    listed = _listed(ident) if several else []
    if several and moves[0] not in _SHARED:
        raise model.refuse("sp-scope-conflict", "several findings go with `--spec`, `--repair`, "
                           "`--resolve` or `--dismiss`; any other move takes one id and `--from`")
    backend = _store(root)
    if not backend.holds_elements:
        raise BackendRefusal(elements_unsupported(backend.name))
    flag, asked_question = moves[0], _question(args)
    proof, given, error = model.proof_of(args.proof), None, None
    ask = {"at": activity.stamp(activity.now_utc()), "by": _author(backend, root),
           "agent": is_agent_run(), "person": bool(args.by), "answer": args.answer,
           "frm": args.from_state, "why": args.why}
    value = asked_question if flag == "ask" else getattr(args, flag)
    model.asked(_MOVES[flag], value, proof=proof, **ask)        # its shape, before git is asked
    if proof and "commit" in proof:
        given = proof["commit"]
        full, error = _commit(root, given)
        proof = {"commit": full}
    ask = model.asked(_MOVES[flag], value, proof=proof, proof_error=error, given_commit=given, **ask)
    if several:
        return _set_several(args, out, backend, listed, ask, (proof or {}).get("spec"))
    said: dict = {}

    def change(finding, closed, phases, delivered):
        wrote = model.apply(finding, closed, phases, delivered, ask, ident)
        said.update(already=wrote is None, phases=phases,
                    now=wrote or (finding, closed))
        return wrote

    backend.update_finding(ident, change, proof=(proof or {}).get("spec"))
    item, closed = said["now"]
    shown = model.row(item, closed, said["phases"], activity.now_utc())
    out.emit(args.json, {"ok": True, "id": ident, "already": said["already"], "finding": shown},
             "\n".join((["already so: nothing was written"] if said["already"] else [])
                       + model.lines(shown, whole=True)))
    return 0


def _set_several(args, out: Emitter, backend, listed: list, ask: dict, proof: int | None) -> int:
    """One move of several findings in one commit: each is judged alone and named with its result,
    and a refused one does not hold the others."""
    own = {ident: frm if frm is not None else ask["from"] for ident, frm in listed}
    results: dict[str, dict] = {}       # rebuilt by every run of the change over a newer view

    def row(ident, result, frm, refusal: BackendRefusal | None = None):
        said = {} if refusal is None else {
            "code": refusal.err["code"],
            "message": refusal.err["message"].removesuffix("; nothing was written")}
        results[ident] = {"id": ident, "result": result, "from": frm, **said}

    def change(ident, finding, closed, phases, delivered):
        try:
            wrote = model.apply(finding, closed, phases, delivered,
                                {**ask, "from": own[ident]}, ident)
        except BackendRefusal as refusal:
            row(ident, "refused", refusal.err.get("from") or (
                model.from_of(finding)
                if finding is not None and model.readable(finding, closed) else None), refusal)
            return None
        row(ident, "written" if wrote else "already",
            model.from_of(wrote[0] if wrote else finding))
        return wrote

    idents = list(own)
    try:
        backend.update_findings(idents, change, proof=proof,
                                refused=lambda ident, why: row(ident, "refused", None, why),
                                label=f"element finding {' '.join(idents)}")
    except BackendRefusal as exc:
        if exc.kind == "unanswered":
            exc.err["ids"] = idents
            exc.err["message"] += (f". The findings are {', '.join(idents)}: run the same call "
                                   "again, and each one answers `already` when its move landed, "
                                   "is written when it did not, or is named with why not")
        raise
    rows = [results[ident] for ident in idents]
    count = {name: sum(r["result"] == name for r in rows)
             for name in ("written", "already", "refused")}
    status, head = 0, {}
    if count["refused"]:
        every = count["refused"] == len(rows)
        status = 2 if every else 1
        head = {"code": "sp-finding-none-written" if every else "sp-finding-partial",
                "message": f"{count['refused']} of {len(rows)} findings refused, each with why in "
                           f"`results`; " + ("nothing was written" if every else
                                             "the others are written or already so")}
    text = [head["message"]] if head else []
    text += [f"{r['id']}  {r['result']}" + (f"  {r['code']}: {r['message']}" if "code" in r else "")
             for r in rows]
    out.emit(args.json, {"ok": not status, **head, **count, "results": rows}, "\n".join(text))
    return status
