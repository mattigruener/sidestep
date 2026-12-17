"""MBTA GTFS helpers: one ordinary weekday's service, stop frequencies, and
each route-direction's representative stop sequence and shape (for routing).

    python3 synth/gtfs.py   -> data/out/synth/gtfs_stops.csv, gtfs_patterns.json
"""
import io
import json
import zipfile

import numpy as np
import pandas as pd

from common import OUT, RAW

FEED = RAW / "transit/MBTA_GTFS.zip"
DAY = "20261104"  # a Wednesday inside the feed (20 Oct - 12 Dec 2026), not a holiday
WEEKDAY = "wednesday"


def read(z, name, **kw):
    return pd.read_csv(io.TextIOWrapper(z.open(name), "utf-8-sig"), **kw)


def active_trips(z):
    cal = read(z, "calendar.txt", dtype=str)
    on = set(cal[(cal[WEEKDAY] == "1") & (cal.start_date <= DAY) & (cal.end_date >= DAY)].service_id)
    cd = read(z, "calendar_dates.txt", dtype=str)
    cd = cd[cd.date == DAY]
    on |= set(cd[cd.exception_type == "1"].service_id)
    on -= set(cd[cd.exception_type == "2"].service_id)
    trips = read(z, "trips.txt", dtype=str)
    return trips[trips.service_id.isin(on)]


def main():
    z = zipfile.ZipFile(FEED)
    trips = active_trips(z)
    routes = read(z, "routes.txt", dtype=str).set_index("route_id")
    trips = trips[~trips.route_id.str.startswith("Shuttle")]
    trips["rtype"] = trips.route_id.map(routes.route_type).astype(int)
    st = read(z, "stop_times.txt", usecols=["trip_id", "stop_id", "stop_sequence", "departure_time"], dtype={"stop_id": str, "trip_id": str})
    st = st[st.trip_id.isin(set(trips.trip_id))]
    stops = read(z, "stops.txt", dtype={"stop_id": str, "parent_station": str})
    deps = st.groupby("stop_id").size()
    s = stops[stops.stop_id.isin(deps.index)][["stop_id", "stop_name", "stop_lat", "stop_lon", "parent_station"]].copy()
    s["deps"] = s.stop_id.map(deps)
    rt = st.merge(trips[["trip_id", "rtype"]], on="trip_id").groupby("stop_id").rtype.min()
    s["rtype"] = s.stop_id.map(rt)
    s.to_csv(OUT / "gtfs_stops.csv", index=False)
    print(f"weekday {DAY}: {len(trips)} trips, {len(s)} stops served; "
          f"{(s.deps >= 60).sum()} with 60+ departures")

    # representative pattern per route and direction: the most common stop sequence
    shapes = read(z, "shapes.txt", dtype={"shape_id": str})
    shp = {k: g.sort_values("shape_pt_sequence")[["shape_pt_lat", "shape_pt_lon"]].to_numpy().round(6).tolist()
           for k, g in shapes.groupby("shape_id")}
    st = st.sort_values(["trip_id", "stop_sequence"])
    seqs = st.groupby("trip_id").stop_id.agg(tuple)
    tr = trips.set_index("trip_id")
    tr["seq"] = seqs
    tr = tr[tr.seq.notna()]
    first_dep = st.groupby("trip_id").departure_time.first()
    pats = []
    for (rid, d), g in tr.groupby(["route_id", "direction_id"]):
        seq = g.seq.value_counts().index[0]
        sid = g[g.seq == seq].shape_id.value_counts().index[0]
        n = len(g)
        r = routes.loc[rid]
        pats.append({"route": rid, "dir": d, "name": (str(r.route_short_name) if pd.notna(r.route_short_name) and r.route_short_name else str(r.route_long_name)),
                     "type": int(r.route_type), "color": "#" + str(r.route_color), "trips": n,
                     "headway_min": round(15 * 60 / max(1, (first_dep[g.index].between("06:00:00", "21:00:00")).sum()), 1),
                     "stops": list(seq), "shape": shp.get(sid, [])})
    json.dump(pats, open(OUT / "gtfs_patterns.json", "w"))
    print(f"{len(pats)} route-direction patterns -> {OUT / 'gtfs_patterns.json'}")


if __name__ == "__main__":
    main()
