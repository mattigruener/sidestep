from datetime import date

from . import CityTool, point, to_min


class FindPlaces(CityTool):
    name = "find_places"
    description = (
        "Find places to pass or stop at (parks, benches, fountains, cafes, libraries, viewpoints, the "
        "riverside) by category and/or a word in the name, near a point. Returns id, name, category, "
        "[lat, lon], distance in metres, opening hours and where the hours come from (osm, city, rule, "
        "assumed). With open_at 'HH:MM' only places open then (on the profile's date). Call with no "
        "category and no text to get the list of categories. "
        "Examples: find_places(category='park', near='work', radius_m=600); "
        "find_places(text='library', near=[42.3736, -71.1190], open_at='17:30')."
    )
    inputs = {
        "category": {"type": "string", "nullable": True, "description": "A category, e.g. 'park', 'rest', 'water', 'food'."},
        "text": {"type": "string", "nullable": True, "description": "A word to match in the name or kind."},
        "near": {"type": ["array", "string"], "nullable": True, "description": "[lat, lon], 'home' or 'work'."},
        "radius_m": {"type": "integer", "nullable": True, "description": "Search radius in metres (default 500)."},
        "open_at": {"type": "string", "nullable": True, "description": "'HH:MM': only places open then."},
        "limit": {"type": "integer", "nullable": True, "description": "At most this many (default 10)."},
    }

    def forward(self, category: str | None = None, text: str | None = None, near: list | str | None = None,
                radius_m: int | None = None, open_at: str | None = None, limit: int | None = None):
        if not category and not text:
            return {"categories": [{k: c[k] for k in ("category", "label", "description", "n")}
                                    for c in self.ctx.db.categories(self.ctx.con) if not c["subcategory"]]}
        return self.ctx.db.find_places(self.ctx.con, category=category, text=text,
                                       near=point(self.ctx, near) if near is not None else None,
                                       radius_m=radius_m or 500, open_at=when(self.ctx, open_at), limit=limit or 10)


def when(ctx, open_at):
    """'HH:MM' -> (weekday 0-6 of the profile's date, minute)."""
    return None if not open_at else (date.fromisoformat(ctx.profile["date"]).weekday(), int(to_min(open_at)))
