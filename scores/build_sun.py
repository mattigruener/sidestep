"""Sun score: share of each segment's length in direct sun, per time period, on one assumed date.

A geometric shadow model, not a measurement:

  * Date: the autumn equilux, when day and night are equal (DATE below, Wed 25 Sep 2030: 12 h 1 min of
    daylight in Cambridge), clear sky, trees still in leaf. It is the profiles' date (agent/build_profiles.py);
    change both together.
  * Sun position: NOAA solar-position formulas (declination, equation of time, hour angle) for
    Cambridge (42.375 N, 71.11 W), US Eastern daylight time. Times every 15 min (:08, :23, :38, :53)
    inside each period; a time counts only when the sun is at least MIN_EL degrees up.
  * Building shadows: the city's footprints (buildings) extruded to a height halfway between the
    roofline edge (ELEV_GL) and the highest point (TOP_GL), both US feet above ground. The shadow
    of an extruded footprint = the footprint + every edge swept along the shadow vector
    (length = height / tan(elevation), direction = away from the sun). Exact for flat roofs.
  * Tree shadows: the city's 2024 leaf-on canopy crowns (tree_canopy_2024, lidar height per
    crown). Ground under a crown is always shaded (canopy overhead). The crown also casts a
    shadow: the convex hull of the crown moved by the shadow vector of its base (1/3 of the
    tree's height, the clear trunk below the crown) and of its top. Leaf-on crowns let
    CANOPY_TRANSMITTANCE (25%) of the direct beam through; overlapping crowns count once.
  * Points every <= 5 m along each segment. A point gets 100% of direct sun in no shadow, 0% in a
    building's shadow, 25% in tree shade only. raw = % of direct sunlight reaching the segment
    (length-weighted), averaged over the period's daylit times; v = raw/100.
    Neutral score: v = 1 is sunny, which is good for morning light and bad in summer heat.
    Periods with no daylit time (night, and evening after sunset) are null.
  * extra: at midday (10-16), % of length shaded by buildings ("bldg") and % shaded only by
    trees ("tree").

Not modelled: clouds, buildings outside Cambridge (their footprints stop at the city line),
terrain, awnings and arcades, light through leaves, reflections. See scores/writeups/sun.md.

Output: data/out/scores/sun.json  {segment id: {"v": [6 periods, 0-1 or null], "raw": [% x 6], "extra": {...}}}
Run from the repository root:  .venv/bin/python scores/build_sun.py
"""
from __future__ import annotations

import datetime as dt
import math
import time

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import LineString, Point, shape

from common import OUT, PERIODS, RAW, load_segments, need, read_geojson, register, to_m, write_json

VERSION = "0.2"
DATE = dt.date(2030, 9, 25)      # a Wednesday at the autumn equilux (12 h of daylight); the profiles' date
UTC_OFFSET = -4                  # US Eastern daylight time
LAT, LON = 42.375, -71.11        # Cambridge
MIN_EL = 3.0                     # degrees: lower sun counts as no direct sun (time not daylit)
STEP = 5                         # m between sample points along a segment
MINUTES = (8, 23, 38, 53)        # sample times inside each hour (middle of each quarter hour)
FT = 0.3048
CROWN_BASE = 1 / 3               # crown starts at this share of the tree's height
CANOPY_TRANSMITTANCE = 0.25      # share of direct sun through leaf-on crowns (10-30% in the literature)
SIMPLIFY = 0.3                   # m, tolerance for simplifying footprints and crowns
CANOPY_ZIP = RAW / "tree_canopy_2024__ENVIRONMENTAL_TreeCanopy2024.shp.zip"

PLACES = [
    ("Kendall Square", -71.0865, 42.3628, 400),
    ("Central Square", -71.1035, 42.3655, 350),
    ("Harvard Square", -71.1190, 42.3735, 300),
    ("North Point / Cambridge Crossing", -71.0760, 42.3720, 300),
    ("Mid-Cambridge (residential)", -71.1080, 42.3730, 400),
    ("Avon Hill / Brattle St (residential)", -71.1255, 42.3800, 450),
    ("East Cambridge (residential)", -71.0835, 42.3705, 350),
    ("Cambridge Common", -71.1215, 42.3765, 200),
    ("Fresh Pond", -71.1480, 42.3850, 600),
    ("Danehy Park", -71.1340, 42.3885, 250),
    ("Magazine Beach", -71.1160, 42.3555, 250),
]
EXAMPLES = [
    ("Main St", "Main St in Kendall Sq", (-71.0865, 42.3628, 400)),
    ("Massachusetts Ave", "Mass Ave in Central Sq", (-71.1035, 42.3655, 350)),
    ("Massachusetts Ave", "Mass Ave in Harvard Sq", (-71.1190, 42.3735, 300)),
    ("Broadway", "Broadway in Kendall", (-71.0865, 42.3628, 450)),
    ("Brattle St", "Brattle St", None),
    ("Memorial Dr", "Memorial Dr", None),
    ("Linnaean St", "Linnaean St", None),
]


def proj(geom):
    return shapely.transform(geom, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def pm(lon, lat):
    return Point(*to_m(lon, lat))


def sun_position(when_utc: dt.datetime, lat=LAT, lon=LON):
    """Solar elevation and azimuth (degrees, azimuth clockwise from true north). NOAA formulas,
    no refraction."""
    jd = when_utc.timestamp() / 86400 + 2440587.5
    t = (jd - 2451545) / 36525
    l0 = (280.46646 + t * (36000.76983 + 0.0003032 * t)) % 360
    m = 357.52911 + t * (35999.05029 - 0.0001537 * t)
    e = 0.016708634 - t * (0.000042037 + 0.0000001267 * t)
    mr = math.radians(m)
    c = (math.sin(mr) * (1.914602 - t * (0.004817 + 0.000014 * t)) + math.sin(2 * mr) * (0.019993 - 0.000101 * t)
         + math.sin(3 * mr) * 0.000289)
    om = 125.04 - 1934.136 * t
    lam = l0 + c - 0.00569 - 0.00478 * math.sin(math.radians(om))
    eps0 = 23 + (26 + (21.448 - t * (46.815 + t * (0.00059 - t * 0.001813))) / 60) / 60
    eps = math.radians(eps0 + 0.00256 * math.cos(math.radians(om)))
    decl = math.asin(math.sin(eps) * math.sin(math.radians(lam)))
    y = math.tan(eps / 2) ** 2
    l0r = math.radians(l0)
    eot = 4 * math.degrees(y * math.sin(2 * l0r) - 2 * e * math.sin(mr) + 4 * e * y * math.sin(mr) * math.cos(2 * l0r)
                           - 0.5 * y * y * math.sin(4 * l0r) - 1.25 * e * e * math.sin(2 * mr))   # minutes
    minutes = when_utc.hour * 60 + when_utc.minute + when_utc.second / 60
    tst = (minutes + eot + 4 * lon) % 1440
    ha = math.radians(tst / 4 - 180)
    phi = math.radians(lat)
    cz = math.sin(phi) * math.sin(decl) + math.cos(phi) * math.cos(decl) * math.cos(ha)
    zen = math.acos(max(-1, min(1, cz)))
    el = 90 - math.degrees(zen)
    az = math.degrees(math.atan2(math.sin(ha), math.cos(ha) * math.sin(phi) - math.tan(decl) * math.cos(phi))) + 180
    return el, az % 360, eot


def sun_events():
    """Sunrise, solar noon, sunset (local time) by scanning the day minute by minute (el = -0.833)."""
    out, prev, best = {}, None, (-99, None)
    for k in range(0, 24 * 60):
        lt = dt.datetime.combine(DATE, dt.time()) + dt.timedelta(minutes=k)
        el = sun_position((lt - dt.timedelta(hours=UTC_OFFSET)).replace(tzinfo=dt.timezone.utc))[0]
        if prev is not None and prev < -0.833 <= el:
            out["sunrise"] = lt
        if prev is not None and prev >= -0.833 > el:
            out["sunset"] = lt
        if el > best[0]:
            best = (el, lt)
        prev = el
    out["noon"], out["max_el"] = best[1], best[0]
    return out


def main() -> None:
    t0 = time.time()
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    lines = np.array([proj(LineString(f["geometry"]["coordinates"])) for f in segs])
    seg_len = shapely.length(lines)

    # Sample points: centres of equal pieces at most STEP long; each carries its piece's length.
    n_pts = np.maximum(1, np.ceil(seg_len / STEP).astype(int))
    seg_of = np.repeat(np.arange(len(ids)), n_pts)
    k = np.arange(len(seg_of)) - np.repeat(np.cumsum(n_pts) - n_pts, n_pts)
    pts = shapely.line_interpolate_point(lines[seg_of], (k + 0.5) / n_pts[seg_of], normalized=True)
    w = np.maximum(seg_len[seg_of] / n_pts[seg_of], 1e-6)       # zero-length pieces still get their point
    den = np.bincount(seg_of, weights=w, minlength=len(ids))
    print(f"{len(ids)} segments, {len(pts):,} sample points")

    # Grid north in EPSG:26986 vs true north (meridian convergence), to turn azimuths into grid vectors.
    a, b = to_m(LON, LAT), to_m(LON, LAT + 0.01)
    conv = math.degrees(math.atan2(b[0] - a[0], b[1] - a[1]))

    # Buildings: footprints in metres, height between roofline edge and top.
    bl = gpd.read_file(need(RAW / "buildings.geojson", "Fetch buildings."), engine="pyogrio")
    assert bl.crs.to_epsg() == 4326, bl.crs
    top, eave = bl.TOP_GL.to_numpy(float), bl.ELEV_GL.to_numpy(float)
    h_ft = np.where(np.isnan(eave), top, np.where(np.isnan(top), eave, (top + eave) / 2))
    n_missing = int(np.isnan(h_ft).sum())
    typ_med = bl.assign(h=h_ft).groupby("TYPE").h.median()
    h_ft = np.where(np.isnan(h_ft), bl.TYPE.map(typ_med).fillna(np.nanmedian(h_ft)).to_numpy(float), h_ft)
    h_ft = np.clip(h_ft, 0, None)
    bgeom = shapely.make_valid(shapely.simplify(bl.to_crs(26986).geometry.values, SIMPLIFY))
    bh = h_ft * FT
    # Edges of every footprint ring (exterior and holes): (x1, y1, x2, y2, height)
    rings, ring_b = [], []
    polys, pidx = shapely.get_parts(bgeom, return_index=True)
    keep = shapely.get_type_id(polys) == 3
    polys, pidx = polys[keep], pidx[keep]
    ext = shapely.get_exterior_ring(polys)
    rings.append(ext); ring_b.append(pidx)
    n_int = shapely.get_num_interior_rings(polys)
    for j in range(int(n_int.max()) if len(n_int) else 0):
        has = n_int > j
        rings.append(shapely.get_interior_ring(polys[has], j)); ring_b.append(pidx[has])
    rings, ring_b = np.concatenate(rings), np.concatenate(ring_b)
    rc, ri = shapely.get_coordinates(rings, return_index=True)
    same = ri[1:] == ri[:-1]
    e0, e1, eb = rc[:-1][same], rc[1:][same], ring_b[ri[:-1][same]]
    eh = bh[eb]
    print(f"{len(bl):,} buildings ({n_missing} without height, given their type's median), {len(e0):,} edges")

    # Canopy crowns, in metres, with lidar height.
    can = gpd.read_file(f"zip://{need(CANOPY_ZIP, 'Fetch tree_canopy_2024.')}", engine="pyogrio")
    assert can.crs is not None and "Massachusetts Mainland" in can.crs.name, can.crs   # EPSG:2249, US feet
    can = can.to_crs(26986)
    crowns = shapely.make_valid(shapely.simplify(can.geometry.values, SIMPLIFY))
    th = can["Height_ft"].to_numpy(float) * FT
    # Shadow outline uses each crown's convex hull (its shadow is a hull anyway).
    cc, ci = shapely.get_coordinates(shapely.simplify(shapely.convex_hull(crowns), 2 * SIMPLIFY), return_index=True)
    cc2, ci2 = np.vstack([cc, cc]), np.concatenate([ci, ci])
    order = np.argsort(ci2, kind="stable")
    cc2, ci2, top2 = cc2[order], ci2[order], np.r_[np.zeros(len(cc)), np.ones(len(cc))][order]
    print(f"{len(crowns):,} crowns ({len(cc):,} hull vertices)")

    # Static shade: points inside a footprint (under a building or walkway) or under a crown.
    in_bldg = np.zeros(len(pts), bool)
    in_bldg[np.unique(shapely.STRtree(bgeom).query(pts, predicate="intersects")[0])] = True
    under = np.zeros(len(pts), bool)
    under[np.unique(shapely.STRtree(crowns).query(pts, predicate="intersects")[0])] = True
    print(f"static: {in_bldg.mean():.1%} of points inside a footprint, {under.mean():.1%} under a crown")

    # Times.
    times = []   # (period index, local datetime, el, az)
    for pi_, p in enumerate(PERIODS):
        a_, b_ = p["hours"]
        hrs = list(range(a_, b_)) if a_ < b_ else list(range(a_, 24)) + list(range(0, b_))
        for h in hrs:
            for mnt in MINUTES:
                lt = dt.datetime.combine(DATE, dt.time(h, mnt))
                el, az, _ = sun_position((lt - dt.timedelta(hours=UTC_OFFSET)).replace(tzinfo=dt.timezone.utc))
                times.append((pi_, lt, el, az))

    sun_sum = np.zeros((len(ids), len(PERIODS)))
    n_lit = np.zeros(len(PERIODS), int)
    mid_b = np.zeros(len(ids)); mid_t = np.zeros(len(ids))
    pid_mid = [p["id"] for p in PERIODS].index("midday")
    sun_rows = []
    for pi_, lt, el, az in times:
        if el < MIN_EL:
            continue
        n_lit[pi_] += 1
        L = 1 / math.tan(math.radians(el))                       # shadow length per metre of height
        g = math.radians(az + 180 + conv)                        # shadow direction, grid azimuth
        ux, uy = math.sin(g) * L, math.cos(g) * L
        # Buildings: each edge swept along its building's shadow vector (a parallelogram).
        sx, sy = (eh * ux)[:, None], (eh * uy)[:, None]
        quad = np.stack([e0, e1, e1 + np.hstack([sx, sy]), e0 + np.hstack([sx, sy]), e0], axis=1)
        qpoly = shapely.polygons(quad)
        hb = np.zeros(len(pts), bool)
        hb[np.unique(shapely.STRtree(qpoly).query(pts, predicate="intersects")[0])] = True
        hb |= in_bldg
        # Trees: hull of the crown moved by the shadow of its base and of its top.
        hc = th[ci2] * np.where(top2 == 1, 1, CROWN_BASE)
        mp = shapely.multipoints(shapely.points(cc2 + np.column_stack([hc * ux, hc * uy])), indices=ci2)
        tsh = shapely.convex_hull(mp)
        ht = under.copy()
        rest = np.flatnonzero(~ht)
        ht[rest[np.unique(shapely.STRtree(tsh).query(pts[rest], predicate="intersects")[0])]] = True
        sunny = np.where(hb, 0.0, np.where(ht, CANOPY_TRANSMITTANCE, 1.0))
        share = np.bincount(seg_of, weights=w * sunny, minlength=len(ids)) / den
        sun_sum[:, pi_] += share
        if pi_ == pid_mid:
            mid_b += np.bincount(seg_of, weights=w * hb, minlength=len(ids)) / den
            mid_t += np.bincount(seg_of, weights=w * (ht & ~hb), minlength=len(ids)) / den
        sun_rows.append((lt, el, az, float(np.average(sunny, weights=w)), float(np.average(hb, weights=w)),
                         float(np.average(ht & ~hb, weights=w))))
        print(f"  {lt:%H:%M} el {el:5.1f} az {az:5.1f}: {sun_rows[-1][3]:.0%} of direct sun reaching segments  ({time.time() - t0:.0f} s)")

    with np.errstate(invalid="ignore", divide="ignore"):
        raw = 100 * sun_sum / n_lit                                  # NaN where the period has no daylit time
    mid_b = 100 * mid_b / max(n_lit[pid_mid], 1)
    mid_t = 100 * mid_t / max(n_lit[pid_mid], 1)

    out = {}
    for j, sid in enumerate(ids):
        r = [None if np.isnan(x) else round(float(x), 1) for x in raw[j]]
        out[sid] = {"v": [None if x is None else round(min(x / 100, 1.0), 2) for x in r], "raw": r,
                    "extra": {"bldg": int(round(mid_b[j])), "tree": int(round(mid_t[j]))}}
    write_json(OUT / "sun.json", out)

    ev = sun_events()
    lit_labels = {p["id"]: n for p, n in zip(PERIODS, n_lit)}
    register({
        "id": "sun", "label": "Sun and shade", "kind": "time_of_day", "unit": "% of direct sunlight reaching the segment",
        "high_means": "more direct sun", "file": "sun.json", "version": VERSION,
        "built": dt.date.today().isoformat(),
        "scale": f"1 = whole segment in direct sun, 0 = all in building shade; leaf-on tree shade lets {CANOPY_TRANSMITTANCE:.0%} through; clear sky on {DATE:%a %d %b %Y}; "
                 f"periods with the sun below {MIN_EL:g}° are unknown",
        "ends": ["Shaded", "Sunny"],
        "ticks": [[0, "All shade"], [0.5, "Half"], [1, "All sun"]],
        "ramp": ["#3f4f6b", "#7f8fa8", "#c4b483", "#efc21a", "#f2a900"],   # v = 0 (shade, slate) ... 1 (sun, bright yellow-orange)
        "datasets": ["buildings", "tree_canopy_2024"],
        "caveat": f"Shadows of buildings (opaque) and leaf-on trees (letting {CANOPY_TRANSMITTANCE:.0%} through) on a clear {DATE:%d %B}; neither end is better "
                  f"(morning light vs shade in heat). Buildings outside Cambridge and clouds are not included.",
    })

    # ---- report ----
    rec = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    cl_lines, cl_names = [], []
    for f in read_geojson(RAW / "street_centerlines.geojson"):
        g = shape(f["geometry"])
        for part in getattr(g, "geoms", [g]):
            cl_lines.append(proj(part)); cl_names.append(f["properties"].get("Street") or "")
    near = shapely.STRtree(cl_lines).query_nearest(rec, all_matches=False)[1]
    names = np.array([cl_names[n] for n in near])
    src = np.array([f["properties"].get("src") for f in segs])
    pidx = {p["id"]: j for j, p in enumerate(PERIODS)}
    fmt = lambda x: "–" if np.isnan(x) else f"{x:.0f}%"

    rows = []
    for j, p in enumerate(PERIODS):
        c = raw[:, j]
        if np.all(np.isnan(c)):
            rows.append([p["label"], f"{p['hours'][0]}:00–{p['hours'][1]}:00", "0", "null", "–", "–", "–"])
            continue
        rows.append([p["label"], f"{p['hours'][0]}:00–{p['hours'][1]}:00", f"{n_lit[j]} of {len(MINUTES) * len(range(*p['hours']))}",
                     f"{np.median(c):.0f}%", f"{np.percentile(c, 25):.0f}–{np.percentile(c, 75):.0f}%",
                     f"{np.mean(c < 20):.0%}", f"{np.mean(c > 80):.0%}"])
    tables = [{"title": f"Direct sun reaching segments by period (all segments, {DATE:%a %d %b %Y}, clear sky)",
               "columns": ["Period", "Hours", "Daylit sample times", "Median sun reaching", "Middle half", "Under 20%", "Over 80%"],
               "rows": rows,
               "note": f"Sample times every 15 minutes (:08, :23, :38, :53); times with the sun under {MIN_EL:g}° are left out, "
                       f"so only {ev['sunrise']:%H:%M}–{ev['sunset']:%H:%M} counts; periods with no such time are null "
                       f"({', '.join(r[0] for r in rows if r[3] == 'null')})."}]

    cols = ["early", "am", "midday", "pm", "evening"]
    rows = []
    for name, lon, lat, r in PLACES:
        sel = shapely.distance(rec, pm(lon, lat)) <= r
        if sel.any():
            rows.append([name, f"{sel.sum()}"] + [fmt(np.median(raw[sel, pidx[c]])) for c in cols]
                        + [f"{np.median(mid_b[sel]):.0f}% / {np.median(mid_t[sel]):.0f}%"])
    for s, lab in [("sidewalk_centerlines", "All city sidewalks"), ("osm_paths", "All park and river paths (OSM)")]:
        sel = src == s
        rows.append([lab, f"{sel.sum():,}"] + [fmt(np.median(raw[sel, pidx[c]])) for c in cols]
                    + [f"{np.median(mid_b[sel]):.0f}% / {np.median(mid_t[sel]):.0f}%"])
    tables.append({"title": "Places (median % of direct sun reaching the segments within the radius of a point)",
                   "columns": ["Place", "Segments", "Early", "Morning peak", "Midday", "Evening peak", "Evening",
                               "Midday shade: buildings / trees only"], "rows": rows})

    rows = []
    for st, label, where in EXAMPLES:
        sel = names == st
        if where:
            sel &= shapely.distance(rec, pm(where[0], where[1])) <= where[2]
        if sel.any():
            rows.append([label, f"{sel.sum()}"] + [fmt(np.median(raw[sel, pidx[c]])) for c in cols]
                        + [f"{np.median(mid_b[sel]):.0f}% / {np.median(mid_t[sel]):.0f}%"])
    # residential streets by orientation: local streets in Mid-Cambridge/Cambridgeport, by bearing
    bearing = np.degrees(np.arctan2(*(shapely.get_coordinates(shapely.line_interpolate_point(lines, 1, normalized=True))
                                      - shapely.get_coordinates(shapely.line_interpolate_point(lines, 0, normalized=True))).T)) % 180
    resid = np.zeros(len(ids), bool)
    for _, lon, lat, r in [p for p in PLACES if "residential" in p[0]]:
        resid |= shapely.distance(rec, pm(lon, lat)) <= r
    resid &= (src == "sidewalk_centerlines") & (seg_len >= 20)
    for lab, sel in [("Residential, running north–south (±20°)", resid & ((bearing < 20) | (bearing > 160))),
                     ("Residential, running east–west (±20°)", resid & (np.abs(bearing - 90) < 20))]:
        rows.append([lab, f"{sel.sum()}"] + [fmt(np.median(raw[sel, pidx[c]])) for c in cols]
                    + [f"{np.median(mid_b[sel]):.0f}% / {np.median(mid_t[sel]):.0f}%"])
    tables.append({"title": "Example streets (median % of direct sun reaching the segments beside each)",
                   "columns": ["Street", "Segments", "Early", "Morning peak", "Midday", "Evening peak", "Evening",
                               "Midday shade: buildings / trees only"], "rows": rows,
                   "note": "The residential rows take sidewalk segments of 20 m or more in the three residential places above, "
                           "by the compass bearing of the segment."})

    tables.append({"title": f"Sun position and shade over the day ({DATE:%d %B %Y}, Cambridge, Eastern daylight time)",
                   "columns": ["Time", "Elevation", "Azimuth", "Shadow of a 10 m building", "Sun reaching segments", "Length in building shade", "Length in tree shade only"],
                   "rows": [[f"{lt:%H:%M}", f"{el:.1f}°", f"{az:.0f}°", f"{10 / math.tan(math.radians(el)):.0f} m",
                             f"{s:.0%}", f"{b:.0%}", f"{t:.0%}"] for k, (lt, el, az, s, b, t) in enumerate(sun_rows)
                            if lt.minute == 38 or k in (0, len(sun_rows) - 1)],
                   "note": f"Sunrise {ev['sunrise']:%H:%M}, solar noon {ev['noon']:%H:%M} (sun {ev['max_el']:.1f}° up), "
                           f"sunset {ev['sunset']:%H:%M}. Shares are of the total length of all segments; one sample time per hour shown, plus the first and last with the sun up."})

    facts = {"date": f"{DATE:%A %d %B %Y}, clear sky, Eastern daylight time",
             "segments": f"{len(ids):,}", "sample points": f"{len(pts):,} (at most {STEP} m apart)",
             "buildings": f"{len(bl):,} footprints, {len(e0):,} edges; {n_missing} without a height (type median used)",
             "building height used": f"halfway between roofline edge and top; median {np.median(bh):.1f} m, max {bh.max():.0f} m",
             "canopy crowns": f"{len(crowns):,}, median height {np.median(th):.1f} m",
             "points under a crown (always tree-shaded)": f"{under.mean():.1%}",
             "points inside a footprint (always shaded)": f"{in_bldg.mean():.1%}",
             "daylit sample times": f"{int(n_lit.sum())} (sun at least {MIN_EL:g}° up), " + ", ".join(f"{k} {v}" for k, v in lit_labels.items()),
             "canopy transmittance": f"{CANOPY_TRANSMITTANCE:.0%} of direct sun through leaf-on crowns", "meridian convergence applied": f"{conv:.2f}°",
             "build time": f"{time.time() - t0:.0f} s"}
    write_json(OUT / "sun_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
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
