"""People on the street: expected pedestrians per hour on every segment, weekday, per period.

Neither end is better: a busy street suits one walker (company, eyes on the street, buzz), an empty
one another (space, calm, no crowds); the agent picks the direction per person. v = 1 is crowded
(Central Square at midday), v = 0 empty.

A trip-generation model, calibrated on counts:

  * Generators, each a point with walking trip ends per weekday (arrivals + departures on foot):
      - homes: land_use residential units x 2.0 people, dorms and group quarters from floor area
        (35 m2 a bed); 1.5 trip ends per resident
      - jobs: LEHD LODES 2024 workplace jobs per census block, 1.5 per job (Harvard's and MIT's
        education jobs are filed under one block each, so those are dropped and the campuses
        stand in for them)
      - campuses and schools: floor area of college and school buildings (land_use + buildings),
        0.05 trip ends per m2
      - food places (permits since 2025) 300 a day each; other shops (business directory, retail
        parcels) 100
      - transit stops: weekday departures from the MBTA GTFS feed x people on and off per departure
        (subway 50, Green Line 25, commuter rail 30, bus 3)
      - parks: open space, 40 per hectare (cemeteries 10)
  * Each type has an hourly profile: NHTS 2022 weekday trip ends by activity (home, work, school,
    meals, shopping), each stop's own GTFS departures blended with NHTS transit trips, and the Fresh
    Pond Reservation people counters for parks.
  * Flow on a segment = sum over generators within 3 x 300 m of trip ends x exp(-d / 300 m) x 20 / (2 pi d):
    walkers fan out in all directions and fewer keep going the further it is. Arterial sidewalks x 1.5,
    local x 0.8 (a prior: all the sensors are on arterials, so the counts can't set it).
  * Calibration: Miovision daily pedestrian crossings at 19 intersections (weekdays since Jan 2024),
    half the crossings taken as the flow on an adjacent sidewalk; log(count) = a + b log(model) by
    least squares (2 numbers). Leave-one-out error and sensitivity tables in the report.
  * Park paths: walkers and runners going round (not to somewhere) are added on path segments in or
    beside a park: the Fresh Pond perimeter-road counters' level and hours, scaled by the square root
    of residents + jobs within 1 km relative to Fresh Pond.
  * v = log10(people per hour / 1) / log10(500), clipped: 1 person an hour or fewer = 0, ~22 = 0.5,
    500 or more = 1.

Not modelled: people from Somerville and Boston beyond the city line (except transit stops), events,
weekends, weather and season, students outside term, tourists.

Output: data/out/scores/people.json  {segment id: {"v": [6 periods, 0-1, 1 = crowded],
        "raw": [pedestrians per hour x 6], "extra": {"day": people per weekday, "top": generator type that adds most}}}
Run from the repository root:  .venv/bin/python scores/build_people.py
"""
from __future__ import annotations

import datetime as dt
import io
import re
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from scipy.sparse import coo_matrix
from scipy.spatial import cKDTree
from shapely.geometry import LineString, shape

from build_frontage import ACTIVE_CODES, directory_places, food_places
from common import (OUT, PERIODS, RAW, REPO, VECTOR, load_segments, need, period_hours, read_geojson, register,
                    to_m, write_json)

VERSION = "0.1"
LAMBDA = 300           # m: share of walkers still going at distance d = exp(-d / LAMBDA)
REACH = 900            # m: transit stops this far outside the segments' box are kept
WIDTH = 20             # m of "catchment" per sidewalk: 1 / sidewalk length per m2 in a city grid
D0 = 15                # m: closest distance (generator to the sidewalk's middle)
CLASS_W = {"arterial": 1.5, "local": 0.8, "path": 1.0}
PPH = 2.0              # people per housing unit (Cambridge 2020: 118k people, 54k households)
M2_PER_BED = 35        # m2 of floor per resident in dorms and group quarters
RATE = {"home": 1.5, "job": 1.5, "campus": 0.05, "food": 300, "shop": 100, "park": 40, "cemetery": 10}
RIDERS = {0: 25, 1: 50, 2: 30, 3: 3}   # on + off per departure, by GTFS route_type: light rail, subway, commuter rail, bus
TYPES = ["home", "job", "campus", "food", "shop", "transit", "park"]
CROSS_TO_SIDEWALK = 0.5   # an adjacent sidewalk carries about half the intersection's daily crossings
P0, P1 = 1, 500        # v = 0 at 1 person an hour or fewer, 1 at 500 or more (log scale)
GTFS = REPO / "data/raw/transit/MBTA_GTFS.zip"
GTFS_DAY, GTFS_WEEKDAY = "20261104", "wednesday"
NHTS = REPO / "data/raw/nhts/csv/tripv2pub.csv"
LODES_WAC = REPO / "data/raw/lodes/ma_wac_S000_JT00_2024.csv.gz"
BLOCKS = REPO / "data/raw/vector_extra/DEMOGRAPHICS_Blocks2020.geojson"
CALIB_WINDOWS = {"since Jan 2024": pd.Timestamp("2024-01-01"), "last 12 months": pd.Timestamp("2025-12-01")}
CALIB_USE = "since Jan 2024"
SENSOR_R = 40          # m: segments whose middle is this close to an intersection stand for its count
FRESH_POND = (-71.1460, 42.3870)
PARK_EDGE = 15         # m: path segments this close to a park get its loop walkers
PARK_CATCH = 1000      # m: residents and jobs this close set a park path's level relative to Fresh Pond
PARK_REL = (0.25, 3.0) # limits on that relative level
FT = 0.3048


def proj(geom):
    return shapely.transform(geom, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def xy(lon, lat):
    x, y = to_m(np.asarray(lon, float), np.asarray(lat, float))
    return np.column_stack([x, y])


# ---------------------------------------------------------------- hourly profiles
def smooth(h):
    """Normalise to shares and take the edge off single-hour noise (1/4, 1/2, 1/4 over neighbouring hours)."""
    h = 0.25 * np.roll(h, 1) + 0.5 * h + 0.25 * np.roll(h, -1)
    return h / h.sum()


def nhts_profiles():
    """Share of weekday trip ends in each hour, by activity at the end (all modes, weighted)."""
    t = pd.read_csv(need(NHTS, "NHTS 2022 trip file (data/raw/nhts/csv)."), dtype=str,
                    usecols=["TDWKND", "WHYTO", "WHYFROM", "STRTTIME", "ENDTIME", "TRPTRANS", "WTTRDFIN"])
    t = t[t.TDWKND == "02"]
    w = t.WTTRDFIN.astype(float).to_numpy()
    arr = pd.to_numeric(t.ENDTIME, errors="coerce").to_numpy() // 100
    dep = pd.to_numeric(t.STRTTIME, errors="coerce").to_numpy() // 100
    codes = {"home": {"01", "02"}, "job": {"03", "04", "05"}, "school": {"06"}, "food": {"12"},
             "shop": {"11", "13", "14"}}
    prof = {}
    for k, c in codes.items():
        a = t.WHYTO.isin(c).to_numpy() & (arr >= 0)
        d = t.WHYFROM.isin(c).to_numpy() & (dep >= 0)
        h = np.bincount(arr[a].astype(int) % 24, weights=w[a], minlength=24) + \
            np.bincount(dep[d].astype(int) % 24, weights=w[d], minlength=24)
        prof[k] = smooth(h)
    tr = t.TRPTRANS.isin(["08", "10", "11", "12"]).to_numpy()
    h = np.bincount(dep[tr & (dep >= 0)].astype(int) % 24, weights=w[tr & (dep >= 0)], minlength=24) + \
        np.bincount(arr[tr & (arr >= 0)].astype(int) % 24, weights=w[tr & (arr >= 0)], minlength=24)
    prof["transit"] = smooth(h)
    prof["campus"] = 0.5 * prof["school"] + 0.5 * prof["job"]      # students + staff
    walk = t.TRPTRANS.to_numpy() == "20"
    prof["_walk_trips"] = int(walk.sum())
    prof["_trips"] = len(t)
    return prof


def fresh_pond():
    """Weekday hourly mean of the Fresh Pond perimeter-road counters (people per hour, both ways)."""
    f = pd.read_csv(need(RAW / "fresh_pond_usership.csv", "Fetch fresh_pond_usership."),
                    usecols=["weekdayType", "hour", "Perimeter Road Average Hourly Counts", "Year"])
    f.columns = ["year", "wd", "hour", "n"]
    f = f[(f.wd == "Weekday") & f.n.notna()]
    by_h = f.groupby("hour").n.mean().reindex(range(24)).fillna(0).to_numpy()
    return by_h, int(f.year.min()), int(f.year.max()), len(f)


# ---------------------------------------------------------------- generators
def homes(lu, bfloor):
    """Residents at each residential parcel: units x PPH, dorms and group quarters from floor area."""
    units = lu.residential_units.fillna(0).to_numpy(float)
    gq = ((lu.group_quarters == "1") | (lu.grad_student_housing == "1")).to_numpy()
    people = units * PPH
    people = np.where(gq, np.maximum(people, bfloor / M2_PER_BED), people)
    keep = people > 0
    pts = shapely.point_on_surface(lu.geometry.values[keep])
    return np.column_stack([shapely.get_x(pts), shapely.get_y(pts)]), people[keep], int(gq.sum())


def jobs():
    blocks = gpd.read_file(need(BLOCKS, "Census 2020 blocks (data/raw/vector_extra).")).to_crs(26986)
    blocks["GEOID20"] = blocks.GEOID20.astype(str)
    w = pd.read_csv(need(LODES_WAC, "LODES WAC (data/raw/lodes)."), dtype={"w_geocode": str},
                    usecols=["w_geocode", "C000", "CNS15"])
    w = w[w.w_geocode.isin(set(blocks.GEOID20))].set_index("w_geocode")
    big_edu = w.CNS15 > 1000                      # Harvard and MIT file every employee under one block
    dropped = int(w.CNS15[big_edu].sum())
    n = (w.C000 - np.where(big_edu, w.CNS15, 0)).reindex(blocks.GEOID20).fillna(0).to_numpy(float)
    pts = shapely.point_on_surface(blocks.geometry.values)
    keep = n > 0
    return np.column_stack([shapely.get_x(pts), shapely.get_y(pts)])[keep], n[keep], int(w.C000.sum()), dropped


def transit(bounds):
    """Each stop: (x, y), route_type, weekday departures per local hour."""
    z = zipfile.ZipFile(need(GTFS, "Run synth/fetch.py (MBTA GTFS)."))
    rd = lambda n, **k: pd.read_csv(io.TextIOWrapper(z.open(n), "utf-8-sig"), dtype=str, **k)
    cal, cd = rd("calendar.txt"), rd("calendar_dates.txt")
    on = set(cal[(cal[GTFS_WEEKDAY] == "1") & (cal.start_date <= GTFS_DAY) & (cal.end_date >= GTFS_DAY)].service_id)
    cd = cd[cd.date == GTFS_DAY]
    on = (on | set(cd[cd.exception_type == "1"].service_id)) - set(cd[cd.exception_type == "2"].service_id)
    routes = rd("routes.txt").set_index("route_id").route_type.astype(int)
    trips = rd("trips.txt", usecols=["trip_id", "route_id", "service_id"])
    trips = trips[trips.service_id.isin(on)]
    trip_type = trips.set_index("trip_id").route_id.map(routes)
    stops = rd("stops.txt", usecols=["stop_id", "stop_name", "stop_lat", "stop_lon", "parent_station"])
    sxy = xy(stops.stop_lon.astype(float), stops.stop_lat.astype(float))
    x0, y0, x1, y1 = bounds
    near = (sxy[:, 0] > x0 - REACH) & (sxy[:, 0] < x1 + REACH) & (sxy[:, 1] > y0 - REACH) & (sxy[:, 1] < y1 + REACH)
    stops = stops[near].copy()
    stops["x"], stops["y"] = sxy[near, 0], sxy[near, 1]
    st = rd("stop_times.txt", usecols=["trip_id", "stop_id", "departure_time"])
    st = st[st.stop_id.isin(set(stops.stop_id)) & st.trip_id.isin(set(trips.trip_id))]
    st["h"] = st.departure_time.str.split(":").str[0].astype(int) % 24
    st["rt"] = st.trip_id.map(trip_type)
    # Group platforms of one station at the station.
    stops["key"] = stops.parent_station.fillna(stops.stop_id)
    st["key"] = st.stop_id.map(stops.set_index("stop_id").key)
    g = st.groupby(["key", "rt", "h"]).size().unstack("h", fill_value=0).reindex(columns=range(24), fill_value=0)
    loc = stops.groupby("key")[["x", "y"]].mean()
    name = stops.groupby("key").stop_name.first()
    keys = [k for k, _ in g.index]
    return (loc.loc[keys].to_numpy(), np.array([rt for _, rt in g.index]), g.to_numpy(float),
            name.loc[keys].tolist())


def campuses(lu, bl_parcel, bl_floor):
    edu = lu.use_description.isin(["Private College", "Private College, University", "Other Educ & Research Org",
                                   "Public Schools", "Private Pre & Elem School", "Private Secondary School",
                                   "Private Secondary Education", "Private Elementary Education"]).to_numpy()
    m = (bl_parcel >= 0) & edu[np.maximum(bl_parcel, 0)]
    return m, float(bl_floor[m].sum())


def parks():
    os_ = gpd.read_file(need(RAW / "open_space.geojson", "Fetch open_space.")).to_crs(26986)
    os_ = os_[os_.OSCODE != 99]                          # surface water
    pts, mass, name = [], [], []
    for r in os_.itertuples():
        g = shapely.make_valid(r.geometry)
        x0, y0, x1, y1 = g.bounds
        gx, gy = np.meshgrid(np.arange(x0 + 20, x1, 40), np.arange(y0 + 20, y1, 40))
        p = shapely.points(gx.ravel(), gy.ravel())
        p = p[shapely.contains(g, p)] if len(p) else p
        if len(p) == 0:
            p = np.array([shapely.point_on_surface(g)])
        rate = RATE["cemetery"] if r.OSCODE == 5 else RATE["park"]
        m = rate * g.area / 1e4
        pts.append(np.column_stack([shapely.get_x(p), shapely.get_y(p)]))
        mass.append(np.full(len(p), m / len(p)))
        name += [r.NAME] * len(p)
    return np.vstack(pts), np.concatenate(mass), len(os_)


# ---------------------------------------------------------------- sensors
def norm_street(s: str) -> str:
    s = s.strip()
    for a, b in [("Street", "St"), ("Avenue", "Ave"), ("Parkway", "Pkwy"), ("Road", "Rd"), ("Mount ", "Mt "), ("Galileo Galilei", "Galilei")]:
        s = re.sub(rf"\b{a}\b", b, s)
    return s


def sensors(st_feats, since):
    """Weekday median of daily crossings per intersection since `since` (days under a quarter of the
    median dropped as outages; at least 60 days needed), and where the intersection is."""
    d = pd.read_csv(need(RAW / "miovision_daily_pedestrians.csv", "Fetch miovision_daily_pedestrians."))
    d["d"] = pd.to_datetime(d.date, format="mixed")
    d = d[d.d.dt.day_of_week < 5]
    master = pd.read_csv(need(RAW / "intersections_master.csv", "Fetch intersections_master."))
    parts = master.Intersection.str.split(" & ")
    rows = []
    for name, g in d.groupby("intersection"):
        a, b = [norm_street(s) for s in name.split(" and ")]
        hit = master[[a in p and b in p for p in parts]]
        if len(hit):
            lon, lat = hit.Longitude.iloc[0], hit.Latitude.iloc[0]
        else:   # not in the master list: where the two centerlines meet
            la = shapely.union_all([shape(f["geometry"]) for f in st_feats if f["properties"].get("Street") == a])
            lb = shapely.union_all([shape(f["geometry"]) for f in st_feats if f["properties"].get("Street") == b])
            x = shapely.intersection(la, lb)
            lon, lat = (x.centroid.x, x.centroid.y) if not x.is_empty else (np.nan, np.nan)
        recent = g[g.d >= since]
        use = recent[recent["count"] >= 0.25 * recent["count"].median()] if len(recent) else recent
        rows.append({"name": name, "lon": lon, "lat": lat, "days": len(use),
                     "count": float(use["count"].median()) if len(use) >= 60 else np.nan,
                     "first": g.d.min().date().isoformat(), "last": g.d.max().date().isoformat(),
                     "all_years_median": float(g["count"].median())})
    return pd.DataFrame(rows)


def loglog_fit(model, target):
    """log(target) = a + b log(model): coefficients, R2, rmse and leave-one-out rmse (natural log)."""
    lx, ly = np.log(model), np.log(target)
    A = np.column_stack([np.ones_like(lx), lx])
    coef = np.linalg.lstsq(A, ly, rcond=None)[0]
    res = ly - A @ coef
    loo = np.array([ly[i] - A[i] @ np.linalg.lstsq(np.delete(A, i, 0), np.delete(ly, i), rcond=None)[0]
                    for i in range(len(lx))])
    return {"a": coef[0], "b": coef[1], "r2": 1 - (res ** 2).sum() / ((ly - ly.mean()) ** 2).sum(),
            "rmse": float(np.sqrt(np.mean(res ** 2))), "loo": float(np.sqrt(np.mean(loo ** 2))),
            "rho": float(pd.Series(lx).corr(pd.Series(ly), method="spearman"))}


def spread(mxy, G_xy, M, lam, seg_w):
    """Flow on each segment: sum of generator columns x exp(-d / lam) x WIDTH / (2 pi d), d >= D0."""
    gtree = cKDTree(G_xy)
    flow = np.zeros((len(mxy), M.shape[1]))
    reach = 3 * lam
    for a in range(0, len(mxy), 2000):
        n = min(2000, len(mxy) - a)
        D = cKDTree(mxy[a:a + n]).sparse_distance_matrix(gtree, reach, output_type="coo_matrix")
        d = np.maximum(D.data, D0)
        W = coo_matrix((np.exp(-d / lam) * WIDTH / (2 * np.pi * d), (D.row, D.col)), shape=(n, len(G_xy))).tocsr()
        flow[a:a + n] = W @ M
    return flow * seg_w[:, None]


# ---------------------------------------------------------------- main
def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    src = np.array([f["properties"]["src"] for f in segs])
    lines = [proj(LineString(f["geometry"]["coordinates"])) for f in segs]
    mids = shapely.points([ln.interpolate(0.5, normalized=True).coords[0] for ln in lines])
    mxy = np.column_stack([shapely.get_x(mids), shapely.get_y(mids)])
    bounds = (mxy[:, 0].min(), mxy[:, 1].min(), mxy[:, 0].max(), mxy[:, 1].max())

    # Street class beside each segment (city centerlines), paths from OSM.
    st_feats = read_geojson(need(RAW / "street_centerlines.geojson", "Fetch street_centerlines."))
    st_lines = [proj(shape(f["geometry"])) for f in st_feats]
    near = shapely.STRtree(st_lines).query_nearest(mids, all_matches=False)[1]
    st_name = np.array([st_feats[n]["properties"].get("Street") or "" for n in near])
    st_major = np.array([st_feats[n]["properties"].get("MajorRoad") in (1, 2) for n in near])
    cls = np.where(src == "osm_paths", "path", np.where(st_major, "arterial", "local"))
    seg_w = np.array([CLASS_W[c] for c in cls])

    # Hour profiles.
    prof = nhts_profiles()
    fp_h, fp_y0, fp_y1, fp_n = fresh_pond()
    prof["park"] = fp_h / fp_h.sum()

    # Land use and building floor area per parcel.
    lu = gpd.read_file(need(RAW / "land_use.geojson", "Fetch land_use.")).to_crs(26986)
    lu = lu[lu.geometry.notna()].reset_index(drop=True)
    lu_geom = shapely.make_valid(lu.geometry.values)
    bl = gpd.read_file(need(RAW / "buildings.geojson", "Fetch buildings.")).to_crs(26986)
    bl = bl[bl.TYPE == "BLDG"].reset_index(drop=True)
    top, eave = bl.TOP_GL.to_numpy(float), bl.ELEV_GL.to_numpy(float)
    h_m = np.nan_to_num(np.where(np.isnan(eave), top, (top + eave) / 2), nan=30) * FT
    floors = np.clip(np.round(h_m / 3.5), 1, 40)
    bgeom = shapely.make_valid(bl.geometry.values)
    bfloor_each = shapely.area(bgeom) * floors
    bpt = shapely.point_on_surface(bgeom)
    bi, pi = shapely.STRtree(lu_geom).query(bpt, predicate="within")
    bl_parcel = np.full(len(bl), -1); bl_parcel[bi] = pi
    parcel_floor = np.bincount(pi, weights=bfloor_each[bi], minlength=len(lu))

    gens = []   # (type, xy array, daily trip ends array, hourly profile (24,) or per-point (n, 24))
    h_xy, h_people, n_gq = homes(lu, parcel_floor)
    gens.append(("home", h_xy, h_people * RATE["home"], prof["home"]))
    j_xy, j_n, jobs_total, jobs_dropped = jobs()
    gens.append(("job", j_xy, j_n * RATE["job"], prof["job"]))
    cm, campus_floor = campuses(lu, bl_parcel, bfloor_each)
    c_xy = np.column_stack([shapely.get_x(bpt[cm]), shapely.get_y(bpt[cm])])
    gens.append(("campus", c_xy, bfloor_each[cm] * RATE["campus"], prof["campus"]))
    food, _, food_n = food_places()
    f_xy = np.column_stack([shapely.get_x(food), shapely.get_y(food)])
    gens.append(("food", f_xy, np.full(len(f_xy), RATE["food"], float), prof["food"]))
    direc = directory_places()
    retail = lu.use_description.isin(ACTIVE_CODES - {"EATING-ESTBL"}).to_numpy()
    r_pts = shapely.point_on_surface(lu_geom[retail])
    s_xy = np.vstack([np.column_stack([shapely.get_x(direc), shapely.get_y(direc)]),
                      np.column_stack([shapely.get_x(r_pts), shapely.get_y(r_pts)])])
    gens.append(("shop", s_xy, np.full(len(s_xy), RATE["shop"], float), prof["shop"]))
    t_xy, t_rt, t_dep, t_name = transit(bounds)
    riders = np.array([RIDERS.get(int(r), 3) for r in t_rt], float)
    # Hour shape per stop: geometric mean of its departures and the NHTS transit-trip profile.
    dep_share = t_dep / np.maximum(t_dep.sum(1, keepdims=True), 1)
    shape_ = np.sqrt(dep_share * prof["transit"][None, :])
    shape_ /= np.maximum(shape_.sum(1, keepdims=True), 1e-12)
    t_day = t_dep.sum(1) * riders
    gens.append(("transit", t_xy, t_day, shape_))
    p_xy, p_mass, n_parks = parks()
    gens.append(("park", p_xy, p_mass, prof["park"]))

    # Stack generators: per point, daily mass by type (for the fit) and hourly mass (for the score).
    G_xy = np.vstack([g[1] for g in gens])
    n_g = len(G_xy)
    G_type = np.concatenate([np.full(len(g[1]), TYPES.index(g[0])) for g in gens])
    G_day = np.concatenate([g[2] for g in gens])
    G_hour = np.vstack([g[2][:, None] * (g[3] if g[3].ndim == 2 else g[3][None, :]) for g in gens])
    G_bytype = np.zeros((n_g, len(TYPES))); G_bytype[np.arange(n_g), G_type] = G_day
    # Columns: 24 hours, then the day total by type.
    M = np.hstack([G_hour, G_bytype])
    print(f"{len(ids)} segments, {n_g:,} generator points; daily trip ends by type: " +
          ", ".join(f"{t} {G_bytype[:, i].sum():,.0f}" for i, t in enumerate(TYPES)))

    # Sensors, and the segments that stand for each (midpoint within 40 m of the intersection).
    sen_all = {w: sensors(st_feats, since) for w, since in CALIB_WINDOWS.items()}
    sen = sen_all[CALIB_USE]
    sen_xy = xy(sen.lon, sen.lat)
    sen_seg = [np.flatnonzero(np.hypot(*(mxy - p).T) <= SENSOR_R) if np.isfinite(p).all() else np.array([], int)
               for p in sen_xy]
    fp_x, fp_y = to_m(*FRESH_POND)
    fp_sel = (np.hypot(mxy[:, 0] - fp_x, mxy[:, 1] - fp_y) <= 900) & (cls == "path")
    fp_day = fp_h.sum()

    def calibrate(flow, sen_df):
        """Fit the sensors: log(sidewalk target) = a + b log(model day). Returns (fit, fitted day per segment)."""
        day_m = flow[:, :24].sum(1)
        mod = np.array([day_m[i].mean() if len(i) else np.nan for i in sen_seg])
        ok = np.isfinite(mod) & sen_df["count"].notna().to_numpy() & (mod > 0)
        f = loglog_fit(mod[ok], sen_df["count"].to_numpy()[ok] * CROSS_TO_SIDEWALK)
        f["n"], f["model"], f["ok"] = int(ok.sum()), mod, ok
        return f, np.exp(f["a"]) * np.maximum(day_m, 1e-9) ** f["b"]

    # Sensitivity: kernel width, street-type weights, count window.
    sens = []
    for lam in (150, 200, 300, 450):
        for cw in (True, False):
            fl = spread(mxy, G_xy, M, lam, seg_w if cw else np.ones(len(ids)))
            for w, sdf in sen_all.items():
                f, _ = calibrate(fl, sdf)
                sens.append([f"{lam} m", "yes" if cw else "no", w, f"{f['n']}", f"{f['b']:.2f}", f"{f['r2']:.2f}",
                             f"×{np.exp(f['rmse']):.2f}", f"×{np.exp(f['loo']):.2f}", f"{f['rho']:.2f}"])
                print("  sens", " | ".join(sens[-1]))

    flow = spread(mxy, G_xy, M, LAMBDA, seg_w)
    fit, day = calibrate(flow, sen)
    a0, b1 = fit["a"], fit["b"]
    # Each generator type left out in turn.
    drop = []
    for i, t in enumerate(TYPES):
        wts = np.ones(len(TYPES)); wts[i] = 0
        d_ = flow[:, 24:] @ wts
        f = loglog_fit(np.array([d_[j].mean() for j in sen_seg])[fit["ok"]],
                       sen["count"].to_numpy()[fit["ok"]] * CROSS_TO_SIDEWALK)
        drop.append([t, f"{f['b']:.2f}", f"{f['r2']:.2f}", f"×{np.exp(f['rmse']):.2f}", f"×{np.exp(f['loo']):.2f}", f"{f['rho']:.2f}"])
        print("  drop", " | ".join(drop[-1]))
    print(f"fit on {fit['n']} sensors: log(target) = {a0:.2f} + {b1:.2f} log(model); R2 {fit['r2']:.2f}, "
          f"x{np.exp(fit['rmse']):.2f}, LOO x{np.exp(fit['loo']):.2f}")
    hourly, bytype = flow[:, :24], flow[:, 24:]
    model_day = hourly.sum(1)
    sen["model"] = fit["model"]
    sen["target"] = sen["count"] * CROSS_TO_SIDEWALK
    fit_rows = sen[fit["ok"]]
    per_hour = hourly / np.maximum(model_day, 1e-9)[:, None] * day[:, None]

    # Walkers and runners on park paths (loops, not trips to somewhere): on path segments in or beside a
    # park, the Fresh Pond counter's level and hours, scaled by the square root of the residents and jobs
    # within 1 km relative to Fresh Pond's.
    os_ = gpd.read_file(need(RAW / "open_space.geojson", "Fetch open_space.")).to_crs(26986)
    os_ = os_[~os_.OSCODE.isin([5, 99])]                 # not cemeteries or water
    in_park = np.zeros(len(ids), bool)
    in_park[shapely.STRtree(shapely.make_valid(os_.geometry.values)).query(mids, predicate="dwithin", distance=PARK_EDGE)[0]] = True
    in_park &= cls == "path"
    hj = np.isin(G_type, [TYPES.index("home"), TYPES.index("job")])
    catch = np.zeros(len(ids))
    pairs = cKDTree(mxy[in_park]).query_ball_tree(cKDTree(G_xy[hj]), PARK_CATCH)
    catch[in_park] = [G_day[hj][j].sum() for j in pairs]
    fp_sel &= in_park
    rel = np.clip(np.sqrt(catch / catch[fp_sel].mean()), *PARK_REL)
    loop_day = np.where(in_park, np.maximum(fp_day - day[fp_sel].mean(), 0) * rel, 0)
    per_hour += loop_day[:, None] * prof["park"][None, :]
    day = day + loop_day
    print(f"park paths: {in_park.sum()} segments, Fresh Pond loop adds {loop_day[fp_sel].mean():,.0f} a day "
          f"(counted {fp_day:,.0f}), relative catchment {rel[in_park].min():.2f}-{rel[in_park].max():.2f}")

    # Periods and the 0-1 score.
    raw = np.column_stack([per_hour[:, period_hours(p)].mean(1) for p in PERIODS])
    v = np.clip(np.log10(np.maximum(raw, 1e-9) / P0) / np.log10(P1 / P0), 0, 1)
    top = np.array(TYPES)[bytype.argmax(1)]

    out = {}
    for k, sid in enumerate(ids):
        out[sid] = {"v": [round(float(x), 2) for x in v[k]],
                    "raw": [round(float(x)) if x >= 10 else round(float(x), 1) for x in raw[k]],
                    "extra": {"day": int(round(day[k])), "top": str(top[k])}}
    write_json(OUT / "people.json", out)

    register({
        "id": "people", "label": "People on the street", "kind": "time_of_day",
        "unit": "pedestrians per hour, weekday (modelled)", "high_means": "more people about", "file": "people.json",
        "version": VERSION, "built": dt.date.today().isoformat(),
        "scale": f"Log scale: 0 = {P0} person an hour or fewer, 0.5 = about {np.sqrt(P0 * P1):.0f}, 1 = {P1:,} or more. Trip ends at "
                 "homes, jobs, campuses, food places, shops, transit stops and parks, spread with distance, "
                 "calibrated on 19 Miovision intersection counts",
        "ends": ["Empty", "Busy"],
        "ticks": [[0, f"{P0}/h"], [round(np.log10(10 / P0) / np.log10(P1 / P0), 2), "10"],
                  [round(np.log10(100 / P0) / np.log10(P1 / P0), 2), "100"], [1, f"{P1:,}+/h"]],
        "ramp": ["#d9d5cf", "#f6b26b", "#e8603c", "#a3215a", "#3d0a4f"],   # v = 0 (empty, light grey) ... 1 (crowded): orange, red, deep plum
        "datasets": ["miovision_daily_pedestrians", "fresh_pond_usership", "land_use", "buildings", "lehd_lodes",
                     "mbta_gtfs", "food_establishments", "business_diversity_directory", "open_space", "nhts_2022",
                     "census_blocks_2020", "street_centerlines"],
        "caveat": "Modelled from where people live, work, eat, shop and catch transit, scaled to 19 intersection "
                  "counts; typical to within a factor of about two at the sensors, rougher on side streets. "
                  "Weekdays only; events, weather, term breaks and people from beyond the city line are not included.",
    })

    # ------------------------------------------------------------ report
    mx, my = mxy[:, 0], mxy[:, 1]

    def near_pt(lat, lon, r=150, street=None):
        x, y = to_m(lon, lat)
        sel = np.hypot(mx - x, my - y) <= r
        if street:
            sel &= st_name == street
        return sel

    fmt = lambda x: f"{x:,.0f}" if x >= 10 else f"{x:.1f}"
    tables = []
    rows = []
    for i, p in enumerate(PERIODS):
        r = raw[:, i]
        rows.append([p["label"], f"{p['hours'][0]}:00–{p['hours'][1]}:00", fmt(np.median(r)), fmt(np.percentile(r, 90)),
                     fmt(r.max()), f"{np.mean(v[:, i] >= 0.5):.0%}", f"{np.mean(r < 5):.0%}"])
    tables.append({"title": "People per hour by time of day (all segments, weekday)",
                   "columns": ["Period", "Hours", "Median", "Busiest 10% from", "Highest", f"v ≥ 0.5 ({np.sqrt(P0 * P1):.0f}+/h)",
                               "Under 5/h"], "rows": rows})

    rows = []
    srt = fit_rows.sort_values("target", ascending=False)
    for _, r in srt.iterrows():
        pr = np.exp(a0) * r["model"] ** b1
        rows.append([r["name"], f"{r['count']:,.0f}", f"{r['target']:,.0f}", f"{pr:,.0f}", f"{pr / r['target']:.2f}",
                     f"{r['days']}"])
    for _, r in sen[~fit["ok"]].iterrows():
        rows.append([r["name"] + " (not used)", f"{r['all_years_median']:,.0f} (all years)", "–", "–", "–",
                     f"data {r['first']} to {r['last']}"])
    win = f"{CALIB_WINDOWS[CALIB_USE]:%b %Y} – {sen['last'].max()[:7]}"
    tables.append({"title": f"Fit against the Miovision intersection counts (weekdays, {win})",
                   "columns": ["Intersection", "Crossings a day (median)", "Sidewalk target (half)",
                               "Model after fit", "Model / target", "Weekdays"], "rows": rows,
                   "note": f"log(target) = {a0:.2f} + {b1:.2f} × log(model); R² {fit['r2']:.2f}; typical error "
                           f"×{np.exp(fit['rmse']):.1f} (×{np.exp(fit['loo']):.1f} leaving each sensor out in turn); rank "
                           f"correlation {fit['rho']:.2f}. Model = mean of the segments within {SENSOR_R} m of the intersection."})
    tables.append({"title": "Sensitivity: kernel, street-type weights and count window",
                   "columns": ["Decay length", "Street-type weights", "Counts", "Sensors", "Slope b", "R²", "Typical error",
                               "Leave-one-out", "Rank corr."], "rows": sens,
                   "note": f"Used: {LAMBDA} m, weights on, counts {CALIB_USE}."})
    tables.append({"title": "Sensitivity: each generator type left out (fit redone)",
                   "columns": ["Left out", "Slope b", "R²", "Typical error", "Leave-one-out", "Rank corr."], "rows": drop,
                   "note": f"With all types: R² {fit['r2']:.2f}, ×{np.exp(fit['rmse']):.2f}, leave-one-out ×{np.exp(fit['loo']):.2f}."})

    spots = [("Harvard Sq (Mass Ave at the T)", 42.3734, -71.1189, "Massachusetts Ave"),
             ("Central Sq (Mass Ave at the T)", 42.3653, -71.1037, "Massachusetts Ave"),
             ("Kendall Sq (Main St at the T)", 42.3625, -71.0862, "Main St"),
             ("Porter Sq (Mass Ave)", 42.3884, -71.1191, "Massachusetts Ave"),
             ("Inman Sq (Cambridge St)", 42.3736, -71.1002, "Cambridge St"),
             ("MIT, Mass Ave at 77 Mass Ave", 42.3594, -71.0935, "Massachusetts Ave"),
             ("Harvard Yard paths", 42.3745, -71.1170, None),
             ("Fresh Pond perimeter road", 42.3870, -71.1460, None),
             ("Memorial Dr riverside (Magazine Beach)", 42.3560, -71.1150, None),
             ("Hurley St (East Cambridge homes)", 42.3700, -71.0800, "Hurley St"),
             ("Fayerweather St (West Cambridge homes)", None, None, "Fayerweather St"),
             ("Berkshire St (Wellington-Harrington)", None, None, "Berkshire St"),
             ("Hubbard Park Rd (West Cambridge homes)", None, None, "Hubbard Park Rd"),
             ("Brattle St (whole street)", None, None, "Brattle St")]
    rows = []
    for name, lat, lon, street in spots:
        r_ = 900 if "Fresh Pond" in name else 250 if street is None else 200
        sel = near_pt(lat, lon, r_, street) if lat is not None else st_name == street
        if "Fresh Pond" in name or "Yard" in name or "riverside" in name:
            sel &= cls == "path"
        if sel.any():
            rows.append([name, f"{int(sel.sum())}"] + [fmt(np.median(raw[sel, i])) for i in range(len(PERIODS))] +
                        [fmt(raw[sel, 2].max()), f"{np.median(v[sel, 2]):.2f}", f"{np.median(v[sel, 5]):.2f}"])
    tables.append({"title": "Example places (median of the segments, people per hour)",
                   "columns": ["Place", "Segments"] + [p["label"] for p in PERIODS] + ["Busiest segment midday", "v midday", "v night"],
                   "rows": rows, "note": "Squares: segments beside that street within 200 m. Fresh Pond, Harvard Yard and "
                                         "the riverside: path segments only."})

    if fp_sel.any():
        m_h = per_hour[fp_sel].mean(0)
        rows = [[f"{h}:00", f"{fp_h[h]:.0f}", f"{m_h[h]:.0f}"] for h in range(5, 24, 2)]
        tables.append({"title": "Check: Fresh Pond perimeter road, counted vs modelled (people per hour, weekday)",
                       "columns": ["Hour", f"Counted ({fp_y0}–{fp_y1} mean)", "Modelled (mean of the path segments)"],
                       "rows": rows, "note": "The counters set the hours and the level of the loop walkers on every park path; "
                                             f"daily total {fp_day:,.0f} counted vs {per_hour[fp_sel].sum(1).mean():,.0f} modelled."})

    rows = []
    for c in ["arterial", "local", "path"]:
        m = cls == c
        rows.append([c, f"{CLASS_W[c]:g}", f"{int(m.sum()):,}"] + [fmt(np.median(raw[m, i])) for i in (1, 2, 5)])
    tables.append({"title": "By street type", "columns": ["Type", "Weight", "Segments", "Morning peak", "Midday", "Night"],
                   "rows": rows})

    tot = bytype.sum(0)
    rows = []
    for i, t in enumerate(TYPES):
        rows.append([t, f"{G_bytype[:, i].sum():,.0f}", f"{tot[i] / tot.sum():.0%}", f"{np.mean(top == t):.0%}"])
    tables.append({"title": "Generators", "columns": ["Type", "Trip ends a weekday (city)", "Share of all modelled flow",
                                                       "Segments where it's the main source"], "rows": rows})

    prof_rows = []
    for h in range(24):
        prof_rows.append([f"{h}:00"] + [f"{prof[k][h]:.1%}" for k in ["home", "job", "campus", "food", "shop", "transit", "park"]])
    tables.append({"title": "Hour profiles (share of the type's weekday trip ends)",
                   "columns": ["Hour", "Homes", "Jobs", "Campuses", "Food", "Shops", "Transit (NHTS)", "Parks (Fresh Pond)"],
                   "rows": prof_rows})

    bins = [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.01]
    rows = []
    for a, b in zip(bins[:-1], bins[1:]):
        m = (v[:, 2] >= a) & (v[:, 2] < b)
        lo, hi = P0 * (P1 / P0) ** a, P0 * (P1 / P0) ** min(b, 1)
        rows.append([f"{a:.1f}–{min(b, 1):.1f}", f"{fmt(lo)}–{fmt(hi)}", f"{int(m.sum()):,}", f"{m.mean():.0%}"])
    tables.append({"title": "Distribution at midday", "columns": ["v", "People per hour", "Segments", "Share"], "rows": rows})

    facts = {"segments": f"{len(ids):,}", "generator points": f"{n_g:,}",
             "residents modelled": f"{h_people.sum():,.0f}", "jobs (LODES 2024)": f"{jobs_total:,}",
             "university jobs dropped from LODES": f"{jobs_dropped:,}", "campus floor area": f"{campus_floor / 1e6:.2f} km²",
             "food places": f"{food_n['kept']:,}", "shops": f"{len(s_xy):,}", "transit stops": f"{len(t_xy):,}",
             "parks": f"{n_parks}", "sensors in the fit": f"{fit['n']}",
             "fit": f"log(target) = {a0:.2f} + {b1:.2f} log(model), R² {fit['r2']:.2f}",
             "typical error at the sensors": f"×{np.exp(fit['rmse']):.1f} (leave-one-out ×{np.exp(fit['loo']):.1f})",
             "rank correlation at the sensors": f"{fit['rho']:.2f}",
             "park path segments (loop walkers added)": f"{int(in_park.sum())}",
             "median midday": f"{fmt(np.median(raw[:, 2]))} per hour", "median night": f"{fmt(np.median(raw[:, 5]))} per hour",
             "NHTS weekday trips used for the hour profiles": f"{prof['_trips']:,}"}
    write_json(OUT / "people_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                            "facts": facts, "tables": tables})
    print("; ".join(f"{k}: {x}" for k, x in facts.items()))
    for t in tables:
        if t["title"].startswith("Hour profiles"):
            continue
        print(t["title"])
        for row in t["rows"]:
            print("  ", " | ".join(row))


if __name__ == "__main__":
    main()
