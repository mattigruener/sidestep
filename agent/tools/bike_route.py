from . import CityTool, point, summary, to_min, trip
from .walk_route import WalkRoute

INTRO = (
    "Make a cycling route for a trip the person already makes by bike, and add it to the route store. Returns its id "
    "(e.g. 'r7'), minutes (incl. 2 for unlocking and parking), metres and extra_min: minutes more (or fewer, if "
    "negative) than the trip's baseline. ")
LIMITS = (
    "It says which streets and paths to ride along, not exact directions: it keeps off steps and mostly off footpaths, "
    "but knows nothing about one-way streets, bike lanes or how stressful the traffic is, so never call a route safer "
    "for cycling. A stop of some minutes costs 1 more to lock up. ")


class BikeRoute(CityTool):
    name = "bike_route"
    description = (
        INTRO + "`prefer`, `avoid` and `avoid_above` work as in walk_route (by road scores, either end of a score); they "
        "often change little on a bike, so also try `via`: points to pass in order, e.g. a park or the river path from "
        "find_places. " + LIMITS + "The road scores are measured for people walking on the sidewalk; on the road there is "
        "more noise and traffic air. Examples: bike_route(trip_seq=0, prefer={\"green\": 2}); "
        "bike_route(trip_seq=1, via=[[42.3712, -71.1218]])."
    )
    inputs = {
        "trip_seq": {"type": "integer", "description": "The bike trip this route is for; it runs from that trip's start to its end."},
        **{k: WalkRoute.inputs[k] for k in ("via", "prefer", "avoid", "avoid_above", "depart")},
    }

    def forward(self, trip_seq: int, via: list | None = None, prefer: dict | None = None, avoid: dict | None = None,
                avoid_above: dict | None = None, depart: str | None = None):
        t = trip(self.ctx, trip_seq)
        if t["mode"] != "bike":
            raise ValueError(f"trip {trip_seq} is made by {t['mode']}, not by bike: bike_route is only for bike trips")
        r = self.ctx.routing.bike(point(self.ctx, t["from_pt"]), point(self.ctx, t["to_pt"]),
                                  via=[point(self.ctx, v) for v in via or []], prefer=prefer, avoid=avoid,
                                  avoid_above=avoid_above, depart_min=to_min(depart or t["depart"]))
        r.id = self.ctx.store.add(r)
        self.ctx.route_trip[r.id] = int(trip_seq)
        return summary(self.ctx, r, trip_seq)


class BikeRouteNoScores(BikeRoute):
    """bike_route for runs without the data layers: no `prefer` / `avoid` / `avoid_above`, which route by the scores."""
    description = (
        INTRO + "It is the shortest way through the points you give. `via` = points to pass in order, e.g. a park or the "
        "river path. " + LIMITS + "Example: bike_route(trip_seq=1, via=[[42.3712, -71.1218]]).")
    inputs = {k: v for k, v in BikeRoute.inputs.items() if k not in ("prefer", "avoid", "avoid_above")}
    inputs["depart"] = {"type": "string", "nullable": True, "description": "'HH:MM' departure. Default: the trip's departure."}

    def forward(self, trip_seq: int, via: list | None = None, depart: str | None = None):
        return super().forward(trip_seq, via, None, None, None, depart)
