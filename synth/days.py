"""Step 5: a full weekday for everyone who lives and works in Cambridge, with
every stop placed on a real destination, then the boundary cut.

    python3 synth/days.py
      -> data/out/synth/days_journeys.csv (all synthetic journeys, kept or cut)
         data/out/synth/days_persons.csv  (one row per person: donor, kept?)

For each person (after the Harvard/MIT spreading, those whose workplace is in
Cambridge):
1. Day pattern: an NHTS 2022 weekday diary of a worker who goes to work and
   starts and ends the day at home, drawn with the NHTS person weights from
   the most specific cell with at least MIN_DONORS donors:
     heavy-rail metros: children x age band x car/non-car commute
     heavy-rail metros: children x car/non-car
     all metros:        children x car/non-car
     all metros:        children
   The diary gives the order and purpose of stops and departure times.
2. Modes: tours that include work use the person's commute mode; a side trip
   from work (lunch, errand) is walked if the donor's leg was 1.6 km or less;
   tours that don't include work take the mode of a random NHTS non-work
   journey of similar length from the densest heavy-rail-metro neighbourhoods
   by people with the same car ownership (none / some).
   Transit must stay inside Cambridge and beat walking: a transit commuter
   without such a ride gets a new commute mode from their own model
   probabilities; any other transit leg without one is walked (up to 2 km)
   or cycled/driven.
3. Distance of each leg to a new place: drawn from NHTS weekday journeys from
   homes in the densest block groups (HBPPOPDN 6+) of heavy-rail metros, for
   that purpose and mode (mode only if fewer than 10), outliers dropped.
4. Destination: candidates within 30 km of Cambridge, chosen with probability
   proportional to attraction x a log-normal kernel around that distance:
     jobs by sector (LODES 2024 workplace file) for shopping (retail), meals
     (food), health, errands, recreation, community, work-related etc.;
     homes (LODES 2024 residence file) for visits;
     drop-offs/pick-ups: childcare centres if the youngest child is under 6
     (Cambridge's 87 listed facilities; outside the city, a proxy in
     proportion to residents at Cambridge's facilities-per-resident rate),
     schools if 6-17 (MassGIS PK-12 schools), otherwise homes or workplaces.
   In Cambridge a chosen block resolves to a building (floor area or
   dwellings); outside, to the block's point.
5. Boundary cut: a person with any stop outside Cambridge is marked cut.
"""
import json

import numpy as np
import pandas as pd

import nhts
from route import Transit
from common import AGE_BANDS, KIDS, MODES, OUT, RAW, VEH, in_cambridge, latlon, xy

MIN_DONORS = 8
RADIUS_KM = 30
SIGMA = 0.35       # log-normal kernel width around the target distance
MAX_KM = {"walk": 5, "bike": 15, "transit": 40, "car": 60}  # drop diary outliers (loops, long rides)
CIRCUITY = 1.3
SPEED = {"walk": 4.8, "bike": 14.0, "transit": 16.0, "car": 22.0}
FIXED = {"walk": 0.0, "bike": 2.0, "transit": 12.0, "car": 6.0}
SIDE_TRIP_WALK_KM = 1.6
PURPOSE_WEIGHTS = {  # columns of the opportunity table that attract each purpose
    "work_related": {"C000": 1}, "school": {"CNS15": 1}, "care": {"CNS16": 1},
    "volunteer": {"CNS19": 1, "CNS16": 0.5}, "health": {"CNS16": 1}, "meal": {"CNS18": 1},
    "shop": {"CNS07": 1}, "errand": {"CNS07": 1, "CNS10": 1, "CNS19": 1, "CNS20": 1},
    "recreation": {"CNS17": 1, "CNS18": 0.5}, "exercise": {"CNS17": 1}, "visit": {"homes": 1},
    "relax": {"CNS17": 1, "homes": 0.2}, "community": {"CNS19": 1}, "other": {"C000": 1, "homes": 0.5},
    "drop_off:under6": {"childcare": 1}, "drop_off:6to17": {"school_pt": 1},
    "drop_off:none": {"homes": 1, "C000": 1},
}
HOMES_LIKE = {"visit", "drop_off:none", "relax"}


def opportunities():
    """One table of candidate destinations: census blocks and points."""
    xw = pd.read_csv(RAW / "lodes/ma_xwalk.csv.gz", dtype={"tabblk2020": str},
                     usecols=["tabblk2020", "ctycsubname", "blklatdd", "blklondd"]).set_index("tabblk2020")
    wac = pd.read_csv(RAW / "lodes/ma_wac_S000_JT00_2024.csv.gz", dtype={"w_geocode": str}).set_index("w_geocode")
    rac = pd.read_csv(RAW / "lodes/ma_rac_S000_JT00_2024.csv.gz", dtype={"h_geocode": str},
                      usecols=["h_geocode", "C000"]).set_index("h_geocode").C000.rename("homes")
    cols = [c for c in wac.columns if c.startswith("CNS")] + ["C000"]
    blk = wac[cols].join(rac, how="outer").fillna(0).join(xw, how="inner")
    blk["in_cam"] = blk.ctycsubname.fillna("").str.startswith("Cambridge city")
    x, y = xy(blk.blklatdd, blk.blklondd)
    blk["x"], blk["y"] = x, y
    blk = blk[np.hypot(x, y) < RADIUS_KM * 1000]
    blk["childcare"] = 0.0
    blk["school_pt"] = 0.0
    blk["kind"], blk["ref"] = "block", blk.index

    # childcare: Cambridge's listed facilities; outside, residents x Cambridge's facilities per resident
    cc = [f for f in json.load(open(RAW / "vector_extra/LANDMARK_DayCareFacilities.geojson"))["features"] if f["geometry"]]
    cc_lat = np.array([f["geometry"]["coordinates"][1] for f in cc])
    cc_lon = np.array([f["geometry"]["coordinates"][0] for f in cc])
    rate = len(cc) / blk.loc[blk.in_cam, "homes"].sum()
    blk.loc[~blk.in_cam, "childcare"] = blk.loc[~blk.in_cam, "homes"] * rate
    sc = json.load(open(RAW / "vector_extra/ma_schools_pk12.geojson"))["features"]
    sc_lat = np.array([f["geometry"]["coordinates"][1] for f in sc])
    sc_lon = np.array([f["geometry"]["coordinates"][0] for f in sc])
    pts = []
    for lat, lon, col, name in ((cc_lat, cc_lon, "childcare", [f["properties"].get("SITE_NAME") for f in cc]),
                                (sc_lat, sc_lon, "school_pt", [f["properties"].get("NAME") for f in sc])):
        px, py = xy(lat, lon)
        d = pd.DataFrame({"x": px, "y": py, "blklatdd": lat, "blklondd": lon, "in_cam": in_cambridge(lat, lon),
                          "kind": "point", "ref": name})
        d[col] = 1.0
        pts.append(d)
    opp = pd.concat([blk.reset_index(drop=True)] + pts, ignore_index=True).fillna(0)
    opp = opp[np.hypot(opp.x, opp.y) < RADIUS_KM * 1000].reset_index(drop=True)
    print(f"opportunities: {len(opp)} ({(opp.kind == 'block').sum()} blocks, {len(cc)} Cambridge childcare sites, "
          f"childcare proxy rate {rate * 1000:.2f} per 1,000 resident workers, {len(sc)} schools)")
    return opp


def travel_min(mode, km_straight):
    return km_straight * CIRCUITY / SPEED[mode] * 60 + FIXED[mode]


def main(seed=5):
    rng = np.random.default_rng(seed)
    cal = json.load(open(OUT / "mode_calibration.json"))
    C = {v: np.array(c) for v, c in cal["constants"].items()}
    lev = cal["levels"]

    p = pd.read_csv(OUT / "persons_mode.csv", dtype={"home_block": str, "work_block": str, "home_tract": str})
    p = p[p.work_in_cambridge].reset_index(drop=True)
    print(f"people who live and work in Cambridge: {len(p)}")

    # transit commutes need a ride inside Cambridge that beats walking (boundary rule); where
    # there is none, the commute mode is redrawn from the person's own model probabilities
    transit = Transit()
    p["mode_model"] = p["mode"]
    tr = np.flatnonzero((p["mode"] == "transit").to_numpy())
    ok = np.array([transit.viable((p.home_lat[i], p.home_lon[i]), (p.work_lat[i], p.work_lon[i])) is not None for i in tr])
    for i in tr[~ok]:
        pr_ = p.loc[i, ["p_walk", "p_bike", "p_car"]].to_numpy(float)
        p.loc[i, "mode"] = ["walk", "bike", "car"][rng.choice(3, p=pr_ / pr_.sum())]
    print(f"transit commuters with a viable ride inside Cambridge: {ok.sum()} of {len(tr)}; "
          f"the other {(~ok).sum()} redrawn -> {p.loc[tr[~ok], 'mode'].value_counts().to_dict()}")
    p["carc"] = np.where(p["mode"] == "car", "car", "noncar")

    J, P = nhts.journeys(), nhts.persons()
    jr, pr = nhts.worker_days(1, True, J, P)
    jn, pn = nhts.worker_days(1, False, J, P)
    for d in (pr, pn):
        d["carc"] = np.where(d.commute_mode == "car", "car", "noncar")
    J_by = {k: g.sort_values("seq") for k, g in pd.concat([jr, jn]).drop_duplicates(["HOUSEID", "PERSONID", "seq"]).groupby(["HOUSEID", "PERSONID"])}
    levels = [(pr, ["kids", "age_band", "carc"]), (pr, ["kids", "carc"]), (pn, ["kids", "carc"]), (pn, ["kids"])]
    cells = [{(k if isinstance(k, tuple) else (k,)): g for k, g in pool.groupby(keys)} for pool, keys in levels]
    print(f"NHTS donors: {len(pr)} in heavy-rail metros, {len(pn)} in all")

    # distances by purpose and mode (weekday journeys in heavy-rail metros, all people)
    jd = J.merge(P[["HOUSEID", "PERSONID", "RAIL", "weekday", "HBPPOPDN"]], on=["HOUSEID", "PERSONID"])
    jd = jd[(jd.RAIL == 1) & jd.weekday & (jd.km > 0) & (jd["mode"] != "other")]
    jd = jd[jd.km <= jd["mode"].map(MAX_KM)]
    dense = jd[jd.HBPPOPDN >= 6]  # densest neighbourhoods of heavy-rail metros, as Cambridge
    dist = {k: g.km.to_numpy() for k, g in dense.groupby(["purpose_to", "mode"]) if len(g) >= 10}
    dist_mode = {k: g.km.to_numpy() for k, g in dense.groupby("mode")}

    opp = opportunities()
    ox, oy = opp.x.to_numpy(), opp.y.to_numpy()
    wcols = {k: sum(opp[c].to_numpy() * f for c, f in v.items()) for k, v in PURPOSE_WEIGHTS.items()}
    b = pd.read_csv(OUT / "buildings.csv", dtype={"block": str})
    nonres = {k: g for k, g in b[b.nonres_m2 > 0].groupby("block")}
    resid = {k: g for k, g in b[b.res_units > 0].groupby("block")}

    def choose(purpose_key, x0, y0, target_km):
        w = wcols[purpose_key]
        d = np.hypot(ox - x0, oy - y0) / 1000
        # kernel / d: candidates at distance d fill a ring of circumference ~d, so without it
        # the chosen distances drift longer than the target
        dd = np.maximum(d, 0.05)
        k = np.exp(-(np.log(dd / max(target_km, 0.05)) ** 2) / (2 * SIGMA ** 2)) / dd
        pw = w * k
        if pw.sum() <= 0:
            pw = w / np.maximum(d, 0.05) ** 2
        i = rng.choice(len(opp), p=pw / pw.sum())
        r = opp.iloc[i]
        lat, lon, bld = r.blklatdd, r.blklondd, None
        if r.kind == "block" and r.in_cam:
            g = (resid if purpose_key in HOMES_LIKE else nonres).get(r.ref)
            if g is not None:
                col = "res_units" if purpose_key in HOMES_LIKE else "nonres_m2"
                j = rng.choice(len(g), p=(g[col] / g[col].sum()).to_numpy())
                lat, lon, bld = g.lat.iloc[j], g.lon.iloc[j], g.model_id.iloc[j]
            else:
                bx, by = xy(lat, lon)
                rr, tt = 30 * np.sqrt(rng.random()), rng.random() * 2 * np.pi
                lat, lon = latlon(bx + rr * np.cos(tt), by + rr * np.sin(tt))
        return float(lat), float(lon), bld, bool(r.in_cam), r.kind, str(r.ref)

    # modes of non-work journeys: NHTS weekday journeys to places other than home or work from
    # the densest neighbourhoods of heavy-rail metros, by car ownership and similar length
    nw = dense[~dense.purpose_to.isin(["home", "work"])].merge(P[["HOUSEID", "PERSONID", "veh"]], on=["HOUSEID", "PERSONID"])
    nw_km, nw_mode, nw_v0 = nw.km.to_numpy(), nw["mode"].to_numpy(), (nw.veh == "0").to_numpy()

    def tour_mode(person, km_network):
        same = nw_v0 == (str(person["veh"]) == "0")
        for f in (1.5, 2.5, 5):
            c = same & (nw_km >= km_network / f) & (nw_km <= km_network * f)
            if c.sum() >= 20:
                break
        return nw_mode[rng.choice(np.flatnonzero(c))]

    def fallback(person, km):  # a transit leg with no ride inside Cambridge that beats walking
        return "walk" if km * CIRCUITY <= 2.0 else ("bike" if str(person["veh"]) == "0" else "car")
    switched = 0

    rows, prow = [], []
    for per in p.itertuples(index=False):
        pd_ = per._asdict()
        donor = None
        for lvl, (cell, (pool, keys)) in enumerate(zip(cells, levels)):
            g = cell.get(tuple(pd_[k] for k in keys))
            if g is not None and len(g) >= MIN_DONORS:
                donor = g.iloc[rng.choice(len(g), p=(g.WTPERFIN / g.WTPERFIN.sum()).to_numpy())]
                break
        dj = J_by[(donor.HOUSEID, donor.PERSONID)]
        hx, hy = xy(per.home_lat, per.home_lon)
        wx, wy = xy(per.work_lat, per.work_lon)
        cur = ("home", float(per.home_lat), float(per.home_lon), float(hx), float(hy))
        tour_has_work, tmode, sub_mode, t_next = False, None, None, None
        legs = list(dj.itertuples(index=False))
        # tours: which ones contain work
        work_tour, has = [], False
        start = 0
        for i, l in enumerate(legs):
            has |= l.purpose_to == "work"
            if l.purpose_to == "home":
                work_tour += [has] * (i - start + 1)
                start, has = i + 1, False
        work_tour += [has] * (len(legs) - start)
        for i, l in enumerate(legs):
            if cur[0] == "home":  # a new tour starts
                tmode = per.mode if work_tour[i] else tour_mode(pd_, l.km)
                sub_mode = None
            mode = tmode
            if work_tour[i] and l.purpose_from == "work" and l.purpose_to not in ("home", "work"):
                sub_mode = "walk" if l.km <= SIDE_TRIP_WALK_KM else tmode
            if sub_mode is not None:
                mode = sub_mode
                if l.purpose_to in ("work", "home"):
                    sub_mode = None
            # where to
            if l.purpose_to == "home":
                to = ("home", per.home_lat, per.home_lon, per.home_bldg, True, "home", "")
            elif l.purpose_to == "work":
                to = ("work", per.work_lat, per.work_lon, per.work_bldg, True, "work", "")
            else:
                key = l.purpose_to if l.purpose_to != "drop_off" else f"drop_off:{per.kids}"
                pool_ = dist.get((l.purpose_to, mode), dist_mode[mode])
                target = rng.choice(pool_) / CIRCUITY
                lat, lon, bld, inc, kind, ref = choose(key, cur[3], cur[4], target)
                to = (l.purpose_to, lat, lon, bld, inc, kind, ref)
            tx, ty = xy(to[1], to[2])
            km = float(np.hypot(tx - cur[3], ty - cur[4]) / 1000)
            if mode == "transit" and transit.viable((cur[1], cur[2]), (to[1], to[2])) is None:
                mode = fallback(pd_, km)
                switched += 1
            dep = float(l.depart_min) if t_next is None else max(float(l.depart_min), t_next)
            arr = dep + travel_min(mode, km)
            t_next = arr + 5
            rows.append((per.pid, i, cur[0], to[0], mode, round(dep, 1), round(arr, 1), cur[1], cur[2],
                         round(to[1], 6), round(to[2], 6), to[3], to[4], to[5], to[6], round(km, 3)))
            cur = (to[0], to[1], to[2], float(tx), float(ty))
        prow.append((per.pid, f"{donor.HOUSEID}-{donor.PERSONID}", lvl, len(legs)))

    j = pd.DataFrame(rows, columns=["pid", "seq", "purpose_from", "purpose_to", "mode", "depart_min", "arrive_min",
                                    "from_lat", "from_lon", "to_lat", "to_lon", "to_bldg", "to_in_cambridge",
                                    "to_kind", "to_ref", "km"])
    d = pd.DataFrame(prow, columns=["pid", "nhts_donor", "donor_level", "n_journeys"])
    inside = j.groupby("pid").to_in_cambridge.all()
    d["kept"] = d.pid.map(inside)
    d = p.merge(d, on="pid")
    j.to_csv(OUT / "days_journeys.csv", index=False)
    d.to_csv(OUT / "days_persons.csv", index=False)
    print(f"transit legs with no ride inside Cambridge, switched: {switched}")
    print(f"journeys {len(j)} ({len(j) / len(d):.2f}/person); donor levels {d.donor_level.value_counts().sort_index().to_dict()}")
    print(f"kept inside Cambridge all day: {d.kept.sum()} of {len(d)} ({d.kept.mean():.1%})")
    print("kept share by commute mode:", d.groupby("mode").kept.mean().round(3).to_dict())
    print("kept share by children:", d.groupby("kids").kept.mean().round(3).to_dict())
    print("wrote", OUT / "days_journeys.csv", OUT / "days_persons.csv")


if __name__ == "__main__":
    main()
