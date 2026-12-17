from . import CityTool, point, summary, to_min, trip


class WalkRoute(CityTool):
    name = "walk_route"
    description = (
        "Make a walking route and add it to the route store. Returns its id (e.g. 'r7'), minutes, metres and, "
        "if you give trip_seq, extra_min: minutes more (or fewer, if negative) than that trip's baseline. "
        "Without `prefer` it is the shortest path. `prefer` = {score_id: weight} trades length for road "
        "scores. No score is good or bad in itself: the sign says which end you favour. A positive weight favours "
        "high values (cost = length x (1 + weight x (1 - score))), a negative one low values (cost = length x "
        "(1 + |weight| x score)): prefer={\"people\": 1} favours busier streets, prefer={\"people\": -1} "
        "streets with fewer people. Weights around 0.5-2 make small detours, larger ones long ones; combine "
        "them, e.g. {\"green\": 1, \"noise\": 0.5}. `avoid` = {score_id: threshold} keeps off segments scoring below "
        "it, e.g. avoid={\"lighting\": 0.3}; `avoid_above` = {score_id: threshold} keeps off segments scoring above "
        "it, e.g. avoid_above={\"people\": 0.8} to stay off very busy segments (either costs those segments 10x, "
        "so they are still used if there is no reasonable way round). "
        "`via` = points to pass in order, e.g. a park entrance or a cafe from find_places: [[42.373, -71.119]]. "
        "Points are [lat, lon] or 'home' / 'work'. "
        "Examples: walk_route(trip_seq=0, prefer={\"green\": 1}); walk_route(trip_seq=0, prefer={\"people\": -1}, "
        "avoid_above={\"people\": 0.8}); walk_route(trip_seq=1, via=[[42.3655, -71.1043]]); "
        "walk the last part of a transit trip: walk_route(from_pt=[42.3656, -71.1040], to_pt='work')."
    )
    inputs = {
        "trip_seq": {"type": "integer", "nullable": True,
                     "description": "Trip this route is for. from_pt/to_pt default to its ends; extra_min is against its baseline."},
        "from_pt": {"type": ["array", "string"], "nullable": True, "description": "Start: [lat, lon], 'home' or 'work'."},
        "to_pt": {"type": ["array", "string"], "nullable": True, "description": "End: [lat, lon], 'home' or 'work'."},
        "via": {"type": "array", "nullable": True, "items": {"type": "array", "items": {"type": "number"}},
                "description": "Points to pass on the way, in order: [[lat, lon], ...]."},
        "prefer": {"type": "object", "nullable": True,
                   "description": "{score_id: weight}; positive favours high values, negative low ones, e.g. {\"green\": 1.0} or {\"people\": -1}."},
        "avoid": {"type": "object", "nullable": True, "description": "{score_id: min score}, e.g. {\"lighting\": 0.3}."},
        "avoid_above": {"type": "object", "nullable": True, "description": "{score_id: max score}, e.g. {\"people\": 0.8}."},
        "depart": {"type": "string", "nullable": True,
                   "description": "'HH:MM' departure; also picks the time of day for time-varying scores in prefer/avoid/avoid_above. Default: the trip's departure."},
    }

    def forward(self, trip_seq: int | None = None, from_pt: list | str | None = None, to_pt: list | str | None = None,
                via: list | None = None, prefer: dict | None = None, avoid: dict | None = None,
                depart: str | None = None, avoid_above: dict | None = None):
        t = trip(self.ctx, trip_seq) if trip_seq is not None else None
        a = point(self.ctx, from_pt if from_pt is not None else t["from_pt"])
        b = point(self.ctx, to_pt if to_pt is not None else t["to_pt"])
        when = to_min(depart or (t and t["depart"]))
        r = self.ctx.routing.walk(a, b, via=[point(self.ctx, v) for v in via or []], prefer=prefer, avoid=avoid,
                                  avoid_above=avoid_above, depart_min=when)
        r.id = self.ctx.store.add(r)
        if trip_seq is not None:
            self.ctx.route_trip[r.id] = int(trip_seq)
        return summary(self.ctx, r, trip_seq)


class WalkRouteNoScores(WalkRoute):
    """walk_route for runs without the data layers: no `prefer` / `avoid` / `avoid_above`, which route by the scores."""
    description = (
        "Make a walking route and add it to the route store. Returns its id (e.g. 'r7'), minutes, metres and, "
        "if you give trip_seq, extra_min: minutes more (or fewer, if negative) than that trip's baseline. "
        "It is the shortest path through the points you give. `via` = points to pass in order, e.g. a park "
        "entrance or a cafe: [[42.373, -71.119]]. Points are [lat, lon] or 'home' / 'work'. "
        "Examples: walk_route(trip_seq=1, via=[[42.3655, -71.1043]]); "
        "walk the last part of a transit trip: walk_route(from_pt=[42.3656, -71.1040], to_pt='work')."
    )
    inputs = {k: v for k, v in WalkRoute.inputs.items() if k not in ("prefer", "avoid", "avoid_above")}
    inputs["depart"] = {"type": "string", "nullable": True, "description": "'HH:MM' departure. Default: the trip's departure."}

    def forward(self, trip_seq: int | None = None, from_pt: list | str | None = None, to_pt: list | str | None = None,
                via: list | None = None, depart: str | None = None):
        return super().forward(trip_seq, from_pt, to_pt, via, None, None, depart, None)
