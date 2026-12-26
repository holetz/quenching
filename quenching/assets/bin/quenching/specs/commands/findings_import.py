"""`findings-backlog` and `findings-mark` — the old lines of `## Discoveries` the registry does not
hold yet (`quenching.specs.findings_import`). The first reads; the second remembers the lines judged
to be no finding and what a run cost, as local pending writes. The texts of those lines were written by agents, so they are
data wherever they are shown."""
from __future__ import annotations

import datetime
import os
import re
import secrets

from quenching.specs import activity, claims, findings, findings_import as model
from quenching.specs.backends.base import BackendRefusal, elements_unsupported
from quenching.specs.commands.findings import _store
from quenching.specs.commands.output import Emitter

RUNS = "runs"
_MARK = re.compile(r"(\d{1,11}):([0-9a-f]{12})=(stale|noise|unsure|duplicate:(\S{1,40}))", re.ASCII)


def _git_store(root: str):
    """The store, or the refusal: decided before anything is listed."""
    backend = _store(root)
    if backend.name != "git":
        raise BackendRefusal(elements_unsupported(backend.name))
    return backend


def _old_specs(backend) -> list[dict]:
    """Every spec that holds old lines: `{spec, phase, date, texts}`."""
    open_specs = backend.read_specs([row["id"] for row in backend.list_specs("plans")])
    out = []
    for info in [*open_specs.values(), *backend.read_archived_marked("## Discoveries")]:
        texts = model.old_items(info["text"]) if info else []
        if texts:
            out.append({"spec": int(info["id"]), "phase": info["phase"],
                        "date": info["frontmatter"].get("date"), "texts": texts})
    return out


def _marks(backend) -> tuple[dict[int, dict], dict, list[str]]:
    """`({spec: {hash: verdict}}, runs, unreadable)`."""
    rows, lost = backend.list_elements("import-mark")
    fields = {row["id"]: {k: v for k, v in row.items() if k not in ("id", "history")}
              for row in rows}
    runs = fields.pop(RUNS, {})
    return ({int(i): held for i, held in fields.items() if i.isdigit()}, runs,
            [f"specs/artifacts/_import-marks/{ident}.json" for ident in lost])


def _registry(backend) -> dict:
    return findings.sift(backend.list_findings(closed=True))


def _by_key(held: dict) -> dict[str, list[dict]]:
    """The imported findings by their key, the closed ones first."""
    out: dict[str, list[dict]] = {}
    for state in ("closed", "open"):
        for finding in sorted(held[state], key=lambda f: f["id"]):
            if str(finding["source"].get("key") or "").startswith("import:"):
                out.setdefault(finding["source"]["key"], []).append(finding)
    return out


def _building(snap: dict, spec: int) -> bool:
    """Whether a build holds the spec, or nobody can tell."""
    return not snap["available"] or str(spec) in snap.get("unreadable", ()) \
        or bool((claims.reading(snap, spec) or {}).get("live"))


def _since(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return datetime.date.fromisoformat(value).isoformat()
    except ValueError:
        raise findings.refuse("sp-import-invalid", "`--since` is a date as YYYY-MM-DD")


def _backlog(backend, root: str, since: str | None, cap: int) -> tuple[dict, list[dict]]:
    """`(the counts, the pending lines in order)`."""
    specs = _old_specs(backend)
    marks, runs, unreadable = _marks(backend)
    held = _registry(backend)
    if (notice := backend.read_notice()) and notice.get("code") == "sp-git-fetch-failed":
        raise BackendRefusal({**notice, "exit": 2})
    keys = _by_key(held)
    start = model.window_start([s["date"] for s in specs if s["phase"] == "archive"], since)
    snap = claims.snapshot(root) if any(s["phase"] == "plans" for s in specs) else None
    dropped = dict.fromkeys(("decision", "record", "destination", "none", "mark"), 0)
    judged = registered = deferred = 0
    older, left, pending = [], [], []
    for spec in specs:
        opened = spec["phase"] == "plans"
        building = opened and _building(snap, spec["spec"])
        rules = [model.rule(text) for text in spec["texts"]]
        if opened and not building and all(rules):
            left.append(spec["spec"])
        for at, (text, rule) in enumerate(zip(spec["texts"], rules)):
            if rule:
                dropped[rule] += 1
            elif model.line_key(spec["spec"], text) in keys:
                registered += 1
            elif model.line_hash(text) in marks.get(spec["spec"], {}):
                judged += 1
            elif building:
                deferred += 1
            elif not model.inside(spec["phase"], spec["date"], start):
                older.append(str(spec["date"] or ""))
            else:
                pending.append({"spec": spec["spec"], "phase": spec["phase"], "date": spec["date"],
                                "at": at, "text": text})
    pending.sort(key=lambda line: model.order_key(
        line, lambda path: os.path.exists(os.path.join(root, path))))
    imported = [f for f in held["open"] if f["source"]["stage"] == "import"
                and f["status"]["state"] in ("open", "waiting")]
    themes: dict[str, int] = {}
    for finding in imported:
        if finding["status"]["state"] == "open" and finding.get("theme"):
            themes[finding["theme"]] = themes.get(finding["theme"], 0) + 1
    tokens = [run["tokens"] for run in runs.values() if run.get("tokens") is not None]
    counts = {
        "remaining": len(pending), "capped": len(imported) >= cap, "cap": cap, "since": start,
        "dropped": dropped, "judged": judged, "registered": registered, "deferred": deferred,
        "older": len(older), "oldest": min(filter(None, older), default=None),
        "left": {"count": len(left), "ids": sorted(left)},
        "openImported": len(imported),
        "themes": [{"theme": theme, "open": count} for theme, count in sorted(themes.items())],
        "unreadable": [*held["unreadable"], *unreadable],
        "duplicateKeys": [{"key": key, "ids": [
            {"id": f["id"], "state": f["status"]["state"], "severity": f["severity"],
             "from": findings.from_of(f)} for f in same]}
            for key, same in sorted(keys.items()) if len(same) > 1],
        "runs": {"count": len(runs), "lines": sum(r.get("lines", 0) for r in runs.values()),
                 "held": sum(r.get("held", 0) for r in runs.values()),
                 "tokens": sum(tokens) if tokens else None}}
    return counts, pending


def cmd_findings_backlog(args, root: str, out: Emitter) -> int:
    since = _since(args.since)
    if any(n is not None and n < 1 for n in (args.batch, args.cap)):
        raise findings.refuse("sp-import-invalid", "`--batch` and `--cap` are 1 or more")
    counts, pending = _backlog(_git_store(root), root, since, args.cap or model.CAP)
    batch = [] if counts["capped"] else [
        {"spec": line["spec"], "hash": model.line_hash(line["text"]),
         "key": model.line_key(line["spec"], line["text"]), "text": line["text"]}
        for line in pending[:args.batch or 0]]
    text = [f"{counts['remaining']} old line(s) to judge"
            + (f", stopped at the limit of {counts['cap']} open imported findings"
               if counts["capped"] else "")
            + f"; {counts['older']} older than the window, {counts['deferred']} of specs being "
              f"built, {counts['left']['count']} open spec(s) left in the old form"]
    if counts["unreadable"]:
        text.append(f"not read: {', '.join(counts['unreadable'])} — `cq specs doctor`")
    if batch:
        text.append(findings.NOTICE)
        text += [f"{one['spec']}:{one['hash']}  {findings.quoted(one['text'])}" for one in batch]
    out.emit(args.json, {"ok": True, **counts,
                         **({"notice": findings.NOTICE, "lines": batch} if args.batch else {})},
             "\n".join(text))
    return 1 if counts["remaining"] and not counts["capped"] else 0


# -- findings-mark ------------------------------------------------------------- #
def _given(backend, marks: list[str]) -> dict[int, dict[str, str]]:
    """`{spec: {hash: verdict}}`, every mark checked before anything is written."""
    out: dict[int, dict[str, str]] = {}
    for mark in marks:
        found = _MARK.fullmatch(mark.strip())
        if not found:
            raise findings.refuse("sp-import-invalid", "`--mark` is `<spec>:<hash>=<verdict>`, "
                                  "the verdict stale, noise, unsure or duplicate:<finding id>")
        out.setdefault(int(found[1]), {})[found[2]] = found[3]
    ids = backend.list_findings()["ids"] if out else []
    for verdict in (v for held in out.values() for v in held.values()):
        if verdict.startswith("duplicate:") and verdict.partition(":")[2] not in ids:
            raise findings.unknown(verdict.partition(":")[2])
    infos = backend.read_specs(list(out)) if out else {}
    for spec, held in out.items():
        info = infos.get(str(spec))
        lines = {model.line_hash(text) for text in model.old_items(info["text"])} if info else set()
        for one in held:
            if one not in lines:
                raise findings.refuse("sp-import-unknown-line",
                                      f"spec {spec} has no old line {one}")
    return out


def _put(backend, ident: str, fields: dict) -> None:
    backend.update_element("import-mark", ident,
                           lambda held, _: ({**(held or {}), "id": ident, **fields}, None),
                           sync=False)


def cmd_findings_mark(args, root: str, out: Emitter) -> int:
    if any(n is not None and n < 0 for n in (args.held, args.tokens)):
        raise findings.refuse("sp-import-invalid", "`--held` and `--tokens` are 0 or more")
    backend = _git_store(root)
    marks = _given(backend, args.mark or [])
    for spec, held in marks.items():
        _put(backend, str(spec), held)
    at = activity.stamp(activity.now_utc())
    verdicts = [v.partition(":")[0] for held in marks.values() for v in held.values()]
    run = {"at": at, "lines": len(verdicts) + (args.held or 0), "held": args.held or 0,
           **{name: verdicts.count(name) for name in ("stale", "noise", "unsure", "duplicate")},
           "tokens": args.tokens}
    _put(backend, RUNS, {f"{at}-{secrets.token_hex(4)}": run})
    obj = {"ok": True, "marked": len(verdicts), "run": run}
    out.emit(args.json, obj, f"{len(verdicts)} line(s) marked; run of {run['lines']} line(s), "
                             f"{run['held']} held")
    return 0
