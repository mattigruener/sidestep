"""2022 NHTS (public use, v2) trip diaries -> journeys and day patterns.

A journey is a trip, with consecutive trips joined where the respondent
only changed vehicle (purpose 09 "change type of transportation"), so a
walk-subway-walk commute is one journey. Its mode is the main one: transit
if any leg was transit, else car, else bike, else walk.

Donor pool for Cambridge: workers living in metros of 1M+ with heavy rail
(RAIL=1), travelling on a weekday, whose day starts and ends at home and
includes going to work (all such workers nationally as a fallback). Home
density (HBPPOPDN, categories rising with density) can narrow it further.
"""
import numpy as np
import pandas as pd

from common import AGE_BANDS, RAW

CSV = RAW / "nhts/csv"
TRANSIT = {8, 10, 11, 12, 13}            # bus, streetcar, subway, commuter rail, Amtrak
CAR = {1, 2, 3, 4, 6, 7, 15, 16, 17}     # car/van/SUV/pickup/RV/motorcycle/taxi/ride-hail/paratransit
BIKE = {18, 19}                          # bicycle (incl. bikeshare, e-bike), e-scooter
WALK = {20}
# purposes (WHYTO); home = 1 regular home activities, 2 work from home
HOME, WORK, CHANGE = {1, 2}, {3}, 9
PURPOSE = {1: "home", 2: "home", 3: "work", 4: "work_related", 5: "work_related", 6: "school",
           7: "care", 8: "volunteer", 10: "drop_off", 11: "health", 12: "meal", 13: "shop",
           14: "errand", 15: "recreation", 16: "exercise", 17: "visit", 18: "relax",
           19: "community", 97: "other"}


def mode_of(modes):
    m = set(modes)
    if m & TRANSIT:
        return "transit"
    if m & CAR:
        return "car"
    if m & BIKE:
        return "bike"
    if m & WALK:
        return "walk"
    return "other"


def minutes(hhmm):
    hhmm = np.asarray(hhmm)
    return np.where(hhmm < 0, np.nan, (hhmm // 100) * 60 + hhmm % 100)


def journeys():
    t = pd.read_csv(CSV / "tripv2pub.csv", usecols=[
        "HOUSEID", "PERSONID", "SEQ_TRIPID", "STRTTIME", "ENDTIME", "TRPMILES", "TRPTRANS",
        "WHYFROM", "WHYTO", "TRAVDAY", "WTTRDFIN"]).sort_values(["HOUSEID", "PERSONID", "SEQ_TRIPID"])
    rows, cur = [], None
    for r in t.itertuples(index=False):
        key = (r.HOUSEID, r.PERSONID)
        if cur is not None and cur["key"] == key and cur["open"]:
            cur["end"] = r.ENDTIME
            cur["miles"] += max(r.TRPMILES, 0)
            cur["modes"].append(r.TRPTRANS)
            cur["to"] = r.WHYTO
            cur["open"] = r.WHYTO == CHANGE
            continue
        if cur is not None:
            rows.append(cur)
        cur = {"key": key, "start": r.STRTTIME, "end": r.ENDTIME, "miles": max(r.TRPMILES, 0),
               "modes": [r.TRPTRANS], "frm": r.WHYFROM, "to": r.WHYTO, "open": r.WHYTO == CHANGE,
               "day": r.TRAVDAY}
    rows.append(cur)
    j = pd.DataFrame(rows)
    j["HOUSEID"], j["PERSONID"] = zip(*j.key)
    j["mode"] = j.modes.map(mode_of)
    j["depart_min"], j["arrive_min"] = minutes(j.start), minutes(j.end)
    j["km"] = j.miles * 1.609344
    j["purpose_to"] = j.to.map(PURPOSE).fillna("other")
    j["purpose_from"] = j.frm.map(PURPOSE).fillna("other")
    j["seq"] = j.groupby(["HOUSEID", "PERSONID"]).cumcount()
    return j.drop(columns=["key", "open", "start", "end", "miles"])


def persons():
    p = pd.read_csv(CSV / "perv2pub.csv", usecols=["HOUSEID", "PERSONID", "WTPERFIN", "R_AGE", "WORKER"])
    h = pd.read_csv(CSV / "hhv2pub.csv", usecols=["HOUSEID", "RAIL", "HBPPOPDN", "HHVEHCNT", "LIF_CYC",
                                                  "YOUNGCHILD", "PPT517", "TRAVDAY", "URBANSIZE"])
    p = p.merge(h, on="HOUSEID")
    p["age_band"] = np.select([p.R_AGE <= 29, p.R_AGE <= 54], AGE_BANDS[:2], AGE_BANDS[2])
    p["veh"] = np.select([p.HHVEHCNT == 0, p.HHVEHCNT == 1], ["0", "1"], "2+")
    # youngest child: LIF_CYC 3/4 = youngest 0-5, 5/6 = youngest 6-15; YOUNGCHILD / PPT517 as backup
    p["kids"] = np.select([p.LIF_CYC.isin([3, 4]) | (p.YOUNGCHILD > 0),
                           p.LIF_CYC.isin([5, 6]) | (p.PPT517 > 0)], ["under6", "6to17"], "none")
    p["weekday"] = p.TRAVDAY.between(2, 6)
    p["dense_rail"] = (p.RAIL == 1) & (p.HBPPOPDN >= 6)
    return p


def worker_days(min_density=1, rail_only=True, j=None, p=None):
    """Day patterns of weekday workers (by default in heavy-rail metros) who go to work."""
    j = journeys() if j is None else j
    p = persons() if p is None else p
    p = p[(p.WORKER == 1) & p.weekday & (p.HBPPOPDN >= min_density)]
    if rail_only:
        p = p[p.RAIL == 1]
    j = j.merge(p[["HOUSEID", "PERSONID"]], on=["HOUSEID", "PERSONID"])
    g = j.groupby(["HOUSEID", "PERSONID"])
    ok = (g.purpose_from.first() == "home") & (g.purpose_to.last() == "home") & \
         g.purpose_to.agg(lambda s: (s == "work").any()) & \
         g.depart_min.agg(lambda s: s.notna().all()) & g.km.agg(lambda s: (s > 0).all())
    keep = ok[ok].index
    j = j.set_index(["HOUSEID", "PERSONID"]).loc[keep].reset_index()
    p = p.set_index(["HOUSEID", "PERSONID"]).loc[keep].reset_index()
    first_work = j[j.purpose_to == "work"].groupby(["HOUSEID", "PERSONID"]).first()
    p = p.merge(first_work[["mode", "km"]].rename(columns={"mode": "commute_mode", "km": "commute_km"}),
                left_on=["HOUSEID", "PERSONID"], right_index=True)
    return j, p
