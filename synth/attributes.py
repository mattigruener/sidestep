"""Step 3: household attributes for each person: children (none / under 6 /
6 to 17 only) and household vehicles (0 / 1 / 2+).

    python3 synth/attributes.py   -> data/out/synth/persons_attr.csv

Donors are ACS 2020-2024 PUMS records of employed Cambridge residents
(PUMA 00611 is exactly Cambridge). For each home tract their weights are
raked (iterative proportional fitting) to that tract's ACS 2020-2024 shares:
- vehicles available to workers: table B08014 (tract, workers in households)
- children: table B11004 (families by age of related children). It counts
  families, not workers, so it is used relative to the city: the tract's
  share over the city's share scales the PUMS city-wide worker share.
Each person then gets a donor drawn from records in their own LODES age band
under their tract's raked weights.
"""
import subprocess

import numpy as np
import pandas as pd

from common import AGE_BANDS, CAMBRIDGE_PUMA, KIDS, OUT, RAW, VEH

ACS = RAW / "acs"


def sf_rows(table, prefix):
    """Rows of a table-based ACS summary file whose GEO_ID starts with prefix."""
    path = ACS / f"acsdt5y2024-{table}.dat"
    head = open(path).readline().strip().split("|")
    out = subprocess.run(["grep", "^" + prefix, str(path)], capture_output=True, text=True).stdout
    rows = [l.split("|") for l in out.strip().split("\n") if l]
    df = pd.DataFrame(rows, columns=head).set_index("GEO_ID")
    return df[[c for c in df.columns if "_E" in c]].apply(pd.to_numeric, errors="coerce")


def band(age):
    return np.where(age <= 29, AGE_BANDS[0], np.where(age <= 54, AGE_BANDS[1], AGE_BANDS[2]))


def rake(w, cats, targets, iters=50):
    """IPF of weights w so that, for each variable, shares match targets."""
    w = w.copy()
    for _ in range(iters):
        for var, tgt in targets.items():
            tot = w.sum()
            for c, share in tgt.items():
                m = cats[var] == c
                cur = w[m].sum()
                if cur > 0 and share > 0:
                    w[m] *= share * tot / cur
    return w


def main(seed=2):
    rng = np.random.default_rng(seed)
    pp = pd.read_csv(ACS / "pums/psam_p25.csv", dtype={"SERIALNO": str, "PUMA": str},
                     usecols=["SERIALNO", "PUMA", "PWGTP", "AGEP", "ESR"])
    hh = pd.read_csv(ACS / "pums/psam_h25.csv", dtype={"SERIALNO": str, "PUMA": str},
                     usecols=["SERIALNO", "PUMA", "VEH", "HUPAC"])
    d = pp[(pp.PUMA == CAMBRIDGE_PUMA) & pp.ESR.isin([1, 2, 4, 5]) & (pp.AGEP >= 16)]
    d = d.merge(hh[hh.PUMA == CAMBRIDGE_PUMA].drop(columns="PUMA"), on="SERIALNO", how="inner")
    d = d[d.VEH.notna()]  # workers in households (not group quarters)
    d["age_band"] = band(d.AGEP)
    d["veh"] = np.select([d.VEH == 0, d.VEH == 1], ["0", "1"], "2+")
    d["kids"] = np.select([d.HUPAC.isin([1, 3]), d.HUPAC == 2], ["under6", "6to17"], "none")
    d = d.reset_index(drop=True)
    print(f"PUMS donors: {len(d)} employed Cambridge residents in households ({d.PWGTP.sum():,} weighted)")
    city_kids = d.groupby("kids").PWGTP.sum() / d.PWGTP.sum()

    veh = sf_rows("b08014", "1400000US25017")
    fam = sf_rows("b11004", "1400000US25017")
    fam_city = sf_rows("b11004", "1600000US2511000").iloc[0]

    def kid_shares(r):
        u6 = r[["B11004_E004", "B11004_E005", "B11004_E011", "B11004_E012", "B11004_E017", "B11004_E018"]].sum()
        o6 = r[["B11004_E006", "B11004_E013", "B11004_E019"]].sum()
        return u6 / max(r.B11004_E001, 1), o6 / max(r.B11004_E001, 1)
    cu6, co6 = kid_shares(fam_city)

    p = pd.read_csv(OUT / "persons_all.csv", dtype={"home_block": str, "work_block": str, "home_tract": str})
    p["kids"], p["veh"], p["pums_donor"] = "none", "1", -1
    for tract, idx in p.groupby("home_tract").groups.items():
        geo = "1400000US" + tract
        targets = {}
        if geo in veh.index and veh.loc[geo, "B08014_E001"] > 0:
            v = veh.loc[geo]
            targets["veh"] = {"0": v.B08014_E002 / v.B08014_E001, "1": v.B08014_E003 / v.B08014_E001,
                              "2+": v[["B08014_E004", "B08014_E005", "B08014_E006", "B08014_E007"]].sum() / v.B08014_E001}
        if geo in fam.index and fam.loc[geo, "B11004_E001"] > 0:
            tu6, to6 = kid_shares(fam.loc[geo])
            ku6 = city_kids.get("under6", 0) * (tu6 / cu6 if cu6 else 1)
            ko6 = city_kids.get("6to17", 0) * (to6 / co6 if co6 else 1)
            s = min(1.0, ku6 + ko6)
            ku6, ko6 = ku6 * s / max(ku6 + ko6, 1e-9), ko6 * s / max(ku6 + ko6, 1e-9)
            targets["kids"] = {"under6": ku6, "6to17": ko6, "none": 1 - ku6 - ko6}
        w = rake(d.PWGTP.to_numpy(float), d, targets)
        for ab, sub in p.loc[idx].groupby("age_band").groups.items():
            m = (d.age_band == ab).to_numpy()
            ww = w * m
            pick = rng.choice(len(d), len(sub), p=ww / ww.sum())
            p.loc[sub, "kids"] = d.kids.to_numpy()[pick]
            p.loc[sub, "veh"] = d.veh.to_numpy()[pick]
            p.loc[sub, "pums_donor"] = pick
    p.to_csv(OUT / "persons_attr.csv", index=False)

    # checks: city-wide shares of the synthetic residents vs ACS/PUMS
    vc = sf_rows("b08014", "1600000US2511000").iloc[0]
    print("vehicles  synthetic:", p.veh.value_counts(normalize=True).reindex(VEH).round(3).to_dict(),
          " ACS B08014 Cambridge:", {"0": round(vc.B08014_E002 / vc.B08014_E001, 3), "1": round(vc.B08014_E003 / vc.B08014_E001, 3),
                                      "2+": round(1 - (vc.B08014_E002 + vc.B08014_E003) / vc.B08014_E001, 3)})
    print("children  synthetic:", p.kids.value_counts(normalize=True).reindex(KIDS).round(3).to_dict(),
          " PUMS Cambridge workers:", city_kids.reindex(KIDS).round(3).to_dict())
    print("wrote", OUT / "persons_attr.csv")


if __name__ == "__main__":
    main()
