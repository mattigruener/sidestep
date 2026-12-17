"""The answer tool. smolagents ends the run on a tool named `final_answer`.

The agent submits once. final_answer takes any answer with the right shape and only says "Submitted.": nothing is
checked or computed at submission, so nothing it returns could change the answer. What each suggestion is worth is
measured after the run (agent/checks.py `measure`): whether its route can be made, differs from the trip's usual
route and covers the whole trip; then budget, fixed times, stops, evidence ids. A suggestion that can't be used
is recorded as failed, with its reason, in result.json and report.json.

The answer's shape is a strict JSON schema, built per setup (`answer_schema`) and sent with `strict: true`
(agent/model.py), so the API only lets through answers that match it. As a backstop the arguments are checked
against the same schema here (`shape_errors`); only a wrongly shaped answer raises (`format_check`, a smolagents
final_answer_check), as "format_error", so the model can resubmit. With strict tool use that should never happen.
"""

import json
import math

from . import CityTool, get, has, has_bike, point, route, to_min, trip

ALLOWED_MODES = {"walk", "subway", "bus", "tram", "rail", "ferry"}
ENDS_M = 50  # a suggested route must start and end this close to the trip's own start and end
FORMAT_ERROR = "format_error"


# ---------- the answer's schema, per setup ----------

def obj(props, required=None):
    """A strict-mode object: every property required unless `required` says otherwise, no other keys."""
    return {"type": "object", "properties": props, "required": list(props) if required is None else required,
            "additionalProperties": False}


def can_bike(ctx):
    """True if this run can suggest a bike route, on trips recorded as bike: with the bike_route tool, or, without the
    routing tools, by describing it like a walk (points to ride through)."""
    return has_bike(ctx) and ("bike_route" in ctx.config["tools"] or not has(ctx, "routing"))


def answer_schema(ctx):
    """The JSON schema of final_answer's arguments for this run's tools (routing, layers, research). Kept within
    Anthropic's strict-mode subset: no recursion, additionalProperties false everywhere, no numeric or string
    limits, no maxItems; the number of suggestions is measured afterwards (max_suggestions)."""
    routing, layers, research = has(ctx, "routing"), has(ctx, "layers"), has(ctx, "research")
    made_with = "walk_route, transit_route or (trips recorded as bike) bike_route" if can_bike(ctx) else \
        "walk_route or transit_route"
    hhmm = {"type": "string", "description": "'HH:MM' they should leave, always given: the usual time if it stays the same"
            + (", a transit option's own depart" if routing else "") + ". The suggestion is timed from it, so it must "
            "match any time named in the text."}
    route_props = {"route_id": {"type": "string", "description": f"A route you made for this trip with {made_with}, "
                                "going the whole way from the trip's start to its end."}} if routing else {
        "mode": {"type": "string", "enum": ["walk", "transit"] + (["bike"] if can_bike(ctx) else []),
                 "description": "How the route goes." + (" bike: only for a trip recorded as bike; each stop of some minutes "
                                "costs 1 more to lock up." if can_bike(ctx) else "")},
        "via": {"type": "array", "items": {"type": "array", "items": {"type": "number"}},
                "description": "Always given. For walk" + (" or bike" if can_bike(ctx) else "") + ": the points to pass in order, each [lat, lon], including every "
                               "stop; the system takes the shortest way from the trip's start through them to its end, so "
                               "without points it is just the shortest route. For transit: []."},
        "board_stop": {"type": "string", "description": "For transit: the stop name to board at, e.g. 'Harvard'. The whole ride must be inside Cambridge."},
        "alight_stop": {"type": "string", "description": "For transit: the stop name to get off at, e.g. 'Central'."},
        "modes": {"type": "array", "items": {"type": "string", "enum": ["bus", "subway"]},
                  "description": "For transit, if it matters: only these modes."},
    }
    stop = obj({"place_id": {"type": "string", "description": "A place id from find_places or places_along_route."},
                "minutes": {"type": "number", "description": "Minutes spent there; 0 to pass by."}}) if layers else \
        obj({"name": {"type": "string", "description": "The place's name."},
             "pt": {"type": "array", "items": {"type": "number"}, "description": "Its [lat, lon]."},
             "minutes": {"type": "number", "description": "Minutes spent there; 0 to pass by."}})
    evidence = {"type": "array", "items": {"type": "string"},
                "description": "The evidence link ids you rely on (from evidence_for_outcome or search_evidence); "
                               "empty if none."} if research else \
        {"type": "array", "description": "Studies you know of and rely on; only ones you are confident exist; "
                                         "empty if none.",
         "items": obj({"citation": {"type": "string", "description": "Authors (year) Title. Journal"},
                       "doi": {"type": "string", "description": "Its DOI, if you know it."},
                       "finding": {"type": "string", "description": "What it found, in one sentence."}},
                      required=["citation", "finding"])}
    props = {
        "trip_seq": {"type": "integer", "description": "The trip this suggestion changes (one suggestion per trip)."},
        **route_props,
        "depart": hhmm,
        "stops": {"type": "array", "items": stop, "description": "Places the route passes or stops at; empty if none."},
        "change": {"type": "string", "description": "What to do differently, in one or two plain sentences."},
        "why": {"type": "string", "description": "Why this fits this person: outcome, subgoal, situation, and the "
                                                 "numbers that matter."},
        "evidence": evidence,
    }
    if layers:
        props["scores"] = {"type": "array", "description": "The scores you cite, baseline route vs new route.",
                           "items": obj({"score": {"type": "string", "description": "A score id, e.g. 'green'."},
                                         "baseline": {"type": "number"}, "new": {"type": "number"}})}
    props["when"] = {"type": "string", "description": "Which trip and time, in words ('after work, 4:35 pm')."}
    props["caveats"] = {"type": "string", "description": "What could make it not work, and what the data does not know."}
    optional = {"board_stop", "alight_stop", "modes"} if not routing else set()
    suggestion = obj(props, required=[k for k in props if k not in optional])
    return obj({
        "suggestions": {"type": "array", "minItems": 1, "items": suggestion,
                        "description": f"1 to {ctx.config.get('max_suggestions', 3)} suggestions, at most one per trip."},
        "message": {"type": "string", "description": "A short, warm message to the person in the second person, as "
                    "you would send it to them: what to try, why it suits them, and how it will feel. Plain words, "
                    "no scores or ids."},
        "considered": {"type": "string", "description": "Short note on what else you tried and why not."},
    })


def shape_errors(value, schema, path="$"):
    """Where `value` does not match `schema` (the subset answer_schema uses: type, properties, required,
    additionalProperties false, items, enum, minItems). [] if it matches."""
    t = schema.get("type")
    ok = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
          "string": lambda v: isinstance(v, str), "boolean": lambda v: isinstance(v, bool),
          "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
          "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool), "null": lambda v: v is None}
    types = t if isinstance(t, list) else [t] if t else []
    if types and not any(ok[x](value) for x in types):
        return [f"{path}: expected {' or '.join(types)}, got {type(value).__name__}"]
    errors = []
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} is not one of {schema['enum']}")
    if isinstance(value, dict):
        props = schema.get("properties", {})
        errors += [f"{path}: missing {k!r}" for k in schema.get("required", []) if k not in value]
        if schema.get("additionalProperties") is False:
            errors += [f"{path}: unexpected {k!r}" for k in value if k not in props]
        for k, v in value.items():
            if k in props:
                errors += shape_errors(v, props[k], f"{path}.{k}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: needs at least {schema['minItems']} item(s)")
        if "items" in schema:
            for i, v in enumerate(value):
                errors += shape_errors(v, schema["items"], f"{path}[{i}]")
    return errors


# ---------- the tool ----------

class FinalAnswer(CityTool):
    name = "final_answer"
    description = "Submit your answer."  # replaced per setup in __init__ (describe)
    strict = True                       # agent/model.py sends this tool with strict: true and `parameters` below
    inputs = {
        "suggestions": {"type": "array", "description": "The suggestions, see the schema."},
        "message": {"type": "string", "description": ""},
        "considered": {"type": "string", "description": ""},
    }

    def __init__(self, ctx):
        # Description and schema follow the ablation (routing, layers, research).
        self.parameters = answer_schema(ctx)
        props = self.parameters["properties"]
        self.inputs = {k: {"type": v["type"], "description": v["description"],
                           **({"items": v["items"]} if "items" in v else {})} for k, v in props.items()}
        self.description = describe(ctx)
        super().__init__(ctx)

    def forward(self, suggestions: list, message: str, considered: str):
        answer = {"suggestions": suggestions, "message": message, "considered": considered}
        errors = shape_errors(answer, self.parameters)
        if errors:
            raise ValueError(f"{FORMAT_ERROR}: the answer does not match final_answer's schema: " + "; ".join(errors[:8]))
        self.ctx.result = answer
        return "Submitted."


def describe(ctx):
    routing, layers, research = has(ctx, "routing"), has(ctx, "layers"), has(ctx, "research")
    measured = ["whether each route can be made" if not routing else "whether each route id is one you made for "
                "that trip", "that it goes the whole way and differs from the trip's usual route (stops alone are "
                "not a change)", "extra minutes incl. stops against the budget", "fixed times",
                "stops on the route and open when reached",
                *(["that the bike is where each bike trip starts"] if has_bike(ctx) else []),
                "that the evidence ids exist" if research else "the citations (against Crossref)"]
    return ("Submit your answer: call it once, alone (not together with other tools); it ends the run and returns "
            "nothing to act on. The answer is measured afterwards: " + ", ".join(measured) + ". A suggestion whose "
            "route can't be made or is the same as the usual route counts as failed, so make each one complete and "
            "within the limits before you submit. Each suggestion: trip_seq, "
            + ("route_id" if routing else "the route (mode 'walk'" + (" or, for a bike trip, 'bike'" if can_bike(ctx) else "") + " with via points, or mode 'transit' with "
               "board_stop and/or alight_stop)")
            + ", depart (always: when they should leave), stops ("
            + ("place_id and minutes" if layers else "name, [lat, lon] and minutes")
            + "), change, why, evidence (" + ("link ids" if research else "citations")
            + ")" + (", scores (score, baseline, new)" if layers else "") + ", when, caveats.")


def format_check(answer, memory, agent=None):
    """final_answer_check: raise only for a wrongly shaped answer, so the model can resubmit it. Every other
    answer is accepted as it is."""
    a = answer
    if isinstance(answer, str):
        try:
            a = json.loads(answer)
        except ValueError:
            return True                                   # "Submitted."
    if isinstance(a, dict) and FORMAT_ERROR in str(a.get("error") or ""):
        raise ValueError(a["error"])
    return True


# ---------- used after the run, by agent/checks.py measure() ----------

def make_route(ctx, s):
    """Without the routing tools: make the route a suggestion describes, with the same router, after the run.
    Adds route_id to the suggestion. Raises if it can't be made."""
    t = trip(ctx, s["trip_seq"])
    a, b = point(ctx, t["from_pt"]), point(ctx, t["to_pt"])
    if s.get("mode", "walk") == "walk":
        r = ctx.routing.walk(a, b, via=[point(ctx, v) for v in s.get("via") or []],
                             depart_min=to_min(s.get("depart") or t["depart"]))
    elif s["mode"] == "bike" and t["mode"] == "bike":
        r = ctx.routing.bike(a, b, via=[point(ctx, v) for v in s.get("via") or []],
                             depart_min=to_min(s.get("depart") or t["depart"]))
    elif s["mode"] == "transit":
        when = to_min(s.get("depart") or t.get("depart_planned") or t["depart"])
        opts = ctx.routing.transit_options(a, b, when, board_stop=s.get("board_stop"), alight_stop=s.get("alight_stop"),
                                           modes=s.get("modes"), max_options=1)
        if not opts:
            raise ValueError("no transit option found for that board_stop / alight_stop")
        r = opts[0]
    else:
        raise ValueError(f"mode must be 'walk' or 'transit', or 'bike' on a trip recorded as bike, not {s['mode']!r}")
    r.id = ctx.store.add(r)
    ctx.route_trip[r.id] = int(s["trip_seq"])
    s["route_id"] = r.id


def legs_key(r):
    """What makes two routes the same way: per leg its mode and street segments, and for a ride its line and stops.
    Times and route ids don't count."""
    return [(get(l, "mode"), tuple(get(l, "seg_ids") or ()), get(l, "route_name"), get(l, "board_stop"),
             get(l, "alight_stop")) for l in get(r, "legs") or []]


def same_as_baseline(ctx, r, seq):
    base_id = ctx.baselines.get(int(seq))
    return base_id is not None and legs_key(r) == legs_key(route(ctx, base_id))


def metres(a, b):
    dy = (a[0] - b[0]) * 111_320
    dx = (a[1] - b[1]) * 111_320 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy)


def off_ends(ctx, r, seq):
    """'' if route r starts and ends at trip seq's start and end (within ENDS_M), else what is off."""
    t, args, legs = trip(ctx, seq), get(r, "args") or {}, get(r, "legs") or []
    coords = [c for leg in legs for c in (get(leg, "coords") or [])]
    start = args.get("from_pt") or (coords[0] if coords else None)
    end = args.get("to_pt") or (coords[-1] if coords else None)
    if start is None or end is None:
        return ""
    gaps = [(what, metres(point(ctx, p), point(ctx, want))) for what, p, want in
            (("starts", start, t["from_pt"]), ("ends", end, t["to_pt"]))]
    return ", ".join(f"{what} {d:,.0f} m from the trip's {'start' if what == 'starts' else 'end'}"
                     for what, d in gaps if d > ENDS_M)
