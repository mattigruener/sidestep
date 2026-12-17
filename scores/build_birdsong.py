"""Birdsong score: how much songbird song a walker is likely to hear on a segment, per time period.

A model, not a measurement. Season: spring and early summer (May-June, leaf-on, breeding song);
in winter there is far less song everywhere. Four parts, multiplied per period:

  * Habitat (H, 0-1): what lives within 75 m of the segment.
      - Habitat value per m2: tree canopy 1, vegetated wetland 1, green land without canopy (lawns,
        playing fields, open cemetery ground) 0.4, green land outside the city line, where the canopy
        layer stops (Mount Auburn Cemetery, the Belmont and Somerville edges of Alewife), 0.8,
        open water 0.25 (swallows, blackbirds and warblers along the shore), anything else 0.
      - Rasterised at 2 m, averaged over a 75 m disk around points every 10 m along the segment:
        hab = mean habitat value, over the part of the disk where we know the land cover (inside
        Cambridge, or green land outside it). Segments with less than half the disk known take the
        median of neighbours within 150 m.
      - Patch size (P): area of the largest green area (parks, cemeteries, woods, vegetated wetlands,
        pieces less than 6 m apart merged) within 75 m: 0 at 1 ha, 1 at 30 ha, log-linear.
        Big connected habitat holds more species and more singing males (Fresh Pond, Mount Auburn,
        Alewife, the riverbanks).
      - Street trees: + 0.05 x min(street trees per 100 m / 8, 1), from canopy.json (young trees that
        have no canopy yet still hold a robin or a house finch).
      - H = 0.65 x min(hab / 0.6, 1) + 0.35 x P + street trees, capped at 1.
  * Evidence (E, a multiplier 0.85-1.15): eBird passerine checklists via GBIF (May-June 2022-2024),
    used to check the habitat model and nudge it, not to drive it. Per eBird location: median number
    of passerine species per checklist (an effort-normalised richness, so a hotspot with 3,000
    checklists counts no more than one with 30). log(median species) is fitted on the location's H;
    the residual (richer or poorer than its habitat predicts) is smoothed over segments with a 150 m
    Gaussian kernel weighted by checklists, shrunk towards 0 with a prior of 30 checklists, and
    E = exp(0.5 x residual), clipped to 0.85-1.15. Far from any checklist, E = 1.
  * Masking (M, per period): traffic noise drowns song. From noise.json's dB(A) per period:
    M = 1 / (1 + exp((dB - 63) / 4)): 96% audible at 50 dB, 88% at 55, 68% at 60, 38% at 65,
    15% at 70, 5% at 75.
  * Activity (A, per period): song output by time of day in May-June (sunrise ~5:10, sunset ~8:15 pm):
    dawn chorus early 1.0, morning peak 0.6, midday 0.3, evening peak 0.3, evening 0.3 (dusk song,
    mostly in the hour after sunset), night 0.03 (mockingbirds and a few robins under street lights).

    v = H x E x M x A, capped at 1;  raw = 100 x v (birdsong index, 0-100).
    extra: hab (H), ev (E, when not 1), aud (% of song audible over traffic per period), patch name
    and size (ha) when the largest green area nearby is 2 ha or more.

Fetch the eBird records first:  .venv/bin/python scores/fetch_ebird.py 2022 2023 2024
Run from the repository root:   .venv/bin/python scores/build_birdsong.py
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict

import geopandas as gpd
import numpy as np
import rasterio.features
import shapely
from rasterio.transform import from_origin
from scipy.signal import fftconvolve
from shapely.geometry import LineString, Point, shape

from common import OUT, PERIODS, RAW, REPO, load_segments, need, period_hours, read_geojson, register, to_m, write_json

VERSION = "0.1.1"
R = 75                    # m: habitat radius
RES = 2.0                 # m: raster cell
STEP = 10                 # m: sample spacing along a segment
PAD = 400                 # m: raster margin around the segments
LOC_REACH = 200           # m: an eBird location stands for its surroundings (hotspot pins sit in ponds and parking lots)
HAB_FULL = 0.6            # mean habitat value that scores full
W_CANOPY, W_WET, W_GRASS, W_OUTSIDE, W_WATER = 1.0, 1.0, 0.4, 0.8, 0.25
P0, P1 = 1e4, 30e4        # m2: patch weight 0 at 1 ha, 1 at 30 ha
W_HAB, W_PATCH = 0.65, 0.35
ROW_BONUS, ROW_FULL = 0.05, 8
MERGE = 3                 # m: green pieces closer than 2 x MERGE are one area
MIN_KNOWN = 0.5
FILL_R = 150
MASK_MID, MASK_SLOPE = 63.0, 4.0          # dB
ACTIVITY = {"early": 1.0, "am": 0.6, "midday": 0.3, "pm": 0.3, "evening": 0.3, "night": 0.03}
EV_SIGMA, EV_CUT, EV_PRIOR, EV_GAIN, EV_CLIP = 150.0, 400.0, 30.0, 0.5, (0.85, 1.15)
EBIRD_DIR = REPO / "data" / "raw" / "gbif_ebird"
CANOPY_ZIP = RAW / "tree_canopy_2024__ENVIRONMENTAL_TreeCanopy2024.shp.zip"

GREEN_FCODES = {1, 5, 8, 11, 13, 21, 22, 24, 27, 41, 49}       # as the green score
NOT_GREEN = re.compile(r"Plaza|Square|Basketball|Court|Underpass|Skatepark|Pool|Rink|Walkway|Landing|Hotel|"
                       r"Rear|Astroturf|Stadium|Dog Run|Path|Easement", re.I)
WET_GREEN = ("Emergent", "Forested", "Upland", "Intermittent")
HALF_WIDTH = {"parkway": 9, "major": 8, "minor_arterial": 6.5, "local": 4.5}
FAST = ("Pkwy", "Hwy", "Tpk", "Memorial Dr", "Greenough Blvd", "Land Blvd")

PLACES = [   # name, lon, lat, radius m, which segments ("path" = OSM paths only, "sw" = sidewalks only, None = all)
    ("Fresh Pond Reservation (segments inside it)", None, None, None, "in:Fresh Pond"),
    ("Charles riverbank (segments within 40 m of the river)", None, None, None, "river"),
    ("Magazine Beach (inside)", None, None, None, "in:Magazine"),
    ("Alewife Brook Reservation (inside)", None, None, None, "in:Alewife"),
    ("Mount Auburn Cemetery edge (Mt Auburn St, Coolidge Ave)", -71.1450, 42.3730, 400, "sw"),
    ("Danehy Park", -71.1363, 42.3889, 250, None),
    ("Cambridge Common", -71.1209, 42.3768, 150, None),
    ("Linear Park", -71.1332, 42.3979, 250, None),
    ("Avon Hill (leafy residential)", -71.1255, 42.3800, 400, "sw"),
    ("Mid-Cambridge (residential)", -71.1080, 42.3730, 400, "sw"),
    ("Central Square", -71.1035, 42.3655, 300, "sw"),
    ("Kendall Square", -71.0865, 42.3628, 350, "sw"),
]
EXAMPLES = [
    ("Fresh Pond Pkwy", "Fresh Pond Pkwy", None),
    ("Alewife Brook Pkwy", "Alewife Brook Pkwy", None),
    ("Memorial Dr", "Memorial Dr (sidewalks)", None),
    ("Massachusetts Ave", "Mass Ave in Central Sq", (-71.1035, 42.3655, 350)),
    ("Massachusetts Ave", "Mass Ave, Porter to Arlington line", (-71.1330, 42.3960, 900)),
    ("Main St", "Main St in Kendall Sq", (-71.0865, 42.3628, 400)),
    ("Cambridge St", "Cambridge St", None),
    ("Brattle St", "Brattle St", None),
    ("Garden St", "Garden St", None),
    ("Hubbard Park Rd", "Hubbard Park Rd", None),
    ("Huron Ave", "Huron Ave", None),
    ("Concord Ave", "Concord Ave", None),
]


def proj(geom):
    return shapely.transform(geom, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def pm(lon, lat):
    return Point(*to_m(lon, lat))


def load_m(name):
    g = gpd.read_file(need(RAW / f"{name}.geojson", f"Fetch {name}."), engine="pyogrio")
    return g.to_crs(26986)


def masking(db):
    return 1 / (1 + np.exp((np.asarray(db, float) - MASK_MID) / MASK_SLOPE))


def patch_weight(a):
    return np.clip(np.log(np.maximum(a, 1) / P0) / np.log(P1 / P0), 0, 1)


def load_ebird():
    """Checklists from the cached GBIF records: {checklist: [loc, lat, lon, species set, hour]}."""
    files = sorted(EBIRD_DIR.glob("passerines_may_jun_*.json"))
    if not files:
        raise SystemExit("No eBird records. Run: .venv/bin/python scores/fetch_ebird.py 2022 2023 2024")
    cl = {}
    n_rec = 0
    for f in files:
        for ev, loc, lat, lon, sp, mo, day, tm in json.loads(f.read_text()):
            n_rec += 1
            if not ev:
                continue
            c = cl.setdefault(ev, [loc, lat, lon, set(), int(tm[:2]) if tm else -1])
            c[3].add(sp)
    return cl, n_rec, [f.name for f in files]


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    src = np.array([f["properties"]["src"] for f in segs])
    lines = np.array([proj(LineString(f["geometry"]["coordinates"])) for f in segs])
    seg_len = shapely.length(lines)
    n = len(ids)

    # ---- land cover ----
    os_ = load_m("open_space")
    name = os_.NAME.fillna("").astype(str)
    green_os = os_[os_.FCODE.isin(GREEN_FCODES) & ~name.str.contains(NOT_GREEN)]
    cem = load_m("cemeteries")
    veg = load_m("vegetation")
    wet = load_m("wetlands")
    wsys = wet.WTSYSTEM.fillna("")
    wet_green = wet[wsys.str.contains("|".join(WET_GREEN)) | (wsys == "") & ~wet.NAMELOCATI.fillna("").str.contains("Fenced")]
    wet_water = wet[wsys.str.contains("Unconsolidated|Unconcolidated|Perennial")]
    wb = load_m("water_bodies")
    wb_water = wb[wb.TYPE.isin(["WATER", "POND", "STREAM", "RETENT"])]
    wb_green = wb[wb.TYPE.isin(["WETAREA", "FWETAREA"])]
    os_water = os_[(os_.FCODE == 99) & (name == "Surface Water")]
    bld = load_m("buildings")
    st = load_m("street_centerlines")
    sname = st.Street.fillna("")
    cls = np.where(sname.apply(lambda s: any(k in s for k in FAST)), "parkway",
                   st.MajorRoad.map({1: "major", 2: "minor_arterial"}).fillna("local"))
    roads = shapely.buffer(st.geometry.values, np.array([HALF_WIDTH[c] for c in cls]), cap_style="flat")
    city = shapely.union_all(load_m("city_boundary").geometry.values)
    can = gpd.read_file(f"zip://{need(CANOPY_ZIP, 'Fetch tree_canopy_2024.')}", engine="pyogrio").to_crs(26986)
    crowns = shapely.make_valid(can.geometry.values)

    water = shapely.make_valid(np.concatenate([wb_water.geometry.values, wet_water.geometry.values, os_water.geometry.values]))
    wetv = shapely.make_valid(np.concatenate([wet_green.geometry.values, wb_green.geometry.values]))
    green = shapely.make_valid(np.concatenate([green_os.geometry.values, cem.geometry.values, veg.geometry.values]))
    print(f"{len(crowns):,} crowns, {len(green)} green polygons, {len(wetv)} vegetated wetlands, {len(water)} water polygons")

    # raster grid over the segments' extent + R
    b = shapely.total_bounds(lines)
    x0, y0, x1, y1 = b[0] - PAD, b[1] - PAD, b[2] + PAD, b[3] + PAD      # wide enough for eBird hotspots just outside
    W, Hh = int(np.ceil((x1 - x0) / RES)), int(np.ceil((y1 - y0) / RES))
    tf = from_origin(x0, y1, RES, RES)

    def rast(geoms, value=1):
        geoms = [g for g in geoms if g is not None and not g.is_empty]
        return rasterio.features.rasterize(((g, value) for g in geoms), out_shape=(Hh, W), transform=tf,
                                           fill=0, dtype="uint8")

    in_city = rast([city]).astype(bool)
    g_r = rast(green).astype(bool)
    road_r = rast(roads).astype(bool)
    bld_r = rast(bld.geometry.values).astype(bool)
    g_r &= ~road_r & ~bld_r                       # parkways inside DCR parkland, field houses
    c_r = rast(crowns).astype(bool) & in_city
    w_r = rast(wetv).astype(bool)
    o_r = rast(water).astype(bool) & ~w_r
    val = np.zeros((Hh, W), np.float32)
    val[o_r] = W_WATER
    val[g_r & ~in_city] = W_OUTSIDE
    val[g_r & in_city] = W_GRASS
    val[c_r | w_r] = 1.0
    val[road_r & ~c_r] = 0                       # roadway: no habitat, unless under canopy
    known = (in_city | g_r | w_r | o_r).astype(np.float32)
    val *= known
    print(f"grid {W} x {Hh} at {RES} m; habitat cells: canopy {c_r.mean():.1%}, green {g_r.mean():.1%}, "
          f"wet {w_r.mean():.1%}, water {o_r.mean():.1%}")

    rr = int(R / RES)
    yy, xx = np.mgrid[-rr:rr + 1, -rr:rr + 1]
    disk = (xx ** 2 + yy ** 2 <= rr ** 2).astype(np.float32)
    s_val = fftconvolve(val, disk, mode="same")
    s_known = fftconvolve(known, disk, mode="same")

    def sample(pts_xy):
        col = ((pts_xy[:, 0] - x0) / RES).astype(int)
        row = ((y1 - pts_xy[:, 1]) / RES).astype(int)
        ok = (col >= rr) & (col < W - rr) & (row >= rr) & (row < Hh - rr)
        col, row = np.clip(col, 0, W - 1), np.clip(row, 0, Hh - 1)
        return np.where(ok, s_val[row, col], 0), np.where(ok, s_known[row, col], 0)

    # sample points along each segment
    n_pts = np.maximum(1, np.ceil(seg_len / STEP).astype(int))
    owner = np.repeat(np.arange(n), n_pts)
    frac = np.concatenate([(np.arange(k) + 0.5) / k for k in n_pts])
    pts = shapely.line_interpolate_point(lines[owner], frac, normalized=True)
    sv, sk = sample(shapely.get_coordinates(pts))
    sum_v = np.bincount(owner, weights=sv, minlength=n)
    sum_k = np.bincount(owner, weights=sk, minlength=n)
    known_share = sum_k / (n_pts * disk.sum())
    hab = np.where(sum_k > 0, sum_v / np.maximum(sum_k, 1e-9), 0)
    measured = known_share >= MIN_KNOWN

    # ---- green areas (patches) ----
    gl = shapely.union_all(np.concatenate([green, wetv]))
    gl = shapely.difference(gl, shapely.union_all(shapely.make_valid(bld.geometry.values)))
    gl = shapely.difference(gl, shapely.union_all(roads))
    blobs = shapely.get_parts(shapely.buffer(shapely.union_all(shapely.buffer(gl, MERGE)), 0))
    comps = shapely.intersection(blobs, gl)
    comp_area = shapely.area(comps)
    keep = comp_area > 50
    comps, comp_area = comps[keep], comp_area[keep]
    named = np.concatenate([green_os.geometry.values, cem.geometry.values])
    names_ = list(green_os.NAME.fillna("")) + list(cem.NAME.fillna(""))
    ci, ni = shapely.STRtree(named).query(comps, predicate="intersects")
    comp_name, best = [""] * len(comps), np.zeros(len(comps))
    for c, k, a in zip(ci, ni, shapely.area(shapely.intersection(comps[ci], named[ni]))):
        if names_[k].strip() and a > best[c]:
            best[c], comp_name[c] = a, names_[k].strip()
    si, ci = shapely.STRtree(comps).query(lines, predicate="dwithin", distance=R)
    big = np.full(n, -1)
    order = np.lexsort((-comp_area[ci], si))
    first = np.r_[True, si[order][1:] != si[order][:-1]] if len(si) else np.array([], bool)
    big[si[order][first]] = ci[order][first]
    patch_a = np.where(big >= 0, comp_area[np.maximum(big, 0)], 0)
    P = patch_weight(patch_a)
    top_comps = sorted(range(len(comps)), key=lambda i: -comp_area[i])[:8]
    print("largest green areas: " + "; ".join(f"{comp_name[i] or '(unnamed)'} {comp_area[i] / 1e4:.1f} ha" for i in top_comps))

    # ---- street trees (canopy score) ----
    canj = json.loads(need(OUT / "canopy.json", "Run: .venv/bin/python scores/build_canopy.py").read_text())
    n_trees = np.array([canj[s]["extra"].get("trees", 0) for s in ids], float)
    row = ROW_BONUS * np.minimum(100 * n_trees / np.maximum(seg_len, 20) / ROW_FULL, 1)

    def habitat(h, p, r):
        return np.clip(W_HAB * np.minimum(h / HAB_FULL, 1) + W_PATCH * p + r, 0, 1)

    # border segments: neighbours' median hab
    mid = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    mi = np.flatnonzero(measured)
    oi, nb = shapely.STRtree(mid[mi]).query(mid[~measured], predicate="dwithin", distance=FILL_R)
    fill = np.full((~measured).sum(), float(np.median(hab[measured])))
    for k in np.unique(oi):
        fill[k] = np.median(hab[mi[nb[oi == k]]])
    hab[~measured] = fill
    H = habitat(hab, P, row)

    # ---- eBird evidence ----
    cl, n_rec, files = load_ebird()
    by_loc = defaultdict(list)
    loc_xy = {}
    hour_rich = defaultdict(list)
    for ev, (loc, lat, lon, sp, hr) in cl.items():
        by_loc[loc].append(len(sp))
        loc_xy.setdefault(loc, (lon, lat))
        if hr >= 0:
            hour_rich[hr].append(len(sp))
    locs = list(by_loc)
    l_n = np.array([len(by_loc[l]) for l in locs], float)
    l_med = np.array([np.median(by_loc[l]) for l in locs], float)
    lx, ly = to_m(np.array([loc_xy[l][0] for l in locs]), np.array([loc_xy[l][1] for l in locs]))
    l_pt = shapely.points(lx, ly)
    # habitat at each location: same raster, same 75 m disk, best spot within LOC_REACH (a hotspot pin
    # often sits in the middle of the pond or in the parking lot), patch within R + LOC_REACH
    offs = [(0, 0)] + [(d * np.cos(a), d * np.sin(a)) for d in (LOC_REACH / 2, LOC_REACH)
                       for a in np.linspace(0, 2 * np.pi, 8, endpoint=False)]
    l_hab = np.zeros(len(locs))
    lk0 = sample(np.column_stack([lx, ly]))[1]
    for dx, dy in offs:
        lv, lk = sample(np.column_stack([lx + dx, ly + dy]))
        l_hab = np.maximum(l_hab, np.where(lk >= MIN_KNOWN * disk.sum(), lv / np.maximum(lk, 1e-9), 0))
    lsi, lci = shapely.STRtree(comps).query(l_pt, predicate="dwithin", distance=R + LOC_REACH)
    l_pa = np.zeros(len(locs))
    np.maximum.at(l_pa, lsi, comp_area[lci])
    l_H = habitat(l_hab, patch_weight(l_pa), 0)
    inside_box = lk0 >= MIN_KNOWN * disk.sum()          # the pin itself must be on land we know
    fit = (l_n >= 3) & inside_box
    wts = np.sqrt(l_n[fit])
    A_ = np.column_stack([np.ones(fit.sum()), l_H[fit]])
    coef, *_ = np.linalg.lstsq(A_ * wts[:, None], np.log(l_med[fit]) * wts, rcond=None)
    resid = np.log(np.maximum(l_med, 1)) - (coef[0] + coef[1] * l_H)
    from scipy.stats import spearmanr
    rho = spearmanr(l_H[fit], l_med[fit]).statistic
    # smooth residuals to segments
    use = fit
    up, ur, un = l_pt[use], resid[use], l_n[use]
    sgi, lgi = shapely.STRtree(up).query(mid, predicate="dwithin", distance=EV_CUT)
    d = shapely.distance(mid[sgi], up[lgi])
    w = un[lgi] * np.exp(-0.5 * (d / EV_SIGMA) ** 2)
    sw_ = np.bincount(sgi, weights=w, minlength=n)
    swr = np.bincount(sgi, weights=w * ur[lgi], minlength=n)
    res_seg = swr / (sw_ + EV_PRIOR)
    E = np.clip(np.exp(EV_GAIN * res_seg), *EV_CLIP)
    print(f"eBird: {n_rec:,} records, {len(cl):,} checklists at {len(locs):,} locations ({fit.sum()} with 3+ checklists); "
          f"log(median species) = {coef[0]:.2f} + {coef[1]:.2f} H, Spearman {rho:.2f}")

    # ---- per period ----
    noise = json.loads(need(OUT / "noise.json", "Run: .venv/bin/python scores/build_noise.py").read_text())
    db = np.array([noise[s]["raw"] for s in ids], float)           # n x 6
    # Audibility is averaged hour by hour, not taken from the period's energy-average dB: in the early
    # period traffic at 5 am is half that at 6 am, and the loud hour would otherwise mask both.
    # Each hour's level = period level + 10 log10(hour's traffic share / period's mean share), floored.
    from build_noise import hourly_profile
    share = np.asarray(hourly_profile()[0], float)
    M = np.zeros_like(db)
    for j, p in enumerate(PERIODS):
        hrs = period_hours(p)
        floor = 37.0 if p["id"] == "night" else 42.0
        for h in hrs:
            off = 10 * np.log10(share[h] / share[hrs].mean())
            M[:, j] += masking(np.maximum(db[:, j] + off, floor)) / len(hrs)
    act = np.array([ACTIVITY[p["id"]] for p in PERIODS])
    He = np.clip(H * E, 0, 1)
    V = np.clip(He[:, None] * M * act[None, :], 0, 1)

    out = {}
    for k, sid in enumerate(ids):
        e = {"hab": round(float(H[k]), 2), "aud": [int(round(100 * x)) for x in M[k]]}
        if abs(E[k] - 1) >= 0.005:
            e["ev"] = round(float(E[k]), 2)
        if patch_a[k] >= 2e4:
            e["patch_ha"] = round(float(patch_a[k]) / 1e4, 1)
            if comp_name[big[k]]:
                e["patch"] = comp_name[big[k]]
        if not measured[k]:
            e["outside"] = 1
        out[sid] = {"v": [round(float(x), 2) for x in V[k]], "raw": [round(float(100 * x), 1) for x in V[k]], "extra": e}
    write_json(OUT / "birdsong.json", out)

    register({
        "id": "birdsong", "label": "Birdsong", "kind": "time_of_day", "unit": "birdsong index, 0-100",
        "high_means": "more birdsong audible", "file": "birdsong.json", "version": VERSION,
        "built": dt.date.today().isoformat(),
        "scale": "1 = path in large wooded or wet habitat, quiet, at the dawn chorus; 0 = no habitat, or traffic "
                 "louder than ~68 dB, or night. Spring and early summer (May-June)",
        "ends": ["Silent", "Birdsong"],
        "ticks": [[0, "none"], [0.25, "a little"], [0.5, "some"], [1, "dawn chorus"]],
        "ramp": ["#efe8e6", "#f5b9b0", "#e8737f", "#c03a5a", "#7a1838"],   # pale grey ... blush ... rose ... crimson ... wine
        "datasets": ["tree_canopy_2024", "open_space", "cemeteries", "vegetation", "wetlands", "water_bodies",
                     "buildings", "street_centerlines", "street_trees", "city_boundary", "gbif_ebird_occurrences",
                     "avg_daily_traffic_historical", "miovision_hourly_volumes"],
        "caveat": "Modelled from habitat within 75 m, masked by modelled traffic noise, times a fixed song-activity curve "
                  "for May-June; eBird checklists nudge it by at most 15%. Much quieter in winter. Night is near 0 everywhere.",
    })

    # ---- report ----
    cl_lines, cl_names = [], []
    for f in read_geojson(RAW / "street_centerlines.geojson"):
        g = shape(f["geometry"])
        for part in getattr(g, "geoms", [g]):
            cl_lines.append(proj(part)); cl_names.append(f["properties"].get("Street") or "")
    near = shapely.STRtree(cl_lines).query_nearest(mid, all_matches=False)[1]
    names = np.array([cl_names[k] for k in near])
    sw = src == "sidewalk_centerlines"
    pi = {p["id"]: j for j, p in enumerate(PERIODS)}
    f2 = lambda x: f"{x:.2f}"

    rows = []
    for j, p in enumerate(PERIODS):
        c = V[:, j]
        rows.append([p["label"], f"{p['hours'][0]}:00–{p['hours'][1]}:00", f"{act[j]:.2f}", f"{np.median(db[:, j]):.0f} dB",
                     f"{np.median(M[:, j]):.0%}", f2(np.median(c)), f2(np.percentile(c, 90)), f2(c.max()),
                     f"{np.mean(c >= 0.5):.1%}"])
    tables = [{"title": "By period (all segments)",
               "columns": ["Period", "Hours", "Song activity A", "Median traffic noise", "Median song audible M",
                           "Median v", "90th pct v", "Max v", "v ≥ 0.5"], "rows": rows,
               "note": "Song activity is a fixed curve for May–June; the periods differ by A and by the traffic noise of that period."}]

    rows = []
    for lo, hi in [(0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]:
        sel = (H >= lo) & (H < hi)
        if sel.any():
            rows.append([f"{lo:.1f}–{min(hi, 1):.1f}", f"{sel.sum():,}", f"{(sel & ~sw).sum():,}", f"{np.median(hab[sel]):.2f}",
                         f"{np.median(db[sel, pi['early']]):.0f} dB", f2(np.median(V[sel, pi['early']])),
                         f2(np.median(V[sel, pi['midday']]))])
    tables.append({"title": "Habitat H and what it becomes",
                   "columns": ["H", "Segments", "of which OSM paths", "Mean habitat value within 75 m", "Early noise",
                               "Median v early", "Median v midday"], "rows": rows})

    cols = ["early", "am", "midday", "pm", "evening"]
    wpolys = shapely.get_parts(shapely.union_all(water))
    charles = wpolys[np.argmax(shapely.area(wpolys))]                       # the largest water body: the Charles
    rows = []
    for nm, lon, lat, r, which in PLACES:
        if lon is not None:
            sel = shapely.distance(mid, pm(lon, lat)) <= r
        elif which.startswith("in:"):
            area_ = shapely.union_all([comps[i] for i in range(len(comps)) if which[3:] in comp_name[i]])
            sel = shapely.distance(mid, area_) <= 5
        else:
            sel = (shapely.distance(mid, charles) <= 40)
        if which == "path":
            sel &= ~sw
        elif which == "sw":
            sel &= sw
        if sel.any():
            rows.append([nm, f"{sel.sum()}", f2(np.median(H[sel])), f"{np.median(db[sel, pi['early']]):.0f} dB"]
                        + [f2(np.median(V[sel, pi[c]])) for c in cols])
    for s_, lab in [(True, "All city sidewalks"), (False, "All park and river paths (OSM)")]:
        sel = sw == s_
        rows.append([lab, f"{sel.sum():,}", f2(np.median(H[sel])), f"{np.median(db[sel, pi['early']]):.0f} dB"]
                    + [f2(np.median(V[sel, pi[c]])) for c in cols])
    tables.append({"title": "Places (median of the segments within the radius of a point)",
                   "columns": ["Place", "Segments", "Habitat H", "Noise early", "Early", "Morning peak", "Midday",
                               "Evening peak", "Evening"], "rows": rows,
                   "note": "Inside = midpoint within 5 m of the named green area. Riverbank: the riverside paths and the river-side sidewalk of Memorial Drive."})

    rows = []
    for st_, label, where in EXAMPLES:
        sel = (names == st_) & sw
        if where:
            sel &= shapely.distance(mid, pm(where[0], where[1])) <= where[2]
        if sel.any():
            rows.append([label, f"{sel.sum()}", f2(np.median(H[sel])), f"{np.median(db[sel, pi['early']]):.0f} / "
                         f"{np.median(db[sel, pi['am']]):.0f} dB", f"{np.median(M[sel, pi['am']]):.0%}",
                         f2(np.median(V[sel, pi['early']])), f2(np.median(V[sel, pi['am']])), f2(np.median(V[sel, pi['midday']])),
                         f2(np.percentile(V[sel, pi['early']], 90))])
    tables.append({"title": "Example streets (sidewalks only, median of the segments beside each)",
                   "columns": ["Street", "Segments", "Habitat H", "Noise early / morning peak", "Song audible, morning peak",
                               "v early", "v morning peak", "v midday", "90th pct v early"], "rows": rows})

    # eBird check
    rows = []
    for lo, hi in [(0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]:
        sel = fit & (l_H >= lo) & (l_H < hi)
        if sel.any():
            rows.append([f"{lo:.1f}–{min(hi, 1):.1f}", f"{sel.sum()}", f"{int(l_n[sel].sum()):,}",
                         f"{np.median(l_med[sel]):.0f}", f"{np.average(l_med[sel], weights=l_n[sel]):.1f}"])
    tables.append({"title": "eBird check: passerine species per checklist by the habitat H at the checklist's location",
                   "columns": ["Location's H", "Locations (3+ checklists)", "Checklists", "Median of location medians",
                               "Checklist-weighted mean"], "rows": rows,
                   "note": f"May–June {', '.join(f[19:23] for f in files)}, Passeriformes. Spearman correlation of H with a location's "
                           f"median species per checklist: {rho:.2f}. Fit: log(median species) = {coef[0]:.2f} + {coef[1]:.2f} × H."})
    top = np.argsort(-l_n)[:10]
    rows = []
    for i in top:
        k = int(np.argmin(shapely.distance(mid, l_pt[i])))
        rows.append([locs[i], f"{loc_xy[locs[i]][1]:.4f}, {loc_xy[locs[i]][0]:.4f}", f"{int(l_n[i]):,}",
                     f"{l_med[i]:.0f}"] + ([f2(l_H[i]), f"{resid[i]:+.2f}"] if inside_box[i] else ["outside the land-cover data", "not used"])
                    + [f2(E[k])])
    tables.append({"title": "The ten busiest eBird locations (observer bias: record counts are not used)",
                   "columns": ["eBird location", "Lat, lon", "Checklists", "Median passerine species", "H there",
                               "Residual (log)", "E on the nearest segment"], "rows": rows})
    rows = []
    for hr in range(4, 22):
        if len(hour_rich[hr]) >= 30:
            per = next((p["label"] for p in PERIODS if hr in (list(range(*p["hours"])) if p["hours"][0] < p["hours"][1] else [])), "Night")
            rows.append([f"{hr}:00", per, f"{len(hour_rich[hr]):,}", f"{np.mean(hour_rich[hr]):.1f}"])
    tables.append({"title": "eBird check: passerine species per checklist by start hour (all locations)",
                   "columns": ["Start", "Period", "Checklists", "Mean species"], "rows": rows,
                   "note": "Detections, not song only, and birders choose when to go; a rough check on the activity curve, not its source."})

    facts = {"segments": f"{n:,}", "season": "May–June (leaf-on, breeding song)",
             "habitat radius": f"{R} m, raster {RES:g} m",
             "segments outside Cambridge (habitat filled in)": f"{(~measured).sum():,}",
             "eBird": f"{n_rec:,} passerine records, {len(cl):,} checklists, {len(locs):,} locations",
             "evidence multiplier E": f"{np.mean(E != 1):.0%} of segments nudged; range {E.min():.2f}–{E.max():.2f}, "
                                      f"middle half {np.percentile(E, 25):.2f}–{np.percentile(E, 75):.2f}",
             "habitat-richness correlation (Spearman)": f"{rho:.2f}",
             "v ≥ 0.5 in the early period": f"{np.mean(V[:, pi['early']] >= 0.5):.1%}",
             "v under 0.1 in the morning peak": f"{np.mean(V[:, pi['am']] < 0.1):.1%}"}
    write_json(OUT / "birdsong_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                              "facts": facts, "tables": tables})
    print("; ".join(f"{k}: {x}" for k, x in facts.items()))
    for t in tables:
        print(f"\n{t['title']}\n  " + " | ".join(t["columns"]))
        for r_ in t["rows"]:
            print("  ", " | ".join(r_))
        if t.get("note"):
            print("  ", t["note"])
    # top segments early, for the write-up
    o = np.argsort(-V[:, pi["early"]])[:15]
    print("\nTop early:", [(names[k], src[k], round(float(V[k, 0]), 2), round(float(H[k]), 2), int(db[k, 0])) for k in o])


if __name__ == "__main__":
    main()
