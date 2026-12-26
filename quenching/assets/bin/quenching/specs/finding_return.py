"""What leaves when a finding about quenching is returned to quenching's own store, which is public.

Seven closed values leave and never a sentence somebody wrote: `values_of` takes them out of the
finding, and `build` makes the new file from them alone, checking each again, because the finding may
come from a hand edit or from another version of `cq`. `cleared` is the leak gate of the repository
the finding was seen in. A value that fails leaves the finding where it is (`Stays`)."""
from __future__ import annotations

import re
from datetime import date, datetime, timezone

from quenching.common.leak import guard_text
from quenching.specs import elements
from quenching.specs.findings import _CODE, _STEP, ABOUT_FLOWS, DEFECTS, SEVERITIES

STAGE = "return"
_ID = re.compile(r"([0-9]{4})([0-9]{2})([0-9]{2})-[0-9a-f]{8}")
_VERSION = re.compile(r"[0-9]{1,3}(?:\.[0-9]{1,3}){2}")
_SAID = {
    "wrong-refusal": "quenching refuses what it should accept",
    "missing-refusal": "quenching accepts what it should refuse",
    "crash": "quenching stops with an error of its own",
    "wrong-result": "quenching gives a wrong result",
    "contradictory-text": "two instructions of quenching contradict each other",
    "missing-instruction": "quenching lacks an instruction",
    "needless-cost": "quenching spends more than the work needs",
    "other": "quenching does something else that it should not",
}


class Stays(Exception):
    """The finding is not returned: the `field` that failed and why, never its value."""

    def __init__(self, field: str, why: str) -> None:
        super().__init__(f"`{field}` {why}")
        self.field = field


def values_of(finding: dict) -> dict:
    """The seven values of a finding that may leave, unchecked."""
    about = finding["about"]
    return {"id": finding["id"], "severity": finding["severity"],
            **{key: about.get(key) for key in ("flow", "step", "code", "defect", "version")}}


def says_nothing(values: dict) -> bool:
    """Whether the values alone would tell quenching nothing to act on."""
    return values["defect"] == "other" or not (values["code"] or values["step"])


def _dated(ident: str) -> bool:
    found = _ID.fullmatch(ident)
    try:
        return found is not None and bool(date(*map(int, found.groups())))
    except ValueError:                          # a day no calendar has
        return False


def _check(values: dict, known_code) -> None:
    def flow(value: str) -> bool:
        pillar, _, name = value.partition("/")
        return name in ABOUT_FLOWS.get(pillar, ())

    rules = {"id": (_dated, "is not a day and 8 hex digits"),
             "severity": (SEVERITIES.__contains__, "is no severity"),
             "flow": (flow, "is no flow of this version of quenching"),
             "step": (_STEP.fullmatch, "is not the number of a step"),
             "code": (_CODE.fullmatch, "is no refusal code"),
             "defect": (DEFECTS.__contains__, "is no kind of defect"),
             "version": (_VERSION.fullmatch, "is not `X.Y.Z`")}
    for field, (fits, why) in rules.items():
        value = values[field]
        if value is None and field in ("step", "code"):
            continue
        if not (isinstance(value, str) and fits(value)):
            raise Stays(field, why)
    if values["code"] is not None and not known_code(values["code"]):
        raise Stays("code", "is no refusal code of this version of quenching: the defect may be gone")


def build(values: dict, moment: datetime, known_code) -> dict:
    """The finding quenching gets, from `values_of` alone, or `Stays`. `moment` is when it is
    returned, of which only the UTC day leaves; `known_code(code)` tells whether the payload has
    that refusal code."""
    _check(values, known_code)
    flow, step, code = values["flow"], values["step"], values["code"]
    at = f"{moment.astimezone(timezone.utc):%Y-%m-%d}T00:00:00Z"
    place = flow + (f" at step {step}" if step else "")
    return {
        "id": values["id"],
        "title": f"{values['defect']} in {place}" + (f" with {code}" if code else ""),
        "severity": values["severity"],
        "effect": f"{_SAID[values['defect']]}, for whoever runs {flow} in version "
                  f"{values['version']}",
        "recommendation": "Reproduce it from these values and correct it; the text of the finding "
                          "stayed in the store where it was seen, under the same id",
        "source": {"stage": STAGE, "spec": None, "commit": None, "key": None},
        "about": {"flow": flow, **({"step": step} if step else {}),
                  **({"code": code} if code else {}), "defect": values["defect"],
                  "version": values["version"]},
        "status": {"state": "open", "at": at, "by": None, "agent": False},
        "history": [],
    }


def cleared(item: dict, root: str) -> str:
    """The file of a built finding, once the leak gate of the repository at `root` gave it back
    unchanged; `Stays` otherwise. A denylist that cannot be applied raises `DenylistRefused`, which
    keeps every finding in place and not this one alone."""
    text = elements.render(item)
    clean, found = guard_text(text, root)
    if found or clean != text:
        raise Stays("text", "matches the leak gate of this repository"
                    + (f" ([{found[0].label}])" if found else ""))
    return text
