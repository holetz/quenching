"""`flow`, `forecast` and `capacity` — the flow metrics and the probabilistic forecast over the
store's own history (spec 754), read only.

Each verb reads the store once (`forecast.read_store`: both phases and the activity feed), narrows
the history and the items by the effective `--team`/`--area` (`spec_scope`, spec 752), and
derives everything at read time against the UTC day. No hours: items and days. Below
`specs.flow.minSamples` every block says `insufficient-history` and carries no number.
`--contract management/v1` wraps the payload as `flow`, `forecast` or `capacity`."""
from __future__ import annotations

import json

from quenching.specs import forecast as fc
from quenching.specs import iterations
from quenching.specs.backends import open_backend
from quenching.specs.commands.output import Emitter
from quenching.specs.config import load_config
from quenching.specs.contract import CONTRACTS, envelope


def _scope_args(args) -> dict:
    return {k: v.strip() for k in ("team", "area")
            if isinstance(v := getattr(args, k, None), str) and v.strip()}


def _read(args, root: str, out: Emitter):
    """`(ctx, exit)`: the store read once, the config, the policy and the day — or the exit of
    the refusal already emitted."""
    backend, err = open_backend(root)
    if err:
        return None, out.emit_err(args.json, err)
    if backend is None:
        return None, out.emit_err(args.json, {
            "code": "sp-flow-no-store", "exit": 2,
            "message": "this repository declares no specs store, so there is no history"})
    cfg = load_config(root)
    scope = _scope_args(args)
    store = fc.read_store(backend)
    policy = cfg["flow"]
    day = iterations.today()
    archived = [i for i in store["archived"]
                if fc.in_scope(i, cfg, scope.get("team"), scope.get("area"))]
    rows, counts = fc.departures(archived, store["events"], cfg, policy["cycleStart"])
    return {"cfg": cfg, "scope": scope, "store": store, "policy": policy, "day": day,
            "rows": rows, "hist": fc.history(rows, day, policy, counts),
            "open": [i for i in store["open"]
                     if fc.in_scope(i, cfg, scope.get("team"), scope.get("area"))]}, 0


def _print_json(args, obj: dict, kind: str) -> int:
    name = getattr(args, "contract", None)
    print(json.dumps(envelope(obj, kind, name) if name in CONTRACTS else obj, indent=2,
                     ensure_ascii=False))
    return 0


def _head(ctx: dict) -> dict:
    return {"ok": True, "day": ctx["day"], "policy": ctx["policy"], "feed": ctx["store"]["feed"],
            **({"scope": ctx["scope"]} if ctx["scope"] else {}),
            "history": fc.public_history(ctx["hist"])}


def _history_line(hist: dict) -> str:
    if not hist["since"]:
        return "history: no departure recorded"
    return (f"history: {hist['departures']} done in {hist['days']}d "
            f"({hist['since']}..{hist['until']}, {hist['perDay']}/day, source "
            f"{hist['source'] or '—'}; {hist['abandoned']} abandoned, {hist['undated']} undated "
            f"left out)")


def _insufficient_line(block: dict) -> str:
    return f"insufficient history — {block['samples']} of the {block['minSamples']} samples " \
           f"needed; no number is drawn"


def _weeks(samples: list[int]) -> list[int]:
    """The departures of each whole week of the window, counted back from its last day."""
    full = len(samples) // 7
    tail = samples[len(samples) - full * 7:]
    return [sum(tail[i:i + 7]) for i in range(0, len(tail), 7)]


def cmd_flow(args, root: str, out: Emitter) -> int:
    """Throughput of the window, the SLE (cycle-time percentiles from the configured start
    signal to the archive) and every open spec in progress aged against it."""
    ctx, code = _read(args, root, out)
    if ctx is None:
        return code
    hist, policy = ctx["hist"], ctx["policy"]
    weeks = _weeks(hist["samples"])
    throughput = {"status": hist["status"], "departures": hist["departures"],
                  "days": hist["days"], "perDay": hist["perDay"], "perWeek": weeks}
    if hist["status"] == "ok" and weeks:
        throughput["weekPercentiles"] = {str(p): fc.percentile(weeks, 100 - p)
                                         for p in fc.PERCENTILES}
    sle = fc.sle(hist, policy)
    aged = fc.aging(ctx["open"], ctx["store"]["events"], sle, policy, ctx["day"])
    obj = {**_head(ctx), "throughput": throughput, "sle": sle,
           "aging": {"count": len(aged),
                     "overSle": sum(1 for r in aged if r["flag"] == "over-sle"),
                     "specs": aged}}
    if args.json:
        return _print_json(args, obj, "flow")
    lines = [f"flow — {ctx['day']} (UTC)" + (f", scope {ctx['scope']}" if ctx["scope"] else ""),
             "  " + _history_line(hist)]
    if sle["status"] == "ok":
        pct = sle["percentiles"]
        lines.append(f"  SLE ({sle['cycleStart']} → archive, {sle['count']} done): "
                     f"{pct['85']}d at 85% · 50% {pct['50']}d · 95% {pct['95']}d")
    else:
        lines.append("  SLE: " + _insufficient_line(sle))
    lines.append(f"  aging WIP: {len(aged)} in progress, {obj['aging']['overSle']} over the SLE")
    for r in aged:
        lines.append(f"    {str(r['id']):<8} {r['ageDays']:>4}d  {r['flag']:<20} "
                     f"{r['title'][:48]}")
    print("\n".join(lines))
    return 0
