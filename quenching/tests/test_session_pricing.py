"""quenching's one price table: what `cq components session cost|cache --usd` price with, and the
refusal of an unusable table."""
import contextlib
import io
import json
import os
import pathlib
import tempfile
import unittest
from unittest import mock

import _paths  # noqa: F401  — must precede the `quenching` import; see its docstring
from quenching.session import pricing
from quenching.session.commands.cli import build_parser
from quenching.session.transcript import encode_cwd

# `--directory /p` resolves to the platform's absolute form (`C:\p` on Windows), and the project
# directory is that form encoded the way the harness spells it.
PROJECT = pathlib.Path("/p").resolve()

REPO = pathlib.Path(__file__).resolve().parents[2]


class TheTable(unittest.TestCase):
    def test_the_shipped_table_is_usable(self):
        self.assertEqual([], pricing.problems())

    def test_exact_version_match_prefixes_and_tiers(self):
        self.assertEqual("opus-5-5", pricing.model_key("us.anthropic.claude-opus-5-5-20260401"))
        self.assertIsNone(pricing.model_key("claude-3-7-sonnet-20250219"))
        self.assertIsNone(pricing.rates("claude-opus-9"))        # not a neighbour's price
        self.assertEqual(4, pricing.rates("claude-opus-5-5")["input"])
        self.assertEqual(8, pricing.rates("claude-opus-5-5-fast")["input"])
        self.assertEqual(0.5, pricing.rates("claude-haiku-5-5", 150_000)["input"])
        self.assertEqual(8, pricing.rates("claude-opus-5-5")["write1h"])
        self.assertEqual(5, pricing.rates("claude-opus-5-5")["write5m"])

    def test_the_5_6_models_carry_their_list_price(self):
        for model, want in (("claude-opus-5-6", (4, 0.2, 5, 8, 20)),
                            ("claude-sonnet-5-6", (2, 0.1, 2.5, 4, 10))):
            r = pricing.rates(model)
            self.assertEqual(want, tuple(r[k] for k in ("input", "cacheRead", "write5m",
                                                        "write1h", "output")), model)

    def test_usd_worked_by_hand(self):
        # 228K read at $0.20/M + 1K written for 1h at $8/M + 100 output at $20/M
        self.assertAlmostEqual(0.0456 + 0.008 + 0.002, pricing.usd(
            "claude-opus-5-5", cache_read=228_000, write1h=1_000, output=100))
        self.assertIsNone(pricing.usd("gpt-x", input=1))

    def test_problems_name_an_implausible_table(self):
        bad = {"sourceDate": "2026-1-1", "output": 5, "fast": 2, "cacheWrite": {"5m": 1.25},
               "models": {"Opus 6": {"input": 5, "cacheRead": 6}}}
        found = pricing.problems(bad)
        self.assertTrue(any("sourceDate" in p for p in found))
        self.assertTrue(any("aiCredits" in p for p in found))
        self.assertTrue(any("family-version" in p for p in found))
        self.assertTrue(any("implausible" in p for p in found))
        self.assertTrue(any("cacheWrite" in p for p in found))

    def test_the_credit_unit_is_declared_and_never_a_dollar_rate(self):
        credits = pricing.table()["aiCredits"]
        self.assertEqual("AIU", credits["unit"])
        self.assertEqual(1_000_000_000, credits["nanoPerUnit"])
        self.assertIn("no USD rate", credits["source"])
        self.assertIsNone(pricing.usd("github-copilot/gpt-5"))

    def test_aiu_reads_the_clients_own_count_and_nothing_else(self):
        self.assertEqual(1.5, pricing.aiu(1_500_000_000))
        self.assertEqual(0.0, pricing.aiu(0))
        self.assertIsNone(pricing.aiu(None))        # not reported is not zero credits
        self.assertIsNone(pricing.aiu(-1))
        self.assertIsNone(pricing.aiu(True))
        self.assertIsNone(pricing.aiu("3"))
        bad = {"sourceDate": "2026-11-25", "aiCredits": {"unit": "AIU", "nanoPerUnit": 0},
               "output": 5, "fast": 2, "cacheWrite": {"5m": 1.25, "1h": 2},
               "models": {"opus-5-5": {"input": 4, "cacheRead": 0.2}}}
        self.assertTrue(any("nanoPerUnit" in p for p in pricing.problems(bad)))


def assistant(mid, at, model="claude-opus-5-5", read=0, write=0, ttl1h=0, out=0, inp=0):
    usage = {"input_tokens": inp, "cache_read_input_tokens": read, "cache_creation_input_tokens": write,
             "output_tokens": out, "cache_creation": {"ephemeral_1h_input_tokens": ttl1h,
                                                      "ephemeral_5m_input_tokens": write - ttl1h}}
    return {"type": "assistant", "timestamp": at, "message": {"id": mid, "model": model, "usage": usage}}


class CacheUsdAndSession(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.projects = pathlib.Path(tmp.name) / "projects"
        project = self.projects / encode_cwd(PROJECT)
        project.mkdir(parents=True)
        (project / "chat-a.jsonl").write_text("\n".join(json.dumps(r) for r in [
            assistant("a1", "2026-10-01T10:00:00Z", write=1_000_000, ttl1h=1_000_000),
            assistant("a2", "2026-10-01T10:10:00Z", read=1_000_000)]) + "\n")
        (project / "chat-b.jsonl").write_text(json.dumps(
            assistant("b1", "2026-10-01T11:00:00Z", model="claude-opus-9", write=10)) + "\n")
        for chat in project.glob("*.jsonl"):   # where each session started
            with chat.open("a") as fh:
                fh.write(json.dumps({"type": "system", "cwd": str(PROJECT)}) + "\n")
        patcher = mock.patch.dict(os.environ, {"QUENCHING_TRANSCRIPTS_ROOT": str(self.projects)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cache(self, *argv):
        args = build_parser().parse_args(["cache", "--harness", "claude", "--directory", str(PROJECT), "--json", *argv])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            args.func(args)
        return json.loads(buf.getvalue())

    def test_usd_is_opt_in_per_row_and_null_for_an_unpriced_model(self):
        plain = self.run_cache()
        self.assertNotIn("usd", plain["rows"][0])
        self.assertNotIn("pricing", plain)
        priced = {r["model"]: r["usd"] for r in self.run_cache("--usd")["rows"]}
        self.assertEqual(8.2, priced["claude-opus-5-5"])  # 1M written 1h at $8/M + 1M read at $0.20/M
        self.assertIsNone(priced["claude-opus-9"])
        self.assertEqual(pricing.table()["sourceDate"], self.run_cache("--usd")["pricing"]["sourceDate"])

    def test_the_text_shows_the_value_per_row_and_per_model_only_when_asked(self):
        def text(*argv):
            args = build_parser().parse_args(["cache", "--harness", "claude", "--directory", str(PROJECT), *argv])
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                args.func(args)
            return buf.getvalue()
        plain, priced = text(), text("--usd")
        self.assertNotIn("usd", plain)
        self.assertRegex(priced, r"claude-opus-5-5 .* 8\.2000\n")
        self.assertRegex(priced, r"claude-opus-9 .* unpriced\n")
        self.assertIn("  claude-opus-5-5: 8.2000\n  claude-opus-9: unpriced\n", priced)

    def test_session_narrows_to_one_chat(self):
        rows = self.run_cache("--session", "chat-a")["rows"]
        self.assertEqual(["claude-opus-5-5"], [r["model"] for r in rows])
        self.assertEqual(2, rows[0]["requests"])


class CostUsd(unittest.TestCase):
    def test_each_group_and_model_row_is_priced_at_the_5m_floor(self):
        from quenching.session.commands.cost import price_rows
        row = {"model": "claude-opus-5-5", "input": 0, "cacheRead": 1_000_000, "cacheWrite": 1_000_000, "output": 0}
        out = {"groups": [dict(row, agentType="a")], "byModel": [dict(row)]}
        price_rows(out)
        self.assertEqual([5.2, 5.2], [r["usd"] for r in out["groups"] + out["byModel"]])
        self.assertIn("5-minute", out["pricing"]["basis"])

    def test_the_5_6_rows_come_out_priced_and_an_invented_one_does_not(self):
        from quenching.session.commands.cost import price_rows
        rows = [{"model": m, "input": 0, "cacheRead": 1_000_000, "cacheWrite": 1_000_000, "output": 0}
                for m in ("claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-9")]
        price_rows({"groups": [], "byModel": rows})
        self.assertEqual([5.2, 2.6, None], [r["usd"] for r in rows])


class CostUsdByRequest(unittest.TestCase):
    """`cost --usd` over transcripts: the prompt size and the write lifetime belong to one request."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sub = pathlib.Path(tmp.name) / "s" / "subagents"
        self.sub.mkdir(parents=True)

    def cost(self, records, *argv):
        (self.sub / "agent-a.jsonl").write_text("\n".join(json.dumps(r) for r in records) + "\n")
        args = build_parser().parse_args(["cost", str(self.sub), *argv])
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            args.func(args)
        return buf.getvalue()

    def test_only_the_long_prompt_takes_the_long_prompt_rate(self):
        at = "2026-10-01T10:00:00Z"
        out = json.loads(self.cost([assistant("m1", at, model="claude-haiku-5-5", inp=150_000, out=0),
                                    assistant("m2", at, model="claude-haiku-5-5", inp=60_000, out=0),
                                    assistant("m3", at, model="claude-haiku-5-5", inp=60_000, out=0)],
                                   "--usd", "--json"))
        self.assertEqual([0.087, 0.087], [out["groups"][0]["usd"], out["byModel"][0]["usd"]])
        self.assertIn("each request", out["pricing"]["basis"])

    def test_a_one_hour_write_takes_its_own_rate(self):
        out = json.loads(self.cost([assistant("m1", "2026-10-01T10:00:00Z", write=2_000_000, ttl1h=1_000_000,
                                              out=0)], "--usd", "--json"))
        self.assertEqual(13.0, out["byModel"][0]["usd"])

    def test_the_text_shows_the_value_and_is_unchanged_without_the_flag(self):
        records = [assistant("m1", "2026-10-01T10:00:00Z", inp=1_000_000, out=0),
                   assistant("m2", "2026-10-01T10:00:00Z", model="claude-opus-9", inp=5, out=0)]
        plain, priced = self.cost(records), self.cost(records, "--usd")
        self.assertNotIn("usd", plain)
        rows = [line for line in priced.splitlines() if line.startswith("unknown")]
        self.assertEqual(["4.0000", "unpriced"], [row.split()[-1] for row in rows])
        self.assertIn("output=0 usd=4.0000\n", priced)
        self.assertIn("output=0 usd=unpriced\n", priced)
        stripped = [line[:-12] if n in (1, 2, 3) else line.split(" usd=")[0]
                    for n, line in enumerate(priced.splitlines()) if not line.startswith("usd: ")]
        self.assertEqual(plain.splitlines(), stripped)


if __name__ == "__main__":
    unittest.main()
