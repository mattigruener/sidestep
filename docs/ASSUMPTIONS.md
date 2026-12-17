# Assumptions, limits and open questions

A running list of things to state in the paper and keep in mind when reading results. Add to it as we go.
Started 12 Dec 2026. Each item says where it lives in the code or data.

## People and their days (synthetic population)

- Everyone is synthetic: built from LODES 2024 (where people live and work), ACS PUMS (who they are) and
  NHTS 2022 travel diaries (what their day looks like), by raking and borrowing a donor diary. No real person
  is modelled. (`synth/`)
- Only people who live **and** work in Cambridge, and who walk, bike or take transit to work: 248 of the 300
  sampled; car commuters are left out. Students and weekends are not covered.
- The evaluation set is 40 of the 248, picked by age × kids quotas, each NHTS diary used at most twice.
  (`eval40/pick40.py`) The practice set is 15 others, kept apart so the agent is never tuned on the 40.
  (`practice15/`)
- Profiles carry age **bands** only (≤29, 30–54, 55+), kids by youngest child's age, cars in the household.
  No jobs or life events: those come from the scenario text.
- One day for everyone: Wednesday 25 Sep 2030, the autumn equinox (about 12 h of daylight; sunrise 06:35,
  sunset 18:37). (`agent/build_profiles.py`)
- One detour budget for everyone: 10 extra minutes per day's change. The budget rule (who gets more or less)
  is still to be decided with data.

## Outcomes and scenarios

- The outcome list comes from the WHOQOL-Combi (Skevington et al. 2021), which was validated on UK adults 65+
  with chronic conditions (mean age 75). We borrow its list of outcomes, not its scores, for mostly
  working-age Cambridge commuters.
- 9 facets were cut as out of scope for a route suggestion; 2 were replaced by long-form WHOQOL-100 outcomes;
  14 outcomes were added from other parts of the same facets (the WHOQOL-100/SRPB additions are not yet
  checked question by question). (`docs/outcomes/`)
- WHO question wording is not reproduced in anything we publish.
- One scenario per outcome, written as general drafts. The first match pass gives each of the 40 one scenario;
  19 of the 40 need small edits to fit the person (neighbourhood, mode, time of day); "Feels connected in mind,
  body and spirit" (Q42) is left unmatched while its source question is unconfirmed. (`eval40/scenarios40.json`)
- Personality traits (Big Five) were dropped: regional differences are tiny (US state explains about 0.3% of
  individual variance).

## Road scores (the data layers)

- **The network is cut into ~50 m segments** (pieces of 40–62 m; short streets stay whole), and every score is a
  value per segment. (`scores/segments.py`)
- **Every score is put on 0–1 by its own rule**, so equal numbers do not mean equal amounts across scores. E.g.
  canopy: linear, 1 = 60% or more of a 20 m band under canopy; people: log scale, 0 = 1 person an hour, 0.5 =
  about 22, 1 = 500 or more; dogs: the chance of meeting at least one dog in 5 minutes of walking.
  (`data/out/scores/scores_meta.json`, field `scale`)
- **Scores share a 50 m unit but not a real resolution.** Some are measured close to the street (canopy from 2024
  aerial imagery), some are modelled and spread over an area (dogs: licensed dogs per neighbourhood, spread to
  streets by guessed weights: parks ×3, near a dog park ×5, major roads ×0.5; people: a model calibrated on
  19 intersection counts, within about ×2 at the sensors, rougher on side streets). A 50 m value can look more
  precise than it is.
- Most scores are modelled, not measured, each with its own caveat, e.g. noise from traffic counts of 1998–2017;
  frontage from land use and food permits, not a walk-by survey; dogs assume half of dogs are licensed and
  2.5 km of walking per dog a day. (each score's `caveat`)
- Time-of-day scores use six periods (early 5–7, am 7–10, midday 10–16, pm 16–19, evening 19–22, night 22–5),
  weekdays only. Lighting only counts after dark.
- **Scores are informational.** The metadata says what 1 means (`high_means` in `scores_meta.json`: "quieter",
  "more people about", "less traffic NO2", ...), not which end is better; this includes safety and air. Labels
  name the quantity ("Quietness", "Air quality", "Lighting at night"). Which way is better for a person comes from
  their outcome, through the evidence map (below). (`scores/build_*.py` register(), `scores/check.py`, `list_scores`)
- **Direction per outcome comes from the evidence map.** Each rule in `feature_map.csv` has a `score_direction`
  ("noise:higher;people:lower"), parsed once from its free-text `direction` and editable by hand; each evidence
  link carries the `score_direction` of the rules that apply to it. `evidence_for_outcome` sums these up per score
  as `directions`: "higher" or "lower" when the person's links agree, "mixed" when they disagree, to be judged from
  the person's situation. Qualifiers in the text stay in the note only: "people lower for someone who finds crowds
  stressful", "dogs higher only for someone who likes dogs", "sun higher early and am", "sun lower midday and pm",
  "lighting higher after dark", "noise higher at night" are stored as plain higher/lower. A rule with no direction
  for a score (lighting for evening bright light: street lamps are not a proxy) leaves it out.
  Noise carries a direction only where a study is about noise or traffic on the street itself (12 Dec 2026: it is no
  longer a stand-in for traffic in the air-pollution rule). For companionship and community, "quieter" comes from
  the traffic-and-neighbours studies (heavier traffic, fewer local friends), not from air pollution.
  (`agent/citydb/feature_map.csv`, `build.py`, `query.py` `directions`)

## Routing

- Walking and transit come from our own router on the road-score network (`agent/routing`), checked against
  Google's cached answers (median ours/Google: walking 0.93, transit 0.93). Car trips keep
  the diary's times; the agent can't build car routes.
- Walking minutes assume 4.8 km/h for everyone. (`agent/routing/routes.py`)
- **Bike routes use the walking network** (since 12 Dec 2026): a sidewalk stands for its street, at 14 km/h plus 2 min per
  trip for unlocking and parking, and 1 min to lock up at a stop. Riding minutes are 1.03 × Google's (median of 13
  trips, 0.70–1.18); metres 0.89 ×. The network knows no one-way streets, bike lanes or traffic stress, so a route says
  which streets to ride along and nothing about cycling safety. Steps and paths closed to bikes are all but excluded,
  other footpaths cost 3×. (`agent/routing/routes.py` `bike`)
- **Bike legs are scored with the sidewalk's values**, which describe walking: on the road a cyclist meets more noise and
  traffic air, and scores such as dogs (the chance of meeting one in 5 minutes of walking) fit less well. Most of the
  evidence is about walking too.
- **Only trips recorded as bike can get a bike route**: nobody is told to cycle who may not have a bike. Today that is 6
  of the 40 and 2 of the practice 15, all of whom cycle every trip. Anything else by bike is a failed suggestion
  (`mode_not_allowed`). (`agent/tools/bike_route.py`, `agent/checks.py`)
- **A suggestion that strands the bike fails** (`bike_left_behind`): if trip 0 is no longer cycled and trip 1 still is,
  the change to trip 0 is recorded as failed after the run; the agent isn't told. It is told the rule in the prompt, and
  `walk_route` / `transit_route` warn about it (`bike_note`) while it explores. One day only: leaving the bike at work
  overnight is allowed. (`agent/checks.py` `strand_the_bike`)
- **The same changes are allowed in every ablation setup**: without the routing tools a bike route is described like a
  walk, by the points to ride through, and built after the run. So cyclists stay in every comparison, and the setups
  differ only in tools. (There is no `bike_note` there, as no tool makes the route; the prompt states the rule.)
- Runs before bike routing had the diary's times for these 8 people's trips, so their baselines, fixed times and scores
  differ from later runs: don't compare across.
- **Transit is offline and scheduled only**: a local copy of the MBTA GTFS timetable for one weekday
  (Wed 4 Nov 2026), rides inside Cambridge only (on the Red Line only Porter to Kendall/MIT; the agent is told), at most one transfer, walks to and from stops
  (suggested rides: stops up to 1,500 m away as the crow flies, so someone's usual station isn't left out). No live data,
  no delays, no internet. Note the timetable day (2026) differs from the profile day (2030): it stands for
  "a typical weekday". (`agent/routing/routes.py`)
- **A walk can favour either end of a score** (since 12 Dec 2026). A positive `prefer` weight pulls toward high
  values, a negative one toward low: `{"people": -1}` favours streets with fewer people, `{"people": 1}` busier
  ones. `avoid` costs segments below a threshold 10×, `avoid_above` those above it (e.g. `{"people": 0.8}` to keep
  off very busy segments); unknown values are never avoided. `walk_route`'s description shows both signs; it used
  to show only the 1 − score form, so the agent never preferred low scores. Runs without the data layers have no
  `prefer` / `avoid` / `avoid_above`. (`agent/routing/routes.py` `edge_cost`, `agent/tools/walk_route.py`)

## The agent and its checks

- **`score_route` gives a mean and a no-data share per score, nothing else.** There are no cut-offs (no "metres
  below 0.3 / above 0.7"): a fixed cut-off means something different on each score's scale, and assumes low is
  bad. (`agent/routing/score.py`)
- **`score_route` weights by minutes, and a stop counts its minutes at the score of the segments within ~40 m of
  the place** (its point or entrances; else the nearest segment), in the period of the minute it starts.
  Walking counts metres / 4.8 km/h, so without stops the mean is the old length-weighted one. `stop_min` says how
  many stop minutes were counted. The score is the streets' around the place, not the place's own.
  (`agent/routing/score.py`, `agent/routing/places.py`)
- **`compare_routes` compares scores only**: each score's mean for both routes and the difference. Extra minutes
  come from `walk_route` / `transit_route` (`extra_min`); the budget check adds stop time on top. Resolved
  12 Dec 2026: it used to return minutes and metres too, which left out stop time. (`agent/routing/score.py`,
  `compare`)

- **The agent decides which way each score should go for this person** (since 12 Dec 2026). With the research
  tools it starts from `directions` in `evidence_for_outcome`; **mixed cases and conditional directions are judged
  from the scenario** (time of day for sun, lighting only after dark, people lower for someone who finds crowds
  stressful, dogs only for someone who likes dogs), against the trip's time. Without them it judges direction from
  the scenario alone. Either way **the agent states the direction it chose in `why`**. With the score tools the
  prompt also says the scenario can make traffic safety matter when the outcome doesn't name it (children along,
  an older person, walking at night). (`agent/prompts/system.md`)

- **The agent submits once, and nothing is enforced on submission** (since 12 Dec 2026). `final_answer` takes any
  answer of the right shape, replies only "Submitted." and the run ends: no refusals, no computed values, nothing
  that could change the answer. The shape is a strict JSON schema per setup (`answer_schema`), sent with
  `strict: true` (`agent/model.py`), so the API only lets well-shaped answers through; a wrongly shaped one is the
  only thing ever sent back (a `format_error`, which strict should make impossible), and LiteLLM's silent "retry
  without strict" is turned into an error that ends the run. **Everything is measured afterwards**
  (`agent/checks.py measure`), the same way in every setup. A suggestion that can't be used is recorded as failed
  with its reason (`failed_suggestions` in result.json, `failed` in report.json) and counted as such: its route
  can't be built, its route, trip or place id is unknown, its route was made for another trip, covers only part of
  the trip or is the trip's usual route, a second suggestion for a trip, or one past the limit. **Not a change**:
  a route with the same legs and street segments (and for rides the same line and stops) as the trip's baseline is
  the usual route, whatever its id or departure time; stops alone don't make it a change. The others are measured
  on the 10 min budget, fixed times (arrive by, next departure), stops on the route and open when reached, and
  evidence ids; a failed check counts against the suggestion in the evaluation. Before 12 Dec 2026 `final_answer`
  refused answers that broke these rules (where the tools let the agent see them) and the agent resubmitted;
  `summarize_runs` keeps "runs refused at least once" for those batches only.
- **Nothing is measured as a failure on scores**: which scores matter, and whether a change is worth it, is the
  model's judgement. (`agent/checks.py`)
- Opening hours are sometimes assumed by rule (e.g. parks); the answer flags them.
- Stops named from memory (in runs without the place tools) are looked up by name afterwards: our places, then
  OpenStreetMap names, else not found.

## How results are measured

- **No sums or averages across scores.** Scores measure different things on different scales (0.1 of noise is
  about 2.5 dB, 0.1 of canopy 6 points of cover), so a suggestion is never judged by adding or averaging changes
  in different scores. The old "outcome score gain" (the mean signed change over every outcome-linked score) and
  "cited score change, mean" were dropped on 12 Dec 2026: one big gain and several small losses netted to about
  zero, and the gain barely separated the batches. (`agent/summarize_runs.py`)
- **Primary score**: one score per outcome, by rule from the evidence map: the strongest link for the outcome
  (`evidence_for_outcome` sorts by strength); among equally strong links, the one naming fewest scores, then the
  lowest link id; its first score (in the feature map's order) whose direction for the outcome is higher or
  lower, not mixed; a link with none passes to the next. `primary_score()` holds the rule and `PRIMARY_OVERRIDE`
  can hand-pick a score per outcome; the CSV shows `primary_score` and `primary_better` for auditing.
  "Primary score moved the right way" counts suggestions whose primary score changed the better way by at least
  `MIN_CHANGE`.
- **`MIN_CHANGE = 0.05`** on the 0–1 scores is a judgement call: a smaller change is within what a slightly
  different street shifts anyway.
- **Trade-offs**: a suggestion has one if any other outcome score with a single direction moved the wrong way by
  at least `MIN_CHANGE`, or traffic safety dropped by at least `MIN_CHANGE`; safety is checked for everyone,
  linked to the outcome or not. The page names them, and shows each outcome score's change (and safety's) on its
  own per suggestion.
- **Not measured**: a score without a before or after in report.json (no walking on the usual route; lighting in
  daylight) is shown as "not measured", never guessed, and the shares count only measured suggestions ("12/18").
- With 15 people and one run each, only large differences mean anything: two runs of the same full agent picked
  the same trips 73–87% of the time.

## Open questions (raised 12 Dec 2026)

- **Don't add up score differences across scores.** They measure different things on different scales. Judge each
  suggestion on the one or two scores its outcome is about, and report the rest as side effects. Resolved 12 Dec
  2026: primary score, trade-offs and per-score changes replace the outcome score gain (see "How results are
  measured").
- **`score_route` is a length-weighted mean over walking only**, so a longer route dilutes the same intervention
  (3 min through a park counts for less in a 20 min walk than in a 5 min one), and time spent stopped at a place
  (sitting in the park) counts for nothing. Dose (minutes in a place) may be the better measure, and closer to
  how the research reports it. Partly resolved 12 Dec 2026: the mean is now per minute and stops count their
  minutes (`stops` in `score_route`, `compare_routes` and the report). The dilution by a longer walk stays, by
  choice: the same 3 min stop gives (5 × 0.2 + 3 × 0.8) / 8 = 0.425 on a 5 min walk, 0.278 on a 20 min one.
  Minutes in a place as a measure of its own is still open.
