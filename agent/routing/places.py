"""Stops at places along a route: which place a stop is, where along the route it is reached, and the road
scores where the person is stopped. Shared by score_route (agent/routing/score.py) and the answer checks
(agent/checks.py).

A stop is given as in final_answer: {"place_id": "p_...", "minutes": 3} (runs with the place tools), or
{"name": "Sennott Park", "pt": [lat, lon], "minutes": 3} (runs without them; looked up by name).
"""
from __future__ import annotations

import json
import math
import re
from functools import lru_cache

import numpy as np
import shapely
import shapely.geometry
import shapely.ops

NAME_SEARCH_M = 2000   # a place the agent names is looked for this far from the point it gave
LOCK_MIN = 1.0         # a stop on a bike route also takes this long, to lock up
STOP_NEAR_M = 40       # a stop's score: the walking segments this close to the place (or its entrances)
LINES = re.compile(r"\b(red|orange|green|blue|silver) line\b|\bt stop\b")   # "Porter Square Red Line" is the station
FILLER = {"the", "and", "near", "area", "pass", "by", "side", "entrance", "at", "of", "on", "in", "to"}


@lru_cache(maxsize=1)
def default_con():
    """The city database (read-only, a connection per thread), for callers that don't pass their own."""
    from agent.citydb.query import connect
    return connect()


def _get(obj, key, default=None):
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def locate(con, r, stops):
    """For each stop: the place (with `pts`, the place's point and entrances, or its outline), its distance
    from the route's walking or cycling legs (`dist_m`, to the place or its nearest entrance), and where it is reached:
    `leg` (index into the route's legs) and `frac` (share of that leg covered). A stop of some minutes on a
    cycling leg also has `lock_min`. Order as given."""
    out = []
    for st in stops:
        if "place_id" in st:
            row = con.execute("SELECT * FROM places WHERE id = ?", [st.get("place_id")]).fetchone()
            if not row:
                raise ValueError(f"no place {st.get('place_id')!r} (use the ids find_places returns)")
        else:
            row = stop_by_point(con, st)
        pts = (row.get("pts") if isinstance(row, dict) else None) or \
            [(row["lat"], row["lon"])] + [(e["lat"], e["lon"]) for e in con.execute(
                "SELECT lat, lon FROM place_entrances WHERE place_id = ?", [row["id"]])]
        best = (math.inf, None, None)
        for k, leg in enumerate(_get(r, "legs") or []):
            c = leg["coords"] if leg["mode"] in ("walk", "bike") else []
            if len(c) < 2:
                continue
            along = [0.0]
            for a, b in zip(c, c[1:]):
                along.append(along[-1] + metres(a, b))
            for i, v in enumerate(c):
                d = min(metres(v, p) for p in pts)
                if d < best[0]:
                    best = (d, k, along[i] / max(along[-1], 1e-9))
        if best[1] is None:
            raise ValueError(f"route {_get(r, 'id')} has no walking or cycling leg to stop at {row['id'] or row['name']}")
        named = {k: row[k] for k in ("given", "match", "off_m") if k in row.keys()}
        out.append({**named, "id": row["id"], "name": row["name"], "category": row["category"],
                    "subcategory": row["subcategory"], "lat": row["lat"], "lon": row["lon"], "hours": row["opening_hours"],
                    "hours_source": row["hours_source"], "stop_min": float(st.get("minutes") or 0),
                    "dist_m": round(best[0]), "leg": best[1], "frac": best[2], "pts": [tuple(p) for p in pts]})
        if _get(r, "legs")[best[1]]["mode"] == "bike" and out[-1]["stop_min"] > 0:
            out[-1]["lock_min"] = LOCK_MIN
    return out


@lru_cache(maxsize=4096)
def segments_at(pts: tuple) -> tuple:
    """Graph segment indices within STOP_NEAR_M of any of the points ((lat, lon), ...); else the nearest one."""
    from .graph import to_xy
    from .score import graph
    g = graph()
    lat, lon = np.array(pts, dtype=float).T
    geoms = shapely.points(np.column_stack(to_xy(lat, lon)))
    _, near = g.tree.query(geoms, predicate="dwithin", distance=STOP_NEAR_M)
    if not len(near):
        near = g.tree.nearest(geoms)
    return tuple(sorted(int(g.main_segs[i]) for i in set(np.atleast_1d(near).tolist())))


# ---------------------------------------------------------------------------------- stops given by name

def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower().replace("&", " and ")).strip()


def _core_tokens(name):
    """The words that must be in a place's name: before any comma or bracket, without filler words."""
    core = LINES.sub(" ", re.split(r"[,(]", name or "")[0].lower())
    return [t for t in _norm(core).split() if len(t) >= 3 and t not in FILLER], _norm(core).replace(" ", "")


def _name_fits(tokens, core, candidate):
    """Deterministic name match: every core word appears in the candidate's name (spaces ignored, so
    'footbridge' fits 'Foot Bridge'). Returns how much of the candidate's name the core covers (0 = no fit)."""
    flat = _norm(candidate).replace(" ", "")
    if not tokens or not flat or not all(t in flat for t in tokens):
        return 0.0
    return min(1.0, len(core) / len(flat))


def _point(p):
    """[lat, lon] or "lat, lon" -> (lat, lon)."""
    if isinstance(p, str):
        p = [float(v) for v in p.replace("[", "").replace("]", "").split(",")]
    return (float(p[0]), float(p[1]))


def stop_by_point(con, st):
    """A stop given as {"name", "pt": [lat, lon]} (runs without the data layers), looked up by its name:
    1. in our places (any within NAME_SEARCH_M of the point): that place, with its hours and entrances;
    2. else among every named feature in the OSM extract (osm_names): a real place we don't list
       (Harvard Yard), with unknown hours;
    3. else not found: the agent's own point, unknown hours (often a description, "Main St at Kendall").
    The best fit wins: most of the name covered, then ours before OSM, then nearest to the given point.
    `given` keeps what the agent said, `match` says which step found it, `off_m` how far the agent's point
    is from the place it named."""
    lat, lon = _point(st.get("pt") or [])
    given = {"name": st.get("name"), "pt": [lat, lon]}
    tokens, core = _core_tokens(st.get("name"))
    box = (lon - 0.025, lon + 0.025, lat - 0.018, lat + 0.018)     # about 2 km
    best = None
    if tokens:
        like = f"%{tokens[0]}%"
        for row in con.execute(
                "SELECT * FROM places WHERE lon BETWEEN ? AND ? AND lat BETWEEN ? AND ? AND name LIKE ? "
                "AND json_extract(attrs, '$.name_from') IS NULL", [box[0], box[1], box[2], box[3], like]):
            fit = _name_fits(tokens, core, row["name"])
            if fit:
                geom = shapely.geometry.shape(json.loads(row["area"])) if row["area"] else \
                    shapely.geometry.Point(row["lon"], row["lat"])
                d = _metres_to(geom, lat, lon)
                if d <= NAME_SEARCH_M and (best is None or (-fit, 0, d) < best[0]):
                    best = ((-fit, 0, d), "places", dict(row), geom)
        for name, kind, gj in con.execute(
                "SELECT name, kind, geom FROM osm_names WHERE max_lon >= ? AND min_lon <= ? AND max_lat >= ? "
                "AND min_lat <= ? AND name LIKE ?", [box[0], box[1], box[2], box[3], like]):
            fit = _name_fits(tokens, core, name)
            if fit:
                geom = shapely.geometry.shape(json.loads(gj))
                d = _metres_to(geom, lat, lon)
                if d <= NAME_SEARCH_M and (best is None or (-fit, 1, d) < best[0]):
                    best = ((-fit, 1, d), "osm", {"name": name, "kind": kind}, geom)
    if best and best[1] == "places":
        row = best[2]
        return dict(row, given=given, match="places", off_m=round(best[0][2]), pts=None)
    if best:
        g = best[3]
        near = shapely.ops.nearest_points(g, shapely.geometry.Point(lon, lat))[0]
        return {"id": None, "name": best[2]["name"], "category": None, "subcategory": best[2]["kind"],
                "lat": near.y, "lon": near.x, "opening_hours": None, "hours_source": None, "given": given,
                "match": "osm", "off_m": round(best[0][2]), "pts": _outline_points(g)}
    return {"id": None, "name": st.get("name"), "category": None, "subcategory": None, "lat": lat, "lon": lon,
            "opening_hours": None, "hours_source": None, "given": given, "match": "none", "off_m": None,
            "pts": None}


def _metres_to(geom, lat, lon):
    """Metres from (lat, lon) to the nearest point of a lon/lat geometry (0 inside an area)."""
    p = shapely.geometry.Point(lon, lat)
    if geom.covers(p):
        return 0.0
    q = shapely.ops.nearest_points(geom, p)[0]
    return metres((lat, lon), (q.y, q.x))


def _outline_points(geom, cap=400):
    """(lat, lon) points along a feature's outline or line, for its distance from a route."""
    xy = shapely.get_coordinates(geom.boundary if geom.geom_type.endswith("Polygon") else geom)
    step = max(1, len(xy) // cap)
    return [(y, x) for x, y in xy[::step]]


def metres(a, b):
    """Distance between two (lat, lon) points, flat-earth (fine within a city)."""
    dy = (a[0] - b[0]) * 111_320
    dx = (a[1] - b[1]) * 111_320 * math.cos(math.radians(a[0]))
    return math.hypot(dx, dy)
