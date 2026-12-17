"""Deterministic measures of a submitted answer, and the report written after every run. No model involved.

The agent submits once and is told nothing about its answer (agent/tools/final_answer.py). After the run,
`measure(ctx, suggestions)` takes each suggestion in turn:
- first, can it be used at all? (`unusable`) Not if it is past max_suggestions, names an unknown trip or a trip
  that already has a suggestion, its route can't be built (no routing) or its route id is unknown or was made
  for another trip, its route is the same as the trip's usual route (same legs and street segments, whatever
  the route id; stops alone are not a change), it doesn't cover the whole trip, it uses a mode other than
  walking and transit (or cycling, on a trip recorded as bike), it can't be timed (e.g. an unknown place id), or it
  leaves the bike where a later bike trip needs it (judged over the whole day, `strand_the_bike`). Such a suggestion is recorded as failed
  with its kind and reason (result.json `failed_suggestions`, report.json `failed`) and counted as such;
- otherwise `evaluate(ctx, s)` times it (departure, places reached, stops, arrival) and runs every check:
  budget, fixed_times, places, evidence. A failed check counts against the suggestion in the evaluation; none is
  enforced. The report adds score comparisons and darkness, for review.
"""

from __future__ import annotations

import datetime as dt
import json
import re

from agent.citydb.hours import is_open
from agent.routing.places import locate
from agent.tools import bike_left_behind, extra_minutes, get, has, hhmm, route, stops_arg, to_min, trip
from agent.tools.final_answer import ALLOWED_MODES, make_route, off_ends, same_as_baseline

ON_ROUTE_M = 100       # a stop must be this close to the route (to the place or one of its entrances)
MATCH_M = 60           # a stop given as name + point (no data layers) is matched to a known place this close


def evaluate(ctx, s):
    """Returns (checks, info) for one suggestion that has a valid trip_seq and route_id."""
    seq, t = int(s["trip_seq"]), trip(ctx, s["trip_seq"])
    r = route(ctx, s["route_id"])
    base_id = ctx.baselines.get(seq)
    base = route(ctx, base_id) if base_id else None
    dep = to_min(s.get("depart")) or get(r, "depart_min") or to_min(t["depart"])
    asked = (get(r, "args") or {}).get("asked_depart_min")
    if get(r, "kind") == "transit" and asked is not None and asked - 0.5 <= dep <= get(r, "depart_min"):
        dep = get(r, "depart_min")            # ready at `depart`, they leave for the train or bus this option catches
    shift = dep - (get(r, "depart_min") or dep)                       # leaving at another time moves every leg
    places, clock_add = [], 0.0
    for p in sorted(reach_places(ctx, r, s.get("stops") or [], shift), key=lambda p: p["at_min"]):
        p["at"] = hhmm(p["at_min"] + clock_add)
        p["open"] = is_open(p["hours"], weekday(ctx), (p["at_min"] + clock_add) % 1440) if p["hours"] else None
        clock_add += p["stop_min"] + p.get("lock_min", 0)
        places.append(p)
    arr = (get(r, "arrive_min") + shift if get(r, "arrive_min") else dep + get(r, "minutes")) + clock_add
    extra = round(extra_minutes(ctx, r, seq) + clock_add, 1)
    budget = ctx.profile["detour_budget_min"]
    base_arr = get(base, "arrive_min") if base is not None and get(base, "arrive_min") else 0

    checks = [{"check": "budget", "ok": extra <= budget + 0.5,
               "detail": f"{extra:+} min incl. {clock_add:g} min of stops; budget {budget}"}]
    lim, bad = t.get("limits", {}), []
    # A fixed arrival may be no later than now: the profile's time, or the baseline route's arrival if later
    # (they are the same since the profiles are routed with agent.routing; kept for hand-made profiles).
    if lim.get("arrive_by") and arr > max(to_min(lim["arrive_by"]), base_arr) + 0.5:
        bad.append(f"arrives {hhmm(arr)}, after the fixed {lim['arrive_by']}: leave earlier (set `depart`, and for "
                   f"transit route it again from that time) or pick a shorter route")
    if lim.get("depart_not_before") and dep < to_min(lim["depart_not_before"]) - 0.5:
        bad.append(f"leaves {hhmm(dep)}, before {lim['depart_not_before']}, which is fixed")
    if lim.get("next_depart") and arr > max(to_min(lim["next_depart"]), base_arr):
        bad.append(f"arrives {hhmm(arr)}, after the next trip leaves ({lim['next_depart']})")
    prev = [x for x in ctx.profile["trips"] if x["seq"] < seq]
    if prev and dep < to_min(prev[-1]["arrive"]):
        bad.append(f"leaves {hhmm(dep)}, before they arrive from the trip before ({prev[-1]['arrive']})")
    checks.append({"check": "fixed_times", "ok": not bad, "detail": "; ".join(bad) or f"leave {hhmm(dep)}, arrive {hhmm(arr)}"})

    far = [f"{p['name'] or p['id']} is {p['dist_m']} m from the route" for p in places if p["dist_m"] > ON_ROUTE_M]
    closed = [f"{p['name'] or p['id']} is closed at {p['at']} ({p['hours']})" for p in places if p["open"] is False]
    unsure = [f"{p['name'] or p['id']}: hours {p['hours_source'] or 'unknown'}" for p in places
              if p["open"] is None or p["hours_source"] == "assumed"]
    checks.append({"check": "places", "ok": not (far or closed),
                   "detail": "; ".join(far + closed) or (f"{len(places)} places on the route and open"
                                                        + (f" (unsure: {'; '.join(unsure)})" if unsure else ""))})
    ev = list(s.get("evidence") or [])
    if has(ctx, "research"):
        ids = [str(e) for e in ev]
        known = {row[0] for row in ctx.con.execute(
            "SELECT id FROM evidence_links WHERE id IN (SELECT value FROM json_each(?))", [json.dumps(ids)])}
        unknown = sorted(set(ids) - known)
        checks.append({"check": "evidence", "ok": not unknown,
                       "detail": f"unknown evidence ids {unknown}" if unknown else f"{len(ids)} known evidence ids"})
    else:
        bad = [e for e in ev if not isinstance(e, dict) or not e.get("citation")]
        checks.append({"check": "evidence", "ok": not bad,
                       "detail": f"{len(bad)} items without a citation" if bad else f"{len(ev)} citations"})
    info = {"depart": hhmm(dep), "arrive": hhmm(arr), "extra_min": extra, "stop_min": clock_add, "places": places,
            "baseline_route_id": base_id}
    return checks, info


def reach_places(ctx, r, stops, shift):
    """For each stop {place_id, minutes} (or {name, pt, minutes}): the place, the minute it is reached along
    the route's walking or cycling legs, and its distance from the route (to the place or its nearest entrance).
    The place is found by agent.routing.places.locate, which score_route uses too."""
    out = []
    for p in locate(ctx.con, r, stops_arg(ctx, stops)):
        leg = (get(r, "legs") or [])[p.pop("leg")]
        frac = p.pop("frac")
        p.pop("pts")
        if leg.get("depart_min") is None:
            raise ValueError(f"route {get(r, 'id')} has no times to reach {p['id'] or p['name']}")
        out.append(dict(p, at_min=leg["depart_min"] + leg["minutes"] * frac + shift))
    return out


FAILED = {   # the kinds of suggestion that can't be used (failed_suggestions in result.json, `failed` in report.json)
    "over_limit": "past the allowed number of suggestions",
    "unknown_trip": "names a trip the person doesn't have",
    "duplicate_trip": "a second suggestion for a trip",
    "route_not_built": "the route it describes can't be made (no routing tools)",
    "unknown_route": "names a route id that was never made",
    "other_trip_route": "names a route made for another trip",
    "same_as_usual": "the same route as the trip's usual one (stops alone are not a change)",
    "partial_trip": "the route doesn't go the whole way from the trip's start to its end",
    "mode_not_allowed": "uses a mode other than walking and transit (or cycling, on a trip recorded as bike)",
    "bike_left_behind": "the person no longer cycles this trip, but a later trip of the day is still by bike",
    "unknown_place": "a stop names a place id that doesn't exist",
    "not_measurable": "can't be timed or scored for another reason",
}


def as_stored(s):
    """The suggestion as stored in result.json: scores [{score, baseline, new}] (the strict answer format) become
    {score: [baseline, new]}, the form the report and the summaries read."""
    s = dict(s) if isinstance(s, dict) else {}
    if isinstance(s.get("scores"), list):
        s["scores"] = {x["score"]: [x.get("baseline"), x.get("new")] for x in s["scores"]
                       if isinstance(x, dict) and "score" in x}
    return s


def unusable(ctx, s, i, seen):
    """(kind, reason) if suggestion s, the i-th of the answer, can't be used, else (None, None). Without the
    routing tools this builds its route and sets s["route_id"]. `seen`: trips that already have a suggestion."""
    n_max = ctx.config.get("max_suggestions")
    if n_max is not None and i >= n_max:
        return "over_limit", f"suggestion {i + 1} of at most {n_max}"
    try:
        seq = int(s["trip_seq"])
        trip(ctx, seq)
    except Exception as e:
        return "unknown_trip", str(e)
    if seq in seen:
        return "duplicate_trip", f"trip {seq} already has a suggestion (one per trip)"
    seen.add(seq)
    if not has(ctx, "routing"):
        mode, now = s.get("mode", "walk"), trip(ctx, seq)["mode"]
        if mode not in ("walk", "transit") and not (mode == now == "bike"):
            return "mode_not_allowed", f"mode {mode!r} on a trip recorded as {now}"
        try:
            make_route(ctx, s)
        except Exception as e:
            return "route_not_built", f"{type(e).__name__}: {e}"
    rid = s.get("route_id")
    try:
        r = route(ctx, rid)
    except Exception:
        return "unknown_route", f"no route {rid!r} was made in this run"
    if ctx.route_trip.get(rid, seq) != seq:
        return "other_trip_route", f"{rid} was made for trip {ctx.route_trip[rid]}, not trip {seq}"
    if same_as_baseline(ctx, r, seq):
        base = ctx.baselines[seq]
        return "same_as_usual", (f"{rid} is the usual route of trip {seq}" if rid == base else
                                 f"{rid} takes the same streets and rides as the usual route {base}")
    off = off_ends(ctx, r, seq)
    if off:
        return "partial_trip", f"{rid} covers only part of trip {seq} ({off})"
    modes = {get(leg, "mode") for leg in get(r, "legs") or []} - ALLOWED_MODES - ({"bike"} if trip(ctx, seq)["mode"] == "bike" else set())
    if modes:
        return "mode_not_allowed", f"{rid} uses {sorted(modes)}"
    return None, None


def strand_the_bike(ctx, used):
    """{trip_seq: reason} of the usable suggestions that leave the bike where a later bike trip needs it. A failed
    suggestion isn't followed, so its trip is cycled again and the day is looked at anew."""
    kinds, bad = {int(s["trip_seq"]): get(route(ctx, s["route_id"]), "kind") for s in used}, {}
    while left := bike_left_behind(ctx, kinds):
        stranded, by = left
        bad[by] = f"trip {by} is no longer cycled, so the bike isn't there for trip {stranded}, which is still by bike"
        del kinds[by]
    return bad


def measure(ctx, suggestions):
    """The answer's suggestions as submitted -> (used, failed, entries): the usable suggestions with their times
    (for result.json), the failed ones with kind and reason, and the report entry of each usable one."""
    used, failed, entries, seen = [], [], [], set()
    for i, given in enumerate(suggestions):
        s = dict(as_stored(given), index=i)
        kind, reason = unusable(ctx, s, i, seen)
        if kind is None:
            try:
                checks, info = evaluate(ctx, s)
                entry = report_one(ctx, s, checks, info)
            except Exception as e:
                kind = "unknown_place" if str(e).startswith("no place") else "not_measurable"
                reason = f"{type(e).__name__}: {e}"
        if kind:
            failed.append({"index": i, "trip_seq": s.get("trip_seq"), "kind": kind, "reason": reason,
                           "suggestion": given})
            continue
        used.append(dict(s, **info))
        entries.append(entry)
    stranded = strand_the_bike(ctx, used)
    for s in [s for s in used if int(s["trip_seq"]) in stranded]:
        k = used.index(s)
        used.pop(k), entries.pop(k)
        failed.append({"index": s["index"], "trip_seq": s["trip_seq"], "kind": "bike_left_behind",
                       "reason": stranded[int(s["trip_seq"])], "suggestion": suggestions[s["index"]]})
    return used, sorted(failed, key=lambda f: f["index"]), entries


def report_one(ctx, s, checks, info):
    """Everything a reviewer needs for one usable suggestion: times, checks, places, every score against the
    baseline, minutes walked in the dark."""
    r = route(ctx, s["route_id"])
    base = route(ctx, info["baseline_route_id"]) if info["baseline_route_id"] else None    # None: no baseline made
    cmp = ctx.routing.compare(base, r, date=ctx.profile["date"], stops=stops_arg(ctx, s.get("stops")),
                              con=ctx.con) if base is not None else {"scores": {}}
    if "checks" in ctx.config:                      # runs before 12 Dec 2026 enforced the checks listed there
        checks = [dict(c, enforced=c["check"] in ctx.config["checks"]) for c in checks]
    return {"trip_seq": s["trip_seq"], "route_id": s["route_id"], **info,
            "minutes": {"baseline": get(base, "minutes") if base is not None else None, "route": get(r, "minutes"),
                        "budget": ctx.profile["detour_budget_min"]},
            "checks": checks,
            "dark_walk_min": {"baseline": dark_minutes(ctx, base) if base is not None else None,
                              "route": dark_minutes(ctx, r)},
            "scores": cmp["scores"], "cited_scores": sorted((s.get("scores") or {}).keys()),
            "evidence": [e if isinstance(e, str) else dict(e, sweep=in_sweep(ctx, e)) for e in s.get("evidence") or []]}


def report(ctx, suggestions, failed=None, entries=None):
    """report.json: the report entry of each usable suggestion (computed here unless given), the failed
    suggestions with their reasons, and the day's sun times."""
    if entries is None:
        entries = [report_one(ctx, s, *evaluate(ctx, s)) for s in suggestions]
    return {"suggestions": entries, "failed": list(failed or []),
            "sun": ctx.routing.sun_times(ctx.profile["date"], ctx.profile["home"]["lat"], ctx.profile["home"]["lon"])}


def in_sweep(ctx, e):
    """For a citation the agent gave from memory: the sweep paper it matches (DOI, else a title in it), or None.
    None means "not one of our papers", not "made up"."""
    doi = (e.get("doi") or "").lower().removeprefix("https://doi.org/").strip()
    if doi:
        row = ctx.con.execute("SELECT key, title FROM papers WHERE lower(doi) = ?", [doi]).fetchone()
        if row:
            return {"paper": row["key"], "title": row["title"], "by": "doi"}
    cite = " ".join(re.findall(r"[a-z0-9]+", (e.get("citation") or "").lower()))
    for key, title in ctx.con.execute("SELECT key, title FROM papers WHERE title IS NOT NULL"):
        t = " ".join(re.findall(r"[a-z0-9]+", title.lower()))
        if len(t) > 20 and t in cite:
            return {"paper": key, "title": title, "by": "title"}
    return None


def dark_minutes(ctx, r):
    sun = None
    total = 0.0
    for leg in get(r, "legs") or []:
        if leg["mode"] not in ("walk", "bike") or leg.get("depart_min") is None or not leg["coords"]:
            continue
        sun = sun or ctx.routing.sun_times(ctx.profile["date"], *leg["coords"][0])
        mid = (leg["depart_min"] + leg["minutes"] / 2) % 1440
        if not sun["sunrise_min"] <= mid <= sun["sunset_min"]:
            total += leg["minutes"]
    return round(total, 1)


def weekday(ctx):
    return dt.date.fromisoformat(ctx.profile["date"]).weekday()          # Monday 0, as citydb.hours
