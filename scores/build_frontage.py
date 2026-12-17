"""Active frontage score: how lively the street edge is, per sidewalk segment (static).

Neither end is better: a lively street suits one walker, a calm one another; the agent picks the
direction per person. v = 1 is the liveliest edge, v = 0 the calmest.

  * Frontage (half the score): every 5 m along the segment, the nearest parcel within 20 m is the
    edge you walk past. Its use (land_use, FY2027) gets a weight: shops, restaurants, banks,
    supermarkets, theatres and residential with ground-floor commercial 1.0; other mixed use 0.7;
    hotels, gas stations, car sales 0.4; offices, labs, colleges, schools, government, health,
    religious 0.2; homes and parks 0.1; parking, vacant land, warehouses, rail, utilities 0. The
    frontage index is the mean weight; `raw` is the share of points facing a shopfront parcel
    (weight >= 0.7), in %.
  * Places (the other half): open food establishments (food_establishments: latest permit per
    address + name, issued 2025 or later, without daycares, schools, cafeterias and wholesalers)
    plus brick-and-mortar businesses from the business diversity directory, within 40 m of the
    segment (both sides of the street), per 100 m of the stretch that search covers (segment + 40 m
    at each end). Scaled with a log so the first place counts most: log(1+n)/log(1+6),
    capped at 1 (6 or more places per 100 m).
  * Vacant storefronts (vacant_storefronts, March 2026) within 25 m take 0.1 off each, at most 0.3.

  v = clip(0.5 * frontage index + 0.5 * places index - vacancy, 0, 1)

Not modelled: opening hours (time-based, a separate matter), non-food shops beyond the land-use
codes and the small directory (OpenStreetMap shops failed to download), upper-floor uses, street
markets, events.

Output: data/out/scores/frontage.json  {segment id: {"v": 0-1 (1 = livelier), "raw": % shopfront,
        "extra": {"places_100m", "frontage", "vacant"}}}
Run from the repository root:  .venv/bin/python scores/build_frontage.py
"""
from __future__ import annotations

import datetime as dt
import re

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, shape

from common import OUT, RAW, load_segments, need, read_geojson, register, to_m, write_json

VERSION = "0.2"
STEP = 5              # m between frontage sample points along a segment
PARCEL_R = 20         # m: nearest parcel within this distance is the edge you walk past
PLACE_R = 40          # m: places this close count for the segment (both sides of the street)
VACANT_R = 25         # m: vacant storefronts this close count against it
PLACES_SAT = 6        # places per 100 m that give the full places index
VACANT_HIT, VACANT_MAX = 0.1, 0.3
SINCE = pd.Timestamp("2025-01-01")   # food permits are renewed yearly; older ones are closed or moved
W_FRONT, W_PLACES = 0.5, 0.5
SHOPFRONT = 0.7       # weights at or above this count as shopfront in `raw`

ACTIVE_CODES = {"RETAIL-STORE", "RETAIL-OFFIC", "EATING-ESTBL", "BANK", "SH-CNTR/MALL", "SUPERMARKET",
                "RETAIL-CONDO", "THEATRE"}
SOME_CODES = {"HOTEL", "INN-RESORT", "GAS-STATION", "AUTO-SALES"}
DEAD_GENERAL = {"Vacant", "Transportation", "Industrial", "Utility", "Cemetery"}
DEAD_CODES = {"WAREHOUSE", "AUTO-REPAIR"}
NOT_STOREFRONT = re.compile(r"\b(?:SCHOOL|PRESCHOOL|AFTERSCHOOL|DAYCARE|DAY CARE|NURSERY|ACADEMY|PRESIDENTS? & FELLOWS)\b"
                            r"|\bCHURCH\b(?! ST)")


def parcel_class(r) -> tuple[str, float]:
    """(class name, weight) for one land-use parcel."""
    cat, gen, code = r.use_category or "", r.general_use_category or "", r.use_description or ""
    if cat == "Residential with Ground Floor Commercial" or code in ACTIVE_CODES:
        return "shops and restaurants", 1.0
    if gen == "Mixed Use" or " with Commercial" in cat or " with Retail" in cat or "with Residential" in cat:
        return "other mixed use", 0.7
    if code in SOME_CODES:
        return "hotel, gas, car sales", 0.4
    if gen in DEAD_GENERAL or code in DEAD_CODES:
        return "parking, vacant, industrial", 0.0
    if gen == "Residential":
        return "residential", 0.1
    if gen == "Open Space":
        return "parks", 0.1
    return "office, lab, institution", 0.2


def proj(geom):
    return shapely.transform(geom, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def pts(lon, lat):
    x, y = to_m(np.asarray(lon, float), np.asarray(lat, float))
    return shapely.points(np.column_stack([x, y]))


def food_places():
    f = pd.read_csv(need(RAW / "food_establishments.csv", "Fetch food_establishments."), low_memory=False,
                    usecols=["Full Address", "Latitude", "Longitude", "Issue Date", "Business Name", "DBA",
                             "Food establishment permit type"])
    n_rows = len(f)
    f["d"] = pd.to_datetime(f["Issue Date"], format="%m/%d/%Y %I:%M:%S %p", errors="coerce")
    f["addr"] = f["Full Address"].str.upper().str.split(",").str[0].str.strip()
    f["name"] = f["Business Name"].fillna(f["DBA"]).fillna("").str.upper().str.strip()
    f = f.sort_values("d").groupby(["addr", "name"]).tail(1)
    n_unique = len(f)
    f = f[(f.d >= SINCE) & f.Latitude.notna()]
    n_recent = len(f)
    f = f[~f["Food establishment permit type"].isin(["Daycare", "Institution/Cafeteria", "Wholesale and/or Distribution"])]
    f = f[~f.name.str.contains(NOT_STOREFRONT) & ~f.DBA.fillna("").str.upper().str.contains(NOT_STOREFRONT)]
    return pts(f.Longitude, f.Latitude), f["Food establishment permit type"].tolist(), \
        {"rows": n_rows, "unique": n_unique, "recent": n_recent, "kept": len(f)}


def directory_places():
    b = pd.read_csv(need(RAW / "business_diversity_directory.csv", "Fetch business_diversity_directory."))
    b = b[b["Business Type"].fillna("").str.contains("Brick-and-mortar") & b.Latitude.notna()]
    b = b[~b.Category.fillna("").str.contains("Restaurants, Bars, Cafes")]   # already in the food permits
    return pts(b.Longitude, b.Latitude)


def vacant_storefronts():
    v = pd.read_csv(need(RAW / "vacant_storefronts.csv", "Fetch vacant_storefronts."))
    xy = v.Coordinates.fillna("").str.extract(r"POINT \(([-\d.]+) ([-\d.]+)\)").astype(float).dropna()
    return pts(xy[0], xy[1]), len(v)


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    lines = [proj(LineString(f["geometry"]["coordinates"])) for f in segs]
    lens = np.array([max(ln.length, 1.0) for ln in lines])

    # Parcels and their use weight.
    lu = gpd.read_file(need(RAW / "land_use.geojson", "Fetch land_use.")).to_crs(26986)
    lu = lu[lu.geometry.notna()].reset_index(drop=True)
    cls = [parcel_class(r) for r in lu.itertuples()]
    p_name = np.array([c[0] for c in cls])
    p_w = np.array([c[1] for c in cls])
    parcels = shapely.make_valid(lu.geometry.values)

    # Frontage: sample points every STEP m, nearest parcel within PARCEL_R.
    sx, sseg = [], []
    for k, ln in enumerate(lines):
        n = max(1, round(ln.length / STEP))
        for j in range(n):
            sx.append(ln.interpolate((j + 0.5) / n, normalized=True)); sseg.append(k)
    sample = np.array(sx, dtype=object)
    sseg = np.array(sseg)
    si, pi = shapely.STRtree(parcels).query_nearest(sample, max_distance=PARCEL_R, all_matches=False)
    w = np.zeros(len(sample)); w[si] = p_w[pi]
    kind = np.full(len(sample), "no parcel within 20 m", dtype=object); kind[si] = p_name[pi]
    n_s = np.bincount(sseg, minlength=len(ids))
    front = np.bincount(sseg, weights=w, minlength=len(ids)) / n_s
    shop = np.bincount(sseg, weights=(w >= SHOPFRONT).astype(float), minlength=len(ids)) / n_s

    # Places and vacancies near each segment.
    food, food_type, food_n = food_places()
    direc = directory_places()
    vac, n_vac_rows = vacant_storefronts()
    tree = shapely.STRtree(np.array(lines, dtype=object))
    count = lambda g, r: np.bincount(tree.query(g, predicate="dwithin", distance=r)[1], minlength=len(ids))
    n_food, n_dir = count(food, PLACE_R), count(direc, PLACE_R)
    vac_pairs = tree.query(vac, predicate="dwithin", distance=VACANT_R)     # (storefront, segment)
    n_vac = np.bincount(vac_pairs[1], minlength=len(ids))
    # Density over the stretch of street the search reaches: the segment plus PLACE_R at each end.
    per100 = (n_food + n_dir) / (lens + 2 * PLACE_R) * 100
    places_ix = np.minimum(1, np.log1p(per100) / np.log1p(PLACES_SAT))
    vac_pen = np.minimum(VACANT_MAX, VACANT_HIT * n_vac)
    v = np.clip(W_FRONT * front + W_PLACES * places_ix - vac_pen, 0, 1)

    out = {}
    for k, sid in enumerate(ids):
        e = {"places_100m": round(float(per100[k]), 1), "frontage": round(float(front[k]), 2)}
        if n_vac[k]:
            e["vacant"] = int(n_vac[k])
        out[sid] = {"v": round(float(v[k]), 2), "raw": round(float(shop[k] * 100)), "extra": e}
    write_json(OUT / "frontage.json", out)

    register({
        "id": "frontage", "label": "Active frontage", "kind": "static",
        "unit": "% of the edge that is shopfront", "high_means": "more shopfronts and food places", "file": "frontage.json",
        "version": VERSION, "built": dt.date.today().isoformat(),
        "scale": "Half the edge's land use (shops and restaurants 1, homes 0.1, parking 0), half food places and "
                 f"shops within {PLACE_R} m per 100 m of street (6 or more = full); each vacant storefront takes off 0.1",
        "ends": ["Calm", "Lively"], "ticks": [[0, "Calm (homes)"], [0.5, "Mixed"], [1, "Shopfronts"]],
        "ramp": ["#2f6f73", "#7fa7a3", "#a78bb4", "#a8459c", "#6a1b78"],   # v = 0 (calm, teal) ... 1 (lively, purple)
        "datasets": ["land_use", "food_establishments", "vacant_storefronts", "business_diversity_directory",
                     "commercial_districts"],
        "caveat": "Built from parcel land use and food permits, not a walk-by survey: non-food shops count only "
                  "through land use, and whether places are open at a given hour is not included.",
    })

    # The report.
    near_st = [f["properties"].get("Street") or "" for f in read_geojson(RAW / "street_centerlines.geojson")]
    st_lines = [proj(shape(f["geometry"])) for f in read_geojson(RAW / "street_centerlines.geojson")]
    mids = shapely.points([ln.interpolate(0.5, normalized=True).coords[0] for ln in lines])
    near = shapely.STRtree(st_lines).query_nearest(mids, all_matches=False)[1]
    names = np.array([near_st[n] for n in near])
    mx, my = shapely.get_x(mids), shapely.get_y(mids)

    bins = [0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.8, 1.01]
    hist = np.histogram(v, bins=bins)[0]
    tables = [{"title": "Distribution of the score (all sidewalk segments)",
               "columns": ["v", "Segments", "Share", "Median places per 100 m", "Median shopfront"],
               "rows": [[f"{a:.1f}–{min(b, 1):.1f}", f"{h:,}", f"{h / len(ids):.0%}",
                         f"{np.median(per100[(v >= a) & (v < b)]):.1f}" if h else "–",
                         f"{np.median(shop[(v >= a) & (v < b)]):.0%}" if h else "–"]
                        for a, b, h in zip(bins[:-1], bins[1:], hist)]}]

    spots = [("Massachusetts Ave", "Central Sq", 42.3655, -71.1035), ("Massachusetts Ave", "Harvard Sq", 42.3730, -71.1190),
             ("Massachusetts Ave", "Porter Sq", 42.3880, -71.1195), ("Cambridge St", "Inman Sq", 42.3735, -71.1000),
             ("Hampshire St", "Inman Sq", 42.3730, -71.1000), ("Main St", "Kendall Sq", 42.3625, -71.0870),
             ("Broadway", "", None, None), ("Brattle St", "", None, None), ("Huron Ave", "", None, None),
             ("Hurley St", "", None, None), ("Berkshire St", "", None, None), ("Fayerweather St", "", None, None),
             ("Hubbard Park Rd", "", None, None)]
    rows = []
    for st, where, lat, lon in spots:
        sel = names == st
        if lat is not None:
            x, y = to_m(lon, lat)
            sel &= np.hypot(mx - x, my - y) <= 200
        if sel.any():
            rows.append([st + (f" ({where})" if where else " (whole street)"), f"{int(sel.sum())}",
                         f"{np.median(v[sel]):.2f}", f"{np.percentile(v[sel], 90):.2f}", f"{np.median(shop[sel]):.0%}",
                         f"{np.mean(per100[sel]):.1f}", f"{len(set(vac_pairs[0][sel[vac_pairs[1]]]))}"])
    tables.append({"title": "Example streets", "columns": ["Street", "Segments", "Median v", "90th pct v", "Median shopfront",
                                                           "Mean places per 100 m", "Vacant storefronts within 25 m"],
                   "rows": rows, "note": "Squares: segments beside that street within 200 m of the square's centre."})

    rows = []
    for name in ["shops and restaurants", "other mixed use", "hotel, gas, car sales", "office, lab, institution",
                 "residential", "parks", "parking, vacant, industrial", "no parcel within 20 m"]:
        m = kind == name
        wt = {c[0]: c[1] for c in cls}.get(name, 0.0)
        rows.append([name, f"{wt:g}", f"{int((p_name == name).sum()):,}" if name in p_name else "–",
                     f"{m.mean():.1%}"])
    tables.append({"title": "Land use along the sidewalks", "columns": ["Class", "Weight", "Parcels", "Share of sidewalk edge"],
                   "rows": rows, "note": f"Edge = sample points every {STEP} m along every segment, nearest parcel within {PARCEL_R} m."})
    dist = gpd.read_file(need(RAW / "commercial_districts.geojson", "Fetch commercial_districts.")).to_crs(26986)
    rows = []
    inside_any = np.zeros(len(ids), bool)
    for r in dist.itertuples():
        m = shapely.contains(r.geometry, mids)
        inside_any |= m
        rows.append([r.DistName, f"{int(m.sum()):,}", f"{np.median(v[m]):.2f}", f"{np.mean(v[m] >= 0.5):.0%}"])
    rows.sort(key=lambda r: -float(r[2]))
    m = ~inside_any
    rows.append(["Outside every district", f"{int(m.sum()):,}", f"{np.median(v[m]):.2f}", f"{np.mean(v[m] >= 0.5):.0%}"])
    tables.append({"title": "By commercial district (a check: the score does not use the districts)",
                   "columns": ["District", "Segments", "Median v", "v ≥ 0.5"], "rows": rows})
    tables.append({"title": "Places used", "columns": ["Source", "Kept", "Note"], "rows": [
        ["Food permits", f"{food_n['kept']:,}", f"{food_n['rows']:,} permit rows, {food_n['unique']:,} address+name pairs, "
                                                f"{food_n['recent']:,} issued since {SINCE:%b %Y}; daycares, schools, cafeterias, wholesalers dropped"],
        ["Business directory", f"{len(direc)}", "brick-and-mortar, not restaurants (already in the permits)"],
        ["Vacant storefronts", f"{len(vac)}", f"{n_vac_rows} rows, March 2026"]]})

    facts = {"segments": f"{len(ids):,}", "parcels": f"{len(lu):,}", "frontage sample points": f"{len(sample):,}",
             "food places kept": f"{food_n['kept']:,}", "directory businesses": f"{len(direc)}",
             "vacant storefronts": f"{len(vac)}", "segments with a place within 40 m": f"{np.mean(per100 > 0):.0%}",
             "segments with a vacant storefront within 25 m": f"{int((n_vac > 0).sum())}",
             "segments inside a commercial district": f"{inside_any.mean():.0%}",
             "median v": f"{np.median(v):.2f}", "segments with v ≥ 0.5": f"{np.mean(v >= 0.5):.1%}"}
    write_json(OUT / "frontage_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                              "facts": facts, "tables": tables})
    print("; ".join(f"{k}: {v}" for k, v in facts.items()))
    for t in tables:
        print(t["title"])
        for row in t["rows"]:
            print("  ", " | ".join(row))


if __name__ == "__main__":
    main()
