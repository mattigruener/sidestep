#!/usr/bin/env python3
"""What the agent asked the router to favour, per setup, from the saved tool calls of the eval40 runs (three sessions).

Run from the repository root (needs the tool-call logs, which are not published):
    python3 docs/results/asked_eval40.py
Writes docs/results/eval40_asked.json (read by build_eval40_extra.py).
"""
import collections, glob, json, pathlib, re
SESS = ["runs/eval40/2026-12-13_{s}", "runs/eval40/session2/2026-12-14_{s}", "runs/eval40/session3/2026-12-14_{s}"]
out = {}
for s in ["full", "without-research", "without-layers", "without-routing", "only-routing", "only-layers", "only-research", "no-tools"]:
    req, runs_with, final, n, runs, nf = collections.Counter(), collections.Counter(), collections.Counter(), 0, 0, 0
    for pat in SESS:
        for d in glob.glob(pat.format(s=s) + "/*/"):
            runs += 1; seen = set()
            try: txt = open(d + "tool_calls.jsonl").read()
            except OSError: continue
            for m in re.finditer(r'"prefer"\s*:\s*\{([^}]*)\}', txt):
                ks = {k for k, _ in re.findall(r'"(\w+)"\s*:\s*(-?[\d.]+)', m.group(1))}
                if not ks: continue
                n += 1
                for k in ks: req[k] += 1; seen.add(k)
            for k in seen: runs_with[k] += 1
            try:
                res = json.load(open(d + "result.json")); byid = {r.get("id"): r for r in json.load(open(d + "routes.json"))}
                for g in res.get("suggestions", []):
                    nf += 1
                    for k in (((byid.get(g.get("route_id")) or {}).get("args") or {}).get("prefer") or {}): final[k] += 1
            except (OSError, ValueError): pass
    out[s] = {"runs": runs, "requests": n, "asked": dict(req), "runs_asking": dict(runs_with), "submitted": nf, "in_submitted": dict(final)}
    print(f"{s:17s} runs {runs} requests with a preference {n} | top {req.most_common(4)}")
(pathlib.Path(__file__).resolve().parent / "eval40_asked.json").write_text(json.dumps(out))
