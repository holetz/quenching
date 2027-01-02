"""Replays the current and the proposed similarity rule over judged findings. Prints counts only.
Usage: python3 -I -B measure_similar.py <quenching bin dir> <data dir>
<data dir>: holds.json (the judged findings, in order), finish.py (holds `DUP = {index: index}`,
read with ast and never run) and open.json (those the first real pass was asked about)."""
import ast, collections, itertools, json, re, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from quenching.specs import findings as F

D = Path(sys.argv[2])
H = json.loads((D / "holds.json").read_text())
DUP = next(ast.literal_eval(n.value) for n in ast.parse((D / "finish.py").read_text()).body
           if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DUP")
IDENT = re.compile(r"[A-Za-z_][\w.]*(?:\(\))?")


def place(value):
    path, _, rest = str(value).strip().partition(":")
    n = re.match(r"\d+", rest)
    return path.removeprefix("./"), int(n.group(0)) if n else 0


def idents(text):
    out = set()
    for token in IDENT.findall(text):
        call = token.endswith("()")
        t = token.removesuffix("()").strip(".")
        if t and (call or "_" in t or re.search(r"[a-z][A-Z]", t) or re.search(r"\w\.\w\w", t)):
            out.add(t)
    return out


items = []
for a in H:
    title, effect, advice = a["title"][:120], a["effect"][:400], a["recommendation"][:400]
    where = [place(w) for w in (a.get("where") or [])[:10]]
    raw = {"id": str(len(items)), "title": title, "effect": effect, "recommendation": advice,
           "where": [{"path": p, "line": n} for p, n in where], "status": {"state": "open"}}
    items.append({"raw": raw, "title": F.norm(title), "where": [place(w) for w in (a.get("where") or [])[:10]],
                  "words": {w for w in F.norm(title + " " + effect).split() if len(w) >= 4},
                  "ids": idents(" ".join((title, effect, advice)))})


def current(a, b):
    return {n for n, ok in (("path", {p for p, _ in a["where"]} & {p for p, _ in b["where"]}),
                            ("title", a["title"] == b["title"])) if ok}


def proposed(K, T, sym):
    def rule(a, b):
        found = set()
        shared = {p for p, _ in a["where"]} & {p for p, _ in b["where"]}
        if any(p == q and x and y and abs(x - y) <= K for p, x in a["where"] for q, y in b["where"]):
            found.add("path")
        if sym and shared:
            own = {n for p in shared for n in (p.rsplit("/", 1)[-1], p.rsplit("/", 1)[-1].split(".")[0])}
            if (a["ids"] & b["ids"]) - own:
                found.add("symbol")
        if a["title"] == b["title"]:
            found.add("title")
        union = a["words"] | b["words"]
        if union and len(a["words"] & b["words"]) / len(union) >= T:
            found.add("words")
        return found
    return rule


def clusters():
    """{index: first index of its group of copies}: the first in order is the one registered."""
    groups = {}
    for i, j in DUP.items():
        merged = groups.get(i, {i}) | groups.get(j, {j})
        for k in merged:
            groups[k] = merged
    return {k: min(g) for k, g in groups.items()}


FIRST = clusters()


def built(a, b):
    """The rule of the quenching that was passed: today's before the build, the new one after."""
    return F.similar(a["raw"], [b["raw"]])


def replay(rule):
    """In order, each against every earlier finding that is no second copy."""
    registered, asked, false, shown, unseen = [], 0, 0, 0, 0
    for i, item in enumerate(items):
        first = FIRST.get(i, i)
        found = [j for j in registered if rule(item, items[j])]
        if found:
            asked += 1
            shown += len(found)
            if first == i or first not in found:
                false += 1
                unseen += not any(current(item, items[j]) for j in found)
        if first == i:
            registered.append(i)
    kept = sum(bool(rule(items[i], items[j])) for i, j in DUP.items())
    return asked, kept, false, shown, unseen


def first_pass(rule):
    """The first real pass: one that is asked about is not registered."""
    registered, asked = [], 0
    for item in items:
        if any(rule(item, other) for other in registered):
            asked += 1
        else:
            registered.append(item)
    return asked


print("findings", len(items), "second copies", len(DUP), "groups", len(set(FIRST.values())),
      "second copies by group order", sum(k != v for k, v in FIRST.items()),
      "chained partners", sum(v in DUP for v in DUP.values()),
      "asked in the real first pass", len(json.loads((D / "open.json").read_text())),
      "replayed", first_pass(current))
shapes = collections.Counter("none" if not a.get("where") else
                             "all with line" if all(l for _, l in b["where"]) else
                             "some without line" for a, b in zip(H, items))
print("places", dict(shapes))
print("pairs sharing a file", sum(bool({p for p, _ in a["where"]} & {p for p, _ in b["where"]})
                                  for a, b in itertools.combinations(items, 2)))
print("rule | asked | kept/24 | false | candidates shown | false on pairs never shown before")
print("current |", " | ".join(map(str, replay(current))))
for K, T, sym in itertools.product((10, 20, 40), (0.4, 0.5, 0.6), (True, False)):
    print(f"K{K} T{T} sym={'on' if sym else 'off'} |", " | ".join(map(str, replay(proposed(K, T, sym)))))
print("built |", " | ".join(map(str, replay(built))))
print("by branch alone")
for name, K, T, sym in (("lines0", 0, 9, False), ("lines3", 3, 9, False), ("lines5", 5, 9, False), ("lines10", 10, 9, False), ("lines20", 20, 9, False), ("lines40", 40, 9, False),
                        ("words0.3", -1, .3, False), ("words0.4", -1, .4, False),
                        ("words0.5", -1, .5, False), ("symbol", -1, 9, True)):
    print(name, "|", " | ".join(map(str, replay(proposed(K, T, sym)))))
d = collections.Counter()
for i, j in DUP.items():
    x = [abs(a - b) for p, a in items[i]["where"] for q, b in items[j]["where"] if p == q and a and b]
    m = min(x, default=None)
    d["no shared line" if m is None else "0" if m == 0 else "1-3" if m <= 3 else
      "4-5" if m <= 5 else "6-10" if m <= 10 else ">10"] += 1
print("nearest distance of the 24 pairs", dict(d))
op = json.loads((D / "open.json").read_text())
S = json.loads((D / "applied.json").read_text())
ids = {v["id"] for v in S.values() if "id" in v}
cands = [c["id"] for o in op for c in o["r"].get("candidates") or []]
print("open codes", dict(collections.Counter(o["r"].get("code") for o in op)),
      "candidates outside this import", len(set(cands) - ids),
      "asked only for candidates outside", sum(bool(o["r"].get("candidates")) and
      not {c["id"] for c in o["r"]["candidates"]} & ids for o in op))
missed = [(i, j) for i, j in DUP.items() if not proposed(20, .5, True)(items[i], items[j])]
why = collections.Counter()
for i, j in missed:
    a, b = items[i], items[j]
    shared = {p for p, _ in a["where"]} & {p for p, _ in b["where"]}
    d = [abs(x - y) for p, x in a["where"] for q, y in b["where"] if p == q and x and y]
    sim = len(a["words"] & b["words"]) / len(a["words"] | b["words"])
    why[("same file" if shared else "other file",
         "no line" if shared and not d else "" if not d else
         "d<=100" if min(d) <= 100 else "d>100",
         f"words {'<.2' if sim < .2 else '<.3' if sim < .3 else '>=.3'}")] += 1
print("missed by K20 T.5 sym on", len(missed), dict(why))
