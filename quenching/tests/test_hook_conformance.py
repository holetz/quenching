"""The shared conformance corpus: every case of `fixtures/hooks/cases.json` (an input event and the
`rules.json` it runs under, the files it finds already written, then the expected decision) runs through the Python hook body. The
TypeScript engine runs the same file, so the two cannot diverge."""

import importlib.util
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

from _hook_rules import install, rules

TESTS = pathlib.Path(__file__).resolve().parent
HOOKS = TESTS.parent / "assets" / "hooks"
CORPUS = TESTS / "fixtures" / "hooks" / "cases.json"
DECISIONS = ("allow", "warn", "deny")
OPT_OUTS = {name: "" for name in (*rules.CONSTANTS["optOuts"], rules.CONSTANTS["releaseExempt"])}


def load(name: str):
    spec = importlib.util.spec_from_file_location("corpus_" + name.replace("-", "_"),
                                                  HOOKS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def of_output(out: dict) -> tuple[str, str]:
    """The decision of a PreToolUse body's answer and the text it carries."""
    inner = out.get("hookSpecificOutput") or {}
    if inner.get("permissionDecision") == "deny":
        return "deny", inner.get("permissionDecisionReason", "")
    if out.get("systemMessage"):
        return "warn", out["systemMessage"]
    if inner.get("additionalContext"):
        return "warn", inner["additionalContext"]
    return "allow", ""


def of_refusals(found: list[str]) -> tuple[str, str]:
    return ("deny", " ".join(found)) if found else ("allow", "")


def run(case: dict, root: pathlib.Path) -> tuple[str, str]:
    event, body = json.loads(json.dumps(case["event"]).replace("$ROOT", str(root))), case["body"]
    if body == "commit-msg":
        return of_refusals(load(body).judge(str(root), event["message"]))
    if body == "protect-branches":
        return of_refusals(load(body).judge(str(root), event["mode"], event.get("lines", "")))
    return of_output(load(body).decide(json.dumps(event)))


class Corpus(unittest.TestCase):
    def test_the_corpus_is_well_formed(self):
        document = json.loads(CORPUS.read_text(encoding="utf-8"))
        self.assertEqual(1, document["version"])
        names = [case["name"] for case in document["cases"]]
        self.assertEqual(len(names), len(set(names)))
        for case in document["cases"]:
            with self.subTest(case=case["name"]):
                self.assertIn(case["expect"]["decision"], DECISIONS)
                self.assertTrue((HOOKS / f"{case['body']}.py").is_file())

    def test_every_case_decides_as_expected(self):
        cases = json.loads(CORPUS.read_text(encoding="utf-8"))["cases"]
        for case in cases:
            with self.subTest(case=case["name"]):
                with tempfile.TemporaryDirectory() as tmp:
                    root = pathlib.Path(tmp)
                    env = {key: value.replace("$ROOT", str(root))
                           for key, value in case.get("env", {}).items()}
                    (root / ".git").mkdir()
                    (root / ".git" / "HEAD").write_text(f"ref: refs/heads/{case['branch']}\n")
                    install(root, git=case.get("git"))
                    for rel, content in case.get("files", {}).items():
                        (root / rel).parent.mkdir(parents=True, exist_ok=True)
                        (root / rel).write_text(content, encoding="utf-8")
                    for rel in case.get("executable", []):
                        (root / rel).chmod(0o755)
                    with mock.patch.dict(os.environ, {**OPT_OUTS, **env}):
                        decision, text = run(case, root)
                expected = case["expect"]
                self.assertEqual(expected["decision"], decision, text)
                self.assertIn(expected.get("contains", ""), text)


if __name__ == "__main__":
    unittest.main()
