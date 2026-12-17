"""Fix two drawing bugs in the R5-routed journeys, without touching the routing.

1. Stray lead-in: some journeys' lines first run from the destination back to
   the origin before the real route starts. Cutting the line where it passes
   closest to the origin (step 2) removes that lead-in.
2. Overshooting ends: the first and last street pieces are drawn whole, so
   lines start and end up to ~100+ m past the actual home or workplace. The
   first piece is cut at the point on the line closest to the origin, the last
   at the point closest to the destination, and a short connector is added to
   the building point itself (as the original router did).

Reads  data/out/synth/sample_routes_r5.geojson (left unchanged)
Writes data/out/eval40/sample_routes_r5_fixed.geojson

Usage: python3 -I fix_routes.py
"""
import collections
import csv
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python3 -I leaves the script folder off the path
from paths import HERE, OUT, RAW, REPO, SYN, ENV  # noqa: E402,F401

KX, KY = 111_320 * math.cos(math.radians(42.375)), 110_540
SEARCH = 0.6          # look for the cut in the first / last 60% of a piece
CONNECT_M = 150       # add a connector to the building only if the cut is this close


def xy(lon, lat):
    return (lon + 71.11) * KX, (lat - 42.375) * KY


def lonlat(x, y):
    return x / KX - 71.11, y / KY + 42.375


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def length(pts):
    return sum(dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def closest_on_line(pts, target, from_start):
    """(index of segment, projected point, distance) of the point on the polyline closest
    to target, searching only the first (or last) SEARCH share of its length."""
    total, cum, best = length(pts), 0.0, None
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        seg = dist(a, b)
        in_range = cum <= total * SEARCH if from_start else cum + seg >= total * (1 - SEARCH)
        if in_range and seg > 0:
            t = max(0.0, min(1.0, ((target[0] - a[0]) * (b[0] - a[0]) + (target[1] - a[1]) * (b[1] - a[1])) / seg ** 2))
            p = (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
            d = dist(p, target)
            if best is None or d < best[2]:
                best = (i, p, d)
        cum += seg
    return best


def main():
    journeys = {(r["pid"], r["seq"]): r for r in csv.DictReader(open(SYN / "sample_journeys_r5.csv"))}
    fc = json.load(open(SYN / "sample_routes_r5.geojson"))
    groups = collections.defaultdict(list)
    for f in fc["features"]:
        groups[(str(f["properties"]["pid"]), str(f["properties"]["seq"]))].append(f)

    trimmed_start = trimmed_end = kept_original = 0
    for key, feats in groups.items():
        r = journeys[key]
        origin = xy(float(r["from_lon"]), float(r["from_lat"]))
        dest = xy(float(r["to_lon"]), float(r["to_lat"]))

        before = [f["geometry"]["coordinates"][:] for f in feats]
        first = [xy(x, y) for x, y in feats[0]["geometry"]["coordinates"]]

        # 2a. trim the start at the origin
        c = closest_on_line(first, origin, from_start=True)
        if c and c[0] + 1 < len(first):
            i, p, d = c
            if dist(first[0], p) > 1:
                trimmed_start += 1
            first = [p] + first[i + 1:]
            if d <= CONNECT_M:
                first = [origin] + first
        feats[0]["geometry"]["coordinates"] = [list(lonlat(*q)) for q in first]

        # 2b. trim the end at the destination
        last = [xy(x, y) for x, y in feats[-1]["geometry"]["coordinates"]]
        c = closest_on_line(last, dest, from_start=False)
        if c:
            i, p, d = c
            if dist(last[-1], p) > 1:
                trimmed_end += 1
            last = last[: i + 1] + [p]
            if d <= CONNECT_M:
                last = last + [dest]
        feats[-1]["geometry"]["coordinates"] = [list(lonlat(*q)) for q in last]

        # guard: a route that loops near its own ends (one-way streets) can be cut far too short;
        # if the trimmed line is under half of R5's own distance, keep the original line
        drawn = sum(length([xy(x, y) for x, y in f["geometry"]["coordinates"]]) for f in feats)
        r5 = float(r["r5_metres"] or 0)
        if r5 > 300 and drawn < 0.5 * r5:
            for f, coords in zip(feats, before):
                f["geometry"]["coordinates"] = coords
            kept_original += 1

    for f in fc["features"]:
        pts = [xy(x, y) for x, y in f["geometry"]["coordinates"]]
        f["geometry"]["coordinates"] = [[round(x, 6), round(y, 6)] for x, y in f["geometry"]["coordinates"]]
        f["properties"]["drawn_metres"] = round(length(pts))
    json.dump(fc, open(OUT / "sample_routes_r5_fixed.geojson", "w"))
    print(f"journeys {len(groups)}: starts trimmed {trimmed_start}; ends trimmed {trimmed_end}; "
          f"left as they were (trim would cut too much): {kept_original}")


if __name__ == "__main__":
    main()
