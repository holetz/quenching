"""Objectives and key results — the `okr` element (`quenching.specs.elements`).

An objective is `{id, name, period?: {start?, end?}, owner?, state, text?, keyResults?,
history?}`. A key result says what it expects from a spec that contributes to it: a `measure` (a
number, in a fixed unit) or a `participation` (the link alone). `when` says when a spec counts and
`how` how to measure it: both are instructions read by the agent that concludes a spec.

`specs.okrs` is the list a store that holds no elements carries (what a migration to a tracker
leaves in the configuration); on the git store the two are read as one, the element winning by id.

Every function here is pure: the verbs read and write."""
from __future__ import annotations

import math
import re

from quenching.specs.elements import shadowed, unite, valid_id
from quenching.specs.iterations import _day

STATES = ("active", "closed")
KINDS = ("measure", "participation")
DIRECTIONS = ("up", "down")
COMBINE = ("sum", "average", "latest")
RESULT_FIELDS = ("id", "name", "kind", "unit", "direction", "baseline", "target", "combine",
                 "when", "how")
# What only a measure has; a participation counts specs.
MEASURE_ONLY = ("unit", "direction", "baseline", "combine", "how")
NEEDED = {"measure": ("name", "when", "unit", "direction", "combine"),
          "participation": ("name", "when")}
MAX_UNIT = 40
_EMAIL = re.compile(r"[^\s@<>]+@[^\s@<>]+\.")


def _number(value) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:                # an integer no float holds
        return False


def writable(value: str) -> bool:
    """Whether a file can hold the text: JSON admits a lone surrogate, UTF-8 does not."""
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return True


def printable(value) -> str:
    """`value` as text a message can carry."""
    return str(value).encode("utf-8", "backslashreplace").decode("utf-8")


def results_of(item: dict) -> list[dict]:
    """The key results of an objective that are objects; `issues` names the rest."""
    results = item.get("keyResults")
    return [r for r in results if isinstance(r, dict)] if isinstance(results, list) else []


def _text_problem(key: str, value) -> str | None:
    """What is wrong with the value of one text field, or None; a field left out is fine."""
    if value is None:
        return None
    if not isinstance(value, str):
        return f"`{key}` is text"
    if not writable(value):
        return f"`{key}` holds a lone surrogate, which is no text"
    return f"`{key}` takes no e-mail" if has_email(value) else None


def has_email(value) -> bool:
    return isinstance(value, str) and bool(_EMAIL.search(value))


def apply_result(results, patch: dict) -> list[dict]:
    """`results` with `patch` applied to the key result of its id, or appended: a field given
    replaces that field, null or a blank string clears it, the rest stays."""
    results = list(results or [])
    index = next((i for i, r in enumerate(results)
                  if isinstance(r, dict) and r.get("id") == patch.get("id")), None)
    merged = dict(results[index]) if index is not None else {}
    for key, value in patch.items():
        if isinstance(value, str):
            value = value.strip() or None
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    if index is None:
        results.append(merged)
    else:
        results[index] = merged
    return results


def result_problems(result) -> tuple[list[str], list[str]]:
    """`(missing, wrong)` of one key result: the fields it lacks and what is wrong in the rest."""
    if not isinstance(result, dict):
        return [], ["a key result is a JSON object"]
    missing: list[str] = []
    wrong = [f"`{printable(k)}` is no field of a key result ({', '.join(RESULT_FIELDS)})"
             for k in sorted(set(result) - set(RESULT_FIELDS))]
    if not isinstance(result.get("id"), str) or not valid_id(result["id"]):
        wrong.append("`id` is one word of letters, digits, `.`, `_` and `-`")
    kind = result.get("kind")
    if kind not in KINDS:
        missing.append("kind") if kind is None else \
            wrong.append(f"`kind` is one of {', '.join(KINDS)}")
    needed = NEEDED.get(kind) if isinstance(kind, str) else None
    missing += [k for k in needed or ("name", "when") if result.get(k) in (None, "")]
    wrong += filter(None, (_text_problem(k, result.get(k))
                           for k in ("name", "unit", "when", "how")))
    unit = result.get("unit")
    if isinstance(unit, str) and ("\n" in unit or len(unit) > MAX_UNIT):
        wrong.append(f"`unit` is one line of at most {MAX_UNIT} characters")
    if kind == "participation":
        wrong += [f"`{k}` does not apply to a participation" for k in MEASURE_ONLY
                  if result.get(k) is not None]
        target = result.get("target")
        if target is not None and not (_number(target) and isinstance(target, int)
                                       and target > 0):
            wrong.append("the `target` of a participation is a number of specs above zero")
        return missing, wrong
    for key, allowed in (("direction", DIRECTIONS), ("combine", COMBINE)):
        if result.get(key) not in (None, "", *allowed):
            wrong.append(f"`{key}` is one of {', '.join(allowed)}")
    wrong += [f"`{k}` is a number" for k in ("baseline", "target")
              if result.get(k) is not None and not _number(result[k])]
    return missing, wrong


def objective_problems(item: dict) -> tuple[list[str], list[str]]:
    """`(missing, wrong)` of the objective's own fields, its key results aside."""
    missing = [] if item.get("name") else ["name"]
    wrong: list[str] = []
    if item.get("state", "active") not in STATES:
        wrong.append(f"`state` is one of {', '.join(STATES)}")
    wrong += filter(None, (_text_problem(k, item.get(k)) for k in ("name", "owner", "text")))
    period = item.get("period")
    if period is None:
        return missing, wrong
    if not isinstance(period, dict):
        return missing, [*wrong, "`period` is `{start, end}`"]
    days = {k: _day(period.get(k)) for k in ("start", "end")}
    wrong += [f"`period.{k}` is no YYYY-MM-DD day" for k, day in days.items()
              if period.get(k) is not None and not day]
    if days["start"] and days["end"] and days["start"] > days["end"]:
        wrong.append("the period ends before it starts")
    return missing, wrong


def described(missing: list[str], wrong: list[str]) -> str:
    """The one sentence of a refusal or a finding: what is missing, then what is wrong."""
    said = [f"missing {', '.join(f'`{m}`' for m in missing)}"] if missing else []
    return "; ".join(said + wrong)


def _listed(entry) -> bool:
    return isinstance(entry, dict) and isinstance(entry.get("id"), str) and bool(entry["id"])


def with_elements(declared, held: list[dict]) -> list[dict]:
    """The objectives of the configured list and the store's elements as one list, each with its
    `state`; an entry that is no object with an id is left to `issues`."""
    entries, seen = [], set()
    for entry in declared if isinstance(declared, list) else []:
        if _listed(entry) and entry["id"].strip() not in seen:   # the first of an id is read
            seen.add(entry["id"].strip())
            entries.append(entry)
    return [{**o, "state": o.get("state") or "active"} for o in unite(entries, held)]


def issues(declared, held: list[dict], unreadable: list[str]) -> list[dict]:
    """What `doctor` says of the objectives: `{code, message, id}` rows."""
    out = [{"code": "sp-element-unreadable", "id": ident,
            "message": f"the element of objective `{ident}` on the store branch is no JSON "
                       "object and is not read"} for ident in unreadable]
    if declared is not None and not (isinstance(declared, list)
                                     and all(map(_listed, declared))):
        out.append({"code": "sp-okr-malformed", "id": None,
                    "message": "`specs.okrs` must be a list of objects with a text `id`"})
    ids = [e["id"].strip() for e in declared if _listed(e)] if isinstance(declared, list) else []
    out += [{"code": "sp-okr-duplicate-id", "id": ident,
             "message": f"`specs.okrs` declares `{ident}` more than once; the first one is read"}
            for ident in sorted({i for i in ids if ids.count(i) > 1})]
    out += [{"code": "sp-okr-both", "id": ident,
             "message": f"objective `{ident}` is an element of the store and also an entry of "
                        "`specs.okrs`; the element is read"}
            for ident in shadowed(declared, held)]
    for item in with_elements(declared, held):
        ident = item["id"]
        missing, wrong = objective_problems(item)
        if missing or wrong:
            out.append({"code": "sp-okr-invalid", "id": ident,
                        "message": f"objective `{ident}`: {described(missing, wrong)}"})
        results = item.get("keyResults")
        if results is not None and not isinstance(results, list):
            out.append({"code": "sp-okr-invalid", "id": ident,
                        "message": f"objective `{ident}`: `keyResults` is a list"})
            results = []
        for result in results or []:
            name = f"{ident}.{result.get('id') if isinstance(result, dict) else '?'}"
            missing, wrong = result_problems(result)
            if missing or wrong:
                out.append({"code": "sp-okr-invalid", "id": ident,
                            "message": f"key result `{name}`: {described(missing, wrong)}"})
            if isinstance(result, dict) and result.get("kind") == "measure" \
                    and not result.get("how"):
                out.append({"code": "sp-okr-measure-without-how", "id": ident,
                            "message": f"key result `{name}` is a measure with no `how`: the "
                                       "agent that concludes a spec has to guess how to "
                                       "measure it"})
    return out
