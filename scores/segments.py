"""Cut the walkable network into ~50 m segments with stable IDs.

Two sources:
  * the city's sidewalk centerlines (sidewalk_centerlines): every sidewalk, crosswalk and many
    campus paths;
  * OpenStreetMap paths that the city layer doesn't have: paths through parks and along the
    river, pedestrian streets, shared-use paths (Linear Park, the Charles paths), steps. Only the
    parts more than 7 m from a city sidewalk are kept, inside Cambridge (plus 20 m).

Writes data/out/scores/segments.geojson: LineStrings in lon/lat (5 decimals), each with
  id       sw_<hash of the city's line>_<piece>     city sidewalks (stable while the line is unchanged)
           fp_<OSM way id>_<part>_<piece>           OSM paths (stable while the way is unchanged)
  src      sidewalk_centerlines | osm_paths
  kind     sidewalk, or the OSM path type: footway, path, pedestrian, cycleway, steps, track, living_street
  len_m    length in metres
Every score file is keyed by these IDs.

Run from the repository root:  .venv/bin/python scores/segments.py
"""
from __future__ import annotations

import collections
import hashlib
import math
import re

import numpy as np
import pyogrio
import shapely
from shapely.geometry import LineString, shape
from shapely.ops import substring

from common import OUT, RAW, REPO, need, read_geojson, to_ll, to_m, write_json

TARGET_M = 50
DEDUP_M = 7          # OSM path parts within this distance of a city sidewalk are the same walkway
MIN_PATH_M = 15      # shorter leftover bits of OSM paths are dropped
OSM = REPO / "data/raw/osm/cambridge.osm.pbf"

PATH_TYPES = {"footway", "path", "pedestrian", "cycleway", "steps", "track", "living_street", "bridleway"}
NOT_A_PATH = {"sidewalk", "crossing", "traffic_island", "access_aisle", "private"}   # footway=* already covered or not walkable
NO_ACCESS = {"private", "no", "customers"}


def proj(g):
    return shapely.transform(g, lambda a: np.column_stack(to_m(a[:, 0], a[:, 1])))


def unproj(g):
    return shapely.transform(g, lambda a: np.column_stack(to_ll(a[:, 0], a[:, 1])))


def line_key(coords) -> str:
    s = ";".join(f"{x:.5f},{y:.5f}" for x, y in coords)
    return hashlib.sha1(s.encode()).hexdigest()[:8]


def cut(line, prefix: str, src: str, kind: str):
    """~50 m pieces of a projected line: pieces of 40-62 m, short lines stay whole."""
    n = max(1, math.ceil(line.length / TARGET_M - 0.25))
    step = line.length / n
    for k in range(n):
        piece = substring(line, k * step, (k + 1) * step) if n > 1 else line
        if piece.length < 0.5:
            continue
        ll = unproj(piece)
        yield {"type": "Feature",
               "properties": {"id": f"{prefix}_{k}", "src": src, "kind": kind, "len_m": round(piece.length, 1)},
               "geometry": {"type": "LineString", "coordinates": [[round(x, 5), round(y, 5)] for x, y in ll.coords]}}


def tag(t, k):
    m = re.search(r'"%s"=>"([^"]*)"' % k, t if isinstance(t, str) else "")
    return m.group(1) if m else None


def osm_paths(sidewalks_m, city_m):
    df = pyogrio.read_dataframe(need(OSM, "Run synth/fetch.py (OpenStreetMap extract)."), layer="lines",
                                columns=["osm_id", "highway", "other_tags"])
    df = df[df.highway.isin(PATH_TYPES)]
    keep = []
    for osm_id, hw, t, g in zip(df.osm_id, df.highway, df.other_tags, df.geometry):
        if tag(t, "footway") in NOT_A_PATH or tag(t, "access") in NO_ACCESS or tag(t, "indoor") == "yes":
            continue
        if hw == "cycleway" and tag(t, "foot") == "no":
            continue
        layer, level = tag(t, "layer"), tag(t, "level") or ""
        if (layer and layer.lstrip("-").isdigit() and int(layer) < 0) or level.startswith("-"):
            continue                                       # tunnels and underground passages
        keep.append((osm_id, hw, proj(g)))
    near = shapely.union_all(shapely.buffer(sidewalks_m, DEDUP_M, quad_segs=2))
    area = city_m.buffer(20)
    out, dropped = [], collections.Counter()
    for osm_id, hw, g in keep:
        rest = shapely.intersection(shapely.difference(g, near), area)
        parts = [p for p in shapely.get_parts(shapely.line_merge(rest)) if p.geom_type == "LineString"]
        long_parts = [p for p in parts if p.length >= MIN_PATH_M]
        dropped["duplicate or outside"] += g.length - sum(p.length for p in parts)
        dropped["short leftover"] += sum(p.length for p in parts) - sum(p.length for p in long_parts)
        for j, p in enumerate(long_parts):
            out.append((f"fp_{osm_id}_{j}", hw, p))
    return out, dropped


def main() -> None:
    src = need(RAW / "sidewalk_centerlines.geojson",
               "Run: python3 place_data/scripts/fetch.py --only sidewalk_centerlines")
    feats, seen, sidewalks_m = [], set(), []
    for f in read_geojson(src):
        g = f["geometry"]
        parts = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
        for coords in parts:
            if len(coords) < 2:
                continue
            key = line_key(coords)
            while key in seen:  # identical duplicate line: keep it, make the id unique
                key = hashlib.sha1(key.encode()).hexdigest()[:8]
            seen.add(key)
            line = proj(LineString(coords))
            sidewalks_m.append(line)
            feats.extend(cut(line, f"sw_{key}", "sidewalk_centerlines", "sidewalk"))
    n_sw, km_sw = len(feats), sum(f["properties"]["len_m"] for f in feats) / 1000

    city = shapely.union_all([proj(shape(f["geometry"])) for f in read_geojson(need(RAW / "city_boundary.geojson",
                                                                                     "Fetch city_boundary."))])
    paths, dropped = osm_paths(np.array(sidewalks_m), city)
    kinds = collections.Counter()
    for prefix, hw, line in paths:
        for f in cut(line, prefix, "osm_paths", hw):
            feats.append(f)
            kinds[hw] += f["properties"]["len_m"]
    write_json(OUT / "segments.geojson", {"type": "FeatureCollection", "features": feats})
    km_fp = sum(kinds.values()) / 1000
    print(f"{n_sw} sidewalk segments ({km_sw:.0f} km) + {len(feats) - n_sw} OSM path segments ({km_fp:.0f} km) "
          f"-> data/out/scores/segments.geojson")
    print("  OSM paths kept by type (km):", ", ".join(f"{k} {v / 1000:.1f}" for k, v in kinds.most_common()))
    print("  OSM path length dropped (km):", ", ".join(f"{k} {v / 1000:.0f}" for k, v in dropped.items()))


if __name__ == "__main__":
    main()
