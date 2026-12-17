"""Canopy score: share of the ground beside each sidewalk segment that is under tree canopy (2024).

A direct measurement from the city's canopy map, not a model:

  * Canopy: the city's Tree Canopy 2024 layer (tree_canopy_2024), one polygon per tree crown
    traced from leaf-on aerial imagery and lidar. It includes private trees in yards, parks and
    campuses, not only street trees. The shapefile is in MA State Plane US feet (EPSG:2249);
    it is reprojected to metres (EPSG:26986) like everything else.
  * Each segment gets a 10 m buffer on both sides with flat ends (about 20 m x 50 m), so the
    buffers of consecutive segments don't overlap (segments under 10 m, mostly corners and
    crossings, get round ends instead, so their band is not a sliver). That covers the sidewalk, the trees in the
    planting strip, most of the street next to it and the front yards on the other side.
    raw = % of that buffer under canopy (crown polygons barely overlap; capped at 100).
  * The canopy layer and the tree list stop at the city line. The share is taken over the part
    of the band inside Cambridge; segments whose band is mostly outside (about 1,100 border
    pieces in Somerville, Belmont, Watertown) get the median of measured segments within
    150 m, else the city median, and are flagged extra["outside"] = 1.
  * v = raw / 60, capped at 1: a sidewalk with 60% canopy around it already reads as a
    continuous green tunnel overhead; above that, more canopy changes little for a walker.
    Linear below, so 30% canopy = 0.5.
  * Street trees (street_trees: city, DCR, Harvard and MIT trees, living trees only, SiteType
    "Tree" with no removal date) within 15 m of the segment line go into `extra`, not into v:
    the canopy layer already sees them from above, and young street trees with no canopy yet
    should not count as shade. extra = {"trees": count, "big": count with trunk >= 24 in,
    "flower": count of spring-flowering genera (cherry, pear, crabapple, lilac, serviceberry,
    dogwood, redbud, magnolia, horse chestnut, hawthorn, ...)}.

Season: the canopy is leaf-on (summer imagery). The project evaluates a weekday in May, when
leaves are out; in winter, deciduous canopy gives no shade and much less green.

Output: data/out/scores/canopy.json  {segment id: {"v": 0-1 (1 = leafy), "raw": % canopy, "extra": {...}}}
Run from the repository root:  .venv/bin/python scores/build_canopy.py
"""
from __future__ import annotations

import datetime as dt

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import LineString, Point, shape

from common import OUT, RAW, load_segments, need, read_geojson, register, to_m, write_json

VERSION = "0.2"
BUFFER = 10          # m each side of the sidewalk centerline
FULL = 60            # % canopy that scores 1
SHORT = 10           # m: segments shorter than this get round ends on their buffer
MIN_INSIDE = 0.5     # share of the band that must lie inside Cambridge to be measured
FILL_R = 150         # m: radius for filling segments outside Cambridge
TREE_DIST = 15       # m from the segment line for street trees in `extra`
BIG_DBH = 24         # in, trunk diameter of a "big" tree
CANOPY_ZIP = RAW / "tree_canopy_2024__ENVIRONMENTAL_TreeCanopy2024.shp.zip"
FLOWERING = {"Prunus", "Pyrus", "Malus", "Syringa", "Amelanchier", "Cornus", "Cercis", "Magnolia",
             "Aesculus", "Crataegus", "Cladrastis", "Halesia", "Chionanthus", "Cercidiphyllum"}

# Places for the sanity table: (name, lon, lat, radius m)
PLACES = [
    ("Avon Hill / Brattle St area", -71.1255, 42.3800, 450),
    ("Fresh Pond / Huron Ave", -71.1395, 42.3820, 450),
    ("Mid-Cambridge", -71.1080, 42.3730, 400),
    ("Harvard Square", -71.1190, 42.3735, 300),
    ("Central Square", -71.1035, 42.3655, 350),
    ("Kendall Square", -71.0865, 42.3628, 400),
    ("East Cambridge (Hurley / Berkshire St)", -71.0835, 42.3705, 350),
    ("Alewife (CambridgePark Dr)", -71.1430, 42.3945, 450),
    ("North Point / Cambridge Crossing", -71.0760, 42.3720, 300),
]
# Example streets: (name in centerlines, label, optional (lon, lat, radius m) to pick one stretch)
EXAMPLES = [
    ("Brattle St", "Brattle St", None),
    ("Fayerweather St", "Fayerweather St", None),
    ("Hubbard Park Rd", "Hubbard Park Rd", None),
    ("Linnaean St", "Linnaean St", None),
    ("Garden St", "Garden St", None),
    ("Oxford St", "Oxford St", None),
    ("Memorial Dr", "Memorial Dr", None),
    ("Hurley St", "Hurley St", None),
    ("Berkshire St", "Berkshire St", None),
    ("Cambridge St", "Cambridge St", None),
    ("Massachusetts Ave", "Mass Ave in Central Sq", (-71.1035, 42.3655, 350)),
    ("Main St", "Main St in Kendall Sq", (-71.0865, 42.3628, 400)),
    ("Binney St", "Binney St", None),
]


def proj(geom):
    return shapely.transform(geom, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def pm(lon, lat):
    return Point(*to_m(lon, lat))


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    lines = np.array([proj(LineString(f["geometry"]["coordinates"])) for f in segs])
    seg_len = shapely.length(lines)
    # Short pieces (corners, crossings) get round ends so the band isn't a sliver or empty.
    buf = np.where(seg_len >= SHORT, shapely.buffer(lines, BUFFER, cap_style="flat"), shapely.buffer(lines, BUFFER))
    buf_area = shapely.area(buf)

    # Canopy crowns, in metres.
    can = gpd.read_file(f"zip://{need(CANOPY_ZIP, 'Fetch tree_canopy_2024.')}", engine="pyogrio")
    assert can.crs is not None and "Massachusetts Mainland" in can.crs.name, can.crs   # EPSG:2249, US feet
    can = can.to_crs(26986)
    crowns = shapely.make_valid(can.geometry.values)
    height_m = can["Height_ft"].to_numpy() * 0.3048
    print(f"{len(ids)} segments, {len(crowns):,} crowns, canopy {shapely.area(crowns).sum() / 1e6:.2f} km²")

    si, ci = shapely.STRtree(crowns).query(buf, predicate="intersects")
    inter = shapely.area(shapely.intersection(buf[si], crowns[ci]))
    cov = np.bincount(si, weights=inter, minlength=len(ids))
    # The canopy layer (and the street-tree list) stop at the city line. Measure over the part of
    # the band inside Cambridge; bands mostly outside (border streets in Somerville, Belmont,
    # Watertown) get the median of measured segments within FILL_R m, else the city median.
    city = shapely.union_all(gpd.read_file(need(RAW / "city_boundary.geojson", "Fetch city_boundary.")).to_crs(26986).geometry.values)
    inside = shapely.area(shapely.intersection(buf, city))
    measured = inside >= MIN_INSIDE * buf_area
    pct = np.where(measured, np.minimum(100 * cov / np.maximum(inside, 1e-9), 100), np.nan)
    mid = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    mi = np.flatnonzero(measured)
    oi, ni = shapely.STRtree(mid[mi]).query(mid[~measured], predicate="dwithin", distance=FILL_R)
    city_median = float(np.median(pct[measured]))
    fill = np.full((~measured).sum(), city_median)
    for k in np.unique(oi):
        fill[k] = np.median(pct[mi[ni[oi == k]]])
    pct[~measured] = fill
    n_near_fill = len(np.unique(oi))
    # area-weighted crown height over the sidewalk, for the report only
    hsum = np.bincount(si, weights=inter * height_m[ci], minlength=len(ids))
    v = np.clip(pct / FULL, 0, 1)
    print(f"{len(si):,} buffer-crown pairs")

    # Living street trees.
    tr = gpd.read_file(need(RAW / "street_trees.geojson", "Fetch street_trees."), engine="pyogrio")
    n_all = len(tr)
    tr = tr[(tr.SiteType == "Tree") & tr.RemovalDate.isna() & tr.CartegraphRetireDate.isna()]
    tpts = proj(shapely.points(np.column_stack([tr.geometry.x, tr.geometry.y])))
    dbh = tr.diameter.fillna(0).to_numpy()
    flower = tr.Genus.isin(FLOWERING).to_numpy()
    li, ti = shapely.STRtree(lines).query(tpts, predicate="dwithin", distance=TREE_DIST)
    # each tree counts once, for its nearest segment
    d = shapely.distance(tpts[li], lines[ti])
    order = np.lexsort((d, li))
    first = np.r_[True, li[order][1:] != li[order][:-1]]
    tree_i, seg_i = li[order][first], ti[order][first]
    n_trees = np.bincount(seg_i, minlength=len(ids))
    n_big = np.bincount(seg_i, weights=dbh[tree_i] >= BIG_DBH, minlength=len(ids)).astype(int)
    n_flower = np.bincount(seg_i, weights=flower[tree_i], minlength=len(ids)).astype(int)
    print(f"{len(tr):,} living trees of {n_all:,} records; {len(tree_i):,} within {TREE_DIST} m of a segment")

    out = {}
    for k, sid in enumerate(ids):
        e = {"trees": int(n_trees[k])}
        if not measured[k]:
            e["outside"] = 1      # outside Cambridge: raw and v are filled in, not measured
        if n_big[k]:
            e["big"] = int(n_big[k])
        if n_flower[k]:
            e["flower"] = int(n_flower[k])
        out[sid] = {"v": round(float(v[k]), 2), "raw": round(float(pct[k]), 1), "extra": e}
    write_json(OUT / "canopy.json", out)

    register({
        "id": "canopy", "label": "Tree canopy", "kind": "static", "unit": "% of a 20 m band under tree canopy",
        "high_means": "more tree canopy", "file": "canopy.json", "version": VERSION,
        "built": dt.date.today().isoformat(),
        "scale": f"1 = {FULL}% canopy or more, 0 = none (linear)",
        "ends": ["Bare", "Leafy"],
        "ticks": [[0, "0%"], [0.5, f"{FULL // 2}%"], [1, f"{FULL}%+"]],
        "ramp": ["#c9b99a", "#a9bf78", "#6fa556", "#33803f", "#0f5128"],   # v = 0 (bare, sand) ... 1 (dark green)
        "datasets": ["tree_canopy_2024", "street_trees", "city_boundary"],
        "caveat": "Leaf-on canopy from 2024 aerial imagery, private trees included; in winter deciduous trees give "
                  "little shade. Street-tree counts are shown as details but do not change the score.",
    })

    # ---- report ----
    rec = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    cl_feats = read_geojson(RAW / "street_centerlines.geojson")
    cl_lines, cl_names, cl_major = [], [], []
    for f in cl_feats:
        g = shape(f["geometry"])
        for part in getattr(g, "geoms", [g]):
            cl_lines.append(proj(part)); cl_names.append(f["properties"].get("Street") or "")
            cl_major.append(f["properties"].get("MajorRoad"))
    near = shapely.STRtree(cl_lines).query_nearest(rec, all_matches=False)[1]
    names = np.array([cl_names[n] for n in near])
    major = np.array([{1: "major", 2: "minor arterial"}.get(cl_major[n], "local") for n in near])
    per100 = lambda sel: 100 * n_trees[sel].sum() / seg_len[sel].sum()

    edges = [0, 5, 10, 20, 30, 40, 60, 80, 100.01]
    rows = []
    for a, b in zip(edges[:-1], edges[1:]):
        sel = (pct >= a) & (pct < b) & measured
        rows.append([f"{a:g}–{min(b, 100):g}%", f"{sel.sum():,}", f"{sel.sum() / measured.sum():.0%}",
                     f"{np.clip(a / FULL, 0, 1):.2f}–{np.clip(min(b, 100) / FULL, 0, 1):.2f}",
                     f"{per100(sel):.1f}" if sel.any() else "–"])
    pm_ = pct[measured]
    tables = [{"title": "Distribution (segments measured inside Cambridge)",
               "columns": ["Canopy over the 20 m band", "Segments", "Share", "Score v", "Street trees per 100 m"],
               "rows": rows,
               "note": f"Median {np.median(pm_):.0f}%, mean {pm_.mean():.0f}%; 10th percentile {np.percentile(pm_, 10):.0f}%, "
                       f"90th {np.percentile(pm_, 90):.0f}%. {np.mean(v[measured] >= 1):.0%} of measured segments score 1."}]

    rows = []
    for name, lon, lat, r in PLACES:
        sel = (shapely.distance(rec, pm(lon, lat)) <= r) & measured
        if sel.any():
            rows.append([name, f"{sel.sum()}", f"{np.median(pct[sel]):.0f}%", f"{np.percentile(pct[sel], 25):.0f}–{np.percentile(pct[sel], 75):.0f}%",
                         f"{np.mean(v[sel]):.2f}", f"{per100(sel):.1f}"])
    tables.append({"title": "Places (measured segments within the radius of a point)",
                   "columns": ["Place", "Segments", "Median canopy", "Middle half", "Mean v", "Street trees per 100 m"],
                   "rows": rows})

    rows = []
    for st, label, where in EXAMPLES:
        sel = (names == st) & measured
        if where:
            sel &= shapely.distance(rec, pm(where[0], where[1])) <= where[2]
        if sel.any():
            mh = hsum[sel].sum() / cov[sel].sum() if cov[sel].sum() else 0
            rows.append([label, f"{sel.sum()}", f"{np.median(pct[sel]):.0f}%", f"{np.median(v[sel]):.2f}",
                         f"{per100(sel):.1f}", f"{int(n_big[sel].sum())}", f"{mh:.0f} m"])
    tables.append({"title": "Example streets (median of the segments beside each)",
                   "columns": ["Street", "Segments", "Canopy", "v", "Street trees per 100 m", "Big trees (≥ 24 in)", "Mean crown height"],
                   "rows": rows})

    rows = []
    for c in ["major", "minor arterial", "local"]:
        sel = (major == c) & measured
        rows.append([c, f"{sel.sum():,}", f"{np.median(pct[sel]):.0f}%", f"{np.mean(pct[sel] < 10):.0%}", f"{per100(sel):.1f}"])
    tables.append({"title": "By road class of the nearest street",
                   "columns": ["Class", "Segments", "Median canopy", "Under 10% canopy", "Street trees per 100 m"], "rows": rows})

    # do street trees and canopy agree?
    tp100 = 100 * n_trees / np.maximum(seg_len, 1)
    long_ = measured & (seg_len >= 20)
    rows = []
    for a, b, lab in [(0, 0.01, "none"), (0.01, 2, "under 2"), (2, 4, "2–4"), (4, 8, "4–8"), (8, 1e9, "8 or more")]:
        sel = (tp100 >= a) & (tp100 < b) & measured
        rows.append([lab, f"{sel.sum():,}", f"{np.median(pct[sel]):.0f}%" if sel.any() else "–"])
    tables.append({"title": "Street trees vs canopy",
                   "columns": ["Street trees per 100 m", "Segments", "Median canopy"], "rows": rows,
                   "note": f"Spearman rank correlation between the two: "
                           f"{np.corrcoef(np.argsort(np.argsort(tp100[measured])), np.argsort(np.argsort(pm_)))[0, 1]:.2f} "
                           f"(segments of 20 m or more: {np.corrcoef(np.argsort(np.argsort(tp100[long_])), np.argsort(np.argsort(pct[long_])))[0, 1]:.2f})."})

    facts = {"segments": f"{len(ids):,}", "canopy crowns (2024)": f"{len(crowns):,}",
             "canopy area in the layer": f"{shapely.area(crowns).sum() / 1e6:.2f} km²",
             "buffer": f"{BUFFER} m each side, flat ends ({np.mean(seg_len < SHORT):.0%} of segments, under {SHORT} m, round ends)", "buffer-crown pairs": f"{len(si):,}",
             "street-tree records": f"{n_all:,}", "living trees": f"{len(tr):,}",
             f"living trees within {TREE_DIST} m of a segment": f"{len(tree_i):,}",
             "big trees (≥ 24 in) beside segments": f"{int(n_big.sum()):,}",
             "spring-flowering trees beside segments": f"{int(n_flower.sum()):,}",
             "segments with no canopy at all": f"{np.mean(pct[measured] == 0):.1%} of measured",
             "segments outside Cambridge (filled in)": f"{(~measured).sum():,}: {n_near_fill:,} from neighbours within {FILL_R} m, "
                                                       f"{(~measured).sum() - n_near_fill:,} with the city median ({city_median:.0f}%)"}
    write_json(OUT / "canopy_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                            "facts": facts, "tables": tables})
    print("; ".join(f"{k}: {v}" for k, v in facts.items()))
    for t in tables:
        print(f"\n{t['title']}\n  " + " | ".join(t["columns"]))
        for row in t["rows"]:
            print("  ", " | ".join(row))
        if t.get("note"):
            print("  ", t["note"])


if __name__ == "__main__":
    main()
