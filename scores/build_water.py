"""Water score: how close each segment is to water, and whether you can see it.

A geometric model, not a measurement:

  * Water: the city's water bodies layer (Charles River incl. the Broad and Lechmere canals,
    Fresh Pond, Little Fresh Pond, Black's Nook, Jerry's Pond, Little River, Alewife Brook,
    small ponds and streams) plus open-water and river wetlands from the wetlands layer
    (Jerry's Pond, Yates Pond, Millers River, Wellington Brook, ...). Retention basins
    (TYPE RETENT, mostly dry stormwater basins) are left out. Wet areas and marshes
    (WETAREA / FWETAREA, emergent and forested wetlands) count at half weight: you see reeds
    more than water. Pieces less than 2 m apart are merged into one water body.
  * Size: a water body's weight is 0 at 100 m2 and 1 at 2 ha, log-linear between, so a
    fountain-sized pond barely counts and the river and Fresh Pond count fully.
  * Distance: from three points on the segment (both ends and the middle) to points every 5 m
    along each water body's edge. Closeness p(d) = (1 - (d - 10) / 190) ^ 1.5, 1 within 10 m of
    the edge, 0 from 200 m.
  * View: a sight line from the segment point to the water point is blocked when it crosses a
    building footprint. Blocked water counts at 0.35 of its value (you know it's there, and
    you may glimpse it, but you don't walk beside it). Trees, walls and parked cars are not
    modelled.
  * v = max over the segment's points and the water points within 200 m of
    weight x p(d) x (1 if the view is clear, else 0.35).
  * raw = distance in metres from the segment to the nearest water (any size, half-weight
    marsh included).

Docks (points where you can reach the water's edge) go into `extra` as a distance, not into v.
Spray features (waterplay) are not used: they are seasonal playground sprinklers, not open water.
Traffic is deliberately not part of this score (noise is its own score).

Output: data/out/scores/water.json  {segment id: {"v": 0-1, "raw": m to water, "extra": {...}}}
Run from the repository root:  .venv/bin/python scores/build_water.py
"""
from __future__ import annotations

import datetime as dt
import re

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import LineString, Point, shape

from common import OUT, RAW, load_segments, need, read_geojson, register, to_m, write_json

VERSION = "0.1"
NEAR, FAR = 10, 200        # m: p = 1 within NEAR of the edge, 0 from FAR
POWER = 1.5
HIDDEN = 0.35              # value of water behind a building
MARSH = 0.5                # weight of wet areas / marshes
A0, A1 = 100, 20_000       # m2: size weight 0 at A0, 1 at A1 (log-linear)
STEP = 5                   # m between sample points on a water edge
MERGE = 1                  # m: water pieces less than 2 x MERGE apart are one body
DOCK_MAX = 500             # m: dock distance reported up to this

PLACES = [
    ("Charles riverbank, JFK Park to Riverbend", -71.1245, 42.3705, 250),
    ("Magazine Beach", -71.1142, 42.3555, 200),
    ("Fresh Pond Reservation", -71.1489, 42.3852, 550),
    ("Alewife / Little River", -71.1500, 42.3970, 400),
    ("Lechmere Canal / CambridgeSide", -71.0765, 42.3688, 200),
    ("Kendall / Broad Canal", -71.0810, 42.3628, 200),
    ("Harvard Square", -71.1190, 42.3735, 300),
    ("Central Square", -71.1035, 42.3655, 300),
    ("Mid-Cambridge", -71.1080, 42.3730, 400),
]
EXAMPLES = [
    ("Memorial Dr", "Memorial Dr", None),
    ("Fresh Pond Pkwy", "Fresh Pond Pkwy", None),
    ("Concord Ave", "Concord Ave", None),
    ("Alewife Brook Pkwy", "Alewife Brook Pkwy", None),
    ("Cambridgeside Pl", "Cambridgeside Pl", None),
    ("Land Blvd", "Land Blvd", None),
    ("Western Ave", "Western Ave", None),
    ("River St", "River St", None),
    ("Massachusetts Ave", "Mass Ave (Harvard Bridge end)", (-71.0935, 42.3570, 300)),
    ("Massachusetts Ave", "Mass Ave in Central Sq", (-71.1035, 42.3655, 350)),
]


def proj(geom):
    return shapely.transform(geom, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def pm(lon, lat):
    return Point(*to_m(lon, lat))


def load_m(name):
    g = gpd.read_file(need(RAW / f"{name}.geojson", f"Fetch {name}."), engine="pyogrio")
    assert g.crs is not None
    return g.to_crs(26986)


def bodies(geoms):
    """Merge pieces into water bodies; return (polygons, areas)."""
    u = shapely.union_all(shapely.make_valid(np.asarray(geoms)))
    blobs = shapely.get_parts(shapely.union_all(shapely.buffer(u, MERGE)))
    parts = shapely.intersection(blobs, u)
    a = shapely.area(parts)
    return parts[a > 1], a[a > 1]


def clean_name(x):
    x = "" if x is None else str(x).strip()
    return "" if x in ("", "nan", "<Null>", "Upland") or "Fenced" in x else x


def wet_name(x):
    """Wetland names are locations ("Danehy Park", "North of Acorn Park Road"): say it's a wetland."""
    return x if not x or re.search(r"Pond|Brook|River|Pit|Nook|Lake", x) else f"{x} wetland"


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    src = np.array([f["properties"]["src"] for f in segs])
    lines = np.array([proj(LineString(f["geometry"]["coordinates"])) for f in segs])
    n = len(ids)

    wb = load_m("water_bodies")
    wet = load_m("wetlands")
    wsys = wet.WTSYSTEM.fillna("")
    open_w = list(wb[wb.TYPE.isin(["WATER", "POND", "STREAM"])].geometry.values) + \
        list(wet[wsys.str.contains("Unconsolidated|Unconcolidated|Riverine")].geometry.values)
    marsh = list(wb[wb.TYPE.isin(["WETAREA", "FWETAREA"])].geometry.values) + \
        list(wet[wsys.str.contains("Emergent|Forested")].geometry.values)
    ow, ow_a = bodies(open_w)
    mw, mw_a = bodies(marsh)
    mw = shapely.difference(mw, shapely.union_all(ow))          # marsh only where it isn't open water
    keep = shapely.area(mw) > 1
    mw, mw_a = mw[keep], shapely.area(mw[keep])
    polys = np.concatenate([ow, mw])
    area = np.concatenate([ow_a, mw_a])
    kind = np.array(["open"] * len(ow) + ["marsh"] * len(mw))
    weight = np.clip(np.log(np.maximum(area, 1) / A0) / np.log(A1 / A0), 0, 1) * np.where(kind == "marsh", MARSH, 1)

    # names: the largest named feature overlapping each body
    feats = list(wb.geometry.values) + list(wet.geometry.values)
    fnames = [clean_name(x) for x in wb.NAME] + [wet_name(clean_name(x)) for x in wet.NAMELOCATI]
    pi, fi = shapely.STRtree(np.array(feats)).query(polys, predicate="intersects")
    ov = shapely.area(shapely.intersection(polys[pi], np.array(feats)[fi]))
    name = [""] * len(polys)
    best = np.zeros(len(polys))
    for p, f, a in zip(pi, fi, ov):
        if fnames[f] and a > best[p]:
            best[p], name[p] = a, fnames[f]
    print(f"{len(ow)} open-water bodies ({ow_a.sum() / 1e6:.2f} km2), {len(mw)} marsh pieces ({mw_a.sum() / 1e4:.1f} ha)")

    # sample points along every water edge
    edges = shapely.boundary(polys)
    pts, owner = [], []
    for k, e in enumerate(edges):
        L = e.length
        d = np.arange(0, L, STEP)
        pts.append(shapely.line_interpolate_point(e, d)); owner.append(np.full(len(d), k))
    wpts = np.concatenate(pts)
    owner = np.concatenate(owner)
    # name at each edge point: the nearest named feature within 25 m (so Alewife Brook keeps its name
    # where it joins the Little River), else the body's name
    named_i = [i for i, x in enumerate(fnames) if x]
    named_g = np.array(feats)[named_i]
    qi, ni = shapely.STRtree(named_g).query_nearest(wpts, max_distance=25, all_matches=False)
    pt_name = np.array([name[o] for o in owner], dtype=object)
    pt_name[qi] = [fnames[named_i[j]] for j in ni]
    print(f"{len(wpts):,} water-edge points")

    # viewpoints: both ends and the middle of each segment
    vp = np.concatenate([shapely.line_interpolate_point(lines, f, normalized=True) for f in (0, 0.5, 1)])
    vseg = np.tile(np.arange(n), 3)
    inside_water = shapely.STRtree(polys).query(vp, predicate="within")   # bridges, docks over the water
    vi, wi = shapely.STRtree(wpts).query(vp, predicate="dwithin", distance=FAR)
    d = shapely.distance(vp[vi], wpts[wi])
    p = np.clip(1 - (d - NEAR) / (FAR - NEAR), 0, 1) ** POWER
    val = weight[owner[wi]] * p
    use = val > 0.01
    vi, wi, d, val = vi[use], wi[use], d[use], val[use]
    print(f"{len(vi):,} sight lines")

    bld = load_m("buildings")
    bgeom = shapely.make_valid(bld.geometry.values)
    # sight line from the segment point to the water point, shortened by 1 m at the water end so a
    # building whose wall is the water's edge (boathouses, canal-side buildings) doesn't block its own edge
    a_xy, b_xy = shapely.get_coordinates(vp[vi]), shapely.get_coordinates(wpts[wi])
    b_xy = b_xy + (a_xy - b_xy) * (np.minimum(1, d) / np.maximum(d, 1e-9))[:, None]
    sight = shapely.linestrings(np.stack([a_xy, b_xy], axis=1))
    si, _ = shapely.STRtree(bgeom).query(sight, predicate="intersects")
    blocked = np.zeros(len(sight), bool)
    blocked[np.unique(si)] = True
    eff = np.where(blocked, HIDDEN, 1.0) * val

    seg_of = vseg[vi]
    v = np.zeros(n)
    np.maximum.at(v, seg_of, eff)
    vis_best = np.zeros(n)
    np.maximum.at(vis_best, seg_of, np.where(blocked, 0, val))
    all_best = np.zeros(n)
    np.maximum.at(all_best, seg_of, val)
    # viewpoint standing on the water (bridge over the river or a pond)
    on_w = np.zeros(n)
    np.maximum.at(on_w, vseg[inside_water[0]], weight[inside_water[1]])
    on_body = np.full(n, -1)
    on_body[vseg[inside_water[0]]] = inside_water[1]
    v = np.maximum(v, on_w)
    # which body gives the best value
    order = np.lexsort((-eff, seg_of))
    first = np.r_[True, seg_of[order][1:] != seg_of[order][:-1]]
    best_body = np.full(n, -1)
    best_body[seg_of[order][first]] = owner[wi[order][first]]
    best_name = np.full(n, "", dtype=object)
    best_name[seg_of[order][first]] = pt_name[wi[order][first]]

    # raw: distance to the nearest water of any size
    wu = shapely.union_all(polys)
    raw = shapely.distance(lines, wu)
    blocked_flag = (all_best > 0.05) & (vis_best < all_best * 0.999) & (on_w == 0)

    docks = load_m("docks")
    dk = shapely.union_all(shapely.make_valid(docks.geometry.values))
    dock_d = shapely.distance(lines, dk)

    out = {}
    for k, sid in enumerate(ids):
        e = {}
        if on_body[k] >= 0 and on_w[k] >= v[k] and name[on_body[k]]:
            e["name"] = name[on_body[k]]
        elif v[k] > 0 and best_name[k]:
            e["name"] = best_name[k]
        elif on_body[k] >= 0 and name[on_body[k]]:
            e["name"] = name[on_body[k]]
        if blocked_flag[k]:
            e["blocked"] = 1
        if dock_d[k] <= DOCK_MAX:
            e["dock_m"] = int(round(dock_d[k]))
        out[sid] = {"v": round(float(v[k]), 2), "raw": int(round(raw[k])), **({"extra": e} if e else {})}
    write_json(OUT / "water.json", out)

    register({
        "id": "water", "label": "Water", "kind": "static", "unit": "m to the nearest water",
        "high_means": "closer to water, in view", "file": "water.json", "version": VERSION,
        "built": dt.date.today().isoformat(),
        "scale": f"1 = within {NEAR} m of the river or a large pond, in clear view; 0 = no water within {FAR} m. "
                 f"Water behind buildings counts {HIDDEN:.2f}; small ponds and marshes count less",
        "ends": ["No water", "Waterside"],
        "ticks": [[0, f"{FAR} m+"], [0.5, "~100 m"], [1, "at the edge"]],
        "ramp": ["#e3eef0", "#9fdbe0", "#45b5c4", "#1a7f9e", "#0b4870"],   # pale ice ... cyan ... deep teal-blue
        "datasets": ["water_bodies", "wetlands", "buildings", "docks"],
        "caveat": "Distance and building-blocked sight lines only: trees, walls, fences and embankments are not modelled, "
                  "so a sidewalk across a parkway from the river can count as in view.",
    })

    # ---- report ----
    mid = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    cl_feats = read_geojson(RAW / "street_centerlines.geojson")
    cl_lines, cl_names = [], []
    for f in cl_feats:
        g = shape(f["geometry"])
        for part in getattr(g, "geoms", [g]):
            cl_lines.append(proj(part)); cl_names.append(f["properties"].get("Street") or "")
    near = shapely.STRtree(cl_lines).query_nearest(mid, all_matches=False)[1]
    snames = np.array([cl_names[j] for j in near])
    sw = src == "sidewalk_centerlines"

    edges_ = [0, 1e-9, 0.1, 0.25, 0.5, 0.75, 0.9, 1.01]
    labs = ["0 (no water within 200 m)", "0–0.1", "0.1–0.25", "0.25–0.5", "0.5–0.75", "0.75–0.9", "0.9–1"]
    rows = []
    for lab, a_, b_ in zip(labs, [-1] + edges_[1:-1], edges_[1:]):
        sel = (v > a_) & (v < b_) if a_ >= 0 else (v == 0)
        rows.append([lab, f"{sel.sum():,}", f"{sel.mean():.1%}", f"{(sel & ~sw).sum():,}",
                     f"{np.median(raw[sel]):.0f} m" if sel.any() else "–", f"{np.mean(blocked_flag[sel]):.0%}" if sel.any() else "–"])
    tables = [{"title": "Distribution of v",
               "columns": ["v", "Segments", "Share", "of which OSM paths", "Median distance to water", "View blocked"],
               "rows": rows,
               "note": f"{np.mean(v > 0):.1%} of segments have some water within {FAR} m; "
                       f"{np.mean(v >= 0.9):.1%} score 0.9 or more."}]

    rows = []
    for nm, lon, lat, r in PLACES:
        sel = shapely.distance(mid, pm(lon, lat)) <= r
        if sel.any():
            rows.append([nm, f"{sel.sum()}", f"{np.median(raw[sel]):.0f} m", f"{np.mean(blocked_flag[sel]):.0%}",
                         f"{np.median(v[sel]):.2f}", f"{np.percentile(v[sel], 90):.2f}"])
    tables.append({"title": "Places (segments within the radius of a point)",
                   "columns": ["Place", "Segments", "Median distance", "View blocked", "Median v", "90th pct v"], "rows": rows})

    rows = []
    for st, label, where in EXAMPLES:
        sel = (snames == st) & sw
        if where:
            sel &= shapely.distance(mid, pm(where[0], where[1])) <= where[2]
        if sel.any():
            rows.append([label, f"{sel.sum()}", f"{np.median(raw[sel]):.0f} m", f"{np.mean(blocked_flag[sel]):.0%}",
                         f"{np.median(v[sel]):.2f}", f"{np.percentile(v[sel], 90):.2f}"])
    tables.append({"title": "Example streets (sidewalks only)",
                   "columns": ["Street", "Segments", "Median distance", "View blocked", "Median v", "90th pct v"], "rows": rows})

    # Memorial Drive: riverside paths vs the sidewalks along the drive
    md = shapely.union_all([cl_lines[j] for j, s in enumerate(cl_names) if s == "Memorial Dr"])
    near_md = shapely.distance(mid, md) <= 60
    rows = []
    for lab, sel in [("Paths and sidewalks between the drive and the river", near_md & (raw <= 25)),
                     ("Sidewalks 25–60 m from the river (drive side)", near_md & (raw > 25) & (raw <= 60)),
                     ("Further than 60 m from the river (across the drive)", near_md & (raw > 60))]:
        if sel.any():
            rows.append([lab, f"{sel.sum()}", f"{np.median(raw[sel]):.0f} m", f"{np.mean(blocked_flag[sel]):.0%}",
                         f"{np.median(v[sel]):.2f}"])
    tables.append({"title": "Memorial Drive (segments within 60 m of the drive's centre line)",
                   "columns": ["Where", "Segments", "Median distance", "View blocked", "Median v"], "rows": rows})

    big = sorted(zip(area, [nm or "(unnamed)" for nm in name], kind, weight), reverse=True)
    rows = [[nm, k, f"{a / 1e4:.2f} ha", f"{w:.2f}", f"{(np.array(best_body) == i).sum():,}"]
            for i, (a, nm, k, w) in enumerate(zip(area, [nm or "(unnamed)" for nm in name], kind, weight))
            if (np.array(best_body) == i).sum() >= 20]
    rows.sort(key=lambda r: -int(r[4].replace(",", "")))
    tables.append({"title": "Water bodies that give segments their score",
                   "columns": ["Water body", "Kind", "Area", "Size weight", "Segments it scores"], "rows": rows[:14]})

    facts = {"segments": f"{n:,}", "open-water bodies": f"{len(ow)} ({ow_a.sum() / 1e6:.2f} km²)",
             "marsh / wet-area pieces": f"{len(mw)} ({mw_a.sum() / 1e4:.1f} ha, half weight)",
             "largest": "; ".join(f"{nm} {a / 1e4:.0f} ha" for a, nm, k, w in big[:4]),
             "water-edge sample points": f"{len(wpts):,} (every {STEP} m)",
             "sight lines tested": f"{len(sight):,}, {blocked.mean():.0%} blocked by a building",
             "segments with water within 200 m": f"{(v > 0).sum():,} ({np.mean(v > 0):.1%})",
             "segments on a bridge or over water": f"{int((on_w > 0).sum())}",
             "segments within 100 m of a dock": f"{int((dock_d <= 100).sum()):,}",
             "docks": f"{len(docks)}"}
    write_json(OUT / "water_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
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
