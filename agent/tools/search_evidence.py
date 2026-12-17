from . import CityTool
from .evidence_for_outcome import brief


class SearchEvidence(CityTool):
    name = "search_evidence"
    description = (
        "Search the research evidence (papers and the findings linked from them) by words, such as 'tree canopy "
        "mood', 'birdsong stress', 'walking back pain'. Each finding has a link id (e.g. 'envi-00') to cite "
        "in your answer, the feature studied, effect, dose, study design, sample size and strength."
    )
    inputs = {
        "text": {"type": "string", "description": "Words to search for."},
        "limit": {"type": "integer", "nullable": True, "description": "At most this many (default 8)."},
    }

    def forward(self, text: str, limit: int | None = None):
        return [brief(x) for x in self.ctx.db.search_evidence(self.ctx.con, text, limit=limit or 8)]
