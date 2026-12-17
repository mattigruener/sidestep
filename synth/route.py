"""Routing for synthetic journeys inside Cambridge.

Streets: the city's street centrelines (data/raw/vector/street_centerlines),
joined where their end points meet (to 0.5 m). The data's FromNode/ToNode
ids are not used: some ids are shared by segment ends kilometres apart, which
made the router jump between unconnected streets. Walking and cycling use every segment
both ways; driving respects one-way segments (Direction 1 / -1). A point
joins the network at the nearest node (a short straight connector).

Transit: MBTA patterns for an ordinary weekday (gtfs.py), riding only inside
Cambridge (the boundary rule). The best option of at most one transfer, by
generalised time: walking to and from stops along
the streets at 4.8 km/h, half the headway (capped at 10 min) waiting, riding
at 25 km/h on rapid transit and 13 km/h on buses, and 5 min per transfer.
"""
import heapq
import json

import numpy as np
import pandas as pd

from common import OUT, RAW, latlon, xy

_CITY = None


def inside_city(lat, lon, tol_m=30):
    """Inside Cambridge, or within tol_m of it (rides along the city line)."""
    from common import in_cambridge
    lat, lon = np.asarray(lat), np.asarray(lon)
    ok = in_cambridge(lat, lon)
    if tol_m and not ok.all():
        x, y = xy(lat, lon)
        for dx, dy in ((tol_m, 0), (-tol_m, 0), (0, tol_m), (0, -tol_m)):
            la, lo = latlon(x + dx, y + dy)
            ok |= in_cambridge(la, lo)
    return ok

WALK_KMH, ACCESS_M, TRANSFER_M = 4.8, 900, 250
RIDE_KMH = {0: 25, 1: 25, 2: 40, 3: 13, 4: 15}


def node_xy_of(streets, n):
    return n[0] / 2, n[1] / 2


class Streets:
    def __init__(self):
        f = json.load(open(RAW / "vector/street_centerlines.geojson"))["features"]
        self.adj = {"walk": {}, "car": {}}
        self.geom = {}
        node_xy = {}
        for e, g in enumerate(f):
            pr, geo = g["properties"], g["geometry"]
            if not geo or geo["type"] != "LineString":
                continue
            c = np.asarray(geo["coordinates"])[:, :2]
            x, y = xy(c[:, 1], c[:, 0])
            length = float(np.hypot(np.diff(x), np.diff(y)).sum())
            a, b = (round(x[0] * 2), round(y[0] * 2)), (round(x[-1] * 2), round(y[-1] * 2))  # 0.5 m grid
            if a == b:
                continue
            node_xy.setdefault(a, (x[0], y[0]))
            node_xy.setdefault(b, (x[-1], y[-1]))
            self.geom[(a, b)] = c[:, ::-1]           # lat, lon
            self.geom[(b, a)] = c[::-1, ::-1]
            for net in ("walk", "car"):
                d = str(pr.get("Direction", "0") or "0")
                fwd = net == "walk" or d in ("0", "1")
                back = net == "walk" or d in ("0", "-1")
                if fwd:
                    self.adj[net].setdefault(a, []).append((b, length))
                if back:
                    self.adj[net].setdefault(b, []).append((a, length))
        self.nodes = list(node_xy)
        self.nx = np.array([node_xy[n][0] for n in self.nodes])
        self.ny = np.array([node_xy[n][1] for n in self.nodes])

    def nearest(self, lat, lon, net="walk"):
        x, y = xy(lat, lon)
        d = np.hypot(self.nx - x, self.ny - y)
        if net == "car":  # a node a car can leave and reach
            d = np.where([n in self.adj["car"] for n in self.nodes], d, np.inf)
        i = int(np.argmin(d))
        return self.nodes[i], float(d[i])

    def path(self, a_ll, b_ll, net="walk"):
        """Street path between two (lat, lon) points: (list of [lat, lon], metres)."""
        a, da = self.nearest(*a_ll, net)
        b, db = self.nearest(*b_ll, net)
        dist, prev, pq = {a: 0.0}, {}, [(0.0, a)]
        adj = self.adj[net]
        while pq:
            d, u = heapq.heappop(pq)
            if u == b:
                break
            if d > dist.get(u, np.inf):
                continue
            for v, w in adj.get(u, ()):
                nd = d + w
                if nd < dist.get(v, np.inf):
                    dist[v], prev[v] = nd, u
                    heapq.heappush(pq, (nd, v))
        if b not in dist:
            return [list(a_ll), list(b_ll)], float(np.hypot(*np.subtract(xy(*a_ll), xy(*b_ll))))
        seq = [b]
        while seq[-1] != a:
            seq.append(prev[seq[-1]])
        seq = seq[::-1]
        pts = [list(a_ll)]
        if len(seq) == 1:  # both ends join the network at the same corner
            pts.append(list(latlon(*node_xy_of(self, a))))
        for u, v in zip(seq, seq[1:]):
            pts.extend(self.geom[(u, v)].tolist())
        pts.append(list(b_ll))
        return pts, dist[b] + da + db


class Transit:
    def __init__(self, inside_only=True):
        """inside_only: a ride may not leave Cambridge (every shape point between
        boarding and alighting inside the city line, 30 m tolerance)."""
        s = pd.read_csv(OUT / "gtfs_stops.csv", dtype={"stop_id": str}).set_index("stop_id")
        self.inside_only = inside_only
        self.pats = []
        for p in json.load(open(OUT / "gtfs_patterns.json")):
            ids = [i for i in p["stops"] if i in s.index]
            if len(ids) < 2 or not p["shape"]:
                continue
            lat, lon = s.loc[ids, "stop_lat"].to_numpy(), s.loc[ids, "stop_lon"].to_numpy()
            x, y = xy(lat, lon)
            sh = np.asarray(p["shape"])
            sx, sy = xy(sh[:, 0], sh[:, 1])
            cum = np.concatenate([[0], np.cumsum(np.hypot(np.diff(sx), np.diff(sy)))])
            vi = np.array([int(np.argmin(np.hypot(sx - a, sy - b))) for a, b in zip(x, y)])
            vi = np.maximum.accumulate(vi)  # keep the order along the shape
            wait = min(10.0, (p["headway_min"] or 20) / 2)
            out = ~inside_city(sh[:, 0], sh[:, 1])
            if out.all():
                continue
            self.pats.append({**p, "ids": ids, "lat": lat, "lon": lon, "x": x, "y": y, "sh": sh, "cum": cum, "vi": vi,
                              "wait": wait, "kmh": RIDE_KMH.get(p["type"], 15),
                              "out_cum": np.concatenate([[0], np.cumsum(out)])})
        self.cache = {}

    def allowed(self, p, i, j):
        return not self.inside_only or p["out_cum"][p["vi"][j] + 1] - p["out_cum"][p["vi"][i]] == 0

    def ride_min(self, p, i, j):
        return (p["cum"][p["vi"][j]] - p["cum"][p["vi"][i]]) / 1000 / p["kmh"] * 60

    def near(self, x, y, radius):
        out = []
        for k, p in enumerate(self.pats):
            d = np.hypot(p["x"] - x, p["y"] - y)
            for i in np.flatnonzero(d < radius):
                out.append((k, int(i), float(d[i])))
        return out

    def viable(self, a_ll, b_ll):
        """A transit itinerary (inside Cambridge) that beats walking the trip, or None."""
        key = (round(a_ll[0], 4), round(a_ll[1], 4), round(b_ll[0], 4), round(b_ll[1], 4))
        if key not in self.cache:
            legs, cost = self.best(a_ll, b_ll)
            walk_min = np.hypot(*np.subtract(xy(*a_ll), xy(*b_ll))) * 1.3 / 1000 / WALK_KMH * 60
            self.cache[key] = legs if legs is not None and cost < walk_min else None
        return self.cache[key]

    def best(self, a_ll, b_ll):
        """Cheapest itinerary: list of legs (pattern, board idx, alight idx), or None."""
        ax, ay = xy(*a_ll)
        bx, by = xy(*b_ll)
        walk = lambda m: m * 1.3 / 1000 / WALK_KMH * 60
        A, B = self.near(ax, ay, ACCESS_M), self.near(bx, by, ACCESS_M)
        Bset = {}
        for k, j, d in B:
            Bset.setdefault(k, []).append((j, d))
        best = (np.inf, None)
        for k, i, da in A:   # direct
            for j, db in Bset.get(k, ()):
                if j > i and self.allowed(self.pats[k], i, j):
                    p = self.pats[k]
                    c = walk(da) + p["wait"] + self.ride_min(p, i, j) + walk(db)
                    if c < best[0]:
                        best = (c, [(k, i, j)])
        if best[1] is None:  # one transfer
            for k, i, da in A:
                p = self.pats[k]
                for t in range(i + 1, len(p["ids"])):
                    if not self.allowed(p, i, t):
                        break
                    c1 = walk(da) + p["wait"] + self.ride_min(p, i, t)
                    if c1 >= best[0]:
                        break
                    for k2, i2, dt in self.near(p["x"][t], p["y"][t], TRANSFER_M):
                        if k2 == k or k2 not in Bset:
                            continue
                        q = self.pats[k2]
                        for j, db in Bset[k2]:
                            if j > i2 and self.allowed(q, i2, j):
                                c = c1 + walk(dt) + 5 + q["wait"] + self.ride_min(q, i2, j) + walk(db)
                                if c < best[0]:
                                    best = (c, [(k, i, t), (k2, i2, j)])
        return best[1], best[0]

    def segment(self, k, i, j):
        p = self.pats[k]
        return p["sh"][p["vi"][i]:p["vi"][j] + 1].tolist(), (p["lat"][i], p["lon"][i]), (p["lat"][j], p["lon"][j]), p


def route_journey(streets, transit, a_ll, b_ll, mode):
    """Segments [(mode, route name, color, [[lat, lon], ...], metres)] for one journey."""
    if mode in ("walk", "bike", "car"):
        pts, m = streets.path(a_ll, b_ll, "car" if mode == "car" else "walk")
        return [(mode, "", "", pts, m)], False
    legs = transit.viable(a_ll, b_ll)
    if legs is None:  # no transit inside Cambridge that beats walking: walk it, and say so
        pts, m = streets.path(a_ll, b_ll)
        return [("walk", "no transit option", "", pts, m)], True
    segs, here = [], a_ll
    for k, i, j in legs:
        line, s_on, s_off, p = transit.segment(k, i, j)
        pts, m = streets.path(here, s_on)
        segs.append(("walk", "", "", pts, m))
        kind = {0: "light rail", 1: "subway", 2: "commuter rail", 3: "bus", 4: "ferry"}.get(p["type"], "transit")
        segs.append((kind, p["name"], p["color"], line, float(p["cum"][p["vi"][j]] - p["cum"][p["vi"][i]])))
        here = s_off
    pts, m = streets.path(here, b_ll)
    segs.append(("walk", "", "", pts, m))
    return segs, False
