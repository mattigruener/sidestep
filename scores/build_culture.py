"""Culture score: cultural places beside each sidewalk segment.

Reads the agent's places (data/out/places/places.geojson, built by agent/citydb/places.py from OSM, Cambridge
Arts public art, libraries and other city layers), so the score and the places the agent can name agree:

  * Counted: category culture (public art, murals, libraries, museums, galleries, theatres, bookshops,
    public bookcases) and the social places that anchor communities (places of worship, community centres).
    Historic sites and decorative fountains are left out: historic sites have their own score (history).
  * Destinations you can go into (library, museum, gallery, theatre) count 2, the rest 1, within RADIUS m.
  * v = min(weighted count / FULL, 1). raw = weighted count. extra = {"n": places, "name": the nearest one}.

Output: data/out/scores/culture.json. Run from the repository root:  .venv/bin/python scores/build_culture.py
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import shapely

from common import OUT, REPO, load_segments, near_sum, need, read_geojson, register, seg_lines, to_m, write_json

VERSION = "0.1"
RADIUS = 40     # m from the segment
FULL = 4        # weighted places that score 1
SUBS = {"artwork": 1, "mural": 1, "public_bookcase": 1, "bookshop": 1, "library": 2, "museum": 2, "gallery": 2,
        "theatre": 2, "place_of_worship": 1, "community_centre": 1}
PLACES = REPO / "data/out/places/places.geojson"


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    lines = seg_lines(segs)
    places = [p for p in read_geojson(need(PLACES, "Run: .venv/bin/python agent/citydb/places.py"))
              if p["properties"]["category"] in ("culture", "social") and p["properties"]["subcategory"] in SUBS]
    ll = np.array([p["geometry"]["coordinates"] for p in places])
    w = [SUBS[p["properties"]["subcategory"]] for p in places]
    score, n = near_sum(lines, ll, RADIUS, w), near_sum(lines, ll, RADIUS)
    v = np.minimum(score / FULL, 1)

    named = [i for i, p in enumerate(places) if p["properties"]["name"]]
    xy = shapely.points(np.column_stack(to_m(ll[named, 0], ll[named, 1])))
    si, pi = shapely.STRtree(xy).query_nearest(lines, max_distance=RADIUS, all_matches=False)
    nearest = {s: places[named[p]]["properties"] for s, p in zip(si, pi)}

    out = {}
    for k, sid in enumerate(ids):
        e = {"n": int(n[k])}
        if k in nearest:
            e["name"] = f"{nearest[k]['name']} ({nearest[k]['subcategory'].replace('_', ' ')})"
        out[sid] = {"v": round(float(v[k]), 2), "raw": float(score[k]), "extra": e}
    write_json(OUT / "culture.json", out)

    register({
        "id": "culture", "label": "Culture", "kind": "static", "unit": f"cultural places within {RADIUS} m (venues count 2)",
        "high_means": "more cultural places nearby", "file": "culture.json", "version": VERSION, "built": dt.date.today().isoformat(),
        "scale": f"1 = {FULL} or more (weighted), linear below",
        "ends": ["None", "Rich"],
        "ticks": [[0, "0"], [0.5, f"{FULL // 2}"], [1, f"{FULL}+"]],
        "ramp": ["#ece9f2", "#c9bfdf", "#9f8cc6", "#7457a8", "#4a2c7f"],
        "datasets": ["osm_pois", "public_art_points", "libraries"],
        "caveat": "Counts what is mapped: OSM and the city's public art and libraries. Community and cultural meaning "
                  "(heritage trails, ethnic grocers, festivals) is only partly captured; historic sites are in 'history'.",
    })
    subs = {s: sum(p["properties"]["subcategory"] == s for p in places) for s in SUBS}
    write_json(OUT / "culture_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
        "facts": {"places counted": f"{len(places):,}", **{k.replace('_', ' '): f"{c:,}" for k, c in subs.items()},
                  "segments with one": f"{np.mean(n > 0):.0%}", "mean v": f"{v.mean():.2f}"}, "tables": []})
    print(f"{len(places)} places; {np.mean(n > 0):.0%} of segments have one; mean v {v.mean():.2f}")


if __name__ == "__main__":
    main()
