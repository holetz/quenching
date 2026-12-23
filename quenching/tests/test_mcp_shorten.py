"""The MCP surface's shorter answers (spec 2766): what is cut is said, and the rest has one call."""
import pathlib
import sys

try:
    import _paths  # noqa: F401  — must precede the `quenching` import
except ModuleNotFoundError:
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    import _paths  # noqa: F401
from quenching.mcp import shorten


def _doc(**sizes):
    return "---\nt: 1\n---\n\n# T\n" + "".join(f"\n## {h.replace('_', ' ')}\n\n{'x' * n}\n"
                                               for h, n in sizes.items())


def test_one_heading_answers_its_body_once():
    row = {"heading": "Design", "state": "filled", "body": "b"}
    out = shorten.one_section({"ok": True, **row, "sections": [row]})
    assert out["sections"] == [row] and "body" not in out
    two = {"ok": True, "sections": [row, row]}
    assert shorten.one_section(two) == two


def test_a_small_document_is_left_whole():
    payload = {"ok": True, "id": 1, "document": _doc(Problem=100, Outcome=5000)}
    assert shorten.document(payload, None) == payload


def test_a_large_document_drops_whole_sections_and_names_the_rest():
    text = _doc(Problem=3000, Tasks=8000, Discoveries=2000, Outcome=2000)
    out = shorten.document({"ok": True, "id": 7, "document": text}, "/w")
    assert out["truncated"] and out["chars"] == len(text) and out["kept"] == len(out["document"])
    assert [o["heading"] for o in out["omitted"]] == ["Discoveries", "Outcome"]
    assert "x" * 8000 in out["document"] and "x" * 3000 in out["document"]
    assert out["rest"] == ('specs_read(verb="section", spec=7, '
                           'headings=["Discoveries", "Outcome"], root="/w")')


def test_a_heading_inside_a_fence_opens_no_section():
    text = f"# T\n\n## Problem\n\n```\n## Outcome\n```\n{'x' * 11000}\n"
    payload = {"ok": True, "id": 1, "document": text}
    assert shorten.document(payload, None) == payload


def _patch(path, size):
    return f"diff --git a/{path} b/{path}\n" + "+" * size + "\n"


def test_a_large_diff_is_cut_between_files_and_names_the_rest():
    text = _patch("a.py", 9000) + _patch("lock.json", 40000) + _patch("b.py", 9000)
    out = shorten.diff("history_diff", {"revs": ["x", "y"]}, {"ok": True, "output": text})
    assert out["output"] == _patch("a.py", 9000) + _patch("b.py", 9000)
    assert out["omitted_files"] == 1 and out["chars"] == len(text)
    assert out["rest"] == 'git_read(verb="history_diff", revs=["x", "y"], path=["lock.json"])'


def test_the_rest_call_and_a_quoted_name_are_not_cut():
    payload = {"ok": True, "output": _patch("lock.json", 40000)}
    assert shorten.diff("history_diff", {"path": ["lock.json"]}, payload) == payload
    quoted = {"ok": True, "output": 'diff --git "a/\\303" "b/\\303"\n' + "+" * 40000}
    assert shorten.diff("history_diff", {"revs": ["x"]}, quoted) == quoted
