#!/usr/bin/env python3
"""Extra charts for the eval40 three-session comparison (primary scores, trade-offs, papers).

Reads the pooled comparison page (runs/eval40/compare-all-sessions.html), recounts three things from the data embedded in
it, and writes docs/results/eval40_extra_charts.html, findings.html and runs/eval40/compare-all-sessions-plus.html.
Usage: .venv/bin/python docs/results/build_eval40_extra.py
"""
import collections, json, pathlib, re, statistics as st, subprocess

VERSION = "v1.3"
HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[1]
MIN = 0.05                                   # the comparison page's own threshold for "a score moved"
html = (REPO / "runs/eval40/compare-all-sessions.html").read_text()
commit = "14 Dec 2026"
D, _ = json.JSONDecoder().raw_decode(html[re.search(r"const\s+D\s*=\s*", html).end():])
ORDER = ["full", "without-research", "without-layers", "without-routing", "only-routing", "only-layers", "only-research", "no-tools"]
LABEL = {"full": "Full agent", "without-research": "Without research", "without-layers": "Without layers", "without-routing": "Without routing",
         "only-routing": "Only routing", "only-layers": "Only layers", "only-research": "Only research", "no-tools": "No tools"}
B = {b["name"].replace("_all-sessions", ""): b for b in D["batches"]}
assert set(B) == set(ORDER), sorted(B)
who = {p["pid"]: p for p in D["people"]}
split = lambda pid: (pid.split(" · s")[0], pid.split(" · s")[1])       # "835 · s2" -> ("835", "2")

# ---------- 1. primary score ----------
person_primary = {}
per_person = {s: collections.defaultdict(lambda: collections.defaultdict(list)) for s in ORDER}     # setup -> score -> person -> [changes]
prim = {s: collections.defaultdict(list) for s in ORDER}             # setup -> score -> [(change, right, session)]
for s in ORDER:
    for pid, r in B[s]["runs"].items():
        base, ses = split(pid)
        for g in r.get("suggestions") or []:
            if g.get("primary_score"): person_primary[base] = g["primary_score"]
            if g.get("primary_score") and g.get("primary_change") is not None:
                prim[s][g["primary_score"]].append((g["primary_change"], bool(g["primary_right_way"]), ses))
                per_person[s][g["primary_score"]][base].append(g["primary_change"])
people_all = {split(p)[0] for p in who}
pc = collections.Counter(person_primary.values())
scores_p = [k for k, _ in pc.most_common()]
primary = {"people": [[k, pc[k]] for k in scores_p], "none": len(people_all - set(person_primary)), "total": len(people_all),
           "cells": {s: {k: ({"n": len(v), "mean": round(st.mean(c for c, _, _ in v), 3), "right": sum(r for _, r, _ in v),
                              "by_session": {x: [sum(r for _, r, q in v if q == x), sum(1 for _, _, q in v if q == x)] for x in "123"}} if (v := prim[s][k]) else None)
                         for k in scores_p} for s in ORDER}}

# v1.1: the same means made comparable. One value per person (their mean change over all their suggestions in the three
# sessions), so a score judged on one person counts as one value. Range: 95%, from the spread between people pooled over
# all scores (so a one-person score still gets a range). Shrunk: each score's mean pulled toward the all-score mean, the
# more so the wider its range (random-effects / empirical Bayes, between-score variance by DerSimonian-Laird).
from scipy import stats as _stats
def fair(s):
    cats = {k: [st.mean(v) for v in per_person[s][k].values()] for k in scores_p if per_person[s][k]}
    df = sum(len(v) - 1 for v in cats.values())
    sd = (sum(sum((x - st.mean(v)) ** 2 for x in v) for v in cats.values()) / df) ** .5
    tcrit = _stats.t.ppf(.975, df)
    m = {k: st.mean(v) for k, v in cats.items()}; se = {k: sd / len(v) ** .5 for k, v in cats.items()}
    w = {k: 1 / se[k] ** 2 for k in cats}; mw = sum(w[k] * m[k] for k in cats) / sum(w.values())
    q = sum(w[k] * (m[k] - mw) ** 2 for k in cats)
    tau2 = max(0.0, (q - (len(cats) - 1)) / (sum(w.values()) - sum(x * x for x in w.values()) / sum(w.values())))
    w2 = {k: 1 / (tau2 + se[k] ** 2) for k in cats}; mu = sum(w2[k] * m[k] for k in cats) / sum(w2.values())
    rows = []
    for k in cats:
        keep = tau2 / (tau2 + se[k] ** 2)
        post = (tau2 * se[k] ** 2 / (tau2 + se[k] ** 2)) ** .5 if tau2 else 0.0
        rows.append({"score": k, "people": len(cats[k]), "mean": round(m[k], 4), "lo": round(m[k] - tcrit * se[k], 4), "hi": round(m[k] + tcrit * se[k], 4),
                     "shrunk": round(mu + keep * (m[k] - mu), 4), "slo": round(mu + keep * (m[k] - mu) - 1.96 * post, 4), "shi": round(mu + keep * (m[k] - mu) + 1.96 * post, 4), "keep": round(keep, 3)})
    return {"rows": rows, "mu": round(mu, 4), "sd": round(sd, 4), "tau": round(tau2 ** .5, 4), "people": sum(len(v) for v in cats.values())}
primary["fair"] = {s: fair(s) for s in ORDER}

# ---------- 2. trade-offs ----------
def sides(g):
    """(gained, lost) score ids of one suggestion, by the comparison page's rule: lost = another outcome score with one
    direction (or traffic safety) worse by MIN or more; gained = any outcome score (the primary one included) better by MIN or more."""
    gained, lost = [], []
    for c in g.get("score_changes") or []:
        k, signed = c["score"], (c["diff"] if c["score"] == "safety" else c["signed"])
        if signed is None or (c["better"] == "mixed" and k != "safety"): continue
        if signed >= MIN: gained.append(k)
        elif signed <= -MIN and k != g.get("primary_score"): lost.append(k)
    return gained, lost
trade = {}
for s in ORDER + ["all"]:
    lostC, gainC, pairC, n_t, n_m, check = collections.Counter(), collections.Counter(), collections.Counter(), 0, 0, 0
    for s2 in (ORDER if s == "all" else [s]):
        for r in B[s2]["runs"].values():
            for g in r.get("suggestions") or []:
                if not g.get("score_changes"): continue
                n_m += 1; gained, lost = sides(g); check += bool(g.get("tradeoffs"))
                if not lost: continue
                n_t += 1
                for k in lost: lostC[k] += 1
                for k in gained: gainC[k] += 1
                for a in (gained or ["(nothing gained)"]):
                    for b in lost: pairC[(a, b)] += 1
    assert n_t == check, (s, n_t, check)       # same suggestions as the page's own trade-off flag
    trade[s] = {"n": n_t, "measured": n_m, "lost": dict(lostC), "gained": dict(gainC), "pairs": sorted(([a, b, n] for (a, b), n in pairC.items()), key=lambda x: -x[2])}

# ---------- 3. papers ----------
papers, cite = {}, collections.defaultdict(lambda: collections.defaultdict(set))     # paper -> (setup, session) -> {person}
for s in ORDER:
    for pid, r in B[s]["runs"].items():
        base, ses = split(pid)
        for g in r.get("suggestions") or []:
            for p in g.get("papers") or []:
                key = (p.get("id") or p.get("title") or "").lower().strip()
                if not key: continue
                papers.setdefault(key, {"id": p.get("id"), "title": p.get("title") or p.get("id"), "year": p.get("year"), "cited_by": p.get("cited_by"), "coll": bool(p.get("in_collection"))})
                cite[key][(s, ses)].add(base)
keys = sorted(papers, key=lambda k: -sum(len(v) for v in cite[k].values()))
idx = {k: i for i, k in enumerate(keys)}
matrix = [[[len(cite[k].get((s, x), ())) for x in "123"] for s in ORDER] for k in keys]
name = lambda base: who.get(f"{base} · s1", {}).get("name", base).replace(" (session 1)", "")
outcome = lambda base: who.get(f"{base} · s1", {}).get("outcome", "")
uniq = {}
for s in ORDER:
    per_ses, runs_any = {}, set()
    for x in "123":
        solo = [(k, next(iter(cite[k][(s, x)]))) for k in keys if len(cite[k].get((s, x), ())) == 1]
        per_ses[x] = {"papers": len(solo), "runs": len({b for _, b in solo}), "distinct": sum(1 for k in keys if cite[k].get((s, x)))}
    in_ses = {k: [x for x in "123" if cite[k].get((s, x))] for k in keys}
    setup_keys = [k for k in keys if in_ses[k]]
    solo3 = [(k, in_ses[k][0], next(iter(cite[k][(s, in_ses[k][0])]))) for k in setup_keys if sum(len(cite[k].get((s, x), ())) for x in "123") == 1]
    solo_all = [t for t in solo3 if sum(len(v) for v in cite[t[0]].values()) == 1]
    by_run = collections.defaultdict(list)
    for k, x, b in solo3: by_run[(b, x)].append([idx[k], k in {t[0] for t in solo_all}])
    uniq[s] = {"sessions": per_ses, "distinct": len(setup_keys), "in3": sum(len(in_ses[k]) == 3 for k in setup_keys), "in2": sum(len(in_ses[k]) == 2 for k in setup_keys),
               "in1": sum(len(in_ses[k]) == 1 for k in setup_keys), "solo3_papers": len(solo3), "solo3_runs": len(by_run), "solo_all_papers": len(solo_all),
               "solo_all_runs": len({(b, x) for _, x, b in solo_all}), "runs": 120,
               "list": sorted(([name(b), x, outcome(b), ps] for (b, x), ps in by_run.items()), key=lambda r: (-len(r[3]), r[0]))}
# ---------- 4. every linked score on a common footing (v1.2; needs analysis/eval40_headroom.json from headroom_eval40.py) ----------
common = None
hp = HERE / "eval40_headroom.json"
if hp.exists():
    J = json.loads(hp.read_text()); sp = J["spread"]; common = {"spread": {k: v["sd"] for k, v in sp.items()}, "agree": J["baseline_agree"], "setups": {}}
    for s in ORDER:
        by = collections.defaultdict(list)
        for r in J["rows"]:
            if r["setup"] == s and r["score"] in sp: by[r["score"]].append(r)
        rows = []
        for k, v in by.items():
            pp = collections.defaultdict(list)
            for r in v: pp[r["pid"]].append(r["signed"])
            vals = [st.mean(x) for x in pp.values()]; m = st.mean(vals); n = len(vals)
            half = _stats.t.ppf(.975, n - 1) * st.stdev(vals) / n ** .5 if n >= 3 else None
            h = [r for r in v if r["head"] is not None and r["head"] >= .02]; ex = [r for r in v if r["extra"] and r["extra"] > .5]
            rows.append({"score": k, "people": n, "sug": len(v), "mean": round(m, 4), "half": None if half is None else round(half, 4), "sd": sp[k]["sd"],
                         "head_n": len(h), "head_share": round(sum(r["signed"] for r in h) / sum(r["head"] for r in h), 3) if len(h) >= 8 else None,
                         "per_min": round(sum(r["signed"] for r in ex) / sum(r["extra"] for r in ex), 4) if ex else None})
        common["setups"][s] = sorted(rows, key=lambda r: -r["people"])
# ---------- 5. what the agent asked the router for (v1.3; analysis/eval40_asked.json from asked_eval40.py) ----------
asked = json.loads((HERE / "eval40_asked.json").read_text()) if (HERE / "eval40_asked.json").exists() else None

# ---------- 6. numbers for the Findings page ----------
ses_html = (REPO / "runs/eval40/sessions.html").read_text()
SD, _ = json.JSONDecoder().raw_decode(ses_html[re.search(r"const\s+D\s*=\s*", ses_html).end():])
KEEP = ["suggestions per run", "stops in our places", "stops not found by name", "stops at well-known places", "cited numbers matching measured (±0.02)", "citations fitting the person's outcome",
        "cited papers: median year", "cited papers: median Crossref citations", "share of citations to the top 3 papers", "cost per run, median", "extra min over budget, worst",
        "green change, mean", "noise change, mean (+ = quieter)", "dark minutes added, total", "tool calls, median"]
facts = {"sessions": {s: {x: {k: SD["batches"][s][x][k] for k in ("budget", "fixed", "places", "primary", "tradeoff", "per_run")} for x in "123"} for s in ORDER},
         "pairs": {s: SD["pairs"][s] for s in ORDER}, "summary": {s: {k: str(B[s]["summary"].get(k, "–")).split(" (")[0] if k.startswith("cited papers") else str(B[s]["summary"].get(k, "–")) for k in KEEP} for s in ORDER},
         "cost_total": round(sum(x["cost"] for x in SD["sessions"]), 2), "runs": sum(x["runs"] for x in SD["sessions"])}
DATA = {"version": VERSION, "common": common, "asked": asked, "facts": facts, "source": "evaluation runs, 14 Dec 2026", "order": ORDER, "label": LABEL, "min": MIN, "primary": primary, "trade": trade,
        "papers": [papers[k] for k in keys], "matrix": matrix, "uniq": uniq}
blob = json.dumps(DATA, ensure_ascii=False).replace("</", "<\\/")
out = HERE / "eval40_extra_charts.html"
out.write_text((HERE / "eval40_extra_template.html").read_text().replace("__DATA__", blob).replace("__VERSION__", VERSION))
if (HERE / "findings_template.html").exists():
    FD = {k: DATA[k] for k in ("version", "source", "order", "label", "primary", "trade", "uniq", "common", "asked", "facts")}
    (HERE / "findings.html").write_text((HERE / "findings_template.html").read_text().replace("__DATA__", json.dumps(FD, ensure_ascii=False).replace("</", "<\\/")).replace("__VERSION__", VERSION))
    print("wrote", HERE / "findings.html")

# ---------- 7. The pooled comparison page with two more tabs: these charts, and the findings ----------
# His page is taken as it is from git and only added to (one link in its tab bar per page, one section each showing the page in a
# frame), so it can be regenerated from a newer version of his page at any time. Inside the team repo it is written next to his
# page (runs/eval40/), where its links to each run's review page work once his branch is merged in; elsewhere, beside this script.
import os
in_repo = (HERE.parents[1] / "agent").exists()
plus = (REPO / "runs/eval40" if in_repo else HERE) / "compare-all-sessions-plus.html"
plus.parent.mkdir(parents=True, exist_ok=True)
rel = lambda f: os.path.relpath(HERE / f, plus.parent)
frame = lambda tab, title, lead, f: (f'<section data-tab="{tab}">\n<h2>{title}</h2><p class="lead">{lead} <a href="{rel(f)}" target="_blank">Open it on its own ↗</a></p>'
                                     f'<iframe src="{rel(f)}" title="{title}" loading="lazy" style="width:100%;height:calc(100vh - 150px);min-height:640px;border:1px solid #e2e6eb;border-radius:10px;background:#fff"></iframe>\n</section>\n')
page = html
a = '<a href="#citations">Citations</a>'; assert page.count(a) == 1
page = page.replace(a, a + '<a href="#extra">More charts</a><a href="#findings">Findings</a>')
assert page.count("</main>") == 1
page = page.replace("</main>", frame("extra", "More charts", "Primary scores, every score on a common footing, what the agent asked for, trade-offs and papers: recounted from this page's own data.", "eval40_extra_charts.html")
                    + frame("findings", "Findings", "What all of this shows, stated simply, with how sure we are of each point.", "findings.html") + "</main>")
plus.write_text(page); print("wrote", plus)
print(f"wrote {out} ({out.stat().st_size / 1e3:.0f} kB): {len(keys)} papers; trade-offs {trade['all']['n']}/{trade['all']['measured']}; primary {primary['people']}")
for s in ORDER: print(f"  {s:17s}", {k: v for k, v in uniq[s].items() if k not in ('list', 'sessions')}, uniq[s]['sessions'])
print("  top pairs (all):", trade["all"]["pairs"][:6], "| lost:", collections.Counter(trade["all"]["lost"]).most_common(6))
