"""Shared paths, constants and small geometry helpers for the synthetic-travel
pipeline (numpy only: no shapely/scipy in the plain Python this runs on)."""
import json
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
# The Cambridge 3D model (its own repository) supplies the building table and
# tile index. Set CAMBRIDGE_3D if it is not next to this repository.
MODEL3D = Path(os.environ.get("CAMBRIDGE_3D", ROOT.parent / "cambridge-3d-inman"))
RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "out" / "synth"
OUT.mkdir(parents=True, exist_ok=True)

YEAR = 2024
CAMBRIDGE_PUMA = "00611"      # 2020 PUMA = exactly Cambridge's 33 tracts
LAT0, LON0 = 42.375, -71.11   # local metric frame for distances
KX = 111_320 * np.cos(np.radians(LAT0))
KY = 110_540

AGE_BANDS = ["29_or_younger", "30_to_54", "55_or_older"]
MODES = ["walk", "bike", "transit", "car"]
KIDS = ["none", "under6", "6to17"]   # youngest own/related child in the household
VEH = ["0", "1", "2+"]


def xy(lat, lon):
    """lat/lon (arrays) -> local metres (x east, y north)."""
    return (np.asarray(lon) - LON0) * KX, (np.asarray(lat) - LAT0) * KY


def latlon(x, y):
    return np.asarray(y) / KY + LAT0, np.asarray(x) / KX + LON0


def load_geojson(path):
    return json.load(open(path))["features"]


def rings(geom):
    """Outer rings of a (Multi)Polygon as lists of [lon, lat]."""
    if geom is None:
        return []
    if geom["type"] == "Polygon":
        return [geom["coordinates"][0]]
    if geom["type"] == "MultiPolygon":
        return [p[0] for p in geom["coordinates"]]
    return []


def ring_area_m2(ring):
    r = np.asarray(ring)[:, :2]
    x, y = xy(r[:, 1], r[:, 0])
    return 0.5 * abs(np.dot(x, np.roll(y, 1)) - np.dot(y, np.roll(x, 1)))


def points_in_ring(px, py, ring):
    """Vectorised even-odd test of points (lon=px, lat=py) against one ring."""
    r = np.asarray(ring)[:, :2]
    x1, y1 = r[:, 0], r[:, 1]
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    inside = np.zeros(len(px), bool)
    for a, b, c, d in zip(x1, y1, x2, y2):
        cross = (b > py) != (d > py)
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = (c - a) * (py - b) / (d - b) + a
        inside ^= cross & (px < xint)
    return inside


def assign_points_to_polygons(lat, lon, polys, ids, cell=0.002):
    """For each point, the id of the polygon containing it (or None).
    polys: list of geometries; a grid of `cell` degrees limits the tests."""
    lat, lon = np.asarray(lat), np.asarray(lon)
    out = np.full(len(lat), None, object)
    gx, gy = np.floor(lon / cell).astype(int), np.floor(lat / cell).astype(int)
    grid = {}
    for i, k in enumerate(zip(gx, gy)):
        grid.setdefault(k, []).append(i)
    for geom, pid in zip(polys, ids):
        for ring in rings(geom):
            r = np.asarray(ring)[:, :2]
            x0, y0 = np.floor(r.min(0) / cell).astype(int)
            x1, y1 = np.floor(r.max(0) / cell).astype(int)
            cand = [i for cx in range(x0, x1 + 1) for cy in range(y0, y1 + 1)
                    for i in grid.get((cx, cy), ())]
            if not cand:
                continue
            cand = np.array(cand)
            cand = cand[out[cand] == None]  # noqa: E711
            if len(cand) == 0:
                continue
            hit = points_in_ring(lon[cand], lat[cand], ring)
            out[cand[hit]] = pid
    return out


def city_boundary():
    return [g["geometry"] for g in load_geojson(RAW / "vector" / "city_boundary.geojson")]


def in_cambridge(lat, lon):
    lat, lon = np.asarray(lat, float), np.asarray(lon, float)
    inside = np.zeros(len(lat), bool)
    for g in city_boundary():
        for ring in rings(g):
            inside |= points_in_ring(lon, lat, ring)
    return inside


def weighted_choice(rng, weights):
    w = np.asarray(weights, float)
    s = w.sum()
    if s <= 0:
        return rng.integers(len(w))
    return rng.choice(len(w), p=w / s)
