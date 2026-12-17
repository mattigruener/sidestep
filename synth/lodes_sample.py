"""Sample home/work locations of people who live or work in Cambridge, from
the Census LODES origin-destination data behind OnTheMap.

LODES counts jobs between pairs of 2020 census blocks (home block -> work
block). This draws individual jobs at random, weighted by those counts, and
places each end at its block's internal point plus a small random offset
(LODES has no finer location than the block).

    python3 synth/lodes_sample.py --year 2024 --n 2000 --seed 0

Inputs (downloaded once to data/raw/lodes/ from
https://lehd.ces.census.gov/data/lodes/LODES8/ma/):
    od/ma_od_main_JT00_<year>.csv.gz   home and work both in MA
    od/ma_od_aux_JT00_<year>.csv.gz    work in MA, home in another state
    ma_xwalk.csv.gz                    block -> lat/lon, town
JT00 = all jobs. Out-of-state homes have no coordinates here (they would
need the other states' crosswalks) and are written with empty home_lat/lon.

Output: data/out/lodes/cambridge_<year>_samples.csv with one row per
sampled person:
    group            "lives_in_cambridge" or "works_in_cambridge"
    age_band         "29_or_younger", "30_to_54" or "55_or_older" (the only
                     age detail LODES gives)
    home_block, work_block
    home_lat, home_lon, work_lat, work_lon
    home_in_cambridge, work_in_cambridge

Also writes data/out/lodes/cambridge_<year>_live_and_work.csv: not a sample
but every job whose home and work blocks are both in Cambridge, one row per
job (each block pair repeated by its count in each age band), with the same
columns minus group and the two flags, placed the same way.
"""
import argparse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "lodes"
OUT = ROOT / "data" / "out" / "lodes"
BASE = "https://lehd.ces.census.gov/data/lodes/LODES8/ma/"
AGES = {"SA01": "29_or_younger", "SA02": "30_to_54", "SA03": "55_or_older"}
JITTER_M = 30.0  # random offset around the block's point, metres


def fetch(rel):
    path = RAW / Path(rel).name
    if not path.exists():
        RAW.mkdir(parents=True, exist_ok=True)
        print("downloading", rel)
        urllib.request.urlretrieve(BASE + rel, path)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--year", type=int, default=2024)
    ap.add_argument("--n", type=int, default=2000, help="people per group")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)

    xw = pd.read_csv(fetch("ma_xwalk.csv.gz"), dtype={"tabblk2020": str},
                     usecols=["tabblk2020", "ctycsubname", "blklatdd", "blklondd"])
    xw = xw.set_index("tabblk2020")
    cam = xw.index[xw.ctycsubname.fillna("").str.startswith("Cambridge city")]

    od = pd.concat([
        pd.read_csv(fetch(f"od/ma_od_{part}_JT00_{a.year}.csv.gz"),
                    usecols=["w_geocode", "h_geocode", "S000", *AGES],
                    dtype={"w_geocode": str, "h_geocode": str})
        for part in ("main", "aux")
    ])
    # one row per (block pair, age band), weighted by that band's job count,
    # so each sampled job also gets an age band
    od = od.melt(id_vars=["w_geocode", "h_geocode"], value_vars=list(AGES),
                 var_name="age_band", value_name="jobs")
    od = od[od.jobs > 0]
    od["age_band"] = od.age_band.map(AGES)
    od["home_in_cambridge"] = od.h_geocode.isin(cam)
    od["work_in_cambridge"] = od.w_geocode.isin(cam)

    rows = []
    for group, mask in (("lives_in_cambridge", od.home_in_cambridge),
                        ("works_in_cambridge", od.work_in_cambridge)):
        sub = od[mask]
        print(f"{group}: {sub.jobs.sum():,} jobs")
        pick = rng.choice(len(sub), size=a.n, p=sub.jobs / sub.jobs.sum())
        s = sub.iloc[pick].reset_index(drop=True)
        rows.append(s.assign(group=group))
    s = pd.concat(rows, ignore_index=True)

    # every job with both ends in Cambridge, one row each
    both = od[od.home_in_cambridge & od.work_in_cambridge]
    both = both.loc[both.index.repeat(both.jobs)].reset_index(drop=True)
    print(f"live_and_work: {len(both):,} jobs")

    s = place(s, xw, rng)
    both = place(both, xw, rng)
    OUT.mkdir(parents=True, exist_ok=True)
    cols = ["group", "age_band", "home_block", "work_block", "home_lat", "home_lon",
            "work_lat", "work_lon", "home_in_cambridge", "work_in_cambridge"]
    for df, name, c in ((s, "samples", cols), (both, "live_and_work", cols[1:8])):
        path = OUT / f"cambridge_{a.year}_{name}.csv"
        df[c].to_csv(path, index=False)
        print("wrote", path, len(df), "rows")


def place(s, xw, rng):
    """Block -> lat/lon for both ends, plus a random offset within JITTER_M."""
    s = s.copy()
    for end, col in (("home", "h_geocode"), ("work", "w_geocode")):
        ll = xw.reindex(s[col])
        lat = ll.blklatdd.to_numpy()
        lon = ll.blklondd.to_numpy()
        # uniform offset in a disc of JITTER_M metres
        r = JITTER_M * np.sqrt(rng.random(len(s)))
        t = rng.random(len(s)) * 2 * np.pi
        s[f"{end}_lat"] = (lat + r * np.sin(t) / 111_320).round(6)
        s[f"{end}_lon"] = (lon + r * np.cos(t) / (111_320 * np.cos(np.radians(lat)))).round(6)

    return s.rename(columns={"h_geocode": "home_block", "w_geocode": "work_block"})


if __name__ == "__main__":
    main()
