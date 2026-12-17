from . import CityTool, point, summary, to_min, trip


class TransitRoute(CityTool):
    name = "transit_route"
    description = (
        "Find public transport options (MBTA subway and buses, weekday timetable, at most one transfer, rides inside Cambridge only, walking "
        "to and from stops) and add each to the route store. An option may leave up to 10 min after `depart` if "
        "that catches a quicker ride; its depart says when to leave. Returns a list of options, each with its id, "
        "minutes door to door, depart/arrive 'HH:MM', legs (mode, route, board and alight stop, wait) and, with "
        "trip_seq, extra_min against that trip's baseline. Stops up to 1.5 km away are considered, so check the minutes of each walk. Use it to try another stop to board or leave at "
        "(e.g. one stop early, then walk), a bus instead of the train or the reverse. "
        "Examples: transit_route(trip_seq=0); transit_route(trip_seq=1, alight_stop='Central'); "
        "transit_route(trip_seq=0, modes=['bus']); transit_route(from_pt='home', to_pt=[42.3626, -71.0843], depart='07:20')."
    )
    inputs = {
        "trip_seq": {"type": "integer", "nullable": True,
                     "description": "Trip these options are for. Points and depart default to it; extra_min is against its baseline."},
        "from_pt": {"type": ["array", "string"], "nullable": True, "description": "Start: [lat, lon], 'home' or 'work'."},
        "to_pt": {"type": ["array", "string"], "nullable": True, "description": "End: [lat, lon], 'home' or 'work'."},
        "depart": {"type": "string", "nullable": True, "description": "'HH:MM' earliest departure. Default: when the trip is planned to leave."},
        "board_stop": {"type": "string", "nullable": True, "description": "Stop name to board at, e.g. 'Harvard'."},
        "alight_stop": {"type": "string", "nullable": True, "description": "Stop name to get off at, e.g. 'Central'."},
        "modes": {"type": "array", "nullable": True, "items": {"type": "string"},
                  "description": "Only these modes: ['subway'], ['bus'] or both."},
        "max_options": {"type": "integer", "nullable": True, "description": "At most this many options (default 4)."},
    }

    def forward(self, trip_seq: int | None = None, from_pt: list | str | None = None, to_pt: list | str | None = None,
                depart: str | None = None, board_stop: str | None = None, alight_stop: str | None = None,
                modes: list | None = None, max_options: int | None = None):
        t = trip(self.ctx, trip_seq) if trip_seq is not None else None
        a = point(self.ctx, from_pt if from_pt is not None else t["from_pt"])
        b = point(self.ctx, to_pt if to_pt is not None else t["to_pt"])
        when = to_min(depart or (t and (t.get("depart_planned") or t["depart"])))
        if when is None:
            raise ValueError("give depart 'HH:MM' or a trip_seq")
        options = self.ctx.routing.transit_options(a, b, when, board_stop=board_stop, alight_stop=alight_stop,
                                                   modes=modes, max_options=max_options or 4)
        out = []
        for r in options:
            r.id = self.ctx.store.add(r)
            if trip_seq is not None:
                self.ctx.route_trip[r.id] = int(trip_seq)
            out.append(summary(self.ctx, r, trip_seq))
        return out or {"options": [], "note": "no transit option found"}
