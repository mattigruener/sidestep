"""Read API over data/out/city.sqlite for the agent's tools. Plain functions, JSON-ready results.

Distances are in metres on a flat local projection (good to well under 1% across Cambridge).
"""
import json
import math
import re
import sqlite3
import sys
import threading
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import shape

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hours import is_open  # noqa: E402

DB = Path(__file__).resolve().parents[2] / "data/out/city.sqlite"
M_LAT = 111_195.0                                   # metres per degree of latitude
M_LON = M_LAT * math.cos(math.radians(42.375))      # metres per degree of longitude in Cambridge
STRENGTH = {"strong": 0, "moderate": 1, "mixed": 2, "weak": 3}


class _PerThread:
    """A read-only connection per thread, used like one sqlite3 connection. The agent runs a step's tool
    calls in parallel threads; sharing one connection between them mixes up or breaks their queries."""

    def __init__(self, path):
        self.path, self.local = path, threading.local()

    def _con(self):
        con = getattr(self.local, "con", None)
        if con is None:
            con = self.local.con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
        return con

    def __getattr__(self, name):
        return getattr(self._con(), name)


def connect(path=None):
    return _PerThread(path or DB)


def _xy(lon, lat):
    """lon/lat (scalars or arrays) -> local metres."""
    return np.asarray(lon) * M_LON, np.asarray(lat) * M_LAT


def _box(lat, lon, r):
    return lon - r / M_LON, lon + r / M_LON, lat - r / M_LAT, lat + r / M_LAT


def _line_dist(coords, px, py):
    """Distance from points (px, py arrays) to a polyline [[lon, lat], ...] in metres."""
    x, y = _xy(*np.array(coords).T)
    ax, ay, bx, by = x[:-1], y[:-1], x[1:], y[1:]
    px, py = np.atleast_1d(px)[:, None], np.atleast_1d(py)[:, None]
    dx, dy = bx - ax, by - ay
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / np.maximum(dx * dx + dy * dy, 1e-9), 0, 1)
    return np.hypot(ax + t * dx - px, ay + t * dy - py).min(axis=1)


def _metres(geom):
    return shapely.transform(geom, lambda c: np.column_stack(_xy(c[:, 0], c[:, 1])))


def _ids(values):
    return json.dumps(list(values))


# ---------------------------------------------------------------- scores and segments

def list_scores(con):
    rows = con.execute("SELECT id, label, kind, unit, high_means, applies, caveat, ends "
                       "FROM scores_meta ORDER BY rowid").fetchall()
    return [{**dict(r), "ends": json.loads(r["ends"] or "null")} for r in rows]


def seg_scores(con, seg_ids, score_ids=None):
    """{seg_id: {score_id: v}} for static scores, {score_id: [v per period]} for time-of-day ones."""
    sql = ("SELECT s.seg_id, s.score_id, s.period, s.v FROM segment_scores s LEFT JOIN periods p ON p.id = s.period "
           "WHERE s.seg_id IN (SELECT value FROM json_each(?)) AND s.period != 'extra'")
    args = [_ids(seg_ids)]
    if score_ids:
        sql += " AND s.score_id IN (SELECT value FROM json_each(?))"
        args.append(_ids(score_ids))
    out = {}
    for seg, score, period, v in con.execute(sql + " ORDER BY s.seg_id, s.score_id, p.ord", args):
        d = out.setdefault(seg, {})
        if period == "all":
            d[score] = v
        else:
            d.setdefault(score, []).append(v)
    return out


def segments_near(con, lat, lon, radius_m):
    rows = con.execute("SELECT s.id, s.kind, s.coords FROM segments_rtree r JOIN segments s ON s.rid = r.rid "
                       "WHERE r.max_lon >= ? AND r.min_lon <= ? AND r.max_lat >= ? AND r.min_lat <= ?",
                       _box(lat, lon, radius_m)).fetchall()
    px, py = _xy(lon, lat)
    out = [{"id": r["id"], "dist_m": round(float(_line_dist(json.loads(r["coords"]), px, py)[0]), 1),
            "kind": r["kind"]} for r in rows]
    return sorted([o for o in out if o["dist_m"] <= radius_m], key=lambda o: o["dist_m"])


# ---------------------------------------------------------------- places

def find_places(con, category=None, text=None, near=None, radius_m=500, seg_ids=None, buffer_m=50,
                open_at=None, limit=20):
    """Places by category ("food" or "food:cafe"), name text, distance from near=(lat, lon) or along a
    route (seg_ids: within buffer_m of any of them), optionally open at open_at=(weekday 0-6, minute).
    Areas (parks, gardens, ...) are measured to their outline and list their entrances."""
    where, args = [], []
    if category:
        cat, _, sub = category.partition(":")
        where.append("p.category = ?")
        args.append(cat)
        if sub:
            where.append("p.subcategory = ?")
            args.append(sub)
    if text:
        # Names made up by places.py ("Bench, Danehy Park") don't match a name search, only their kind does.
        where.append("((p.name LIKE ? AND json_extract(p.attrs, '$.name_from') IS NULL) OR p.subcategory LIKE ?)")
        args += [f"%{text}%"] * 2
    route = []
    if seg_ids:
        route = [(r["id"], json.loads(r["coords"])) for r in con.execute(
            "SELECT id, coords FROM segments WHERE id IN (SELECT value FROM json_each(?))", [_ids(seg_ids)])]
        a = np.array([p for _, c in route for p in c])
        where.append("p.rid IN (SELECT rid FROM places_rtree WHERE max_lon >= ? AND min_lon <= ? "
                     "AND max_lat >= ? AND min_lat <= ?)")
        args += [a[:, 0].min() - buffer_m / M_LON, a[:, 0].max() + buffer_m / M_LON,
                 a[:, 1].min() - buffer_m / M_LAT, a[:, 1].max() + buffer_m / M_LAT]
    elif near:
        where.append("p.rid IN (SELECT rid FROM places_rtree WHERE max_lon >= ? AND min_lon <= ? "
                     "AND max_lat >= ? AND min_lat <= ?)")
        args += _box(near[0], near[1], radius_m)
    sql = "SELECT * FROM places p" + (" WHERE " + " AND ".join(where) if where else "")
    rows = con.execute(sql + ("" if (near or route) else f" LIMIT {int(limit) * 5}"), args).fetchall()

    if route:
        tree = shapely.STRtree([shapely.LineString(np.column_stack(_xy(*np.array(c).T))) for _, c in route])
    out = []
    for r in rows:
        x, y = _xy(r["lon"], r["lat"])
        area = _metres(shape(json.loads(r["area"]))) if r["area"] else None
        res = {"id": r["id"], "name": r["name"], "category": r["category"], "subcategory": r["subcategory"],
               "lat": r["lat"], "lon": r["lon"], "dist_m": None, "hours": r["opening_hours"],
               "hours_source": r["hours_source"], "open": None}
        if route:
            i, d = tree.query_nearest(area if area is not None else shapely.Point(x, y), return_distance=True)
            if d[0] > buffer_m:
                continue
            res["dist_m"], res["seg_id"] = round(float(d[0]), 1), route[i[0]][0]
        elif near:
            qx, qy = _xy(near[1], near[0])
            d = area.distance(shapely.Point(qx, qy)) if area is not None else math.hypot(x - qx, y - qy)
            if d > radius_m:
                continue
            res["dist_m"] = round(d, 1)
        if open_at:
            res["open"] = is_open(r["opening_hours"], *open_at)
            if res["open"] is False:
                continue
        if area is not None:
            ents = con.execute("SELECT lat, lon, seg_id FROM place_entrances WHERE place_id = ?", [r["id"]])
            res["entrances"] = [dict(e) for e in ents]
            if near:
                for e in res["entrances"]:
                    e["dist_m"] = round(math.hypot(*np.subtract(_xy(e["lon"], e["lat"]), _xy(near[1], near[0]))), 1)
        attrs = json.loads(r["attrs"] or "{}")
        attrs.pop("also", None)
        if attrs:
            res["attrs"] = attrs
        out.append(res)
    out.sort(key=lambda o: (o["dist_m"] is None, o["dist_m"] or 0))
    return out[:limit]


def categories(con):
    counts = {(c, s): n for c, s, n in con.execute(
        "SELECT category, subcategory, count(*) FROM places GROUP BY category, subcategory")}
    out = []
    for r in con.execute("SELECT * FROM categories ORDER BY rowid"):
        d = dict(r)
        d["n"] = (sum(n for (c, _), n in counts.items() if c == r["category"]) if not r["subcategory"]
                  else counts.get((r["category"], r["subcategory"]), 0))
        out.append(d)
    return out


# ---------------------------------------------------------------- evidence

def outcome(con, outcome_id):
    r = con.execute("SELECT * FROM outcomes WHERE id = ?", [outcome_id]).fetchone()
    if not r:
        return None
    n = con.execute("SELECT count(*) FROM link_outcomes WHERE outcome_id = ?", [outcome_id]).fetchone()[0]
    return {**dict(r), "n_links": n}


def map_rules(rules, feature):
    """The feature_map rules that apply to a finding, from its group's rules: those whose feature_match is in the
    finding's feature, else (only if none is) the rules with an empty feature_match."""
    return [r for r in rules if r["feature_match"] and r["feature_match"] in feature] or \
           [r for r in rules if not r["feature_match"]]


def rules_direction(rules):
    """{score_id: "higher" | "lower"} from the rules' score_direction column ("noise:higher;people:lower").
    A score the rules give both ways is left out."""
    seen = {}
    for r in rules:
        for part in (r["score_direction"] or "").split(";"):
            if part:
                k, d = part.split(":")
                seen.setdefault(k, set()).add(d)
    return {k: v.pop() for k, v in seen.items() if len(v) == 1}


def directions(links):
    """Per score, which end the findings say is better for the outcome: {score_id: {"better": "higher" |
    "lower" | "mixed", "links": [ids]}}; a mixed score also lists which links say "higher" and which "lower"."""
    by = {}
    for l in links:
        for k, d in (l.get("score_direction") or {}).items():
            by.setdefault(k, {}).setdefault(d, []).append(l["id"])
    out = {}
    for k, ds in sorted(by.items(), key=lambda kv: (-sum(map(len, kv[1].values())), kv[0])):
        ids = sorted({i for v in ds.values() for i in v})
        out[k] = {"better": next(iter(ds)) if len(ds) == 1 else "mixed", "links": ids}
        if len(ds) > 1:
            out[k].update({d: sorted(ds[d]) for d in ("higher", "lower")})
    return out


def _mapping(con, group, feature):
    hits = map_rules(con.execute("SELECT * FROM feature_map WHERE grp = ?", [group]).fetchall(), feature)
    split = lambda s: [x for x in (s or "").split(";") if x]  # noqa: E731
    return {"score_ids": sorted({s for r in hits for s in split(r["score_ids"])}),
            "place_categories": sorted({c for r in hits for c in split(r["place_categories"])}),
            "direction": "; ".join(r["direction"] for r in hits if r["direction"]),
            "map_note": " ".join(r["notes"] for r in hits if r["notes"])}


def _links(con, where, args):
    rows = con.execute("SELECT l.*, p.title, p.year, p.venue FROM evidence_links l "
                       "LEFT JOIN papers p ON p.key = l.paper WHERE " + where, args).fetchall()
    out = []
    for r in rows:
        reviews = [dict(v) for v in con.execute(
            "SELECT reviewer, verdict, note FROM paper_reviews WHERE paper = ?", [r["paper"]])]
        out.append({"id": r["id"], "paper": r["paper"], "title": r["title"], "year": r["year"], "venue": r["venue"],
                    "outcome_ids": json.loads(r["outcome_ids"]), "feature": r["feature"], "group": r["grp"],
                    "group_kind": r["group_kind"], "effect": r["effect"], "dose": r["dose"],
                    "small_dose": bool(r["small_dose"]), "design": r["design"], "n": r["n"],
                    "effect_size": r["effect_size"], "strength": r["strength"], "note": r["note"],
                    "reviews": reviews, **_mapping(con, r["grp"], r["feature"]),
                    "score_direction": json.loads(r["score_direction"] or "{}")})
    return out


def evidence_for_outcome(con, outcome_id):
    """{"links": the findings linked to the outcome, strongest first; "directions": per score, which end they
    say is better (see directions())}."""
    out = _links(con, "l.id IN (SELECT link_id FROM link_outcomes WHERE outcome_id = ?)", [outcome_id])
    out.sort(key=lambda l: (STRENGTH.get(l["strength"], 9), l["id"]))
    return {"links": out, "directions": directions(out)}


def search_evidence(con, text, limit=10):
    """Keyword search (any word, ranked by BM25) over feature, group, effect, note and paper title."""
    words = re.findall(r"\w+", text.lower())
    if not words:
        return []
    ids = [r[0] for r in con.execute("SELECT link_id FROM evidence_fts WHERE evidence_fts MATCH ? "
                                     "ORDER BY bm25(evidence_fts) LIMIT ?",
                                     [" OR ".join(f'"{w}"' for w in words), limit])]
    by_id = {l["id"]: l for l in _links(con, "l.id IN (SELECT value FROM json_each(?))", [_ids(ids)])}
    return [by_id[i] for i in ids]
