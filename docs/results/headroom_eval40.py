#!/usr/bin/env python3
"""Two things the comparison page cannot say, computed with the agent's own router (no model, nothing re-run):

1. Spread: how much each score differs between the 40 people's ordinary (baseline) trips. Dividing a change by this
   puts all scores in the same unit ("0.5 = half the usual difference between two everyday trips").
2. Headroom: for each walking trip and each score that matters for that person, the best improvement any single
   preference route (walk_route's `prefer`, eight strengths) reaches within the person's time budget. The agent's
   change divided by it = how much of the reachable gain it took. A lower bound on what is possible: routes through
   a chosen point (a park entrance) or with a stop can do better, so shares above 100% can happen.

Run from the repository root (needs the population pipeline outputs):
    .venv/bin/python docs/results/headroom_eval40.py
Writes docs/results/eval40_headroom.json (read by build_eval40_extra.py).
"""
import collections, json, pathlib, re, statistics as st, sys
sys.path.insert(0, ".")
from agent.routing import baseline, compare, score_route, walk

OUT = pathlib.Path(__file__).resolve().parent / "eval40_headroom.json"
D, _ = json.JSONDecoder().raw_decode((t := pathlib.Path("runs/eval40/compare-all-sessions.html").read_text())[re.search(r"const\s+D\s*=\s*", t).end():])
to_min = lambda s: int(s[:2]) * 60 + int(s[3:5])
WEIGHTS = [.25, .5, 1, 2, 4, 8, 16, 32]
prof = {p.stem: json.loads(p.read_text()) for p in pathlib.Path("agent/profiles").glob("*.json")}
base, base_scores, skipped = {}, collections.defaultdict(list), []
for pid, p in prof.items():
    for tr in p["trips"]:
        try: b = baseline(tr)
        except Exception as e: skipped.append((pid, tr["seq"], tr["mode"])); continue      # some transit / car trips need files this copy does not have
        base[(pid, tr["seq"])] = (b, tr, p["detour_budget_min"])
        for k, v in score_route(b, None, depart_min=to_min(tr["depart"])).items():
            if isinstance(v, dict) and v.get("mean") is not None: base_scores[k].append(v["mean"])
spread = {k: {"sd": round(st.pstdev(v), 4), "mean": round(st.mean(v), 4), "trips": len(v)} for k, v in base_scores.items() if len(v) > 5}

head_cache = {}
def headroom(pid, seq, score, better):
    key = (pid, seq, score, better)
    if key not in head_cache:
        b, tr, budget = base[(pid, seq)]; best = 0.0; sign = 1 if better == "higher" else -1
        for w in WEIGHTS:
            try:
                r = walk(tuple(tr["from_pt"]), tuple(tr["to_pt"]), depart_min=to_min(tr["depart"]), prefer={score: sign * w})
                if r.minutes - b.minutes > budget: continue
                d = compare(b, r, [score])["scores"][score]["diff"]
                if d is not None: best = max(best, sign * d)
            except Exception: pass
        head_cache[key] = round(best, 4)
    return head_cache[key]

rows, agree = [], []
for bt in D["batches"]:
    setup = bt["name"].replace("_all-sessions", "")
    for pidses, run in bt["runs"].items():
        pid, ses = pidses.split(" · s")
        for g in run.get("suggestions") or []:
            k = (pid, g["trip_seq"])
            tr = next(x for x in prof[pid]["trips"] if x["seq"] == g["trip_seq"])
            b = base[k][0] if k in base else None
            plain_walk = b is not None and tr["mode"] == "walk" and g.get("modes") == "walk" and not g.get("stops")
            for c in g.get("score_changes") or []:
                if not c.get("linked") or c["better"] not in ("higher", "lower") or c["signed"] is None: continue
                if setup == "full" and b is not None and tr["mode"] == "walk" and c["a"] is not None:
                    v = score_route(b, [c["score"]], depart_min=to_min(tr["depart"]))[c["score"]]["mean"]
                    if v is not None: agree.append(abs(v - c["a"]) < 0.02)
                h = headroom(pid, g["trip_seq"], c["score"], c["better"]) if plain_walk else None
                rows.append({"setup": setup, "ses": ses, "pid": pid, "trip": g["trip_seq"], "score": c["score"], "signed": c["signed"], "extra": g.get("extra_min"), "head": h, "plain": bool(tr["mode"] == "walk" and g.get("modes") == "walk" and not g.get("stops"))})
OUT.write_text(json.dumps({"spread": spread, "rows": rows, "weights": WEIGHTS, "baseline_agree": [sum(agree), len(agree)], "trips": len(base)}))
print("trips skipped (no baseline here):", collections.Counter(m for _, _, m in skipped))
print("trips", len(base), "| rows", len(rows), "| with headroom", sum(r["head"] is not None for r in rows), "| my baseline score matches the page's:", sum(agree), "/", len(agree))
print("spread:", {k: v["sd"] for k, v in sorted(spread.items(), key=lambda x: -x[1]["sd"])})
hs = [h for h in head_cache.values()]; print("headroom: n", len(hs), "median", st.median(hs), "zero share", sum(h < .02 for h in hs) / len(hs))
