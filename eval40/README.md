# eval40: the evaluation set

Forty synthetic commuters, drawn from the 248 people in the 300-person sample who don't commute by car.

| File | What it is |
|---|---|
| `sample40.csv` | The 40 |
| `scenarios40.json` | The outcome, sub-goal and scenario matched to each person |
| `build_people.py`, `pick40.py` | Make the 248 people and pick the 40 |
| `fix_routes.py`, `street_walks.py` | Tidy route lines for drawing |
| `build_map40.py`, `map_eval40_template.html` | The map, [`data/out/eval40/map_eval40.html`](../data/out/eval40/map_eval40.html) |
| `build_dashboard.py`, `dashboard_template.html` | A card view of the 248 |

**How the 40 were picked.** Quotas by age band and children match the 248; each NHTS travel diary is used at most twice;
people with zero-length work-to-work trips are left out. Of 20,000 random draws, the one closest to the 248 on mode, cars,
neighbourhoods, stops and departure time was kept.

**Names are invented.** They come from lists of common US first names (by birth years) and surnames. Homes are placed on
real buildings by the population model, but nobody in the set is a real person.

**Known limits of the underlying data.** The 248 days come from 57 distinct NHTS diaries. Only people whose whole day stays
in Cambridge are covered, so most commuters, students and weekends are not.

Rebuilding the map or the sample needs the outputs of the population pipeline (`synth/`), which are not in the repository.
