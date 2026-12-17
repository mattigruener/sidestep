"""Routes: walk(), bike(), transit_options(), stops_near(), baseline(), and the run's RouteStore.

Points are (lat, lon); times are minutes after midnight.
"""
from __future__ import annotations

import importlib.util
import json
import pickle
import sys
import zipfile
from dataclasses import asdict, dataclass, field
import threading
from functools import lru_cache

import numpy as np
import pandas as pd
import shapely
from shapely.ops import substring

from .graph import OSM, REPO, SEGMENTS, to_latlon
from .score import BIKE_KMH, META, WALK_KMH, graph, period_index, values

MODES = {"subway": {0, 1}, "commuter rail": {2}, "bus": {3}}
GTFS, GTFS_DAY = REPO / "data/out/synth/gtfs_20261104_cambridge.zip", "20261104"
MODE_NAME = {0: "light rail", 1: "subway", 2: "commuter rail", 3: "bus", 4: "ferry"}
BIKE_FIXED_MIN = 2.0            # unlocking and parking, once per bike trip (as synth/days.py)
FOOTPATH_COST, NO_BIKE_COST = 3, 50     # bike(): cost factor of a footpath, and of steps or a path closed to bikes
OPTION_ACCESS_M = 1500          # crow metres to a stop in transit_options (synth/route.py: 900)
TRANSFER_PENALTY_MIN = 5        # ranking only, as in synth/route.py
WINDOW_MIN = 10                 # a transit rider may leave up to this much later, to catch a better ride (as R5)
PERIOD_START = {p["id"]: p["hours"][0] * 60 for p in META["periods"]}


@dataclass
class Route:
    kind: str                    # walk | transit | bike | car
    legs: list
    minutes: float
    metres: float
    depart_min: float | None = None
    arrive_min: float | None = None
    args: dict = field(default_factory=dict)
    id: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


class RouteStore:
    """Every route made in a run, by id (r1, r2, ...): the run's candidate log."""

    def __init__(self):
        self.routes = {}
        self.lock = threading.Lock()            # tool calls of one step run in parallel threads

    def add(self, route: Route) -> str:
        with self.lock:
            route.id = f"r{len(self.routes) + 1}"
            self.routes[route.id] = route
        return route.id

    def get(self, route_id: str) -> Route:
        return self.routes[route_id]

    def all(self) -> list[Route]:
        return list(self.routes.values())

    def to_json(self) -> str:
        return json.dumps([r.to_dict() for r in self.routes.values()])


def _leg(mode, minutes, metres, depart_min, **kw) -> dict:
    leg = {"mode": mode, "minutes": round(float(minutes), 1), "metres": round(float(metres)), "seg_ids": [], "seg_m": [], "coords": [],
           "route_name": None, "board_stop": None, "alight_stop": None, "depart_min": depart_min,
           "arrive_min": None if depart_min is None else round(float(depart_min + minutes), 1), "wait_min": 0.0}
    leg.update(kw)
    return leg


# ---------------------------------------------------------------------------------------------- walking

def edge_cost(prefer=None, avoid=None, period=None, avoid_above=None) -> np.ndarray:
    """Per-edge cost: len x (1 + sum of weight x badness); badness = 1 - v, or v for a negative weight
    (prefer low v); unknown v (and connectors) = 0.5. `avoid`: v below the threshold costs 10x;
    `avoid_above`: v above the threshold costs 10x. Unknown v is never avoided."""
    g = graph()
    k = period_index(period)
    seg = np.where(g.eseg >= 0, g.eseg, 0)
    factor = np.ones(len(g.elen))
    for sid, w in (prefer or {}).items():
        v = np.where(g.eseg >= 0, values(sid)[seg, k], np.nan)
        v = np.where(np.isnan(v), 0.5, v)
        factor += w * (1 - v) if w > 0 else -w * v
    for sid, threshold in (avoid or {}).items():
        v = np.where(g.eseg >= 0, values(sid)[seg, k], np.nan)
        factor = np.where(v < threshold, factor * 10, factor)
    for sid, threshold in (avoid_above or {}).items():
        v = np.where(g.eseg >= 0, values(sid)[seg, k], np.nan)
        factor = np.where(v > threshold, factor * 10, factor)
    return g.elen * np.maximum(factor, 0.05)


def walk_leg(a, b, cost=None, depart_min=None, speed_kmh=WALK_KMH) -> dict:
    g = graph()
    src, dst = g.snap(a), g.snap(b)
    _, pieces = g.path(g.search(src, g.elen if cost is None else cost), dst)
    seg_ids, seg_m, xy = [], [], [np.array([src["xy"], src["on"]])]
    metres = src["off_m"] + dst["off_m"]
    for s, t0, t1 in pieces:
        if s < 0:                     # connector between nodes t0, t1
            xy.append(g.nodes[[int(t0), int(t1)]])
            metres += float(np.hypot(*(g.nodes[int(t0)] - g.nodes[int(t1)])))
            continue
        m = abs(t1 - t0)
        if m < 0.01:
            continue
        metres += m
        if seg_ids and seg_ids[-1] == g.seg_ids[s]:
            seg_m[-1] += m
        else:
            seg_ids.append(g.seg_ids[s])
            seg_m.append(m)
        sub = substring(g.lines[s], min(t0, t1), max(t0, t1))
        c = shapely.get_coordinates(sub)
        xy.append(c if t1 > t0 else c[::-1])
    xy.append(np.array([dst["on"], dst["xy"]]))
    line = shapely.simplify(shapely.LineString(np.concatenate(xy)), 1.5)
    lat, lon = to_latlon(*shapely.get_coordinates(line).T)
    return _leg("walk", metres / (speed_kmh * 1000 / 60), metres, depart_min, seg_ids=seg_ids,
                seg_m=[round(m, 1) for m in seg_m], coords=np.round(np.column_stack([lat, lon]), 6).tolist())


def walk(from_pt, to_pt, via=(), prefer=None, avoid=None, period=None, depart_min=None, speed_kmh=WALK_KMH,
         avoid_above=None) -> Route:
    """Walking route, one leg per stretch between via points. `period` (id or minutes) picks the values of
    time-of-day scores for prefer/avoid/avoid_above; default: the departure time, else midday."""
    if isinstance(period, str):
        period = PERIOD_START[period]
    cost = (edge_cost(prefer, avoid, period if period is not None else depart_min, avoid_above)
            if (prefer or avoid or avoid_above) else None)
    pts, legs, t = [tuple(from_pt), *map(tuple, via), tuple(to_pt)], [], depart_min
    for a, b in zip(pts, pts[1:]):
        legs.append(walk_leg(a, b, cost, t, speed_kmh))
        t = legs[-1]["arrive_min"]
    minutes = sum(l["minutes"] for l in legs)
    return Route("walk", legs, round(minutes, 1), round(sum(l["metres"] for l in legs)), depart_min, t,
                 {"fn": "walk", "from_pt": list(from_pt), "to_pt": list(to_pt), "via": [list(v) for v in via],
                  "prefer": prefer, "avoid": avoid, "avoid_above": avoid_above, "period": period, "unknown_v": 0.5})


# ---------------------------------------------------------------------------------------------- cycling

@lru_cache(maxsize=1)
def bike_factor() -> np.ndarray:
    """Per-edge cost factor for a bike: 1 on streets (the sidewalk stands for the street), cycleways and paths
    OSM says bikes may use; FOOTPATH_COST on other footpaths and pedestrian streets; NO_BIKE_COST on steps and
    paths closed to bikes (so they are used only if there is no other way)."""
    def make():
        import re
        import pyogrio
        allowed = {}
        if OSM.exists():
            df = pyogrio.read_dataframe(OSM, layer="lines", columns=["osm_id", "other_tags"], read_geometry=False,
                                        where="highway IS NOT NULL")
            for way, tags in zip(df.osm_id, df.other_tags.fillna("")):
                m = re.search(r'"bicycle"=>"(\w+)"', tags)
                if m:
                    allowed[str(way)] = m[1]
        out = {}
        for f in json.loads(SEGMENTS.read_text())["features"]:
            sid, kind = f["properties"]["id"], f["properties"]["kind"]
            rule = allowed.get(sid.split("_")[1]) if sid.startswith("fp_") else None
            if kind == "steps" or rule in ("no", "dismount", "private"):
                out[sid] = NO_BIKE_COST
            elif kind in ("footway", "pedestrian", "path", "track") and rule not in ("yes", "designated", "permissive"):
                out[sid] = FOOTPATH_COST
        return out
    key = (SEGMENTS.stat().st_mtime, OSM.stat().st_mtime if OSM.exists() else None, FOOTPATH_COST, NO_BIKE_COST)
    by_id, g = _cached("bike_factor.pkl", key, make), graph()
    seg = np.array([by_id.get(s, 1.0) for s in g.seg_ids], dtype=float)
    return np.where(g.eseg >= 0, seg[np.where(g.eseg >= 0, g.eseg, 0)], 1.0)


def bike(from_pt, to_pt, via=(), prefer=None, avoid=None, period=None, depart_min=None, avoid_above=None) -> Route:
    """Cycling route on the walking graph, one leg per stretch between via points: which streets to ride along,
    not turn-by-turn directions (the graph knows no one-way streets, bike lanes or traffic stress). Options as
    walk(). The first leg's wait_min is BIKE_FIXED_MIN, for unlocking and parking."""
    if isinstance(period, str):
        period = PERIOD_START[period]
    cost = edge_cost(prefer, avoid, period if period is not None else depart_min, avoid_above) * bike_factor()
    pts, legs = [tuple(from_pt), *map(tuple, via), tuple(to_pt)], []
    t = None if depart_min is None else depart_min + BIKE_FIXED_MIN
    for a, b in zip(pts, pts[1:]):
        legs.append(dict(walk_leg(a, b, cost, t, BIKE_KMH), mode="bike"))
        t = legs[-1]["arrive_min"]
    legs[0]["wait_min"] = BIKE_FIXED_MIN
    minutes = BIKE_FIXED_MIN + sum(l["minutes"] for l in legs)
    return Route("bike", legs, round(minutes, 1), round(sum(l["metres"] for l in legs)), depart_min, t,
                 {"fn": "bike", "from_pt": list(from_pt), "to_pt": list(to_pt), "via": [list(v) for v in via],
                  "prefer": prefer, "avoid": avoid, "avoid_above": avoid_above, "period": period, "unknown_v": 0.5})


# ---------------------------------------------------------------------------------------------- transit

def _cached(name, key, make):
    """make(), pickled in data/out/routing/<name> and reused while key is unchanged."""
    path = REPO / "data/out/routing" / name
    if path.exists():
        k, obj = pickle.loads(path.read_bytes())
        if k == key:
            return obj
    obj = make()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(pickle.dumps((key, obj)))
    return obj


@lru_cache(maxsize=1)
def transit():
    """synth/route.py's Transit (weekday GTFS patterns, rides inside Cambridge). synth/ imports its own
    `common` module, so it is loaded with synth/ first on the path and the name put back afterwards.
    Building it takes ~10 s (the city-line test on every shape), so its state is cached."""
    saved = sys.modules.pop("common", None)
    sys.path.insert(0, str(REPO / "synth"))
    try:
        spec = importlib.util.spec_from_file_location("synth_route", REPO / "synth/route.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        key = ((REPO / "data/out/synth/gtfs_patterns.json").stat().st_mtime, (REPO / "synth/route.py").stat().st_mtime)
        state = _cached("transit.pkl", key, lambda: mod.Transit().__dict__)
        T = object.__new__(mod.Transit)
        T.__dict__.update(state)
        T.xy, T.ACCESS_M, T.TRANSFER_M = mod.xy, mod.ACCESS_M, mod.TRANSFER_M
    finally:
        sys.path.remove(str(REPO / "synth"))
        sys.modules.pop("common", None)
        if saved is not None:
            sys.modules["common"] = saved
    s = pd.read_csv(REPO / "data/out/synth/gtfs_stops.csv", dtype=str).set_index("stop_id")
    T.stop_name, T.stop_parent = s.stop_name.to_dict(), s.parent_station.fillna("").to_dict()
    return T


@lru_cache(maxsize=1)
def timetable():
    """The weekday's schedule (Wed 4 Nov 2026) from the Cambridge GTFS: departures (minutes, sorted) and
    trip ids per (route, direction, stop), and arrival minutes per (trip, stop)."""
    def make():
        z = zipfile.ZipFile(GTFS)
        cal = pd.read_csv(z.open("calendar.txt"), dtype=str)
        on = cal[(cal.wednesday == "1") & (cal.start_date <= GTFS_DAY) & (cal.end_date >= GTFS_DAY)].service_id
        trips = pd.read_csv(z.open("trips.txt"), dtype=str, usecols=["route_id", "service_id", "trip_id", "direction_id"])
        st = pd.read_csv(z.open("stop_times.txt"), dtype=str, usecols=["trip_id", "arrival_time", "departure_time", "stop_id"])
        st = st.merge(trips[trips.service_id.isin(on)], on="trip_id")
        for c in ("arrival_time", "departure_time"):
            hms = st[c].str.split(":", expand=True).astype(int)
            st[c] = hms[0] * 60 + hms[1] + hms[2] / 60
        st = st.sort_values("departure_time")
        deps = {k: (g.departure_time.to_numpy(), g.trip_id.to_numpy()) for k, g in st.groupby(["route_id", "direction_id", "stop_id"])}
        return deps, dict(zip(zip(st.trip_id, st.stop_id), st.arrival_time))
    return _cached("timetable.pkl", GTFS.stat().st_mtime, make)


def _scheduled(p, on, off, t):
    """The first trip of this route and direction leaving stop `on` at or after t that also stops at `off`:
    (departure, arrival), or None."""
    deps, arr = timetable()
    d, trips = deps.get((p["route"], str(p["dir"]), on), ([], []))
    k0 = int(np.searchsorted(d, t))
    for k in range(k0, min(len(d), k0 + 10)):
        a = arr.get((trips[k], off))
        if a is not None and a > d[k]:
            return float(d[k]), float(a)
    return None


def _match(T, stop_id, want) -> bool:
    w = str(want).lower()
    return w in (stop_id.lower(), T.stop_parent[stop_id].lower(), T.stop_name[stop_id].lower())


def _ends(T, pt, stop, modes, access_m):
    """(pattern, stop index, crow metres) near a point, or at the named/forced stop wherever it is."""
    x, y = T.xy(*pt)
    if stop is None:
        found = T.near(x, y, access_m)
    else:
        found = [(k, i, float(np.hypot(p["x"][i] - x, p["y"][i] - y))) for k, p in enumerate(T.pats)
                 for i, sid in enumerate(p["ids"]) if _match(T, sid, stop)]
        if not found:
            raise ValueError(f"no stop matches {stop!r} (give a stop id, a parent station id or the exact stop name)")
    return [f for f in found if modes is None or T.pats[f[0]]["type"] in modes]


def _candidates(from_pt, to_pt, board_stop=None, alight_stop=None, modes=None, access_m=None) -> dict:
    """Every line combination (direct, or one transfer) from the origin's stops to the destination's,
    the cheapest way to ride it: {(line names): (generalised minutes, [(pattern, board, alight)])}.
    Generalised minutes as in synth/route.py: street walking ~ crow x 1.3, half headway (<= 10 min)
    waiting, average ride speeds, 5 min per transfer."""
    T = transit()
    types = None if modes is None else set().union(*(MODES[m] for m in modes))
    walk = lambda m: m * 1.3 / 1000 / WALK_KMH * 60
    access_m = access_m or T.ACCESS_M
    A, B = _ends(T, from_pt, board_stop, types, access_m), _ends(T, to_pt, alight_stop, types, access_m)
    Bk = {}
    for k, j, d in B:
        Bk.setdefault(k, []).append((j, d))
    best = {}

    def add(cost, legs):
        key = tuple(T.pats[k]["name"] for k, _, _ in legs)
        if cost < best.get(key, (np.inf,))[0]:
            best[key] = (cost, legs)

    for k, i, da in A:
        p = T.pats[k]
        for j, db in Bk.get(k, ()):
            if j > i and T.allowed(p, i, j):
                add(walk(da) + p["wait"] + T.ride_min(p, i, j) + walk(db), [(k, i, j)])
    bound = min([c for c, _ in best.values()], default=np.inf) + 20
    near = {}
    for k, i, da in A:
        p = T.pats[k]
        for t in range(i + 1, len(p["ids"])):
            if not T.allowed(p, i, t):
                break
            c1 = walk(da) + p["wait"] + T.ride_min(p, i, t)
            if c1 >= bound:
                break
            if (k, t) not in near:
                near[(k, t)] = [n for n in T.near(p["x"][t], p["y"][t], T.TRANSFER_M) if n[0] in Bk and T.pats[n[0]]["name"] != p["name"]]
            for k2, i2, dt in near[(k, t)]:
                q = T.pats[k2]
                for j, db in Bk[k2]:
                    if j > i2 and T.allowed(q, i2, j):
                        add(c1 + walk(dt) + TRANSFER_PENALTY_MIN + q["wait"] + T.ride_min(q, i2, j) + walk(db), [(k, i, t), (k2, i2, j)])
    return best


def _build(from_pt, to_pt, depart_min, cost, legs, args, window=WINDOW_MIN) -> Route:
    """Turn (pattern, board, alight) rides into a Route: walking legs on the walking graph, waits and rides
    from the timetable. Like R5, the rider may leave up to `window` minutes after depart_min: the leaving
    minute with the shortest trip is taken (the earliest of equals), and the route's depart_min is it."""
    T, plan, here = transit(), [], tuple(from_pt)
    for k, i, j in legs:                                  # the geometry, which doesn't depend on the time
        p = T.pats[k]
        plan.append(walk_leg(here, (p["lat"][i], p["lon"][i])))
        plan.append((k, i, j, shapely.simplify(shapely.LineString(np.asarray(T.segment(k, i, j)[0])), 1e-5)))
        here = (p["lat"][j], p["lon"][j])
    plan.append(walk_leg(here, tuple(to_pt)))

    def timed(t0):
        out, t = [], t0
        for x in plan:
            if isinstance(x, dict):                       # a walk
                out.append(dict(x, depart_min=t, arrive_min=round(t + x["minutes"], 1)))
            else:
                k, i, j, shape = x
                p = T.pats[k]
                on, off = p["ids"][i], p["ids"][j]
                sched = _scheduled(p, on, off, t)
                wait, ride = (sched[0] - t, sched[1] - sched[0]) if sched else (p["wait"], T.ride_min(p, i, j))
                out.append(_leg(MODE_NAME.get(p["type"], "transit"), ride, float(p["cum"][p["vi"][j]] - p["cum"][p["vi"][i]]),
                                t + wait, route_name=p["name"], wait_min=round(wait, 1), timetable=sched is not None,
                                board_stop=T.stop_name[on], board_stop_id=on, alight_stop=T.stop_name[off], alight_stop_id=off,
                                coords=np.round(shapely.get_coordinates(shape), 6).tolist()))
            t = out[-1]["arrive_min"]
        return t - t0, t0, out

    minutes, t0, out = min((timed(depart_min + k) for k in range(int(window) + 1)), key=lambda x: (round(x[0], 1), x[1]))
    return Route("transit", out, round(minutes, 1), round(sum(l["metres"] for l in out)), t0,
                 out[-1]["arrive_min"], {**args, "generalised_min": round(cost, 1), "window_min": window,
                                         "asked_depart_min": depart_min})


def transit_options(from_pt, to_pt, depart_min, board_stop=None, alight_stop=None, modes=None, max_options=5,
                    access_m=OPTION_ACCESS_M) -> list[Route]:
    """Up to max_options distinct transit routes (one per line combination), best first.
    board_stop / alight_stop: a stop id, parent station id (place-harsq) or exact stop name;
    modes: any of 'subway', 'bus', 'commuter rail'; access_m: how far (crow) an unnamed stop may be."""
    args = {"fn": "transit_options", "from_pt": list(from_pt), "to_pt": list(to_pt), "depart_min": depart_min,
            "board_stop": board_stop, "alight_stop": alight_stop, "modes": modes}
    best = sorted(_candidates(from_pt, to_pt, board_stop, alight_stop, modes, access_m).values(), key=lambda c: c[0])
    routes = [_build(from_pt, to_pt, depart_min, c, legs, args) for c, legs in best[:3 * max_options]]
    routes.sort(key=lambda r: r.arrive_min + TRANSFER_PENALTY_MIN * (len(r.legs) // 2 - 1))
    kept = []
    lines = lambda r: tuple(l["route_name"] for l in r.legs if l["route_name"])
    walked = lambda r: sum(l["minutes"] for l in r.legs if l["mode"] == "walk")
    for r in routes:      # drop a better option plus a feeder ride that doesn't save 2+ min of walking
        if not any(set(lines(k)) < set(lines(r)) and walked(r) > walked(k) - 2 for k in kept):
            kept.append(r)
    return kept[:max_options]


def stops_near(pt, radius_m=800) -> list[dict]:
    """Transit stops (served by the weekday patterns) within radius_m crow-fly, nearest first."""
    T = transit()
    x, y = T.xy(*pt)
    out = {}
    for k, i, d in T.near(x, y, radius_m):
        p, sid = T.pats[k], T.pats[k]["ids"][i]
        s = out.setdefault(sid, {"id": sid, "name": T.stop_name[sid], "station": T.stop_parent[sid] or None,
                                 "modes": set(), "routes": set(), "dist_m": round(d)})
        s["modes"].add(MODE_NAME.get(p["type"], "transit"))
        s["routes"].add(p["name"])
    return [{**s, "modes": sorted(s["modes"]), "routes": sorted(s["routes"])} for s in sorted(out.values(), key=lambda s: s["dist_m"])]


# ---------------------------------------------------------------------------------------------- baseline

def baseline(trip) -> Route:
    """A person's current trip, rebuilt: a journeys row (sample_journeys_r5.csv) or a profile trip
    ({from_pt, to_pt, depart, depart_planned, mode, how}). Transit: the option on the same lines as the eval40 trip,
    else the best option (args.match says which)."""
    trip = dict(trip)
    a = trip.get("from_pt") or (trip["from_lat"], trip["from_lon"])
    b = trip.get("to_pt") or (trip["to_lat"], trip["to_lon"])
    t = trip.get("depart_min")
    if t is None:                       # a profile trip: from when they meant to leave, so the window finds the same ride
        h, m = str(trip.get("depart_planned") or trip["depart"]).split(":")[:2]
        t = int(h) * 60 + int(m)
    t = float(t)
    how = trip.get("how") or trip.get("segments") or trip["mode"]
    src = {"pid": trip.get("pid"), "seq": trip.get("seq"), "how": how}
    if trip["mode"] == "transit" and "no transit option" not in how:
        rides = [part for part in how.split(" > ") if part != "walk"]
        lines = tuple(next(r[len(m) + 1:] for m in (*MODE_NAME.values(), "") if r.startswith(m + " ")) for r in rides)
        cands = _candidates(a, b)
        if lines not in cands:          # R5 sometimes walks further to a stop than the 900 m access radius
            cands = {**_candidates(a, b, access_m=OPTION_ACCESS_M), **cands}
        match = "same lines" if lines in cands else "best option (no match for " + " + ".join(lines) + ")"
        cost, legs = cands[lines] if lines in cands else min(cands.values(), key=lambda c: c[0])
        r = _build(a, b, t, cost, legs, {"fn": "baseline", **src})
        r.args["match"] = match
        return r
    if trip["mode"] in ("walk", "transit", "bike"):
        r = (bike if trip["mode"] == "bike" else walk)(a, b, depart_min=t)
        r.args.update({"fn": "baseline", **src})
        return r
    m = float(trip.get("r5_minutes") or trip.get("minutes") or 0)
    return Route(trip["mode"], [_leg(trip["mode"], m, float(trip.get("r5_metres") or 0), t)], m,
                 float(trip.get("r5_metres") or 0), t, t + m, {"fn": "baseline", **src, "note": "not rebuilt: a car trip"})
