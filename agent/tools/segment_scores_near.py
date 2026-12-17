from . import CityTool, point


class SegmentScoresNear(CityTool):
    name = "segment_scores_near"
    description = (
        "Road scores (0-1) of the street and path segments around a point: how many segments, and the mean "
        "of each score. Time-of-day scores come as 6 values, one per period (early, am, midday, pm, evening, "
        "night). Use it to see what an area is like before routing through it. "
        "Example: segment_scores_near(pt=[42.3736, -71.1190], radius_m=150, score_ids=['green', 'noise'])."
    )
    inputs = {
        "pt": {"type": ["array", "string"], "description": "[lat, lon], 'home' or 'work'."},
        "radius_m": {"type": "integer", "nullable": True, "description": "Radius in metres (default 150)."},
        "score_ids": {"type": "array", "nullable": True, "items": {"type": "string"},
                      "description": "Scores to report; default all."},
    }

    def forward(self, pt: list | str, radius_m: int | None = None, score_ids: list | None = None):
        lat, lon = point(self.ctx, pt)
        segs = self.ctx.db.segments_near(self.ctx.con, lat, lon, radius_m or 150)
        ids = [s["id"] if isinstance(s, dict) else s for s in segs]
        values = {}
        for scores in self.ctx.db.seg_scores(self.ctx.con, ids, score_ids).values():
            for sid, v in scores.items():
                values.setdefault(sid, []).append(v)
        return {"segments": len(ids), "mean": {sid: mean(vs) for sid, vs in values.items()}}


def mean(vs):
    vs = [v for v in vs if v is not None]
    if not vs:
        return None
    if isinstance(vs[0], list):  # one value per period
        return [mean([v[i] for v in vs]) for i in range(len(vs[0]))]
    return sum(vs) / len(vs)
