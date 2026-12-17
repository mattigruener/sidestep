"""Step 4: commute mode for each person (walk / bike / transit / car).

    python3 synth/mode.py   -> data/out/synth/persons_mode.csv, mode_calibration.json

A logit model. Each mode's utility is a constant plus a generic travel-time
term, time computed from the person's real home-work distance (straight
line x 1.3 for the street network):
    walk    D / 4.8 km/h            bike    D / 14 km/h + 2 min
    transit D / 16 km/h + 12 min + walking time to the nearest frequent stop
            (60+ weekday departures, MBTA GTFS) at home and at work
    car     D / 22 km/h + 6 min,  plus gamma x ln(1 + jobs within ~600 m of
            the workplace / 1000), a stand-in for parking scarcity (LODES)
Constants vary by household vehicles, children and age band and are raked so
the model reproduces, over all jobs held by Cambridge residents, the mode
shares by vehicles, by children and by age band of employed Cambridge
residents who commute (ACS 2020-2024 PUMS; Cambridge is exactly PUMA 00611).

The time coefficient and gamma are picked from a grid as the pair that best
predicts what the constants were not fitted to: the mode split of residents
working in Middlesex County (PUMS place-of-work area 00600) and the mean
walk-commute time.
"""
import json

import numpy as np
import pandas as pd

from common import AGE_BANDS, CAMBRIDGE_PUMA, KIDS, MODES, OUT, RAW, VEH, xy

CIRCUITY = 1.3
SPEED = {"walk": 4.8, "bike": 14.0, "transit": 16.0, "car": 22.0}  # km/h
FIXED = {"walk": 0.0, "bike": 2.0, "transit": 12.0, "car": 6.0}     # minutes
FREQUENT = 60  # weekday departures at a stop
PUMS_MODE = {1: "car", 7: "car", 8: "car", 2: "transit", 3: "transit", 4: "transit", 5: "transit",
             6: "transit", 9: "bike", 10: "walk"}  # 11 = worked from home, 12 = other: left out
VARS = {"veh": VEH, "kids": KIDS, "age_band": AGE_BANDS}


def nearest_m(lat, lon, plat, plon, chunk=4000):
    x, y = xy(lat, lon)
    px, py = xy(plat, plon)
    out = np.empty(len(x))
    for i in range(0, len(x), chunk):
        d = (x[i:i + chunk, None] - px[None]) ** 2 + (y[i:i + chunk, None] - py[None]) ** 2
        out[i:i + chunk] = np.sqrt(d.min(1))
    return out


def jobs_near(lat, lon, cell=250, k=2):
    """LODES jobs in the (2k+1)^2 grid cells of `cell` metres around each point."""
    xw = pd.read_csv(RAW / "lodes/ma_xwalk.csv.gz", dtype={"tabblk2020": str},
                     usecols=["tabblk2020", "blklatdd", "blklondd"]).set_index("tabblk2020")
    w = pd.read_csv(RAW / "lodes/ma_wac_S000_JT00_2024.csv.gz", dtype={"w_geocode": str},
                    usecols=["w_geocode", "C000"]).set_index("w_geocode").join(xw)
    bx, by = xy(w.blklatdd, w.blklondd)
    grid = pd.Series(w.C000.to_numpy()).groupby([np.floor(bx / cell).astype(int), np.floor(by / cell).astype(int)]).sum()
    g = grid.to_dict()
    x, y = xy(lat, lon)
    cx, cy = np.floor(x / cell).astype(int), np.floor(y / cell).astype(int)
    return np.array([sum(g.get((a + i, b + j), 0) for i in range(-k, k + 1) for j in range(-k, k + 1))
                     for a, b in zip(cx, cy)])


def features(p):
    s = pd.read_csv(OUT / "gtfs_stops.csv")
    s = s[s.deps >= FREQUENT]
    acc = nearest_m(p.home_lat, p.home_lon, s.stop_lat, s.stop_lon) + nearest_m(p.work_lat, p.work_lon, s.stop_lat, s.stop_lon)
    d = p.commute_km.to_numpy() * CIRCUITY
    T = np.stack([d / SPEED[m] * 60 + FIXED[m] for m in MODES], axis=1)
    T[:, 2] += acc * CIRCUITY / 1000 / SPEED["walk"] * 60
    park = np.log1p(jobs_near(p.work_lat, p.work_lon) / 1000)
    return T, park, acc


def pums_commuters():
    acs = RAW / "acs/pums"
    p = pd.read_csv(acs / "psam_p25.csv", dtype={"SERIALNO": str, "PUMA": str, "POWPUMA": str},
                    usecols=["SERIALNO", "PUMA", "PWGTP", "AGEP", "ESR", "JWTRNS", "JWMNP", "POWPUMA", "POWSP"])
    h = pd.read_csv(acs / "psam_h25.csv", dtype={"SERIALNO": str, "PUMA": str}, usecols=["SERIALNO", "PUMA", "VEH", "HUPAC"])
    p = p[(p.PUMA == CAMBRIDGE_PUMA) & p.ESR.isin([1, 2, 4, 5])].merge(
        h[h.PUMA == CAMBRIDGE_PUMA].drop(columns="PUMA"), on="SERIALNO")
    p = p[p.VEH.notna()]
    p["mode"] = p.JWTRNS.map(PUMS_MODE)
    p = p[p["mode"].notna()].copy()
    p["age_band"] = np.select([p.AGEP <= 29, p.AGEP <= 54], AGE_BANDS[:2], AGE_BANDS[2])
    p["veh"] = np.select([p.VEH == 0, p.VEH == 1], ["0", "1"], "2+")
    p["kids"] = np.select([p.HUPAC.isin([1, 3]), p.HUPAC == 2], ["under6", "6to17"], "none")
    return p


def shares(df, by, w="PWGTP"):
    t = df.groupby([by, "mode"])[w].sum().unstack(fill_value=0).reindex(VARS[by], fill_value=0)
    return (t.T / t.sum(1)).T.reindex(columns=MODES, fill_value=0).to_numpy()


class Model:
    def __init__(self, beta, gamma):
        self.beta, self.gamma = beta, gamma
        self.c = {v: np.zeros((len(k), 4)) for v, k in VARS.items()}

    def probs(self, T, park, codes):
        u = self.beta * T
        u[:, 3] += self.gamma * park
        for v, c in self.c.items():
            u += c[codes[v]]
        u -= u.max(1, keepdims=True)
        e = np.exp(u)
        return e / e.sum(1, keepdims=True)


def calibrate(model, T, park, codes, tgt, iters=300):
    for _ in range(iters):
        worst = 0
        for v in model.c:
            P = model.probs(T, park, codes)
            for i in range(len(VARS[v])):
                m = codes[v] == i
                if not m.any():
                    continue
                pred = P[m].mean(0)
                adj = np.log(np.clip(tgt[v][i], 1e-4, 1) / np.clip(pred, 1e-6, 1))
                worst = max(worst, np.abs(pred - tgt[v][i]).max())
                model.c[v][i] += adj - adj[3]  # car is the reference
        if worst < 0.001:
            break
    P = model.probs(T, park, codes)
    return model, P, (P[:, 0] * T[:, 0]).sum() / P[:, 0].sum()


def main(seed=3):
    rng = np.random.default_rng(seed)
    pums = pums_commuters()
    tgt = {v: shares(pums, v) for v in VARS}
    walk_minutes = np.average(pums[pums["mode"] == "walk"].JWMNP, weights=pums[pums["mode"] == "walk"].PWGTP)
    overall = pums.groupby("mode").PWGTP.sum().reindex(MODES) / pums.PWGTP.sum()
    print(f"PUMS Cambridge commuters (no WFH): {len(pums)} records; shares {overall.round(3).to_dict()}; "
          f"mean walk commute {walk_minutes:.1f} min")

    p = pd.read_csv(OUT / "persons_attr.csv", dtype={"home_block": str, "work_block": str, "home_tract": str})
    T, park, acc = features(p)
    codes = {v: pd.Categorical(p[v].astype(str), categories=k).codes for v, k in VARS.items()}
    xw = pd.read_csv(RAW / "lodes/ma_xwalk.csv.gz", dtype={"tabblk2020": str}, usecols=["tabblk2020", "cty"]).set_index("tabblk2020")
    mid = (p.work_block.map(xw.cty) == 25017).to_numpy()
    pm = pums[(pums.POWSP == 25) & (pums.POWPUMA == "00600")]
    mid_tgt = (pm.groupby("mode").PWGTP.sum().reindex(MODES) / pm.PWGTP.sum()).to_numpy()

    best = None
    for beta in (-0.07, -0.1, -0.12, -0.15, -0.2):
        for gamma in (-1.0, -1.5, -2.0, -2.5, -3.0):
            model, P, t_walk = calibrate(Model(beta, gamma), T, park, codes, tgt)
            e_mid = np.abs(P[mid].mean(0) - mid_tgt).sum()
            err = e_mid + abs(t_walk - walk_minutes) / 60
            print(f"  beta {beta:+.2f} gamma {gamma:+.1f}: walk {t_walk:4.1f} min, Middlesex error {e_mid:.3f} {np.round(P[mid].mean(0), 3)}")
            if best is None or err < best[0]:
                best = (err, model, P, t_walk)
    _, model, P, t_walk = best
    print(f"chosen: time {model.beta}/min, parking {model.gamma}; walk commute {t_walk:.1f} min (PUMS {walk_minutes:.1f})")
    print("all residents      model:", dict(zip(MODES, P.mean(0).round(3))), " PUMS:", overall.round(3).to_dict())
    print("work in Middlesex  model:", dict(zip(MODES, P[mid].mean(0).round(3))), " PUMS:", dict(zip(MODES, mid_tgt.round(3))))
    lw = p.work_in_cambridge.to_numpy()
    print("live & work in Cambridge  model:", dict(zip(MODES, P[lw].mean(0).round(3))))

    u = rng.random(len(p))
    p["mode"] = np.array(MODES)[(P.cumsum(1) < u[:, None]).sum(1)]
    for i, m in enumerate(MODES):
        p[f"p_{m}"] = P[:, i].round(4)
    p["transit_access_m"] = acc.round(0)
    p.to_csv(OUT / "persons_mode.csv", index=False)
    json.dump({"beta_time": model.beta, "gamma_parking": model.gamma,
               "constants": {v: c.round(4).tolist() for v, c in model.c.items()}, "levels": VARS,
               "speeds_kmh": SPEED, "fixed_min": FIXED, "circuity": CIRCUITY, "frequent_departures": FREQUENT,
               "targets": {v: t.round(4).tolist() for v, t in tgt.items()}, "pums_overall": overall.round(4).to_dict(),
               "walk_minutes_target": walk_minutes, "walk_minutes_model": t_walk,
               "middlesex_check": {"model": dict(zip(MODES, P[mid].mean(0).round(4))), "pums": dict(zip(MODES, mid_tgt.round(4)))},
               "live_and_work_model": dict(zip(MODES, P[lw].mean(0).round(4)))},
              open(OUT / "mode_calibration.json", "w"), indent=1, default=float)
    print("wrote", OUT / "persons_mode.csv")


if __name__ == "__main__":
    main()
