"""The findings of the `tarefas` panel (spec 3254): the read of their screen and the words of one that waits.

The read is `cq specs findings` as it answers: state, age, overdue, settle, order and next step are the verb's. Every
text an agent wrote is passed on between quotes, on one line, with no character a reader obeys; a path of the code
stays unquoted, escaped alike. The screen filters and counts the rows it was given."""
from __future__ import annotations

import json
import re
from typing import Any, Callable, Mapping

from quenching.common.dates import local_day
from quenching.portal.panel import Refused
from quenching.portal.words import noted, tr

_OPTIONS = {"repair": noted("reparar"), "spec": noted("criar uma spec"),
            "resolve": noted("encerrar como resolvido"), "dismiss": noted("descartar"), "reopen": noted("reabrir")}
_SEVERITY = {"high": noted("alta"), "medium": noted("média"), "low": noted("baixa")}
_ID = re.compile(r"\w[\w.-]{0,79}", re.ASCII)


def _plain(text: str) -> str:
    """`text` with every character that is not printable, a direction mark included, written as its escape."""
    return "".join(c if c.isprintable() else f"\\u{ord(c):04x}" if ord(c) < 0x10000
                   else f"\\U{ord(c):08x}" for c in text)


def quoted(text: Any) -> str:
    return _plain(json.dumps(str(text), ensure_ascii=False))


def asked(item: Mapping[str, Any]) -> tuple[str, list[str]]:
    """`(question, options)` of a finding that asks a person something, in the words of the portal."""
    asks, status = item["reported"]["question"], item["status"]
    ref, days = status.get("ref"), item["ageDays"]
    if asks.get("computed"):
        text = tr("a spec {id} já foi arquivada: falta dizer o que houve", id=ref) if item["settle"] else \
            tr("nenhuma spec assumiu o reparo {name} há {n} dias", name=quoted(ref), n=days) if ref else \
            tr("sem destino há {n} dias: o que fazer com ele?", n=days)
        return text, [tr(_OPTIONS[o]) for o in asks["options"]]
    return (tr("pergunta sem resposta: {reason}", reason=quoted(asks["text"])),
            [tr("{option} (recomendada)", option=quoted(o)) if n == asks["recommended"] else quoted(o)
             for n, o in enumerate(asks["options"], 1)])


def finding_wait(item: Mapping[str, Any]) -> dict:
    """A finding that waits, its texts between quotes: an agent wrote them about code it read."""
    said = item["reported"]
    question, options = asked(item)
    source = item["source"]["spec"]
    return {"finding": str(item["finding"]), "source": None if source is None else str(source),
            "id": f"finding-{item['finding']}", "title": quoted(said["title"]), "kind": "finding",
            "since": str(item.get("since") or ""), "minutes": None,
            "reason": tr("severidade {severity}, {asked} — opções: {options} — recomendação: {advice}",
                         severity=tr(_SEVERITY[item["severity"]]), asked=question, options="; ".join(options),
                         advice=quoted(said["recommendation"]))}


def _row(item: Mapping[str, Any]) -> dict:
    """One row of the verb as the screen gets it: the ids as text and every written text quoted."""
    said, source, status = item["reported"], item["source"], item["status"]
    ref, proof = status.get("ref"), status.get("proof")
    row = {k: item[k] for k in ("id", "severity", "theme", "about", "ageDays", "overdue", "settle", "next")}
    row.update(
        state=status["state"], at=status["at"], day=local_day(str(status["at"])), agent=status["agent"], via=status.get("via"),
        stage=source["stage"], source=None if source["spec"] is None else str(source["spec"]),
        commit=source.get("commit"), spec=str(ref) if isinstance(ref, int) else None,
        repair=quoted(ref) if isinstance(ref, str) else None,
        proof=None if not proof else {k: str(v) for k, v in proof.items()},
        where=[{"path": _plain(w["path"]), "line": w["line"]} for w in said.get("where") or ()],
        **{k: quoted(said[k]) for k in ("title", "effect", "recommendation", "answer", "outcome", "reason", "by")
           if k in said})
    if "repro" in said:
        row["repro"] = {k: quoted(said["repro"][k]) for k in ("command", "output")}
    if "question" in said:
        row["question"], row["options"] = asked(item)
    return row


def of_spec(held: Mapping[str, Any]) -> dict[str, Any]:
    """What `cq specs show` says of the findings of a spec, the titles of the ones it took quoted."""
    return {**held, **({"taken": [{**f, "title": quoted(f["title"])} for f in held["taken"]]} if "taken" in held else {})}


def read(verb: Callable[..., dict], query: Mapping[str, str]) -> dict[str, Any]:
    """The open findings; with `closed`, the closed ones out of the log too; with `id`, that one. A list also says, in
    `held`, how many each open spec holds, and in `heldUnreadable` what only that count could not read; in
    `logUnreadable`, what only the read of the closed ones could not, which leaves the open ones counted. A store that
    keeps none answers `supported: false`."""
    ident = query.get("id", "")
    missing = Refused(404, "sp-unknown-finding", tr("Não há achado com o id {id} neste store.", id=quoted(ident)))
    if ident and not _ID.fullmatch(ident):
        raise missing
    closed = bool(query.get("closed"))
    argv = ["findings", "--", ident] if ident else ["findings", *(["--closed"] if closed else [])]
    try:
        found = verb(*argv)
    except Refused as error:
        if error.code == "sp-element-unsupported":
            return {"supported": False, "findings": [], "unreadable": [], "closed": closed}
        if error.code == "sp-unknown-finding":
            raise missing from None
        if error.code == "sp-element-unreadable":
            raise Refused(422, error.code, tr("O achado {id} não pôde ser lido: rode `cq specs doctor`.",
                                              id=quoted(ident))) from None
        raise
    held = {} if ident else verb("findings", "--held")
    lost = set(found.get("unreadable") or ())
    # The read of the closed ones also opens the log: which of its losses are of the open ones, the open read says.
    opened = set(verb("findings").get("unreadable") or ()) if closed and lost and not ident else lost
    return {"supported": True, "findings": [_row(r) for r in found["findings"] if ident or not r["log"]],
            "unreadable": sorted(opened), "logUnreadable": sorted(lost - opened),
            "heldUnreadable": sorted({*held.get("unreadable", ())} - opened),
            "held": held.get("held") or {}, "closed": closed,
            "cli": "cq specs findings" + (f" {ident}" if ident else " --closed" if closed else "") + " --json"}
