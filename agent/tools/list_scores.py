from . import CityTool

KEEP = ("id", "label", "kind", "unit", "high_means", "applies", "ends", "caveat")


class ListScores(CityTool):
    name = "list_scores"
    description = (
        "The road scores: what each measures, its scale and caveats. Every street and path segment has a "
        "score from 0 to 1 per score id (e.g. green, canopy, water, air, noise, lighting, safety, sun, people, "
        "birdsong, frontage, history, culture, local, dogs). 'high_means' says what 1 means (quieter, more people "
        "about, more tree canopy, less traffic NO2...). No score is good or bad in itself: which way is better "
        "depends on the person's outcome and situation (more people about helps someone who feels alone and "
        "hurts someone who finds crowds stressful). Dogs v is the chance of meeting a dog in 5 minutes of walking. "
        "kind 'time_of_day' scores change by period (early 5-7, am 7-10, midday 10-16, pm 16-19, evening 19-22, "
        "night 22-5); 'applies: dark' means it only matters between sunset and sunrise. No arguments."
    )
    inputs = {}

    def forward(self):
        return [{k: s[k] for k in KEEP if s.get(k) not in (None, "")} for s in self.ctx.db.list_scores(self.ctx.con)]
