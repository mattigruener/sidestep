"""Lighting score: how much of each sidewalk segment is within reach of a street or park light.

Stored once as a static score with "applies": "dark": light coverage doesn't change, it only counts
between sunset and sunrise. The agent's route scorer decides from the trip's date and time.

A simple, explainable coverage model, not a lux calculation:

  * Every light is a point (city street lights, lights not owned by the city, park lights).
    Each gets a "reach": the horizontal distance within which it lights a sidewalk usefully.
    The reach depends on the fixture, from the city's Description / FixtureType fields:
      - Cobrahead (arm-mounted road light, ~8-9 m up): A1 class 30 m (Mass Ave), A2 25 m
        (arterials), A3 20 m (residential). The classes follow the streets they sit on.
      - Shoebox, Selux, floods, high bays: 20 m.
      - Post-top pedestrian lights (1907, Acorn, the ornamental and park fixtures): 15 m.
      - Bega bollards: 6 m.
      - Lights with no type (city "None", the not-city-owned layer): 15 m.
      - Sports floods are left out: they light the field, and only while a game is on.
  * Points every 5 m along each segment; a point is lit if any light is within its reach
    (lights across the street count: they light both sidewalks of most Cambridge streets).
  * raw = % of the segment's length that is lit; v = raw / 100.
  * extra: lights within 25 m per 100 m of segment (n100), longest unlit stretch in m (gap),
    and the fixture type of the nearest covering light (src).

Not modelled: light from shop windows and porches, trees blocking lights, broken lamps (311
Streetlight Defect reports), park closing hours, brightness beyond reach (two lights don't count
more than one). See scores/README.md and scores/writeups/lighting.md.

Output: data/out/scores/lighting.json  {segment id: {"v": 0-1 (1 = fully lit), "raw": % lit, "extra": {...}}}
Run from the repository root:  .venv/bin/python scores/build_lighting.py
"""
from __future__ import annotations

import collections
import datetime as dt

import numpy as np
import shapely
from shapely.geometry import LineString, shape

from common import OUT, RAW, load_segments, need, read_geojson, register, to_m, write_json

VERSION = "0.2"
STEP = 5             # m between sample points along a segment
COUNT_R = 25         # m: lights within this of a segment count towards n100
MIN_LEN = 20         # m: floor on segment length for lights per 100 m (short pieces would explode)
FETCH = "Fetch with place_data/scripts/fetch.py --only street_lights,street_lights_private,park_lights"

# Fixture group -> reach in metres. Order is the table order in the report.
REACH = {
    "Cobrahead A1 (main road)": 30,
    "Cobrahead A2 (arterial)": 25,
    "Cobrahead A3 (residential)": 20,
    "Cobrahead, class unknown": 22,
    "Shoebox / Selux / flood": 20,
    "Post-top pedestrian (1907, Acorn, ornamental)": 15,
    "Park post-top and other park fixtures": 15,
    "Bollard (Bega)": 6,
    "Street light, type unknown": 15,
    "Not city-owned (no attributes)": 15,
}
WIDE = {"Shoebox", "Selux", "Security Flood", "Central Sq High Bay", "Harvard Sq Barrell Flood"}
POSTTOP = {"1907", "Acorn", "Ornamental Central Sq", "Ornamental Tear Drop", "Ornamental Gas"}
BOLLARD = {"Bega", "Bollard"}
SKIP = {"Sports Flood"}
# State (DCR) roads: their lights are not in the city's layers.
DCR = {"Memorial Dr", "Fresh Pond Pkwy", "Greenough Blvd", "Alewife Brook Pkwy", "Gerrys Landing Rd", "Gerrys Lndg",
       "Land Blvd", "Cambridge Pkwy"}
OFF_STREET = 25      # m: a segment this far from any street centerline is a path (campus, park)


def proj_pt(lon, lat):
    x, y = to_m(lon, lat)
    return x, y


def street_group(p: dict) -> str:
    d, ft = p.get("Description"), (p.get("FixtureType") or "")
    if d == "Cobrahead":
        ft = ft.replace(" ", "")
        if ft == "A1":
            return "Cobrahead A1 (main road)"
        if ft == "A2":
            return "Cobrahead A2 (arterial)"
        if ft in ("A3", "A3F"):
            return "Cobrahead A3 (residential)"
        return "Cobrahead, class unknown"
    if d in WIDE:
        return "Shoebox / Selux / flood"
    if d in POSTTOP:
        return "Post-top pedestrian (1907, Acorn, ornamental)"
    if d in BOLLARD:
        return "Bollard (Bega)"
    return "Street light, type unknown"


def park_group(p: dict) -> str | None:
    d = p.get("Description")
    if d in SKIP:
        return None
    if d in BOLLARD:
        return "Bollard (Bega)"
    if d in ("Shoebox", "Security Flood"):
        return "Shoebox / Selux / flood"
    return "Park post-top and other park fixtures"


def lights():
    """(x, y, group, dataset) for every light that lights a path."""
    out, skipped = [], collections.Counter()
    for ds, fn in (("street_lights", street_group), ("street_lights_private", lambda p: "Not city-owned (no attributes)"),
                   ("park_lights", park_group)):
        for f in read_geojson(need(RAW / f"{ds}.geojson", FETCH)):
            if not f.get("geometry"):
                skipped["no geometry"] += 1
                continue
            g = fn(f["properties"])
            if g is None:
                skipped[f["properties"].get("Description")] += 1
                continue
            lon, lat = f["geometry"]["coordinates"][:2]
            out.append((*proj_pt(lon, lat), g, ds))
    return out, skipped


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    lines = [shapely.transform(LineString(f["geometry"]["coordinates"]),
                               lambda a: np.column_stack(to_m(a[:, 0], a[:, 1]))) for f in segs]
    seg_len = np.array([ln.length for ln in lines])

    lt, skipped = lights()
    lx = np.array([l[0] for l in lt]); ly = np.array([l[1] for l in lt])
    groups = list(REACH)
    lg = np.array([groups.index(l[2]) for l in lt])
    lreach = np.array([REACH[groups[g]] for g in lg], dtype=float)
    lds = np.array([l[3] for l in lt])
    lpts = shapely.points(np.column_stack([lx, ly]))
    tree = shapely.STRtree(lpts)
    print(f"{len(ids)} segments, {len(lt)} lights ({dict(collections.Counter(lds))}), skipped {dict(skipped)}")

    # Sample points: segment ends included, at most STEP apart.
    seg_of, pos = [], []
    for k, ln in enumerate(lines):
        n = max(1, int(np.ceil(ln.length / STEP)))
        seg_of.append(np.full(n + 1, k)); pos.append(np.linspace(0, 1, n + 1))
    seg_of = np.concatenate(seg_of); pos = np.concatenate(pos)
    sp = shapely.line_interpolate_point(np.array(lines, dtype=object)[seg_of], pos, normalized=True)
    sx, sy = shapely.get_x(sp), shapely.get_y(sp)

    pi, li = tree.query(sp, predicate="dwithin", distance=float(lreach.max()))
    d = np.hypot(sx[pi] - lx[li], sy[pi] - ly[li])
    ok = d <= lreach[li]
    pi, li, d = pi[ok], li[ok], d[ok]
    lit = np.zeros(len(sp), bool); lit[pi] = True
    # nearest covering light per lit point (for the source-type table)
    order = np.lexsort((d, pi))
    first = order[np.r_[True, pi[order][1:] != pi[order][:-1]]]
    src = np.full(len(sp), -1); src[pi[first]] = lg[li[first]]

    # Per segment: lit share, longest unlit run.
    n_seg = len(ids)
    starts = np.r_[0, np.flatnonzero(np.diff(seg_of)) + 1]
    pct = np.zeros(n_seg); gap = np.zeros(n_seg); seg_src = np.full(n_seg, -1)
    for k in range(n_seg):
        a, b = starts[k], (starts[k + 1] if k + 1 < n_seg else len(sp))
        m = lit[a:b]
        spacing = seg_len[k] / max(1, b - a - 1)
        # trapezoid: each interval counts as lit in proportion to its lit ends
        pct[k] = 100 * (m[:-1].astype(float) + m[1:]).mean() / 2 if b - a > 1 else 100.0 * m[0]
        run = best = 0
        for x in m:
            run = run + 1 if not x else 0
            best = max(best, run)
        gap[k] = 0 if best == 0 else min(seg_len[k], best * spacing)
        s = src[a:b][src[a:b] >= 0]
        if len(s):
            seg_src[k] = np.bincount(s).argmax()

    # Lights near each segment (any reach), per 100 m.
    si, lj = tree.query(np.array(lines, dtype=object), predicate="dwithin", distance=COUNT_R)
    near_n = np.bincount(si, minlength=n_seg)
    n100 = near_n / np.maximum(seg_len, MIN_LEN) * 100

    # Street beside each segment (example table, data-gap flags).
    feats = read_geojson(need(RAW / "street_centerlines.geojson", "Fetch street_centerlines."))
    road_lines, names, major = [], [], []
    for f in feats:
        g = shape(f["geometry"])
        for part in getattr(g, "geoms", [g]):
            road_lines.append(shapely.transform(part, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1]))))
            names.append(f["properties"].get("Street") or "")
            major.append(f["properties"].get("MajorRoad"))
    mids = shapely.line_interpolate_point(np.array(lines, dtype=object), 0.5, normalized=True)
    near = shapely.STRtree(road_lines).query_nearest(mids, all_matches=False)[1]
    seg_name = np.array([names[n] for n in near])
    near_d = shapely.distance(mids, np.array(road_lines, dtype=object)[near])
    city = shapely.transform(shape(read_geojson(need(RAW / "city_boundary.geojson", "Fetch city_boundary."))[0]["geometry"]),
                             lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))
    inside = shapely.contains(city.buffer(15), mids)
    unsure = np.full(n_seg, "", dtype=object)
    weak = pct < 50
    unsure[weak & np.isin(seg_name, list(DCR))] = "state road"
    unsure[weak & (unsure == "") & (near_d > OFF_STREET)] = "off-street path"
    unsure[weak & ~inside] = "outside Cambridge"

    v = pct / 100
    out = {}
    for k, sid in enumerate(ids):
        extra = {"n100": round(float(n100[k]), 1), "gap": int(round(gap[k]))}
        if seg_src[k] >= 0:
            extra["src"] = groups[seg_src[k]].split(" (")[0]
        if unsure[k]:
            extra["unsure"] = unsure[k]
        # Probably-missing lights: no score (None = unknown, drawn grey on the map); raw kept for reference.
        out[sid] = {"v": None if unsure[k] else round(float(v[k]), 2), "raw": round(float(pct[k]), 1), "extra": extra}
    write_json(OUT / "lighting.json", out)

    register({
        "id": "lighting", "label": "Lighting at night", "kind": "static", "applies": "dark",
        "unit": "% of length within reach of a light", "high_means": "more of the path lit after dark", "file": "lighting.json",
        "version": VERSION, "built": dt.date.today().isoformat(),
        "scale": "1 = the whole segment is within reach of a street or park light, 0 = none of it; "
                 "counts only between sunset and sunrise",
        "ends": ["Dark", "Well lit"], "ticks": [[0, "0%"], [0.5, "50%"], [1, "100% lit"]],
        "ramp": ["#1b1f4b", "#4b3f8f", "#9a5a9e", "#e08a3c", "#c98a00"],   # v = 0 (dark) ... 1 (well lit)
        "datasets": ["street_lights", "street_lights_private", "park_lights"],
        "caveat": "Coverage within an assumed reach per fixture type, not measured brightness. "
                  "Shop windows, broken lamps and park closing hours are not included.",
    })

    # ---- report -----------------------------------------------------------------------------
    w = np.maximum(seg_len, 1e-6)
    tot = w.sum()
    bands = [(100, 100.01, "Fully lit (100%)"), (90, 100, "90–99%"), (75, 90, "75–89%"), (50, 75, "50–74%"),
             (25, 50, "25–49%"), (0.01, 25, "1–24%"), (0, 0.01, "Unlit (0%)")]
    rows = []
    for lo, hi, lab in bands:
        sel = (pct >= lo) & (pct < hi)
        rows.append([lab, f"{int(sel.sum()):,}", f"{seg_len[sel].sum() / tot:.0%}"])
    tables = [{"title": "How much of each segment is lit",
               "columns": ["Lit share", "Segments", "Share of sidewalk length"], "rows": rows,
               "note": f"Of all sidewalk length, {(pct * w).sum() / tot:.0f}% is lit."}]

    # by fixture type
    rows = []
    sl = seg_len[seg_of] / np.maximum(1, np.bincount(seg_of)[seg_of] - 1)   # metres a sample stands for
    lit_m = sl[lit].sum()
    for g, name in enumerate(groups):
        n = int((lg == g).sum())
        if not n:
            continue
        by_ds = collections.Counter(lds[lg == g])
        rows.append([name, f"{n:,}", f"{REACH[name]} m", ", ".join(f"{k} {c}" for k, c in by_ds.items()),
                     f"{sl[src == g].sum() / lit_m:.0%}"])
    tables.append({"title": "Lights by type",
                   "columns": ["Type", "Lights", "Assumed reach", "From dataset", "Lit sidewalk it is nearest to"],
                   "rows": rows,
                   "note": "Left out: " + ", ".join(f"{c} {k}" for k, c in skipped.items()) + "."})

    examples = ["Massachusetts Ave", "Cambridge St", "Broadway", "Memorial Dr", "Brattle St", "Garden St", "Oxford St",
                "Linnaean St", "Hurley St", "Berkshire St", "Fayerweather St", "Hubbard Park Rd"]
    rows = []
    for st in examples:
        sel = seg_name == st
        if sel.any():
            rows.append([st, f"{int(sel.sum())}", f"{(pct[sel] * w[sel]).sum() / w[sel].sum():.0f}%",
                         f"{np.mean(pct[sel] < 50):.0%}", f"{np.median(n100[sel & (seg_len >= 30)]) if (sel & (seg_len >= 30)).any() else 0:.1f}",
                         f"{int(gap[sel].max())} m"])
    tables.append({"title": "Example streets (segments beside each)",
                   "columns": ["Street", "Segments", "Lit (length-weighted)", "Segments under 50% lit",
                               "Median lights per 100 m", "Longest unlit stretch in one segment"], "rows": rows,
                   "note": "Lights per 100 m: median over segments of 30 m or more; lights within 25 m of either sidewalk side count."})

    # by road class
    cls = np.array([{1: "major", 2: "minor arterial"}.get(major[n], "local") for n in near])
    rows = []
    for c in ("major", "minor arterial", "local"):
        sel = cls == c
        rows.append([c, f"{int(sel.sum()):,}", f"{(pct[sel] * w[sel]).sum() / w[sel].sum():.0f}%",
                     f"{np.mean(pct[sel] < 50):.0%}"])
    tables.append({"title": "By class of the nearest street", "columns": ["Class", "Segments", "Lit", "Under 50% lit"],
                   "rows": rows})

    # darkest long stretches, grouped by street
    long_dark = (pct < 25) & (seg_len >= 30)
    cnt = collections.Counter(seg_name[long_dark])
    rows = [[st or "(no name)", f"{c}", f"{seg_len[long_dark & (seg_name == st)].sum():.0f} m",
             f"{np.mean(unsure[long_dark & (seg_name == st)] != ''):.0%}"] for st, c in cnt.most_common(12)]
    tables.append({"title": "Streets with the most dark segments (under 25% lit, 30 m or longer)",
                   "columns": ["Nearest street", "Dark segments", "Their total length", "Flagged as probably missing lights"],
                   "rows": rows})

    # where the light layers are probably incomplete
    rows = []
    for why in ("state road", "off-street path", "outside Cambridge"):
        sel = unsure == why
        rows.append([why, f"{int(sel.sum()):,}", f"{seg_len[sel].sum() / 1000:.1f} km", f"{(pct[sel] * w[sel]).sum() / max(w[sel].sum(), 1):.0f}%"])
    rest = unsure == ""
    rows.append(["not flagged (everything else)", f"{int(rest.sum()):,}", f"{seg_len[rest].sum() / 1000:.1f} km",
                 f"{(pct[rest] * w[rest]).sum() / w[rest].sum():.0f}%"])
    tables.append({"title": "Segments under 50% lit where the data probably misses lights (extra.unsure)",
                   "columns": ["Reason", "Segments", "Length", "Lit"], "rows": rows,
                   "note": "State road: nearest street is a DCR parkway (Memorial Dr, Fresh Pond Pkwy, Greenough Blvd, Alewife Brook Pkwy, "
                           "Gerrys Landing Rd, Land Blvd, Cambridge Pkwy). Off-street path: middle of the segment more than "
                           f"{OFF_STREET} m from any street centerline. The score itself is not changed."})

    # overlap between the city and not-city-owned layers
    is_city = lds == "street_lights"
    priv = np.flatnonzero(lds == "street_lights_private")
    dd = shapely.STRtree(lpts[is_city]).query_nearest(lpts[priv], return_distance=True)[1]
    facts = {"segments": f"{n_seg:,}", "lights used": f"{len(lt):,}",
             "city street lights": f"{int(is_city.sum()):,}", "not city-owned lights": f"{len(priv):,}",
             "park lights used": f"{int((lds == 'park_lights').sum()):,}",
             "sample points": f"{len(sp):,} (every {STEP} m)",
             "sidewalk length lit": f"{(pct * w).sum() / tot:.1f}%",
             "segments fully lit": f"{np.mean(pct >= 100):.0%}",
             "segments with no light in reach": f"{np.mean(pct == 0):.1%}",
             "segments flagged as probably missing lights": f"{np.mean(unsure != ''):.1%}",
             "not-city-owned lights within 3 m of a city light (possible duplicates)": f"{int((dd < 3).sum())}",
             "median lights per 100 m (segments 30 m+)": f"{np.median(n100[seg_len >= 30]):.1f}"}
    write_json(OUT / "lighting_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                              "facts": facts, "tables": tables})
    print("; ".join(f"{k}: {v}" for k, v in facts.items()))
    for t in tables:
        print(f"\n{t['title']}")
        for row in t["rows"]:
            print("  ", " | ".join(str(x) for x in row))


if __name__ == "__main__":
    main()
