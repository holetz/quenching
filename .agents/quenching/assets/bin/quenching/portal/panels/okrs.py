"""The `okrs` panel: the store's objectives, what the specs gave each key result, and the forms that write them.

Every number is what `cq specs okrs` answered, totals and bar positions included: the panel counts and adds nothing. It
only joins to each contribution what the reader needs beside it, from `list --full` (the spec's title and step) and
`schedule --all` (the epic, so two specs of one epic sit together and a gain counted twice shows). Writes are
`okr-set` and `okr-link`, each naming the `version` the screen read, compared inside the store write."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from quenching.common.lent import borrow
from quenching.portal.panel import Action, Link, Panel, PortalContext, Refused, Summary
from quenching.portal.panels import marcos
from quenching.portal.panels.reading import abandoned, lane, marked, spec_ref
from quenching.portal.panels.tarefas import CONFLICT_MARKERS

STORE = "portal.store"
CQ = "cq specs"
_KR_FIELDS = ("name", "when", "how", "unit", "direction", "combine")
_MEASURE_ONLY = ("how", "unit", "direction", "combine", "baseline")
_MAX_TEXT = 500
#: Ids per `status --specs` call, the most the verb takes.
_PAGE = 20


def _text(body: Mapping[str, Any], name: str, required: bool = False, limit: int = _MAX_TEXT) -> str:
    value = body.get(name)
    if value is not None and not isinstance(value, str):
        raise Refused(422, "sp-portal-bad-input", f"`{name}` é texto")
    text = (value or "").strip()
    if required and not text:
        raise Refused(422, "sp-portal-bad-input", f"`{name}` é obrigatório")
    if len(text) > limit:
        raise Refused(422, "sp-portal-bad-input", f"`{name}` passa de {limit} caracteres")
    return text


def _ident(body: Mapping[str, Any], name: str) -> str:
    text = _text(body, name, required=True)
    if not marcos._ID.match(text):
        raise Refused(422, "sp-portal-bad-input", f"`{name}` não é um id válido")
    return text


def _version(body: Mapping[str, Any]) -> str:
    """What the screen read; "" means it saw nothing there. A write without it is refused, never blind."""
    value = body.get("version")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{0,64}", value):
        raise Refused(422, "sp-portal-bad-input", "`version` é a versão que a tela leu, ou vazio")
    return value


def _number(body: Mapping[str, Any], name: str) -> int | float | None:
    text = _text(body, name, limit=40)
    if not text:
        return None
    try:
        value = json.loads(text.replace(",", "."))
    except ValueError:
        value = None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refused(422, "sp-portal-bad-input", f"`{name}` é um número")
    return value


class Okrs(Panel):
    """Objectives, their key results and the specs behind each number."""

    id = "okrs"
    title = "OKRs"
    section = "work"
    order = 25
    icon = "okr"
    links = (Link("", "OKRs", "okr"),)
    screen = True
    source = "os objetivos do store e o que cada spec registrou"
    cli = f"{CQ} okrs --json"

    def __init__(self, loan=None) -> None:
        self._loan = loan

    def loan(self):
        if self._loan is None:
            self._loan = borrow(STORE)
        return self._loan

    def available(self, ctx: PortalContext) -> str | None:  # noqa: ARG002
        if self.loan() is None or not hasattr(self.loan(), "verb"):
            return "o módulo quenching-specs não está ligado aqui: não há store para ler"
        return None

    def _verb(self, ctx: PortalContext, *argv: str) -> dict:
        code, payload = self.loan().verb(ctx.root, list(argv), None)
        if code != 0 or payload.get("ok") is False:
            name = str(payload.get("code") or "sp-portal-verb")
            message = str(payload.get("message") or payload.get("error") or name)
            if any(m in name for m in CONFLICT_MARKERS) and name != "sp-scope-conflict":
                raise Refused(409, name, "outra pessoa gravou antes de você; nada foi gravado. A tela foi "
                                         "recarregada: confira e tente de novo")
            if "read-only" in name or "role" in name:
                raise Refused(403, name, message)
            raise Refused(422, name, message)
        return payload

    def summary(self, ctx: PortalContext) -> Summary:
        count = self._verb(ctx, "okrs").get("count", 0)
        return Summary("ok", text=f"{count} {'objetivo' if count == 1 else 'objetivos'}", source=self.source)

    # ── reads ────────────────────────────────────────────────────────────────────────────
    def reads(self):
        return {"okrs": self.okrs}

    def _status(self, ctx: PortalContext, ids: list[str]) -> dict[str, dict]:
        """`{id: row}` of the specs in `ids`, asked in pages: a store holds far more than the screen shows."""
        found: dict[str, dict] = {}
        for start in range(0, len(ids), _PAGE):
            asked = ",".join(ids[start:start + _PAGE])
            answer = self._verb(ctx, "status", "--specs", asked, "--fields", "title,phase,stage,records")
            found.update({str(r["id"]): r for r in answer.get("specs") or () if r.get("found") is not False})
        return found

    def _specs(self, ctx: PortalContext, ids: list[str]) -> dict[str, dict[str, Any]]:
        """`{id: {title, step, epic}}`: what a contribution row says beside its number."""
        # A dependency cycle still answers the index, under exit 1.
        _code, payload = self.loan().verb(ctx.root, ["schedule", "--all"], None)
        composites = payload.get("composites") or {}

        def holders(ident: str, level: str) -> list[str]:
            return [str(c["epic"]) for c in composites.get(ident) or () if c["level"] == level]

        def epic_of(ident: str) -> str | None:
            direct = holders(ident, "epic")
            through = [e for feature in holders(ident, "feature") for e in holders(feature, "epic")]
            return next(iter([*direct, *through]), None)

        epics = {i: epic_of(i) for i in ids}
        rows = self._status(ctx, sorted(set(ids) | {e for e in epics.values() if e}))
        found = {}
        for ident in ids:
            row = rows.get(ident)
            if row is None:
                continue
            records = row.get("records") or {}
            if row.get("phase") == "archive":
                step = "dropped" if abandoned({"phase": "archive", "outcome": records.get("outcome")}) else "done"
            else:
                step = lane(row.get("stage"), marked(records))
            epic = epics[ident]
            found[ident] = {"title": str(row.get("title") or ""), "step": step,
                            "epic": {"id": epic, "title": str((rows.get(epic) or {}).get("title") or f"#{epic}")}
                            if epic else None}
        return found

    def okrs(self, ctx: PortalContext, _query: Mapping[str, str]) -> dict[str, Any]:
        """Every objective as `cq specs okrs` answers it, each contribution with its spec's title, step and epic."""
        payload = self._verb(ctx, "okrs")
        objectives = payload.get("okrs") or []
        ids = sorted({str(c["spec"]) for o in objectives for r in o.get("keyResults") or () if isinstance(r, dict)
                      for c in r.get("contributions") or ()})
        specs = self._specs(ctx, ids) if ids else {}
        config = self._verb(ctx, "config")
        people = marcos.people_names(config)

        def row(found: Mapping[str, Any]) -> dict[str, Any]:
            spec = str(found["spec"])
            seen = specs.get(spec) or {"title": "", "step": "unread", "epic": None}
            by = str(found.get("by") or "")
            return {**found, "spec": spec, "by": people.get(by, by), **seen}

        def result(found: Mapping[str, Any]) -> dict[str, Any]:
            rows = [row(r) for r in found.get("contributions") or ()]
            # Specs of one epic sit together, the loose ones last: a gain counted twice then shows.
            rows.sort(key=lambda r: (r["epic"] is None, r["epic"]["title"] if r["epic"] else "",
                                     r["epic"]["id"] if r["epic"] else ""))
            return {**found, "contributions": rows}

        out = []
        for item in objectives:
            owner = str(item.get("owner") or "")
            results = [result(r) for r in item.get("keyResults") or () if isinstance(r, dict)]
            out.append({**{k: v for k, v in item.items() if k != "history"}, "keyResults": results,
                        "ownerName": people.get(owner, owner)})
        out.sort(key=lambda o: (o.get("state") == "closed", str((o.get("period") or {}).get("start") or "")
                                if isinstance(o.get("period"), dict) else "", o["id"]))
        return {"objectives": out, "unreadable": [str(i) for i in payload.get("unreadable") or ()],
                "unreadableContributions": [str(i) for i in payload.get("unreadableContributions") or ()],
                "storeRead": payload.get("storeRead"), "writable": not ctx.read_only,
                "people": [{"id": k, "name": v} for k, v in people.items()], "cli": f"{CQ} okrs --json"}

    # ── writes ───────────────────────────────────────────────────────────────────────────
    def writes(self):
        return {"objective": Action(self.objective, action="prioritize"),
                "result": Action(self.result, action="prioritize"),
                "contribution": Action(self.contribution, action="assign")}

    @staticmethod
    def _writable(ctx: PortalContext) -> None:
        if ctx.read_only:
            raise Refused(403, "sp-read-only", "as escritas estão desligadas neste portal")

    def objective(self, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
        """Create (`create`: from the name) or edit one objective: `okr-set`, as the CLI writes it."""
        self._writable(ctx)
        name = _text(body, "name", required=True, limit=200)
        if body.get("create"):
            ident = marcos.slug(name)
            if not marcos._ID.match(ident):
                raise Refused(422, "sp-portal-bad-input", "o nome precisa de ao menos uma letra ou número")
            if any(o.get("id") == ident for o in self._verb(ctx, "okrs").get("okrs") or ()):
                raise Refused(422, "sp-portal-bad-input", f"já existe o objetivo `{ident}`")
            version = ""
        else:
            ident, version = _ident(body, "id"), _version(body)
        flags = [f"--name={name}", f"--expect={version}"]
        for field in ("start", "end", "owner", "text"):
            if field in body:
                flags.append(f"--{field}={_text(body, field)}")
        if state := _text(body, "state"):
            flags.append(f"--state={state}")
        if why := _text(body, "why", limit=200):
            flags.append(f"--why={why}")
        self._verb(ctx, "okr-set", ident, *flags)
        return {"objective": ident}

    def result(self, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
        """Add or edit ONE key result of an objective (`okr-set --kr`); a blank field is cleared."""
        self._writable(ctx)
        ident, version = _ident(body, "objective"), _version(body)
        kind = _text(body, "kind", required=True)
        name = _text(body, "name", required=True, limit=200)
        kr_id = _text(body, "id") or marcos.slug(name)
        patch: dict[str, Any] = {"id": _ident({"id": kr_id}, "id"), "kind": kind,
                                 **{k: _text(body, k) or None for k in _KR_FIELDS},
                                 "baseline": _number(body, "baseline"), "target": _number(body, "target")}
        if kind == "participation":
            patch.update(dict.fromkeys(_MEASURE_ONLY))
        if body.get("create"):
            held = next((o for o in self._verb(ctx, "okrs").get("okrs") or () if o.get("id") == ident), {})
            if any(r.get("id") == patch["id"] for r in held.get("keyResults") or () if isinstance(r, dict)):
                raise Refused(422, "sp-portal-bad-input", f"já existe o resultado `{patch['id']}` neste objetivo")
        self._verb(ctx, "okr-set", ident, f"--kr={json.dumps(patch, ensure_ascii=False)}", f"--expect={version}")
        return {"objective": ident, "result": patch["id"]}

    def contribution(self, ctx: PortalContext, body: Mapping[str, Any]) -> dict[str, Any]:
        """Correct or retire what one spec gave one key result (`okr-link`), with the reason."""
        self._writable(ctx)
        spec = spec_ref(body.get("spec"), "spec")
        okr, kr = _ident(body, "objective"), _ident(body, "result")
        version = _version(body)
        motive = _text(body, "motive", required=True, limit=200)
        flags = [f"--expect={version}", f"--motive={motive}"]
        if body.get("remove"):
            flags.append("--remove")
        else:
            # A status other than `valued` drops the number: what backed it is not sent.
            numbers = ("value", "unit", "basis", "evidence") if _text(body, "status") in ("", "valued") else ()
            for field in ("status", *numbers, "why"):
                if text := _text(body, field):
                    flags.append(f"--{field}={text.replace(',', '.') if field == 'value' else text}")
        self._verb(ctx, "okr-link", spec, okr, kr, *flags)
        return {"spec": spec, "objective": okr, "result": kr}


PANEL = Okrs()
