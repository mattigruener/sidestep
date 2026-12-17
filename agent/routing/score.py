"""Road scores on routes: per-segment values, score_route, compare, sun_times."""
from __future__ import annotations

import datetime as dt
import json
import math
from functools import lru_cache

import numpy as np

from .graph import REPO, WalkGraph

SCORES = REPO / "data/out/scores"
META = json.loads((SCORES / "scores_meta.json").read_text())
PERIODS = [p["id"] for p in META["periods"]]
WALK_KMH = 4.8                      # walking speed for everyone (routes.py walks at it too)
WALK_M_PER_MIN = WALK_KMH * 1000 / 60
BIKE_KMH = 14.0                     # as synth/days.py; about Google's bike times on our routes (routing/README.md)
LEG_M_PER_MIN = {"walk": WALK_M_PER_MIN, "bike": BIKE_KMH * 1000 / 60}   # legs on the segments: these are scored
SCORE_META = {s["id"]: s for s in META["scores"]}


@lru_cache(maxsize=1)
def graph() -> WalkGraph:
    return WalkGraph.load()


@lru_cache(maxsize=None)
def values(score_id: str) -> np.ndarray:
    """(segments, 6 periods) array of v in graph segment order; static scores repeated; NaN = unknown."""
    data = json.loads((SCORES / f"{score_id}.json").read_text())
    out = np.full((len(graph().seg_ids), len(PERIODS)), np.nan)
    for i, s in enumerate(graph().seg_ids):
        v = data.get(s, {}).get("v")
        if v is not None:
            out[i] = np.array(v, dtype=float) if isinstance(v, list) else v
    return out


def period_index(minutes: float | None) -> int:
    """Index into PERIODS for a time in minutes after midnight (None: midday)."""
    if minutes is None:
        return PERIODS.index("midday")
    h = int(minutes // 60) % 24
    for k, p in enumerate(META["periods"]):
        a, b = p["hours"]
        if a <= h < b or (a > b and (h >= a or h < b)):
            return k


def sun_times(date: str, lat: float, lon: float) -> dict:
    """Sunrise and sunset (minutes after midnight, Eastern time with DST) by the NOAA solar calculator formulas."""
    d = dt.date.fromisoformat(date)
    march, nov = dt.date(d.year, 3, 8), dt.date(d.year, 11, 1)
    dst = march + dt.timedelta((6 - march.weekday()) % 7) <= d < nov + dt.timedelta((6 - nov.weekday()) % 7)
    tz = -4 if dst else -5
    jc = (d.toordinal() + 1721424.5 + (12 - tz) / 24 - 2451545) / 36525        # Julian century at local noon
    L0 = math.radians((280.46646 + jc * (36000.76983 + jc * 0.0003032)) % 360)
    M = math.radians(357.52911 + jc * (35999.05029 - 0.0001537 * jc))
    e = 0.016708634 - jc * (0.000042037 + 0.0000001267 * jc)
    C = (math.sin(M) * (1.914602 - jc * (0.004817 + 0.000014 * jc)) + math.sin(2 * M) * (0.019993 - 0.000101 * jc)
         + math.sin(3 * M) * 0.000289)
    om = math.radians(125.04 - 1934.136 * jc)
    app = math.radians(math.degrees(L0) + C - 0.00569 - 0.00478 * math.sin(om))
    obl = math.radians(23 + (26 + (21.448 - jc * (46.815 + jc * (0.00059 - jc * 0.001813))) / 60) / 60 + 0.00256 * math.cos(om))
    decl = math.asin(math.sin(obl) * math.sin(app))
    y = math.tan(obl / 2) ** 2
    eot = 4 * math.degrees(y * math.sin(2 * L0) - 2 * e * math.sin(M) + 4 * e * y * math.sin(M) * math.cos(2 * L0)
                           - 0.5 * y * y * math.sin(4 * L0) - 1.25 * e * e * math.sin(2 * M))
    la = math.radians(lat)
    ha = math.degrees(math.acos(math.cos(math.radians(90.833)) / (math.cos(la) * math.cos(decl)) - math.tan(la) * math.tan(decl)))
    noon = 720 - 4 * lon - eot + tz * 60
    rise, sset = noon - 4 * ha, noon + 4 * ha
    hm = lambda m: f"{int(m // 60):02d}:{int(round(m % 60)) % 60:02d}"
    return {"date": date, "sunrise_min": round(rise, 1), "sunset_min": round(sset, 1),
            "sunrise": hm(rise), "sunset": hm(sset), "utc_offset": tz}


def score_route(route, score_ids=None, depart_min=None, date="2030-09-25", stops=None, con=None) -> dict:
    """Per score: the minute-weighted mean v over the walking and cycling segments (metres / speed) and the stops
    (their minutes), and the share of those minutes with no data.
    A leg uses the period of its middle minute. A stop ({"place_id", "minutes"} or {"name", "pt",
    "minutes"}, as in final_answer) counts its minutes at the mean v of the segments within 40 m of the place
    (else the nearest), in the period of the minute it starts; later legs move on by its minutes.
    `applies: dark` scores count only legs and stops whose minute is between sunset and sunrise.
    With stops, `stop_min` gives the stop minutes counted. `con`: the city database (default: its own)."""
    from .places import default_con, locate, segments_at
    score_ids = score_ids or list(SCORE_META)
    g = graph()
    found = sorted(locate(con or default_con(), route, stops), key=lambda p: (p["leg"], p["frac"])) if stops else []
    clock = depart_min if depart_min is not None else route.depart_min
    items = []                  # (segment indices, minutes per segment or of the stop, period, dark, is a stop)
    added = 0.0                 # stop minutes so far
    for k, leg in enumerate(route.legs):
        if clock is not None:
            clock += leg["wait_min"]
        for p in (p for p in found if p["leg"] == k and p["frac"] < 0.5):
            added = _stop(items, p, clock, added, leg, date, segments_at)
        mid = None if clock is None else clock + added + leg["minutes"] / 2
        if leg["mode"] in LEG_M_PER_MIN and leg["seg_ids"]:
            sun = sun_times(date, *leg["coords"][0])
            dark = mid is not None and not (sun["sunrise_min"] <= mid % 1440 <= sun["sunset_min"])
            items.append(([g.seg_index[s] for s in leg["seg_ids"]], np.array(leg["seg_m"]) / LEG_M_PER_MIN[leg["mode"]],
                          period_index(mid), dark, False))
        for p in (p for p in found if p["leg"] == k and p["frac"] >= 0.5):
            added = _stop(items, p, clock, added, leg, date, segments_at)
        if clock is not None:
            clock += leg["minutes"]
    walked = any(not it[4] for it in items)
    out = {}
    for sid in score_ids:
        use = [it for it in items if it[3]] if SCORE_META[sid].get("applies") == "dark" else items
        if not use:
            out[sid] = "not applicable (daylight)" if walked else "no walking"
            continue
        v = np.concatenate([[_mean(values(sid)[segs, p])] if stop else values(sid)[segs, p] for segs, _, p, _, stop in use])
        m = np.concatenate([np.atleast_1d(m) for _, m, _, _, _ in use])
        known = ~np.isnan(v)
        out[sid] = {"mean": round(float(np.average(v[known], weights=m[known])), 3) if (m[known].sum() > 0) else None,
                    "unknown_share": round(float(m[~known].sum() / max(m.sum(), 1e-9)), 3)}
        if stops:
            out[sid]["stop_min"] = round(float(sum(it[1] for it in use if it[4])), 1)
    return out


def _mean(v):
    """Mean of the known values, NaN if none is known."""
    return float(np.nanmean(v)) if np.isfinite(v).any() else np.nan


def _stop(items, p, clock, added, leg, date, segments_at):
    """Add a stop to score_route's items: its minutes at the segments near the place, in the period (and
    darkness) of the minute it starts. Returns the stop minutes so far."""
    if p["stop_min"] <= 0:
        return added
    start = None if clock is None else clock + added + leg["minutes"] * p["frac"]
    sun = sun_times(date, p["lat"], p["lon"])
    dark = start is not None and not (sun["sunrise_min"] <= start % 1440 <= sun["sunset_min"])
    items.append((list(segments_at(tuple(p["pts"]))), p["stop_min"], period_index(start), dark, True))
    return added + p["stop_min"]


def compare(route_a, route_b, score_ids=None, date="2030-09-25", stops=None, con=None) -> dict:
    """Per score: the mean of a and of b, and the difference b - a. Scores only (minutes come from the routes).
    `stops` are stops on route b (the candidate), counted as in score_route; then each score has `stop_min`."""
    sa = score_route(route_a, score_ids, date=date)
    sb = score_route(route_b, score_ids, date=date, stops=stops, con=con)
    out = {"scores": {}}
    for sid in sa:
        a, b = sa[sid], sb[sid]
        if isinstance(a, dict) and isinstance(b, dict):
            out["scores"][sid] = {"a": a["mean"], "b": b["mean"],
                                  "diff": None if None in (a["mean"], b["mean"]) else round(b["mean"] - a["mean"], 3)}
        else:
            out["scores"][sid] = {"a": a, "b": b}
        if isinstance(b, dict) and "stop_min" in b:
            out["scores"][sid]["stop_min"] = b["stop_min"]
    return out
