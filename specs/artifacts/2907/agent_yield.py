#!/usr/bin/env python3
"""Cost and effect of each helper agent inside a spec (docs/project/agent-yield.md).

Single-use artifact of spec 2907. Read-only. Needs the machine that ran the rounds: the OpenCode
database, the Claude Code transcripts and `.quenching/autopilot`. Run from a checkout of the
repository, with spec 2903's `promises_baseline.py` in the same directory as this file
(`cq specs artifact read 2903 --name promises_baseline.py --out <dir>/promises_baseline.py`).
The join session -> spec and the `--until` cut come from that artifact.
"""
import argparse
import collections
import datetime
import glob
import importlib.util
import json
import pathlib
import re
import sqlite3
import statistics
import sys

AGENTS = ("conductor", "orchestrator", "runner", "verifier", "scout", "reviewer")
# Verifier FAILs where all ten checks passed (or the FAIL sits outside them) and the reason is a
# defect one of the conductor's extra probes reproduced. spec -> number of FAIL reports.
PROBE_FAILS = {2675: 3, 2744: 1, 2766: 2, 2792: 1, 2811: 2, 2847: 1, 2869: 4, 2876: 1, 2889: 2}
# FAILs outside the ten checks that are not a probe (missing input, stale base, a note).
PROCESS_FAILS = {354: 1, 532: 1, 539: 1, 596: 1, 597: 1}
# Specs whose queue class or task text a scout changed, counted by hand from each relevance
# report (session title -> specs not left as a plain `relevant`).
SCOUT_CHANGED = {
    "Relevância lote A (soltas)": 9, "Relevância lote B (épicos)": 2,
    "Relevância lote C (humano)": 16, "Classify loose spec queue": 6,
    "Relevância das 2590–2594": 4, "Relevance check loose specs": 1,
    "Triagem de specs soltas": 1, "Conferir tasks 2788, 2789, 2796": 3,
    "Reconferir as onze do 2786": 5, "Scout 2892 2894 2909": 1,
    "Scout 2897 2898 2899 2900": 1, "Scout 2901 2902 2906": 1,
    "Scout 2903 2904 2905 2907 2908": 2,
}


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def norm(text):
    return " ".join((text or "").split())


def stamp(text):
    return datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() * 1000


def read_sessions(con, until):
    rows = con.execute("""
      select id, agent, parent_id, title, time_created from session_v2
      where directory like '%quenching%' and time_created <= ?
        and (agent like 'quenching-spec-%' or agent='build')""", (until,)).fetchall()
    out = {}
    for sid, agent, parent, title, created in rows:
        first = con.execute("select data from session_message where session_id=? and type='user'"
                            " order by seq limit 1", (sid,)).fetchone()
        timed = [(at, t or "") for at, t in con.execute(
            "select time_created, json_extract(data,'$.text') from session_part where session_id=?"
            " and type='text' and time_created <= ? order by time_created", (sid, until))]
        texts = [t for _, t in timed]
        out[sid] = {"agent": agent.removeprefix("quenching-spec-"), "parent": parent,
                    "title": title or "", "created": created, "texts": texts, "texts_at": timed,
                    "prompt": norm(json.loads(first[0]).get("text")) if first else "",
                    "tokens": 0, "priced_tokens": 0, "usd": 0.0, "priced": 0, "unpriced": 0}
    conductors = {s["parent"] for s in out.values() if s["agent"] != "build"}
    out = {k: v for k, v in out.items() if v["agent"] != "build" or k in conductors}
    for s in out.values():
        if s["agent"] == "build":
            s["agent"] = "conductor"
    for sid, total in con.execute("""
      select session_id, sum(coalesce(json_extract(data,'$.tokens.input'),0)
        + coalesce(json_extract(data,'$.tokens.output'),0)
        + coalesce(json_extract(data,'$.tokens.reasoning'),0)
        + coalesce(json_extract(data,'$.tokens.cache.read'),0)
        + coalesce(json_extract(data,'$.tokens.cache.write'),0))
      from session_message where type='assistant' and time_created <= ? group by 1""", (until,)):
        if sid in out:
            out[sid]["tokens"] = total
    return out


def price(sessions, projects, pricing, until):
    """USD from the Claude Code transcripts, which carry the exact model and the cache lifetime."""
    by_prompt = collections.defaultdict(list)
    for sid, s in sessions.items():
        by_prompt[s["prompt"][:600]].append(sid)
    seen, unmatched, unpriced_models = set(), 0, collections.Counter()
    for path in sorted(glob.glob(f"{projects}/*Projects-quenching*/**/*.jsonl",
                                 recursive=True)):
        first, start, messages = None, None, {}
        for line in open(path, errors="replace"):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            msg = row.get("message") or {}
            if first is None and row.get("type") == "user":
                body = msg.get("content")
                if not isinstance(body, str):
                    body = " ".join(p.get("text", "") for p in body
                                    if isinstance(p, dict) and p.get("type") == "text")
                first, start = norm(body), stamp(row["timestamp"])
            if (row.get("type") == "assistant" and msg.get("usage")
                    and msg.get("model", "").startswith("claude")
                    and stamp(row["timestamp"]) <= until):
                messages[msg.get("id")] = (msg["model"], msg["usage"])
        if not messages:
            continue
        cands = by_prompt.get((first or "")[:600])
        if not cands:
            unmatched += 1
            continue
        s = sessions[min(cands, key=lambda c: abs(sessions[c]["created"] - start))]
        for mid, (model, u) in messages.items():
            if mid in seen:
                continue
            seen.add(mid)
            made = u.get("cache_creation") or {}
            w5, w1 = made.get("ephemeral_5m_input_tokens", 0), made.get("ephemeral_1h_input_tokens", 0)
            read, plain = u.get("cache_read_input_tokens", 0), u.get("input_tokens", 0)
            cost = pricing.usd(model, input=plain, cache_read=read, write5m=w5, write1h=w1,
                               write_other=max(u.get("cache_creation_input_tokens", 0) - w5 - w1, 0),
                               output=u.get("output_tokens", 0),
                               prompt_tokens=plain + read + w5 + w1)
            s["priced_tokens"] += (plain + read + w5 + w1 + u.get("output_tokens", 0)
                                   + max(u.get("cache_creation_input_tokens", 0) - w5 - w1, 0))
            if cost is None:
                s["unpriced"] += 1
                unpriced_models[model] += 1
            else:
                s["priced"] += 1
                s["usd"] += cost
    return {"transcripts_unmatched": unmatched, "unpriced_messages": dict(unpriced_models)}


def verdicts(session):
    for text in session["texts"]:
        for m in re.finditer(r"SPEC:\s*(\d+)\s*\n+VERDICT:\s*(PASS|FAIL)", text):
            failed = [x[1] for line in text.splitlines()
                      if (x := re.match(r"\s*(\d{1,2})[ .)]+[\w-]+:\s*\**(?:fail|FAIL)\b", line))]
            yield int(m[1]), m[2], failed


def specs_of(s):
    """The specs a session worked for."""
    report = "\n".join(s["texts"])
    if s["agent"] == "runner":
        found = re.findall(r"(?m)^SPEC:\s*(\d+)\s*\nWORKTREE:", report)
    elif s["agent"] == "verifier":
        found = [spec for spec, _, _ in verdicts(s)]
    else:
        found = []
    if not found and s["agent"] in ("runner", "verifier", "scout", "orchestrator"):
        head = s["title"] + " " + s["prompt"][:250]
        found = [n for n in re.findall(r"(?<![\d#/.])(\d{3,4})(?![\d/.])", head)
                 if 200 <= int(n) <= 2999 and not n.startswith("202")]
    return sorted({int(x) for x in found})


def cost_table(sessions):
    spec_universe = {sp for s in sessions.values() if s["agent"] == "runner" for sp in specs_of(s)}
    children = collections.defaultdict(set)
    for s in sessions.values():
        if s["agent"] != "conductor" and s["parent"] in sessions:
            root = s["parent"]
            while sessions[root]["agent"] != "conductor" and sessions[root]["parent"] in sessions:
                root = sessions[root]["parent"]
            children[root] |= set(specs_of(s))
    out = {}
    for agent in AGENTS:
        mine = {k: s for k, s in sessions.items() if s["agent"] == agent}
        per_tok, per_usd, unattributed = collections.Counter(), collections.Counter(), 0
        for sid, s in mine.items():
            specs = sorted(children[sid]) if agent == "conductor" else specs_of(s)
            if agent != "reviewer" and not specs:
                unattributed += 1
            for sp in specs:
                per_tok[sp] += s["tokens"] / len(specs)
                per_usd[sp] += s["usd"] / len(specs)
        tokens = sum(s["tokens"] for s in mine.values())
        usd = sum(s["usd"] for s in mine.values())
        row = {"sessions": len(mine), "tokens_M": round(tokens / 1e6, 1), "usd": round(usd),
               "usd_covers_tokens": round(sum(s["priced_tokens"] for s in mine.values()) / tokens, 2),
               "no_transcript": sum(not (s["priced"] or s["unpriced"]) for s in mine.values()),
               "unattributed_sessions": unattributed}
        if agent == "reviewer":
            row.update(specs=len(spec_universe), tokens_per_spec=round(tokens / len(spec_universe)),
                       usd_per_spec=round(usd / len(spec_universe), 2), note="total / runner specs")
        else:
            row.update(specs=len(per_tok),
                       tokens_per_spec_median=round(statistics.median(per_tok.values())),
                       usd_per_spec_median=round(statistics.median(per_usd.values()), 2))
        out[agent] = row
    verified = {sp for s in sessions.values() if s["agent"] == "verifier" for sp in specs_of(s)}
    out["missing"] = {"runner_specs": len(spec_universe),
                      "runner_specs_without_verifier": len(spec_universe - verified)}
    return out


def led_to_commits(sessions):
    """Verifier FAILs followed, before the next verdict, by a runner report with more task shas."""
    timeline = collections.defaultdict(list)
    for s in sorted(sessions.values(), key=lambda s: s["created"]):
        for at, text in s["texts_at"]:
            if s["agent"] == "verifier":
                for m in re.finditer(r"SPEC:\s*(\d+)\s*\n+VERDICT:\s*(PASS|FAIL)", text):
                    failed = bool(re.search(
                        r"(?m)^\s*\d{1,2}[ .)]+[\w-]+:\s*\**(?:fail|FAIL)\b", text))
                    timeline[int(m[1])].append((at, "verdict", m[2], failed))
            elif s["agent"] == "runner":
                report = re.search(r"(?m)^SPEC:\s*(\d+)\s*\nWORKTREE:", text)
                shas = re.search(r"(?m)^SHAS:(.*)$", text)
                if report and shas:
                    count = len(re.findall(r"\b[0-9a-f]{7,}\b", shas[1]))
                    timeline[int(report[1])].append((at, "runner", count, None))
    out = collections.Counter()
    for events in timeline.values():
        events.sort(key=lambda e: e[0])
        shas, pending = 0, None
        for _, kind, value, numbered in events:
            if kind == "runner":
                if pending and value > shas:
                    out[pending] += 1
                    pending = None
                shas = value
            else:
                pending = ("numbered" if numbered else "outside") if value == "FAIL" else None
    return dict(out)


def effects(sessions, base):
    fails, passes, check_fails, per_spec = 0, 0, collections.Counter(), collections.Counter()
    fixed_fails = 0
    for s in sessions.values():
        if s["agent"] != "verifier":
            continue
        for spec, verdict, failed in verdicts(s):
            if verdict == "PASS":
                passes += 1
                continue
            fails += 1
            per_spec[spec] += 1
            fixed_fails += bool(failed)
            check_fails.update(failed)
    findings = sum(n for rows in base.REVIEWS.values() for _, n in rows)
    return {
        "verifier": {"pass": passes, "fail": fails, "fail_specs": len(per_spec),
                     "fail_with_a_numbered_check": fixed_fails,
                     "numbered_check_fails": dict(sorted(check_fails.items(), key=lambda kv: int(kv[0]))),
                     "fail_from_extra_probe": sum(PROBE_FAILS.values()),
                     "probe_specs": len(PROBE_FAILS),
                     "fail_from_process": sum(PROCESS_FAILS.values()),
                     "fail_followed_by_new_commits": led_to_commits(sessions)},
        "send_backs_after_pass": {"specs": len({s for d in base.HELD.values() for s in d}),
                                  "lines": sum(len(n) for d in base.HELD.values() for n in d.values())},
        "reviewer": {"reviews": sum(map(len, base.REVIEWS.values())), "findings": findings,
                     "reviews_without_finding": sum(n == 0 for rows in base.REVIEWS.values()
                                                    for _, n in rows)},
        "scout": {"sessions_with_change": len(SCOUT_CHANGED),
                  "specs_changed": sum(SCOUT_CHANGED.values())},
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=pathlib.Path.home() / ".local/share/opencode/opencode.db")
    ap.add_argument("--projects", default=pathlib.Path.home() / ".claude/projects")
    ap.add_argument("--pricing", default="quenching/assets/bin/quenching/session/pricing.py")
    ap.add_argument("--until", default="2026-12-24T01:20:00Z")
    args = ap.parse_args()
    base = load(pathlib.Path(__file__).with_name("promises_baseline.py"), "base")
    pricing = load(args.pricing, "pricing")
    until = stamp(args.until)
    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    sessions = read_sessions(con, until)
    priced = price(sessions, args.projects, pricing, until)
    json.dump({"until": args.until, "priceDate": pricing.table()["sourceDate"],
               "cost": cost_table(sessions), "effect": effects(sessions, base), "join": priced},
              sys.stdout, indent=1)
    print()


if __name__ == "__main__":
    main()
