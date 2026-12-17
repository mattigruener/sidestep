from . import CityTool, route, stops_arg
from .score_route import STOPS_INPUT


class CompareRoutes(CityTool):
    name = "compare_routes"
    description = (
        "Compare two routes from the store on the road scores only: each score's mean for both, and the "
        "difference b - a. Give `stops` to count time stopped at places on route b, as score_route does "
        "(then `stop_min` per score). For time and distance use walk_route / transit_route (extra_min). "
        "Example: compare_routes(route_a='r1', route_b='r7', score_ids=['green', 'noise'], "
        "stops=[{'place_id': 'p_...', 'minutes': 3}])."
    )
    inputs = {
        "route_a": {"type": "string", "description": "Usually the baseline, e.g. 'r1'."},
        "route_b": {"type": "string", "description": "The candidate, e.g. 'r7'."},
        "score_ids": {"type": "array", "nullable": True, "items": {"type": "string"},
                      "description": "Scores to compare; default all."},
        "stops": dict(STOPS_INPUT, description="Places the person stops at on route b, as in final_answer: "
                      "[{\"place_id\": \"p_...\", \"minutes\": 3}] (ids from find_places). Default none."),
    }

    def forward(self, route_a: str, route_b: str, score_ids: list | None = None, stops: list | None = None):
        return self.ctx.routing.compare(route(self.ctx, route_a), route(self.ctx, route_b), score_ids,
                                       date=self.ctx.profile["date"], stops=stops_arg(self.ctx, stops), con=self.ctx.con)
