"""Route a few real trips, compare with the eval40 (R5) trips, time the calls, check that a stop counts
in score_route, that avoid_above keeps a walk off high-scoring segments, and that bike routes hold together.

    .venv/bin/python -m agent.routing.selftest
"""
import json
import time

import numpy as np
import pandas as pd

from agent.routing import RouteStore, baseline, bike, compare, score_route, stops_near, transit_options, walk
from agent.routing import score as score_mod
from agent.routing.graph import REPO
from agent.routing.places import default_con, locate, metres, segments_at
from agent.routing.routes import BIKE_FIXED_MIN, Route, _leg
from agent.routing.score import LEG_M_PER_MIN, WALK_M_PER_MIN, graph

HARVARD_SQ, FRESH_POND = (42.37338, -71.11898), (42.38420, -71.14920)


def timed(label, fn, *a, **kw):
    t = time.time()
    out = fn(*a, **kw)
    print(f"  [{label}: {time.time() - t:.3f} s]")
    return out


def show(r):
    print(f"  {r.id} {r.kind}: {r.minutes} min, {r.metres} m   ({r.args.get('match', '')})")
    for l in r.legs:
        ride = f" {l['route_name']} {l['board_stop']} -> {l['alight_stop']}, wait {l['wait_min']}" if l["route_name"] else ""
        print(f"     {l['mode']:7} {l['minutes']:5.1f} min {l['metres']:5d} m{ride}")


def main():
    t = time.time()
    g = timed("walking graph load", graph)
    print("graph:", g.stats)
    j = pd.read_csv(REPO / "data/out/synth/sample_journeys_r5.csv")
    j40 = j[j.pid.isin(pd.read_csv(REPO / "eval40/sample40.csv").pid)]
    store = RouteStore()

    print("\n1. Person 145 (sample, not one of the 40), home -> work (walk > subway Red Line > walk, R5 22.1 min)")
    trip = j[(j.pid == 145) & (j.seq == 0)].iloc[0]
    base = timed("baseline", baseline, trip.to_dict())
    store.add(base)
    show(base)
    early = timed("transit_options, get off at Central", transit_options, (trip.from_lat, trip.from_lon), (trip.to_lat, trip.to_lon),
                  trip.depart_min, board_stop="Porter", alight_stop="Central", max_options=1)[0]
    store.add(early)
    show(early)
    c = compare(base, early, ["green", "canopy", "noise", "lighting"])
    print("  one stop early vs baseline:", c)

    print("\n2. Harvard Sq -> Fresh Pond on foot, 10:00")
    plain = timed("walk", walk, HARVARD_SQ, FRESH_POND, depart_min=600)
    green = timed("walk prefer green", walk, HARVARD_SQ, FRESH_POND, depart_min=600, prefer={"green": 2})
    quiet = timed("walk prefer green, avoid noise < 0.2", walk, HARVARD_SQ, FRESH_POND, depart_min=600,
                  prefer={"green": 2}, avoid={"noise": 0.2})
    for r in (plain, green, quiet):
        store.add(r)
        show(r)
    print("  green vs plain:", compare(plain, green, ["green", "canopy", "noise", "water"]))
    print("  scores of the green walk at 21:00 (lighting applies after dark):",
          {k: v for k, v in score_route(green, ["lighting", "green"], depart_min=21 * 60).items()})
    print("  stops near Harvard Sq:", [(s["name"], s["routes"][:4], s["dist_m"]) for s in timed("stops_near", stops_near, HARVARD_SQ, 300)[:5]])

    print("\n3. All trips of the 40 evaluation people, rebuilt and compared with R5 minutes (totals only)")
    rows = []
    for _, tr in j40.iterrows():
        if tr["mode"] not in ("walk", "transit"):
            continue
        t0 = time.time()
        r = baseline(tr.to_dict())
        rows.append({"pid": tr.pid, "seq": tr.seq, "how": tr.segments, "r5_min": tr.r5_minutes, "r5_m": tr.r5_metres,
                     "ours_min": r.minutes, "ours_m": r.metres, "match": r.args.get("match", ""), "s": time.time() - t0})
    df = pd.DataFrame(rows)
    df["diff_min"] = df.ours_min - df.r5_min
    for label, d in (("walk", df[df.how.str.startswith("walk") & ~df.how.str.contains(">")]), ("transit", df[df.how.str.contains(">")])):
        print(f"  {label}: {len(d)} trips; minutes ours - R5: median {d.diff_min.median():+.1f}, mean {d.diff_min.mean():+.1f}, "
              f"mean |diff| {d.diff_min.abs().mean():.1f}, ratio ours/R5 median {np.median(d.ours_min / d.r5_min):.3f}; "
              f"metres ratio median {np.median(d.ours_m / d.r5_m):.3f}; time per call median {d.s.median():.3f} s, max {d.s.max():.3f} s")
    # Only totals: the 40 are the held-out evaluation set, so no person's trips are printed.
    print(f"  largest |diff|: {df.diff_min.abs().max():.1f} min; trips more than 3 min off: {(df.diff_min.abs() > 3).sum()} of {len(df)}")

    print("\n4. A stop counts in score_route (made-up green values: 0.2 on the walk, 0.8 near the park)")
    stop_test()
    print("  no stops = the length-weighted walking mean (as before), on the green walk of 2.:",
          "ok" if same_as_length_weighted(green) else "FAILED")

    print("\n5. avoid_above: Harvard Sq -> Fresh Pond, 10:00, avoid_above={'people': 0.8} vs the plain walk of 2.")
    avoid_above_test(plain, store)

    print("\n6. Bike: Harvard Sq -> Fresh Pond, and the evaluation people's bike trips against Google (totals only)")
    bike_test(j40, plain, store)

    print(f"\nroute store: {len(store.all())} routes, {len(store.to_json()) // 1024} KB of JSON; total {time.time() - t:.1f} s")


def same_as_length_weighted(r, score_ids=("green", "noise", "air", "canopy")):
    """Without stops, score_route's minute-weighted mean is the metre-weighted one (one walking speed)."""
    g, ok = graph(), True
    for sid in score_ids:
        v = np.concatenate([score_mod.values(sid)[[g.seg_index[s] for s in l["seg_ids"]],
                                                  score_mod.period_index(l["depart_min"] + l["minutes"] / 2)]
                            for l in r.legs if l["seg_ids"]])
        m = np.concatenate([l["seg_m"] for l in r.legs if l["seg_ids"]])
        k = ~np.isnan(v)
        ok &= score_route(r, [sid])[sid]["mean"] == round(float(np.average(v[k], weights=m[k])), 3)
    assert ok
    return ok


def bike_test(j40, plain, store):
    """Minutes = fixed + metres / speed; via points are passed; no steps; scored like a walk; a stop costs time to lock up."""
    r = timed("bike", bike, HARVARD_SQ, FRESH_POND, depart_min=600)
    river = (42.3745, -71.1260)
    via = bike(HARVARD_SQ, FRESH_POND, via=[river], depart_min=600)
    green = bike(HARVARD_SQ, FRESH_POND, depart_min=600, prefer={"green": 3})
    for x in (r, via, green):
        store.add(x)
        show(x)
    steps = {f["properties"]["id"] for f in json.loads((REPO / "data/out/scores/segments.geojson").read_text())["features"]
             if f["properties"]["kind"] == "steps"}
    for x in (r, via, green):
        assert abs(x.minutes - (BIKE_FIXED_MIN + x.metres / LEG_M_PER_MIN["bike"])) < 0.2
        assert abs(x.arrive_min - x.depart_min - x.minutes) < 0.2
        assert not steps & {s for l in x.legs for s in l["seg_ids"]}
    assert len(via.legs) == 2 and metres(via.legs[0]["coords"][-1], river) < 5 and via.metres >= r.metres
    assert r.minutes < plain.minutes and same_as_length_weighted(r)
    place = locate(default_con(), r, [{"name": "somewhere on the way", "pt": r.legs[0]["coords"][1], "minutes": 3}])[0]
    assert place["lock_min"] == 1 and place["dist_m"] < 60
    print("  minutes, via, steps, scores, stops: ok")
    google = json.loads((REPO / "data/out/eval40/google_swap_raw.json").read_text()) \
        if (REPO / "data/out/eval40/google_swap_raw.json").exists() else {}
    ratio, ms = [], []
    for _, tr in j40[j40["mode"] == "bike"].iterrows():
        g = google.get(f"{tr.pid}-{tr.seq}", {}).get("routes")
        if g:
            b = baseline(tr.to_dict())
            s = [s for l in g[0]["legs"] for s in l["steps"]]
            ratio.append((b.minutes - BIKE_FIXED_MIN) / (sum(float(x["staticDuration"][:-1]) for x in s) / 60))
            ms.append(b.metres / sum(x.get("distanceMeters", 0) for x in s))
    if ratio:
        print(f"  {len(ratio)} bike trips, riding minutes ours/Google: median {np.median(ratio):.2f} "
              f"({min(ratio):.2f}-{max(ratio):.2f}); metres median {np.median(ms):.2f}")


def share_above(r, sid, threshold):
    """Share of the route's walking minutes on segments whose score is above the threshold (unknown = not above)."""
    g, total, above = graph(), 0.0, 0.0
    for l in r.legs:
        if not l["seg_ids"]:
            continue
        v = score_mod.values(sid)[[g.seg_index[s] for s in l["seg_ids"]], score_mod.period_index(l["depart_min"] + l["minutes"] / 2)]
        m = np.array(l["seg_m"])
        total += m.sum()
        above += m[~np.isnan(v) & (v > threshold)].sum()
    return above / total


def avoid_above_test(plain, store, sid="people", threshold=0.8):
    """avoid_above costs segments above the threshold 10x, so fewer of the route's minutes are on them."""
    r = timed("walk avoid_above people > 0.8", walk, HARVARD_SQ, FRESH_POND, depart_min=600, avoid_above={sid: threshold})
    store.add(r)
    show(r)
    a, b = share_above(plain, sid, threshold), share_above(r, sid, threshold)
    ok = b < a
    print(f"  share of minutes with {sid} > {threshold}: plain {a:.3f}, avoid_above {b:.3f} "
          f"({r.minutes - plain.minutes:+.1f} min): {'ok' if ok else 'FAILED'}")
    assert ok


def stop_test(park="p_df1c992c99"):
    """The example of the change request: a 5 min walk at green 0.2 plus a 3 min stop at a park whose nearby
    segments are 0.8 gives (5 x 0.2 + 3 x 0.8) / 8 = 0.425; on a 20 min walk (20 x 0.2 + 3 x 0.8) / 23 = 0.278;
    without stops, the walking mean. The routes are made up (real segments, 50 m each, away from the park)
    and so are the values; the place, its segments within 40 m and the scoring code are the real ones."""
    g = graph()
    row = default_con().execute("SELECT lat, lon FROM places WHERE id = ?", [park]).fetchone()
    pts = [(row["lat"], row["lon"])] + [tuple(e) for e in default_con().execute(
        "SELECT lat, lon FROM place_entrances WHERE place_id = ?", [park])]
    near = list(segments_at(tuple(pts)))
    away = [s for i, s in enumerate(g.seg_ids) if i not in set(near)]
    fake = np.full((len(g.seg_ids), 6), 0.2)
    fake[near] = 0.8

    def route(minutes):
        n = int(round(minutes * WALK_M_PER_MIN / 50))
        leg = _leg("walk", minutes, 50 * n, 600, seg_ids=away[:n], seg_m=[50.0] * n,
                   coords=[[row["lat"], row["lon"]], [row["lat"] + 0.002, row["lon"]]])
        return Route("walk", [leg], minutes, 50 * n, 600, 600 + minutes)

    real, score_mod.values = score_mod.values, lambda sid: fake
    try:
        stop = [{"place_id": park, "minutes": 3}]
        got = {(m, bool(st)): score_route(route(m), ["green"], stops=st)["green"] for m in (5, 20) for st in (None, stop)}
        cmp = compare(route(5), route(5), ["green"], stops=stop)["scores"]["green"]
    finally:
        score_mod.values = real
    for (m, st), v in got.items():
        print(f"  {m:2d} min walk{' + 3 min stop' if st else '            '}: green {v}")
    print(f"  compare, stop on b: {cmp}")
    want = {(5, False): 0.2, (5, True): 0.425, (20, False): 0.2, (20, True): 0.278}
    ok = all(got[k]["mean"] == want[k] for k in want) and got[(5, True)]["stop_min"] == 3 \
        and "stop_min" not in got[(5, False)] and cmp["diff"] == 0.225
    print(f"  {len(near)} segments within 40 m of the park; expected 0.2, 0.425, 0.2, 0.278: {'ok' if ok else 'FAILED'}")
    assert ok


if __name__ == "__main__":
    main()
