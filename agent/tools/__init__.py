"""The agent's tools: one smolagents Tool per file, thin wrappers over agent/citydb and agent/routing.

Every tool gets the run context `ctx` (a SimpleNamespace made by run.py):
  ctx.profile   the person's profile (agent/profiles/<pid>.json)
  ctx.config    the run config
  ctx.db, ctx.con   the citydb query module and its connection
  ctx.routing   the routing module; ctx.store its RouteStore for this run
  ctx.baselines {trip seq: route id} of the routes made at run start
  ctx.log       open file for tool_calls.jsonl

To add a tool: write agent/tools/<name>.py with a CityTool subclass, add it to REGISTRY below and
to the "tools" list of a config.
"""

from __future__ import annotations

import json
import time
import traceback

from smolagents import Tool


class CityTool(Tool):
    """A Tool that knows the run context, returns compact JSON and logs every call to tool_calls.jsonl.

    Subclasses write `forward(...)` returning a dict or list; this class turns it into a JSON string.
    An exception becomes {"error": ...} for the model, so it can fix its call and go on.
    """

    output_type = "string"

    def __init__(self, ctx):
        self.ctx = ctx
        super().__init__()

    def __call__(self, *args, sanitize_inputs_outputs=False, **kwargs):
        t0, error = time.time(), None
        try:
            result = super().__call__(*args, **kwargs)
        except Exception as e:
            result, error = {"error": f"{type(e).__name__}: {e}"}, traceback.format_exc()
        text = result if isinstance(result, str) else json.dumps(rounded(result), separators=(",", ":"))
        if getattr(self.ctx, "log", None):
            self.ctx.log.write(json.dumps({"tool": self.name, "args": kwargs or (args[0] if args else {}), "result": text,
                                           "ms": round(1000 * (time.time() - t0)), "error": error,
                                           "t": round(t0, 3)}, default=str) + "\n")
            self.ctx.log.flush()
        return text


# ---------- small helpers the tools share ----------

def rounded(x):
    """Round floats in nested data: 3 decimals, numbers >= 10 to 1; coordinates (lat, lon, *_pt) untouched."""
    if isinstance(x, float):
        return round(x, 1 if abs(x) >= 10 else 3)
    if isinstance(x, dict):
        return {k: v if k in ("lat", "lon", "from_pt", "to_pt") else rounded(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [rounded(v) for v in x]
    return x


def to_min(t):
    """'07:30' or 450 -> 450.0 minutes after midnight; None stays None."""
    if t is None or t == "":
        return None
    if isinstance(t, str):
        h, m = t.strip().strip("\"'").split(":")[:2]      # the model sometimes sends the quote marks too
        return int(h) * 60 + float(m)
    return float(t)


def hhmm(m):
    if m is None:
        return None
    m = int(round(m))                     # round first: 17:59.5 is 18:00, not 17:00
    return f"{m // 60 % 24:02d}:{m % 60:02d}"


def trip(ctx, seq):
    for t in ctx.profile["trips"]:
        if t["seq"] == int(seq):
            return t
    raise ValueError(f"no trip {seq}; trips are {[t['seq'] for t in ctx.profile['trips']]}")


def point(ctx, p):
    """[lat, lon], 'home' or 'work' -> (lat, lon)."""
    if isinstance(p, str) and p in ("home", "work"):
        return (ctx.profile[p]["lat"], ctx.profile[p]["lon"])
    if isinstance(p, str):
        p = [float(v) for v in p.replace("[", "").replace("]", "").split(",")]
    return (float(p[0]), float(p[1]))


def stops_arg(ctx, stops):
    """Stops as given to a tool or in an answer ({"place_id", "minutes"} or {"name", "pt", "minutes"}; a JSON
    string is read too) -> a list of dicts, with "home" / "work" points made [lat, lon]."""
    if isinstance(stops, str):
        stops = json.loads(stops) if stops.strip() else []
    out = []
    for st in stops or []:
        if not isinstance(st, dict):
            raise ValueError(f"a stop is an object like {{\"place_id\": \"p_...\", \"minutes\": 3}}, not {st!r}")
        out.append(dict(st, pt=list(point(ctx, st["pt"]))) if "place_id" not in st and st.get("pt") else st)
    return out


def get(obj, key, default=None):
    """Read a field from a Route/leg whether it is a dataclass or a dict."""
    return obj.get(key, default) if isinstance(obj, dict) else getattr(obj, key, default)


def route(ctx, route_id):
    try:
        r = ctx.store.get(route_id)
    except KeyError:
        r = None
    if r is None:
        raise ValueError(f"no route {route_id!r}; made so far: {[get(x, 'id') for x in ctx.store.all()]}")
    return r


def summary(ctx, r, trip_seq=None):
    """What the model sees of a route: id, minutes, metres, times, legs (no geometry), extra vs baseline."""
    legs = []
    for leg in get(r, "legs") or []:
        legs.append({k: v for k, v in {
            "mode": get(leg, "mode"), "minutes": get(leg, "minutes"), "metres": get(leg, "metres"),
            "route": get(leg, "route_name"), "board": get(leg, "board_stop"), "alight": get(leg, "alight_stop"),
            "depart": hhmm(get(leg, "depart_min")), "arrive": hhmm(get(leg, "arrive_min")),
            ("unlock_park_min" if get(leg, "mode") == "bike" else "wait_min"): get(leg, "wait_min"),
        }.items() if v not in (None, "", 0)})
    out = {"id": get(r, "id"), "kind": get(r, "kind"), "minutes": get(r, "minutes"), "metres": get(r, "metres"),
           "depart": hhmm(get(r, "depart_min")), "arrive": hhmm(get(r, "arrive_min")), "legs": legs}
    if trip_seq is not None:
        out["trip_seq"] = int(trip_seq)
        out["extra_min"] = extra_minutes(ctx, r, trip_seq)
        if get(r, "kind") != "bike" and (left := bike_left_behind(ctx, {int(trip_seq): get(r, "kind")})):
            out["bike_note"] = (f"Not cycling trip {left[1]} leaves the bike behind, but trip {left[0]} is by bike. "
                                f"Change trip {left[0]} too, or keep cycling trip {left[1]}.")
    return {k: v for k, v in out.items() if v is not None}


def extra_minutes(ctx, r, trip_seq):
    """Minutes over this trip's baseline route (or over the recorded trip time if there is none)."""
    base_id = ctx.baselines.get(int(trip_seq))
    base = route(ctx, base_id) if base_id else None
    base_min = get(base, "minutes") if base is not None else trip(ctx, trip_seq)["minutes"]
    return round(get(r, "minutes") - base_min, 1)


# Tool groups for the ablations: `--without routing` etc. switches off the whole group.
GROUPS = {
    "routing": ["walk_route", "transit_route", "bike_route"],
    "research": ["search_evidence", "evidence_for_outcome"],
    "layers": ["list_scores", "score_route", "compare_routes", "segment_scores_near", "find_places", "places_along_route"],
}


def has(ctx, group):
    """True if the run has any tool of the group (False = the group is ablated)."""
    return any(t in ctx.config["tools"] for t in GROUPS[group])


BIKE_M = 150  # a bike trip can start this far from where the bike was left


def bike_left_behind(ctx, kinds):
    """(stranded trip, trip that strands it) if a bike trip of the day would start where the bike isn't, else None.
    `kinds` = {trip_seq: kind of the route suggested for it}; the other trips stay as recorded. The bike starts the
    day where the first bike trip does; where it ends the day doesn't matter (it may stay at work overnight)."""
    from agent.routing.places import metres
    at = left_on = None
    for t in sorted(ctx.profile["trips"], key=lambda t: t["seq"]):
        here = point(ctx, t["from_pt"])
        if t["mode"] == "bike" and at is None:
            at = here
        if kinds.get(t["seq"], t["mode"]) == "bike":
            if left_on is not None and metres(at, here) > BIKE_M:
                return t["seq"], left_on
            at = point(ctx, t["to_pt"])
        elif t["mode"] == "bike":
            left_on = t["seq"]
    return None


def has_bike(ctx):
    """True if the person makes a trip by bike that day: only then is cycling mentioned or allowed (they have one)."""
    return any(t["mode"] == "bike" for t in (getattr(ctx, "profile", None) or {}).get("trips", []))


# ---------- registry ----------

from .bike_route import BikeRoute, BikeRouteNoScores  # noqa: E402
from .compare_routes import CompareRoutes  # noqa: E402
from .evidence_for_outcome import EvidenceForOutcome  # noqa: E402
from .final_answer import FinalAnswer  # noqa: E402
from .find_places import FindPlaces  # noqa: E402
from .get_profile import GetProfile  # noqa: E402
from .list_scores import ListScores  # noqa: E402
from .places_along_route import PlacesAlongRoute  # noqa: E402
from .score_route import ScoreRoute  # noqa: E402
from .search_evidence import SearchEvidence  # noqa: E402
from .segment_scores_near import SegmentScoresNear  # noqa: E402
from .sun_and_time import SunAndTime  # noqa: E402
from .transit_route import TransitRoute  # noqa: E402
from .walk_route import WalkRoute, WalkRouteNoScores  # noqa: E402

REGISTRY = {t.name: t for t in (
    GetProfile, WalkRoute, TransitRoute, BikeRoute, FinalAnswer,
    ListScores, ScoreRoute, CompareRoutes, SegmentScoresNear, FindPlaces, PlacesAlongRoute,
    SearchEvidence, EvidenceForOutcome, SunAndTime)}
CORE = ["get_profile", "final_answer"]
BIKE_ONLY = {"bike_route"}        # given only to people with a bike trip; not "switched off" for the others


def build_tools(names, ctx):
    """Tool instances for the names in the config; the core tools are always included. Without the data
    layers, walk_route and bike_route lose `prefer` and `avoid` (they route by the scores). bike_route is left
    out for someone with no bike trip."""
    unknown = set(names) - set(REGISTRY)
    if unknown:
        raise ValueError(f"unknown tools {sorted(unknown)}; known: {sorted(REGISTRY)}")
    names = CORE + [n for n in names if n not in CORE and (n not in BIKE_ONLY or has_bike(ctx))]
    reg = dict(REGISTRY, walk_route=WalkRoute if has(ctx, "layers") else WalkRouteNoScores,
               bike_route=BikeRoute if has(ctx, "layers") else BikeRouteNoScores)
    return [reg[n](ctx) for n in names]
