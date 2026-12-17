"""Dogs score (time of day): chance of meeting at least one dog in 5 minutes of walking on a segment.

A model, not a count of dogs seen:

  * Dogs: active licences in Dogs of Cambridge (dogs_of_cambridge, "Is Active"). Their home location
    is masked to one point per neighborhood, so dogs are known per neighborhood only. Licensed dogs
    are scaled up by 1 / LICENSED (not every dog is licensed).
  * Walking: each dog is walked WALK_M metres a day, shared out over the walkable segments of its
    neighborhood (segment midpoint in the neighborhood polygon; segments outside Cambridge take the
    nearest neighborhood and get extra["outside"] = 1) in proportion to length x weight:
    PARK_W in or beside a park, nature area or waterfront (the agent's places: within PARK_D m of the
    outline; not cemeteries or playgrounds, where dogs are mostly not allowed), DOG_PARK_W within
    DOG_PARK_D m of a dog park, MAJOR_W beside a major road (MAJOR_D m), otherwise 1.
    Inside Cambridge each neighborhood's total stays the same: parks gain what ordinary streets lose.
    Segments outside Cambridge get the nearest neighborhood's rate on top (they are not in its total).
    -> dog passes per metre of segment per day = dogs * WALK_M * weight / sum(length * weight) in the neighborhood.
  * Hour of day: SHARE gives the part of the day's dog walking in each period (peaks before and after
    work); per hour = share / hours in the period.
  * Meeting: dogs on the street per metre = passes per hour / DOG_SPEED. A walker meets the dogs coming
    the other way (half of them, closing at about twice the walking speed), so the expected number met
    over L metres is about density * L. Over 5 minutes (L = 400 m at 4.8 km/h):
    raw = expected dogs met, v = P(at least one) = 1 - exp(-raw).

v is informational: dog lovers want more, people afraid of dogs want fewer.
Output: data/out/scores/dogs.json. Run from the repository root:  .venv/bin/python scores/build_dogs.py
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import shapely

from common import REPO, OUT, PERIODS, RAW, load_segments, need, period_hours, read_geojson, register, seg_lines, to_m, write_json

VERSION = "0.1"
LICENSED = 0.5        # share of dogs that are licensed (assumption)
WALK_M = 2500         # m walked per dog per day: two walks of ~25 min (assumption)
DOG_SPEED = 3000      # m/h of a dog walk
L_WALK = 400          # m: 5 minutes of walking at 4.8 km/h
PARK_W = 3            # weight of a path in or beside a park (assumption)
PARK_D = 20           # m from a park outline
DOG_PARK_W = 5        # weight near a dog park (assumption); only 2 are mapped in OSM
DOG_PARK_D = 150      # m from a dog park
MAJOR_W = 0.5         # weight beside a major road (assumption)
MAJOR_D = 15          # m from a major road's centerline
PARK_CATS = {"park", "nature", "waterfront"}
PLACES = REPO / "data/out/places"
SHARE = {"early": 0.15, "am": 0.25, "midday": 0.20, "pm": 0.22, "evening": 0.15, "night": 0.03}   # sums to 1


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    lines = seg_lines(segs)
    seg_len = shapely.length(lines)
    mid = shapely.line_interpolate_point(lines, 0.5, normalized=True)

    hoods = read_geojson(need(RAW / "neighborhoods.geojson", "Fetch neighborhoods."))
    names = [h["properties"]["NAME"] for h in hoods]
    polys = [shapely.transform(shapely.geometry.shape(h["geometry"]), lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))
             for h in hoods]
    tree = shapely.STRtree(polys)
    inside = np.zeros(len(ids), bool)
    si, hi = tree.query(mid, predicate="within")
    hood = np.full(len(ids), -1)
    hood[si], inside[si] = hi, True
    rest = np.flatnonzero(hood < 0)
    hood[rest] = tree.query_nearest(mid[rest], all_matches=False)[1]

    weight = segment_weights(mid)

    dogs = pd.read_csv(need(RAW / "dogs_of_cambridge.csv", "Fetch dogs_of_cambridge."))
    active = dogs[dogs["Is Active"] == True].Neighborhood.value_counts()   # noqa: E712
    n_dogs = np.array([active.get(n, 0) for n in names]) / LICENSED
    hood_m = np.bincount(hood[inside], weights=seg_len[inside], minlength=len(names))
    hood_wm = np.bincount(hood[inside], weights=(seg_len * weight)[inside], minlength=len(names))
    passes_day = n_dogs * WALK_M / hood_m                     # per neighborhood, if spread evenly (report)
    seg_passes = n_dogs[hood] * WALK_M * weight / hood_wm[hood]   # dog passes per metre per day, per segment

    per_hour = np.array([SHARE[p["id"]] / len(period_hours(p)) for p in PERIODS])
    raw = seg_passes[:, None] * per_hour[None, :] / DOG_SPEED * L_WALK   # expected dogs met in 5 min
    v = 1 - np.exp(-raw)

    out = {}
    for k, sid in enumerate(ids):
        e = {"hood": names[hood[k]], "dogs": int(round(n_dogs[hood[k]] * LICENSED)), "w": float(weight[k])}
        if not inside[k]:
            e["outside"] = 1
        out[sid] = {"v": [round(float(x), 3) for x in v[k]], "raw": [round(float(x), 3) for x in raw[k]], "extra": e}
    write_json(OUT / "dogs.json", out)

    register({
        "id": "dogs", "label": "Dogs", "kind": "time_of_day", "unit": "expected dogs met in 5 min of walking",
        "high_means": "more dogs about", "file": "dogs.json", "version": VERSION,
        "built": dt.date.today().isoformat(),
        "scale": "v = chance of meeting at least one dog in 5 minutes (400 m) of walking",
        "ends": ["Few dogs", "Many dogs"],
        "ticks": [[0, "0%"], [0.25, "25%"], [0.5, "50%"], [0.75, "75%"]],
        "ramp": ["#f2efe9", "#e8cfa6", "#d9a35f", "#b9722f", "#7f4514"],
        "datasets": ["dogs_of_cambridge", "neighborhoods", "open_space", "osm_pois", "major_roads"],
        "caveat": "Modelled from licensed dogs per neighborhood (homes are masked), so streets within a neighborhood "
                  "are weighted by guesses: parks x3, near a dog park x5, major roads x0.5. Assumes half of dogs are "
                  "licensed and 2.5 km of walking per dog a day. Only 2 dog parks are mapped.",
    })
    rows = [[n, f"{active.get(n, 0)}", f"{hood_m[i] / 1000:.0f} km"] + [f"{1 - np.exp(-passes_day[i] * h / DOG_SPEED * L_WALK):.0%}" for h in per_hour]
            for i, n in sorted(enumerate(names), key=lambda t: -passes_day[t[0]])]
    write_json(OUT / "dogs_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
        "facts": {"active licences": f"{int(active.sum()):,}", "assumed dogs": f"{int(n_dogs.sum()):,}",
                  "segments by weight": ", ".join(f"x{w:g}: {c:,}" for w, c in zip(*np.unique(weight, return_counts=True))),
                  "segments outside Cambridge (nearest neighborhood)": f"{(~inside).sum():,}"},
        "tables": [{"title": "Chance of meeting a dog in 5 minutes, by neighborhood (if spread evenly; parks are higher)",
                    "columns": ["Neighborhood", "Active licences", "Walkable segments (km)"] + [p["label"] for p in PERIODS],
                    "rows": rows}]})
    for r in rows:
        print("  ".join(r))


def segment_weights(mid):
    """Weight per segment midpoint: parks PARK_W, near a dog park DOG_PARK_W, beside a major road x MAJOR_W."""
    places = {p["properties"]["id"]: p["properties"] for p in read_geojson(need(PLACES / "places.geojson", "Run agent/citydb/places.py."))}
    parks, dog_parks = [], []
    for a in read_geojson(PLACES / "areas.geojson"):
        p = places[a["properties"]["place_id"]]
        g = shapely.transform(shapely.geometry.shape(a["geometry"]), lambda c: np.column_stack(to_m(c[:, 0], c[:, 1])))
        if p["subcategory"] == "dog_park":
            dog_parks.append(g)
        elif p["category"] in PARK_CATS:
            parks.append(g)
    roads = [shapely.transform(shapely.geometry.shape(f["geometry"]), lambda c: np.column_stack(to_m(c[:, 0], c[:, 1])))
             for f in read_geojson(need(RAW / "major_roads.geojson", "Fetch major_roads.")) if f["properties"]["MAJORROAD"] == 1]
    near = lambda geoms, d: np.isin(np.arange(len(mid)), shapely.STRtree(geoms).query(mid, predicate="dwithin", distance=d)[0])
    w = np.where(near(parks, PARK_D), PARK_W, 1.0)
    if dog_parks:
        w = np.where(near(dog_parks, DOG_PARK_D), np.maximum(w, DOG_PARK_W), w)
    return np.where(near(roads, MAJOR_D), w * MAJOR_W, w)


if __name__ == "__main__":
    main()
