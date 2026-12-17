from . import CityTool, to_min


class SunAndTime(CityTool):
    name = "sun_and_time"
    description = (
        "Sunrise, sunset and twilight on the person's date at their home, and for each trip whether it "
        "starts and ends in daylight or in the dark. Use it before suggesting a park, path or riverside "
        "after dark (then check lighting). No arguments."
    )
    inputs = {}

    def forward(self):
        p = self.ctx.profile
        sun = self.ctx.routing.sun_times(p["date"], p["home"]["lat"], p["home"]["lon"])
        rise, down = to_min(sun.get("sunrise")), to_min(sun.get("sunset"))
        light = lambda m: "light" if rise is not None and rise <= m <= down else "dark"  # noqa: E731
        trips = [{"seq": t["seq"], "depart": t["depart"], "arrive": t["arrive"],
                  "at_depart": light(to_min(t["depart"])), "at_arrive": light(to_min(t["arrive"]))}
                 for t in p["trips"]]
        return {"date": p["date"], **sun, "trips": trips}
