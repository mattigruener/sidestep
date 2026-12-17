"""Local business score: independent, locally owned businesses beside each sidewalk segment.

  * Known local (count 2): Cambridge Local First guide members (curated, geocoded) and the city's Business
    Diversity Directory entries that are brick-and-mortar. Both are self-identified local owners.
  * Likely independent (count 1): OSM shops, cafes, restaurants, bars and pubs (cambridge.osm.pbf points) with a
    name and no brand: no brand / brand:wikidata tag, and a name that no branded OSM place carries
    (catches branches of chains that were mapped without the tag). Vacant shops are dropped.
    The two are not matched: a known-local business that is also in OSM counts 1 + 2 when both points are
    near the segment (being vouched for is worth more).
  * Within RADIUS m of the segment. v = min(weighted count / FULL, 1). raw = weighted count.
    extra = {"indep": OSM independents, "chains": OSM chains, "known": known local, "name": nearest known local}.

Output: data/out/scores/local.json. Run from the repository root:  .venv/bin/python scores/build_local.py
"""
from __future__ import annotations

import datetime as dt
import sys

import numpy as np
import pandas as pd
import pyogrio
import shapely

from common import OUT, RAW, REPO, load_segments, near_sum, need, register, seg_lines, to_m, write_json

sys.path.insert(0, str(REPO))
from agent.citydb.places import OSM, hstore  # noqa: E402

VERSION = "0.2"
RADIUS = 40     # m from the segment
FULL = 6        # weighted businesses that score 1
AMENITY = {"cafe", "restaurant", "fast_food", "bar", "pub", "ice_cream"}


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    lines = seg_lines(segs)

    # OSM businesses
    df = pyogrio.read_dataframe(need(OSM, "Run synth/fetch.py for the OSM extract."), layer="points")
    tags = [hstore(t) for t in df.other_tags]
    biz = [i for i, t in enumerate(tags) if isinstance(df.name.iat[i], str)
           and ((t.get("shop") and t["shop"] != "vacant") or t.get("amenity") in AMENITY)]
    branded = {df.name.iat[i].lower() for i in biz if "brand" in tags[i] or "brand:wikidata" in tags[i]}
    chain = np.array([df.name.iat[i].lower() in branded for i in biz])
    oll = np.array([[g.x, g.y] for g in df.geometry.iloc[biz]])

    # Known local
    clf = pd.read_csv(REPO / "place_data/curated/cambridge_local_first_locations.csv").dropna(subset=["lat", "lon"])
    bdd = pd.read_csv(need(RAW / "business_diversity_directory.csv", "Fetch business_diversity_directory."))
    bdd = bdd[bdd["Business Type"].str.contains("Brick", na=False)].dropna(subset=["Latitude", "Longitude"])
    known = pd.concat([clf.rename(columns={"lon": "x", "lat": "y"})[["name", "x", "y"]],
                       bdd.rename(columns={"Name": "name", "Longitude": "x", "Latitude": "y"})[["name", "x", "y"]]])
    # the same listing in both lists: same name within ~10 m (branches of one business elsewhere are kept)
    known = known.assign(cell=known.x.round(4).astype(str) + "," + known.y.round(4).astype(str))
    known = known.drop_duplicates(subset=["name", "cell"]).drop(columns="cell")
    kll = known[["x", "y"]].to_numpy(float)

    indep = near_sum(lines, oll[~chain], RADIUS)
    chains = near_sum(lines, oll[chain], RADIUS)
    n_known = near_sum(lines, kll, RADIUS)
    score = indep + 2 * n_known
    v = np.minimum(score / FULL, 1)

    kxy = shapely.points(np.column_stack(to_m(kll[:, 0], kll[:, 1])))
    si, pi = shapely.STRtree(kxy).query_nearest(lines, max_distance=RADIUS, all_matches=False)
    nearest = dict(zip(si, known.name.to_numpy()[pi]))

    out = {}
    for k, sid in enumerate(ids):
        e = {"indep": int(indep[k]), "chains": int(chains[k]), "known": int(n_known[k])}
        if k in nearest:
            e["name"] = nearest[k]
        out[sid] = {"v": round(float(v[k]), 2), "raw": float(score[k]), "extra": e}
    write_json(OUT / "local.json", out)

    register({
        "id": "local", "label": "Local businesses", "kind": "static",
        "unit": f"independent businesses within {RADIUS} m (known local count 2 more)",
        "high_means": "more independent businesses nearby", "file": "local.json", "version": VERSION, "built": dt.date.today().isoformat(),
        "scale": f"1 = {FULL} or more (weighted), linear below",
        "ends": ["None", "Many"],
        "ticks": [[0, "0"], [0.5, f"{FULL // 2}"], [1, f"{FULL}+"]],
        "ramp": ["#eef2ea", "#cfe0b8", "#a6c77f", "#6f9f4a", "#3d6b22"],
        "datasets": ["osm_pois", "cambridge_local_first_locations", "business_diversity_directory"],
        "caveat": "'Independent' in OSM means only 'no chain brand found'; known-local lists cover only businesses that "
                  "chose to be listed. No opening hours here: use places for that.",
    })
    write_json(OUT / "local_report.json", {"version": VERSION, "built": dt.date.today().isoformat(), "facts": {
        "OSM businesses": f"{len(biz):,}", "of them chains": f"{int(chain.sum()):,}", "known local": f"{len(known):,}",
        "segments with an independent": f"{np.mean(score > 0):.0%}", "mean v": f"{v.mean():.2f}"}, "tables": []})
    print(f"{len(biz)} OSM businesses ({chain.sum()} chains), {len(known)} known local; "
          f"{np.mean(score > 0):.0%} of segments have one; mean v {v.mean():.2f}")


if __name__ == "__main__":
    main()
