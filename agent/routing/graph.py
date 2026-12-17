"""The walking graph: the road-score segments (data/out/scores/segments.geojson) joined into a network.

1. Segment ends within SNAP_M (2 m) of each other become one node.
2. A node within SNAP_M of the inside of another segment splits that segment there (the segment id
   stays on both pieces); near that segment's end, it gets a short connector to the end instead.
3. A dangling end (one segment end, nothing else) gets a connector to the nearest point of another
   segment within CONNECT_M (15 m), not counting segments that share a node with its own.
4. OpenStreetMap's street crossings (footway=crossing ways) join the network as connectors: the
   city's sidewalk layer leaves out some crosswalks (Main St at Kendall, for one). Each end joins the
   nearest segment within CONNECT_M; a crossing whose ends join the same segment is skipped.
5. Points join the largest connected component only (the islands are counted in `stats`).

Edges are (u, v, segment index or -1 for a connector, t0, t1): a route is a list of pieces
(segment, from metre, to metre), so it can be scored with partial lengths.
Cached in data/out/routing/walk_graph.pkl, rebuilt when segments.geojson changes.
"""
from __future__ import annotations

import json
import pickle
from pathlib import Path

import numpy as np
import shapely
from pyproj import Transformer
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree

REPO = Path(__file__).resolve().parents[2]
SEGMENTS = REPO / "data/out/scores/segments.geojson"
PICKLE = REPO / "data/out/routing/walk_graph.pkl"
OSM = REPO / "data/raw/osm/cambridge.osm.pbf"
SNAP_M, CONNECT_M = 2.0, 15.0

_fwd = Transformer.from_crs(4326, 26986, always_xy=True)   # same projection as scores/common.py
_inv = Transformer.from_crs(26986, 4326, always_xy=True)


def to_xy(lat, lon):
    return _fwd.transform(lon, lat)


def to_latlon(x, y):
    lon, lat = _inv.transform(x, y)
    return lat, lon


def crossings():
    """OSM footway=crossing ways (projected lines); none if the OSM extract isn't there."""
    if not OSM.exists():
        return []
    import pyogrio
    df = pyogrio.read_dataframe(OSM, layer="lines", columns=["highway", "other_tags"])
    df = df[(df.highway == "footway") & df.other_tags.fillna("").str.contains('"footway"=>"crossing"')]
    return [shapely.LineString(np.column_stack(to_xy(*np.asarray(g.coords)[:, 1::-1].T))) for g in df.geometry]


class WalkGraph:
    @classmethod
    def load(cls) -> "WalkGraph":
        key = (SEGMENTS.stat().st_size, SEGMENTS.stat().st_mtime, SNAP_M, CONNECT_M,
               OSM.stat().st_mtime if OSM.exists() else None)
        if PICKLE.exists():
            g = pickle.loads(PICKLE.read_bytes())
            if g.key == key:
                return g
        g = cls()
        g.build()
        g.key = key
        PICKLE.parent.mkdir(parents=True, exist_ok=True)
        PICKLE.write_bytes(pickle.dumps(g))
        g.__setstate__(g.__getstate__())
        return g

    def build(self):
        feats = json.loads(SEGMENTS.read_text())["features"]
        self.seg_ids = [f["properties"]["id"] for f in feats]
        src = [f["properties"]["src"] for f in feats]
        self.lines = np.array([shapely.LineString(np.column_stack(to_xy(*np.array(f["geometry"]["coordinates"])[:, 1::-1].T)))
                               for f in feats])
        self.seg_len = shapely.length(self.lines)
        n = len(self.lines)

        # 1. ends within SNAP_M -> one node
        ends = shapely.get_coordinates(np.column_stack([shapely.get_point(self.lines, 0), shapely.get_point(self.lines, -1)]).ravel())
        pairs = cKDTree(ends).query_pairs(SNAP_M, output_type="ndarray")
        _, lab = connected_components(coo_matrix((np.ones(len(pairs)), pairs.T), shape=(2 * n, 2 * n)), directed=False)
        nodes = np.zeros((lab.max() + 1, 2))
        np.add.at(nodes, lab, ends)
        nodes /= np.bincount(lab)[:, None]
        self.nodes = list(map(tuple, nodes))
        end_node = lab.reshape(n, 2)
        splits = {s: [(0.0, end_node[s, 0]), (self.seg_len[s], end_node[s, 1])] for s in range(n)}
        conns = []
        deg = np.bincount(lab)

        def attach(p, s, t):
            """Join node p to segment s at metre t: split it, or connect to its nearer end."""
            if SNAP_M < t < self.seg_len[s] - SNAP_M:
                at = tuple(shapely.get_coordinates(self.lines[s].interpolate(t))[0])
                q = p
                if np.hypot(at[0] - self.nodes[p][0], at[1] - self.nodes[p][1]) > SNAP_M:
                    q = len(self.nodes)
                    self.nodes.append(at)
                    conns.append((p, q))
                splits[s].append((t, q))
            else:
                q = end_node[s, 0 if t <= SNAP_M else 1]
                if q != p:
                    conns.append((p, q))

        # 2. node near the inside of another segment
        tree = shapely.STRtree(self.lines)
        pts = shapely.points(nodes)
        ip, iseg = tree.query(pts, predicate="dwithin", distance=SNAP_M)
        keep = (end_node[iseg, 0] != ip) & (end_node[iseg, 1] != ip)
        ip, iseg = ip[keep], iseg[keep]
        np.add.at(deg, ip, 1)
        for p, s, t in zip(ip, iseg, shapely.line_locate_point(self.lines[iseg], pts[ip])):
            attach(p, s, t)
        n_near_end, n_split = len(conns), sum(len(v) - 2 for v in splits.values())

        # 3. dangling ends
        seg_at = {}
        for s in range(n):
            for k in end_node[s]:
                seg_at.setdefault(k, []).append(s)
        n_dangling, n_dconn = 0, {"osm_paths": 0, "sidewalk_centerlines": 0}
        for p in np.flatnonzero(deg == 1):
            n_dangling += 1
            own = seg_at[p][0]
            near = {s for k in end_node[own] for s in seg_at[k]}
            cand = [s for s in tree.query(pts[p], predicate="dwithin", distance=CONNECT_M) if s not in near]
            if cand:
                s = cand[int(np.argmin(shapely.distance(self.lines[cand], pts[p])))]
                before = len(conns)
                attach(p, s, self.lines[s].project(pts[p]))
                n_dconn[src[own]] += len(conns) > before

        # 4. OSM crossings
        n_cross = 0
        for c in crossings():
            ends = []
            for p in (shapely.get_point(c, 0), shapely.get_point(c, -1)):
                cand = tree.query(p, predicate="dwithin", distance=CONNECT_M)
                if not len(cand):
                    break
                s = cand[int(np.argmin(shapely.distance(self.lines[cand], p)))]
                ends.append((p, s))
            if len(ends) < 2 or ends[0][1] == ends[1][1]:
                continue
            nodes_c = []
            for p, s in ends:
                q = len(self.nodes)
                self.nodes.append(tuple(shapely.get_coordinates(p)[0]))
                attach(q, s, self.lines[s].project(p))
                nodes_c.append(q)
            conns.append(tuple(nodes_c))
            n_cross += 1

        # edges: segment pieces between consecutive split points, then connectors
        self.nodes = np.array(self.nodes)
        E = [(a, b, s, t0, t1) for s, sp in splits.items() for (t0, a), (t1, b) in zip(sorted(sp), sorted(sp)[1:])]
        E += [(a, b, -1, 0.0, float(np.hypot(*(self.nodes[a] - self.nodes[b])))) for a, b in conns]
        # one edge per node pair (the shortest; parallel edges are rare), no loops
        best = {}
        for k in sorted(E, key=lambda r: r[4] - r[3]):
            if k[0] != k[1]:
                best.setdefault((min(k[0], k[1]), max(k[0], k[1])), k)
        n_parallel = len(E) - len(best)
        E = np.array(list(best.values()))
        self.eu, self.ev, self.eseg = E[:, 0].astype(int), E[:, 1].astype(int), E[:, 2].astype(int)
        self.et0, self.et1 = E[:, 3], E[:, 4]
        self.elen = self.et1 - self.et0

        # components
        N = len(self.nodes)
        nc0, _ = connected_components(coo_matrix((np.ones(n), end_node.T), shape=(N, N)), directed=False)
        nc, comp = connected_components(coo_matrix((np.ones(len(E)), (self.eu, self.ev)), shape=(N, N)), directed=False)
        size = np.bincount(comp[self.eu], weights=self.elen, minlength=nc)
        main = np.argmax(size)
        self.seg_in_main = np.zeros(n, bool)
        self.seg_in_main[self.eseg[(self.eseg >= 0) & (comp[self.eu] == main)]] = True
        self.stats = {
            "segments": n, "km": round(self.seg_len.sum() / 1000, 1), "nodes": N, "edges": len(E), "parallel_or_loop_edges_dropped": n_parallel,
            "mid_segment_splits": n_split, "connectors_near_ends": n_near_end,
            "dangling_ends": n_dangling, "dangling_connected": n_dconn, "osm_crossings": n_cross,
            "components_ends_only": nc0, "components_final": nc,
            "main_share_of_km": round(float(size[main] / size.sum()), 4),
            "segments_outside_main": int((~self.seg_in_main).sum()),
        }

    # ------------------------------------------------------------------ queries
    def __setstate__(self, d):
        self.__dict__.update(d)
        self.main_segs = np.flatnonzero(self.seg_in_main)
        self.tree = shapely.STRtree(self.lines[self.main_segs])
        self.seg_index = {s: i for i, s in enumerate(self.seg_ids)}
        self.pair = {(min(a, b), max(a, b)): k for k, (a, b) in enumerate(zip(self.eu, self.ev))}
        self.seg_edges = {}
        for e in np.argsort(self.et0, kind="stable"):
            if self.eseg[e] >= 0:
                self.seg_edges.setdefault(self.eseg[e], []).append(e)

    def __getstate__(self):
        return {k: v for k, v in self.__dict__.items() if k not in ("main_segs", "tree", "seg_index", "seg_edges", "pair")}

    def snap(self, pt) -> dict:
        """A (lat, lon) point joined to the nearest segment of the main component."""
        x, y = to_xy(*pt)
        p = shapely.Point(x, y)
        s = self.main_segs[self.tree.nearest(p)]
        t = self.lines[s].project(p)
        e = next((e for e in self.seg_edges[s] if self.et1[e] >= t), self.seg_edges[s][-1])
        on = shapely.get_coordinates(self.lines[s].interpolate(t))[0]
        return {"pt": pt, "xy": (x, y), "on": tuple(on), "off_m": float(np.hypot(x - on[0], y - on[1])), "seg": s, "t": t, "edge": e}

    def search(self, src: dict, cost: np.ndarray):
        """Dijkstra from a snapped point over per-edge costs. Node N is the point itself."""
        N, e = len(self.nodes), src["edge"]
        f = cost[e] / max(self.elen[e], 1e-9)
        m = csr_matrix((np.r_[np.maximum(cost, 1e-6), max((src["t"] - self.et0[e]) * f, 1e-6), max((self.et1[e] - src["t"]) * f, 1e-6)],
                        (np.r_[self.eu, N, N], np.r_[self.ev, self.eu[e], self.ev[e]])), shape=(N + 1, N + 1))
        dist, pred = dijkstra(m, directed=False, indices=N, return_predecessors=True)
        return {"src": src, "dist": dist, "pred": pred, "cost": cost}

    def path(self, tr: dict, dst: dict):
        """(cost, pieces) from the search's point to dst; a piece is (seg, t_from, t_to) or (-1, a, b) for a connector."""
        src, dist, cost = tr["src"], tr["dist"], tr["cost"]
        e = dst["edge"]
        f = cost[e] / max(self.elen[e], 1e-9)
        opts = [(dist[self.eu[e]] + (dst["t"] - self.et0[e]) * f, self.eu[e]), (dist[self.ev[e]] + (self.et1[e] - dst["t"]) * f, self.ev[e])]
        if src["edge"] == e:
            opts.append((abs(dst["t"] - src["t"]) * f, None))
        c, end = min(opts, key=lambda o: o[0])
        if end is None:
            return c, [(src["seg"], src["t"], dst["t"])]
        chain = [end]
        while chain[-1] != len(self.nodes):
            chain.append(tr["pred"][chain[-1]])
        chain = chain[::-1][1:]
        se = src["edge"]
        pieces = [(src["seg"], src["t"], self.et0[se] if chain[0] == self.eu[se] else self.et1[se])]
        for a, b in zip(chain, chain[1:]):
            k = self.pair[(min(a, b), max(a, b))]
            if self.eseg[k] < 0:
                pieces.append((-1, a, b))
            else:
                pieces.append((self.eseg[k],) + ((self.et0[k], self.et1[k]) if self.eu[k] == a else (self.et1[k], self.et0[k])))
        pieces.append((dst["seg"], self.et0[e] if end == self.eu[e] else self.et1[e], dst["t"]))
        return c, pieces
