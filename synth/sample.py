"""Step 6: a representative sample of people whose whole weekday stays in
Cambridge, routed along streets and transit.

    python3 synth/sample.py [--n 300]
      -> data/out/synth/sample_persons.csv, sample_journeys.csv,
         sample_routes.geojson, validation.md

The boundary cut keeps people whose stops all fall in Cambridge, which
favours some (walkers, people without errands) over others. So the kept
people are first reweighted (raking) to the full synthetic population of
people who live and work in Cambridge on: age band, commute mode, children,
vehicles, number of other stops in the day, home neighbourhood and work
neighbourhood. The sample is then drawn with probability proportional to
weight, systematically through a list sorted by mode, stops, age and
children; of TRIES such draws, the one closest to the population on all
those margins together is kept (balanced sampling).
"""
import argparse
import json

import numpy as np
import pandas as pd

import nhts
from common import AGE_BANDS, KIDS, MODES, OUT, RAW, VEH, assign_points_to_polygons, load_geojson
from route import Streets, Transit, route_journey

STOPS = ["0", "1", "2", "3+"]
TRIES = 400


def rake(df, w, margins, iters=100):
    w = w.copy()
    for _ in range(iters):
        worst = 0
        for col, tgt in margins.items():
            cur = pd.Series(w).groupby(df[col].to_numpy()).sum()
            f = (tgt / cur.reindex(tgt.index)).replace([np.inf, np.nan], 1)
            worst = max(worst, (cur.reindex(tgt.index) / tgt - 1).abs().max())
            w = w * df[col].map(f).fillna(1).to_numpy()
        if worst < 1e-4:
            break
    return w


def shares(s, w=None, order=None):
    t = (pd.Series(w if w is not None else np.ones(len(s)), index=s.index).groupby(s).sum())
    t = t / t.sum()
    return t.reindex(order).fillna(0) if order is not None else t


def main(n=300, seed=7):
    rng = np.random.default_rng(seed)
    d = pd.read_csv(OUT / "days_persons.csv", dtype={"home_block": str, "work_block": str, "home_tract": str})
    j = pd.read_csv(OUT / "days_journeys.csv", dtype={"to_ref": str})
    other = j[~j.purpose_to.isin(["home", "work"])].groupby("pid").size()
    d["stops"] = d.pid.map(other).fillna(0).astype(int).clip(0, 3).astype(str).replace("3", "3+")
    hoods = load_geojson(RAW / "vector/neighborhoods.geojson")
    for end in ("home", "work"):
        d[f"{end}_hood"] = assign_points_to_polygons(d[f"{end}_lat"], d[f"{end}_lon"], [g["geometry"] for g in hoods],
                                                     [g["properties"]["NAME"] for g in hoods])
        d[f"{end}_hood"] = d[f"{end}_hood"].fillna("(edge)")
    for c in ("veh", "kids", "age_band", "mode"):
        d[c] = d[c].astype(str)

    margin_cols = ["age_band", "mode", "kids", "veh", "stops", "home_hood", "work_hood"]
    full = d
    kept = d[d.kept].reset_index(drop=True)
    targets = {c: full[c].value_counts() * len(kept) / len(full) for c in margin_cols}
    kept["w"] = rake(kept, np.ones(len(kept)), targets)
    print(f"kept {len(kept)} of {len(full)}; weights min {kept.w.min():.2f} median {kept.w.median():.2f} max {kept.w.max():.2f}")

    # balanced sample: many systematic PPS draws (each through a list sorted by mode, stops,
    # age and children, random within), keep the one closest to the population on all margins
    full_sh = {c: shares(full[c]) for c in margin_cols}

    def draw():
        k = kept.assign(r=rng.random(len(kept))).sort_values(["mode", "stops", "age_band", "kids", "r"])
        cum = k.w.cumsum().to_numpy()
        step = cum[-1] / n
        return k.iloc[np.unique(np.searchsorted(cum, rng.random() * step + step * np.arange(n)))]

    def gap(smp):
        return sum((shares(smp[c]).reindex(full_sh[c].index).fillna(0) - full_sh[c]).abs().sum() for c in margin_cols)

    best = min((draw() for _ in range(TRIES)), key=gap)
    s = best.copy()
    print(f"sample: {len(s)} people (best of {TRIES} draws, total share gap {gap(s):.3f})")

    # route every journey of the sample
    streets, transit = Streets(), Transit()
    sj = j[j.pid.isin(s.pid)].sort_values(["pid", "seq"]).copy()
    feats, unrouted, rows = [], 0, []
    for r in sj.itertuples(index=False):
        segs, fell_back = route_journey(streets, transit, (r.from_lat, r.from_lon), (r.to_lat, r.to_lon), r.mode)
        unrouted += fell_back
        lines = []
        for m, name, color, pts, metres in segs:
            feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[round(b, 6), round(a, 6)] for a, b in pts]},
                          "properties": {"pid": int(r.pid), "seq": int(r.seq), "purpose_from": r.purpose_from, "purpose_to": r.purpose_to,
                                         "journey_mode": r.mode, "segment_mode": m, "route": name, "color": color,
                                         "metres": round(metres), "depart_min": r.depart_min, "arrive_min": r.arrive_min}})
            lines.append(f"{m}{' ' + name if name else ''}")
        rows.append(" > ".join(lines))
    sj["segments"] = rows
    print(f"routed {len(sj)} journeys ({len(feats)} segments); transit journeys with no transit option, walked: {unrouted}")

    s_cols = ["pid", "age_band", "kids", "veh", "mode", "stops", "home_hood", "work_hood", "home_lat", "home_lon",
              "home_bldg", "work_lat", "work_lon", "work_bldg", "work_note", "commute_km", "nhts_donor", "w"]
    s[s_cols].to_csv(OUT / "sample_persons.csv", index=False)
    sj.to_csv(OUT / "sample_journeys.csv", index=False)
    json.dump({"type": "FeatureCollection", "features": feats}, open(OUT / "sample_routes.geojson", "w"))

    # ---------- validation ----------
    J, P = nhts.journeys(), nhts.persons()
    jr, pr = nhts.worker_days(1, True, J, P)
    nh_stops = jr[~jr.purpose_to.isin(["home", "work"])].groupby(["HOUSEID", "PERSONID"]).size()
    pr["stops"] = [str(min(int(nh_stops.get((a, b), 0)), 3)).replace("3", "3+") for a, b in zip(pr.HOUSEID, pr.PERSONID)]
    import mode as mode_mod
    pums = mode_mod.pums_commuters()
    cal = json.load(open(OUT / "mode_calibration.json"))
    lodes_age = pd.read_csv(RAW / "lodes/ma_od_main_JT00_2024.csv.gz", usecols=["w_geocode", "h_geocode", "SA01", "SA02", "SA03"],
                            dtype={"w_geocode": str, "h_geocode": str})
    xw = pd.read_csv(RAW / "lodes/ma_xwalk.csv.gz", dtype={"tabblk2020": str}, usecols=["tabblk2020", "ctycsubname"]).set_index("tabblk2020")
    cam = set(xw.index[xw.ctycsubname.fillna("").str.startswith("Cambridge city")])
    la = lodes_age[lodes_age.h_geocode.isin(cam) & lodes_age.w_geocode.isin(cam)][["SA01", "SA02", "SA03"]].sum()
    lodes_age_sh = pd.Series(la.to_numpy() / la.sum(), index=AGE_BANDS)

    out = ["# Validation: synthetic weekday travel of people who live and work in Cambridge", "",
           f"Population: {len(full):,} jobs held by people who live and work in Cambridge (LODES 2024, after spreading "
           f"Harvard's and MIT's payroll blocks); kept after the boundary cut: {len(kept):,} ({len(kept) / len(full):.1%}); "
           f"sample: {len(s)}.", "",
           "Columns: **full** = the synthetic population before the cut; **kept** = after the cut, unweighted; "
           "**sample** = the final sample; **source** = the data it should match.", ""]

    def table(title, col, order, source=None, source_name=""):
        f, kk, ss = shares(full[col], order=order), shares(kept[col], order=order), shares(s[col], order=order)
        out.append(f"## {title}")
        out.append("")
        out.append("| | full | kept | sample |" + (f" source: {source_name} |" if source is not None else ""))
        out.append("|---|---|---|---|" + ("---|" if source is not None else ""))
        for o in order:
            line = f"| {o} | {f[o]:.1%} | {kk[o]:.1%} | {ss[o]:.1%} |"
            if source is not None:
                line += f" {source.get(o, float('nan')):.1%} |"
            out.append(line)
        out.append("")

    table("Age band", "age_band", AGE_BANDS, lodes_age_sh, "LODES 2024 live-and-work jobs")
    table("Commute mode", "mode", MODES, pd.Series(cal["live_and_work_model"]),
          "mode model calibrated to ACS/PUMS Cambridge residents, before the rule that transit must stay "
          "inside Cambridge and beat walking (which moves ~18% of transit commuters to other modes)")
    vs = pums.groupby("veh").PWGTP.sum() / pums.PWGTP.sum()
    ks = pums.groupby("kids").PWGTP.sum() / pums.PWGTP.sum()
    table("Household vehicles", "veh", VEH, vs, "PUMS employed Cambridge residents (all workplaces)")
    table("Children in household", "kids", KIDS, ks, "PUMS employed Cambridge residents (all workplaces)")
    nst = pr.groupby("stops").WTPERFIN.sum() / pr.WTPERFIN.sum()
    table("Other stops in the day (not home or work)", "stops", STOPS, nst, "NHTS 2022 workers, heavy-rail metros")
    table("Home neighbourhood", "home_hood", sorted(full.home_hood.unique()))
    table("Work neighbourhood", "work_hood", sorted(full.work_hood.unique()))

    js = j[j.pid.isin(s.pid)]
    out.append("## Journeys")
    out.append("")
    nh_j = jr.merge(pr[["HOUSEID", "PERSONID", "WTPERFIN"]], on=["HOUSEID", "PERSONID"])
    out.append(f"- Journeys per person: sample {len(js) / len(s):.2f}; full {len(j) / len(full):.2f}; "
               f"NHTS donors (weighted) {np.average(jr.groupby(['HOUSEID', 'PERSONID']).size().reindex(pd.MultiIndex.from_frame(pr[['HOUSEID', 'PERSONID']])), weights=pr.WTPERFIN):.2f}")
    t1 = js[js.seq == 0].depart_min / 60
    tn = pr.merge(jr[jr.seq == 0][["HOUSEID", "PERSONID", "depart_min"]], on=["HOUSEID", "PERSONID"])
    out.append(f"- First departure from home: sample median {np.median(t1):.2f} h; NHTS donors weighted median "
               f"{np.interp(0.5, np.cumsum(tn.sort_values('depart_min').WTPERFIN) / tn.WTPERFIN.sum(), tn.sort_values('depart_min').depart_min / 60):.2f} h")
    out.append(f"- Journey modes in the sample: " + ", ".join(f"{m} {v:.1%}" for m, v in js["mode"].value_counts(normalize=True).items()))
    out.append(f"- Purposes of other stops in the sample: " + ", ".join(
        f"{m} {v}" for m, v in js[~js.purpose_to.isin(['home', 'work'])].purpose_to.value_counts().items()))
    out.append(f"- Transit journeys with no transit option within {900} m, walked instead: {unrouted}")
    out.append(f"- Weights after raking: min {kept.w.min():.2f}, median {kept.w.median():.2f}, max {kept.w.max():.2f}")
    out.append("")
    open(OUT / "validation.md", "w").write("\n".join(out))
    print("\n".join(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    main(ap.parse_args().n)
