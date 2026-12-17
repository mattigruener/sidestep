#!/usr/bin/env python3
"""Add lat/lon to a CSV of Cambridge street addresses, using the city's own
address points (catalog id `address_points`). No external geocoding service.

    python place_data/scripts/fetch.py --only address_points
    python place_data/scripts/geocode.py place_data/curated/cambridge_local_first_guide_2026.csv \
        place_data/curated/cambridge_local_first_locations.csv

Input needs `name` and `address` columns. A listing with several addresses
("272 Walden St & 368 Huron Ave", "114 Mt Auburn St, 190 Mass Ave") becomes
one output row per location, so every row is a point on the map.

Output columns added: location_address, lat, lon, geocode_match
  exact          number + street found in the city address list
  nearest_number street found, closest house number on the same side used
  street_only    street found but no usable number (lat/lon = street midpoint)
  not_found      not matched (outside Cambridge, PO box, typo…) — fix by hand
  no_address     listing has no street address (online / service business)
"""
from __future__ import annotations

import csv
import json
import os
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent  # place_data/
RAW = Path(os.environ.get("PLACE_DATA_RAW", ROOT.parent / "data" / "raw" / "place_data"))
ADDRESS_POINTS = RAW / "address_points.geojson"

SUFFIX = {
    "avenue": "ave", "av": "ave", "street": "st", "road": "rd", "drive": "dr",
    "place": "pl", "square": "sq", "parkway": "pkwy", "terrace": "ter", "court": "ct",
    "lane": "ln", "circle": "cir", "boulevard": "blvd", "highway": "hwy",
}
ALIASES = {
    "mass ave": "massachusetts ave",
    "mount auburn st": "mt auburn st",
    "john f kennedy st": "jfk st",
    "w kendall st": "west kendall st",
    "e kendall st": "east kendall st",
    "lake view ave": "lakeview ave",
}
UNIT = re.compile(r",?\s*(\b\d+(st|nd|rd|th)\s+floor\b|\b(suite|ste|unit|apt)\b\.?\s*[\w-]+|#\s*[\w-]+)", re.I)
OUTSIDE = re.compile(r",\s*(somerville|boston|dorchester|arlington|belmont|watertown|medford|west newton|newton|brookline)\b", re.I)


def norm_street(s: str) -> str:
    s = s.lower().replace(".", "").replace(",", " ")
    s = re.sub(r"\b(cambridge|ma|massachusetts\s+\d{5}|\d{5})\s*$", "", s).strip()
    words = [SUFFIX.get(w, w) for w in s.split()]
    s = " ".join(words)
    return ALIASES.get(s, s)


def load_index():
    feats = json.loads(ADDRESS_POINTS.read_text())["features"]
    by_street: dict[str, list[tuple[int, str, float, float]]] = {}
    for f in feats:
        p = f["properties"]
        if not p.get("StName") or p.get("lat") is None:
            continue
        num = re.match(r"\d+", str(p.get("StNm") or ""))
        by_street.setdefault(norm_street(p["StName"]), []).append(
            (int(num.group()) if num else -1, str(p.get("StNm") or ""), p["lat"], p["lon"])
        )
    return by_street


def split_addresses(addr: str) -> list[str]:
    """'3 Cambridge Locations:; 114 Mt Auburn St, 190 Mass Ave; 40 Erie St' → three addresses."""
    if not addr:
        return []
    # drop unit details first so "30 JFK St, 2nd Floor" stays one address
    addr = UNIT.sub("", addr)
    parts = re.split(r";|\s&\s|,\s(?=\d)", addr)
    parts = [p.strip() for p in parts if p.strip() and not p.strip().endswith(":")]
    return [p for p in parts if re.search(r"\d+\s+[A-Za-z]", p)] or parts


def geocode_one(addr: str, idx) -> tuple[float | None, float | None, str]:
    if OUTSIDE.search(addr):
        return None, None, "not_found"
    # number + street, possibly after a building name ("Eastern Edge Food Hall 290 Main St")
    m = re.search(r"(?:^|\s)(\d+)[A-Za-z]?(?:-\d+)?\s+([A-Za-z].+)$", addr)
    if not m:
        street = norm_street(addr)
        pts = idx.get(street)
        if pts:
            return statistics.mean(p[2] for p in pts), statistics.mean(p[3] for p in pts), "street_only"
        return None, None, "not_found"
    num, street = int(m.group(1)), norm_street(m.group(2))
    pts = idx.get(street)
    if not pts:
        return None, None, "not_found"
    exact = [p for p in pts if p[0] == num]
    if exact:
        return exact[0][2], exact[0][3], "exact"
    same_side = [p for p in pts if p[0] >= 0 and p[0] % 2 == num % 2] or [p for p in pts if p[0] >= 0]
    if same_side:
        best = min(same_side, key=lambda p: abs(p[0] - num))
        return best[2], best[3], "nearest_number"
    return statistics.mean(p[2] for p in pts), statistics.mean(p[3] for p in pts), "street_only"


def main(src: str, dst: str) -> None:
    if not ADDRESS_POINTS.exists():
        sys.exit("Run first: python place_data/scripts/fetch.py --only address_points")
    idx = load_index()
    rows = list(csv.DictReader(open(src, encoding="utf-8")))
    out = []
    for r in rows:
        addrs = split_addresses(r.get("address", ""))
        if not addrs:
            out.append({**r, "location_address": "", "lat": "", "lon": "", "geocode_match": "no_address"})
            continue
        for a in addrs:
            lat, lon, how = geocode_one(a, idx)
            out.append({
                **r,
                "location_address": a,
                "lat": f"{lat:.6f}" if lat else "",
                "lon": f"{lon:.6f}" if lon else "",
                "geocode_match": how,
            })
    with open(dst, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    counts: dict[str, int] = {}
    for o in out:
        counts[o["geocode_match"]] = counts.get(o["geocode_match"], 0) + 1
    print(f"{len(out)} locations → {dst}  {counts}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
