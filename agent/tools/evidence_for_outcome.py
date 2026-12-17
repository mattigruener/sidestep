from . import CityTool

DROP = ("paper", "venue", "group_kind", "outcome_ids", "reviews", "map_note")


class EvidenceForOutcome(CityTool):
    name = "evidence_for_outcome"
    description = (
        "The outcome and the research findings linked to it: which street features or activities were found "
        "to help (or harm) it, how much exposure it took (dose), how strong the evidence is, and which road "
        "scores (score_ids) and place categories stand for that feature here. Each finding has a link id "
        "(e.g. 'envi-00') to cite. Each finding's score_direction says which end of each score it favours; "
        "`directions` sums these up per score: better = 'higher' or 'lower', or 'mixed' when findings disagree "
        "(judge a mixed score from the person's situation). Default: the person's own outcome. "
        "Example: evidence_for_outcome()."
    )
    inputs = {
        "outcome_id": {"type": "string", "nullable": True, "description": "e.g. 'O01'. Default: the person's outcome."},
    }

    def forward(self, outcome_id: str | None = None):
        oid = outcome_id or self.ctx.profile["outcome"]["id"]
        ev = self.ctx.db.evidence_for_outcome(self.ctx.con, oid)
        links = ev["links"]
        notes = {x["group"]: x["map_note"] for x in links if x.get("map_note")}   # once per group, not per finding
        return {"outcome": self.ctx.db.outcome(self.ctx.con, oid), "directions": ev["directions"],
                "evidence": [brief(x) for x in links], "how_groups_map_to_data": notes}


def brief(link):
    """A finding without bibliographic detail; reviewers' verdicts only; title cut to 120 characters."""
    out = {k: v for k, v in link.items() if k not in DROP and v not in (None, "", [], {})}
    if link.get("reviews"):
        out["review_verdicts"] = [r.get("verdict") for r in link["reviews"]]
    if len(out.get("title") or "") > 120:
        out["title"] = out["title"][:117] + "..."
    return out
