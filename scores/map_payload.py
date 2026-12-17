"""Pack the road scores for the eval40 map (eval40/build_map40.py inlines this).

The canonical files stay keyed by segment id (data/out/scores/*.json). For the map they are
packed into arrays aligned with the segments, which is several times smaller:
  segs    one flat list of integers per segment: lat, lon (x 1e5), then deltas to each next point
  values  {score id: {"v": per segment, 0-100 (one number, or a list per period), "raw": same shape}}
Returns None when no scores have been built, and the map then hides the score menu.
"""
from __future__ import annotations

import json

from common import OUT


def map_payload():
    meta_path = OUT / "scores_meta.json"
    if not meta_path.exists():
        return None
    meta = json.loads(meta_path.read_text())
    feats = json.loads((OUT / "segments.geojson").read_text())["features"]
    ids = [f["properties"]["id"] for f in feats]
    segs = []
    for f in feats:
        pts = [(round(lat * 1e5), round(lon * 1e5)) for lon, lat in f["geometry"]["coordinates"]]
        flat = list(pts[0])
        for (a, b), (c, d) in zip(pts, pts[1:]):
            flat += [c - a, d - b]
        segs.append(flat)
    values = {}
    for s in meta["scores"]:
        data = json.loads((OUT / s["file"]).read_text())
        one = lambda y: None if y is None else round(y * 100)   # None = no reliable data, drawn grey
        pack_v = (lambda x: [one(y) for y in x]) if s["kind"] == "time_of_day" else one
        v, raw = [], []
        for i in ids:
            d = data.get(i)
            v.append(pack_v(d["v"]) if d and d.get("v") is not None else None)
            r = d.get("raw") if d else None
            raw.append([None if x is None else round(x) for x in r] if isinstance(r, list) else (round(r) if r is not None else None))
        values[s["id"]] = {"v": v, "raw": raw}
    return {"periods": meta["periods"], "scores": meta["scores"], "segs": segs, "values": values}
