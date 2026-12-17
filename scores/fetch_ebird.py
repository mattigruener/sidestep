"""Fetch eBird passerine records (via GBIF, no key) for the Cambridge box, May-June, for the birdsong score.

  .venv/bin/python scores/fetch_ebird.py 2021 2022 2023 2024     (one file per year; skips years already fetched)

Writes data/raw/gbif_ebird/passerines_may_jun_<year>.json: a list of compact records
[checklist id, location id, lat, lon, species key, month, day, start time "HH:MM" or ""].
Deep offsets are very slow on GBIF (and capped at 100,000), so each year is fetched one day at a time.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from common import REPO

DIR = REPO / "data" / "raw" / "gbif_ebird"
API = "https://api.gbif.org/v1/occurrence/search"
BASE = {"datasetKey": "4fa7b334-ce0d-4e88-aaae-2e0c138d049e",   # eBird Observation Dataset
        "decimalLatitude": "42.35,42.405", "decimalLongitude": "-71.165,-71.06",
        "orderKey": 729}                                          # Passeriformes
PAGE = 300


def get(params: dict) -> dict:
    url = API + "?" + urllib.parse.urlencode(params)
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "road-scores/0.1"}), timeout=60) as r:
                return json.load(r)
        except Exception as e:  # noqa: BLE001
            time.sleep(2 + 4 * attempt)
            err = e
    raise RuntimeError(f"{url}: {err}")


def compact(r: dict) -> list:
    return [r.get("eventID", ""), r.get("locality", ""), round(r["decimalLatitude"], 5), round(r["decimalLongitude"], 5),
            r.get("speciesKey") or r.get("taxonKey"), r.get("month"), r.get("day"), (r.get("eventTime") or "")[:5]]


def fetch_day(day: dt.date) -> list:
    q = dict(BASE, eventDate=day.isoformat())
    recs, off = [], 0
    while True:
        r = get(dict(q, limit=PAGE, offset=off))
        recs += [compact(x) for x in r["results"] if "decimalLatitude" in x]
        off += PAGE
        if r.get("endOfRecords", True) or off >= r.get("count", 0):
            return recs


def fetch_months(year: int, months=(5, 6)) -> list:
    days = [dt.date(year, m, 1) + dt.timedelta(d) for m in months for d in range(31)]
    days = sorted({d for d in days if d.month in months})
    with ThreadPoolExecutor(6) as ex:
        out = list(ex.map(fetch_day, days))
    recs = [r for day in out for r in day]
    print(f"  {year}: {len(recs)} records over {len(days)} days", flush=True)
    return recs


def main(years: list[int]) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    for y in years:
        path = DIR / f"passerines_may_jun_{y}.json"
        if path.exists():
            print(f"{path.name} exists, skipped"); continue
        recs = fetch_months(y)
        # de-duplicate (paging under concurrent index updates can repeat a record)
        recs = [list(t) for t in dict.fromkeys(tuple(r) for r in recs)]
        path.write_text(json.dumps(recs, separators=(",", ":")))
        print(f"{path.name}: {len(recs)} records", flush=True)


if __name__ == "__main__":
    main([int(a) for a in sys.argv[1:]] or [2021, 2022, 2023, 2024])
