"""Noise score: estimated traffic + rail noise (dB, weekday) on every segment, per time period.

A simple, explainable model, not a measurement:

  * Every street is a line of sound sources. Its hourly flow = average daily traffic (ADT)
    x the share of the day's traffic in that hour; heavy vehicles count as 8 cars (+9 dB).
      - ADT: the city's traffic counts (avg_daily_traffic_historical, latest year per
        count point, 1998-2017), snapped to the nearest street and spread to the same
        street within 800 m; streets with no count get a default for their class.
      - Hourly share and heavy-vehicle share: Miovision intersection sensors, weekdays,
        last 90 days (miovision_hourly_volumes).
  * Level next to a road: 37 dB + 10 log10(vehicles/hour) at 10 m and 40 km/h
    (1,000 vehicles/hour gives 67 dB), +30 log10(speed/40). Sound falls off 3 dB per
    doubling of distance from a long road; we sum 10 m pieces of every road within 200 m.
  * Each building between a road and the sidewalk takes 10 dB off (one) or 15-20 dB (more).
  * Commuter rail (Fitchburg line, trains per hour from the MBTA GTFS feed) and the Grand
    Junction freight line are line sources too.
  * A background floor of 42 dB by day and 37 dB at night (distant traffic, buildings).

Not modelled: roads outside Cambridge (Storrow Drive, Route 16 in Somerville), construction,
aircraft, buses separately from the sensors' heavy share, weekends, reflections in street
canyons. See scores/README.md.

Output: data/out/scores/noise.json  {segment id: {"v": [6 periods, 0-1, 1 = quiet], "raw": [dB x 6]}}
Run from the repository root:  .venv/bin/python scores/build_noise.py
"""
from __future__ import annotations

import collections
import csv
import datetime as dt
import io
import math
import statistics
import zipfile

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Point, shape

from common import OUT, PERIODS, RAW, REPO, VECTOR, load_segments, need, period_hours, read_geojson, register, to_m, write_json

VERSION = "0.2"
RADIUS = 200          # m: roads further away are part of the background floor
STEP = 10             # m between point sources along a road
MIN_R = 4             # m: closest distance a source can be (sidewalk to lane)
UTC_OFFSET = -4       # Miovision time bins are UTC (traffic minimum lands at 07 UTC = 3 am EDT)
QUIET_DB, LOUD_DB = 45, 70   # score 1 at or below 45 dB, 0 at or above 70 dB
FLOOR_DAY, FLOOR_NIGHT = 42, 37
NIGHT = set(range(23, 24)) | set(range(0, 5))
HEAVY_EQ = 8          # one truck or bus = 8 cars (+9 dB)
FAST = ("Pkwy", "Hwy", "Tpk", "Memorial Dr", "Greenough Blvd", "Land Blvd")
GTFS = REPO / "data/raw/transit/MBTA_GTFS.zip"
GTFS_DAY, GTFS_WEEKDAY = "20261104", "wednesday"   # same ordinary Wednesday synth/gtfs.py uses


def proj(geom):
    return shapely.transform(geom, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def hourly_profile(heavy=("SingleUnitTruck", "ArticulatedTruck", "Bus")):
    """Share of weekday motor traffic in each local hour, and the share of `heavy` classes in it."""
    motor = {"Light", "MotorizedVehicle", "SingleUnitTruck", "ArticulatedTruck", "Bus"}
    heavy = set(heavy)
    tot, hv = np.zeros(24), np.zeros(24)
    for r in csv.DictReader(open(need(RAW / "miovision_hourly_volumes.csv", "Fetch miovision_hourly_volumes."))):
        if r["class"] not in motor:
            continue
        utc_h, dow = int(r["hour"]), int(r["dow"])         # dow 0 = Sunday
        h = (utc_h + UTC_OFFSET) % 24
        if utc_h + UTC_OFFSET < 0:
            dow = (dow - 1) % 7
        if 1 <= dow <= 5:
            tot[h] += float(r["total"])
            if r["class"] in heavy:
                hv[h] += float(r["total"])
    return tot / tot.sum(), hv / tot


def road_class(p) -> str:
    name = p.get("Street") or ""
    if any(k in name for k in FAST):
        return "parkway"
    return {1: "major", 2: "minor_arterial"}.get(p.get("MajorRoad"), "local")


SPEED = {"parkway": 55, "major": 40, "minor_arterial": 40, "local": 32}   # km/h; Cambridge limits are 25 / 20 mph
HEAVY_SCALE = {"parkway": 1.0, "major": 1.0, "minor_arterial": 0.8, "local": 0.4}


def roads():
    """Street pieces (projected) with class, speed and estimated ADT."""
    feats = read_geojson(need(RAW / "street_centerlines.geojson", "Fetch street_centerlines."))
    lines, props = [], []
    for f in feats:
        g = shape(f["geometry"])
        for part in getattr(g, "geoms", [g]):
            lines.append(proj(part))
            props.append(f["properties"])
    tree = shapely.STRtree(lines)

    counts = []   # (point, street, adt)
    years = None
    for r in csv.DictReader(open(RAW / "avg_daily_traffic_historical.csv")):
        years = years or [c for c in r if c.isdigit()]
        vals = [float(r[y]) for y in years if r[y].strip() and 50 <= float(r[y]) <= 90000]
        if not vals or not r["Latitude"]:
            continue
        pt = proj(Point(float(r["Longitude"]), float(r["Latitude"])))
        i = tree.query_nearest(pt, max_distance=30)
        if len(i):
            counts.append((pt, props[i[0]].get("Street"), vals[-1]))

    by_street = collections.defaultdict(list)
    for pt, st, adt in counts:
        by_street[st].append((pt, adt))
    cls = [road_class(p) for p in props]
    # class defaults: median of counts snapped to streets of that class
    snapped = collections.defaultdict(list)
    for pt, st, adt in counts:
        j = tree.query_nearest(pt)[0]
        snapped[cls[j]].append(adt)
    defaults = {c: statistics.median(snapped[c]) if snapped[c] else 1000 for c in SPEED}
    defaults["local"] = min(defaults["local"], 1000)   # counted local streets are the busy ones

    adt, source = [], []
    for line, p, c in zip(lines, props, cls):
        mid = line.interpolate(0.5, normalized=True)
        near = [a for pt, a in by_street.get(p.get("Street"), []) if pt.distance(mid) <= 800]
        if near:
            adt.append(statistics.median(near)); source.append("count")
        else:
            adt.append(defaults[c]); source.append("class default")
    names = [p.get("Street") or "" for p in props]
    return lines, cls, np.array(adt), source, defaults, len(counts), names


def gtfs_day():
    """The MBTA GTFS feed: (reader for one of its files, service ids running on GTFS_DAY)."""
    z = zipfile.ZipFile(need(GTFS, "Run synth/fetch.py (MBTA GTFS)."))
    rd = lambda n: pd.read_csv(io.TextIOWrapper(z.open(n), "utf-8-sig"), dtype=str)
    cal, cd = rd("calendar.txt"), rd("calendar_dates.txt")
    on = set(cal[(cal[GTFS_WEEKDAY] == "1") & (cal.start_date <= GTFS_DAY) & (cal.end_date >= GTFS_DAY)].service_id)
    cd = cd[cd.date == GTFS_DAY]
    on = (on | set(cd[cd.exception_type == "1"].service_id)) - set(cd[cd.exception_type == "2"].service_id)
    return rd, on


def trains_per_hour():
    """Fitchburg-line trains passing Porter per local hour, on an ordinary Wednesday."""
    rd, on = gtfs_day()
    trips = rd("trips.txt")
    trips = set(trips[(trips.route_id == "CR-Fitchburg") & trips.service_id.isin(on)].trip_id)
    st = rd("stop_times.txt")
    st = st[st.trip_id.isin(trips) & st.stop_id.str.contains("Porter|FR-0034", case=False, regex=True)]
    n = np.zeros(24)
    for t in st.drop_duplicates("trip_id").departure_time:
        n[int(t.split(":")[0]) % 24] += 1
    return n


def rails(n_fitchburg):
    lines, per_hour = [], []
    for f in read_geojson(need(RAW / "rail_lines.geojson", "Fetch rail_lines.")):
        if "ACTIVE" not in (f["properties"].get("TYPE") or ""):
            continue
        g = shape(f["geometry"])
        for part in getattr(g, "geoms", [g]):
            lat = part.centroid.y
            lines.append(proj(part))
            # North of ~42.38 is the Fitchburg line; the rest is the Grand Junction (a few freight
            # and equipment moves a day, assumed one per two hours, 6 am - 10 pm).
            per_hour.append(n_fitchburg if lat > 42.38 else np.array([0.5 if 6 <= h < 22 else 0 for h in range(24)]))
    return lines, per_hour


def sources(lines):
    """10 m point sources along each line: (x, y, line index, length represented)."""
    xs, ys, idx, dl = [], [], [], []
    for i, ln in enumerate(lines):
        n = max(1, round(ln.length / STEP))
        d = ln.length / n
        for k in range(n):
            p = ln.interpolate((k + 0.5) * d)
            xs.append(p.x); ys.append(p.y); idx.append(i); dl.append(d)
    return np.array(xs), np.array(ys), np.array(idx), np.array(dl)


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    rec = shapely.points([proj(LineString(f["geometry"]["coordinates"])).interpolate(0.5, normalized=True).coords[0]
                          for f in segs])
    rx, ry = shapely.get_x(rec), shapely.get_y(rec)

    share, heavy = hourly_profile()
    road_lines, cls, adt, adt_src, defaults, n_counts, names = roads()
    n_fb = trains_per_hour()
    rail_lines, rail_n = rails(n_fb)

    # Per-source hourly emission A(h): energy such that an infinite line gives the target level.
    #   road: L10 = 37 + 10log10(Qeq) + 30log10(v/40) at 10 m  ->  A = 10^(L10/10) * 10 / pi  per metre
    #   rail: L25 = 54.4 + 10log10(N) at 25 m (SEL 90 dB per pass)  ->  A = 10^(L25/10) * 25 / pi
    road_em = np.zeros((len(road_lines), 24))
    for i, c in enumerate(cls):
        q = adt[i] * share * (1 + (HEAVY_EQ - 1) * heavy * HEAVY_SCALE[c])
        road_em[i] = 10 ** ((37 + 30 * math.log10(SPEED[c] / 40)) / 10) * q * 10 / math.pi
    rail_em = np.array([10 ** (54.4 / 10) * n * 25 / math.pi for n in rail_n]) if rail_lines else np.zeros((0, 24))

    sx, sy, sidx, sdl = sources(road_lines + rail_lines)
    em = np.vstack([road_em, rail_em])[sidx] * sdl[:, None]      # (sources, 24)
    spts = shapely.points(np.column_stack([sx, sy]))
    pairs = shapely.STRtree(spts).query(rec, predicate="dwithin", distance=RADIUS)
    ri, si = pairs
    r = np.maximum(np.hypot(rx[ri] - sx[si], ry[ri] - sy[si]), MIN_R)
    print(f"{len(ids)} segments, {len(spts)} sources, {len(ri):,} pairs")

    # Buildings in the way.
    blds = [proj(shape(f["geometry"])) for f in read_geojson(need(VECTOR / "buildings_2d.geojson", "Run synth/fetch.py."))]
    blds = [b.buffer(0) if not b.is_valid else b for b in blds]
    sight = shapely.linestrings(np.stack([np.column_stack([rx[ri], ry[ri]]), np.column_stack([sx[si], sy[si]])], axis=1))
    hit = shapely.STRtree(blds).query(sight, predicate="intersects")[0]
    nb = np.bincount(hit, minlength=len(ri))
    att = np.where(nb == 0, 0, np.minimum(10 + 5 * (nb - 1), 20))
    g = 10 ** (-att / 10) / r ** 2

    energy = np.zeros((len(ids), 24))
    for h in range(24):
        energy[:, h] = np.bincount(ri, weights=g * em[si, h], minlength=len(ids))
    floor = np.array([FLOOR_NIGHT if h in NIGHT else FLOOR_DAY for h in range(24)])
    energy += 10 ** (floor / 10)

    out, per_db = {}, []
    for p in PERIODS:
        hrs = period_hours(p)
        per_db.append(10 * np.log10(energy[:, hrs].mean(axis=1)))
    per_db = np.column_stack(per_db)
    v = np.clip((LOUD_DB - per_db) / (LOUD_DB - QUIET_DB), 0, 1)
    for k, sid in enumerate(ids):
        out[sid] = {"v": [round(float(x), 2) for x in v[k]], "raw": [round(float(x), 1) for x in per_db[k]]}
    write_json(OUT / "noise.json", out)

    register({
        "id": "noise", "label": "Quietness", "kind": "time_of_day", "unit": "dB(A), weekday Leq",
        "high_means": "quieter (1 = 45 dB or less)", "file": "noise.json", "version": VERSION,
        "built": dt.date.today().isoformat(),
        "scale": f"1 = {QUIET_DB} dB or quieter, 0 = {LOUD_DB} dB or louder",
        "ends": ["Loud", "Quiet"], "ticks": [[0, f"{LOUD_DB}"], [0.5, f"{(LOUD_DB + QUIET_DB) / 2:g}"], [1, f"{QUIET_DB} dB"]],
        "ramp": ["#b42318", "#f08c3a", "#a99f8b", "#5aa6d6", "#1d4e9e"],   # v = 0 (loud) ... 1 (quiet)
        "datasets": ["street_centerlines", "avg_daily_traffic_historical", "miovision_hourly_volumes",
                     "rail_lines", "mbta_gtfs", "buildings"],
        "caveat": "Modelled from traffic counts (1998-2017) and sensor hour profiles, not measured. "
                  "Roads outside Cambridge, construction and weekends are not included.",
    })

    # The report: numbers from this build for the write-up (scores/writeup.py) and a sanity check.
    near = shapely.STRtree(road_lines).query_nearest(rec, all_matches=False)[1]     # each segment's street
    pi = {p["id"]: k for k, p in enumerate(PERIODS)}
    tables = [{
        "title": "Levels by time of day (all sidewalk segments, weekday)",
        "columns": ["Period", "Hours", "Median", "Quietest 10%", "Loudest 10%", "Under 55 dB"],
        "rows": [[p["label"], f"{p['hours'][0]}:00–{p['hours'][1]}:00", f"{np.median(c):.1f} dB",
                  f"≤ {np.percentile(c, 10):.1f} dB", f"≥ {np.percentile(c, 90):.1f} dB", f"{np.mean(c < 55):.0%}"]
                 for p, c in zip(PERIODS, per_db.T)]}]
    rows = []
    for c in SPEED:
        sel = np.array([cls[n] == c for n in near])
        counted = sum(1 for k, cc in enumerate(cls) if cc == c and adt_src[k] == "count")
        total = sum(1 for cc in cls if cc == c)
        rows.append([c.replace("_", " "), f"{SPEED[c]} km/h", f"{defaults[c]:,.0f}", f"{counted} of {total}",
                     f"{int(sel.sum()):,}", f"{np.median(per_db[sel, pi['midday']]):.1f} dB" if sel.any() else "–"])
    tables.append({"title": "By road class", "columns": ["Class", "Speed", "Default daily traffic", "Street pieces with a count",
                                                       "Segments beside it", "Median midday"], "rows": rows})
    examples = ["Memorial Dr", "Alewife Brook Pkwy", "Massachusetts Ave", "Prospect St", "Cambridge St", "Broadway",
                "Brattle St", "Magazine St", "Elm St", "Oxford St", "Hurley St", "Berkshire St", "Hubbard Park Rd"]
    rows = []
    for st in examples:
        sel = np.array([names[n] == st for n in near])
        if sel.any():
            rows.append([st, cls[near[np.argmax(sel)]].replace("_", " "), f"{int(sel.sum())}",
                         f"{np.median(per_db[sel, pi['am']]):.1f}", f"{np.median(per_db[sel, pi['midday']]):.1f}",
                         f"{np.median(per_db[sel, pi['night']]):.1f}"])
    tables.append({"title": "Example streets (median of the segments beside each, dB)",
                   "columns": ["Street", "Class", "Segments", "Morning peak", "Midday", "Night"], "rows": rows})
    tables.append({"title": "Hourly traffic used (weekday, Miovision, Eastern time)",
                   "columns": ["Hour"] + [str(h) for h in range(0, 24, 2)],
                   "rows": [["Share of daily traffic"] + [f"{share[h] + share[h + 1]:.1%}" for h in range(0, 24, 2)],
                            ["Heavy vehicles"] + [f"{(heavy[h] + heavy[h + 1]) / 2:.0%}" for h in range(0, 24, 2)],
                            ["Fitchburg trains"] + [f"{int(n_fb[h] + n_fb[h + 1])}" for h in range(0, 24, 2)]],
                   "note": "Two-hour bins: the hour shown and the next."})
    facts = {"segments": f"{len(ids):,}", "street pieces": f"{len(road_lines):,}", "count points": n_counts,
             "street pieces with a count": f"{adt_src.count('count'):,}", "road and rail point sources": f"{len(spts):,}",
             "segment-source pairs": f"{len(ri):,}", "sight lines blocked by a building": f"{np.mean(nb > 0):.0%}"}
    write_json(OUT / "noise_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                           "facts": facts, "tables": tables})
    print("; ".join(f"{k}: {v}" for k, v in facts.items()))
    for row in tables[0]["rows"]:
        print("  ", " | ".join(row))

if __name__ == "__main__":
    main()
