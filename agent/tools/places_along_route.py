from . import CityTool, get, route
from .find_places import when


class PlacesAlongRoute(CityTool):
    name = "places_along_route"
    description = (
        "Places within a few metres of a route's walking or cycling parts: what someone would pass, or could stop at, "
        "on the way. Same filters and result as find_places. "
        "Example: places_along_route(route_id='r7', category='rest'); places_along_route(route_id='r1', open_at='07:40')."
    )
    inputs = {
        "route_id": {"type": "string", "description": "A route id, e.g. 'r7'."},
        "category": {"type": "string", "nullable": True, "description": "A category, e.g. 'park', 'food'."},
        "text": {"type": "string", "nullable": True, "description": "A word to match in the name or kind."},
        "buffer_m": {"type": "integer", "nullable": True, "description": "Distance from the route in metres (default 50)."},
        "open_at": {"type": "string", "nullable": True, "description": "'HH:MM': only places open then."},
        "limit": {"type": "integer", "nullable": True, "description": "At most this many (default 10)."},
    }

    def forward(self, route_id: str, category: str | None = None, text: str | None = None,
                buffer_m: int | None = None, open_at: str | None = None, limit: int | None = None):
        seg_ids = [s for leg in get(route(self.ctx, route_id), "legs") or [] if get(leg, "mode") in ("walk", "bike")
                   for s in get(leg, "seg_ids") or []]
        return self.ctx.db.find_places(self.ctx.con, category=category, text=text, seg_ids=seg_ids,
                                       buffer_m=buffer_m or 50, open_at=when(self.ctx, open_at), limit=limit or 10)
