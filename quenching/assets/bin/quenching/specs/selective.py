"""Read the test-cost keys of `specs.release` (spec 2697), or refuse a shape the gate cannot run.

`specs.release.testCost` declares the target's estimator (and, optionally, the reader of the
actual cost) that `cq specs test-cost` runs before a release; `specs.release.testIndex` is the
path, with `{id}`, of one spec's test index in the target's repository. Both are `project` keys:
the commands run code of the target, so they are read from the repository document alone and
never from the user or local layer. `specs.release.window` (spec 2698) declares what the target does
around the release window: the flow announces both commands and nothing here runs them. The other
keys of the same block belong to sibling specs and are left to their own readers.

Molded on `proof/config.py:_cost`: every value of the wrong shape and every unknown sub-key of
`testCost` is a refusal (`sp-selective-config-invalid`, exit 2), so a typo never reads back as an
honest declaration.
"""
from __future__ import annotations

import re
from typing import Any

from quenching.common.config import CONFIG_FILE, repository_document

CODE_INVALID = "sp-selective-config-invalid"
TEST_COST_KEYS = ("threshold", "currency", "estimate", "actual", "timeoutSeconds")
WINDOW_KEYS = ("open", "close")
DEFAULT_TIMEOUT_SECONDS = 600
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _refusal(message: str) -> tuple[None, dict]:
    return None, {"code": CODE_INVALID, "exit": 2, "config": CONFIG_FILE, "message": message}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _command(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def resolve_test_cost(raw: Any) -> tuple[dict | None, dict]:
    """`(testCost, {})` resolved with its defaults, `(None, {})` when undeclared, else a refusal."""
    if raw is None:
        return None, {}
    if not isinstance(raw, dict):
        return _refusal("`specs.release.testCost` must be an object when declared")
    unknown = sorted(set(raw) - set(TEST_COST_KEYS))
    if unknown:
        return _refusal(f"`specs.release.testCost.{unknown[0]}` is not a key of the test-cost "
                        f"contract ({', '.join(TEST_COST_KEYS)})")
    threshold = raw.get("threshold")
    if not _number(threshold) or threshold < 0:
        return _refusal("`specs.release.testCost.threshold` must be a number ≥ 0")
    currency = raw.get("currency")
    if not isinstance(currency, str) or not _CURRENCY.match(currency):
        return _refusal("`specs.release.testCost.currency` must be a 3-letter code (`BRL`)")
    if not _command(raw.get("estimate")):
        return _refusal("`specs.release.testCost.estimate` must be a non-empty command")
    actual = raw.get("actual")
    if actual is not None and not _command(actual):
        return _refusal("`specs.release.testCost.actual` must be a non-empty command when "
                        "declared")
    timeout = raw.get("timeoutSeconds", DEFAULT_TIMEOUT_SECONDS)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or timeout < 1:
        return _refusal("`specs.release.testCost.timeoutSeconds` must be an integer ≥ 1")
    return {"threshold": threshold, "currency": currency, "estimate": raw["estimate"].strip(),
            "actual": actual.strip() if actual is not None else None,
            "timeoutSeconds": timeout}, {}


def resolve_test_index(raw: Any) -> tuple[str | None, dict]:
    """`(pattern, {})` for a path carrying `{id}`, `(None, {})` when undeclared, else a refusal."""
    if raw is None:
        return None, {}
    if not isinstance(raw, str) or "{id}" not in raw or not raw.strip():
        return _refusal("`specs.release.testIndex` must be a repository-relative path carrying "
                        "`{id}`")
    return raw.strip(), {}


def resolve_window(raw: Any) -> tuple[dict | None, dict]:
    """`({open, close}, {})` with None for an undeclared command, `(None, {})` when the block is
    undeclared, else a refusal."""
    if raw is None:
        return None, {}
    if not isinstance(raw, dict):
        return _refusal("`specs.release.window` must be an object when declared")
    unknown = sorted(set(raw) - set(WINDOW_KEYS))
    if unknown:
        return _refusal(f"`specs.release.window.{unknown[0]}` is not a key of the window "
                        f"({', '.join(WINDOW_KEYS)})")
    for key, value in raw.items():
        if not _command(value):
            return _refusal(f"`specs.release.window.{key}` must be a non-empty command")
    return {key: raw[key].strip() if key in raw else None for key in WINDOW_KEYS}, {}


def _release_block(root: str) -> tuple[dict | None, dict]:
    document, _info, refusal = repository_document(root)
    if refusal:
        return None, refusal
    specs = (document or {}).get("specs")
    block = specs.get("release") if isinstance(specs, dict) else None
    if block is not None and not isinstance(block, dict):
        return _refusal("`specs.release` must be an object when declared")
    return block or {}, {}


def load_release_window(root: str) -> tuple[dict | None, dict]:
    """The commands to announce, `{open, close}`, of the repository document, or a refusal."""
    block, error = _release_block(root)
    return (None, error) if error else resolve_window(block.get("window"))


def load_release_test_config(root: str) -> tuple[dict | None, dict]:
    """The resolved `{testCost, testIndex}` of the repository document, or a refusal."""
    block, error = _release_block(root)
    if error:
        return None, error
    test_cost, error = resolve_test_cost(block.get("testCost"))
    if error:
        return None, error
    test_index, error = resolve_test_index(block.get("testIndex"))
    if error:
        return None, error
    return {"testCost": test_cost, "testIndex": test_index}, {}
