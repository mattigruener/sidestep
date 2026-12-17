"""Step 7: build the two map pages from the pipeline outputs.

    python3 synth/maps.py            -> data/out/synth/maps/overview.html, people.html
    python3 synth/maps.py --r5       -> data/out/synth/maps_r5/ (routes from route_r5.py)

overview.html  the 16 3D-model tiles, LODES samples (lodes_sample.py),
               all live-and-work home->work lines, MBTA routes with bus
               numbers, and the routed synthetic weekdays (click a line)
people.html    one dot per sampled person's home; click it for their day

The page code is in maps/*.html; each __NAME__ there is replaced by the data
built below. The pages load Leaflet and Esri tiles from the web, so they
need a connection but no server: open the files directly.
"""
import csv
import io
import json
import math
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from common import MODEL3D, OUT, RAW, ROOT

HERE = Path(__file__).parent / "maps"
LODES_OUT = ROOT / "data/out/lodes"
FT = 0.3048006096012192          # US survey foot
INMAN_SP = (760000.0 + 1238.6 / FT, 2960000.0 + 411.2 / FT)  # Inman Square, State Plane feet
r5 = lambda v: round(float(v), 5)
hm = lambda m: f"{int(m // 60):02d}:{int(m % 60):02d}"


def tiles():
    from pyproj import Transformer
    t = Transformer.from_crs("EPSG:2249", "EPSG:4326", always_xy=True)
    grid = json.load(open(RAW / "tiles.json"))
    ci = MODEL3D / "data/out/city.json"  # per-tile counts for the popups, if the 3D model is built
    city = json.load(open(ci))["tiles"] if ci.exists() else {}
    out = []
    for k, (x0, y0, x1, y1) in grid.items():
        corners = [t.transform(x, y) for x, y in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]
        c = city.get(k, {})
        out.append(dict(name=k, poly=[[la, lo] for lo, la in corners], b=c.get("buildings"), tr=c.get("trees"),
                        ac=c.get("ground_acres")))
    lo, la = t.transform(*INMAN_SP)
    return dict(tiles=out, inman=[la, lo])


def transit(D):
    """Most-used shape per route and direction, for routes that touch the tile area."""
    z = zipfile.ZipFile(RAW / "transit/MBTA_GTFS.zip")
    rd = lambda n: csv.DictReader(io.TextIOWrapper(z.open(n), "utf-8-sig"))
    routes = {r["route_id"]: r for r in rd("routes.txt")}
    use = Counter((t["route_id"], t["direction_id"], t["shape_id"]) for t in rd("trips.txt") if t["shape_id"])
    best = {}
    for (r, d, s), n in use.most_common():
        best.setdefault((r, d), s)
    need, pts = set(best.values()), defaultdict(list)
    for p in rd("shapes.txt"):
        if p["shape_id"] in need:
            pts[p["shape_id"]].append((int(p["shape_pt_sequence"]), float(p["shape_pt_lat"]), float(p["shape_pt_lon"])))
    la = [q[0] for t in D["tiles"] for q in t["poly"]]
    lo = [q[1] for t in D["tiles"] for q in t["poly"]]
    inbb = lambda a, b: min(la) <= a <= max(la) and min(lo) <= b <= max(lo)
    out = []
    for (r, dr), s in best.items():
        p = [(a, b) for _, a, b in sorted(pts[s])]
        if not any(inbb(a, b) for a, b in p):
            continue
        simp = [p[0]]
        for a, b in p[1:]:
            if math.hypot((a - simp[-1][0]) * 111000, (b - simp[-1][1]) * 82000) > 15:
                simp.append((a, b))
        simp.append(p[-1])
        R = routes[r]
        kind = {0: "subway", 1: "subway", 2: "rail", 3: "bus", 4: "ferry"}.get(int(R["route_type"]), "other")
        name = (R["route_short_name"] + " " + R["route_long_name"]).strip()
        if "shuttle" in name.lower():  # temporary replacement buses
            continue
        out.append(dict(k=kind, c="#" + (R["route_color"] or "888888"), n=name, dir=dr,
                        p=[[round(a, 5), round(b, 5)] for a, b in simp], s=R["route_short_name"] or name))
    return out


def lodes():
    s = pd.read_csv(LODES_OUT / "cambridge_2024_samples.csv")
    pts = lambda df, e: df[[f"{e}_lat", f"{e}_lon"]].dropna().round(5).values.tolist()
    L, W = s[s.group == "lives_in_cambridge"], s[s.group == "works_in_cambridge"]
    P = dict(homes=pts(L, "home"), works=pts(W, "work"), resWork=pts(L[~L.work_in_cambridge], "work"),
             wrkHome=pts(W[~W.home_in_cambridge], "home"),
             both=L[L.work_in_cambridge][["home_lat", "home_lon", "work_lat", "work_lon"]].round(5).values.tolist())
    b = pd.read_csv(LODES_OUT / "cambridge_2024_live_and_work.csv", dtype={"home_block": str, "work_block": str})
    A = {"29_or_younger": 0, "30_to_54": 1, "55_or_older": 2}
    B = [[r5(r.home_lat), r5(r.home_lon), r5(r.work_lat), r5(r.work_lon), A[r.age_band]] for r in b.itertuples()]
    # the first, unrouted sample: 300 straight home -> work lines
    q = b.sample(300, random_state=0).reset_index(drop=True)
    q["km"] = (np.hypot((q.home_lat - q.work_lat) * 111320,
                        (q.home_lon - q.work_lon) * 111320 * np.cos(np.radians(42.37))) / 1000).round(2)
    Q = [[r.home_lat, r.home_lon, r.work_lat, r.work_lon, r.age_band.replace("_", " "), r.km] for r in q.itertuples()]
    return P, B, Q


def synthetic(suffix=""):
    R = json.load(open(OUT / f"sample_routes{suffix}.geojson"))["features"]
    J = pd.read_csv(OUT / f"sample_journeys{suffix}.csv")
    Pp = pd.read_csv(OUT / "sample_persons.csv")
    line = lambda f: [[r5(c[1]), r5(c[0])] for c in f["geometry"]["coordinates"]]
    # overview layer
    itin = {}
    for pid, g in J.groupby("pid"):
        pr = Pp[Pp.pid == pid].iloc[0]
        head = (f"<b>Person {pid}</b>: age {pr.age_band.replace('_', ' ')}, children {pr.kids}, "
                f"vehicles {pr.veh}, commutes by {pr['mode']}<br>")
        itin[int(pid)] = head + "<br>".join(
            f"{hm(r.depart_min)}–{hm(r.arrive_min)} {r.purpose_from} → <b>{r.purpose_to}</b> ({r.segments}, {r.km:.1f} km)"
            for r in g.itertuples())
    SY = dict(
        segs=[[f["properties"][k] for k in ("pid", "seq", "segment_mode", "route", "color")] + [line(f)] for f in R],
        itin=itin,
        stops=[[int(r.pid), r5(r.to_lat), r5(r.to_lon), r.purpose_to, hm(r.arrive_min)]
               for r in J.itertuples() if r.purpose_to not in ("home", "work")],
        anch=[[int(r.pid), r5(r.home_lat), r5(r.home_lon), r5(r.work_lat), r5(r.work_lon)] for r in Pp.itertuples()])
    # people view
    people = {}
    for r in Pp.itertuples():
        people[int(r.pid)] = {
            "home": [r5(r.home_lat), r5(r.home_lon)], "work": [r5(r.work_lat), r5(r.work_lon)],
            "info": f"age {r.age_band.replace('_', ' ')} · children: {r.kids} · vehicles: {r.veh} · commutes by {r.mode}",
            "segs": [], "stops": [], "trips": []}
    for f in R:
        q = f["properties"]
        people[q["pid"]]["segs"].append([q["segment_mode"], q["route"], q["color"], line(f)])
    for r in J.itertuples():
        pp = people[int(r.pid)]
        pp["trips"].append([hm(r.depart_min), hm(r.arrive_min), r.purpose_from, r.purpose_to, r.segments, round(r.km, 1)])
        if r.purpose_to not in ("home", "work"):
            pp["stops"].append([r5(r.to_lat), r5(r.to_lon), r.purpose_to, hm(r.arrive_min)])
    city = [f["geometry"] for f in json.load(open(RAW / "vector/city_boundary.geojson"))["features"]]
    return SY, people, city


def build(suffix=""):
    D = tiles()
    P, B, Q = lodes()
    SY, PEOPLE, CITY = synthetic(suffix)
    return {"overview.html": dict(D=D, T=transit(D), P=P, B=B, Q=Q, SY=SY),
            "people.html": dict(PEOPLE=PEOPLE, CITY=CITY)}


def main():
    r5 = "--r5" in sys.argv[1:]
    out = OUT / ("maps_r5" if r5 else "maps")
    out.mkdir(exist_ok=True)
    for page, blobs in build("_r5" if r5 else "").items():
        html = (HERE / page).read_text()
        for name, data in blobs.items():
            assert html.count(f"__{name}__") == 1, (page, name)
            html = html.replace(f"__{name}__", json.dumps(data, separators=(",", ":"), ensure_ascii=False))
        (out / page).write_text(html)
        print("wrote", out / page)


if __name__ == "__main__":
    main()
