"""`session digest` copies no transcript text past `--max-quote`, in any field.

The transcript is synthetic: each free-text field carries its own tag and a long run of `q`."""
import contextlib
import io
import json
import pathlib
import tempfile
import unittest

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.session.commands.cli import build_parser
from quenching.session.parse import read_session

LIMIT = 60
# The tool's own text, not copied from the transcript: where the transcript is and how it was found.
OWN = ("transcript", "resolvedBy")


def long(tag):
    return tag + "q" * 400


def assistant(uuid, attributed, *tool_uses, **extra):
    return {"type": "assistant", "uuid": uuid, "timestamp": long("when"), "attributionSkill": attributed,
            "message": {"content": [{"type": "tool_use", "name": n, "input": i} for n, i in tool_uses]},
            **extra}


def turn(uuid, text):
    return {"type": "user", "uuid": uuid, "timestamp": long("when"), "message": {"content": text}}


read = ("Read", {"file_path": long("/file"), "offset": long("offset"), "limit": long("lim")})
shell = ("Bash", {"command": long("echo ")})
caller = long("caller")

RECORDS = [
    turn("u0", long("unassigned")),
    {"type": "system", "uuid": "s0", "sessionId": long("sid"), "cwd": long("/cwd"),
     "gitBranch": long("branch"), "version": long("version")},
    turn("u1", f"<command-name>/{caller}</command-name>\n<command-args>{long('typed')}</command-args>"),
    assistant("a1", caller, read, read, shell, shell, (long("Tool"), {}),
              ("Bash", {"command": f"cq {long('pillar')} {long('verb')}"}),
              ("mcp__quenching__git_read", {"verb": long("mcpverb")}),
              attributionPlugin=long("plugin")),
    turn("u2", long("interjection")),
    assistant("a2", caller, ("Skill", {"skill": long("callee"), "args": long("skillargs")})),
    assistant("a3", long("callee"), ("Glob", {})),
]

TAGS = ("unassigned", "sid", "/cwd", "branch", "version", "when", "caller", "typed", "/file",
        "offset", "echo ", "Tool", "mcpverb", "plugin", "interjection", "callee",
        "skillargs")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


class Digest(unittest.TestCase):

    def run_digest(self, records, *flags):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "t.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
            args = build_parser().parse_args(["digest", str(path), *flags])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = args.func(args)
            self.parsed = read_session(path)
        return code, out.getvalue()

    def test_no_string_of_the_payload_passes_the_limit(self):
        _, out = self.run_digest(RECORDS, "--json", "--max-quote", str(LIMIT))
        payload = json.loads(out)
        found = list(strings({k: v for k, v in payload.items() if k not in OWN + ("anomalies",)}))
        found += [a["code"] for a in payload["anomalies"]]
        self.assertEqual([s for s in found if len(s) > LIMIT + 1], [])
        self.assertTrue(payload["anomalies"])
        for anomaly in payload["anomalies"]:
            self.assertNotIn("q" * LIMIT, anomaly["message"])
        for tag in TAGS:
            self.assertTrue(any(tag in s for s in found), tag)

    def test_the_text_output_quotes_no_more_than_the_limit(self):
        _, out = self.run_digest(RECORDS, "--max-quote", str(LIMIT))
        self.assertIn("interjection", out)
        self.assertNotIn("q" * LIMIT, out)

    def test_an_unknown_command_names_the_others_clipped(self):
        code, out = self.run_digest(RECORDS, "--json", "--max-quote", str(LIMIT), "--command", "none")
        self.assertEqual(code, 2)
        self.assertNotIn("q" * LIMIT, out)

    def test_a_zero_limit_quotes_nothing(self):
        _, out = self.run_digest(RECORDS, "--json", "--max-quote", "0")
        payload = json.loads(out)
        self.assertEqual({c["quote"] for c in payload["unassignedCorrections"]}, {"…"})

    def test_invocations_follow_the_cap_and_the_parser_keeps_the_whole_value(self):
        records = [turn(f"u{i}", f"<command-name>/demo</command-name>\n"
                                 f"<command-args>{long('typed')}</command-args>") for i in range(5)]
        _, out = self.run_digest(records, "--json", "--cap", "2")
        command = json.loads(out)["commands"][0]
        self.assertEqual(len(command["invocations"]), 2)
        self.assertEqual(command["truncated"]["invocations"], 3)
        self.assertEqual(self.parsed["commands"][0]["invocations"][4]["args"], long("typed"))


if __name__ == "__main__":
    unittest.main()
