"""Human steps — the `step` element (`quenching.specs.elements`): work no agent builds and somebody
waits for (a definition from another area, an access, an acceptance, a decision).

A step is `{id, name, owner?, dependsOn?, opened?, due?, specs?, milestones?, projects?, proposed?, closed?, history?}`.
The link lives in the step alone, and one link at least is required: a step nothing waits for is a
task of somebody's list, not of the store. `owner` follows it up inside the team; `dependsOn` is one
line naming the outside person or area it waits for; `opened` is the day it was created, absent from
a step written before it was stored. Its state is derived, never stored: `closed` holds
`{outcome, by, date, result}` whole, so two writers never mix two closings, and `proposed` marks one
an agent wrote and no person confirmed. A proposed step holds like an open one.

Every function here is pure: the verbs read and write."""
from __future__ import annotations

from datetime import date

from quenching.specs.okrs import writable
from quenching.specs.parse.epics import local_members, reach
from quenching.specs.parse.fields import has_email, scalar_break
from quenching.specs.projects import links

STATES = ("proposed", "open", "done", "dropped")
HOLDING = ("proposed", "open")
LINKS = ("specs", "milestones", "projects")
# How a step is named where the ids of specs are too: a schedule node, a critical path.
NODE = "step:"
MAX_RESULT = 300
MAX_DEPENDS_ON = 120


def state_of(item: dict) -> str:
    closed = item.get("closed")
    if isinstance(closed, dict):
        return "dropped" if closed.get("outcome") == "dropped" else "done"
    return "proposed" if item.get("proposed") else "open"


def with_state(items: list[dict]) -> list[dict]:
    return [{**item, "state": state_of(item)} for item in items]


def day_of(item: dict, key: str) -> str | None:
    try:
        return date.fromisoformat(str(item.get(key))).isoformat()
    except ValueError:
        return None


def due_of(item: dict) -> str | None:
    return day_of(item, "due")


def line_problem(value, limit: int | None = None) -> str | None:
    """Why `value` is no public line of text, or None."""
    if not isinstance(value, str) or not writable(value):
        return "is text"
    if scalar_break(value):
        return "takes one line"
    if has_email(value):
        return "takes no e-mail"
    if limit and len(value) > limit:
        return f"takes at most {limit} characters"
    return None


def problems(item: dict) -> tuple[list[str], list[str]]:
    """`(missing, wrong)` of one step."""
    missing = [] if item.get("name") else ["name"]
    wrong = [f"`{key}` {why}" for key in ("name", "owner")
             if item.get(key) is not None and (why := line_problem(item[key]))]
    if item.get("dependsOn") is not None and (why := line_problem(item["dependsOn"], MAX_DEPENDS_ON)):
        wrong.append(f"`dependsOn` {why}")
    if item.get("due") is not None and due_of(item) is None:
        wrong.append("`due` is a day, YYYY-MM-DD")
    wrong += [f"`{key}` is a list of ids" for key in LINKS
              if item.get(key) is not None and not isinstance(item[key], list)]
    if not any(links(item, key) for key in LINKS):
        wrong.append("a step names what waits for it: a spec, a milestone or a project")
    closed = item.get("closed")
    if closed is not None and not isinstance(closed, dict):
        wrong.append("`closed` is an object")
    elif closed and (why := line_problem(closed.get("result"), MAX_RESULT)):
        wrong.append(f"the result {why}")
    return missing, wrong


def brief(item: dict) -> dict:
    """One step as a spec, a milestone or a project shows it."""
    closed = item["closed"] if isinstance(item.get("closed"), dict) else {}
    said_of = {"dependsOn": item.get("dependsOn"), "opened": day_of(item, "opened")}
    return {"id": item["id"], "name": str(item.get("name") or item["id"]), "state": state_of(item),
            "owner": item.get("owner") or None, "due": due_of(item),
            **{key: value for key, value in said_of.items() if value},
            **({k: closed.get(k) for k in ("by", "date", "result")} if closed else {})}


def said(row: dict) -> str:
    """One `brief` row in one line, for a refusal or a list."""
    return (f"{row['name']} (step {row['id']}, "
            f"{'waits for ' + str(row['owner']) if row['owner'] else 'no owner'}"
            f"{', depends on ' + str(row['dependsOn']) if row.get('dependsOn') else ''}"
            f"{', due ' + row['due'] if row['due'] else ''}"
            f"{', proposed' if row['state'] == 'proposed' else ''})")


def by_spec(items: list[dict], read) -> dict[str, list[dict]]:
    """`{spec id: the steps it waits for or waited for}`, in the order of `items`."""
    found: dict[str, list[dict]] = {}
    for item in items:
        for spec in reach(links(item, "specs"), read):
            found.setdefault(spec, []).append(item)
    return found


def holding(items: list[dict]) -> list[dict]:
    """The steps nobody has closed: what waits for one of them does not start."""
    return [item for item in items if state_of(item) in HOLDING]


def nodes(items: list[dict]) -> dict[str, dict]:
    """The steps as documents `parse.deps.schedule` reads, by node id: an open one ends on its due,
    a done one on the day it was closed, and a dropped one, as a dropped spec, fixes no date."""
    out = {}
    for item in items:
        row = brief(item)
        day = {"end": row.get("date")} if row["state"] == "done" else {}
        out[NODE + item["id"]] = {
            "phase": "plans" if row["state"] in HOLDING else "archive", "step": row,
            "frontmatter": {"title": row["name"], "target": row["due"], **day,
                            "outcome": "done" if row["state"] == "done" else "abandoned"}}
    return out


def held_specs(item: dict, read) -> set[str]:
    """The specs a step holds, in a milestone and in an epic alike: each one it names and, under a
    composite, only what is still open. An archived spec is over, and so is a composite whose listed
    members all are. `read(ids)` gives `{id: info}`."""
    named = links(item, "specs")
    held, seen = set(named), {}

    def still_open(ident: str, info: dict | None) -> bool:
        if ident not in seen:
            seen[ident] = False      # a composition that lists itself ends here
            members = local_members(info) if info else []
            found = {str(i["id"]): i for i in (read(members) if members else {}).values() if i}
            below = [still_open(m, found.get(m)) for m in members]
            seen[ident] = bool(info) and info.get("phase") != "archive" and (any(below) or not members)
            if seen[ident]:
                held.add(ident)
        return seen[ident]

    for info in (read(named) if named else {}).values():
        if info:
            still_open(str(info["id"]), info)
    return held


def of_scope(items: list[dict], read, specs, milestones=(), projects=()) -> list[dict]:
    """The steps of a milestone or a project: linked to it, to one of its milestones or to a spec
    of its scope, itself or through a composite. A step that holds is judged by what is still open
    (`held_specs`); a closed one keeps every spec its link reaches, so its result stays listed."""
    wanted = {"specs": set(specs), "milestones": set(milestones), "projects": set(projects)}

    def reached(item: dict) -> set[str]:
        return held_specs(item, read) if state_of(item) in HOLDING else reach(links(item, "specs"), read)

    return [item for item in items
            if wanted["specs"] & reached(item)
            or any(wanted[key].intersection(links(item, key)) for key in ("milestones", "projects"))]


def issues(items: list[dict], unreadable: list[str], specs, milestones, projects) -> list[dict]:
    """What `doctor` says of the steps: `{code, message, id}` rows. The last three are the ids the
    store knows; None for a kind that could not be read."""
    out = [{"code": "sp-element-unreadable", "id": ident,
            "message": f"the element of step `{ident}` on the store branch is no JSON object and "
                       "is not read, so it holds nothing"} for ident in unreadable]
    known = {"specs": specs, "milestones": milestones, "projects": projects}
    for item in items:
        missing, wrong = problems(item)
        if missing or wrong:
            parts = [f"missing {', '.join(f'`{m}`' for m in missing)}"] if missing else []
            out.append({"code": "sp-step-invalid", "id": item["id"],
                        "message": f"step `{item['id']}`: {'; '.join(parts + wrong)}"})
        gone = [f"{key[:-1]} {i}" for key in LINKS if known[key] is not None
                for i in links(item, key) if i not in known[key]]
        if gone and state_of(item) in HOLDING:
            out.append({"code": "sp-step-unknown-link", "id": item["id"],
                        "message": f"step `{item['id']}` names what the store does not hold: "
                                   f"{', '.join(gone)}"})
    return out
