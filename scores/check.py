"""Check every road score against segments.geojson and scores_meta.json.

  .venv/bin/python scores/check.py      exits 1 if anything is off
"""
from __future__ import annotations

import json
import sys

from common import OUT, load_segments

DROPPED = {"higher_is", "neutral"}   # scores are informational: high_means says what 1 means, not which end is better
REQUIRED = {"id", "label", "kind", "unit", "high_means", "file", "version", "built", "datasets", "caveat", "ramp", "ends"}


def main() -> int:
    ids = {f["properties"]["id"] for f in load_segments()}
    meta = json.loads((OUT / "scores_meta.json").read_text())
    n_per = len(meta["periods"])
    bad = 0
    for s in meta["scores"]:
        miss = REQUIRED - s.keys()
        if miss:
            print(f"{s.get('id')}: meta missing {sorted(miss)}"); bad += 1
        if DROPPED & s.keys():
            print(f"{s.get('id')}: meta still has {sorted(DROPPED & s.keys())}"); bad += 1
        data = json.loads((OUT / s["file"]).read_text())
        absent, extra = ids - data.keys(), data.keys() - ids
        shape_err = range_err = 0
        for d in data.values():
            v = d["v"]
            vs = v if isinstance(v, list) else [v]
            if (s["kind"] == "time_of_day") != isinstance(v, list) or (isinstance(v, list) and len(v) != n_per):
                shape_err += 1
            if any(x is not None and not 0 <= x <= 1 for x in vs):
                range_err += 1
        ok = not (absent or extra or shape_err or range_err)
        bad += not ok
        print(f"{s['id']:12s} {'ok ' if ok else 'BAD'} {len(data)} segments"
              + (f", {len(absent)} missing" if absent else "") + (f", {len(extra)} unknown ids" if extra else "")
              + (f", {shape_err} wrong shape" if shape_err else "") + (f", {range_err} out of 0-1" if range_err else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
