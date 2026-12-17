"""Air score: traffic pollution added to the air on every segment (weekday), per time period.

A simple near-road model, not a measurement. It reuses the noise score's road network, daily
traffic and hourly pattern (scores/build_noise.py) but gives them a pollution shape:

  * Sources, in "car equivalents" per hour per metre of road or track:
      - Streets: daily traffic (city counts, class defaults) x the hourly share (Miovision). Trucks
        count as 15 cars (TRUCK_EQ): diesel trucks put out far more NOx, soot and ultrafine
        particles per km than cars, a much bigger gap than for noise.
      - MBTA buses from the GTFS feed (bus trips per hour along each route shape, an ordinary
        Wednesday), 10 cars each (BUS_EQ). The sensors' own bus counts are left out so buses
        are not counted twice.
      - Diesel commuter rail from GTFS (route shapes and trains per hour: Fitchburg, and the
        Lowell, Haverhill, Newburyport and Worcester lines where they pass close to the city) and
        the Grand Junction freight track (OpenStreetMap, as assumed for noise): 600 cars per
        train pass (TRAIN_EQ).
      - Big roads just outside Cambridge (Storrow Drive, Soldiers Field Road, McGrath Highway,
        I-93, Route 2 ...) from OpenStreetMap, with a default daily traffic per road type.
      - 30% more per vehicle within 50 m of a traffic signal (queues, idling, pulling away).
  * Spread: every 10 m piece of source adds exp(-r / 100 m) / (r + 10 m) at distance r, summed
    over pieces within 300 m. Along a long road this falls to about half by 50 m, a fifth by
    100 m and almost nothing by 300 m, the near-road gradients in Karner et al. (2010).
  * Buildings: a building on the line between a source less than 100 m away and the sidewalk
    takes 30% off (pollution goes round and over buildings; noise loses 10-20 dB). In a street
    canyon (buildings on both sides, height / width ratio H/W) the street's own traffic, within
    40 m, counts 1 + 0.5 x H/W times (at most 2x): the canyon traps it.
  * Weather: the same traffic gives higher concentrations when the air is still and the mixed
    layer is shallow, at night and early morning. A fixed hourly multiplier: 1.0 at midday,
    1.6 at night (MIXING).
  * Units: the sum is scaled to micrograms of NO2 per cubic metre added by nearby traffic, with a
    textbook line-source estimate (car NOx 0.15 g/km, wind 2 m/s, downwind half the time, 30% of
    NOx as NO2). It's a rough, relative scale that stands in for NO2, soot and ultrafine particles
    together; the city-wide background (about 25-30 ug/m3 of NO2) is the same everywhere and
    not included.

Checked against the CACES block-group decomposition of NO2 and PM2.5 (Wang et al. 2020),
data/raw/caces/: the "near-source" component per block group vs this model's block-group mean.

Output: data/out/scores/air.json  {segment id: {"v": [6 periods, 0-1, 1 = cleaner],
        "raw": [ug/m3 x 6], "extra": {"canyon": H/W, "main": biggest source at midday}}}
Run from the repository root:  .venv/bin/python scores/build_air.py
"""
from __future__ import annotations

import collections
import datetime as dt
import math

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely
from shapely.geometry import LineString, shape

from build_noise import HEAVY_SCALE, gtfs_day, hourly_profile, proj, roads, sources
from common import OUT, PERIODS, RAW, REPO, load_segments, need, period_hours, read_geojson, register, to_m, write_json

VERSION = "0.1"
RADIUS = 300          # m: beyond this a road is part of the city-wide background
STEP = 10             # m between point sources (sources() in build_noise)
MIN_R = 4             # m: closest a source can be (sidewalk to the nearest lane)
DECAY_L, DECAY_R0 = 100.0, 10.0      # kernel exp(-r/L) / (r + R0)
TRUCK_EQ, BUS_EQ, TRAIN_EQ = 15, 10, 600
GJ_PER_HOUR = 0.5    # Grand Junction moves an hour, 6 am - 10 pm (as for noise)
SIGNAL_R, SIGNAL_EF = 50, 1.3
SHIELD_R, SHIELD = 100, 0.7
CANYON_R, CANYON_PER_HW, CANYON_MAX, CANYON_RAY = 40, 0.5, 2.0, 40
# Hourly mixing multiplier (still, shallow night air vs a well-mixed afternoon), hours 0-23.
MIXING = np.array([1.6, 1.6, 1.6, 1.6, 1.6, 1.6, 1.5, 1.35, 1.2, 1.1, 1.0, 1.0,
                   1.0, 1.0, 1.0, 1.0, 1.05, 1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.6])
# Calibration: Gaussian line source next to a long road, per car per hour.
EF_CAR = 0.15         # g NOx per km per car (urban fleet, 2010s-2020s)
WIND, SIGMA_Z10, DOWNWIND, NO2_SHARE = 2.0, 3.0, 0.5, 0.3
CLEAN, DIRTY = 0.2, 5.0   # ug/m3: v = 1 at or below CLEAN, 0 at or above DIRTY, log scale between
# Roads outside the city from OpenStreetMap: default daily traffic (both directions) and heavy scale.
OSM_ADT = {"motorway": 150000, "trunk": 50000, "primary": 20000, "secondary": 10000,
           "motorway_link": 10000, "trunk_link": 8000}
OSM_HEAVY = {"motorway": 1.5}
OSM_PBF = REPO / "data/raw/osm/cambridge.osm.pbf"
CACES = REPO / "data/raw/caces"
SOURCE_KINDS = ["street", "outside road", "bus", "rail"]


def kernel(r):
    r = np.maximum(r, MIN_R)
    return np.exp(-r / DECAY_L) / (r + DECAY_R0)


def calibration() -> float:
    """ug/m3 of NO2 per (car per hour) x kernel sum, from a line source 10 m away."""
    q = EF_CAR / 1000 / 3600                     # g per metre per second, for 1 car per hour
    c10 = 2 * q / (math.sqrt(2 * math.pi) * SIGMA_Z10 * WIND) * DOWNWIND * NO2_SHARE * 1e6
    y = np.arange(-3000, 3000, 1.0) + 0.5
    return c10 / kernel(np.hypot(10, y)).sum()


def transit_lines(area, route_type):
    """MBTA route shapes of one GTFS route_type (3 bus, 2 commuter rail) clipped to the area, with
    trips per local hour on each. A trip's hour is when it is at its stop closest to Cambridge."""
    rd, on = gtfs_day()
    routes = rd("routes.txt")
    trips = rd("trips.txt")
    trips = trips[trips.route_id.isin(set(routes[routes.route_type == route_type].route_id)) & trips.service_id.isin(on)]
    stops = rd("stops.txt")
    sx, sy = to_m(stops.stop_lon.astype(float).to_numpy(), stops.stop_lat.astype(float).to_numpy())
    c = area.centroid
    dist = pd.Series(np.hypot(sx - c.x, sy - c.y), index=stops.stop_id)
    st = rd("stop_times.txt")[["trip_id", "stop_id", "departure_time"]]
    st = st[st.trip_id.isin(set(trips.trip_id))]
    st = st.assign(d=st.stop_id.map(dist).to_numpy())
    st = st.loc[st.groupby("trip_id").d.idxmin()]
    hour = st.set_index("trip_id").departure_time.str.split(":").str[0].astype(int) % 24
    trips = trips.assign(h=trips.trip_id.map(hour)).dropna(subset=["h"])
    per_shape = trips.groupby(["shape_id", "h"]).size().unstack(fill_value=0)
    sh = rd("shapes.txt")
    sh = sh[sh.shape_id.isin(set(per_shape.index))]
    sh = sh.assign(seq=sh.shape_pt_sequence.astype(int)).sort_values(["shape_id", "seq"])
    route_of = trips.drop_duplicates("shape_id").set_index("shape_id").route_id
    lines, per_hour, rts, used = [], [], set(), set()
    for sid, g in sh.groupby("shape_id"):
        ln = proj(LineString(np.column_stack([g.shape_pt_lon.astype(float), g.shape_pt_lat.astype(float)])))
        part = ln.intersection(area)
        if part.is_empty:
            continue
        n = np.zeros(24)
        for h, k in per_shape.loc[sid].items():
            n[int(h)] += k
        for q in getattr(part, "geoms", [part]):
            if q.geom_type == "LineString" and q.length > 1:
                lines.append(q); per_hour.append(n); rts.add(route_of[sid]); used.add(sid)
    n_trips = int(trips.shape_id.isin(used).sum())
    return lines, per_hour, n_trips, sorted(rts)


def grand_junction(area):
    """The Grand Junction freight track (OSM), with GJ_PER_HOUR moves an hour from 6 am to 10 pm."""
    df = pyogrio.read_dataframe(OSM_PBF, layer="lines", columns=["name", "railway"])
    df = df[(df.railway == "rail") & df.name.fillna("").str.startswith("Grand Junction")]
    lines = [q for g in df.geometry for q in getattr(proj(g).intersection(area), "geoms", [proj(g).intersection(area)])
             if q.geom_type == "LineString" and q.length > 1]
    n = np.array([GJ_PER_HOUR if 6 <= h < 22 else 0 for h in range(24)])
    return lines, [n] * len(lines)


def outside_roads(area, city):
    """Big OSM roads within the area but outside Cambridge (the city layer stops at the line)."""
    df = pyogrio.read_dataframe(OSM_PBF, layer="lines", columns=["highway", "name", "other_tags"])
    df = df[df.highway.isin(OSM_ADT)]
    inside = city.buffer(20)
    lines, adt, heavy, names = [], [], [], []
    for g, hw, nm, tags in zip(df.geometry, df.highway, df.name, df.other_tags):
        ln = proj(g)
        if not ln.intersects(area):
            continue
        part = ln.intersection(area).difference(inside)
        oneway = tags is not None and '"oneway"=>"yes"' in tags
        for p in getattr(part, "geoms", [part]):
            if p.geom_type == "LineString" and p.length > 1:
                lines.append(p)
                adt.append(OSM_ADT[hw] / (2 if oneway and not hw.endswith("_link") else 1))
                heavy.append(OSM_HEAVY.get(hw, 1.0))
                names.append(nm if isinstance(nm, str) else hw)
    return lines, np.array(adt), np.array(heavy), names


def canyons(segs_m, blds, bh):
    """Street-canyon height/width ratio at each segment's middle (0 if open on a side)."""
    mid = shapely.line_interpolate_point(segs_m, 0.5, normalized=True)
    a = shapely.line_interpolate_point(segs_m, 0.45, normalized=True)
    b = shapely.line_interpolate_point(segs_m, 0.55, normalized=True)
    dx, dy = shapely.get_x(b) - shapely.get_x(a), shapely.get_y(b) - shapely.get_y(a)
    n = np.hypot(dx, dy); n[n == 0] = 1
    nx, ny = -dy / n, dx / n
    mx, my = shapely.get_x(mid), shapely.get_y(mid)
    tree = shapely.STRtree(blds)
    side = []
    for s in (1, -1):
        ray = shapely.linestrings(np.stack([np.column_stack([mx, my]),
                                            np.column_stack([mx + s * nx * CANYON_RAY, my + s * ny * CANYON_RAY])], axis=1))
        ri, bi = tree.query(ray, predicate="intersects")
        d = shapely.distance(mid[ri], blds[bi])
        dist, hgt = np.full(len(mx), np.inf), np.zeros(len(mx))
        order = np.lexsort((d, ri))                       # nearest building first, per ray
        first = np.unique(ri[order], return_index=True)[1]
        k = order[first]
        dist[ri[k]] = d[k]; hgt[ri[k]] = bh[bi[k]]
        side.append((dist, hgt))
    (d1, h1), (d2, h2) = side
    both = np.isfinite(d1) & np.isfinite(d2)
    w = np.where(both, d1 + d2, np.inf)
    return np.where(both, (h1 + h2) / 2 / np.maximum(w, 8), 0.0)


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    segs_m = np.array([proj(LineString(f["geometry"]["coordinates"])) for f in segs])
    rec = shapely.line_interpolate_point(segs_m, 0.5, normalized=True)
    rx, ry = shapely.get_x(rec), shapely.get_y(rec)

    city = shapely.union_all([proj(shape(f["geometry"])) for f in read_geojson(need(RAW / "city_boundary.geojson",
                                                                                    "Fetch city_boundary."))])
    area = shapely.convex_hull(shapely.multipoints(np.column_stack([rx, ry]))).buffer(RADIUS)

    share, truck = hourly_profile(heavy=("SingleUnitTruck", "ArticulatedTruck"))
    road_lines, cls, adt, adt_src, defaults, n_counts, names = roads()
    o_lines, o_adt, o_heavy, o_names = outside_roads(area, city)
    b_lines, b_n, n_bus_trips, bus_routes = transit_lines(area, "3")
    cr_lines, cr_n, n_cr_trips, cr_routes = transit_lines(area, "2")
    gj_lines, gj_n = grand_junction(area)
    rail_lines, rail_n = cr_lines + gj_lines, cr_n + gj_n
    print(f"{len(road_lines)} street pieces, {len(o_lines)} outside-road pieces, {len(b_lines)} bus-route pieces "
          f"({n_bus_trips} bus trips), {len(cr_lines)} commuter-rail pieces ({n_cr_trips} trains: {', '.join(cr_routes)}), "
          f"{len(gj_lines)} Grand Junction pieces")

    # Emission per line per hour, in car equivalents per hour.
    road_em = np.array([adt[i] * share * (1 + (TRUCK_EQ - 1) * truck * HEAVY_SCALE[c]) for i, c in enumerate(cls)])
    o_em = np.array([a * share * (1 + (TRUCK_EQ - 1) * truck * hv) for a, hv in zip(o_adt, o_heavy)]).reshape(-1, 24)
    b_em = np.array(b_n).reshape(-1, 24) * BUS_EQ
    r_em = np.array(rail_n).reshape(-1, 24) * TRAIN_EQ
    all_lines = road_lines + o_lines + b_lines + rail_lines
    kind = np.repeat(np.arange(4), [len(road_lines), len(o_lines), len(b_lines), len(rail_lines)])
    line_em = np.vstack([road_em, o_em, b_em, r_em])

    sx, sy, sidx, sdl = sources(all_lines)
    spts = shapely.points(np.column_stack([sx, sy]))
    # Queuing at signals: road and bus sources within SIGNAL_R of a signal.
    sig = [proj(shape(f["geometry"])) for f in read_geojson(need(RAW / "traffic_signals.geojson", "Fetch traffic_signals."))]
    near_sig = np.zeros(len(spts), bool)
    near_sig[np.unique(shapely.STRtree(sig).query(spts, predicate="dwithin", distance=SIGNAL_R)[0])] = True
    near_sig &= kind[sidx] != 3
    em = line_em[sidx] * (sdl * np.where(near_sig, SIGNAL_EF, 1.0))[:, None]     # (sources, 24)

    ri, si = shapely.STRtree(spts).query(rec, predicate="dwithin", distance=RADIUS)
    r = np.hypot(rx[ri] - sx[si], ry[ri] - sy[si])
    print(f"{len(ids)} segments, {len(spts):,} sources ({near_sig.mean():.0%} near a signal), {len(ri):,} pairs")

    # Buildings: shielding of near sources, and street canyons.
    bl = gpd.read_file(need(RAW / "buildings.geojson", "Fetch buildings."), engine="pyogrio")
    top, eave = bl.TOP_GL.to_numpy(float), bl.ELEV_GL.to_numpy(float)
    h_ft = np.where(np.isnan(eave), top, np.where(np.isnan(top), eave, (top + eave) / 2))
    bh = np.nan_to_num(h_ft, nan=np.nanmedian(h_ft)).clip(0) * 0.3048
    blds = shapely.make_valid(bl.to_crs(26986).geometry.values)
    near = np.flatnonzero(r <= SHIELD_R)
    sight = shapely.linestrings(np.stack([np.column_stack([rx[ri[near]], ry[ri[near]]]),
                                          np.column_stack([sx[si[near]], sy[si[near]]])], axis=1))
    blocked = np.zeros(len(ri), bool)
    blocked[near[np.unique(shapely.STRtree(blds).query(sight, predicate="intersects")[0])]] = True
    hw = canyons(segs_m, blds, bh)
    canyon = 1 + np.minimum(CANYON_PER_HW * hw, CANYON_MAX - 1)
    g = kernel(r) * np.where(blocked, SHIELD, 1.0) * np.where(r <= CANYON_R, canyon[ri], 1.0)
    print(f"near sight lines blocked: {blocked[near].mean():.0%}; segments in a canyon: {np.mean(hw > 0):.0%}")

    cal = calibration()
    conc = np.zeros((len(ids), 24))
    for h in range(24):
        conc[:, h] = np.bincount(ri, weights=g * em[si, h], minlength=len(ids))
    conc *= cal * MIXING
    md = period_hours(PERIODS[2])
    by_kind = np.column_stack([np.bincount(ri, weights=g * em[si][:, md].mean(1) * (kind[sidx[si]] == k), minlength=len(ids))
                               for k in range(4)]) * cal

    per = np.column_stack([conc[:, period_hours(p)].mean(axis=1) for p in PERIODS])
    v = np.clip(np.log(DIRTY / np.maximum(per, 1e-6)) / math.log(DIRTY / CLEAN), 0, 1)
    out = {}
    for k, sid in enumerate(ids):
        e = {"main": SOURCE_KINDS[int(np.argmax(by_kind[k]))] if by_kind[k].sum() > 0.05 else "none nearby"}
        if hw[k] > 0:
            e["canyon"] = round(float(hw[k]), 2)
        out[sid] = {"v": [round(float(x), 2) for x in v[k]], "raw": [round(float(x), 2) for x in per[k]], "extra": e}
    write_json(OUT / "air.json", out)

    register({
        "id": "air", "label": "Air quality", "kind": "time_of_day",
        "unit": "µg/m³ NO2 added by nearby traffic (rough), weekday",
        "high_means": "less traffic NO2", "file": "air.json", "version": VERSION,
        "built": dt.date.today().isoformat(),
        "scale": f"1 = {CLEAN} µg/m³ or less added by traffic within {RADIUS} m, 0 = {DIRTY} µg/m³ or more; "
                 "log scale between (each step of 0.25 is about 2.2x)",
        "ends": ["More traffic NO2", "Less traffic NO2"],
        "ticks": [[0, f"{DIRTY:g}"], [0.5, f"{math.sqrt(CLEAN * DIRTY):g}"], [1, f"{CLEAN:g} µg/m³"]],
        "ramp": ["#2f2f35", "#6f6a66", "#b3a993", "#7cc7b2", "#13977c"],   # v = 0 (soot grey) ... 1 (fresh mint)
        "datasets": ["street_centerlines", "avg_daily_traffic_historical", "miovision_hourly_volumes",
                     "traffic_signals", "mbta_gtfs", "openstreetmap", "buildings", "caces_air_pollution"],
        "caveat": "Modelled from traffic counts (1998-2017), bus and train timetables and a simple near-road "
                  "spread; a relative guide to traffic fumes, not a measurement. No wind direction, weekends "
                  "or construction; city-wide background not included.",
    })

    # ---- Report ----
    pi = {p["id"]: k for k, p in enumerate(PERIODS)}
    near_line = shapely.STRtree(road_lines).query_nearest(rec, all_matches=False)[1]
    tables = [{
        "title": "Traffic NO2 by time of day (all segments, weekday, µg/m³ added by traffic)",
        "columns": ["Period", "Hours", "Median", "Cleanest 10%", "Worst 10%", "Score median", "Score ≥ 0.75"],
        "rows": [[p["label"], f"{p['hours'][0]}:00–{p['hours'][1]}:00", f"{np.median(c):.2f}",
                  f"≤ {np.percentile(c, 10):.2f}", f"≥ {np.percentile(c, 90):.2f}", f"{np.median(vv):.2f}",
                  f"{np.mean(vv >= 0.75):.0%}"]
                 for p, c, vv in zip(PERIODS, per.T, v.T)]}]
    rows = []
    for c in ["parkway", "major", "minor_arterial", "local"]:
        sel = np.array([cls[n] == c for n in near_line])
        rows.append([c.replace("_", " "), f"{defaults[c]:,.0f}", f"{int(sel.sum()):,}",
                     f"{np.median(per[sel, pi['am']]):.2f}", f"{np.median(per[sel, pi['midday']]):.2f}",
                     f"{np.median(per[sel, pi['night']]):.2f}", f"{np.median(v[sel, pi['midday']]):.2f}"])
    green = __import__("json").loads((OUT / "green.json").read_text()) if (OUT / "green.json").exists() else {}
    in_park = np.array([bool(green.get(s, {}).get("extra", {}).get("in_park")) for s in ids])
    if in_park.any():
        rows.append(["inside a large park (green score)", "–", f"{int(in_park.sum()):,}",
                     f"{np.median(per[in_park, pi['am']]):.2f}", f"{np.median(per[in_park, pi['midday']]):.2f}",
                     f"{np.median(per[in_park, pi['night']]):.2f}", f"{np.median(v[in_park, pi['midday']]):.2f}"])
    tables.append({"title": "By the nearest street's class (µg/m³)", "columns": ["Class", "Default daily traffic",
                   "Segments", "Morning peak", "Midday", "Night", "Midday score"], "rows": rows})

    examples = ["Alewife Brook Pkwy", "Fresh Pond Pkwy", "Memorial Dr", "Massachusetts Ave", "Cambridge St",
                "Prospect St", "Broadway", "Hampshire St", "Main St", "Brattle St", "Magazine St", "Elm St",
                "Hurley St", "Berkshire St", "Hubbard Park Rd"]
    rows = []
    for st in examples:
        sel = np.array([names[n] == st for n in near_line]) & ~in_park
        if sel.any():
            rows.append([st, cls[near_line[np.argmax(sel)]].replace("_", " "), f"{int(sel.sum())}",
                         f"{np.median(per[sel, pi['am']]):.2f}", f"{np.median(per[sel, pi['midday']]):.2f}",
                         f"{np.median(per[sel, pi['night']]):.2f}", f"{np.median(v[sel, pi['am']]):.2f}"])
    parks = collections.defaultdict(list)
    for k, s in enumerate(ids):
        nm = green.get(s, {}).get("extra", {}).get("park")
        if in_park[k] and nm:
            parks[nm].append(k)
    for nm, ks in sorted(parks.items(), key=lambda kv: -len(kv[1]))[:5]:
        ks = np.array(ks)
        rows.append([f"{nm} (paths inside)", "park", f"{len(ks)}", f"{np.median(per[ks, pi['am']]):.2f}",
                     f"{np.median(per[ks, pi['midday']]):.2f}", f"{np.median(per[ks, pi['night']]):.2f}",
                     f"{np.median(v[ks, pi['am']]):.2f}"])
    tables.append({"title": "Example streets and parks (median of the segments beside each, µg/m³)",
                   "columns": ["Street", "Class", "Segments", "Morning peak", "Midday", "Night", "Morning score"],
                   "rows": rows})

    tot = by_kind.sum(0)
    tables.append({"title": "Where the midday traffic NO2 comes from (all segments together)",
                   "columns": ["Source", "Share", "Segments where it is the biggest"],
                   "rows": [[SOURCE_KINDS[k], f"{tot[k] / tot.sum():.0%}",
                             f"{sum(1 for d in out.values() if d['extra']['main'] == SOURCE_KINDS[k]):,}"] for k in range(4)]})

    def trips_h(lines, n):   # trips an hour summed over distinct shapes (each shape once)
        seen, tot = set(), np.zeros(24)
        for ln, x in zip(lines, n):
            if id(x) not in seen:
                seen.add(id(x)); tot += x
        return tot
    bus_h, cr_h = trips_h(b_lines, b_n), trips_h(cr_lines, cr_n)
    tables.append({"title": "Hourly inputs (weekday, Eastern time)",
                   "columns": ["Hour"] + [str(h) for h in range(0, 24, 2)],
                   "rows": [["Share of daily traffic"] + [f"{share[h] + share[h + 1]:.1%}" for h in range(0, 24, 2)],
                            ["Trucks (sensor share)"] + [f"{(truck[h] + truck[h + 1]) / 2:.1%}" for h in range(0, 24, 2)],
                            ["Bus trips (route pieces in the area)"] + [f"{int(bus_h[h] + bus_h[h + 1])}" for h in range(0, 24, 2)],
                            ["Commuter-rail trains"] + [f"{int(cr_h[h] + cr_h[h + 1])}" for h in range(0, 24, 2)],
                            ["Mixing multiplier"] + [f"{(MIXING[h] + MIXING[h + 1]) / 2:.2f}" for h in range(0, 24, 2)]],
                   "note": "Two-hour bins: the hour shown and the next. Bus and train trips whose route passes within "
                           f"{RADIUS} m of a segment, by the hour they are nearest Cambridge."})

    caces = caces_check(rec, per.mean(axis=1), city)
    if caces:
        tables.append(caces)

    o_by = collections.Counter()
    for nm, ln in zip(o_names, o_lines):
        o_by[nm] += ln.length
    facts = {"segments": f"{len(ids):,}", "street pieces": f"{len(road_lines):,}",
             "outside roads (OSM)": ", ".join(n for n, _ in o_by.most_common(8)),
             "bus routes in the area": f"{len(bus_routes)} ({n_bus_trips:,} trips on Wed 4 Nov 2026)",
             "commuter rail in the area": f"{', '.join(r.replace('CR-', '') for r in cr_routes)} ({n_cr_trips} trains)",
             "point sources": f"{len(spts):,}", "segment-source pairs": f"{len(ri):,}",
             "sources within 50 m of a signal": f"{near_sig.mean():.0%}",
             "near sight lines blocked by a building": f"{blocked[near].mean():.0%}",
             "segments in a street canyon": f"{np.mean(hw > 0):.0%} (median H/W {np.median(hw[hw > 0]):.2f})",
             "calibration": f"{cal * 1000:.3f} µg/m³ per 1,000 cars an hour per unit kernel sum; a long road "
                            f"with 1,000 cars an hour gives {cal * kernel(np.hypot(10, np.arange(-3000, 3000) + 0.5)).sum() * 1000:.2f} µg/m³ at 10 m (midday)"}
    write_json(OUT / "air_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                         "facts": facts, "tables": tables})
    for k, val in facts.items():
        print(f"{k}: {val}")
    for t in tables:
        print("\n" + t["title"])
        for row in t["rows"]:
            print("  ", " | ".join(str(x) for x in row))


def caces_check(rec, daily, city):
    """Block-group comparison with the CACES spatial decomposition (2015), if downloaded."""
    rows = []
    for pol in ("NO2", "PM2.5"):
        f = CACES / f"{pol}_cambridge_area.csv"
        if not f.exists():
            full = CACES / f"{pol}_blockgroup_decomposition_allyear.csv"
            if not full.exists():
                return None
            d = pd.read_csv(full, dtype={"blockgroup_id": str})
            d = d[d.latitude.between(42.35, 42.405) & d.longitude.between(-71.165, -71.06)]
            d.to_csv(f, index=False)
        d = pd.read_csv(f, dtype={"blockgroup_id": str})
        pts = shapely.points(np.column_stack(to_m(d.longitude.to_numpy(float), d.latitude.to_numpy(float))))
        keep = shapely.contains(city, pts)
        d, pts = d[keep].reset_index(drop=True), pts[keep]
        bg = shapely.STRtree(pts).query_nearest(rec, all_matches=False)[1]      # segment -> nearest BG centroid
        model = pd.Series(daily).groupby(bg).mean()
        n_seg = pd.Series(bg).value_counts()
        ok = model.index[n_seg.reindex(model.index).to_numpy() >= 10]
        m = model.loc[ok].to_numpy()
        for comp in ("near-source_15", "neighborhood_15"):
            c = d.loc[ok, comp].to_numpy()
            rho = pd.Series(m).rank().corr(pd.Series(c).rank())
            r = np.corrcoef(m, c)[0, 1]
            unit = "ppb" if pol == "NO2" else "µg/m³"
            hi, lo = m >= np.percentile(m, 75), m <= np.percentile(m, 25)
            rows.append([pol, comp.replace("_15", "").replace("-", " "), f"{len(ok)}", f"{rho:.2f}", f"{r:.2f}",
                         f"{c[hi].mean():.2f} vs {c[lo].mean():.2f} {unit}"])
    return {"title": "Check against CACES block-group pollution, 2015 (Wang et al. 2020 decomposition)",
            "columns": ["Pollutant", "CACES component", "Block groups", "Rank correlation", "Correlation",
                        "CACES: top vs bottom quarter of this model"],
            "rows": rows,
            "note": "Each segment goes to the nearest block-group centroid; the model's value is the mean of the "
                    "daily average over that block group's segments (block groups with 10 or more segments)."}


if __name__ == "__main__":
    main()
