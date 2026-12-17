"""Green score: how green it feels to walk a segment, being *in* green rather than *next to* it.

Two parts, combined so either can make up for the other and both together score highest:

  * Green surroundings (gs): the share of the land within 30 m on both sides of the segment
    (a 60 m band with flat ends) that is green land, each piece weighted by the size of the green
    area it belongs to, so a pocket park barely moves the score.
      - Green land: parks and open space whose type is actually green (open_space FCODE 1 city
        parks, 5 cemeteries, 8 historic grounds, 11 golf course, 13 community gardens, 21/22/24/27
        DCR parkland, 41 private open space and 49 playing fields, minus plazas, courts, skate
        parks, pools, walkways, astroturf and stadiums by name), the cemeteries layer, the
        vegetation basemap and vegetated wetlands. Building footprints are cut out.
      - Water (rivers, ponds, open-water wetlands, the reservoir) is neither green nor not green:
        it is left out of the band's area (it has its own score, `water`).
      - Size weight of a green area (green polygons merged when less than 6 m apart):
        0 at 500 m2, 1 at 2 ha (20,000 m2), log-linear between.
      - gs = weighted green share / 0.8, capped at 1. Segments that do not run inside green land
        (less than half their length inside it) are capped at 0.5, so the edge of a park never
        looks like being in it.
  * Trees on the street (T), from the canopy score's output (canopy.json, not recomputed):
    T = 0.7 x min(canopy % / 50, 1) + 0.3 x min(street trees per 100 m / 8, 1)
        + 0.05 per big street tree (trunk >= 24 in, up to 3), capped at 1.
  * v = 1 - (1 - gs) x (1 - 0.7 T): a park path scores ~1 from gs alone; a street with full
    canopy and a row of big trees but no park reaches 0.7; both together approach 1.

The open-space layers stop at the city line: the band is measured over its part inside Cambridge,
and segments whose band is mostly outside get the median gs of measured neighbours within 150 m
(flag extra["outside"] = 1), like the canopy score.

Traffic is deliberately not part of this score (noise is its own score).

Output: data/out/scores/green.json {segment id: {"v": 0-1, "raw": weighted green share %, "extra": {...}}}
Run from the repository root:  .venv/bin/python scores/build_green.py
"""
from __future__ import annotations

import datetime as dt
import json
import re

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import LineString, Point, shape

from common import OUT, RAW, load_segments, need, read_geojson, register, to_m, write_json

VERSION = "0.1"
BUFFER = 30            # m each side of the segment
SHORT = 10             # m: shorter segments get round ends
MERGE = 3              # m: green polygons closer than 2 x MERGE count as one green area
A0, A1 = 500, 20_000   # m2: size weight 0 at A0, 1 at A1 (log-linear)
FULL_SHARE = 0.8       # weighted green share that scores gs = 1
EDGE_CAP = 0.5         # gs cap for segments not inside green land
SIDE_MIN = 0.35        # weighted green share each side needs for the segment to count as "inside" green
SIDE_WATER = 0.25      # a side whose band is less than this share land (river, pond) counts as passing
HALF_WIDTH = {"parkway": 9, "major": 8, "minor_arterial": 6.5, "local": 4.5}   # m, centre line to kerb
FAST = ("Pkwy", "Hwy", "Tpk", "Memorial Dr", "Greenough Blvd", "Land Blvd")
MIN_INSIDE = 0.5       # share of the band inside Cambridge to be measured
FILL_R = 150           # m
CANOPY_FULL = 50       # % canopy for the full canopy part of T
ROW_FULL = 8           # street trees per 100 m for the full row part
BIG_BONUS, BIG_MAX = 0.05, 3
W_CANOPY, W_ROW = 0.7, 0.3
TREE_WEIGHT = 0.7      # how much trees alone can reach

GREEN_FCODES = {1, 5, 8, 11, 13, 21, 22, 24, 27, 41, 49}
NOT_GREEN = re.compile(r"Plaza|Square|Basketball|Court|Underpass|Skatepark|Pool|Rink|Walkway|Landing|Hotel|"
                       r"Rear|Astroturf|Stadium|Dog Run|Path|Easement", re.I)
WET_GREEN = ("Emergent", "Forested", "Upland", "Intermittent")   # vegetated wetland systems

PLACES = [
    ("Fresh Pond Reservation", -71.1489, 42.3852, 500),
    ("Danehy Park", -71.1363, 42.3889, 250),
    ("Cambridge Common", -71.1209, 42.3768, 150),
    ("Linear Park", -71.1332, 42.3979, 250),
    ("Magazine Beach", -71.1142, 42.3555, 200),
    ("Mount Auburn Cemetery edge", -71.1450, 42.3730, 400),
    ("Avon Hill", -71.1255, 42.3800, 400),
    ("Mid-Cambridge", -71.1080, 42.3730, 400),
    ("Central Square", -71.1035, 42.3655, 300),
    ("Kendall Square", -71.0865, 42.3628, 350),
]
EXAMPLES = [
    ("Hubbard Park Rd", "Hubbard Park Rd", None),
    ("Brattle St", "Brattle St", None),
    ("Fayerweather St", "Fayerweather St", None),
    ("Memorial Dr", "Memorial Dr", None),
    ("Fresh Pond Pkwy", "Fresh Pond Pkwy", None),
    ("Alewife Brook Pkwy", "Alewife Brook Pkwy", None),
    ("Garden St", "Garden St", None),
    ("Cambridge St", "Cambridge St", None),
    ("Hampshire St", "Hampshire St", None),
    ("Massachusetts Ave", "Mass Ave in Central Sq", (-71.1035, 42.3655, 350)),
    ("Main St", "Main St in Kendall Sq", (-71.0865, 42.3628, 400)),
    ("Binney St", "Binney St", None),
]


def proj(geom):
    return shapely.transform(geom, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def pm(lon, lat):
    return Point(*to_m(lon, lat))


def size_weight(area):
    return np.clip(np.log(np.maximum(area, 1) / A0) / np.log(A1 / A0), 0, 1)


def load_m(name):
    g = gpd.read_file(need(RAW / f"{name}.geojson", f"Fetch {name}."), engine="pyogrio")
    assert g.crs is not None
    return g.to_crs(26986)


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    src = np.array([f["properties"]["src"] for f in segs])
    lines = np.array([proj(LineString(f["geometry"]["coordinates"])) for f in segs])
    seg_len = shapely.length(lines)
    buf = np.where(seg_len >= SHORT, shapely.buffer(lines, BUFFER, cap_style="flat"), shapely.buffer(lines, BUFFER))

    # ---- green land ----
    os_ = load_m("open_space")
    name = os_.NAME.fillna("").astype(str)
    keep = os_.FCODE.isin(GREEN_FCODES) & ~name.str.contains(NOT_GREEN)
    green_os = os_[keep]
    cem = load_m("cemeteries")
    veg = load_m("vegetation")
    wet = load_m("wetlands")
    wsys = wet.WTSYSTEM.fillna("")
    wet_green = wet[wsys.str.contains("|".join(WET_GREEN)) | (wsys == "") & ~wet.NAMELOCATI.fillna("").str.contains("Fenced")]
    wet_water = wet[wsys.str.contains("Unconsolidated|Unconcolidated|Perennial")]
    wb = load_m("water_bodies")
    wb_water = wb[wb.TYPE.isin(["WATER", "POND", "STREAM", "RETENT"])]
    wb_green = wb[wb.TYPE.isin(["WETAREA", "FWETAREA"])]
    os_water = os_[(os_.FCODE == 99) & (name == "Surface Water")]
    bld = load_m("buildings")
    # roadways, as street centre lines widened by class (DCR parkland polygons include the parkways)
    st = load_m("street_centerlines")
    sname = st.Street.fillna("")
    cls = np.where(sname.apply(lambda n: any(k in n for k in FAST)), "parkway",
                   st.MajorRoad.map({1: "major", 2: "minor_arterial"}).fillna("local"))
    roads = shapely.union_all(shapely.buffer(st.geometry.values, np.array([HALF_WIDTH[c] for c in cls]), cap_style="flat"))

    water = shapely.union_all(shapely.make_valid(np.concatenate(
        [wb_water.geometry.values, wet_water.geometry.values, os_water.geometry.values])))
    green_parts = shapely.make_valid(np.concatenate([green_os.geometry.values, cem.geometry.values, veg.geometry.values,
                                                     wet_green.geometry.values, wb_green.geometry.values]))
    green = shapely.union_all(green_parts)
    green = shapely.difference(green, shapely.union_all(shapely.make_valid(bld.geometry.values)))
    green = shapely.difference(green, water)
    green = shapely.difference(green, roads)
    # green areas: pieces less than 2 x MERGE apart belong to one area
    blobs = shapely.get_parts(shapely.buffer(shapely.union_all(shapely.buffer(green, MERGE)), 0))
    comps = shapely.intersection(blobs, green)
    comp_area = shapely.area(comps)
    keep_c = comp_area > 1
    comps, comp_area = comps[keep_c], comp_area[keep_c]
    comp_w = size_weight(comp_area)
    # name of each area: largest named open space / cemetery overlapping it
    named = np.concatenate([green_os.geometry.values, cem.geometry.values])
    names_ = list(green_os.NAME.fillna("")) + list(cem.NAME.fillna(""))
    ci, ni = shapely.STRtree(named).query(comps, predicate="intersects")
    comp_name = [""] * len(comps)
    best = np.zeros(len(comps))
    ov = shapely.area(shapely.intersection(comps[ci], named[ni]))
    for c, n, a in zip(ci, ni, ov):
        if names_[n].strip() and a > best[c]:
            best[c], comp_name[c] = a, names_[n].strip()
    print(f"{len(green_os)} green open spaces of {len(os_)}, {len(cem)} cemeteries, {len(veg)} vegetation, "
          f"{len(wet_green) + len(wb_green)} vegetated wetlands; {len(comps)} green areas, "
          f"{comp_area.sum() / 1e6:.2f} km2; water {shapely.area(water) / 1e6:.2f} km2")

    # ---- weighted green share in the band ----
    city = shapely.union_all(load_m("city_boundary").geometry.values)
    land = shapely.difference(shapely.intersection(buf, city), water)
    land_area = shapely.area(land)
    inside_city = shapely.area(shapely.intersection(buf, city))
    measured = inside_city >= MIN_INSIDE * shapely.area(buf)

    si, ci = shapely.STRtree(comps).query(buf, predicate="intersects")
    a = shapely.area(shapely.intersection(buf[si], comps[ci]))
    g_plain = np.bincount(si, weights=a, minlength=len(ids))
    g_w = np.bincount(si, weights=a * comp_w[ci], minlength=len(ids))
    share = np.where(land_area > 50, g_w / np.maximum(land_area, 1), 0)
    share_plain = np.where(land_area > 50, g_plain / np.maximum(land_area, 1), 0)
    share, share_plain = np.clip(share, 0, 1), np.clip(share_plain, 0, 1)
    # largest green area touching the band
    big_c = np.full(len(ids), -1)
    order = np.lexsort((-comp_area[ci], si))
    first = np.r_[True, si[order][1:] != si[order][:-1]]
    big_c[si[order][first]] = ci[order][first]

    # inside green land: green on BOTH sides (each 30 m side band, measured like the whole band).
    # A side that is mostly water (riverbank, pond shore) passes; a side that is road or buildings fails.
    tree_c = shapely.STRtree(comps)
    side_ok = np.ones(len(ids), bool)
    for sign in (1, -1):
        side = shapely.buffer(lines, sign * BUFFER, single_sided=True)
        s_land = shapely.difference(shapely.intersection(side, city), water)
        s_land_a = shapely.area(s_land)
        s_si, s_ci = tree_c.query(side, predicate="intersects")
        s_g = np.bincount(s_si, weights=shapely.area(shapely.intersection(side[s_si], comps[s_ci])) * comp_w[s_ci],
                          minlength=len(ids))
        s_share = s_g / np.maximum(s_land_a, 1)
        side_ok &= (s_land_a < SIDE_WATER * shapely.area(side)) | (s_share >= SIDE_MIN)
    inside = side_ok & (share >= SIDE_MIN) & measured

    gs = np.clip(share / FULL_SHARE, 0, 1)
    gs = np.where(inside, gs, np.minimum(gs, EDGE_CAP))
    # border segments: neighbours' median
    mid = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    mi = np.flatnonzero(measured)
    oi, nb = shapely.STRtree(mid[mi]).query(mid[~measured], predicate="dwithin", distance=FILL_R)
    fill = np.full((~measured).sum(), float(np.median(gs[measured])))
    for k in np.unique(oi):
        fill[k] = np.median(gs[mi[nb[oi == k]]])
    gs[~measured] = fill
    share[~measured] = np.nan

    # ---- trees, from the canopy score ----
    can = json.loads(need(OUT / "canopy.json", "Run: .venv/bin/python scores/build_canopy.py").read_text())
    c_pct = np.array([can[s]["raw"] for s in ids], float)
    n_trees = np.array([can[s]["extra"].get("trees", 0) for s in ids], float)
    n_big = np.array([can[s]["extra"].get("big", 0) for s in ids], float)
    per100 = 100 * n_trees / np.maximum(seg_len, 20)
    T = np.clip(W_CANOPY * np.minimum(c_pct / CANOPY_FULL, 1) + W_ROW * np.minimum(per100 / ROW_FULL, 1)
                + BIG_BONUS * np.minimum(n_big, BIG_MAX), 0, 1)

    v = 1 - (1 - gs) * (1 - TREE_WEIGHT * T)

    out = {}
    for k, sid in enumerate(ids):
        e = {"gs": round(float(gs[k]), 2), "trees": round(float(T[k]), 2)}
        if inside[k]:
            e["in_park"] = 1
        if not measured[k]:
            e["outside"] = 1
        if big_c[k] >= 0 and comp_area[big_c[k]] >= 2000:
            e["park_m2"] = int(round(comp_area[big_c[k]], -2))
            if comp_name[big_c[k]]:
                e["park"] = comp_name[big_c[k]]
        raw = None if np.isnan(share[k]) else round(float(100 * share[k]), 1)
        out[sid] = {"v": round(float(v[k]), 2), "raw": raw, "extra": e}
    write_json(OUT / "green.json", out)

    register({
        "id": "green", "label": "Green", "kind": "static", "unit": "% of the land within 30 m that is green (size-weighted)",
        "high_means": "more green land and trees nearby", "file": "green.json", "version": VERSION,
        "built": dt.date.today().isoformat(),
        "scale": "1 = walking through a large park, or a leafy park-side street; ~0.7 = full canopy and big "
                 "street trees but no park; 0 = no green land and no trees",
        "ends": ["Grey", "Green"],
        "ticks": [[0, "grey"], [0.35, "some trees"], [0.7, "leafy street"], [1, "in a park"]],
        "ramp": ["#d8d2a8", "#c2cf62", "#8fbf2f", "#3f9a3a", "#0b6b52"],   # pale straw ... lime ... emerald
        "datasets": ["open_space", "cemeteries", "vegetation", "wetlands", "water_bodies", "buildings", "street_centerlines",
                     "tree_canopy_2024", "street_trees", "city_boundary"],
        "caveat": "City park and open-space layers only: university lawns (Harvard Yard, MIT) and private yards count "
                  "through tree canopy, not as green land. Use this or tree canopy for a green goal, not both.",
    })

    # ---- report ----
    cl_feats = read_geojson(RAW / "street_centerlines.geojson")
    cl_lines, cl_names = [], []
    for f in cl_feats:
        g = shape(f["geometry"])
        for part in getattr(g, "geoms", [g]):
            cl_lines.append(proj(part)); cl_names.append(f["properties"].get("Street") or "")
    near = shapely.STRtree(cl_lines).query_nearest(mid, all_matches=False)[1]
    names = np.array([cl_names[n] for n in near])
    sw = src == "sidewalk_centerlines"

    edges = [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.01]
    rows = []
    for a_, b_ in zip(edges[:-1], edges[1:]):
        sel = (v >= a_) & (v < b_)
        rows.append([f"{a_:.1f}–{min(b_, 1):.1f}", f"{sel.sum():,}", f"{sel.mean():.0%}", f"{(sel & ~sw).sum():,}",
                     f"{np.mean(inside[sel]):.0%}" if sel.any() else "–", f"{np.median(T[sel]):.2f}" if sel.any() else "–"])
    tables = [{"title": "Distribution of v",
               "columns": ["v", "Segments", "Share", "of which park paths (OSM)", "Inside green land", "Median tree part T"],
               "rows": rows,
               "note": f"Median v {np.median(v):.2f}, mean {v.mean():.2f}; sidewalks median {np.median(v[sw]):.2f}, "
                       f"OSM paths median {np.median(v[~sw]):.2f}. {inside.mean():.1%} of segments run inside green land."}]

    rows = []
    med = lambda x: f"{np.median(x):.2f}" if len(x) else "–"
    for nm, lon, lat, r in PLACES:
        sel = shapely.distance(mid, pm(lon, lat)) <= r
        if sel.any():
            rows.append([nm, f"{sel.sum()}", f"{(sel & inside).sum()}", med(v[sel & inside]), med(gs[sel & inside]),
                         med(v[sel & ~inside]), med(T[sel & ~inside])])
    tables.append({"title": "Places (segments within the radius of a point)",
                   "columns": ["Place", "Segments", "Inside green land", "Median v inside", "gs inside",
                               "Median v of the rest", "T of the rest"], "rows": rows})

    rows = []
    for st, label, where in EXAMPLES:
        sel = (names == st) & sw
        if where:
            sel &= shapely.distance(mid, pm(where[0], where[1])) <= where[2]
        if sel.any():
            rows.append([label, f"{sel.sum()}", f"{np.nanmedian(share[sel]) * 100:.0f}%", f"{np.median(gs[sel]):.2f}",
                         f"{np.median(c_pct[sel]):.0f}%", f"{np.median(T[sel]):.2f}", f"{np.median(v[sel]):.2f}",
                         f"{np.percentile(v[sel], 90):.2f}"])
    tables.append({"title": "Example streets (sidewalks only, median of the segments beside each)",
                   "columns": ["Street", "Segments", "Weighted green share", "gs", "Canopy", "T", "v", "90th pct v"],
                   "rows": rows})

    # small parks: sidewalks beside green areas of a given size, not inside
    rows = []
    for lo, hi, lab in [(0, 2000, "under 0.2 ha"), (2000, 5000, "0.2–0.5 ha"), (5000, 20000, "0.5–2 ha"), (20000, 1e9, "2 ha or more")]:
        sel = sw & ~inside & (big_c >= 0) & measured
        sel &= np.isin(big_c, np.flatnonzero((comp_area >= lo) & (comp_area < hi)))
        sel &= share_plain >= 0.15
        if sel.any():
            few = sel & (T < 0.3)
            rows.append([lab, f"{sel.sum():,}", f"{np.median(share_plain[sel]) * 100:.0f}%", f"{np.median(share[sel]) * 100:.0f}%",
                         f"{np.median(gs[sel]):.2f}", f"{np.median(v[sel]):.2f}",
                         f"{np.median(v[few]):.2f} ({few.sum()})" if few.any() else "–"])
    tables.append({"title": "Sidewalks along a park edge, by the park's size",
                   "columns": ["Largest green area beside", "Sidewalks (≥ 15% green, not inside)", "Green share",
                               "Size-weighted share", "gs", "Median v", "Median v with few trees (T < 0.3)"], "rows": rows,
                   "note": "Shows the size weight at work: a pocket park beside the sidewalk barely moves gs."})

    # leafiest streets without parks
    sel = sw & (share_plain < 0.05) & measured
    rows = []
    for lo, hi in [(0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]:
        s2 = sel & (T >= lo) & (T < hi)
        rows.append([f"{lo:.1f}–{min(hi, 1):.1f}", f"{s2.sum():,}", f"{np.median(c_pct[s2]):.0f}%" if s2.any() else "–",
                     f"{np.median(v[s2]):.2f}" if s2.any() else "–"])
    tables.append({"title": "Sidewalks with no green land around (under 5%): the tree part alone",
                   "columns": ["Tree part T", "Sidewalks", "Median canopy", "Median v"], "rows": rows})

    top = sorted([(comp_area[i], comp_name[i] or "(unnamed)", comp_w[i]) for i in range(len(comps))], reverse=True)[:8]
    facts = {"segments": f"{len(ids):,}", "green open spaces used": f"{len(green_os)} of {len(os_)} open-space polygons",
             "green areas (merged)": f"{len(comps):,}, {comp_area.sum() / 1e6:.2f} km²",
             "largest green areas": "; ".join(f"{n} {a / 1e4:.1f} ha" for a, n, w in top),
             "green areas weighing fully (≥ 2 ha)": f"{(comp_area >= A1).sum()}",
             "band": f"{BUFFER} m each side, flat ends (round under {SHORT} m), water left out of the area",
             "segments inside green land": f"{inside.sum():,} ({(inside & ~sw).sum():,} OSM paths, {(inside & sw).sum():,} sidewalks)",
             "segments outside Cambridge (filled in)": f"{(~measured).sum():,}",
             "v = 0.9 or more": f"{np.mean(v >= 0.9):.1%}", "v under 0.2": f"{np.mean(v < 0.2):.1%}"}
    write_json(OUT / "green_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                           "facts": facts, "tables": tables})
    print("; ".join(f"{k}: {x}" for k, x in facts.items()))
    for t in tables:
        print(f"\n{t['title']}\n  " + " | ".join(t["columns"]))
        for row in t["rows"]:
            print("  ", " | ".join(row))
        if t.get("note"):
            print("  ", t["note"])


if __name__ == "__main__":
    main()
