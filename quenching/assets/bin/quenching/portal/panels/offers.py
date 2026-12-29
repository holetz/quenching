"""What each filter of the Board, the Portfólio and the Gantt offers, and what of a query it takes (spec 3326).

The three screens share one address, so they share one answer: the lists come from every row the read brings, concluded
ones included, and from the directory, whatever the other filters are. A value that is not in them is unknown: the read
ignores it and the bar says so. That is said only when everything the lists come from was read: otherwise every value
that is missing stays in force, so a failed read never turns a filter into the whole list."""
from __future__ import annotations

from functools import partial
from typing import Any, Mapping

from quenching.portal.panel import PortalContext
from quenching.portal.panels import marcos, projetos
from quenching.portal.panels.reading import moved, person_of, read_whole, tags_of
from quenching.portal.words import order, tr

#: The `owner` of a spec that names nobody.
NOBODY = "-"
#: What the lists come from on the three screens, beside the milestones, which the page reads once and which say it
#: themselves (`Milestones.whole`); a screen that brings rows of another read names it in `also`.
READS = (("config",), ("projects",), ("list", "--full"), ("list", "--full", "--phase", "all"))


def offered(verb: marcos.Verb, ctx: PortalContext, rows: list[Mapping[str, Any]], config: Mapping[str, Any],
            milestones: marcos.Milestones, epics_are_rows: bool = False,
            also: tuple[tuple[str, ...], ...] = ()) -> dict[str, Any]:
    """`{filter: [{id, name}]}` over `rows`, the open specs in the order of the ranking and then the concluded ones the
    read brings. The epics are the open ones, and the type of an epic is offered only where an epic is a row of the screen.
    `unread` is there, and true, when the milestones, `READS` and `also` were not all read whole."""
    def named(ids: set[str], names: Mapping[str, str]) -> list[dict[str, Any]]:
        return sorted(({"id": i, "name": names.get(i, i)} for i in ids), key=lambda o: order(o["name"].lower()))

    teams, labels, names = marcos.team_names(config), marcos.type_names(config), marcos.people_names(config)
    people = {person_of(r) for r in rows}
    kinds = {str(r["workItemType"]) for r in rows if r.get("workItemType") and (epics_are_rows or r.get("level") != "epic")}
    kinds |= set(labels) - {"epic"}
    owners = named(set(names) | people - {None}, names)
    return {
        "project": projetos.listing(verb, ctx),
        "team": named(set(teams) | {str(r["team"]) for r in rows if r.get("team")}, teams),
        "owner": [*owners, {"id": NOBODY, "name": tr("Sem responsável")}] if owners and None in people else owners,
        "type": named(kinds, {k: marcos.type_label(labels, k) or k for k in kinds}),
        "epic": [{"id": str(r["id"]), "name": str(r.get("title") or "")} for r in rows
                 if r.get("level") == "epic" and r.get("phase", "plans") == "plans"],
        "milestone": [{"id": m["id"], "name": m["name"]} for m in milestones.list],
        "tag": named({t for r in rows for t in tags_of(r)}, {}),
        **({} if milestones.whole and read_whole(partial(verb, ctx), *READS, *also) else {"unread": True}),
    }


def holds(offers: Mapping[str, Any], name: str, value: str) -> bool:
    return any(value == o["id"] for o in offers[name])


def taken(query: Mapping[str, str], offers: Mapping[str, Any]) -> dict[str, str]:
    """The value of each filter of `query` in force, "" for the others: the one `offers` holds, or any while `offers` is
    `unread`. The same test as `applied` of `js/filters.js`."""
    return {name: query[name] if query.get(name) and (offers.get("unread") or holds(offers, name, query[name])) else ""
            for name in offers if name != "unread"}


def epics_of(spec: str, composites: Mapping[str, list[dict]], rows: Mapping[str, dict]) -> list[str]:
    """The epics that hold `spec`, themselves or through a feature it did not move out of."""
    found = set()
    for c in composites.get(spec) or ():
        holder = str(c["epic"])
        if c["level"] == "epic":
            found.add(holder)
        elif c["level"] == "feature" and not moved(spec, holder, composites, rows):
            found |= {str(e["epic"]) for e in composites.get(holder) or () if e["level"] == "epic"}
    return sorted(found)
