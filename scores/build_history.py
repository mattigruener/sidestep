"""History score: historic sites and old buildings beside each sidewalk segment.

Follows place_data/docs/SIGNALS.md ("History"):

  * Named sites (the strong part): standing points of the state's historic inventory
    (mhc_historic_inventory, demolished ones dropped) and the city's historical markers, within
    SITE_R m of the segment. A site that is designated (National Register, local historic district,
    landmark, preservation restriction: LEGEND other than "Inventoried Property") counts 2, others 1.
  * Old fabric (the mild part): share of buildings within OLD_R m built before OLD_YEAR, from the
    assessor's property database, one row per gisid + bldgnum (condos repeat the building).
  * v = W_SITES * min(sites / FULL_SITES, 1) + (1 - W_SITES) * old share.
    raw = weighted site count. extra = {"sites": n, "old": % pre-1900 (of n_bldg), "n_bldg": n,
    "name": the nearest named site, with year and style}.

Output: data/out/scores/history.json. Run from the repository root:  .venv/bin/python scores/build_history.py
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import shapely

from common import OUT, RAW, load_segments, near_sum, need, read_geojson, register, seg_lines, to_m, write_json

VERSION = "0.1"
SITE_R = 30        # m from the segment for a named site
OLD_R = 30         # m for buildings in the old-fabric share
OLD_YEAR = 1900
FULL_SITES = 4     # weighted sites that score the full site part
W_SITES = 0.6      # weight of the site part; the rest is old fabric
MIN_BLDG = 3       # fewer buildings than this nearby: old share counts as 0


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    lines = seg_lines(segs)

    # Named sites
    mhc = [f for f in read_geojson(need(RAW / "mhc_historic_inventory.geojson", "Fetch mhc_historic_inventory."))
           if f["geometry"] and f["properties"]["DEMOLISHED"].strip().lower() != "y"]
    marks = read_geojson(need(RAW / "historical_markers.geojson", "Fetch historical_markers."))
    site_ll = np.array([f["geometry"]["coordinates"][:2] for f in mhc + marks])
    site_w = [2 if f["properties"]["LEGEND"] != "Inventoried Property" else 1 for f in mhc] + [1] * len(marks)
    site_name = [label(f["properties"]) for f in mhc] + [f["properties"]["Name"] for f in marks]
    sites = near_sum(lines, site_ll, SITE_R, site_w)
    n_sites = near_sum(lines, site_ll, SITE_R)

    # nearest named site per segment, for the agent and the map
    xy = shapely.points(np.column_stack(to_m(site_ll[:, 0], site_ll[:, 1])))
    named = np.array([bool(n) for n in site_name])
    si, pi = shapely.STRtree(xy[named]).query_nearest(lines, max_distance=SITE_R, all_matches=False)
    nearest = dict(zip(si, np.array(site_name, dtype=object)[named][pi]))

    # Old fabric
    pdb = pd.read_csv(need(RAW / "cambridge_property_database.csv", "Fetch cambridge_property_database."))
    pdb = pdb.dropna(subset=["latitude", "longitude"]).drop_duplicates(["gisid", "bldgnum"])
    year = pd.to_numeric(pdb.condition_yearbuilt, errors="coerce")
    pdb = pdb[year > 1600]
    bll = pdb[["longitude", "latitude"]].to_numpy(float)
    n_bldg = near_sum(lines, bll, OLD_R)
    n_old = near_sum(lines, bll, OLD_R, (year[year > 1600] < OLD_YEAR).to_numpy())
    old = np.where(n_bldg >= MIN_BLDG, n_old / np.maximum(n_bldg, 1), 0)

    v = W_SITES * np.minimum(sites / FULL_SITES, 1) + (1 - W_SITES) * old
    out = {}
    for k, sid in enumerate(ids):
        e = {"sites": int(n_sites[k]), "old": round(100 * float(old[k])), "n_bldg": int(n_bldg[k])}
        if k in nearest:
            e["name"] = nearest[k]
        out[sid] = {"v": round(float(v[k]), 2), "raw": float(sites[k]), "extra": e}
    write_json(OUT / "history.json", out)

    register({
        "id": "history", "label": "History", "kind": "static", "unit": f"historic sites within {SITE_R} m (designated count 2)",
        "high_means": "more historic sites and old buildings", "file": "history.json", "version": VERSION, "built": dt.date.today().isoformat(),
        "scale": f"{W_SITES:.0%} named sites (full at {FULL_SITES}) + {1 - W_SITES:.0%} share of buildings built before {OLD_YEAR}",
        "ends": ["Newer", "Historic"],
        "ticks": [[0, "none"], [0.5, "some"], [1, "rich"]],
        "ramp": ["#e8e2d6", "#d6c3a0", "#bf9a64", "#9a6b35", "#6b4218"],
        "datasets": ["mhc_historic_inventory", "historical_markers", "cambridge_property_database"],
        "caveat": "The state survey favours famous and designated buildings; many old buildings were never surveyed. "
                  "Old is not always charming: the old-building share is a mild signal, named sites a stronger one.",
    })
    write_json(OUT / "history_report.json", {"version": VERSION, "built": dt.date.today().isoformat(), "facts": {
        "segments": f"{len(ids):,}", "named sites (standing MHC + markers)": f"{len(site_ll):,}",
        "buildings with a year": f"{len(pdb):,}", f"buildings before {OLD_YEAR}": f"{int((year[year > 1600] < OLD_YEAR).sum()):,}",
        "segments with a site": f"{np.mean(n_sites > 0):.0%}", "mean v": f"{v.mean():.2f}"}, "tables": []})
    print(f"{len(site_ll)} sites, {len(pdb)} buildings; {np.mean(n_sites > 0):.0%} of segments have a site; mean v {v.mean():.2f}")


def label(p: dict) -> str:
    """'Fuller, Margaret House' -> 'Margaret Fuller House, 1806, Federal'."""
    name = (p["HISTORIC_N"] or "").strip()
    if not name:
        return ""
    last, _, rest = name.partition(", ")
    if rest and " " in rest:
        first, _, what = rest.rpartition(" ") if rest.endswith(("House", "Building", "Block", "Store")) else (rest, "", "")
        name = f"{first} {last} {what}".strip() if what else f"{rest} {last}"
    bits = [name, (p["CONSTRUCTI"] or "").strip(), (p["ARCHITECTU"] or "").split(";")[0].strip()]
    return ", ".join(b for b in bits if b)


if __name__ == "__main__":
    main()
