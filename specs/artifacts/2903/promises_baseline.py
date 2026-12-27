#!/usr/bin/env python3
"""Recompute the baseline of the four promises (docs/project/promises-baseline.md).

Single-use artifact of spec 2903. Read-only; run it from a checkout of the repository. The
autopilot and model signals need the machine that ran the rounds (`--rounds`, `--db`) and are
skipped without them.
"""
import argparse
import collections
import datetime
import json
import pathlib
import re
import sqlite3
import statistics
import subprocess
import sys

# Lines of `<rounds>/<date>/rounds.md` where a defect was reproduced in a PR the verifier had
# passed, before its merge. Classified by hand: a hold for a PR conflict alone is not one.
HELD = {
    "2026-12-22": {
        2708: [124], 2755: [23, 29], 2768: [61, 65], 2748: [133], 2806: [146], 2818: [154, 180],
        2819: [173, 199], 2822: [186, 193], 2750: [187, 198, 226, 266, 275], 2764: [188, 213], 2815: [204],
        2820: [227], 2800: [177], 2807: [206], 2784: [203], 2828: [221], 2830: [230],
        2796: [235], 2776: [280], 2832: [237], 2816: [249], 2831: [254, 261], 2839: [303], 2814: [308],
        2774: [310, 338], 2836: [311, 329], 2788: [346],
    },
    "2026-12-23": {
        2845: [32], 2844: [41, 57, 79], 2790: [48], 2628: [59], 2765: [60], 2854: [100],
        2793: [103], 2797: [105], 2824: [106], 2801: [109], 2794: [121], 2856: [127],
        2857: [136], 2798: [149, 167], 2802: [154, 194], 2860: [171], 2862: [172, 189],
        2864: [188, 202, 228, 240], 2873: [249], 2867: [196], 2884: [290], 2865: [214, 225], 2877: [219], 2878: [244],
        2803: [248], 2866: [250], 2880: [272], 2876: [280], 2887: [301], 2872: [302],
        2891: [325], 2895: [343], 2901: [370],
    },
}
# Findings each post-merge correction review reported, by rounds file: (line, findings).
REVIEWS = {
    "2026-11-24": [(44, 2), (48, 1), (52, 1), (54, 2), (59, 2), (67, 1), (70, 1), (72, 2),
                   (74, 1), (76, 0), (97, 0), (107, 2), (118, 1)],
    "2026-11-25": [(36, 2), (48, 1), (62, 1), (72, 0)],
    "2026-11-26": [(28, 1), (44, 2)],
    "2026-12-19": [(17, 0)],
    "2026-12-20": [(20, 0), (48, 1), (67, 1), (82, 0), (130, 0), (165, 1), (191, 2), (206, 0)],
    "2026-12-22": [(25, 7), (33, 3), (40, 3), (287, 3), (340, 7), (345, 1)],
    "2026-12-23": [(147, 8), (271, 4), (309, 3), (314, 3), (337, 3)],
}
RECORDS = ("approved", "branch", "pr", "merge", "reviewed", "swept", "run")


def git(*args, text=True):
    return subprocess.run(["git", *args], capture_output=True, check=True, text=text).stdout


def load_specs(ref):
    """id -> {meta, body, path} from the store's documents at `ref`."""
    names = git("ls-tree", "-r", "--name-only", ref, "specs").split()
    paths = [p for p in names if re.fullmatch(r"specs/(archive/)?\d+\.md", p)]
    raw = subprocess.run(["git", "cat-file", "--batch"], capture_output=True, check=True,
                         input="".join(f"{ref}:{p}\n" for p in paths).encode()).stdout
    specs, at = {}, 0
    for path in paths:
        end = raw.index(b"\n", at)
        size = int(raw[at:end].split()[2])
        text = raw[end + 1:end + 1 + size].decode("utf-8", "replace")
        at = end + size + 2
        front, _, body = text.removeprefix("---\n").partition("\n---\n")
        meta, key = {}, None
        for line in front.splitlines():
            head = re.match(r"(\w+):\s*(.*)$", line)
            if head:
                key, value = head.groups()
                flow = re.fullmatch(r"\{(.*)\}", value)
                meta[key] = dict(re.findall(r"(\w+): ([^,]*)", flow[1])) if flow else value or {}
            elif key and isinstance(meta[key], dict) and ":" in line:
                sub, _, value = line.strip().partition(":")
                meta[key][sub] = value.strip()
        specs[int(re.findall(r"\d+", path)[-1])] = {
            "meta": meta, "body": body, "archived": "/archive/" in path}
    return specs


def record(spec, name):
    value = spec["meta"].get(name)
    return value if isinstance(value, dict) else {}


def merges(ref):
    out = {}
    for line in git("log", "--merges", "--format=%H %s", ref).splitlines():
        sha, _, subject = line.partition(" ")
        number = re.match(r"Merge pull request #?(\d+) ", subject)
        if number:
            out.setdefault(number[1], sha)
    return out


def surface(sha):
    """The classes a merge touches among grant, hook and executable (tests and mirrors aside)."""
    files = [f for f in git("diff", "--name-only", f"{sha}^1", sha).splitlines()
             if not f.startswith((".agents/", ".opencode/", "changelog.d/", "quenching/tests/"))]
    found = set()
    if any(re.match(r"\.claude/settings.*\.json$", f) for f in files):
        found.add("grant")
    lines = git("diff", "-U0", f"{sha}^1", sha, "--", "quenching", ".claude")
    if re.search(r"(?m)^[+-](allowed-tools|tools|disallowedTools|permission)\s*:", lines):
        found.add("grant")
    if any(re.search(r"(^|/)(hooks|githooks)/|^integrations/", f) for f in files):
        found.add("hook")
    if any(f.endswith((".py", ".ts", ".js", ".sh", ".yml", ".yaml")) for f in files):
        found.add("executable")
    return found, files


def size(sha):
    """Changed lines of a merge, tests and mirrors aside."""
    total = 0
    for row in git("diff", "--numstat", f"{sha}^1", sha).splitlines():
        add, gone, path = row.split("\t", 2)
        if add != "-" and not path.startswith((".agents/", ".opencode/", "changelog.d/",
                                                "quenching/tests/")):
            total += int(add) + int(gone)
    return total


def pr_split(ids, specs, merged):
    """Surface classes and size quartiles of the merged PRs of `ids`."""
    classes, sizes, unmapped = collections.Counter(), [], 0
    for i in ids:
        sha = merged.get(str(record(specs.get(i, {"meta": {}}), "pr").get("number", "")))
        if not sha:
            unmapped += 1
            continue
        classes["+".join(sorted(surface(sha)[0])) or "none"] += 1
        sizes.append(size(sha))
    return {"specs": len(ids), "without_merge_commit": unmapped, "surface": dict(classes),
            "changed_lines_q1_median_q3": [round(q) for q in statistics.quantiles(sizes, n=4)]}


def thresholds(passed, held, specs, merged):
    """For each changed-line threshold: PASS specs selected, and held ones among them."""
    sizes = {}
    for i in passed | held:
        sha = merged.get(str(record(specs.get(i, {"meta": {}}), "pr").get("number", "")))
        if sha:
            sizes[i] = size(sha)
    return {"with_size": len(sizes), "held_with_size": len(held & set(sizes)),
            **{t: {"selected": sum(n >= t for n in sizes.values()),
                   "held": sum(n >= t for i, n in sizes.items() if i in held)}
               for t in (50, 100, 150, 200, 300)}}


def store_signals(specs, merged):
    done = {i: s for i, s in specs.items() if s["meta"].get("outcome") == "done"}
    since = min(record(s, "run")["date"] for s in done.values() if record(s, "run").get("date"))
    window = {i: s for i, s in done.items()
              if s["meta"].get("merge") and record(s, "approved").get("date", "") >= since}
    out = {
        "specs": len(specs),
        "archived": sum(s["archived"] for s in specs.values()),
        "done": len(done),
        "records_window": {"since": since, "done_and_merged": len(window),
                           "all": sum(all(s["meta"].get(r) for r in RECORDS)
                                      for s in window.values()),
                           **{r: sum(bool(s["meta"].get(r)) for s in window.values())
                              for r in RECORDS}},
        "run_verifier_last": dict(collections.Counter(
            record(s, "run").get("verifier", "-") for s in done.values() if record(s, "run"))),
        "defect_specs": sum(s["meta"].get("workItemType") == "defect" for s in specs.values()),
        "defect_done": sum(s["meta"].get("workItemType") == "defect" for s in done.values()),
        "buildCost": dict(collections.Counter(
            record(s, "buildCost")["status"] for s in specs.values()
            if record(s, "buildCost").get("status"))),
    }
    measured, changed, added = 0, 0, {}
    for i, s in done.items():
        sha = merged.get(str(record(s, "pr").get("number", "")))
        if not sha:
            continue
        measured += 1
        rows = [r.split("\t") for r in
                git("diff", "--name-status", "--no-renames", f"{sha}^1", sha, "--", "docs")
                .splitlines()]
        changed += bool(rows)
        new = [f for status, f in rows if status == "A"
               and pathlib.PurePosixPath(f).name not in ("index.md", "glossary.md", "AGENTS.md")]
        if new:
            added[i] = new
    cited = sum(any(f in s["body"] for j, s in specs.items() if j > i for f in files)
                for i, files in added.items())
    out["docs"] = {"done_with_merge_commit": measured, "changed_docs": changed,
                   "added_a_doc": len(added), "added_doc_cited_by_a_later_spec": cited}
    return out


def round_signals(rounds):
    texts = {p.parent.name: p.read_text().splitlines() for p in rounds.glob("*/rounds.md")}
    held = {}
    for day, entries in HELD.items():
        for spec, numbers in entries.items():
            for n in numbers:
                if str(spec) not in texts[day][n - 1]:
                    sys.exit(f"{day}/rounds.md:{n} no longer names {spec}")
            held[spec] = held.get(spec, 0) + len(numbers)
    return {"held_specs": len(held), "held_passes": sum(held.values()),
            "reviews": sum(map(len, REVIEWS.values())),
            "review_findings": sum(n for rows in REVIEWS.values() for _, n in rows)}


def session_signals(db, specs, merged, until, held_since="2026-12-22"):
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    limit = datetime.datetime.fromisoformat(until.replace("Z", "+00:00")).timestamp() * 1000
    query = """
      select s.id, s.agent, json_extract(s.model,'$.id'), json_extract(p.data,'$.text'),
             date(p.time_created/1000,'unixepoch')
      from session_v2 s join session_part p on p.session_id=s.id
      where p.type='text' and s.directory like '%quenching%' and p.time_created <= ?
        and s.agent in ('quenching-spec-verifier','quenching-spec-runner')
      order by p.time_created"""
    spent = dict(con.execute("""
      select session_id, sum(coalesce(json_extract(data,'$.tokens.input'),0)
        + coalesce(json_extract(data,'$.tokens.output'),0)
        + coalesce(json_extract(data,'$.tokens.reasoning'),0)
        + coalesce(json_extract(data,'$.tokens.cache.read'),0)
        + coalesce(json_extract(data,'$.tokens.cache.write'),0))
      from session_message where type='assistant' and time_created <= ? group by 1""", (limit,)))
    first, passed, runner, seen, tokens = {}, set(), {}, set(), collections.Counter()
    for sid, agent, model, text, day in con.execute(query, (limit,)):
        for spec, verdict in re.findall(r"SPEC:\s*(\d+)\s*\n+VERDICT:\s*(PASS|FAIL)", text or ""):
            if agent.endswith("verifier"):
                first.setdefault(int(spec), verdict)
                if verdict == "PASS" and day >= held_since:
                    passed.add(int(spec))
        report = re.search(r"(?m)^SPEC:\s*(\d+)\s*\nWORKTREE:", text or "")
        if agent.endswith("runner") and report:
            spec = int(report[1])
            runner.setdefault(spec, model)
            if sid not in seen:
                seen.add(sid)
                tokens[spec] += spent.get(sid, 0)
    held = {s for rows in HELD.values() for s in rows}
    models = {}
    for model in sorted(set(runner.values())):
        ids = [i for i, m in runner.items() if m == model and i in specs]
        verdicts = [first[i] for i in ids if i in first]
        per_task = []
        for i in ids:
            checked = len(re.findall(r"(?m)^\s*- \[x\] ", specs[i]["body"]))
            if checked and tokens[i]:
                per_task.append(tokens[i] / checked)
        quart = statistics.quantiles(per_task, n=4) if len(per_task) > 1 else []
        models[model] = {"specs": len(ids), "with_verdict": len(verdicts),
                         "first_pass": verdicts.count("PASS"),
                         "tokens_per_task_n": len(per_task),
                         "tokens_per_task_q1_median_q3": [round(q) for q in quart]}
    return {"window_specs_with_pass": len(passed), "of_which_held": len(passed & held),
            "held_without_transcript_pass": sorted(held - passed),
            "size_thresholds": thresholds(passed, held, specs, merged),
            "held_prs": pr_split(held, specs, merged),
            "not_held_prs": pr_split(passed - held, specs, merged), "runner_model": models}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--store", default="origin/quenching", help="store commit")
    ap.add_argument("--code", default="origin/develop", help="code commit with the merges")
    ap.add_argument("--rounds", type=pathlib.Path, help="the .quenching/autopilot directory")
    ap.add_argument("--db", help="the OpenCode database")
    ap.add_argument("--until", default="2026-12-24T01:20:00Z",
                    help="ignore session records after this instant")
    args = ap.parse_args()
    specs, merged = load_specs(args.store), merges(args.code)
    out = {"store": git("rev-parse", args.store).strip(),
           "code": git("rev-parse", args.code).strip(), "store_git": store_signals(specs, merged)}
    if args.rounds:
        out["rounds"] = round_signals(args.rounds)
    if args.db:
        out["sessions"] = session_signals(args.db, specs, merged, args.until)
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
