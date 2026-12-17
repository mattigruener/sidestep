"""Shared paths, projection and time periods for the road scores."""
from __future__ import annotations

import json
from pathlib import Path

from pyproj import Transformer

REPO = Path(__file__).resolve().parent.parent
RAW = REPO / "data" / "raw" / "place_data"      # place_data/scripts/fetch.py downloads here
VECTOR = REPO / "data" / "raw" / "vector"       # synth/fetch.py downloads here
OUT = REPO / "data" / "out" / "scores"

# Massachusetts State Plane (metres): all distance maths happens here, files stay in lon/lat.
_fwd = Transformer.from_crs(4326, 26986, always_xy=True)
_inv = Transformer.from_crs(26986, 4326, always_xy=True)
to_m = _fwd.transform
to_ll = _inv.transform

# Time-of-day scores give one value per period, in this order. Hours are [start, end).
PERIODS = [
    {"id": "early", "label": "Early morning", "hours": [5, 7]},
    {"id": "am", "label": "Morning peak", "hours": [7, 10]},
    {"id": "midday", "label": "Midday", "hours": [10, 16]},
    {"id": "pm", "label": "Evening peak", "hours": [16, 19]},
    {"id": "evening", "label": "Evening", "hours": [19, 22]},
    {"id": "night", "label": "Night", "hours": [22, 5]},
]


def period_hours(p: dict) -> list[int]:
    a, b = p["hours"]
    return list(range(a, b)) if a < b else list(range(a, 24)) + list(range(0, b))


def read_geojson(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["features"]


def need(path: Path, how: str) -> Path:
    if not path.exists():
        raise SystemExit(f"Missing {path.relative_to(REPO)}. {how}")
    return path


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, separators=(",", ":")))
    tmp.replace(path)


def load_segments() -> list[dict]:
    return read_geojson(need(OUT / "segments.geojson", "Run: .venv/bin/python scores/segments.py"))


def register(score: dict) -> None:
    """Add or replace one score's entry in scores_meta.json (locked: several builds may run at once).

    Required keys: see REQUIRED in check.py. "high_means" says what v = 1 means ("quieter", "more people
    about"), never that one end is better: which way is better depends on the person's outcome.
    Optional: "applies" ("dark" = only counts between sunset and sunrise), "ticks", "scale"."""
    import fcntl
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / ".scores_meta.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = OUT / "scores_meta.json"
        meta = json.loads(path.read_text()) if path.exists() else {"periods": PERIODS, "scores": []}
        meta["periods"] = PERIODS
        order = [s["id"] for s in meta["scores"]]
        meta["scores"] = [s for s in meta["scores"] if s["id"] != score["id"]] + [score]
        rank = {k: i for i, k in enumerate(order)}
        meta["scores"].sort(key=lambda s: rank.get(s["id"], len(rank)))
        write_json(path, meta)


def seg_lines(segs: list[dict]):
    """Segments as shapely LineStrings in metres, in the order of `segs`."""
    import numpy as np
    import shapely
    return np.array([shapely.LineString(np.column_stack(to_m(*np.array(f["geometry"]["coordinates"]).T))) for f in segs])


def near_sum(lines, lonlat, radius: float, weights=None):
    """Per segment: sum of the weights (default 1) of the points within `radius` m of it.
    `lonlat` is an (n, 2) array of lon/lat."""
    import numpy as np
    import shapely
    xy = np.column_stack(to_m(lonlat[:, 0], lonlat[:, 1]))
    pi, si = shapely.STRtree(lines).query(shapely.points(xy), predicate="dwithin", distance=radius)
    w = np.ones(len(xy)) if weights is None else np.asarray(weights, dtype=float)
    return np.bincount(si, weights=w[pi], minlength=len(lines))
