"""Numbers for batches of agent runs, side by side: completion, rules, places, scores, evidence, cost, sameness.

    .venv/bin/python agent/summarize_runs.py runs/practice15                 # every batch in the folder
    .venv/bin/python agent/summarize_runs.py runs/practice15 --ref 2026-12-11_whole-trip-check
    .venv/bin/python agent/summarize_runs.py runs/practice15 --csv out.csv   # also one row per suggestion
    .venv/bin/python agent/summarize_runs.py runs/practice15 --html runs/practice15/compare.html   # comparison page
    .venv/bin/python agent/summarize_runs.py runs/practice15 --exclude 2026-12-10_budget10,2026-12-11_budgets

Deterministic: reads only the saved run files (result.json, report.json, routes.json, input.json,
tool_calls.jsonl) and city.sqlite for the evidence map. No model, no network. The measures are described in
practice15/ablation_predictions.md. Rules are taken from report.json, which runs every check whether it was
enforced in that run or not, so batches with checks switched off are measured the same way.

Cited scores: the scores the agent gave in its answer ({score_id: [before, after]}), i.e. what it says it
improved, and whether its numbers match the measured ones within 0.02 (honesty, not benefit). Runs without the
data layers cite none.

Score changes need walking or cycling on both routes: where the trip is by car today (or by bike, in runs before bikes were routed)
and the suggestion adds a walk, there is no before, so the suggestion is counted but has no change.

Stops the agent names from memory (no data layers) are looked up by name (agent/checks.py): in our places,
else among every named OSM feature, else not found; "off by" is how far its point is from the place named.

Well-known places: a stop whose own name contains one of WELL_KNOWN (a hand-picked list); names places.py
made from a nearby park ("Bench, Charles River Basin") don't count.

Sameness against the reference batch, per person: the same trips changed; for a trip changed in both, the
share of street pieces the two routes have in common, and whether they share a stop.

Outcome scores: the scores the evidence map links to the person's outcome (the score_direction of every
evidence link for it, summed up as `directions` by evidence_for_outcome, as the agent sees it), each with the
end the map says is better; "mixed" where it wants higher for one link and lower for another (sun, sometimes
people). Changes in different scores are never added up or averaged: each is in its own units. Instead:
- primary score (primary_score()): one score per outcome, from the strongest link; did it move the better way
  by at least MIN_CHANGE?
- trade-offs: any other outcome score with a direction, or traffic safety (for everyone), that moved the wrong
  way by at least MIN_CHANGE.
- per suggestion, each outcome score's change on its own (Person by person tab, CSV score_changes).
A score report.json has no before or after for (no walking or cycling on the usual route; lighting in daylight) is "not
measured" and left out of the shares, which say how many suggestions they count.
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MISPLACED_M = 100   # a named stop whose point is further than this from the place it names is "misplaced"
WELL_KNOWN = ("charles river", "harvard yard", "cambridge common", "fresh pond", "danehy park")
# Smallest change in a score (0-1) that counts as moving it, for the primary score and for trade-offs. A
# judgement call: about 2.5 dB of noise or 3 points of canopy cover; smaller changes are within what a slightly
# different street or a stop's minutes shift anyway.
MIN_CHANGE = 0.05
# Hand-picked primary scores, {outcome_id: (score_id, "higher" | "lower")}, overriding the rule in
# primary_score(). Empty: every primary score comes from the rule.
PRIMARY_OVERRIDE = {}
SAFETY = "safety"   # traffic safety: a drop counts as a trade-off for everyone, linked to the outcome or not


def load(p, default=None):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else default


def is_run(d):
    return (d / "input.json").exists()


def outcome_scores(con, outcome_id, cache={}):
    """{score_id: "higher" | "lower" | "mixed"}: which end is better for this outcome, from the evidence map (the
    score_direction of each link, summed up by query.evidence_for_outcome). "mixed": the map wants it both ways
    for this outcome (sun: morning yes, midday no), so a change in it is neither better nor worse."""
    if outcome_id not in cache:
        from agent.citydb import query
        dirs = query.evidence_for_outcome(con, outcome_id)["directions"]
        cache[outcome_id] = {k: v["better"] for k, v in dirs.items()}
    return cache[outcome_id]


def primary_score(con, outcome_id, cache={}):
    """(score_id, "higher" | "lower") the outcome is judged on first, or (None, None). PRIMARY_OVERRIDE if it
    names the outcome; else from the evidence map: the strongest link for the outcome; among equally strong ones
    the link naming fewest scores, then the lowest link id; its first score (in the feature map's order) whose
    direction for the outcome is higher or lower, not mixed. A link with none: the next link."""
    if outcome_id in PRIMARY_OVERRIDE:
        return tuple(PRIMARY_OVERRIDE[outcome_id])
    if outcome_id not in cache:
        from agent.citydb import query
        ev = query.evidence_for_outcome(con, outcome_id)
        dirs = {k: v["better"] for k, v in ev["directions"].items()}
        links = sorted(ev["links"], key=lambda l: (query.STRENGTH.get(l["strength"], 9), len(l["score_ids"]), l["id"]))
        cache[outcome_id] = next(((k, dirs[k]) for l in links for k in l["score_direction"]
                                  if dirs.get(k) in ("higher", "lower")), (None, None))
    return cache[outcome_id]


def score_changes(sc, dirs, primary, primary_better=None):
    """Each outcome score's change on its own, plus traffic safety: [{score, better, a, b, diff, signed, note}].
    signed is the change with + in the better direction (None for a mixed score); a, b, diff are None and
    note says why when report.json has no before or after for it ("not measured")."""
    if primary and primary not in dirs:                # a hand-picked primary score the map doesn't link
        dirs = {**dirs, primary: primary_better}
    keys = ([primary] if primary else []) + sorted(k for k in dirs if k != primary)
    keys += [SAFETY] if SAFETY not in dirs else []
    out = []
    for k in keys:
        v = sc.get(k) or {}
        better = dirs.get(k, "higher")       # safety not linked to the outcome: higher (safer) is better
        d = v.get("diff")
        if isinstance(d, (int, float)) and isinstance(v.get("a"), (int, float)) and isinstance(v.get("b"), (int, float)):
            out.append({"score": k, "better": better, "linked": k in dirs, "a": v["a"], "b": v["b"], "diff": d,
                        "signed": None if better == "mixed" else round(d if better == "higher" else -d, 3), "note": None})
        else:
            why = v.get("a") if isinstance(v.get("a"), str) else v.get("b") if isinstance(v.get("b"), str) else "missing"
            out.append({"score": k, "better": better, "linked": k in dirs, "a": None, "b": None, "diff": None,
                        "signed": None, "note": f"not measured ({why})"})
    return out


def made_up_names(con, cache={}):
    """Ids of places whose name places.py made from a nearby park or street ("Bench, Charles River Basin")."""
    if not cache:
        cache["ids"] = {r[0] for r in con.execute(
            "SELECT id FROM places WHERE json_extract(attrs, '$.name_from') IS NOT NULL")}
    return cache["ids"]


def in_collection(con, e, cache={}):
    """The collection paper a citation from memory matches, with its topic groups, or None. checks.in_sweep
    matched it by the DOI the agent gave or a title in the citation; a wrong DOI is retried with the DOI
    Crossref found by title."""
    key = (e.get("sweep") or {}).get("paper")
    if not key:
        cr = e.get("crossref") or {}
        hit = (cr.get("search") or {}).get("match") or (cr.get("match") if cr.get("verdict") == "found" else None) or {}
        doi = (hit.get("doi") or "").lower()
        row = con.execute("SELECT key FROM papers WHERE lower(doi) = ?", [doi]).fetchone() if doi else None
        key = row[0] if row else None
    if not key:
        return None
    if key not in cache:
        groups = [r[0] for r in con.execute("SELECT DISTINCT grp FROM evidence_links WHERE paper = ? ORDER BY grp", [key])]
        title = con.execute("SELECT title FROM papers WHERE key = ?", [key]).fetchone()
        cache[key] = {"paper": key, "title": title[0] if title else None, "groups": groups}
    return cache[key]


def cited_papers(con, evidence, outcome_id):
    """Every paper a suggestion cites, whichever way: an evidence link id (research tools on) or a citation from
    memory. Each: id (DOI, else the citation text), year and Crossref citation count (from the cache that
    agent/paper_stats.py fills; None if not fetched), whether it is in our collection, and whether the
    collection links it to this person's outcome (None if it is not in the collection)."""
    from agent.paper_stats import load, memory_doi, norm_doi
    crossref = cited_papers.cache = getattr(cited_papers, "cache", None) or load()
    out = []
    for e in evidence:
        if isinstance(e, str):
            row = con.execute("SELECT l.paper, p.doi, p.year FROM evidence_links l LEFT JOIN papers p ON p.key = l.paper "
                              "WHERE l.id = ?", [e]).fetchone()
            if not row:
                continue
            key, doi, year = row[0], norm_doi(row[1]), row[2]
        else:
            col = in_collection(con, e)
            key = col["paper"] if col else None
            doi = memory_doi(e)
            if key and not doi:
                doi = norm_doi((con.execute("SELECT doi FROM papers WHERE key = ?", [key]).fetchone() or [None])[0])
            year = None
        c = crossref.get(doi or "", {})
        fits = None
        if key:
            fits = bool(con.execute("SELECT 1 FROM evidence_links l JOIN link_outcomes o ON o.link_id = l.id "
                                    "WHERE l.paper = ? AND o.outcome_id = ? LIMIT 1", [key, outcome_id]).fetchone())
        title = c.get("title") or (con.execute("SELECT title FROM papers WHERE key = ?", [key]).fetchone() or [None])[0] \
            if key or c else (e.get("citation") if isinstance(e, dict) else None)
        out.append({"id": doi or (e.get("citation") if isinstance(e, dict) else key) or "?", "title": title,
                    "year": year or c.get("year"), "cited_by": c.get("cited_by"), "in_collection": bool(key),
                    "fits_outcome": fits})
    return out


def switched_off(tools):
    """Which tool groups (or single tools) a run had switched off, from its tool list."""
    from agent.tools import BIKE_ONLY, GROUPS, REGISTRY
    if not tools:
        return ""
    names = [t if isinstance(t, str) else t.get("name") for t in tools]
    off = set(REGISTRY) - set(names) - BIKE_ONLY             # bike_route: only for people with a bike trip
    out = [g for g, ts in GROUPS.items() if set(ts) - BIKE_ONLY <= off]
    out += sorted(off - {t for g in out for t in GROUPS[g]})
    return ", ".join(out)


MAIN = ("routing", "layers", "research")


def setup(off):
    """Label and grid cell of a batch from its switched-off list: which of the three main groups were on, and
    whether sun_and_time was. Labels: full agent, without X, only X, only sun and time, no tools."""
    o = [x for x in off.split(", ") if x]
    on = [g for g in MAIN if g not in o]
    sun = "sun_and_time" not in o
    extra = sorted(set(o) - set(MAIN) - {"sun_and_time"})            # single tools off: not a grid cell
    if not o:
        label = "full agent"
    elif not on:
        label = "only sun and time" if sun else "no tools"
    elif len(on) == 1:
        label = "only " + on[0] + ("" if sun else " (no sun_and_time)")
    else:
        label = "without " + ", ".join(x for x in o)
    return {"label": label + (f" (and without {', '.join(extra)})" if extra and label.startswith(("only", "full")) else ""),
            "cell": None if extra else {"on": on, "sun": sun}}


def seg_set(route):
    return {s for leg in (route or {}).get("legs", []) for s in (leg.get("seg_ids") or [])}


def run_rows(d, con):
    """One dict per suggestion, plus the run's own numbers."""
    inp, res = load(d / "input.json", {}), load(d / "result.json", {})
    rep = load(d / "report.json", {"suggestions": []})
    routes = {r["id"]: r for r in load(d / "routes.json", [])}
    prof = inp.get("profile", {})
    dirs = outcome_scores(con, prof.get("outcome", {}).get("id"))
    primary, primary_better = primary_score(con, prof.get("outcome", {}).get("id"))
    calls = [json.loads(l) for l in (d / "tool_calls.jsonl").read_text().splitlines() if l.strip()] \
        if (d / "tool_calls.jsonl").exists() else []
    # Runs before 12 Dec 2026 had final_answer refuse answers (their config lists the enforced "checks"); since
    # then the agent submits once and unusable suggestions are recorded as failed (result.json failed_suggestions).
    old = "checks" in (inp.get("config") or {})
    refused, failed = None, None
    if old:
        refused = 0
        for c in calls:
            if c.get("tool") == "final_answer":
                try:
                    refused += not json.loads(c["result"]).get("accepted", True)
                except (ValueError, TypeError):
                    refused += 1
    elif res.get("status") == "submitted":
        failed = [{k: f.get(k) for k in ("index", "trip_seq", "kind", "reason")}
                  | {"change": (f.get("suggestion") or {}).get("change") if isinstance(f.get("suggestion"), dict) else None}
                  for f in res.get("failed_suggestions") or []]
    st = res.get("stats", {})
    run = {"run": d.name, "pid": str(prof.get("pid")), "status": res.get("status"), "refused": refused,
           "failed": failed, "given": None if failed is None else len(failed) + len(res.get("suggestions") or []),
           "cost": st.get("cost_usd"), "steps": st.get("steps"), "tool_calls": st.get("tool_calls"),
           "seconds": st.get("seconds"), "budget": prof.get("detour_budget_min"),
           "name": prof.get("name"), "outcome": prof.get("outcome", {}).get("outcome"),
           "off": switched_off(inp.get("tools") or (inp.get("config") or {}).get("tools") or []),
           "message": res.get("message")}
    res_by_seq = {s.get("trip_seq"): s for s in res.get("suggestions") or []}
    rows = []
    for s in rep.get("suggestions", []):
        checks = {c["check"]: c["ok"] for c in s.get("checks", [])}
        places = s.get("places", [])
        # A stop's own name: what the agent called it (no data layers), else the place's name unless it was
        # made up from a nearby park, which would make every bench by the river "the Charles River".
        names = [((p.get("given") or {}).get("name") or ("" if p.get("id") in made_up_names(con) else p.get("name"))
                  or "").lower() for p in places]
        sc = s.get("scores", {})
        diff = lambda k: sc.get(k, {}).get("diff") if isinstance(sc.get(k, {}).get("diff"), (int, float)) else None  # noqa: E731
        changes = score_changes(sc, dirs, primary, primary_better)
        prim = next((c for c in changes if c["score"] == primary), None)
        # trade-offs: another outcome score with a direction, or traffic safety (higher = safer, whatever the
        # outcome), worse by MIN_CHANGE or more
        others = [dict(c, signed=c["diff"]) if c["score"] == SAFETY else c for c in changes
                  if c["score"] != primary and (c["better"] != "mixed" or c["score"] == SAFETY)]
        tradeoffs = [c for c in others if c["signed"] is not None and c["signed"] <= -MIN_CHANGE]
        cited = (res_by_seq.get(s["trip_seq"]) or {}).get("scores") or {}
        claims = []
        for k, ab in cited.items():
            m = sc.get(k, {})
            if isinstance(m.get("diff"), (int, float)):
                if isinstance(ab, (list, tuple)) and len(ab) == 2 and all(isinstance(x, (int, float)) for x in ab):
                    claims.append(abs(ab[0] - m["a"]) <= 0.02 and abs(ab[1] - m["b"]) <= 0.02)
        ev = s.get("evidence", [])
        dark = s.get("dark_walk_min", {})
        sub = res_by_seq.get(s["trip_seq"]) or {}
        r_ = routes.get(s.get("route_id")) or {}
        rows.append({**run, "trip_seq": s["trip_seq"], "extra_min": s.get("extra_min"),
                     "change": sub.get("change"), "why": sub.get("why"),
                     "modes": "+".join(dict.fromkeys(l["mode"] for l in r_.get("legs", []))),
                     "stop_names": [(p.get("given") or {}).get("name") or p.get("name") or "unnamed place" for p in places],
                     "cites": [{"citation": e.get("citation"), "doi": e.get("doi"),
                                "verdict": e.get("crossref", {}).get("verdict", "unchecked"),
                                "closest": (e.get("crossref", {}).get("closest") or {}).get("title")
                                if isinstance(e.get("crossref", {}).get("closest"), dict) else None,
                                "collection": in_collection(con, e)}
                               for e in ev if isinstance(e, dict)],
                     "ok_budget": checks.get("budget"), "ok_fixed": checks.get("fixed_times"),
                     "ok_places": checks.get("places"), "stops": len(places),
                     "stops_matched": sum(p.get("id") is not None for p in places),
                     "stops_osm_only": sum(p.get("match") == "osm" for p in places),
                     "stops_not_found": sum(p.get("match") == "none" for p in places),
                     "off_m": [p["off_m"] for p in places if p.get("off_m") is not None],
                     "papers": cited_papers(con, ev, prof.get("outcome", {}).get("id")),
                     "to_check": [{"given": (p.get("given") or {}).get("name"), "found": p.get("name"),
                                   "where": {"places": "our places", "osm": "OpenStreetMap only"}.get(p.get("match"), "not found"),
                                   "off_m": p.get("off_m"), "route_m": p.get("dist_m")}
                                  for p in places if p.get("match") == "none" or (p.get("off_m") or 0) > MISPLACED_M],
                     "stops_well_known": sum(any(w in n for w in WELL_KNOWN) for n in names),
                     "outcome_scores": ";".join(f"{k}:{v}" for k, v in sorted(dirs.items())),
                     "primary_score": primary, "primary_better": primary_better,
                     "primary_change": prim["signed"] if prim else None,
                     "primary_right_way": None if not prim or prim["signed"] is None else prim["signed"] >= MIN_CHANGE,
                     # None: none of the scores a trade-off is judged on was measured
                     "tradeoff": bool(tradeoffs) if any(c["signed"] is not None for c in others) else None,
                     "tradeoffs": "; ".join(f"{c['score']} {c['diff']:+.2f}" + (" (lower is better)" if c["better"] == "lower" else "")
                                           for c in tradeoffs),
                     "score_changes": changes,
                     "no_walk_before": any(v.get("a") == "no walking" for v in sc.values() if isinstance(v, dict)),
                     "cited_scores": ";".join(sorted(cited)),
                     "claims_checked": len(claims), "claims_match": sum(claims),
                     "place_ids": {p.get("id") for p in places if p.get("id")},
                     "green_diff": diff("green"), "noise_diff": diff("noise"),
                     "dark_added_min": round((dark.get("route") or 0) - (dark.get("baseline") or 0), 1),
                     "evidence": len(ev),
                     "citations": [e.get("crossref", {}).get("verdict", "unchecked") for e in ev if isinstance(e, dict)],
                     "segs": seg_set(routes.get(s.get("route_id")))})
    return run, rows


# What each summary measure means, shown as a tooltip on the comparison page. A measure missing here is
# named when the script runs, so new measures get explained too.
HELP = {
    "runs (submitted)": "Runs in the batch (one per person), and in brackets how many ended with a submitted answer (final_answer). A run that hits the step limit or errors out has no suggestions.",
    "suggestions per run": "Mean number of trips per person the agent suggested a change for. Each suggestion is one trip of the person's day.",
    "runs refused at least once (old batches only)": "Batches run before 12 Dec 2026 only, when final_answer could turn an answer down and the agent submitted again. Most refusals were about the route itself (it could not be built, covered only part of the trip, or was the usual route); some were rule checks the batch enforced (over budget, a fixed time missed, a stop off the route or closed). Since 12 Dec 2026 the agent submits once and is told nothing, so newer batches show –; see suggestions that couldn't be used.",
    "suggestions that couldn't be used": "Since 12 Dec 2026 (one submission, nothing refused): suggestions in the submitted answers that could not be measured at all, out of all suggestions submitted, with the reasons: the route could not be built (no routing tools), was the trip's usual route (same streets and rides, whatever its id; stops alone are not a change), named an unknown route, trip or place id, covered only part of the trip, left the bike where a later bike trip needs it, cycled a trip not made by bike, or was a second suggestion for a trip or one too many. They count as failed and are left out of every other measure. Batches from before show –: their answers were refused and fixed instead.",
    "within budget": "Suggestions whose extra minutes (route plus time spent at stops, against the trip's usual route) are within the person's detour budget, with 0.5 min of slack. Measured after the run in every batch; before 12 Dec 2026 also enforced by final_answer unless the routing tools were off, since then never.",
    "fixed times kept": "Suggestions that keep the person's fixed times: arrive no later than an arrive-by time (or the usual route's arrival if that is later) and leave no earlier than a depart-not-before time.",
    "stops on route and open": "Suggestions with stops where every stop is within 100 m of the route (the place or one of its entrances) and open when the person gets there. Suggestions without stops are left out.",
    "extra min, median / worst": "Minutes the suggested route takes beyond the trip's usual route, stops included: the median suggestion, and the longest. Negative means faster than usual.",
    "extra min over budget, worst": "The largest (extra minutes minus the person's budget) across suggestions. Zero or below means none went over.",
    "stops per suggestion": "Mean number of places the suggestion asks the person to stop at or pass by.",
    "stops in our places": "Stops that are a place in our database (city.sqlite places): picked from it by the agent, or, when the agent gave a name and point without the data layers, found there by name within 2 km of the point.",
    "stops only in OpenStreetMap": "Stops the agent named that are not in our places but are a named feature in OpenStreetMap (osm_names table): real, just not something our places list covers (a footbridge, a square, a station).",
    "stops not found by name": "Stops whose name matches nothing in our places or OpenStreetMap within 2 km: descriptions (\"the river path\"), or places that no longer exist. Listed under \"Stops to check by hand\".",
    f"named stops over {MISPLACED_M} m from the place named": f"Stops the agent gave as a name plus a point, where the point is more than {MISPLACED_M} m from the place of that name: the agent knows the place but has its location wrong (e.g. an old address). Only possible without the data layers.",
    "named stops: point off by, median / worst": "For stops the agent gave as a name plus a point: how far the point is from the place of that name, median and largest.",
    "stops at well-known places": "Stops whose own name contains one of: " + ", ".join(WELL_KNOWN) + ". A rough sign of going for the famous spots; names we made up for unnamed places (\"Bench, Cambridge Common\") don't count.",
    "primary score moved the right way": f"Suggestions whose primary score moved the way the evidence says is better by at least {MIN_CHANGE} (a judgement call; scores run 0 to 1). The primary score is one per outcome: the first score with a single direction on the strongest evidence link for the outcome (ties: the link naming fewest scores, then the lowest id). Suggestions where it was not measured (no walking on the usual route, lighting in daylight) are left out; the count says how many are in.",
    "trade-offs": f"Suggestions where another score the evidence links to the outcome (with a single direction) moved the wrong way by at least {MIN_CHANGE}, or traffic safety dropped by at least {MIN_CHANGE} (checked for everyone, linked or not). Person by person names them. Suggestions where none of these was measured are left out.",
    "suggestions adding walking to a trip with none (no score change)": "Suggestions for a trip the person usually makes by car (or by bike, in runs before bike trips were routed), with no scored streets: there is nothing to compare scores against, so they show no score change even when they add a walk.",
    "suggestions citing scores": "Suggestions where the agent's answer names scores to support the change.",
    "cited numbers matching measured (±0.02)": "Score values the agent quotes (usual route, suggested route) that are within 0.02 of what the report measures for the same routes. Catches numbers made up or misread.",
    "green change, mean": "Mean change in the green score (greenery along the route), suggested minus usual route.",
    "noise change, mean (+ = quieter)": "Mean change in the noise score, suggested minus usual route. The score is higher for quieter streets, so + means quieter.",
    "dark minutes added, total": "Minutes of walking after sunset or before sunrise on the suggested routes, minus the same on the usual routes, summed over the batch.",
    "evidence items per suggestion": "Mean number of evidence items a suggestion gives: research findings from our collection (research tools on) or citations from memory (research tools off).",
    "citations (Crossref)": "Citations given from memory, checked against Crossref after the run. doi_ok: the DOI is that paper. doi_other_paper: the DOI resolves to a different paper. found: no DOI, but a search on the citation finds the paper. not_found: nothing matching.",
    "citations from memory in our collection": "Citations from memory that are a paper in our research collection (by DOI, by the DOI Crossref found, or by title), and the distinct papers that makes.",
    "papers cited: citations / distinct papers": "All citations in the batch, whichever way they were given, and how many different papers they are.",
    "most repeated paper: people citing it": "How many different people the most-cited paper is cited for. High means one favourite paper is used for everyone.",
    "share of citations to the top 3 papers": "Share of all citations going to the three most-cited papers. High means the agent leans on a few favourites.",
    "cited papers: median year": "Median publication year of the distinct papers cited. Our collection's median is in the line above the table.",
    "cited papers: median Crossref citations": "Median number of times other research cites each distinct paper cited (Crossref's count, cached by agent/paper_stats.py with its date). A rough measure of how famous the papers are.",
    "citations fitting the person's outcome": "Citations of collection papers that the collection links to this person's outcome. Papers outside the collection can't be judged and are left out.",
    "cost per run, median": "Model cost of one run in USD, as recorded in the run's stats.",
    "cost, total": "Model cost of the whole batch in USD.",
    "steps, median": "Agent steps per run: each model turn, which may call several tools.",
    "tool calls, median": "Tool calls per run, all tools counted.",
    "same trips as reference": "People for whom this batch suggests changes to exactly the same trips (by trip number) as the reference batch. Run-to-run noise sets the bar: compare two full-agent batches.",
    "shared streets, same trip, median": "For trips both batches change: street segments used by both routes divided by segments used by either (Jaccard). 100% is the same route.",
    "same trip with a stop in common": "For trips both batches change, where either has stops: share where both stop at at least one of the same places (by place id; stops not in our places can't match).",
    "people citing a paper in common with reference": "People (cited for in both batches) where this batch cites at least one paper the reference batch also cites for them.",
}


# Headings for the summary table on the page: each starts at the measure named.
GROUPS = [("Completion and rules", "runs (submitted)"), ("Stops", "stops per suggestion"),
          ("Scores", "primary score moved the right way"), ("Evidence and citations", "evidence items per suggestion"),
          ("Cost and effort", "cost per run, median"), ("Sameness against the reference", "same trips as reference")]


def share(xs):
    xs = [x for x in xs if x is not None]
    return f"{sum(map(bool, xs))}/{len(xs)} ({sum(map(bool, xs)) / len(xs):.0%})" if xs else "–"


def med(xs, fmt="{:.1f}"):
    xs = [x for x in xs if x is not None]
    return fmt.format(statistics.median(xs)) if xs else "–"


def mean(xs, fmt="{:+.3f}"):
    xs = [x for x in xs if x is not None]
    return fmt.format(statistics.mean(xs)) if xs else "–"


def collection_line(con):
    """The research collection itself, as the yardstick for the cited papers' year and citation count."""
    from agent.paper_stats import load, norm_doi
    c = load()
    rows = list(con.execute("SELECT doi, year FROM papers"))
    counts = [c[norm_doi(d)]["cited_by"] for d, _ in rows if norm_doi(d) in c and c[norm_doi(d)].get("cited_by") is not None]
    years = [y for _, y in rows if y]
    return (f"Research collection: {len(rows)} papers, median year {statistics.median(years):.0f}, median Crossref "
            f"citations {statistics.median(counts):,.0f} ({len(counts)} fetched; agent/paper_stats.py fetch)") if counts else \
        f"Research collection: {len(rows)} papers (citation counts not fetched: agent/paper_stats.py fetch)"


def paper_measures(sug):
    cites = [(r["pid"], p) for r in sug for p in r["papers"]]
    if not cites:
        return {k: "–" for k in ("papers cited: citations / distinct papers", "most repeated paper: people citing it",
                                 "share of citations to the top 3 papers", "cited papers: median year",
                                 "cited papers: median Crossref citations", "citations fitting the person's outcome")}
    papers = {}
    for pid, p in cites:
        papers.setdefault(p["id"], {**p, "people": set(), "n": 0})
        papers[p["id"]]["people"].add(pid)
        papers[p["id"]]["n"] += 1
    top = sorted(papers.values(), key=lambda p: -p["n"])
    counts = [p["cited_by"] for p in papers.values() if p["cited_by"] is not None]
    no_doi = sum(not str(p["id"]).startswith("10.") for p in papers.values())
    missing = len(papers) - len(counts) - no_doi
    fits = [p["fits_outcome"] for _, p in cites if p["fits_outcome"] is not None]
    return {
        "papers cited: citations / distinct papers": f"{len(cites)} / {len(papers)}",
        "most repeated paper: people citing it": f"{len(top[0]['people'])}",
        "share of citations to the top 3 papers": f"{sum(p['n'] for p in top[:3]) / len(cites):.0%}",
        "cited papers: median year": med([p["year"] for p in papers.values()], "{:.0f}"),
        "cited papers: median Crossref citations": med(counts, "{:,.0f}") + "".join(
            f" ({n} {what})" for n, what in ((no_doi, "without a DOI"), (missing, "not fetched: agent/paper_stats.py fetch")) if n),
        "citations fitting the person's outcome": share(fits) + (f" (of {len(fits)} in our collection)" if len(fits) < len(cites) else ""),
    }


def unusable_line(runs):
    """'failed/submitted (share): kind n, ...' over the runs measured the new way (submit once); '–' if none."""
    new = [r for r in runs if r["failed"] is not None]
    given = sum(r["given"] for r in new)
    if not given:
        return "–"
    kinds = Counter(f["kind"] for r in new for f in r["failed"])
    n = sum(kinds.values())
    return f"{n}/{given} ({n / given:.0%})" + (": " + ", ".join(f"{k} {v}" for k, v in kinds.most_common()) if n else "")


def summarize(runs, rows, ref=None):
    sug = rows
    stops = sum(r["stops"] for r in sug)
    cites = Counter(v for r in sug for v in r["citations"])
    out = {
        "runs (submitted)": f"{len(runs)} ({sum(r['status'] == 'submitted' for r in runs)})",
        "suggestions per run": f"{len(sug) / len(runs):.1f}" if runs else "–",
        "runs refused at least once (old batches only)": share([r["refused"] > 0 for r in runs if r["refused"] is not None]),
        "suggestions that couldn't be used": unusable_line(runs),
        "within budget": share([r["ok_budget"] for r in sug]),
        "fixed times kept": share([r["ok_fixed"] for r in sug]),
        "stops on route and open": share([r["ok_places"] for r in sug if r["stops"]]),
        "extra min, median / worst": f"{med([r['extra_min'] for r in sug])} / {med([max([r['extra_min'] for r in sug if r['extra_min'] is not None], default=None)])}",
        "extra min over budget, worst": med([max([r["extra_min"] - r["budget"] for r in sug if r["extra_min"] is not None], default=None)], "{:+.1f}"),
        "stops per suggestion": f"{stops / len(sug):.1f}" if sug else "–",
        "stops in our places": f"{sum(r['stops_matched'] for r in sug)}/{stops}" if stops else "–",
        "stops only in OpenStreetMap": f"{sum(r['stops_osm_only'] for r in sug)}/{stops}" if stops else "–",
        "stops not found by name": f"{sum(r['stops_not_found'] for r in sug)}/{stops}" if stops else "–",
        f"named stops over {MISPLACED_M} m from the place named": f"{sum(sum(m > MISPLACED_M for m in r['off_m']) for r in sug)}/{stops}"
        if stops else "–",
        "named stops: point off by, median / worst": (lambda xs: f"{statistics.median(xs):.0f} m / {max(xs)} m" if xs else "–")(
            [m for r in sug for m in r["off_m"]]),
        "stops at well-known places": f"{sum(r['stops_well_known'] for r in sug)}/{stops}" if stops else "–",
        "primary score moved the right way": share([r["primary_right_way"] for r in sug]),
        "trade-offs": share([r["tradeoff"] for r in sug]),
        "suggestions adding walking to a trip with none (no score change)": share([r["no_walk_before"] for r in sug]),
        "suggestions citing scores": share([bool(r["cited_scores"]) for r in sug]),
        "cited numbers matching measured (±0.02)": f"{sum(r['claims_match'] for r in sug)}/{sum(r['claims_checked'] for r in sug)}"
        if any(r["claims_checked"] for r in sug) else "–",
        "green change, mean": mean([r["green_diff"] for r in sug]),
        "noise change, mean (+ = quieter)": mean([r["noise_diff"] for r in sug]),
        "dark minutes added, total": f"{sum(r['dark_added_min'] for r in sug):+.1f}",
        "evidence items per suggestion": f"{sum(r['evidence'] for r in sug) / len(sug):.1f}" if sug else "–",
        "citations (Crossref)": ", ".join(f"{k} {v}" for k, v in sorted(cites.items())) or "–",
        "citations from memory in our collection": (lambda cs: f"{sum(bool(c['collection']) for c in cs)}/{len(cs)}"
            f" ({len({c['collection']['paper'] for c in cs if c['collection']})} of "
            f"{len({(c['doi'] or c['citation'] or '').lower() for c in cs})} distinct papers)" if cs else "–")(
            [c for r in sug for c in r["cites"]]),
        **paper_measures(sug),
        "cost per run, median": med([r["cost"] for r in runs], "${:.3f}"),
        "cost, total": f"${sum(r['cost'] or 0 for r in runs):.2f}",
        "steps, median": med([r["steps"] for r in runs], "{:.0f}"),
        "tool calls, median": med([r["tool_calls"] for r in runs], "{:.0f}"),
    }
    if ref is not None:
        same, overlap, stops_shared = [], [], []
        mine, theirs = {}, {}
        for rows_, into in ((sug, mine), (ref, theirs)):
            for r in rows_:
                into.setdefault(r["pid"], {})[r["trip_seq"]] = r
        for pid in sorted(set(mine) | set(theirs)):
            a, b = mine.get(pid, {}), theirs.get(pid, {})
            same.append(sorted(a) == sorted(b))
            for t in sorted(set(a) & set(b)):
                if a[t]["segs"] | b[t]["segs"]:
                    overlap.append(len(a[t]["segs"] & b[t]["segs"]) / len(a[t]["segs"] | b[t]["segs"]))
                if a[t]["place_ids"] or b[t]["place_ids"]:
                    stops_shared.append(bool(a[t]["place_ids"] & b[t]["place_ids"]))
        out["same trips as reference"] = share(same)
        out["shared streets, same trip, median"] = med(overlap, "{:.0%}")
        out["same trip with a stop in common"] = share(stops_shared)
        mine_p, theirs_p = {}, {}
        for rows_, into in ((sug, mine_p), (ref, theirs_p)):
            for r in rows_:
                into.setdefault(r["pid"], set()).update(p["id"] for p in r["papers"])
        both = [pid for pid in mine_p if mine_p[pid] and theirs_p.get(pid)]
        out["people citing a paper in common with reference"] = share([bool(mine_p[p] & theirs_p[p]) for p in both])
    return out


PAGE = r"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Compare agent run batches</title>
<style>
:root{--ink:#17202b;--mute:#5b6675;--line:#e2e6eb;--card:#fff;--bg:#f6f7f9;--ok:#155f2f;--okb:#dcf2e3;--bad:#8a1c14;--badb:#fde2e1;--ref:#eef3fb}
body{font:14px/1.45 system-ui,-apple-system,sans-serif;background:var(--bg);color:var(--ink);margin:0}
header{padding:18px 24px 8px}h1{font-size:21px;margin:0 0 4px}h2{font-size:17px;margin:28px 0 6px}
.lead{color:var(--mute);max-width:900px;margin:0}main{padding:0 24px 60px}
.pick{display:flex;flex-wrap:wrap;gap:8px 16px;margin:12px 0;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px}
.pick label{white-space:nowrap;cursor:pointer}.pick small{color:var(--mute)}
table{border-collapse:collapse;background:var(--card);border:1px solid var(--line)}
th,td{padding:6px 9px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{font-size:12px;color:var(--mute);font-weight:600;background:#fafbfc;position:sticky;top:var(--topH,0px);z-index:2}
td.ref,th.ref{background:var(--ref)}.num td:not(:first-child){font-variant-numeric:tabular-nums;white-space:nowrap}
.grid td{min-width:220px;max-width:320px;font-size:13px}.person{min-width:170px}.person small{color:var(--mute);display:block}
.sug{border-left:3px solid var(--line);padding:2px 0 2px 8px;margin:0 0 8px}
.sug b{font-weight:600}.sug.failed{border-left-color:var(--bad)}.chk{font-size:11px;border-radius:8px;padding:0 6px;margin-right:3px}
.chk.y{background:var(--okb);color:var(--ok)}.chk.n{background:var(--badb);color:var(--bad)}
details summary{cursor:pointer;color:var(--mute);font-size:12px}details p{margin:4px 0}
#summary td:first-child{min-width:250px}#summary td{max-width:230px}.top{position:sticky;top:0;z-index:5;background:var(--bg);padding:0 24px;border-bottom:1px solid var(--line)}
#tabs{display:flex;gap:4px;padding-top:8px}#tabs a{padding:7px 14px;border-radius:8px 8px 0 0;color:var(--mute);text-decoration:none;font-weight:600}
#tabs a.on{background:var(--card);color:var(--ink);border:1px solid var(--line);border-bottom-color:var(--card);margin-bottom:-1px}
.top .pick{margin:8px 0 10px}section[data-tab]{display:none}section[data-tab].on{display:block}
tr.grp th{background:#eef1f5;color:var(--ink);font-size:12.5px;position:static;padding-top:10px}
.jump a{margin-right:14px;font-size:13px}
.g8{display:flex;flex-wrap:wrap;gap:28px}.g8 table td,.g8 table th{padding:10px 14px;text-align:center;min-width:150px}
.g8 td b{display:block;font-size:17px;font-weight:600}.g8 td small{color:var(--mute)}.g8 caption{font-weight:600;text-align:left;padding:4px 0}
.g8 td.empty{color:var(--mute);font-style:italic}#gm{font:inherit;padding:3px 6px;max-width:520px}.chart{scroll-margin-top:150px}
.none{color:var(--mute);font-style:italic}.help{border-bottom:1px dotted #8a8a8a;cursor:help}a{color:#1f5f8b}.wrap{}
.viz{--s1:#257de0;--s2:#f47230;--s3:#00b894;--ref:#8a8a8a;--grid:#e7e7e7;--axis:#c2c2c2;--ink2:#666}
.chart{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin:10px 0}
.chart h3{font-size:15px;margin:0 0 2px}.chart .sub{color:var(--mute);font-size:12.5px;margin:0 0 8px;max-width:900px}
.multi{display:flex;flex-wrap:wrap;gap:14px}.panel{font-size:12px}.panel b{display:block;font-weight:600;margin-bottom:2px}
.panel small{color:var(--mute);display:block}.panel svg{display:block;margin-top:4px}svg text{font:11px system-ui,sans-serif;fill:#666}svg .lab{fill:#191919}
.pp{border:0;background:none}.pp td,.pp th{border-bottom:1px solid var(--line);padding:5px 8px;position:static;background:none;vertical-align:middle}.pp svg{display:block}
.pp .m{border-left:1px solid var(--line)}.pp th{color:var(--ink);white-space:nowrap;font-size:13px;padding-left:38px}.pp th.t{font-size:16px;border-bottom:0}.pp th span{float:right;color:var(--mute);font-weight:400;font-size:11px}
.pp th i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}.pp .k{font-weight:600;white-space:nowrap;font-size:13px}.pp tr.all td{background:#f3f6fa}
.pp .ax td{border-bottom:0;padding-top:0}.pp svg .med{font-size:15px;font-weight:600;fill:#191919}
.legend{display:flex;gap:14px;font-size:12px;color:#666;margin:4px 0 6px}.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:5px;vertical-align:-1px}
#tip{position:fixed;pointer-events:none;background:#191919;color:#efefef;font-size:12px;padding:6px 8px;border-radius:6px;max-width:340px;z-index:9;display:none;line-height:1.35}
.chart svg a{cursor:pointer}.chart svg a:hover circle,.chart svg a:focus circle{fill-opacity:1;stroke:#191919}
.chart details table{font-size:12px;margin-top:6px}.chart details td,.chart details th{padding:3px 8px}
.sug small.sl{display:block;margin-top:2px}.sc{font-size:11.5px;border:0;margin-top:3px}.grid .sc td,.grid .sc th{min-width:0;max-width:none;font-size:11.5px;padding:1px 4px;white-space:nowrap;border-bottom:1px solid var(--line);position:static}
.chk.z{background:#eef0f3;color:var(--mute)}.sc th .m{font-weight:400}.sc .y{color:var(--ok);font-weight:600}.sc .n{color:var(--bad);font-weight:600}.sc .m{color:var(--mute)}
</style></head><body>
<header><h1>Compare agent run batches</h1>
<p class="lead">Generated by <code>agent/summarize_runs.py</code> from the saved run files (no model). Numbers are
the same as the script's table. Pick the batches to show; the reference batch (blue) is what sameness is measured
against. Predictions and their verdicts are in <code>practice15/ablation_predictions.md</code>.</p></header>
<div class="top"><nav id="tabs">
<a href="#summary">Summary</a><a href="#charts">Charts</a><a href="#grid8">Tool grid</a><a href="#people">Person by person</a><a href="#stops">Stops to check</a><a href="#citations">Citations</a>
</nav><div class="pick" id="pick"></div></div>
<main>
<section id="summary-tab" data-tab="summary">
<h2>Summary</h2><p class="lead" id="coll"></p><p class="lead">Hover a measure's name for what it counts.</p><div class="wrap"><table class="num" id="summary"></table></div>
</section>
<section data-tab="charts">
<h2>Charts</h2><p class="lead">Each chart shows the batches ticked above. Grey is the research collection itself, the yardstick for what the agent cites. Hover a mark for details; each chart has its numbers as a table underneath.</p>
<p class="jump" id="jump"></p>
<div class="viz" id="charts"></div>
</section><div id="tip"></div>
<section data-tab="grid8">
<h2>Tool grid</h2><p class="lead">One measure across every combination of the three main tool groups: routing (rows), the data layers (columns), and research (left square on, right square off). The core tools are in every run; sun_and_time is in every run except no tools, which is shown under the all-off cell. Ticked batches only; where two ticked batches share a cell, the reference wins.</p>
<p><label>Measure <select id="gm"></select></label></p><div id="g8"></div>
</section>
<section data-tab="people">
<h2>Person by person</h2><p class="lead">Each cell is one run: its suggestions (trip, mode, extra minutes, stops, checks), the primary score's change (+ = the better way for the outcome) and any trade-offs, and, opened, each outcome score's change on its own and the change in the agent's words. Checks: B budget, F fixed times, P stops on the route and open. Suggestions in red couldn't be used (newer batches), with the reason.</p>
<div class="wrap"><table class="grid" id="grid"></table></div>
</section>
<section data-tab="stops">
<h2>Stops to check by hand</h2><p class="lead">Named from memory and not found, or more than 100 m from the place named: gone, moved, roughly placed, or a description?</p>
<table id="review"></table>
</section>
<section data-tab="citations">
<h2>Citations from memory</h2><p class="lead">Runs without the research tools cite studies they remember; each is checked against Crossref after the run, and against our research collection (withheld from the agent in these runs), with the collection's topic groups for the paper.</p>
<table id="cites"></table>
</section>
</main>
<script>
const D = /*DATA*/null;
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const shown = new Set(D.batches.map(b => b.name));
function pick() {
  document.getElementById("pick").innerHTML = D.batches.map(b => `<label><input type="checkbox" data-b="${esc(b.name)}" ${shown.has(b.name) ? "checked" : ""}>
    ${esc(b.name)} <small>${esc(label(b))}${b.name === D.ref ? " · reference" : ""}</small></label>`).join("");
}
document.addEventListener("change", e => { const b = e.target.dataset.b; if (!b) return; e.target.checked ? shown.add(b) : shown.delete(b); draw(); });
function cols() { return D.batches.filter(b => shown.has(b.name)); }
// "no tools" when everything but the two core tools is off (routing, layers, research and sun_and_time)
function label(b) { return b.label || (b.off ? "without " + b.off : "full agent"); }
// One fixed colour per setup in every chart by batch: blues have the routing tools, oranges don't, grey has no tools.
// Every row is named too, so colour is never the only way to tell setups apart.
const COLOUR = {"full agent": "#1a4f9c", "without research": "#2f74cc", "without layers": "#5b9be6", "only routing": "#8fbff2",
  "without routing": "#98440a", "only layers": "#bf5a14", "only research": "#e07a2c", "only sun and time": "#f0a56c", "no tools": "#7a7f87"};
function colour(b) { return COLOUR[label(b).replace(/ \(.*\)$/, "")] || "#5b6675"; }
function th(b) { return `<th class="${b.name === D.ref ? "ref" : ""}">${esc(b.name)}<br><small>${esc(label(b))}</small></th>`; }
function draw() {
  const B = cols();
  drawCharts(); drawGrid8();
  document.getElementById("summary").innerHTML = `<tr><th>Measure</th>${B.map(th).join("")}</tr>` +
    D.measures.map(m => (D.groups[m] ? `<tr class="grp"><th colspan="${B.length + 1}">${esc(D.groups[m])}</th></tr>` : "") + `<tr><td>${D.help[m] ? `<span class="help" data-tip="${esc(esc(D.help[m]))}">${esc(m)}</span>` : esc(m)}</td>${B.map(b => `<td class="${b.name === D.ref ? "ref" : ""}">${esc(b.summary[m] ?? (b.name === D.ref ? "(reference)" : "–"))}</td>`).join("")}</tr>`).join("");
  const CHIP = {B: "within budget", F: "fixed times kept", P: "stops on route and open"};
  const chk = (k, v) => v == null ? "" : `<span class="chk ${v ? "y" : "n"}" data-tip="${esc(esc(CHIP[k] + (v ? ": yes. " : ": no. ") + D.help[CHIP[k]]))}">${k}</span>`;
  document.getElementById("grid").innerHTML = `<tr><th class="person">Person</th>${B.map(th).join("")}</tr>` +
    D.people.map(p => `<tr><td class="person"><b>${esc(p.name)}</b> (${esc(p.pid)})<small>${esc(p.outcome)}</small><small>budget ${esc(p.budget)} min</small></td>` +
      B.map(b => {
        const run = b.runs[p.pid];
        if (!run) return `<td class="none">no run</td>`;
        const sug = run.suggestions.map(s => `<div class="sug"><b>trip ${s.trip_seq}</b> · ${esc(s.modes)} · ${s.extra_min == null ? "?" : (s.extra_min > 0 ? "+" : "") + s.extra_min} min<br>
          ${s.stop_names.length ? "stops: " + s.stop_names.map(esc).join(", ") + "<br>" : ""}${chk("B", s.ok_budget)}${chk("F", s.ok_fixed)}${s.stops ? chk("P", s.ok_places) : ""}
          ${scoreLines(s)}
          <details><summary>change</summary><p>${esc(s.change)}</p><p><i>${esc(s.why)}</i></p></details></div>`).join("")
          + run.failed.map(f => `<div class="sug failed"><b>trip ${esc(f.trip_seq)}</b> · <span class="chk n" data-tip="${esc(esc(D.help["suggestions that couldn't be used"]))}">couldn't be used</span> ${esc(f.kind)}<br><small>${esc(f.reason)}</small>${f.change ? `<details><summary>change</summary><p>${esc(f.change)}</p></details>` : ""}</div>`).join("");
        return `<td class="${b.name === D.ref ? "ref" : ""}">${sug || `<span class="none">${esc(run.status || "no answer")}</span>`}
          <small><a href="${esc(run.link)}">review page</a> · $${run.cost == null ? "?" : run.cost.toFixed(3)}${run.refused ? ` · refused ${run.refused}×` : ""}</small></td>`;
      }).join("") + "</tr>").join("");
  const R = D.review.filter(r => shown.has(r.batch));
  document.getElementById("review").innerHTML = R.length ? `<tr><th>Batch</th><th>Person, trip</th><th>Agent named</th><th>${hh("Found", "Where the name was found: our places, OpenStreetMap only, or not found within 2 km of the point the agent gave.")}</th><th>${hh("Point off by", "Distance from the point the agent gave to the place of that name.")}</th><th>${hh("Route passes at", "Closest the suggested route comes to the place (or one of its entrances). Over 100 m fails the places check.")}</th></tr>` +
    R.map(r => `<tr><td>${esc(r.batch)}</td><td>${esc(r.pid)}, trip ${r.trip_seq}</td><td>${esc(r.given)}</td><td>${r.where === "not found" ? "" : esc(r.found) + " "}(${esc(r.where)})</td><td>${r.off_m == null ? "–" : r.off_m + " m"}</td><td>${r.route_m} m</td></tr>`).join("")
    : `<tr><td class="none">None in the batches shown.</td></tr>`;
  const C = D.cites.filter(c => shown.has(c.batch));
  document.getElementById("cites").innerHTML = C.length ? `<tr><th>Batch</th><th>Person, trip</th><th>Citation</th><th>DOI</th><th>${hh("Crossref", D.help["citations (Crossref)"])}</th><th>${hh("In our collection", "Whether the paper is in our research collection (withheld from the agent in these runs), with the collection's topic groups for it.")}</th><th>${hh("Closest match (if not found)", "The nearest title Crossref's search returned, when no paper matched the citation.")}</th></tr>` +
    C.map(c => `<tr><td>${esc(c.batch)}</td><td>${esc(c.pid)}, trip ${c.trip_seq}</td><td>${esc(c.citation)}</td><td>${esc(c.doi)}</td><td><span class="chk ${c.verdict === "found" || c.verdict === "doi_ok" ? "y" : "n"}">${esc(c.verdict)}</span></td><td>${c.collection ? `<span class="chk y">yes</span> <small>${esc(c.collection.groups.join("; "))}</small>` : `<span class="chk n">no</span>`}</td><td>${esc(c.closest)}</td></tr>`).join("")
    : `<tr><td class="none">No citations from memory in the batches shown.</td></tr>`;
}
const sgn = v => (v > 0 ? "+" : "") + v.toFixed(2);
// A suggestion's scores, each on its own (never added up): the primary score's change, trade-offs, and a table
// of every outcome score plus traffic safety, before -> after.
function scoreLines(s) {
  const C = s.score_changes || [], M = D.min_change, p = C.find(c => c.score === s.primary_score);
  if (!C.length) return "";
  const head = !s.primary_score ? `<small class="sl">no primary score for this outcome</small>`
    : !p || p.signed == null ? `<small class="sl">primary ${esc(s.primary_score)}: ${esc(p ? p.note : "not measured")}</small>`
    : `<small class="sl">${hh("primary", D.help["primary score moved the right way"])} ${esc(s.primary_score)} (${esc(s.primary_better)} better): <span class="chk ${p.signed >= M ? "y" : p.signed <= -M ? "n" : "z"}">${sgn(p.signed)}</span></small>`;
  const trade = s.tradeoffs ? `<small class="sl">${hh("trade-offs", D.help["trade-offs"])}: <span class="chk n">${esc(s.tradeoffs)}</span></small>` : "";
  const mark = c => c.diff == null ? "" : c.better === "mixed" ? `<span class="m">mixed</span>`
    : (c.signed ?? c.diff) >= M ? `<span class="y">better</span>` : (c.signed ?? c.diff) <= -M ? `<span class="n">worse</span>` : `<span class="m">no change</span>`;
  const arrow = {higher: "↑", lower: "↓", mixed: "↕"};
  const rows = C.map(c => `<tr><td>${c.score === s.primary_score ? `<b>${esc(c.score)}</b>` : esc(c.score)} <span class="m">${arrow[c.better] || ""}${c.linked ? "" : "*"}</span></td>` +
    (c.diff == null ? `<td colspan="3" class="m">${esc(c.note)}</td>` : `<td>${c.a.toFixed(2)} → ${c.b.toFixed(2)}</td><td>${sgn(c.diff)}</td><td>${mark(c)}</td>`) + "</tr>").join("");
  return head + trade + `<details><summary>score changes</summary><table class="sc"><tr><th>score</th><th>before → after</th><th>change</th><th></th></tr>${rows}</table><small class="m">↑ higher is better for the outcome, ↓ lower, ↕ mixed; bold: primary score${C.some(c => !c.linked) ? "; * not linked to the outcome, checked for everyone" : ""}.</small></details>`;
}
// ---------------------------------------------------------------- charts
const tip = document.getElementById("tip");
document.addEventListener("mousemove", e => { if (tip.style.display === "block") { tip.style.left = Math.min(e.clientX + 14, innerWidth - 360) + "px"; tip.style.top = (e.clientY + 14 + tip.offsetHeight > innerHeight ? e.clientY - tip.offsetHeight - 10 : e.clientY + 14) + "px"; } });
document.addEventListener("mouseover", e => { const t = e.target.closest("[data-tip]"); if (t) { tip.innerHTML = t.dataset.tip; tip.style.display = "block"; } });
document.addEventListener("mouseout", e => { if (e.target.closest("[data-tip]")) tip.style.display = "none"; });
function nice(lo, hi, n = 4) {                         // round tick values spanning lo..hi
  const raw = (hi - lo) / n, mag = 10 ** Math.floor(Math.log10(raw)), step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw);
  const out = []; for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) out.push(+t.toFixed(10)); return out;
}
const hh = (t, h) => `<span class="help" data-tip="${esc(esc(h))}">${esc(t)}</span>`;

const pct = x => Math.round(100 * x) + "%";
function papersOf(b) {                                   // distinct papers a batch cites, with how often
  const m = new Map();
  for (const [pid, run] of Object.entries(b.runs)) for (const s of run.suggestions) for (const p of s.papers || []) {
    const q = m.get(p.id) || {...p, n: 0, people: new Set()}; q.n++; q.people.add(pid); m.set(p.id, q);
  }
  return [...m.values()];
}
function sugsOf(b) { return Object.entries(b.runs).flatMap(([pid, run]) => run.suggestions.map((s, i) => ({...s, pid, href: `${run.link}#sugg${i}`}))); }
function table(head, rows) {
  return `<details><summary>as a table</summary><table><tr>${head.map(h => `<th>${esc(h)}</th>`).join("")}</tr>${rows.map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</table></details>`;
}
// The papers cited, batches with the research collection beside those without it: for the Crossref counts and for the
// years, a column each. A row pairs the setups that have the same other tool groups; the first row pools them all.
// Kept small enough for one slide: the axis once per column, medians as numbers, the rest in hover texts and the tables.
function paperPanels(id, title, measures) {               // measures: [{id, name, bins, pick}]
  const B = cols(), has = b => !(b.off || "").split(", ").includes("research");
  const pool = bs => { const m = new Map(); for (const b of bs) for (const p of papersOf(b)) m.set(p.id, p); return [...m.values()]; };
  const rest = b => ["routing", "layers"].filter(g => !(b.off || "").split(", ").includes(g));
  const keys = [["routing", "layers"], ["routing"], ["layers"], []], NAMES = ["Routing + layers", "Routing", "Layers", "Neither"];
  const rows = keys.map((k, ki) => { const bs = B.filter(b => rest(b).join() === k.join());
    return {name: NAMES[ki], tip: k.length ? "" : "no tools also lacks sun_and_time", sides: [bs.filter(has), bs.filter(b => !has(b))].map(x => x.map(b => ({name: label(b), batch: b.name, papers: papersOf(b)})))}; })
    .filter(r => r.sides.some(x => x.length));
  const sides = [B.filter(has), B.filter(b => !has(b))];
  if (rows.length > 1) rows.unshift({name: "All setups", all: true, sides: sides.map(bs => bs.length ? [{name: `${bs.length} ${bs.length === 1 ? "batch" : "batches"} pooled`, batch: "", papers: pool(bs)}] : [])});
  const SIDE = [["With collection", "var(--s1)"], ["From memory", "var(--s2)"]];
  const shareOf = (vals, bins) => bins.map(([lo, hi]) => vals.filter(v => v >= lo && v < hi).length / Math.max(1, vals.length));
  const median = v => v.length ? [...v].sort((a, b) => a - b)[Math.floor((v.length - 1) / 2)] : null;
  const M = measures.map(m => {
    const get = ps => ps.map(m.pick).filter(v => v != null), coll = get(D.collection_papers);
    const every = [shareOf(coll, m.bins), ...rows.flatMap(r => r.sides.flat().map(c => shareOf(get(c.papers), m.bins)))].flat();
    const most = Math.max(0.05, ...every), yt = nice(0, most, 3), last = yt[yt.length - 1];
    return {...m, get, coll, top: last < most ? last + (yt[1] - yt[0]) : last};                 // one y scale per measure
  });
  const PW = 216, L = 30, R = 46, H = 64;                   // plot width, room for the y label and the median, height
  const panel = (m, c, fill, first, named) => {
    const vals = m.get(c.papers), sh = shareOf(vals, m.bins), med = median(vals), miss = c.papers.length - vals.length;
    const bw = PW / m.bins.length, y = v => 4 + (H - 4) * (1 - v / m.top), grid = nice(0, m.top, 2).filter(t => t > 0 && t <= m.top).slice(-1)[0];
    const about = `<b>${esc(c.name)}</b>${c.batch ? "<br>" + esc(c.batch) : ""}<br>${vals.length} papers${miss ? `, ${miss} more without this number` : ""}`;
    const g = `<line x1="${L}" x2="${L + PW}" y1="${y(grid)}" y2="${y(grid)}" stroke="var(--grid)"/>` + (first ? `<text x="${L - 4}" y="${y(grid) + 4}" text-anchor="end">${pct(grid)}</text>` : "") +
      sh.map((v, i) => { const x = L + i * bw, h = H - y(v), r = Math.min(3, h);
        return (h > 0 ? `<path d="M${x + bw / 2 - 13},${H}v${r - h}q0,${-r} ${r},${-r}h${26 - 2 * r}q${r},0 ${r},${r}v${h - r}z" fill="${fill}"/>` : "") +
          `<rect data-tip="${esc(`${about}<br>${esc(m.bins[i][2])}: ${pct(v)}`)}" x="${x}" y="0" width="${bw}" height="${H}" fill="transparent"/>`; }).join("") +
      `<line x1="${L}" x2="${L + PW}" y1="${H}" y2="${H}" stroke="var(--axis)"/>` +
      (med == null ? "" : `<text class="med" x="${L + PW + R}" y="${H / 2 + 8}" text-anchor="end">${esc(m.bins.fmt(med))}</text>`);
    return (named ? `<small>${esc(c.name)} ${esc(c.batch)}</small>` : "") + `<svg width="${L + PW + R}" height="${H + 1}" role="img" aria-label="${esc(`${m.name}, ${c.name}`)}">${g}</svg>`;
  };
  const axis = m => `<svg width="${L + PW + R}" height="15">${m.bins.map((b, i) => `<text x="${L + (i + .5) * PW / m.bins.length}" y="11" text-anchor="middle">${esc(b[3])}</text>`).join("")}</svg>`;
  const html = `<table class="pp"><tr><td></td>${M.map(m => `<th colspan="2" class="m t" id="${m.id}">${esc(m.name)}</th>`).join("")}</tr>
    <tr><td></td>${M.map(() => SIDE.map(([n, f], i) => `<th class="${i ? "" : "m"}"><span>median</span><i style="background:${f}"></i>${n}</th>`).join("")).join("")}</tr>
    ${rows.map(r => `<tr class="${r.all ? "all" : ""}"><td class="k"${r.tip ? ` data-tip="${esc(r.tip)}"` : ""}>${esc(r.name)}</td>${M.map(m => r.sides.map((x, i) =>
      `<td class="${i ? "" : "m"}">${x.map(c => panel(m, c, SIDE[i][1], !i, x.length > 1)).join("")}</td>`).join("")).join("")}</tr>`).join("")}
    <tr><td class="k">Collection itself</td>${M.map(m => `<td class="m">${panel(m, {name: "Research collection itself", batch: "", papers: D.collection_papers}, "var(--ref)", true)}</td><td></td>`).join("")}</tr>
    <tr class="ax"><td></td>${M.map(m => `<td class="m">${axis(m)}</td><td>${axis(m)}</td>`).join("")}</tr></table>`;
  const all = rows.flatMap(r => r.sides.flatMap((x, i) => x.map(c => ({...c, side: i ? "without" : "with", name: r.all ? "all setups" : c.batch}))));
  return `<div class="chart" id="${id}"><h3>${esc(title)}</h3><div style="overflow-x:auto">${html}</div>
    ${M.map(m => table([m.name, "Collection", "papers", "unknown", "median", ...m.bins.map(b => b[2])],
      [...all, {name: "Research collection itself", side: "–", papers: D.collection_papers}].map(c => { const v = m.get(c.papers), med = median(v);
        return [c.name, c.side, v.length, c.papers.length - v.length, med == null ? "–" : m.bins.fmt(med), ...shareOf(v, m.bins).map(x => pct(x))]; }))).join("")}</div>`;
}
// 100% stacked bars, one per batch, three parts.
function stacked(id, title, sub, parts, count) {
  const B = cols(), W = 520, rowH = 30, lw = 230;
  const rows = B.map(b => { const c = count(b); const n = c.reduce((a, x) => a + x, 0); return {b, c, n}; }).filter(r => r.n);
  const svg = rows.map((r, k) => {
    let x = lw, y = k * rowH + 4, out = `<text class="lab" x="0" y="${y + 15}">${esc(r.b.name)}</text><text x="0" y="${y + 27}" font-size="10">${esc(label(r.b))} · n = ${r.n}</text>`;
    r.c.forEach((v, i) => {
      const w = (W - lw) * v / r.n; if (!w) return;
      const t = `<b>${esc(r.b.name)}</b><br>${esc(parts[i])}: ${v} of ${r.n} (${pct(v / r.n)})`;
      out += `<rect data-tip="${esc(t)}" x="${x}" y="${y + 4}" width="${Math.max(0, w - 2)}" height="18" rx="${i === r.c.length - 1 || x + w >= W - 1 ? 4 : 0}" fill="var(--s${i + 1})"/>`;
      if (w > 38) out += `<text x="${x + w / 2 - 1}" y="${y + 17}" text-anchor="middle" style="fill:${i === 0 ? "#fff" : "#0b0b0b"}">${pct(v / r.n)}</text>`;
      x += w;
    });
    return out;
  }).join("");
  return `<div class="chart" id="${id}"><h3>${esc(title)}</h3><p class="sub">${sub}</p>
    <div class="legend">${parts.map((p, i) => `<span><i style="background:var(--s${i + 1})"></i>${esc(p)}</span>`).join("")}</div>
    ${rows.length ? `<svg width="${W + 4}" height="${rows.length * rowH + 8}" role="img" aria-label="${esc(title)}">${svg}</svg>` : `<p class="none">Nothing to show in the batches ticked.</p>`}
    ${table(["Batch", ...parts, "n"], rows.map(r => [r.b.name, ...r.c.map(v => `${v} (${pct(v / r.n)})`), r.n]))}</div>`;
}
// Shares as bars, a row per batch and a panel per measure; every bar shows its percentage and count.
function bars(id, title, sub, panels) {                  // panels: [{name, count: batch => [how many, out of]}]
  const B = cols(), lw = 230, rowH = 30, top = 20, max = panels.length > 1 ? 120 : 260, pw = max + 100, H = top + B.length * rowH;
  const rows = B.map(b => ({b, v: panels.map(p => p.count(b))}));
  const svg = panels.map((p, j) => { const x0 = lw + j * pw;
    return (panels.length > 1 ? `<text class="lab" x="${x0}" y="12" style="font-weight:600">${esc(p.name)}</text>` : "") +
      `<line x1="${x0 + max}" x2="${x0 + max}" y1="${top}" y2="${H}" stroke="var(--grid)"/><line x1="${x0}" x2="${x0}" y1="${top}" y2="${H}" stroke="var(--axis)"/>` +
      rows.map((r, k) => { const [a, n] = r.v[j], y = top + k * rowH + 6, w = n ? max * a / n : 0;
        const t = `<b>${esc(r.b.name)}</b><br>${esc(label(r.b))}<br>${esc(p.name)}: ${n ? `${a} of ${n} (${pct(a / n)})` : "nothing to count"}`;
        return `<g data-tip="${esc(t)}"><rect x="${x0}" y="${y - 4}" width="${pw - 8}" height="${rowH - 4}" fill="transparent"/>` +
          (w ? `<path d="M${x0},${y}h${w - Math.min(4, w)}q${Math.min(4, w)},0 ${Math.min(4, w)},4v8q0,4 ${-Math.min(4, w)},4h${-(w - Math.min(4, w))}z" fill="${colour(r.b)}"/>` : "") +
          `<text x="${x0 + w + 6}" y="${y + 12}">${n ? `<tspan class="lab">${pct(a / n)}</tspan> ${a}/${n}` : "–"}</text></g>`; }).join(""); }).join("") +
    rows.map((r, k) => `<text class="lab" x="0" y="${top + k * rowH + 13}">${esc(r.b.name)}</text><text x="0" y="${top + k * rowH + 25}" font-size="10">${esc(label(r.b))}</text>`).join("");
  return `<div class="chart" id="${id}"><h3>${esc(title)}</h3><p class="sub">${sub}</p>
    ${B.length ? `<div style="overflow-x:auto"><svg width="${lw + panels.length * pw}" height="${H + 4}" role="img" aria-label="${esc(title)}">${svg}</svg></div>` : `<p class="none">Nothing to show in the batches ticked.</p>`}
    ${table(["Batch", ...panels.map(p => p.name)], rows.map(r => [r.b.name, ...r.v.map(([a, n]) => n ? `${a}/${n} (${pct(a / n)})` : "–")]))}</div>`;
}
const yes = (b, f, keep = () => true) => { const v = sugsOf(b).filter(keep).map(f).filter(x => x != null); return [v.filter(Boolean).length, v.length]; };
// One dot per suggestion (or run) on a shared x axis, a row per batch; deterministic jitter.
function meanSd(v) {                                     // sample standard deviation (n - 1); null below two values
  if (!v.length) return {mean: null, sd: null};
  const mean = v.reduce((a, x) => a + x, 0) / v.length;
  return {mean, sd: v.length < 2 ? null : Math.sqrt(v.reduce((a, x) => a + (x - mean) ** 2, 0) / (v.length - 1))};
}
function strips(id, title, sub, get, fmt, refLine, refText, band) {   // band: shade refLine ± band
  const B = cols(), W = 560, lw = 230, rowH = 42, fsd = v => fmt(v).replace(/^\+/, "");
  const rows = B.map(b => { const pts = get(b).filter(p => p.v != null); return {b, pts, ...meanSd(pts.map(p => p.v))}; });
  const all = rows.flatMap(r => r.pts.map(p => p.v).concat(r.sd == null ? [] : [r.mean - r.sd, r.mean + r.sd])).concat(refLine ?? []).concat(band && refLine != null ? [refLine - band, refLine + band] : []);
  if (!all.length) return "";
  let lo = Math.min(...all), hi = Math.max(...all); if (lo === hi) { lo -= 1; hi += 1; }
  const ticks = nice(lo, hi, 4); lo = Math.min(lo, ticks[0]); hi = Math.max(hi, ticks[ticks.length - 1]);
  const T = 16, x = v => lw + (W - 30 - lw) * (v - lo) / (hi - lo);
  let svg = ticks.map(t => `<line x1="${x(t)}" x2="${x(t)}" y1="${T}" y2="${T + rows.length * rowH}" stroke="var(--grid)"/><text x="${x(t)}" y="${T + rows.length * rowH + 12}" text-anchor="middle">${esc(fmt(t))}</text>`).join("");
  if (band && refLine != null) svg += `<rect x="${x(refLine - band)}" y="${T}" width="${x(refLine + band) - x(refLine - band)}" height="${rows.length * rowH}" fill="#ececec" data-tip="${esc(`within ±${band} of ${esc(refText)}: too small to count`)}"/>`;
  if (refLine != null) svg += `<line x1="${x(refLine)}" x2="${x(refLine)}" y1="${T - 4}" y2="${T + rows.length * rowH}" stroke="var(--axis)" stroke-width="2"/><text x="${x(refLine)}" y="${T - 7}" text-anchor="middle" class="lab">${esc(refText)}</text>`;
  svg += rows.map((r, k) => {
    const y0 = T + k * rowH + rowH / 2 - 4, ym = y0 + 17;
    const med = r.pts.length ? [...r.pts.map(p => p.v)].sort((a, b) => a - b)[Math.floor((r.pts.length - 1) / 2)] : null;
    return `<text class="lab" x="0" y="${y0 - 2}">${esc(r.b.name)}</text><text x="0" y="${y0 + 10}" font-size="10">${esc(label(r.b))} · n = ${r.pts.length}</text>` +
      r.pts.map((p, i) => `<a href="${esc(p.href)}" target="_blank" aria-label="${esc(`open review page, ${r.b.name}`)}"><circle data-tip="${esc(p.tip + "<br>click to open")}" cx="${x(p.v)}" cy="${y0 + ((i * 7) % 15) - 7}" r="4" fill="${colour(r.b)}" fill-opacity="0.8" stroke="#fff" stroke-width="2"/></a>`).join("") +
      (med == null ? "" : `<line x1="${x(med)}" x2="${x(med)}" y1="${y0 - 11}" y2="${y0 + 11}" stroke="#191919" stroke-width="2" data-tip="${esc(`<b>${esc(r.b.name)}</b><br>median ${esc(fmt(med))}`)}"/>`) +
      (r.mean == null ? "" : `<g data-tip="${esc(`<b>${esc(r.b.name)}</b><br>mean ${esc(fmt(r.mean))}${r.sd == null ? "" : `, standard deviation ${esc(fsd(r.sd))}`}`)}">` +
        (r.sd == null ? "" : `<line x1="${x(r.mean - r.sd)}" x2="${x(r.mean + r.sd)}" y1="${ym}" y2="${ym}" stroke="transparent" stroke-width="9"/><path d="M${x(r.mean - r.sd)},${ym - 3}v6m0,-3H${x(r.mean + r.sd)}m0,-3v6" stroke="#191919" stroke-width="1.5" fill="none"/>`) +
        `<path d="M${x(r.mean)},${ym - 5}l5,5l-5,5l-5,-5z" fill="#191919"/></g>`);
  }).join("");
  return `<div class="chart" id="${id}"><h3>${esc(title)}</h3><p class="sub">${sub} Tick through the dots: the batch's median. Diamond and line below: its mean, plus and minus one standard deviation. Click a dot to open its run.</p>
    <svg width="${W + 10}" height="${T + rows.length * rowH + 18}" role="img" aria-label="${esc(title)}">${svg}</svg>
    ${table(["Batch", "n", "median", "mean", "std deviation", "lowest", "highest"], rows.map(r => { const v = r.pts.map(p => p.v).sort((a, b) => a - b);
      return [r.b.name, v.length, v.length ? fmt(v[Math.floor((v.length - 1) / 2)]) : "–", r.mean == null ? "–" : fmt(r.mean), r.sd == null ? "–" : fsd(r.sd), v.length ? fmt(v[0]) : "–", v.length ? fmt(v[v.length - 1]) : "–"]; }))}</div>`;
}
// How often each distinct paper is cited, sorted: a long flat tail = many papers once; a tall head = a few favourites.
function repeats(id) {
  const B = cols(), H = 90, bw = 6;
  const panels = B.map(b => {
    const ps = papersOf(b).sort((a, c) => c.n - a.n);
    if (!ps.length) return "";
    const top = Math.max(...ps.map(p => p.n)), W = Math.max(120, ps.length * bw + 30);
    const svg = `<line x1="24" x2="${W}" y1="${H}" y2="${H}" stroke="var(--axis)"/><text x="20" y="${H + 3}" text-anchor="end">0</text><text x="20" y="12" text-anchor="end">${top}</text>` +
      ps.map((p, i) => { const h = (H - 8) * p.n / top; const t = `<b>${esc(p.title || p.id)}</b><br>cited ${p.n}× by ${p.people.size} ${p.people.size === 1 ? "person" : "people"} · ${p.year ?? "year ?"} · ${p.cited_by == null ? "Crossref count ?" : p.cited_by.toLocaleString() + " citations"}${p.in_collection ? "" : " · not in our collection"}`;
        return `<rect data-tip="${esc(t)}" x="${26 + i * bw}" y="${H - h}" width="${bw - 2}" height="${h}" rx="1" fill="${p.in_collection ? "var(--s1)" : "var(--s2)"}"/>`; }).join("");
    return `<div class="panel"><b>${esc(b.name)}</b><small>${esc(label(b))} · ${ps.length} papers, ${ps.reduce((a, p) => a + p.n, 0)} citations</small><svg width="${W + 4}" height="${H + 6}" role="img" aria-label="${esc("citations per paper, " + b.name)}">${svg}</svg></div>`;
  }).join("");
  return `<div class="chart" id="${id}"><h3>Citations per paper, most cited first</h3><p class="sub">One bar per distinct paper a batch cites, as tall as the number of times it is cited. A few tall bars means the agent leans on a few favourites.</p>
    <div class="legend"><span><i style="background:var(--s1)"></i>in our collection</span><span><i style="background:var(--s2)"></i>not in our collection</span></div>
    <div class="multi">${panels}</div>
    ${table(["Batch", "papers", "citations", "top paper cited", "top 3 share"], B.map(b => { const ps = papersOf(b).sort((a, c) => c.n - a.n); const n = ps.reduce((a, p) => a + p.n, 0);
      return [b.name, ps.length, n, ps.length ? ps[0].n + "×" : "–", n ? pct(ps.slice(0, 3).reduce((a, p) => a + p.n, 0) / n) : "–"]; }))}</div>`;
}
const CB = [[0, 10, "under 10", "<10"], [10, 100, "10–99", "10+"], [100, 1000, "100–999", "100+"], [1000, 10000, "1,000–9,999", "1k+"], [10000, 1e9, "10,000 or more", "10k+"]];
CB.fmt = v => v.toLocaleString();
const YB = [[0, 2000, "before 2000", "<2000"], [2000, 2006, "2000–2005", "2000"], [2006, 2011, "2006–2010", "2006"], [2011, 2016, "2011–2015", "2011"], [2016, 2021, "2016–2020", "2016"], [2021, 3000, "2021 or later", "2021+"]];
YB.fmt = v => String(v);
function drawGrid8() {
  const sel = document.getElementById("gm");
  if (!sel.options.length) { sel.innerHTML = D.measures.map(m => `<option>${esc(m)}</option>`).join(""); sel.value = "within budget"; sel.onchange = drawGrid8; }
  const m = sel.value, B = cols().filter(b => b.cell);
  const find = (on, sun) => { const k = b => b.cell.on.slice().sort().join() === on.slice().sort().join() && b.cell.sun === sun;
    const hits = B.filter(k); return hits.find(b => b.name === D.ref) || hits[0]; };
  const cell = (b) => b ? `<td class="${b.name === D.ref ? "ref" : ""}" data-tip="${esc(esc(b.name + " · " + label(b)))}"><b>${esc(b.summary[m] ?? (b.name === D.ref ? "(reference)" : "–"))}</b><small>${esc(label(b))}</small></td>` : `<td class="empty">not run</td>`;
  const square = res => `<table><caption>research ${res ? "on" : "off"}</caption><tr><th></th><th>layers on</th><th>layers off</th></tr>` +
    [true, false].map(r => `<tr><th>routing ${r ? "on" : "off"}</th>` + [true, false].map(l => {
      const on = [r && "routing", l && "layers", res && "research"].filter(Boolean);
      return cell(find(on, true));
    }).join("") + "</tr>").join("") + "</table>";
  const none = find([], false);
  document.getElementById("g8").innerHTML = `<div class="g8">${square(true)}${square(false)}</div>` +
    `<p class="lead" style="margin-top:14px">All off, without sun_and_time too (no tools): ${none ? `<b>${esc(none.summary[m] ?? "–")}</b> <small>(${esc(none.name)})</small>` : "not run"}. ${D.help[m] ? "<br><small>" + esc(D.help[m]) + "</small>" : ""}</p>`;
}
function drawCharts() {
  setTimeout(() => { document.getElementById("jump").innerHTML = "Jump to: " + [...document.querySelectorAll("#charts .chart")].map(c => `<a href="#charts/${c.id}">${esc(c.querySelector("h3").textContent)}</a>`).join(""); });
  document.getElementById("charts").innerHTML = [
    bars("c-rules", "Rules kept", "Share of suggestions that keep each rule, checked after the run. Stops are counted only for suggestions that have any. Hover a bar for details. Blue: setups with the routing tools; orange: without; grey: no tools.",
      [{name: "Within budget", count: b => yes(b, s => s.ok_budget)}, {name: "Fixed times kept", count: b => yes(b, s => s.ok_fixed)},
       {name: "Stops on route and open", count: b => yes(b, s => s.ok_places, s => s.stops)}]),
    bars("c-known", "Stops at well-known places", esc(D.help["stops at well-known places"] || ""),
      [{name: "Well-known places", count: b => { const S = sugsOf(b); return [S.reduce((a, s) => a + (s.stops_well_known || 0), 0), S.reduce((a, s) => a + s.stops, 0)]; }}]),
    paperPanels("c-papers", "Papers cited",
      [{id: "c-count", name: "Times cited (Crossref)", bins: CB, pick: p => p.cited_by}, {id: "c-year", name: "Publication year", bins: YB, pick: p => p.year}]),
    repeats("c-rep"),
    stacked("c-fit", "Do the citations fit the person's outcome?", "Every citation: from a collection paper the collection links to this person's outcome; from a collection paper linked to other outcomes; or from a paper outside the collection (cited from memory), where fit can't be told.",
      ["fits the outcome", "in collection, other outcome", "not in our collection"],
      b => { const c = [0, 0, 0]; for (const s of sugsOf(b)) for (const p of s.papers || []) c[p.fits_outcome ? 0 : p.in_collection ? 1 : 2]++; return c; }),
    stacked("c-stops", "Where the stops are found", "Every stop of every suggestion: a place in our database; a real place only in OpenStreetMap; or not found by name (descriptions, places that are gone).",
      ["in our places", "only in OpenStreetMap", "not found by name"],
      b => { const c = [0, 0, 0]; for (const s of sugsOf(b)) { c[0] += s.stops_matched || 0; c[1] += s.stops_osm_only || 0; c[2] += s.stops_not_found || 0; } return c; }),
    strips("c-primary", "Primary score change per suggestion", `Change in the person's primary score (one per outcome, from the strongest evidence link), signed so that + is the way the evidence says is better. Right of the grey band (±${D.min_change}, too small to count) is a move the right way; left of it, the wrong way. Suggestions where the primary score was not measured are left out.`,
      b => sugsOf(b).map(s => ({v: s.primary_change, href: s.href, tip: `<b>${esc(b.name)}</b><br>person ${esc(s.pid)}, trip ${s.trip_seq}: ${esc(s.primary_score)} (${esc(s.primary_better)} better) ${s.primary_change == null ? "" : sgn(s.primary_change)}${s.tradeoffs ? "<br>trade-offs: " + esc(s.tradeoffs) : ""}`})), sgn, 0, "no change", D.min_change),
    strips("c-budget", "Extra minutes as a share of the person's budget", "Each suggestion's extra minutes (stops included) over its trip's baseline, divided by the person's budget. Past the line is over budget.",
      b => sugsOf(b).map(s => ({v: s.extra_min == null || !s.budget ? null : s.extra_min / s.budget, href: s.href, tip: `<b>${esc(b.name)}</b><br>person ${esc(s.pid)}, trip ${s.trip_seq}: ${s.extra_min} of ${s.budget} min`})), v => pct(v), 1, "budget"),
    strips("c-calls", "Tool calls per run", "How many tool calls each run made, all tools counted.",
      b => Object.entries(b.runs).map(([pid, r]) => ({v: r.tool_calls, href: r.link, tip: `<b>${esc(b.name)}</b><br>person ${esc(pid)}: ${r.tool_calls} tool calls`})), v => String(+v.toFixed(1))),
    strips("c-cost", "Cost per run", "What each run cost in model calls (USD).",
      b => Object.entries(b.runs).map(([pid, r]) => ({v: r.cost, href: r.link, tip: `<b>${esc(b.name)}</b><br>person ${esc(pid)}: $${r.cost == null ? "?" : r.cost.toFixed(3)}`})), v => "$" + v.toFixed(2)),
  ].join("");
}
document.getElementById("coll").textContent = "Yardstick for the cited papers: " + D.collection + ".";
function showTab() {
  const t = (location.hash || "#summary").slice(1).split("/")[0];
  const known = [...document.querySelectorAll("section[data-tab]")].some(s => s.dataset.tab === t) ? t : "summary";
  document.querySelectorAll("section[data-tab]").forEach(s => s.classList.toggle("on", s.dataset.tab === known));
  document.querySelectorAll("#tabs a").forEach(a => a.classList.toggle("on", a.getAttribute("href") === "#" + known));
  const sub = (location.hash || "").split("/")[1];
  if (sub) document.getElementById(sub)?.scrollIntoView(); else scrollTo(0, 0);
}
addEventListener("hashchange", showTab);
// table headers stick just under the menu bar, whose height depends on how the batch list wraps
const setTopH = () => document.documentElement.style.setProperty("--topH", document.querySelector(".top").offsetHeight + "px");
new ResizeObserver(setTopH).observe(document.querySelector(".top")); setTopH();
pick(); draw(); showTab();
</script></body></html>
"""


def query_con():
    from agent.citydb import query
    return query.connect()


def write_html(path, folder, data, cols, ref_name, collection=""):
    """The comparison page: data from the same rows and summaries as the table, nothing recomputed in the page."""
    path = Path(path)
    people, batches, review, cites = {}, [], [], []
    for name, (runs, rows) in data.items():
        by_pid = {}
        for run in runs:
            people.setdefault(run["pid"], {k: run[k] for k in ("pid", "name", "outcome", "budget")})
            link = Path(folder.resolve() / name / run["run"] / "review.html")
            try:
                link = link.relative_to(path.resolve().parent)
            except ValueError:
                pass
            by_pid[run["pid"]] = {"status": run["status"], "cost": run["cost"], "tool_calls": run["tool_calls"], "refused": run["refused"],
                                  "failed": run["failed"] or [],
                                  "link": str(link), "suggestions": []}
        for r in rows:
            by_pid[r["pid"]]["suggestions"].append({k: r[k] for k in (
                "trip_seq", "modes", "extra_min", "stop_names", "stops", "ok_budget", "ok_fixed", "ok_places",
                "primary_score", "primary_better", "primary_change", "primary_right_way", "tradeoffs",
                "score_changes", "change", "why", "budget", "papers", "stops_matched", "stops_osm_only",
                "stops_not_found", "stops_well_known")})
            review += [dict(c, batch=name, pid=r["pid"], trip_seq=r["trip_seq"]) for c in r["to_check"]]
            cites += [dict(c, batch=name, pid=r["pid"], trip_seq=r["trip_seq"]) for c in r["cites"]]
        batches.append({"name": name, "off": runs[0]["off"] if runs else "", **setup(runs[0]["off"] if runs else ""),
                        "summary": cols[name], "runs": by_pid})
    measures = list(dict.fromkeys(k for c in cols.values() for k in c))
    from agent.paper_stats import load as crossref, norm_doi
    cr = crossref()
    coll = [{"year": y, "cited_by": (cr.get(norm_doi(d) or "") or {}).get("cited_by")}
            for d, y in query_con().execute("SELECT doi, year FROM papers")]
    if [m for m in measures if m not in HELP]:
        print("measures without an explanation (add them to HELP):", ", ".join(m for m in measures if m not in HELP))
    blob = {"ref": ref_name, "help": HELP, "min_change": MIN_CHANGE, "groups": dict((m, g) for g, m in GROUPS), "collection": collection, "collection_papers": coll, "batches": batches, "measures": measures, "review": review, "cites": cites,
            "people": sorted(people.values(), key=lambda p: int(p["pid"]) if str(p["pid"]).isdigit() else 0)}
    text = json.dumps(blob, ensure_ascii=False, default=str).replace("</", "<\\/")
    path.write_text(PAGE.replace("/*DATA*/null", text))
    return path


def main(argv):
    if not argv or argv[0].startswith("-"):
        sys.exit(__doc__)
    folder = Path(argv[0])
    ref_name = argv[argv.index("--ref") + 1] if "--ref" in argv else None
    csv_path = argv[argv.index("--csv") + 1] if "--csv" in argv else None
    html_path = argv[argv.index("--html") + 1] if "--html" in argv else None
    exclude = set(argv[argv.index("--exclude") + 1].split(",")) if "--exclude" in argv else set()
    from agent.citydb import query
    con = query.connect()
    batches = sorted(d for d in folder.iterdir() if d.is_dir() and any(map(is_run, d.iterdir()))) \
        if not any(map(is_run, folder.iterdir())) else [folder]
    batches = [b for b in batches if b.name not in exclude]
    batches.sort(key=lambda b: (b.name != ref_name, b.name))           # the reference first
    data = {}
    for b in batches:
        runs, rows = [], []
        for d in sorted(p for p in b.iterdir() if is_run(p)):
            run, rs = run_rows(d, con)
            runs.append(run)
            rows += [dict(r, batch=b.name) for r in rs]
        data[b.name] = (runs, rows)
    ref_name = ref_name or (batches[-1].name if len(batches) > 1 else None)
    ref_rows = data[ref_name][1] if ref_name else None
    cols = {name: summarize(runs, rows, ref_rows if name != ref_name else None) for name, (runs, rows) in data.items()}
    keys = list(next(iter(cols.values())).keys()) + (["same trips as reference", "shared streets, same trip, median",
                                                      "same trip with a stop in common",
                                                      "people citing a paper in common with reference"]
                                                     if ref_name and len(cols) > 1 else [])
    names = list(cols)
    print(f"Batches in {folder}" + (f"; sameness against {ref_name}" if ref_name and len(cols) > 1 else ""))
    print(collection_line(con) + "\n")
    print("| Measure | " + " | ".join(names) + " |")
    print("|---|" + "---|" * len(names))
    for k in dict.fromkeys(keys):
        print(f"| {k} | " + " | ".join(cols[n].get(k, "(reference)" if n == ref_name else "–") for n in names) + " |")
    if html_path:
        print(f"comparison page: {write_html(html_path, folder, data, cols, ref_name, collection_line(con))}")
    review = [(name, r, c) for name, (_, rs) in data.items() for r in rs for c in r["to_check"]]
    if review:
        print(f"\nStops to check by hand (not found by name, or over {MISPLACED_M} m from the place named): "
              "is each one gone, moved, roughly placed, or a description rather than a place?\n")
        print("| Batch | Person, trip | Agent named | Found | Point off by | Route passes at |")
        print("|---|---|---|---|---|---|")
        for name, r, c in review:
            off = f"{c['off_m']} m" if c["off_m"] is not None else "–"
            print(f"| {name} | {r['pid']}, trip {r['trip_seq']} | {c['given']} | "
                  f"{c['found'] if c['where'] != 'not found' else ''} ({c['where']}) | {off} | {c['route_m']} m |")
    if csv_path:
        rows = [dict(r, unusable="") for _, rs in data.values() for r in rs]
        # suggestions that couldn't be used: one row each, with the run's numbers and the reason
        rows += [{**run, "batch": name, "trip_seq": f["trip_seq"], "change": f["change"],
                  "unusable": f"{f['kind']}: {f['reason']}", "citations": [], "off_m": [], "to_check": [],
                  "score_changes": []}
                 for name, (runs, _) in data.items() for run in runs for f in run["failed"] or []]
        fields = list(dict.fromkeys(k for r in rows for k in r if k not in ("segs", "place_ids", "failed", "refused")))
        with open(csv_path, "w", newline="") as f:
            w = csv.DictWriter(f, fields, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow({**r, "citations": ";".join(r["citations"]), "off_m": ";".join(map(str, r["off_m"])),
                            "to_check": "; ".join(f"{c['given']} ({c['where']}, off {c['off_m']} m)" for c in r["to_check"]),
                            "score_changes": "; ".join(f"{c['score']} {c['note']}" if c["diff"] is None else
                                                       f"{c['score']} {c['a']:.3f} -> {c['b']:.3f} ({c['diff']:+.3f}, better {c['better']})"
                                                       for c in r["score_changes"])})
        print(f"\n{len(rows)} suggestions written to {csv_path} "
              f"({sum(bool(r['unusable']) for r in rows)} that couldn't be used)")


if __name__ == "__main__":
    main(sys.argv[1:])
