"""Optional step 6b: route the sample with R5 (r5py) instead of route.py.

    JAVA_HOME=... .venv/bin/python synth/route_r5.py
      -> data/out/synth/sample_routes_r5.geojson, sample_journeys_r5.csv

Needs Java 21 (JAVA_HOME) and r5py in a Python 3.10+ environment, plus an
OpenStreetMap extract around Cambridge in data/raw/osm/cambridge.osm.pbf:

    curl -L -o data/raw/osm/massachusetts-latest.osm.pbf \
        https://download.geofabrik.de/north-america/us/massachusetts-latest.osm.pbf
    osmium extract -b -71.185,42.335,-71.045,42.420 \
        -o data/raw/osm/cambridge.osm.pbf data/raw/osm/massachusetts-latest.osm.pbf

What changes against route.py:
- streets come from OpenStreetMap, so footpaths, campus paths, cycle
  tracks and turn restrictions are used; walking and cycling avoid
  motorways, and cycling stays on streets of low to moderate traffic stress
  (R5's level 3)
- transit uses the MBTA timetable at the journey's departure time on
  Wednesday 4 Nov 2026: real waits, real ride times, at most 2 rides (one transfer, as in route.py)
- car speeds come from OSM speed limits (no traffic)

Kept from route.py: the mode of every journey (decided in days.py), the
walking speed (4.8 km/h), the cycling speed of days.py (14 km/h), and the
rule that a transit ride may not leave Cambridge (30 m tolerance). Of R5's
transit options (leaving within 10 min of the planned time) the fastest that
keeps to the rule is taken; with none,
the journey is walked, as before.
"""
import csv
import datetime as dt
import io
import json
import sys
import warnings
import zipfile

import numpy as np
import pandas as pd

from common import OUT, RAW
from route import inside_city

warnings.filterwarnings("ignore")

DAY = dt.datetime(2026, 11, 4)          # the Wednesday gtfs.py uses
OSM = RAW / "osm/cambridge.osm.pbf"
GTFS = RAW / "transit/MBTA_GTFS.zip"
WALK_KMH, BIKE_KMH = 4.8, 14.0
KIND = {"WALK": "walk", "BICYCLE": "bike", "CAR": "car", "BUS": "bus", "SUBWAY": "subway",
        "TRAM": "light rail", "RAIL": "commuter rail", "FERRY": "ferry"}


BBOX = (42.335, -71.185, 42.420, -71.045)   # the OSM clip: Cambridge plus ~2 km


def day_feed():
    """The MBTA feed cut to one weekday (DAY) and to routes stopping inside BBOX.

    R5 runs out of memory (19 GB) on a single detailed transit query with the
    whole season's feed, so it gets only the service this study uses."""
    out = OUT / f"gtfs_{DAY:%Y%m%d}_cambridge.zip"
    if out.exists():
        return out
    z = zipfile.ZipFile(GTFS)
    read = lambda n: pd.read_csv(z.open(n), dtype=str, keep_default_na=False)
    day, wd = f"{DAY:%Y%m%d}", DAY.strftime("%A").lower()
    cal = read("calendar.txt")
    on = set(cal[(cal[wd] == "1") & (cal.start_date <= day) & (cal.end_date >= day)].service_id)
    cd = read("calendar_dates.txt")
    cd = cd[cd.date == day]
    on |= set(cd[cd.exception_type == "1"].service_id)
    on -= set(cd[cd.exception_type == "2"].service_id)
    stops = read("stops.txt")
    lat, lon = pd.to_numeric(stops.stop_lat, errors="coerce"), pd.to_numeric(stops.stop_lon, errors="coerce")
    near = set(stops.stop_id[(lat > BBOX[0]) & (lat < BBOX[2]) & (lon > BBOX[1]) & (lon < BBOX[3])])
    trips = read("trips.txt")
    trips = trips[trips.service_id.isin(on)]
    st = read("stop_times.txt")
    st = st[st.trip_id.isin(set(trips.trip_id))]
    keep_routes = set(trips.route_id[trips.trip_id.isin(set(st.trip_id[st.stop_id.isin(near)]))])
    trips = trips[trips.route_id.isin(keep_routes)]
    st = st[st.trip_id.isin(set(trips.trip_id))]
    used = set(st.stop_id)
    stops = stops[stops.stop_id.isin(used) | stops.stop_id.isin(set(stops.parent_station[stops.stop_id.isin(used)]))]
    tables = {
        "agency.txt": read("agency.txt"), "routes.txt": read("routes.txt").query("route_id in @keep_routes"),
        "trips.txt": trips, "stop_times.txt": st, "stops.txt": stops,
        "calendar.txt": cal[cal.service_id.isin(set(trips.service_id))],
        "calendar_dates.txt": cd[cd.service_id.isin(set(trips.service_id))],
        "shapes.txt": read("shapes.txt").pipe(lambda s: s[s.shape_id.isin(set(trips.shape_id))]),
        "feed_info.txt": read("feed_info.txt"),
    }
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for name, df in tables.items():
            if len(df):  # R5 rejects empty tables
                zo.writestr(name, df.to_csv(index=False))
    print(f"  day feed: {len(keep_routes)} routes, {len(trips)} trips, {len(stops)} stops -> {out.name}")
    return out


def gtfs_routes():
    z = zipfile.ZipFile(GTFS)
    rows = csv.DictReader(io.TextIOWrapper(z.open("routes.txt"), "utf-8-sig"))
    return {r["route_id"]: (r["route_short_name"] or r["route_long_name"], "#" + (r["route_color"] or "888888"))
            for r in rows}


def points(df, end):
    import geopandas as gpd
    ids = df.key.to_numpy() if end == "from" else (df.key + "_to").to_numpy()  # distinct ids, or R5 may route to itself
    return gpd.GeoDataFrame({"id": ids},
                            geometry=gpd.points_from_xy(df[f"{end}_lon"], df[f"{end}_lat"]), crs="EPSG:4326")


def route_batch(net, df, modes, departure):
    import r5py
    return r5py.DetailedItineraries(
        net, points(df, "from"), points(df, "to"), departure=departure,
        transport_modes=modes,  # default 10-min departure window: R5 runs out of memory with a 1-min one
        max_time=dt.timedelta(minutes=90), max_public_transport_rides=2,
        speed_walking=WALK_KMH, speed_cycling=BIKE_KMH, snap_to_network=True)


def coords_of(geom):
    """(lon, lat) array of a LineString or MultiLineString (parts joined)."""
    if geom is None or geom.is_empty:
        return np.empty((0, 2))
    parts = getattr(geom, "geoms", [geom])
    return np.concatenate([np.asarray(g.coords)[:, :2] for g in parts])


def lines_of(geom, start_lonlat, end_lonlat=None):
    """Coordinate arrays to draw for one leg. R5 returns some legs as several
    unordered parts: merge what connects, then order and orient the rest so
    the gaps from the leg's start, between parts and (if known) to its end
    are smallest."""
    import itertools
    from shapely.ops import linemerge
    if geom is None or geom.is_empty:
        return []
    if hasattr(geom, "geoms"):
        geom = linemerge(geom)
    parts = [np.asarray(g.coords)[:, :2] for g in getattr(geom, "geoms", [geom])]
    parts = [c for c in parts if len(c) >= 2]
    if not parts:
        return []
    gap = lambda p, q: np.hypot(*(np.asarray(p) - np.asarray(q))) if p is not None and q is not None else 0.0

    def cost(seq):
        here, c = start_lonlat, 0.0
        for part in seq:
            c += gap(here, part[0])
            here = part[-1]
        return c + gap(here, end_lonlat)
    if len(parts) <= 4:
        options = (list(o) for perm in itertools.permutations(parts)
                   for flips in itertools.product((False, True), repeat=len(perm))
                   for o in [[q[::-1] if f else q for q, f in zip(perm, flips)]])
        return min(options, key=cost)
    out, here, left = [], start_lonlat, list(parts)   # many parts: greedy
    while left:
        k = min(range(len(left)), key=lambda i: min(gap(here, left[i][0]), gap(here, left[i][-1])))
        c = left.pop(k)
        c = c if gap(here, c[0]) <= gap(here, c[-1]) else c[::-1]
        out.append(c)
        here = c[-1]
    return out


def total_late(legs, dep):
    start = pd.Timestamp(legs.sort_values("segment").departure_time.iloc[0])
    return max(0.0, (start - dep).total_seconds() / 60) if pd.notna(start) else 0.0


def option_ok(legs):
    """Every transit leg of this option stays inside Cambridge."""
    for r in legs.itertuples():
        if r.transport_mode.name in ("WALK", "BICYCLE", "CAR") or r.geometry is None:
            continue
        c = coords_of(r.geometry)
        if len(c) and not inside_city(c[:, 1], c[:, 0]).all():
            return False
    return True


def main():
    import r5py
    from r5py import TransportMode as TM
    j = pd.read_csv(OUT / "sample_journeys.csv")
    j["key"] = j.pid.astype(str) + "_" + j.seq.astype(str)
    feed = day_feed()
    print(f"building the R5 network from {OSM.name} and {feed.name} ...", flush=True)
    net = r5py.TransportNetwork(str(OSM), [str(feed)])
    names = gtfs_routes()

    chosen = {}       # key -> legs (DataFrame rows of one option)
    notes = {}
    start_late = {}   # transit: minutes between the planned departure and the itinerary's start
    street = {"walk": [TM.WALK], "bike": [TM.BICYCLE], "car": [TM.CAR]}
    for mode, modes in street.items():
        sub = j[j["mode"] == mode]
        if len(sub):
            it = route_batch(net, sub, modes, DAY.replace(hour=8))
            for key, g in it.groupby("from_id"):
                chosen[key] = g[g.option == g.option.min()]
            print(f"  {mode}: {len(sub)} journeys, {sub.key.isin(chosen).sum()} routed", flush=True)
    tr = j[j["mode"] == "transit"]
    for minute, sub in tr.groupby("depart_min"):
        it = route_batch(net, sub, [TM.TRANSIT, TM.WALK], DAY + dt.timedelta(minutes=float(minute)))
        dep = pd.Timestamp(DAY + dt.timedelta(minutes=float(minute)))
        for key, g in it.groupby("from_id"):
            best, best_min = None, np.inf
            for _, legs in g.groupby("option"):
                if not option_ok(legs):
                    continue
                # options leave at different times within the 10-min window; the diary's
                # departure times are synthetic, so a transit rider is taken to leave home
                # in time for the ride (the shift is kept in start_shift_min) and options
                # are compared on trip time from leaving home
                total = (legs.travel_time.dt.total_seconds().sum() + legs.wait_time.dt.total_seconds().sum()) / 60
                if total < best_min:
                    best, best_min = legs, total
            if best is not None:
                start_late[key] = total_late(best, dep)
            if best is None or set(m.name for m in best.transport_mode) <= {"WALK"}:
                notes[key] = "no transit option"
            if best is not None:
                chosen[key] = best
    missing = tr.key[~tr.key.isin(chosen)]
    if len(missing):  # no itinerary at all: walk it
        it = route_batch(net, tr[tr.key.isin(missing)], [TM.WALK], DAY.replace(hour=8))
        for key, g in it.groupby("from_id"):
            chosen[key] = g[g.option == g.option.min()]
            notes[key] = "no transit option"
    print(f"  transit: {len(tr)} journeys; walked for lack of a transit option inside Cambridge: {len(notes)}", flush=True)

    feats, segs_txt, minutes, metres = [], {}, {}, {}
    for r in j.itertuples(index=False):
        legs = chosen.get(r.key)
        if legs is None:
            segs_txt[r.key], minutes[r.key], metres[r.key] = "unrouted", np.nan, np.nan
            continue
        txt, tot_min, tot_m = [], 0.0, 0.0
        here = np.array([r.from_lon, r.from_lat])
        legs_sorted = legs.sort_values("segment")
        for n_leg, leg in enumerate(legs_sorted.itertuples()):
            m = KIND.get(leg.transport_mode.name, leg.transport_mode.name.lower())
            name, color = names.get(leg.route_id, ("", "")) if m not in ("walk", "bike", "car") else ("", "")
            if m == "walk" and notes.get(r.key):
                name = notes[r.key]
            last = n_leg == len(legs_sorted) - 1
            lines = lines_of(leg.geometry, here, np.array([r.to_lon, r.to_lat]) if last else None)
            if not lines:
                continue
            here = lines[-1][-1]
            leg_min = leg.travel_time.total_seconds() / 60 + leg.wait_time.total_seconds() / 60
            tot_min += leg_min
            tot_m += float(leg.distance or 0)
            for c in lines:
                feats.append({"type": "Feature", "geometry": {"type": "LineString",
                                                              "coordinates": [[round(x, 6), round(y, 6)] for x, y in c]},
                          "properties": {"pid": int(r.pid), "seq": int(r.seq), "purpose_from": r.purpose_from,
                                         "purpose_to": r.purpose_to, "journey_mode": r.mode, "segment_mode": m,
                                         "route": name, "color": color, "metres": round(float(leg.distance or 0)),
                                         "minutes": round(leg_min, 1), "wait_min": round(leg.wait_time.total_seconds() / 60, 1),
                                         "depart_min": r.depart_min, "arrive_min": r.arrive_min}})
            txt.append(f"{m}{' ' + name if name else ''}")
        segs_txt[r.key], minutes[r.key], metres[r.key] = " > ".join(txt), round(tot_min, 1), round(tot_m)
    j["segments"] = j.key.map(segs_txt)
    j["r5_minutes"] = j.key.map(minutes)
    j["r5_metres"] = j.key.map(metres)
    j["start_shift_min"] = j.key.map(start_late).round(1)
    j.drop(columns="key").to_csv(OUT / "sample_journeys_r5.csv", index=False)
    json.dump({"type": "FeatureCollection", "features": feats}, open(OUT / "sample_routes_r5.geojson", "w"))
    print(f"routed {j.r5_minutes.notna().sum()} of {len(j)} journeys ({len(feats)} segments)")
    print("wrote", OUT / "sample_routes_r5.geojson", OUT / "sample_journeys_r5.csv")


if __name__ == "__main__":
    sys.exit(main())
