from . import CityTool


class GetProfile(CityTool):
    name = "get_profile"
    description = (
        "The person you are helping: who they are, their personal outcome (what they want more of, in their "
        "own words, with a short scenario), their detour budget, what is fixed in their day, and every trip "
        "of the day (seq, from, to, depart/arrive 'HH:MM', mode, legs with stops, start and end points as "
        "[lat, lon], and time limits: arrive_by, depart_not_before, next_depart). Each trip has "
        "`baseline_route_id`: the route of the trip as they make it now, already in the route store. "
        "Call this first. No arguments."
    )
    inputs = {}

    def forward(self):
        p = dict(self.ctx.profile)
        p["trips"] = [dict(t, baseline_route_id=self.ctx.baselines.get(t["seq"])) for t in p["trips"]]
        p["max_suggestions"] = self.ctx.config["max_suggestions"]
        return p
