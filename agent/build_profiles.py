"""Build agent/profiles/<pid>.json for the eval40 people (PRD §4).

Inputs (all committed or built by the synth/eval40 scripts):
  data/out/eval40/people.json                    names, age band, kids, vehicles, trip labels
  eval40/sample40.csv                            the 40 person ids
  eval40/scenarios40.json                        outcome, subgoal, scenario, fit, edits per person
  data/out/synth/sample_persons.csv              home / work points and neighbourhoods
  data/out/synth/sample_journeys_r5.csv          one row per trip: diary times, points, purpose, mode, lines
  data/out/eval40/sample_routes_r5_fixed.geojson one feature per leg (used for car trips only)
  data/out/synth/gtfs_stops.csv                  to name the stop a transit leg boards and leaves at
  docs/sweep/data.json                           outcome ids (O01..O41), matched on the outcome text

Also writes data/out/eval40/routes_ours.json (the walk, bike and transit routes with their lines, for the eval40
map) when run for all 40.

Walk, bike and transit trips are routed with agent.routing, the router the agent uses, so the day and the
agent's routes come from one router. Transit keeps the eval40 trip's lines where our router has them
(else its best option) and may leave up to 10 min after the planned time to catch the ride
(`depart_planned` then says when they meant to leave). Car trips keep the diary's times.
Times cascade as in synth/days.py: a trip leaves no earlier than 5 min after the one before arrives.

Profiles are committed inputs: rerunning this script must give the same files (stable key order,
rounded numbers). Hand edits (budget, date, fixed) are overwritten, so make them here or in a
small override below.

    .venv/bin/python agent/build_profiles.py            # all 40
    .venv/bin/python agent/build_profiles.py 4561 835   # some
    .venv/bin/python agent/build_profiles.py --set practice15   # the practice 15 -> agent/profiles_practice15/

Sets: eval40 (default; eval40/sample40.csv + scenarios40.json -> agent/profiles/) and practice15
(practice15/sample15.csv + scenarios15.json -> agent/profiles_practice15/), a separate 15 for trying the
agent without touching the 40 (see practice15/README.md).
"""

from __future__ import annotations

import csv
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
OUT = ROOT / "agent" / "profiles"
ROUTES_OUT = ROOT / "data/out/eval40/routes_ours.json"   # the routes with their lines, for eval40/build_map40.py
ROUTES = {}                                             # "pid-seq" -> route (filled by route_ours)

DATE = "2030-09-25"  # a Wednesday at the autumn equilux: 12 h 1 min of daylight in Cambridge (sunrise 06:35, sunset 18:37);
                     # also scores/build_sun.py DATE and citydb/hours.py SUN: change them together
DETOUR_BUDGET_MIN = 10  # for everyone; a scenario may still give its own detour_budget_min (none do since 12 Dec 2026)

# Purposes whose start time is an appointment: arriving later is not allowed.
FIXED_ARRIVAL = {
    "work": "work start",
    "health": "health visit",
    "drop_off": "drop-off",
    "recreation": "evening activity",
    "meal": "meal out",
}
# Purposes you cannot leave early: the trip that leaves them may not depart before its time.
FIXED_DEPARTURE = {
    "work": "work end",
    "health": "end of the health visit",
    "drop_off": "drop-off",
    "recreation": "end of the evening activity",
    "meal": "end of the meal",
}
PLACE_WORDS = {
    "home": "home", "work": "work", "shop": "shopping", "drop_off": "drop-off",
    "meal": "a meal out", "recreation": "recreation", "health": "a health visit",
}
TRANSIT_MODES = {"subway", "bus", "tram", "rail", "ferry"}
STOP_RTYPE = {"subway": {"1", "0"}, "tram": {"0"}, "bus": {"3"}, "rail": {"2"}}

# Per-person notes that the scenario text makes clear and the data cannot: (pid -> extra fixed items).
EXTRA_FIXED: dict[str, list[str]] = {
    "4561": ["physio visits are already in the diary"],
    "21019": ["daycare drop-off and pick-up times"],
    "39848": ["drop-off on the way home"],
}


def hhmm(minutes: float | None) -> str | None:
    if minutes is None or minutes == "":
        return None
    m = int(round(float(minutes)))
    return f"{(m // 60) % 24:02d}:{m % 60:02d}"


def r(x, nd=1):
    return None if x in (None, "") else round(float(x), nd)


def load_stops():
    stops = []
    with open(ROOT / "data/out/synth/gtfs_stops.csv") as f:
        for row in csv.DictReader(f):
            stops.append((float(row["stop_lat"]), float(row["stop_lon"]), row["stop_name"], row["rtype"]))
    return stops


def nearest_stop(stops, lat, lon, mode):
    want = STOP_RTYPE.get(mode)
    best, bd = None, 1e18
    k = math.cos(math.radians(lat))
    for slat, slon, name, rtype in stops:
        if want and rtype not in want:
            continue
        d = (slat - lat) ** 2 + ((slon - lon) * k) ** 2
        if d < bd:
            best, bd = name, d
    dist_m = math.sqrt(bd) * 111_320 if best else None
    return best if dist_m is not None and dist_m < 400 else None


def legs_by_trip(stops):
    g = json.loads((ROOT / "data/out/eval40/sample_routes_r5_fixed.geojson").read_text())
    out = defaultdict(list)
    for feat in g["features"]:
        p = feat["properties"]
        leg = {"mode": p["segment_mode"]}
        if p.get("route"):
            leg["route"] = p["route"]
        leg["minutes"] = r(p.get("minutes"))
        leg["metres"] = int(round(float(p.get("metres") or 0)))
        if p.get("wait_min"):
            leg["wait_min"] = r(p["wait_min"])
        if p["segment_mode"] in TRANSIT_MODES:
            coords = feat["geometry"]["coordinates"]
            (lon0, lat0), (lon1, lat1) = coords[0][:2], coords[-1][:2]
            leg["board"] = nearest_stop(stops, lat0, lon0, p["segment_mode"])
            leg["alight"] = nearest_stop(stops, lat1, lon1, p["segment_mode"])
        out[(str(p["pid"]), int(p["seq"]))].append(leg)
    return out


def route_ours(j, depart):
    """(mode, leave, arrive, minutes, how, legs) of a walk, bike or transit trip by agent.routing. A transit trip
    R5 found no ride for gets our router's best option, and is walked only if there is none either."""
    from agent.routing import baseline, transit_options, walk
    a, b = (float(j["from_lat"]), float(j["from_lon"])), (float(j["to_lat"]), float(j["to_lon"]))
    if j["mode"] == "transit" and "no transit option" in j["segments"]:
        opts = transit_options(a, b, depart, max_options=1, access_m=900)      # a usual ride: from stops nearby
        rt = opts[0] if opts else walk(a, b, depart_min=depart)
    else:
        rt = baseline({"from_pt": a, "to_pt": b, "depart_min": depart, "mode": j["mode"], "how": j["segments"]})
    legs, how = [], []
    for l in rt.legs:
        leg = {"mode": l["mode"]}
        if l["route_name"]:
            leg["route"] = l["route_name"]
        leg["minutes"], leg["metres"] = r(l["minutes"]), int(l["metres"])
        if l["wait_min"]:
            leg["unlock_park_min" if l["mode"] == "bike" else "wait_min"] = r(l["wait_min"])
        if l["route_name"]:
            leg["board"], leg["alight"] = l["board_stop"], l["alight_stop"]
        legs.append(leg)
        how.append(f"{l['mode']} {l['route_name']}" if l["route_name"] else l["mode"])
    if rt.kind == "walk" and j["mode"] == "transit":
        how = ["walk no transit option"]
    ROUTES[f"{j['pid']}-{j['seq']}"] = {**{k: v for k, v in rt.to_dict().items() if k != "legs"},
                                        "legs": [{k: v for k, v in l.items() if k not in ("seg_ids", "seg_m")} for l in rt.legs]}
    return rt.kind, rt.depart_min, rt.arrive_min, rt.minutes, " > ".join(how), legs


def build(pid, person, persons_row, journeys, scen, outcome_ids, legs):
    trips = []
    fixed = []
    journeys = sorted(journeys, key=lambda j: int(j["seq"]))
    labels = [t["to"] for t in person.get("trips", [])]
    times, prev_arr = [], None                   # (planned, leave, arrive, minutes, how, legs) per trip
    for j in journeys:
        planned = round(float(j["depart_min"]) if prev_arr is None else max(float(j["depart_min"]), prev_arr + 5))
        if j["mode"] in ("walk", "transit", "bike"):
            times.append((planned, *route_ours(j, planned)))
        else:
            m = float(j["arrive_min"]) - float(j["depart_min"])
            times.append((planned, j["mode"], planned, planned + m, m, j["segments"], legs.get((pid, int(j["seq"])), [])))
        prev_arr = times[-1][3]
    for i, j in enumerate(journeys):
        seq = int(j["seq"])
        planned, mode, depart, arrive, minutes, how, trip_legs = times[i]
        to_word = labels[i] if i < len(labels) else PLACE_WORDS.get(j["purpose_to"], j["purpose_to"])
        trip = {
            "seq": seq,
            "from": PLACE_WORDS.get(j["purpose_from"], j["purpose_from"]),
            "to": to_word,
            "purpose": j["purpose_to"],
            "depart": hhmm(depart),
            **({"depart_planned": hhmm(planned)} if hhmm(planned) != hhmm(depart) else {}),
            "arrive": hhmm(arrive),
            "minutes": r(minutes),
            "mode": mode,
            "how": how,
            "from_pt": [round(float(j["from_lat"]), 6), round(float(j["from_lon"]), 6)],
            "to_pt": [round(float(j["to_lat"]), 6), round(float(j["to_lon"]), 6)],
            "km": r(j["km"], 2),
        }
        # Time limits the agent must keep. arrive_by: destination is an appointment.
        # depart_not_before: the origin is something you cannot leave early.
        # next_depart: when the next trip leaves (arrive before it, whatever the purpose).
        limits = {}
        if j["purpose_to"] in FIXED_ARRIVAL:
            limits["arrive_by"] = hhmm(arrive)
            fixed.append(f"{FIXED_ARRIVAL[j['purpose_to']]} {hhmm(arrive)} (trip {seq})")
        if j["purpose_from"] in FIXED_DEPARTURE:
            limits["depart_not_before"] = hhmm(planned)
            fixed.append(f"{FIXED_DEPARTURE[j['purpose_from']]} {hhmm(planned)} (trip {seq})")
        if i + 1 < len(journeys):
            limits["next_depart"] = hhmm(times[i + 1][0])
        trip["limits"] = limits
        trip["legs"] = trip_legs
        if mode == "bike":
            trip["note"] = "recorded as a bike trip"      # what may change depends on the setup: the prompt says it
        if mode == "car":
            trip["note"] = ("recorded as a car trip; the agent may suggest walking or transit "
                            "instead, but not a different bike or car route")
        trips.append(trip)
    fixed += EXTRA_FIXED.get(pid, []) + scen.get("fixed", [])

    return {
        "pid": int(pid),
        "name": person["name"],
        "age_band": person["age"],
        "kids": person["kids"],
        "vehicles": person["veh"],
        "usual_mode": person["mode"],
        "home": {"lat": round(float(persons_row["home_lat"]), 6), "lon": round(float(persons_row["home_lon"]), 6),
                 "hood": persons_row["home_hood"]},
        "work": {"lat": round(float(persons_row["work_lat"]), 6), "lon": round(float(persons_row["work_lon"]), 6),
                 "hood": persons_row["work_hood"]},
        "outcome": {
            "id": outcome_ids[scen["outcome"]],
            "area": scen["area"],
            "outcome": scen["outcome"],
            "subgoal": scen["subgoal"],
            "scenario": scen["scenario"],
            "fit": scen.get("fit", ""),
            "edits": scen.get("edits", ""),
        },
        "detour_budget_min": scen.get("detour_budget_min", DETOUR_BUDGET_MIN),
        "fixed": fixed,
        "date": DATE,
        "weekday": "Wednesday",
        "trips": trips,
    }


SETS = {
    "eval40": (ROOT / "eval40/sample40.csv", ROOT / "eval40/scenarios40.json", OUT),
    "practice15": (ROOT / "practice15/sample15.csv", ROOT / "practice15/scenarios15.json",
                   ROOT / "agent/profiles_practice15"),
}


def main(argv):
    name = "eval40"
    if "--set" in argv:
        i = argv.index("--set")
        name, argv = argv[i + 1], argv[:i] + argv[i + 2:]
    sample, scen_path, out = SETS[name]
    ids = [row["pid"] for row in csv.DictReader(open(sample))]
    if argv:
        ids = [i for i in ids if i in set(argv)]
    people = {str(p["id"]): p for p in json.loads((ROOT / "data/out/eval40/people.json").read_text())}
    scen = json.loads(scen_path.read_text())["people"]
    outcome_ids = {o["outcome"]: o["id"] for o in json.loads((ROOT / "docs/sweep/data.json").read_text())["outcomes"]}
    persons = {row["pid"]: row for row in csv.DictReader(open(ROOT / "data/out/synth/sample_persons.csv"))}
    journeys = defaultdict(list)
    for row in csv.DictReader(open(ROOT / "data/out/synth/sample_journeys_r5.csv")):
        journeys[row["pid"]].append(row)
    legs = legs_by_trip(load_stops())

    out.mkdir(parents=True, exist_ok=True)
    for pid in ids:
        prof = build(pid, people[pid], persons[pid], journeys[pid], scen[pid], outcome_ids, legs)
        (out / f"{pid}.json").write_text(json.dumps(prof, indent=2, ensure_ascii=False) + "\n")
    print(f"wrote {len(ids)} profiles to {out.relative_to(ROOT)}/")
    if not argv and name == "eval40":
        ROUTES_OUT.write_text(json.dumps(ROUTES, default=str))
        print(f"wrote {len(ROUTES)} routes to {ROUTES_OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:])
