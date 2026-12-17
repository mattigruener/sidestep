"""Traffic safety score: how safe each segment is to walk with respect to motor traffic (not crime).

Half the score is the record: pedestrian and bicycle crashes the Cambridge Police recorded near the
segment in 2018-2025, smoothed over 100 m, serious and fatal crashes counted three times. The other
half is the street itself: the class of the street you walk beside (or, on a crosswalk, the street
you cross, and whether the crossing has a signal), nudged by measured 85th-percentile speeds and
softened by a separated bike lane between sidewalk and traffic. Paths away from any street get no
street risk, and their crash record fades out with distance from the road.

  * Crashes: Police crash records with "May involve pedestrian/cyclist", a first harmful event of
    "collision with pedestrian/pedalcycle", or a non-motorist of type pedestrian/cyclist. Placed by
    their coordinates when the record has them (about a third) and otherwise at the intersection of
    the street and the cross street (or "near" street), found on the city's street centerlines.
    Weight: a crash with a fatal or serious injury (P1 or P2) = 3, other crashes = 1; a crash
    involving only a cyclist counts half in the risk (raw counts it fully).
  * Kernel: w = 1 - (d/100 m)^2 for crashes within 100 m of the segment line. Rate per km per year
    = sum(w) / ((segment length + 133 m) / 1000) / years: 133 m is the kernel's integral along a
    straight street, so a crash rate that is even along a street reads at its true per-km value.
  * Crash risk = min(1, weighted rate / C_HI). Street risk = class risk (parkway 1, major 0.7, minor
    arterial 0.45, local 0.15; crossing without a signal x1.0 plus 0.1, with a signal x0.55),
    + speed nudge, x0.75 with a separated bike lane, 0 for paths more than 50 m from a street.
  * v = 1 - (0.5 crash risk + 0.5 street risk), clipped to 0-1. raw = pedestrian + bicycle crashes
    per km of street per year nearby (unweighted). v is null outside Cambridge (no crash data).

Output: data/out/scores/safety.json  {segment id: {"v": 0-1 (1 = safest), "raw": crashes/km/yr, "extra": {...}}}
Run from the repository root:  .venv/bin/python scores/build_safety.py
"""
from __future__ import annotations

import collections
import datetime as dt
import hashlib
import re

import numpy as np
import pandas as pd
import shapely
from shapely.geometry import LineString, Point, shape

from common import OUT, RAW, load_segments, need, read_geojson, register, to_m, write_json

VERSION = "0.1"
YEARS = list(range(2018, 2026))     # 8 full years; 2026 is partial
R = 100.0                           # m: crash kernel radius
KERNEL_LEN = 4 * R / 3              # integral of 1 - (d/R)^2 over -R..R
SEVERE_W, BIKE_W = 3.0, 0.5
C_HI = 12.0                         # weighted crashes per km per year at which crash risk = 1
CLASS_RISK = {"parkway": 1.0, "major": 0.7, "minor_arterial": 0.45, "local": 0.15}
SIGNAL_R = 30                       # m: a signal this close to a crossing controls it
UNSIG_ADD, SIG_MULT = 0.10, 0.55
SEP_BIKE_MULT = 0.75
NEAR_ST = 20                        # m: within this of a street centerline, full exposure
FAR_ST = 50                         # m: beyond this, no street risk and no crash exposure
SPEED_PER_MPH, SPEED_MIN, SPEED_MAX = 0.015, -0.06, 0.12
SPEED_R = 250                       # m: speed studies on the same street within this distance
SPEED_SINCE = "2000"                # older studies (back to 1953) are left out
CYCLEWAY_ADD = 0.05
FAST = ("Pkwy", "Hwy", "Tpk", "Memorial Dr", "Greenough Blvd", "Land Blvd")
FETCH = "Fetch with place_data/scripts/fetch.py --only crashes,traffic_signals,speed_studies,bike_facilities"
SEVERE = {"FATAL INJURY", "SUSPECTED SERIOUS INJURY", "NON FATAL INJURY - INCAPACITATING"}


def proj(g):
    return shapely.transform(g, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def road_class(p) -> str:
    name = p.get("Street") or ""
    if any(k in name for k in FAST):
        return "parkway"
    return {1: "major", 2: "minor_arterial"}.get(p.get("MajorRoad"), "local")


# ---- street names ---------------------------------------------------------------------------
SUFFIX = {"STREET": "ST", "ST": "ST", "AVENUE": "AVE", "AVE": "AVE", "AV": "AVE", "ROAD": "RD", "RD": "RD",
          "PARKWAY": "PKWY", "PKWY": "PKWY", "PKY": "PKWY", "DRIVE": "DR", "DR": "DR", "PLACE": "PL", "PL": "PL",
          "SQUARE": "SQ", "SQ": "SQ", "BOULEVARD": "BLVD", "BLVD": "BLVD", "TERRACE": "TER", "TER": "TER",
          "TERR": "TER", "LANE": "LN", "LN": "LN", "COURT": "CT", "CT": "CT", "HIGHWAY": "HWY", "HWY": "HWY",
          "CIRCLE": "CIR", "CIR": "CIR", "WAY": "WAY", "PARK": "PK", "PK": "PK", "TURNPIKE": "TPK", "TPK": "TPK",
          "BRIDGE": "BRIDGE", "BR": "BRIDGE"}
PREFIX = {"MT": "MOUNT", "MASS": "MASSACHUSETTS", "MSGR": "MONSIGNOR", "N": "NORTH", "S": "SOUTH", "E": "EAST",
          "W": "WEST", "1ST": "FIRST", "2ND": "SECOND", "3RD": "THIRD", "4TH": "FOURTH", "5TH": "FIFTH",
          "6TH": "SIXTH", "7TH": "SEVENTH", "8TH": "EIGHTH", "JOHN F KENNEDY": "JFK"}


def norm(s) -> tuple[str, str] | None:
    """(base, suffix) of a street name, e.g. 'MASS AVENUE' -> ('MASSACHUSETTS', 'AVE')."""
    if not isinstance(s, str):
        return None
    s = s.upper().replace("&AMP;", "&").split("/")[0].split("&")[0]
    s = re.sub(r"[.,'`]", "", s)
    s = re.sub(r"^\d+[A-Z]?\s+", "", s.strip())             # leading house number
    s = s.replace("JOHN F KENNEDY", "JFK").replace("MEMORIAL DRIVE", "MEMORIAL DR")
    w = s.split()
    if not w:
        return None
    w = [PREFIX.get(x, x) for x in w]
    suf = ""
    if len(w) > 1 and w[-1] in SUFFIX:
        suf = SUFFIX[w.pop()]
    base = " ".join(w)
    return (base, suf) if base else None


class Streets:
    def __init__(self, feats):
        self.lines, self.props, by_full, by_base = [], [], collections.defaultdict(list), collections.defaultdict(list)
        for f in feats:
            if not f.get("geometry"):
                continue
            g = proj(shape(f["geometry"]))
            for part in getattr(g, "geoms", [g]):
                i = len(self.lines)
                self.lines.append(part); self.props.append(f["properties"])
                k = norm(f["properties"].get("Street"))
                if k:
                    by_full[k].append(i); by_base[k[0]].append(i)
        self.by_full, self.by_base = by_full, by_base
        self.cls = np.array([road_class(p) for p in self.props])
        self.name = np.array([p.get("Street") or "" for p in self.props])
        self.arr = np.array(self.lines, dtype=object)
        self.tree = shapely.STRtree(self.arr)
        self._geom = {}

    def geom(self, s):
        k = norm(s)
        if not k:
            return None
        if k in self._geom:
            return self._geom[k]
        idx = self.by_full.get(k) if k[1] else None
        if not idx:
            idx = self.by_base.get(k[0])
        if not idx and k[0].endswith(" ST"):
            idx = self.by_base.get(k[0][:-3])
        g = shapely.union_all(self.arr[idx]) if idx else None
        self._geom[k] = g
        return g

    def meet(self, a, b, tol=25.0):
        ga, gb = self.geom(a), self.geom(b)
        if ga is None or gb is None:
            return None
        if shapely.distance(ga, gb) > tol:
            return None
        return shapely.shortest_line(ga, gb).interpolate(0.5, normalized=True)


# ---- crashes --------------------------------------------------------------------------------
def crashes(st: Streets):
    d = pd.read_csv(need(RAW / "crashes.csv", FETCH), low_memory=False)
    t = pd.to_datetime(d["Date Time"], format="%m/%d/%Y %I:%M:%S %p", errors="coerce")
    fhe = d["First Harmful Event"].fillna("").astype(str)
    desc = d["P1 Non Motorist Desc"].fillna("").astype(str) + "|" + d["P2 Non Motorist Desc"].fillna("").astype(str)
    ped = (d["May Involve Pedestrian"] == 1) | fhe.str.contains("PEDESTRIAN") | desc.str.contains(r"\bPEDESTRIAN")
    bike = (d["May involve cyclist"] == 1) | fhe.str.contains("PEDALCYCLE") | desc.str.contains("CYCLIST")
    sel = (ped | bike) & t.dt.year.isin(YEARS)
    d, t, ped = d[sel].copy(), t[sel], ped[sel]
    inj = d["P1 Injury"].fillna("").astype(str).str.strip() + "|" + d["P2 Injury"].fillna("").astype(str).str.strip()
    severe = inj.apply(lambda s: any(x in SEVERE for x in s.split("|")))
    fatal = inj.str.contains("FATAL INJURY") & ~inj.str.contains("NON FATAL")
    xy = d["Location"].fillna("").astype(str).str.extract(r"\((4\d\.\d+),\s*(-7\d\.\d+)\)").astype(float)
    pts, how = [], []
    for k, (_, r) in enumerate(d.iterrows()):
        lat, lon = xy.iloc[k, 0], xy.iloc[k, 1]
        if not np.isnan(lat):
            pts.append(Point(*to_m(lon, lat))); how.append("coordinates"); continue
        p = None
        for other in ("Cross Street", "Intersection Name 2", "Near Street"):
            p = st.meet(r["Street Name"], r[other])
            if p is not None:
                break
        pts.append(p)
        how.append(("intersection of street and cross street" if other != "Near Street" else
                    "intersection of street and 'near' street") if p is not None else "not placed")
    return pd.DataFrame({"year": t.dt.year.values, "ped": ped.values, "severe": severe.values, "fatal": fatal.values,
                         "geom": pts, "how": how})


def sidewalk_types() -> dict:
    """Hash key of each city sidewalk line (as in segments.py) -> TYPE (SIDEWALK, CWALK-CL, PFOOTPATH-CL)."""
    out, seen = {}, set()
    for f in read_geojson(RAW / "sidewalk_centerlines.geojson"):
        g = f["geometry"]
        parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
        for coords in parts:
            if len(coords) < 2:
                continue
            key = hashlib.sha1(";".join(f"{x:.5f},{y:.5f}" for x, y in coords).encode()).hexdigest()[:8]
            while key in seen:
                key = hashlib.sha1(key.encode()).hexdigest()[:8]
            seen.add(key)
            out[key] = f["properties"].get("TYPE")
    return out


def main() -> None:
    segs = load_segments()
    ids = [f["properties"]["id"] for f in segs]
    src = np.array([f["properties"]["src"] for f in segs])
    kind = np.array([f["properties"]["kind"] for f in segs])
    lines = np.array([proj(LineString(f["geometry"]["coordinates"])) for f in segs], dtype=object)
    seg_len = shapely.length(lines)
    mids = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    n = len(ids)
    types = sidewalk_types()
    swtype = np.array([types.get(i.split("_")[1], "") if i.startswith("sw_") else "osm" for i in ids])

    st = Streets(read_geojson(need(RAW / "street_centerlines.geojson", "Fetch street_centerlines.")))

    # ---- street beside / crossed --------------------------------------------------------------
    near_i, near_d = st.tree.query_nearest(mids, return_distance=True, all_matches=False)
    near_i = near_i[1]
    cls_near = st.cls[near_i]
    si, ri = st.tree.query(lines, predicate="intersects")
    rank = {"local": 0, "minor_arterial": 1, "major": 2, "parkway": 3}
    cross_cls = np.full(n, "", dtype=object)
    for s, r in zip(si, ri):
        c = st.cls[r]
        if not cross_cls[s] or rank[c] > rank[cross_cls[s]]:
            cross_cls[s] = c
    cwalk_free = int(((swtype == "CWALK-CL") & (cross_cls == "")).sum())
    crossing = (cross_cls != "") | (swtype == "CWALK-CL")
    cross_cls[crossing & (cross_cls == "")] = cls_near[crossing & (cross_cls == "")]
    street_cls = np.where(crossing, cross_cls, cls_near)

    sig = read_geojson(need(RAW / "traffic_signals.geojson", FETCH))
    sig_pts = np.array([Point(*to_m(*f["geometry"]["coordinates"][:2])) for f in sig if f.get("geometry")], dtype=object)
    sig_d = shapely.STRtree(sig_pts).query_nearest(lines, return_distance=True, all_matches=False)[1]
    signal = crossing & (sig_d <= SIGNAL_R)

    # separated bike lanes beside a sidewalk
    bf = read_geojson(need(RAW / "bike_facilities.geojson", FETCH))
    sep = [proj(shape(f["geometry"])) for f in bf if f.get("geometry")
           and "Separated" in (f["properties"].get("FacilityType") or "")]
    bi = shapely.STRtree(np.array(sep, dtype=object)).query(mids, predicate="dwithin", distance=12)[0]
    sep_bike = np.zeros(n, bool); sep_bike[bi] = True
    sep_bike &= ~crossing

    # 85th-percentile speeds, matched to the street they were measured on
    sp = read_geojson(need(RAW / "speed_studies.geojson", FETCH))
    sp_pts, sp_v, sp_st = [], [], []
    for f in sp:
        p, v = f["properties"], f["properties"].get("SPEED_85TH")
        if not f.get("geometry") or not v or (p.get("DATE") or "") < SPEED_SINCE:
            continue
        pt = Point(*to_m(*f["geometry"]["coordinates"][:2]))
        k = norm(p.get("STREET"))
        cand = st.tree.query(pt, predicate="dwithin", distance=40)
        cand = [c for c in cand if k and norm(st.name[c]) and norm(st.name[c])[0] == k[0]]
        if not cand:
            continue
        sp_pts.append(pt); sp_v.append(float(v)); sp_st.append(st.name[cand[0]])
    sp_v, sp_st = np.array(sp_v), np.array(sp_st)
    sp_dates = sorted(f["properties"]["DATE"] for f in sp if (f["properties"].get("DATE") or "") >= SPEED_SINCE)
    s85 = np.full(n, np.nan)
    if sp_pts:
        a, b = shapely.STRtree(np.array(sp_pts, dtype=object)).query(mids, predicate="dwithin", distance=SPEED_R)
        street_name_seg = st.name[near_i]
        ok = sp_st[b] == street_name_seg[a]
        df = pd.DataFrame({"s": a[ok], "v": sp_v[b[ok]]}).groupby("s")["v"].median()
        s85[df.index.values] = df.values
    speed_adj = np.where(np.isnan(s85), 0.0, np.clip((s85 - 30) * SPEED_PER_MPH, SPEED_MIN, SPEED_MAX))

    # street risk
    off = np.clip((FAR_ST - near_d) / (FAR_ST - NEAR_ST), 0, 1)        # 1 beside a street, 0 far from any
    base = np.array([CLASS_RISK[c] for c in street_cls])
    srisk = np.where(crossing, np.where(signal, base * SIG_MULT, base + UNSIG_ADD), base)
    srisk = srisk + np.where(crossing, 0.0, speed_adj)
    srisk = np.where(sep_bike, srisk * SEP_BIKE_MULT, srisk)
    srisk = np.clip(srisk * np.where(crossing, 1.0, off), 0, 1)
    srisk = np.clip(srisk + np.where(kind == "cycleway", CYCLEWAY_ADD, 0.0), 0, 1)

    # ---- crash exposure ---------------------------------------------------------------------
    cr = crashes(st)
    placed = cr[cr.geom.notna()].reset_index(drop=True)
    cpts = np.array(placed.geom.tolist(), dtype=object)
    ci, sj = shapely.STRtree(cpts).query(lines, predicate="dwithin", distance=R)
    dd = shapely.distance(cpts[sj], lines[ci])
    w = 1 - (dd / R) ** 2
    sev_w = np.where(placed.severe.values[sj], SEVERE_W, 1.0) * np.where(placed.ped.values[sj], 1.0, BIKE_W)
    norm_km = (seg_len + KERNEL_LEN) / 1000 * len(YEARS)
    rate = np.bincount(ci, weights=w, minlength=n) / norm_km
    rate_w = np.bincount(ci, weights=w * sev_w, minlength=n) / norm_km
    exposure = np.where(crossing, 1.0, off)
    crisk = np.clip(rate_w * exposure / C_HI, 0, 1)
    d25 = dd <= 25
    n25 = np.bincount(ci[d25], minlength=n)
    sev25 = np.bincount(ci[d25], weights=placed.severe.values[sj][d25].astype(float), minlength=n)

    risk = 0.5 * crisk + 0.5 * srisk
    v = np.clip(1 - risk, 0, 1)

    city = proj(shape(read_geojson(need(RAW / "city_boundary.geojson", "Fetch city_boundary."))[0]["geometry"]))
    inside = shapely.contains(city.buffer(15), mids)

    out = {}
    for k, sid in enumerate(ids):
        extra = {"crash": round(float(crisk[k]), 2), "street": round(float(srisk[k]), 2), "n25": int(n25[k])}
        if sev25[k]:
            extra["severe25"] = int(sev25[k])
        if crossing[k]:
            extra["cross"] = "signal" if signal[k] else "no signal"
        extra["cls"] = street_cls[k] if off[k] > 0 or crossing[k] else "off-street"
        if not np.isnan(s85[k]):
            extra["s85"] = int(round(s85[k]))
        if sep_bike[k]:
            extra["sep_bike"] = 1
        if kind[k] == "cycleway":
            extra["bikes"] = 1
        if not inside[k]:
            extra["unsure"] = "outside Cambridge"
        out[sid] = {"v": round(float(v[k]), 2) if inside[k] else None, "raw": round(float(rate[k]), 1), "extra": extra}
    write_json(OUT / "safety.json", out)

    register({
        "id": "safety", "label": "Traffic safety", "kind": "static",
        "unit": "pedestrian and bicycle crashes per km of street per year nearby", "high_means": "fewer recorded crashes and calmer traffic",
        "file": "safety.json", "version": VERSION, "built": dt.date.today().isoformat(),
        "scale": "1 = a path away from traffic with no crash record; 0 = crash hot spot beside or across a fast, "
                 "busy road. Half crash record 2018-2025, half street type (class, crossing, signal, speed, bike lane)",
        "ends": ["More crashes, busier traffic", "Fewer crashes, calmer traffic"],
        "ticks": [[0, "More crashes"], [0.5, "Mixed"], [1, "Fewer crashes"]],
        "ramp": ["#7a2e0e", "#b5652a", "#b9b0a2", "#4f8a8b", "#0b4f4a"],   # v = 0 (more crashes, brick) ... 1 (fewer crashes, deep teal)
        "datasets": ["crashes", "street_centerlines", "traffic_signals", "speed_studies", "bike_facilities",
                     "sidewalk_centerlines"],
        "caveat": "Crash counts follow exposure: busy places have more people and more crashes, so a high count "
                  "is not a per-walker risk. About traffic only, not personal safety or crime.",
    })

    # ---- report -----------------------------------------------------------------------------
    w_len = np.maximum(seg_len, 1e-6)
    ins = inside
    tot = w_len[ins].sum()
    tables = []
    bands = [(0.9, 1.01, "0.9–1.0 (safest)"), (0.8, 0.9, "0.8–0.9"), (0.7, 0.8, "0.7–0.8"), (0.6, 0.7, "0.6–0.7"),
             (0.5, 0.6, "0.5–0.6"), (0.4, 0.5, "0.4–0.5"), (0, 0.4, "under 0.4 (riskiest)")]
    rows = []
    for lo, hi, lab in bands:
        s = ins & (v >= lo) & (v < hi)
        rows.append([lab, f"{int(s.sum()):,}", f"{w_len[s].sum() / tot:.0%}"])
    rows.append(["no score (outside Cambridge)", f"{int((~ins).sum()):,}", "–"])
    tables.append({"title": "Distribution of the score", "columns": ["Score", "Segments", "Share of length"],
                   "rows": rows})

    rows = []
    for name, s in [("Beside a parkway", ~crossing & (street_cls == "parkway") & (off > 0)),
                    ("Beside a major road", ~crossing & (street_cls == "major") & (off > 0)),
                    ("Beside a minor arterial", ~crossing & (street_cls == "minor_arterial") & (off > 0)),
                    ("Beside a local street", ~crossing & (street_cls == "local") & (off > 0)),
                    ("Crossing, with signal", crossing & signal),
                    ("Crossing, no signal: major road or parkway", crossing & ~signal & np.isin(street_cls, ["major", "parkway"])),
                    ("Crossing, no signal: minor arterial", crossing & ~signal & (street_cls == "minor_arterial")),
                    ("Crossing, no signal: local street", crossing & ~signal & (street_cls == "local")),
                    ("Off-street (over 50 m from a street)", ~crossing & (off == 0))]:
        s = s & ins
        if not s.any():
            continue
        rows.append([name, f"{int(s.sum()):,}", f"{np.median(rate[s]):.1f}", f"{np.mean(crisk[s]):.2f}",
                     f"{np.mean(srisk[s]):.2f}", f"{np.average(v[s], weights=w_len[s]):.2f}"])
    tables.append({"title": "By kind of street",
                   "columns": ["Where", "Segments", "Median crashes/km/yr", "Crash risk (mean)", "Street risk (mean)",
                               "Score (length-weighted)"], "rows": rows,
                   "note": "Crossings: segments that cross a street centerline, or the city's crosswalk lines "
                           f"(CWALK-CL). Signal: a traffic signal within {SIGNAL_R} m."})

    seg_name = st.name[near_i]
    def place(lon, lat, r=150):
        p = Point(*to_m(lon, lat))
        return shapely.distance(mids, p) <= r
    examples = [
        ("Mass Ave, Central Sq", (seg_name == "Massachusetts Ave") & place(-71.1036, 42.3653, 250)),
        ("Mass Ave, Harvard Sq", (seg_name == "Massachusetts Ave") & place(-71.1190, 42.3736, 250)),
        ("Mass Ave, Porter Sq", (seg_name == "Massachusetts Ave") & place(-71.1190, 42.3884, 250)),
        ("Cambridge St", seg_name == "Cambridge St"), ("Broadway", seg_name == "Broadway"),
        ("Memorial Dr", seg_name == "Memorial Dr"), ("Alewife Brook Pkwy", seg_name == "Alewife Brook Pkwy"),
        ("Fresh Pond Pkwy", seg_name == "Fresh Pond Pkwy"), ("Brattle St", seg_name == "Brattle St"),
        ("Hampshire St", seg_name == "Hampshire St"), ("Hurley St", seg_name == "Hurley St"),
        ("Berkshire St", seg_name == "Berkshire St"), ("Fayerweather St", seg_name == "Fayerweather St"),
        ("Park paths (OSM, not cycleways)", (src == "osm_paths") & (kind != "cycleway")),
        ("Cycleways (OSM, shared with bikes)", kind == "cycleway"),
        ("Fresh Pond (paths within 600 m)", (src == "osm_paths") & place(-71.1450, 42.3850, 600)),
    ]
    rows = []
    for lab, s in examples:
        s = s & ins
        if not s.any():
            continue
        rows.append([lab, f"{int(s.sum())}", f"{np.median(rate[s]):.1f}", f"{int(n25[s].sum())}",
                     f"{np.mean(crossing[s]):.0%}", f"{np.average(v[s], weights=w_len[s]):.2f}",
                     f"{v[s].min():.2f}–{v[s].max():.2f}"])
    tables.append({"title": "Example streets and places",
                   "columns": ["Place", "Segments", "Median crashes/km/yr", "Crash records within 25 m (sum)",
                               "Crossings", "Score (length-weighted)", "Range"], "rows": rows,
                   "note": "Streets: segments whose nearest centerline has that name. Squares: Mass Ave segments "
                           "within 250 m of the square. Crash records within 25 m are summed over segments, so a "
                           "crash between two sidewalks counts twice."})

    rows = []
    for y in YEARS:
        s = cr.year == y
        rows.append([str(y), f"{int(s.sum())}", f"{int((s & cr.ped).sum())}", f"{int((s & ~cr.ped).sum())}",
                     f"{int((s & cr.severe).sum())}", f"{int((s & cr.fatal).sum())}",
                     f"{(cr.geom[s].notna()).mean():.0%}"])
    tables.append({"title": "Pedestrian and bicycle crashes used, by year",
                   "columns": ["Year", "Crashes", "Pedestrian involved", "Cyclist only", "Fatal or serious injury",
                               "Fatal", "Placed on the map"], "rows": rows,
                   "note": "2020–2021 are low (pandemic traffic). Severity is the worse of the first two people listed."})
    hc = cr.how.value_counts()
    tables.append({"title": "How crashes were placed", "columns": ["Method", "Crashes"],
                   "rows": [[k, f"{c:,}"] for k, c in hc.items()]})

    hot = ins & (crisk >= 0.99)
    cnt = collections.Counter(seg_name[hot])
    tables.append({"title": "Streets with the most segments at the crash-risk cap",
                   "columns": ["Nearest street", "Segments"],
                   "rows": [[s or "(no name)", f"{c}"] for s, c in cnt.most_common(10)],
                   "note": f"Cap: {C_HI:g} severity-weighted crashes per km per year (serious = {SEVERE_W:g}, cyclist only = {BIKE_W:g})."})

    facts = {
        "segments": f"{n:,}", "years": f"{YEARS[0]}–{YEARS[-1]} ({len(YEARS)} full years)",
        "pedestrian/bicycle crashes in those years": f"{len(cr):,}",
        "placed on the map": f"{cr.geom.notna().mean():.0%}",
        "with fatal or serious injury": f"{int(cr.severe.sum())} ({int(cr.fatal.sum())} fatal)",
        "median crashes per km per year (sidewalks)": f"{np.median(rate[ins & (src == 'sidewalk_centerlines')]):.1f}",
        "90th percentile": f"{np.percentile(rate[ins], 90):.1f}",
        "segments at the crash-risk cap": f"{np.mean(crisk[ins] >= 0.99):.1%}",
        "crossing segments": f"{int(crossing.sum()):,} ({int((crossing & signal).sum()):,} signalised)",
        "segments beside a separated bike lane": f"{int(sep_bike.sum()):,}",
        "speed studies used": f"{len(sp_v)} points, {sp_dates[0][:4]}–{sp_dates[-1][:4]} (median {sp_dates[len(sp_dates) // 2][:4]})",
        "segments with a speed study on their street": f"{int((~np.isnan(s85)).sum()):,}",
        "crossing segments by source": ", ".join(f"{k} {c}" for k, c in collections.Counter(
            {"CWALK-CL": "city crosswalk line", "SIDEWALK": "city sidewalk line", "PFOOTPATH-CL": "city footpath line",
             "osm": "OSM path"}.get(t, t) for t in swtype[crossing]).most_common()),
        "length-weighted mean score": f"{np.average(v[ins], weights=w_len[ins]):.2f}",
        "segments with no score (outside Cambridge)": f"{int((~ins).sum())}",
    }
    write_json(OUT / "safety_report.json", {"version": VERSION, "built": dt.date.today().isoformat(),
                                            "facts": facts, "tables": tables})
    print("; ".join(f"{k}: {x}" for k, x in facts.items()))
    print("sidewalk TYPE of crossings:", collections.Counter(swtype[crossing]),
          "| CWALK not intersecting:", cwalk_free)
    print("rate_w percentiles 50/75/90/95/99:", np.percentile(rate_w[ins], [50, 75, 90, 95, 99]).round(1))
    for t in tables:
        print(f"\n{t['title']}")
        for row in t["rows"]:
            print("  ", " | ".join(str(x) for x in row))


if __name__ == "__main__":
    main()
