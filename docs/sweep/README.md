# The research collection

Which city features (parks, the river, birdsong, quiet streets, talking to strangers, ...) the literature links to each
of the 41 personal outcomes. Browse it in [`docs/review/feature_map.html`](../review/feature_map.html).

| File | What it is |
| --- | --- |
| `data.json` | 125 papers, 143 links from a feature to one or more outcomes (effect, dose, study design, strength), the 41 outcomes, and known gaps |
| `datasets.json` | The map datasets the features were matched to |
| `notes-team.json` | The team's keep / unsure / drop verdict per paper |

Paper abstracts and excerpts are left out; follow the DOIs. `agent/citydb/build.py` loads this folder into the
agent's database.
