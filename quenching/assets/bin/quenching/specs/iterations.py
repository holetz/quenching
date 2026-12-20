"""The store's milestones, and the plan of a spec: which milestone it delivers.

`specs.milestones` is a list in the branch store's `quenching.json` (or in `.agents/quenching.json`,
like every specs-axis key). A milestone is `{id, name?, due?, team?, handles?: {github}}` — a fixed
delivery date. Dates are `YYYY-MM-DD` days; no hours.

Iterations (sprints) left quenching with spec 2613: a `specs.iterations` list or an `iteration:`
frontmatter key that remains is ignored, never refused, and `cq specs doctor` warns
`sp-iterations-removed` (`iterations_leftover`). A spec references a milestone by its `milestone`
frontmatter key. Every state here is derived at read time against a given day (UTC by default):
nothing is written back.

`read_milestones` never refuses: what is malformed is dropped or kept and reported as an issue,
and `cq specs doctor` decides what each is worth."""
from __future__ import annotations

import datetime as _dt
import re

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def today() -> str:
    """The UTC day every state is derived against unless the caller names one."""
    return _dt.datetime.now(_dt.timezone.utc).date().isoformat()


def _issue(code: str, key: str, message: str, **extra) -> dict:
    return {"code": code, "message": message, "key": key, **extra}


def _text(value) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _day(value) -> str | None:
    """`value` as a valid `YYYY-MM-DD` day, else None."""
    text = _text(value)
    if not text or not _DAY.match(text):
        return None
    try:
        _dt.date.fromisoformat(text)
    except ValueError:
        return None
    return text


def _entries(raw, key: str, kind: str, issues: list[dict], team_ids: set[str]) -> list[dict]:
    """The objects of one list key carrying a non-blank `id`, the first of each id, with `team`
    normalised and an unknown team kept and reported."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        issues.append(_issue(f"sp-{kind}-malformed", key, f"`{key}` must be a list of objects"))
        return []
    kept: list[dict] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, dict) or not _text(entry.get("id")):
            issues.append(_issue(f"sp-{kind}-malformed", key,
                                 f"`{key}[{index}]` needs a non-empty `id`", index=index))
            continue
        ident = entry["id"].strip()
        if ident in seen:
            issues.append(_issue(f"sp-{kind}-duplicate-id", key, f"`{key}` declares `{ident}` "
                                 f"more than once; the first one is read", id=ident))
            continue
        seen.add(ident)
        item = {**entry, "id": ident, "team": _text(entry.get("team"))}
        if item["team"] and item["team"] not in team_ids:
            issues.append(_issue(f"sp-{kind}-unknown-team", key, f"{kind} `{ident}` names team "
                                 f"`{item['team']}`, which is no team of the directory",
                                 id=ident, team=item["team"]))
        kept.append(item)
    return kept


def read_milestones(values: dict, teams: list[dict]) -> tuple[list[dict], list[dict]]:
    """`(milestones, issues)`; a `due` that is no `YYYY-MM-DD` day is dropped and reported."""
    issues: list[dict] = []
    items = _entries(values.get("milestones"), "milestones", "milestone", issues,
                     {t["id"] for t in teams})
    for item in items:
        due = _day(item.get("due"))
        if item.get("due") not in (None, "") and not due:
            issues.append(_issue("sp-milestone-bad-date", "milestones",
                                 f"milestone `{item['id']}`: due is no YYYY-MM-DD day",
                                 id=item["id"]))
        item["due"] = due
    return items, issues


def milestone_state(item: dict, day: str | None = None) -> str:
    """`undated`, `open` (until `due`, inclusive) or `past` on `day`."""
    day = day or today()
    if not item.get("due"):
        return "undated"
    return "past" if day > item["due"] else "open"


def spec_plan(info: dict, cfg: dict, day: str | None = None) -> dict:
    """The spec's plan: `{milestone, milestoneDue}`. A key naming nothing the config declares
    keeps its id and leaves the due null. `milestoneDue` is where a `due` (spec 758) may come
    from. `day` is kept for the callers' signature; a milestone's due needs none."""
    fm = info.get("frontmatter") or {}
    ms_id = _text(fm.get("milestone"))
    ms = next((m for m in cfg.get("milestones") or [] if m["id"] == ms_id), None)
    return {"milestone": ms_id, "milestoneDue": ms["due"] if ms else None}


def plan_matches(plan: dict, *, milestone: str | None = None) -> bool:
    """The one filter rule `list` and the MCP share: `milestone` compares the stored id."""
    return milestone is None or plan["milestone"] == milestone


def iterations_leftover(values: dict) -> bool:
    """Whether the merged specs-axis values still declare `specs.iterations` (spec 2613)."""
    return values.get("iterations") is not None


def _handles(items: list[dict], provider: str) -> dict:
    return {i["id"]: (i.get("handles") or {}).get(provider)
            for i in items if isinstance(i.get("handles"), dict)}


def github_milestone_numbers(milestones: list[dict]) -> dict[str, int]:
    """`{milestone id: GitHub milestone number}` for the milestones declaring a positive
    integer `handles.github`; anything else maps to nothing rather than to a guess."""
    return {k: v for k, v in _handles(milestones, "github").items()
            if isinstance(v, int) and not isinstance(v, bool) and v > 0}


def native_milestone(fm: dict, numbers: dict[str, int]) -> int | None:
    """The GitHub milestone number the spec's `milestone` maps to, or None."""
    return numbers.get(_text(fm.get("milestone")) or "")
