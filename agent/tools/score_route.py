from . import CityTool, get, route, stops_arg, to_min, trip

STOPS_INPUT = {"type": "array", "nullable": True, "items": {"type": "object"},
               "description": "Places the person stops at on the route, as in final_answer: "
                              "[{\"place_id\": \"p_...\", \"minutes\": 3}] (ids from find_places). Default none."}


class ScoreRoute(CityTool):
    name = "score_route"
    description = (
        "Score a route from the store on the road scores (0-1, see list_scores): per score the mean over the "
        "minutes spent on it, walking and (if you give stops) stopped at places, and the share of those minutes "
        "with no data. A stop counts its minutes at the score of the streets within ~40 m of the place, and "
        "`stop_min` says how many stop minutes were counted. Time-of-day scores use the route's departure time; "
        "'dark' scores (lighting) count only after sunset. Example: score_route(route_id='r7', "
        "score_ids=['green', 'air'], stops=[{'place_id': 'p_...', 'minutes': 3}])."
    )
    inputs = {
        "route_id": {"type": "string", "description": "A route id from walk_route / transit_route, e.g. 'r7'."},
        "score_ids": {"type": "array", "nullable": True, "items": {"type": "string"},
                      "description": "Scores to report; default all."},
        "stops": STOPS_INPUT,
    }

    def forward(self, route_id: str, score_ids: list | None = None, stops: list | None = None):
        return self.ctx.routing.score_route(route(self.ctx, route_id), score_ids, depart_min=depart_of(self.ctx, route_id),
                                            date=self.ctx.profile["date"], stops=stops_arg(self.ctx, stops),
                                            con=self.ctx.con)


def depart_of(ctx, route_id):
    """The route's own departure, else that of the trip it was made for."""
    dep = get(route(ctx, route_id), "depart_min")
    if dep is None and route_id in ctx.route_trip:
        dep = to_min(trip(ctx, ctx.route_trip[route_id])["depart"])
    return dep
