"""Step 2: one row per job held by a Cambridge resident (LODES 2024 origin-
destination, all jobs, Massachusetts workplaces), with home and workplace
placed on real buildings.

    python3 synth/population.py   -> data/out/synth/persons_all.csv

- Home: a residential building in the home census block, chosen in
  proportion to its dwelling units (block point if the block has none).
- Work in Cambridge: a building in the work block, in proportion to its
  non-residential floor area.
- Harvard's and MIT's payroll blocks are spread instead (see INSTITUTIONS):
  a share of their jobs is really outside Cambridge (Harvard's Allston and
  other Boston sites; MIT Lincoln Laboratory in Lexington) and is marked as
  working outside; the rest go to the institution's academic buildings in
  proportion to floor area (gyms, theatres and warehouses at a quarter).
- Work outside Cambridge: the block point (only used for distances).

All Cambridge residents' jobs are kept here (not only those working in
Cambridge) because the commute-mode model is calibrated on all residents.
"""
import numpy as np
import pandas as pd

from common import AGE_BANDS, OUT, RAW, YEAR, latlon, xy

AGES = {"SA01": AGE_BANDS[0], "SA02": AGE_BANDS[1], "SA03": AGE_BANDS[2]}
LOW_DENSITY_STYLES = {"GYM", "LIVE THEATRE", "STORAGE-WHSE", "DISTRIB-WHSE", "CLUB-HOUSE", "INDUST-MFCTR"}

# Payroll blocks that stand for a whole institution, and the share of that
# institution's staff who work in Cambridge:
# - Harvard: HR headcount by location, Fall 2023 (oira.harvard.edu): Cambridge
#   12,989 of 20,667. Longwood (4,346) has its own LODES block next to Harvard
#   Medical School (7.7k education jobs), so it is taken as not in this block:
#   Cambridge share = 12,989 / (20,667 - 4,346) = 0.796.
# - MIT: 17,490 employees including ~4,500 at Lincoln Laboratory (MIT Facts,
#   FY2025); no Lexington block holds them, so they are taken as in this block:
#   Cambridge share = (17,490 - 4,500) / 17,490 = 0.743.
INSTITUTIONS = {
    "250173537004006": ("harvard", 12_989 / (20_667 - 4_346)),
    "250173531022003": ("mit", (17_490 - 4_500) / 17_490),
}


def main(seed=1):
    rng = np.random.default_rng(seed)
    xw = pd.read_csv(RAW / "lodes/ma_xwalk.csv.gz", dtype={"tabblk2020": str, "trct": str},
                     usecols=["tabblk2020", "trct", "ctycsubname", "blklatdd", "blklondd"]).set_index("tabblk2020")
    cam = set(xw.index[xw.ctycsubname.fillna("").str.startswith("Cambridge city")])

    od = pd.read_csv(RAW / f"lodes/ma_od_main_JT00_{YEAR}.csv.gz", dtype={"w_geocode": str, "h_geocode": str},
                     usecols=["w_geocode", "h_geocode", *AGES])
    od = od[od.h_geocode.isin(cam)]
    od = od.melt(id_vars=["w_geocode", "h_geocode"], var_name="age", value_name="n")
    od = od[od.n > 0]
    p = od.loc[od.index.repeat(od.n)].reset_index(drop=True)
    p["age_band"] = p.age.map(AGES)
    p = p.rename(columns={"h_geocode": "home_block", "w_geocode": "work_block"}).drop(columns=["age", "n"])
    p = p.sample(frac=1, random_state=seed).reset_index(drop=True)  # no ordering artefacts
    p.insert(0, "pid", np.arange(len(p)))
    p["home_tract"] = p.home_block.map(xw.trct)
    print("Cambridge residents' jobs:", len(p))

    b = pd.read_csv(OUT / "buildings.csv", dtype={"block": str, "parcel": str})
    b["inst_w"] = b.academic_m2 * np.where(b["style"].isin(LOW_DENSITY_STYLES), 0.25, 1.0)

    def pick(block_series, weight_col):
        """For each block in the series, a building chosen by weight (or None)."""
        out = pd.Series(None, index=block_series.index, dtype=object)
        groups = {k: g for k, g in b[b[weight_col] > 0].groupby("block")}
        for blk, idx in block_series.groupby(block_series).groups.items():
            g = groups.get(blk)
            if g is None:
                continue
            w = g[weight_col].to_numpy()
            out[idx] = g.model_id.to_numpy()[rng.choice(len(g), len(idx), p=w / w.sum())]
        return out

    p["home_bldg"] = pick(p.home_block, "res_units")
    p["work_in_cambridge"] = p.work_block.isin(cam)
    p["work_note"] = ""
    wc = p.work_in_cambridge & ~p.work_block.isin(INSTITUTIONS)
    p["work_bldg"] = None
    p.loc[wc, "work_bldg"] = pick(p.work_block[wc], "nonres_m2")
    for blk, (inst, share) in INSTITUTIONS.items():
        m = (p.work_block == blk).to_numpy()
        stay = rng.random(m.sum()) < share
        cand = b[(b.owner == inst) & (b.inst_w > 0)]
        w = cand.inst_w.to_numpy()
        bld = np.full(m.sum(), None, object)
        bld[stay] = cand.model_id.to_numpy()[rng.choice(len(cand), stay.sum(), p=w / w.sum())]
        p.loc[m, "work_bldg"] = bld
        p.loc[m, "work_note"] = np.where(stay, f"{inst} (spread)", f"{inst} (site outside Cambridge)")
        p.loc[np.flatnonzero(m)[~stay], "work_in_cambridge"] = False
        print(f"{inst}: {m.sum()} jobs in its payroll block among residents; {stay.sum()} kept in Cambridge")

    # coordinates: the building's point, else the block point with a small offset
    bl = b.set_index("model_id")
    for end in ("home", "work"):
        bid = p[f"{end}_bldg"]
        lat = bid.map(bl.lat).to_numpy(float)
        lon = bid.map(bl.lon).to_numpy(float)
        miss = np.isnan(lat)
        blat = p[f"{end}_block"].map(xw.blklatdd).to_numpy(float)
        blon = p[f"{end}_block"].map(xw.blklondd).to_numpy(float)
        x, y = xy(blat[miss], blon[miss])
        r, t = 30 * np.sqrt(rng.random(miss.sum())), rng.random(miss.sum()) * 2 * np.pi
        lat[miss], lon[miss] = latlon(x + r * np.cos(t), y + r * np.sin(t))
        p[f"{end}_lat"], p[f"{end}_lon"] = lat.round(6), lon.round(6)
        if end == "home":
            print(f"homes on a building: {(~miss).mean():.3f}")
        else:
            print(f"Cambridge workplaces on a building: {(~miss[p.work_in_cambridge.to_numpy()]).mean():.3f}")
    # off-site Harvard/MIT jobs: Harvard's Allston campus; MIT Lincoln Laboratory (Lexington)
    for inst, (lat_, lon_) in {"harvard": (42.3637, -71.1250), "mit": (42.4590, -71.2668)}.items():
        m = p.work_note == f"{inst} (site outside Cambridge)"
        p.loc[m, "work_lat"], p.loc[m, "work_lon"] = lat_, lon_
    hx, hy = xy(p.home_lat, p.home_lon)
    wx, wy = xy(p.work_lat, p.work_lon)
    p["commute_km"] = (np.hypot(hx - wx, hy - wy) / 1000).round(3)
    p.to_csv(OUT / "persons_all.csv", index=False)
    print("work in Cambridge after spreading:", int(p.work_in_cambridge.sum()), " wrote", OUT / "persons_all.csv")


if __name__ == "__main__":
    main()
