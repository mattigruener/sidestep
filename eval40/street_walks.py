"""Redraw walking legs along the city's street centre lines.

The routers' own walking lines (R5 and Google) cut through back lots and wander between
sidewalks. For the map we want the clearest picture of the journey: each walk leaves the
door straight to the nearest street, follows street centre lines, and arrives straight
from the nearest street to its stop or door.

How: every street centre line (Cambridge GIS) is a two-way edge. A walk's start and end
are each attached to the closest point on the closest street (a short, square-on
connector), and the shortest street path between those two points is used.
"""
import heapq
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from paths import RAW  # noqa: E402

STREETS = RAW / "vector/street_centerlines.geojson"
KX, KY = 111_320 * 0.7385, 110_540
CELL = 60  # metres, spatial index


def _xy(p):
    return p[1] * KX, p[0] * KY


class StreetNet:
    def __init__(self):
        self.edges = []          # [{"pts": [[lat, lon]...], "cum": [m...], "a": node, "b": node}]
        self.adj = {}            # node -> [(edge index, other node, length)]
        self.grid = {}           # cell -> [(edge index, segment index)]
        for f in json.load(open(STREETS))["features"]:
            g = f["geometry"]
            if not g:
                continue
            parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"] if g["type"] == "MultiLineString" else []
            for part in parts:
                pts = [[c[1], c[0]] for c in part]
                if len(pts) < 2:
                    continue
                cum = [0.0]
                for p, q in zip(pts, pts[1:]):
                    (x1, y1), (x2, y2) = _xy(p), _xy(q)
                    cum.append(cum[-1] + ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5)
                if cum[-1] < 0.5:
                    continue
                a = tuple(round(v * 2) for v in _xy(pts[0]))   # ends joined on a 0.5 m grid
                b = tuple(round(v * 2) for v in _xy(pts[-1]))
                e = len(self.edges)
                self.edges.append({"pts": pts, "cum": cum, "a": a, "b": b})
                self.adj.setdefault(a, []).append((e, b, cum[-1]))
                self.adj.setdefault(b, []).append((e, a, cum[-1]))
                for i, (p, q) in enumerate(zip(pts, pts[1:])):
                    (x1, y1), (x2, y2) = _xy(p), _xy(q)
                    for cx in range(int(min(x1, x2) // CELL), int(max(x1, x2) // CELL) + 1):
                        for cy in range(int(min(y1, y2) // CELL), int(max(y1, y2) // CELL) + 1):
                            self.grid.setdefault((cx, cy), []).append((e, i))

    def snap(self, p):
        """Closest point on any street: (edge, distance along it in m, point, distance away in m)."""
        px, py = _xy(p)
        cx, cy = int(px // CELL), int(py // CELL)
        best = None
        for r in range(0, 6):
            for i in range(-r, r + 1):
                for j in range(-r, r + 1):
                    if max(abs(i), abs(j)) != r:
                        continue
                    for e, k in self.grid.get((cx + i, cy + j), ()):
                        ed = self.edges[e]
                        (x1, y1), (x2, y2) = _xy(ed["pts"][k]), _xy(ed["pts"][k + 1])
                        dx, dy = x2 - x1, y2 - y1
                        L2 = dx * dx + dy * dy or 1e-9
                        t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
                        qx, qy = x1 + t * dx, y1 + t * dy
                        d = ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5
                        if best is None or d < best[3]:
                            along = ed["cum"][k] + t * (ed["cum"][k + 1] - ed["cum"][k])
                            best = (e, along, [qy / KY, qx / KX], d)
            if best and best[3] < (r + 0.5) * CELL:
                return best
        return best

    def piece(self, e, s0, s1):
        """Points along edge e from s0 to s1 metres (either direction)."""
        ed = self.edges[e]
        pts, cum = ed["pts"], ed["cum"]

        def at(s):
            for k in range(len(cum) - 1):
                if cum[k + 1] >= s:
                    t = (s - cum[k]) / ((cum[k + 1] - cum[k]) or 1)
                    return [pts[k][0] + (pts[k + 1][0] - pts[k][0]) * t, pts[k][1] + (pts[k + 1][1] - pts[k][1]) * t]
            return pts[-1]
        lo, hi = sorted((s0, s1))
        mid = [pts[k] for k in range(len(cum)) if lo < cum[k] < hi]
        out = [at(lo)] + mid + [at(hi)]
        return out if s0 <= s1 else out[::-1]

    def route(self, a, b):
        """Street path from point a to point b, as [[lat, lon]...], or None."""
        sa, sb = self.snap(a), self.snap(b)
        if not sa or not sb:
            return None
        ea, pa_s, pa, _ = sa
        eb, pb_s, pb, _ = sb
        A, B = self.edges[ea], self.edges[eb]
        if ea == eb:
            return [a] + self.piece(ea, pa_s, pb_s) + [b]
        # Dijkstra from the two ends of a's street to the two ends of b's street
        dist, prev = {}, {}
        pq = []
        for node, cost in ((A["a"], pa_s), (A["b"], A["cum"][-1] - pa_s)):
            if cost < dist.get(node, 1e18):
                dist[node], prev[node] = cost, None
                heapq.heappush(pq, (cost, node))
        goal = {B["a"]: pb_s, B["b"]: B["cum"][-1] - pb_s}
        best_end, best_cost = None, 1e18
        while pq:
            d, u = heapq.heappop(pq)
            if d > dist.get(u, 1e18) or d >= best_cost:
                continue
            if u in goal and d + goal[u] < best_cost:
                best_end, best_cost = u, d + goal[u]
            for e, v, w in self.adj.get(u, ()):
                if d + w < dist.get(v, 1e18):
                    dist[v], prev[v] = d + w, (u, e)
                    heapq.heappush(pq, (d + w, v))
        if best_end is None:
            return None
        chain, u = [], best_end
        while prev[u] is not None:
            pu, e = prev[u]
            chain.append((pu, e, u))
            u = pu
        chain.reverse()
        start_node = u
        out = [a] + self.piece(ea, pa_s, 0 if start_node == A["a"] else A["cum"][-1])
        for pu, e, v in chain:
            ed = self.edges[e]
            seg = ed["pts"] if pu == ed["a"] else ed["pts"][::-1]
            out += seg[1:]
        out += self.piece(eb, 0 if best_end == B["a"] else B["cum"][-1], pb_s) + [b]
        return out


_NET = None


def street_walk(pts, max_ratio=2.5):
    """A walking leg redrawn on streets (same start and end). Kept as it was if very short,
    or if the street path would be much longer than the router's (e.g. a shortcut through a park)."""
    global _NET
    if len(pts) < 2:
        return pts
    def length(ps):
        return sum(((_xy(p)[0] - _xy(q)[0]) ** 2 + (_xy(p)[1] - _xy(q)[1]) ** 2) ** 0.5 for p, q in zip(ps, ps[1:]))
    if length(pts) < 25:
        return pts
    _NET = _NET or StreetNet()
    r = _NET.route(pts[0], pts[-1])
    if not r or length(r) > max_ratio * max(length(pts), 50):
        return pts
    out = [r[0]]
    for p in r[1:]:
        if ((_xy(p)[0] - _xy(out[-1])[0]) ** 2 + (_xy(p)[1] - _xy(out[-1])[1]) ** 2) ** 0.5 > 0.5:
            out.append(p)
    return [[round(p[0], 6), round(p[1], 6)] for p in out]
