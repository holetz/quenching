"""Sections that meet the ready gate, for a fixture that stamps `approved` (spec 3238)."""
import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring

from quenching.specs.parse.sections import ready_gate

TASKS = "### 1. A\n\n- [ ] 1.1 Do it\n      files: a.txt\n      verify: true\n"


def headings(*skip: str) -> list[str]:
    return [h for h in ready_gate()["sections"] if h not in skip]


def markdown(*skip: str, **bodies: str) -> str:
    """The gate's sections but `skip`, each with a filler or the body `bodies` names."""
    bodies = {"Problem": "A problem.", "Tasks": TASKS, **bodies}   # neither may be `none`
    return "".join(f"## {h}\n\n{bodies.get(h, '- none — fixture')}\n\n" for h in headings(*skip))
