"""Build map_eval40.html: the evaluation 40 on a map, with a schedule card per person.

Inputs (all local):
  eval40/sample40.csv                        the 40 (pick40.py)
  data/out/eval40/people.json                names and traits (build_people.py)
  data/out/eval40/sample_routes_r5_fixed.geojson   R5 lines with the ends fixed (fix_routes.py)
  data/out/eval40/google_swap_raw.json       Google routes for the swapped trips (google_swap.py), optional
  data/out/eval40/routes_ours.json, agent/profiles/<pid>.json   the walk and transit trips routed with
                                             agent/routing, and the day's times (agent/build_profiles.py)
  data/out/synth/sample_persons.csv, sample_journeys_r5.csv, gtfs_patterns.json
  data/raw/vector/city_boundary.geojson, street_centerlines.geojson
  data/raw/vector_extra/HYDRO_WaterBodies.geojson   the Charles, kept in colour
  eval40/scenarios40.json                    each person's matched outcome, sub-goal and scenario, optional
  data/out/scores/                           road scores (scores/README.md), optional

Usage: python3 -I eval40/build_map40.py        -> data/out/eval40/map_eval40.html
       python3 -I eval40/build_map40.py --r5   the earlier map: R5 and Google routes, the diary's times

By default walk, bike and transit trips are drawn from our own router (agent/routing, the one the detour agent
uses, on the road-score segments, so every walk of the routine can be scored), with the day's times
from the agent's profiles; car trips keep their R5 or Google route.
"""
import collections
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent))  # python3 -I leaves the script folder off the path
from paths import HERE, OUT, REPO, SYN  # noqa: E402
from street_walks import street_walk  # noqa: E402

sys.path.insert(0, str(REPO / "scores"))
from map_payload import map_payload  # noqa: E402  road scores, None until scores/ has been built

VERSION = "v23"

PURPOSE = {"work": "Work", "home": "Home", "shop": "Shopping", "meal": "Meal", "drop_off": "Drop-off / pick-up",
           "recreation": "Recreation", "exercise": "Exercise", "health": "Health visit", "work_related": "Work errand",
           "visit": "Visit", "errand": "Errand", "care": "Caregiving", "community": "Community event"}


def hm(m):
    m = int(round(float(m)))
    h, mm = divmod(m, 60)
    return f"{(h - 1) % 12 + 1}:{mm:02d}{'am' if h < 12 else 'pm'}"


def decode(poly):
    """Google encoded polyline -> [[lat, lon]]."""
    pts, i, lat, lon = [], 0, 0, 0
    while i < len(poly):
        for which in (0, 1):
            shift = result = 0
            while True:
                b = ord(poly[i]) - 63
                i += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if which == 0:
                lat += delta
            else:
                lon += delta
        pts.append([round(lat / 1e5, 5), round(lon / 1e5, 5)])
    return pts


def google_legs(resp):
    """Google route -> (legs in this page's format, total minutes). Consecutive
    steps of the same kind are merged; waiting time is the route's duration
    minus its steps' moving time, shown on the first transit leg."""
    route = resp["routes"][0]
    legs = []
    for s in route["legs"][0]["steps"]:
        secs = int(s.get("staticDuration", "0s").rstrip("s"))
        pts = decode(s["polyline"]["encodedPolyline"]) if s.get("polyline") else []
        td = s.get("transitDetails")
        if td:
            line = td["transitLine"]
            kind = "bus" if line.get("vehicle", {}).get("type") == "BUS" else "subway"
            stops = td.get("stopDetails", {})
            legs.append({"m": kind, "line": line.get("nameShort") or line.get("name", ""),
                         "color": "#FFC72C" if kind == "bus" else "#DA291C", "sec": secs, "pts": pts,
                         "board": stops.get("departureStop", {}).get("name", ""),
                         "alight": stops.get("arrivalStop", {}).get("name", ""), "nstops": td.get("stopCount")})
            continue
        m = "bike" if s.get("travelMode") == "BICYCLE" else "walk"
        if legs and legs[-1]["m"] == m:
            legs[-1]["sec"] += secs
            legs[-1]["pts"] += pts[1:] if legs[-1]["pts"] and pts else pts
        else:
            legs.append({"m": m, "line": "", "color": "", "sec": secs, "pts": pts})
    total = int(route["duration"].rstrip("s"))
    wait = max(0, total - sum(leg["sec"] for leg in legs))
    first_transit = next((leg for leg in legs if leg["m"] in ("bus", "subway")), None)
    for leg in legs:
        leg["min"] = max(1, round(leg.pop("sec") / 60))
        leg["wait"] = round(wait / 60) if leg is first_transit else 0
    return [leg for leg in legs if len(leg["pts"]) > 1], round(total / 60)


BBOX = (42.340, 42.415, -71.180, -71.050)  # Cambridge plus a margin, for the transit layers


def simplify(pts, tol_m=8):
    """Douglas-Peucker on [lat, lon] points, tolerance in metres."""
    if len(pts) < 3:
        return pts
    kx = 111_320 * 0.7385
    ky = 110_540
    a, b = pts[0], pts[-1]
    ax, ay, bx, by = a[1] * kx, a[0] * ky, b[1] * kx, b[0] * ky
    seg = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5 or 1e-9
    far, idx = 0, 0
    for i in range(1, len(pts) - 1):
        px, py = pts[i][1] * kx, pts[i][0] * ky
        d = abs((bx - ax) * (ay - py) - (ax - px) * (by - ay)) / seg
        if d > far:
            far, idx = d, i
    if far <= tol_m:
        return [a, b]
    return simplify(pts[: idx + 1], tol_m)[:-1] + simplify(pts[idx:], tol_m)


def clip(shape):
    """Runs of a shape that fall inside BBOX (one point of margin each side)."""
    inside = [BBOX[0] < la < BBOX[1] and BBOX[2] < lo < BBOX[3] for la, lo in shape]
    runs, cur = [], []
    for i, pt in enumerate(shape):
        near = inside[i] or (i > 0 and inside[i - 1]) or (i + 1 < len(shape) and inside[i + 1])
        if near:
            cur.append([round(pt[0], 5), round(pt[1], 5)])
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return [simplify(r) for r in runs if len(r) > 1]


def dense(run, step=8):
    """Points every ~step metres along a [lat, lon] run."""
    kx, ky = 111_320 * 0.7385, 110_540
    out = []
    for a, b in zip(run, run[1:]):
        d = (((b[1] - a[1]) * kx) ** 2 + ((b[0] - a[0]) * ky) ** 2) ** 0.5
        n = max(1, int(d // step))
        out += [[a[0] + (b[0] - a[0]) * t / n, a[1] + (b[1] - a[1]) * t / n] for t in range(n)]
    return out + run[-1:]


def merge_bus(routes, near_m=18):
    """One line where bus routes share a street: walk each route's points; a point
    within near_m of a line already kept is covered (its route name is added to
    that line's list) and breaks the route into separate uncovered pieces."""
    kx, ky = 111_320 * 0.7385, 110_540
    cell = near_m
    grid, pieces = {}, []      # grid: cell -> [(x, y, piece index)]

    def key(x, y):
        return int(x // cell), int(y // cell)

    def covering(x, y):
        cx, cy = key(x, y)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for px, py, k in grid.get((cx + i, cy + j), ()):
                    if (px - x) ** 2 + (py - y) ** 2 <= near_m ** 2:
                        return k
        return None

    for name, runs in routes:
        for run in runs:
            cur, cur_pts = None, []
            for la, lo in dense(run):
                x, y = lo * kx, la * ky
                k = covering(x, y)
                if k is not None and (cur is None or k != cur):
                    pieces[k]["names"].add(name)
                    if cur is not None and len(cur_pts) < 2:
                        pieces.pop()  # drop a one-point stub
                    cur, cur_pts = None, []
                    continue
                if cur is None:
                    pieces.append({"first": name, "names": {name}, "pts": []})
                    cur, cur_pts = len(pieces) - 1, pieces[-1]["pts"]
                cur_pts.append([la, lo])
                grid.setdefault(key(x, y), []).append((x, y, cur))
    out = []
    for pc in pieces:
        if len(pc["pts"]) > 1:
            out.append({"name": pc["first"], "shared": len(pc["names"]) > 1, "pts": [[round(a, 5), round(b, 5)] for a, b in simplify(pc["pts"])]})
    return out


def transit_layers():
    """Red Line and bus routes near Cambridge, one direction each, from the MBTA GTFS patterns.
    Where several bus routes share a street, it is drawn once and lists every route."""
    pats = json.load(open(SYN / "gtfs_patterns.json"))
    red, bus, seen = [], [], set()
    for p in pats:
        if p["dir"] != "0" or (p["route"], p["type"]) in seen:
            continue
        if p["route"] == "Red":
            red += clip(p["shape"])
        elif p["type"] == 3:
            runs = clip(p["shape"])
            if runs:
                bus.append((p["name"], runs))
        else:
            continue
        seen.add((p["route"], p["type"]))
    return {"red": red, "bus": merge_bus(bus)}



KXM, KYM = 111_320 * 0.7385, 110_540


def _d(a, b):
    return (((a[1] - b[1]) * KXM) ** 2 + ((a[0] - b[0]) * KYM) ** 2) ** 0.5


def load_shapes():
    """MBTA route shapes by line name ('Red Line', '69', ...), both directions."""
    shapes = collections.defaultdict(list)
    for pat in json.load(open(SYN / "gtfs_patterns.json")):
        if pat["type"] in (1, 3):
            shapes[pat["name"]].append(pat["shape"])
    return shapes


def snap_transit(leg, shapes, max_err=150):
    """Redraw a Red Line or bus leg along the MBTA's own route shape between the boarding and
    alighting points, so it follows the streets (Google's transit lines are coarse, with long
    straight jumps). Keeps the exact start and end so it still meets the walking legs."""
    a, b = leg["pts"][0], leg["pts"][-1]
    best = None
    for shape in shapes.get(leg["line"], []):
        dense = []
        for p, q in zip(shape, shape[1:]):
            n = max(1, int(_d(p, q) // 10))
            dense += [[p[0] + (q[0] - p[0]) * t / n, p[1] + (q[1] - p[1]) * t / n] for t in range(n)]
        dense.append(shape[-1])
        i0 = min(range(len(dense)), key=lambda i: _d(dense[i], a))
        i1 = min(range(len(dense)), key=lambda i: _d(dense[i], b))
        err = _d(dense[i0], a) + _d(dense[i1], b)
        if i0 < i1 and err < max_err and (best is None or err < best[0]):
            best = (err, dense[i0:i1 + 1])
    if best:
        mid = simplify(best[1], 3)
        leg["pts"] = [a] + [[round(x, 5), round(y, 5)] for x, y in mid] + [b]
        leg["snapped"] = True
    return leg


def join_legs(legs, max_gap=40):
    """Start each leg exactly where the previous one ended (they are a few metres apart)."""
    for prev, leg in zip(legs, legs[1:]):
        if prev["pts"] and leg["pts"] and _d(prev["pts"][-1], leg["pts"][0]) <= max_gap:
            leg["pts"] = [prev["pts"][-1]] + leg["pts"]
    return legs


def fade_hole(shift_m=300):
    """The area left unfaded: Cambridge's boundary, with its river edge pushed south across
    the Charles. The official line runs down the middle of the river (or along the Cambridge
    bank), so its south-facing edge between Gerry's Landing and the Museum of Science is moved
    about shift_m metres south, easing in and out over a few points. Approximate: there is no
    river outline in the data."""
    geoms = [f["geometry"] for f in json.load(open(REPO / "data/raw/vector/city_boundary.geojson"))["features"]]
    rings = [poly[0] for g in geoms for poly in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"])]
    ring = max(rings, key=len)
    pts = [[c[1], c[0]] for c in ring]

    def inside(la, lo):
        c = False
        for i in range(len(pts)):
            y1, x1 = pts[i]
            y2, x2 = pts[i - 1]
            if (y1 > la) != (y2 > la) and lo < (x2 - x1) * (la - y1) / (y2 - y1) + x1:
                c = not c
        return c

    dlat = 120 / 110_540
    south = [(-71.142 < lo < -71.066) and inside(la + dlat, lo) and not inside(la - dlat, lo) for la, lo in pts]
    n, ease = len(pts), 4
    amt = []
    for i in range(n):
        if not south[i]:
            amt.append(0.0)
            continue
        a = b = 0
        while a < ease and south[(i - a - 1) % n]:
            a += 1
        while b < ease and south[(i + b + 1) % n]:
            b += 1
        amt.append(min(1.0, (min(a, b) + 1) / (ease + 1)))
    hole = [[round(la - shift_m / 110_540 * f, 5), round(lo, 5)] for (la, lo), f in zip(pts, amt)]
    half = len(hole) // 2  # a closed ring starts and ends on the same point, so simplify each half
    return simplify(hole[: half + 1], 4)[:-1] + simplify(hole[half:], 4)


def colour_area():
    """Rings kept in full colour: Cambridge's boundary and the whole Charles River (the city's own
    water-bodies layer, which runs to the Boston bank). Everything else is shown in greyscale.
    Both rings are wound the same way so their union is filled."""
    def outer(path, pick):
        geoms = [f["geometry"] for f in json.load(open(path))["features"] if pick(f)]
        rings = [poly[0] for g in geoms for poly in ([g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"])]
        return [[c[1], c[0]] for c in max(rings, key=len)]

    def area(r):
        return sum(r[i][1] * r[(i + 1) % len(r)][0] - r[(i + 1) % len(r)][1] * r[i][0] for i in range(len(r))) / 2

    def ring_simplify(r, tol):
        half = len(r) // 2
        return simplify(r[: half + 1], tol)[:-1] + simplify(r[half:], tol)

    city = outer(REPO / "data/raw/vector/city_boundary.geojson", lambda f: True)
    river = outer(REPO / "data/raw/vector_extra/HYDRO_WaterBodies.geojson",
                  lambda f: f["properties"].get("NAME") == "Charles River")
    out = []
    for r in (city, river):
        r = ring_simplify(r, 3)
        if area(r) < 0:
            r = r[::-1]
        out.append([[round(a, 5), round(b, 5)] for a, b in r])
    return out


def our_legs(route):
    """A route of agent/routing -> legs in this page's format."""
    legs = []
    for l in route["legs"]:
        ride = l["mode"] != "walk"
        kind = "bus" if l["mode"] == "bus" else "subway" if ride else "walk"
        legs.append({"m": kind, "line": l["route_name"] or "", "color": ("#FFC72C" if kind == "bus" else "#DA291C") if ride else "",
                     "min": round(l["minutes"]), "wait": round(l["wait_min"] or 0), "pts": l["coords"],
                     **({"board": l["board_stop"], "alight": l["alight_stop"]} if ride else {})})
    return [l for l in legs if len(l["pts"]) > 1]


def main():
    r5_only = "--r5" in sys.argv
    ours = {} if r5_only else json.load(open(OUT / "routes_ours.json"))
    profiles = {} if r5_only else {pid: json.loads((REPO / f"agent/profiles/{pid}.json").read_text())
                                   for pid in (r["pid"] for r in csv.DictReader(open(HERE / "sample40.csv")))}
    ids = {r["pid"] for r in csv.DictReader(open(HERE / "sample40.csv"))}
    swap_path = OUT / "google_swap_raw.json"
    swap = json.load(open(swap_path)) if swap_path.exists() else {}
    info = {str(p["id"]): p for p in json.load(open(OUT / "people.json"))}
    goals = json.load(open(HERE / "scenarios40.json"))["people"] if (HERE / "scenarios40.json").exists() else {}
    persons = {r["pid"]: r for r in csv.DictReader(open(SYN / "sample_persons.csv")) if r["pid"] in ids}
    journeys = collections.defaultdict(list)
    for r in csv.DictReader(open(SYN / "sample_journeys_r5.csv")):
        if r["pid"] in ids:
            journeys[r["pid"]].append(r)
    segs = collections.defaultdict(list)
    for f in json.load(open(OUT / "sample_routes_r5_fixed.geojson"))["features"]:
        p = f["properties"]
        if str(p["pid"]) in ids:
            segs[(str(p["pid"]), str(p["seq"]))].append(f)

    shapes = load_shapes()
    out = []
    for pid in sorted(ids, key=lambda k: info[k]["name"]):
        p, card = persons[pid], info[pid]
        trips = []
        for n, j in enumerate(sorted(journeys[pid], key=lambda r: int(r["seq"])), 1):
            legs = []
            for f in segs[(pid, j["seq"])]:
                q = f["properties"]
                legs.append({"m": q["segment_mode"], "line": q["route"] or "", "color": q["color"] or "",
                             "min": round(q.get("minutes") or 0), "wait": round(q.get("wait_min") or 0),
                             "pts": [[round(y, 5), round(x, 5)] for x, y in f["geometry"]["coordinates"]]})
            route_min = round(float(j["r5_minutes"])) if j["r5_minutes"] else None
            router = "R5"
            dep, arr = float(j["depart_min"]), float(j["arrive_min"])
            g = swap.get(f"{pid}-{j['seq']}", {})
            o = ours.get(f"{pid}-{j['seq']}")
            if o:
                legs, route_min, router = our_legs(o), round(o["minutes"]), "Ours"
            elif g.get("routes"):
                legs, route_min = google_legs(g)
                router = "Google"
            if profiles:                                  # the day's times, as the agent sees them
                pt = next(t for t in profiles[pid]["trips"] if t["seq"] == int(j["seq"]))
                dep, arr = (int(x[:2]) * 60 + int(x[3:]) for x in (pt["depart"], pt["arrive"]))
            for l in legs:
                if l["m"] == "walk" and router != "Ours":   # ours already follow the sidewalks
                    l["pts"] = street_walk(l["pts"])
            legs = join_legs([snap_transit(l, shapes) if l["m"] in ("bus", "subway") else l for l in legs])
            trips.append({"n": n, "from": PURPOSE.get(j["purpose_from"], j["purpose_from"]),
                          "to": PURPOSE.get(j["purpose_to"], j["purpose_to"]), "toKey": j["purpose_to"],
                          "mode": j["mode"], "dep": hm(dep), "arr": hm(arr), "itMin": round(arr - dep),
                          "routeMin": route_min, "router": router,
                          "noTransit": j["mode"] == "transit" and not any(l["m"] in ("bus", "subway") for l in legs),
                          "dest": [round(float(j["to_lat"]), 5), round(float(j["to_lon"]), 5)], "legs": legs})
        out.append({"id": int(pid), "name": card["name"], "age": card["age"], "kids": card["kids"], "veh": card["veh"],
                    "mode": card["mode"], "homeHood": card["home"], "workHood": card["work"], "employer": card["employer"],
                    "km": card["km"], "home": [round(float(p["home_lat"]), 5), round(float(p["home_lon"]), 5)],
                    "work": [round(float(p["work_lat"]), 5), round(float(p["work_lon"]), 5)], "trips": trips,
                    "goal": goals.get(pid)})

    city = [f["geometry"] for f in json.load(open(REPO / "data/raw/vector/city_boundary.geojson"))["features"]]
    html = (HERE / "map_eval40_template.html").read_text()
    for k, v in {"/*PEOPLE*/": json.dumps(out, separators=(",", ":")),
                 "/*CITY*/": json.dumps(city, separators=(",", ":")),
                 "/*TRANSIT*/": json.dumps(transit_layers(), separators=(",", ":")),
                 "/*COLOUR_AREA*/": json.dumps(colour_area(), separators=(",", ":")),
                 "/*SCORES*/": json.dumps(map_payload(), separators=(",", ":")), "__VERSION__": VERSION + (" · R5 and Google routes" if r5_only else " · our routes (car: R5)"),
                 "/*OURS*/": "false" if r5_only else "true"}.items():
        assert html.count(k) >= 1, k
        html = html.replace(k, v)
    (OUT / "map_eval40.html").write_text(html)
    print(f"{len(out)} people, {sum(len(p['trips']) for p in out)} trips -> data/out/eval40/map_eval40.html ({len(html) // 1024} KB)")


if __name__ == "__main__":
    import sys
    sys.setrecursionlimit(10000)  # simplify() recurses once per kept point
    main()
