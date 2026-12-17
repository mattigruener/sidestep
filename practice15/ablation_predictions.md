# Ablation predictions (practice15)

Written 11 Dec 2026, before any ablation run, so the results can be held against them. The predictions are
Claude's; the measures are what the runs record. Everything is on the 15 practice people only.

## The runs

Each ablation is one batch of 15 runs in `runs/practice15/<batch>/`, compared with the full agent in
`2026-12-11_whole-trip-check` (mixed budgets, whole-trip check). One run per person per batch.

| Batch | Switched off | The agent still has |
|---|---|---|
| without layers | list_scores, score_route, compare_routes, segment_scores_near, find_places, places_along_route | routes and times, evidence |
| without research | search_evidence, evidence_for_outcome | routes, scores, places |
| without routing | walk_route, transit_route | scores, places, evidence; the system routes its descriptions after it submits |
| no tools | all of the above and sun_and_time | get_profile and final_answer only: the plain model |

Without routing, budget, fixed times and places are measured afterwards but not enforced (the agent can't see
times). Without layers, the places check is measured but not enforced (it can't see hours).

## What we can report

Per batch, against the full batch, all computed from each run's `result.json`, `report.json`,
`routes.json` and `tool_calls.jsonl`, by the same code for every batch:

1. **Completion**: runs that submitted; suggestions per run; answers refused by final_answer before one passed.
2. **Rules, measured on every suggestion**: share within budget, share keeping fixed times, share whose
   stops are on the route and open when reached; extra minutes (median and worst).
3. **Places**: stops per suggestion; share of stops matched to a known place (within 60 m); share of stops
   that are small local places versus the well-known ones (Charles River, Harvard Yard, Cambridge Common,
   Fresh Pond, Danehy Park).
4. **Scores, before and after on the route**: change in the scores linked to the person's outcome (via the
   evidence map), and in green and noise for everyone; minutes walked in the dark.
5. **Evidence**: links per suggestion (research on); without the research tools, citations per suggestion
   and the Crossref verdicts (found, wrong DOI, not found).
6. **Cost and effort**: cost per run, steps, tool calls, seconds.
7. **Sameness**: for each person, whether the same trips were picked as in the full batch and how many
   streets the routes share. The two full reruns give the yardstick: 11 of 15 picked the same trips, and 4
   of the 7 people whose budget didn't change got a completely different answer. A difference smaller
   than that is noise.

All of these come from one deterministic script (saved run files and city.sqlite only, no model, no network):

    .venv/bin/python agent/summarize_runs.py runs/practice15 --ref 2026-12-11_whole-trip-check --csv runs/practice15/suggestions.csv

The outcome score gain is the mean change over every score the evidence map links to the person's outcome,
counted in the direction the map says is better. It is a blunt measure: a suggestion that lifts one linked
score a lot (water +0.5 for an awe walk by the river) and lowers several others a little scores near zero.

**Note, 12 Dec 2026: the outcome score gain is dropped** from `summarize_runs.py`, its page and CSV. It added
up changes in different units (0.1 of noise is about 2.5 dB, 0.1 of canopy 6 points of cover), one big gain
and several small losses netted to about zero, and it barely separated the batches (+0.006 to +0.018 in every
cell). The results below that quote it are kept as they were. In its place, no score changes are added up or
averaged across scores: **primary score moved the right way** (one score per outcome, from the strongest
evidence link, better by at least 0.05), **trade-offs** (another outcome score with a direction, or traffic
safety for everyone, worse by at least 0.05), and each outcome score's change on its own in the Person by
person tab. "Cited score change, mean" and the measures built on it went for the same reason; "quoted numbers
within 0.02 of measured" stays. Rules in `docs/ASSUMPTIONS.md` ("How results are measured").

With 15 people and one run each, only large differences mean anything, and no significance test will
rescue a small one.

## Predictions

### Without layers
- Stops shift to well-known places: over half of stops at the big ones above, against 2 of 30 (7%) in the full batch.
- A fifth to a third of named stops are not matched to a known place (wrong or rough coordinates).
- The outcome-linked score gain is about half the full agent's, with more spread; some suggestions make it worse.
- Rules still hold (budget, fixed times enforced): above 90%, like the full agent.
- 30–40% cheaper per run.

### Without research
- Suggestions about as similar to the full batch as two full runs are to each other: the evidence tools
  mostly justify choices made from scores and places, not steer them.
- 10–30% of citations wrong or not found by Crossref; the well-known ones (awe walks, attention
  restoration) found.
- Slightly cheaper (10–20%).

### Without routing
- A third or more of suggestions break the budget or a fixed time, mostly by a few minutes.
- Some transit changes cannot be built (stop names that don't match the timetable) and are refused at
  least once before a valid answer.
- Outcome-linked score gains lower than the full agent's but higher than without layers (it can still
  score and find places, just not time a route).
- The cheapest of the three single ablations, and the messages read just as well, which is the risk.

### No tools
- The worst on every rule measure: about half of suggestions over budget or late, and the most stops not
  matched to a place.
- Suggestions converge on a few stock ideas (walk by the river, get off a stop early, sit in a park),
  similar across people with different outcomes.
- The cheapest by far (a few cents per run), and the messages still sound convincing.

## Only one group (written 12 Dec, before the runs)

The opposite of the ablations above: the core tools (get_profile, final_answer) plus one group, and the
sun_and_time tool in each, so that with the batches above every combination of the three main groups is run
(sun_and_time on in all but no tools; `only-sun-and-time` is the all-off cell with it on).
`run.py --only routing,sun_and_time` etc., batches `2026-12-12_only-*`.

### Only routing
- Budget and fixed times near 100% (the checks are enforced again: it can time routes).
- Stops few, named from memory as without layers: several not found or off the route.
- No quoted score numbers it can check; quoted numbers, if any, mostly wrong.
- Citations from memory, the same famous-and-older skew as without research.
- Cost between no tools and without research (~$0.06–0.09 a run).

### Only layers
- Like without routing on rules: budget mostly kept, a few over by minutes.
- Stops real and on the route (find_places), as without routing.
- Quoted numbers right for the usual route, guessed for the suggestion: well under half match.
- Citations from memory.

### Only research
- Rules like no tools (about half break budget or fixed times), stops like no tools.
- Citations recent, varied and fitting the outcome like the full agent: the research tools' effect on
  citations doesn't depend on the other tools.

### Only sun and time
- Indistinguishable from no tools on every measure (the tool only gives sunrise, sunset and trip times).

### The grid
- Routing alone fixes time; layers alone fix stops; quoted numbers need routing and layers together
  (an interaction); citations depend on research alone.

## Results

Numbers from `agent/summarize_runs.py`, against `2026-12-11_whole-trip-check`. For scale, two full batches
differed by: 73–87% same trips, 66–81% shared streets, 32–38% of same trips with a stop in common.

### Without layers (`2026-12-11_without-layers`, 11 Dec, $1.61)

Reports rebuilt the same day with `agent/rereport.py` after the stop check was fixed (stops named from memory
are now looked up by name; the first version took any place within 60 m, e.g. a real estate office for
"Weeks Footbridge"). The agent's runs were not repeated.

| Prediction | Result | Verdict |
|---|---|---|
| Over half of stops at the big well-known places (full: 2/30) | 7/27 | Wrong: more than the full agent, but a quarter, not half |
| A fifth to a third of named stops not matched | 12/27 in our places, 10/27 real but only in OSM (Harvard Yard, Weeks Footbridge), 5/27 not found (descriptions like "Broadway near Third St", and Crema Cafe, which closed in 2018) | Roughly right: 5/27 not found; but most of the rest are real places we don't list |
| (not predicted) | Its point for a named place is off by 18 m (median), worst 838 m (MIT Museum) | |
| (not predicted) | Stops on the route and open: 13/20 suggestions, against 21/21 for the full agent. Five name a place the route doesn't pass (wrong coordinates, up to 290 m), one is a cemetery after closing | |
| Outcome score gain about half the full agent's | +0.006 against +0.013; but 67% of suggestions improve them against 55% | Within the noise: no clear loss |
| Rules still hold above 90% | Budget 100%, fixed times 100% | Right |
| 30–40% cheaper | Median $0.088 against $0.164 (46% cheaper); 12 tool calls against 22 | Right, a bit more |
| (not predicted) | 60% same trips, 45% shared streets, 0/20 same trips with a stop in common | A different agent, beyond run-to-run noise |

### Without research (`2026-12-11_without-research`, 11 Dec, $2.52)

| Prediction | Result | Verdict |
|---|---|---|
| Suggestions about as similar to the full batch as two full runs are | 73% same trips, 78% shared streets, 42% of same trips with a stop in common (full reruns: 73–87%, 66–81%, 32–38%) | Right: within run-to-run noise |
| 10–30% of citations wrong or not found | All 39 citations (28 distinct papers) are real and correctly cited; 3 (8%) carry a wrong DOI that resolves to an unrelated paper in the same journal (e.g. a pesticide study for Zuurbier et al. 2010); Crossref's title search finds the right paper for all 3 | Wrong: no invented papers; the errors are DOIs, not studies |
| Slightly cheaper (10–20%) | Median $0.158 against $0.164; 24 tool calls against 22 | Wrong: about the same cost |
| (not predicted) | 1.6 evidence items per suggestion against 2.8; rules, places and scores like the full agent (budget and fixed times 100%, stops on route and open 20/20, outcome score gain +0.013 against +0.013) | |

Reading: the evidence tools don't change what the agent suggests here, only what it cites, and from memory it
cites fewer, well-known studies, correctly except for some DOIs. Caveat: these are famous papers in a field
the model knows well; the evidence tools also carry the reviewers' verdicts and strength ratings, which
memory doesn't.

### Without routing (`2026-12-11_without-routing`, 11 Dec, $2.01)

The agent describes each route (walk or transit, `via` points, stops, board and alight stops); final_answer
builds it with the same router after it is submitted, from the trip's own start and end. Budget, fixed times
and places are measured on that route but not enforced.

| Prediction | Result | Verdict |
|---|---|---|
| A third or more break the budget or a fixed time, mostly by a few minutes | 3/22 (14%) over budget, by +0.6, +4.0 and +4.6 min (all three people have 10 min); fixed times 22/22 kept; 1/20 with a stop off the route (101 m and 145 m) | Direction right, size wrong: about half what I predicted |
| Some transit changes can't be built and are refused | All 6 transit suggestions built first time. The 5 refusals (in 2 runs) were all "that is the same route as now": `via` points the router walks the usual way anyway | Wrong: the refusals came from walk routes |
| Outcome score gains below the full agent's, above without layers | +0.007 against +0.013 (full) and +0.006 (without layers); 67% of suggestions improving | Below the full agent: right; above without layers: only just |
| Cheapest of the three single ablations | Median $0.137, 6 steps, 15 tool calls (full: $0.164, 9, 22); without layers was cheaper ($0.088) | Wrong: cheaper than full, but not the cheapest |
| Messages read just as well | Not judged yet (read the review pages) | – |
| (not predicted) | Score numbers quoted: 4/19 within 0.02 of what was measured (full agent 46/50). The usual route's number is right every time (scored with the layers); the suggested route's number is a guess, mostly too high: water 0.77 against 0.16 measured, green 0.33 against 0.17, water 0.59 against 0.40; once too low (water 0.28 against 0.50) | The largest effect of this ablation |
| (not predicted) | Suggestions citing scores at all: 55% against 96%. Same trips 73%, shared streets 48%, a stop in common 26% (full reruns: 66–81% streets, 32–38% stops) | Routes differ more than run-to-run noise |

Reading: without routing the agent still picks sensible trips and places (its stops are all in our places and
nearly all on the route), and mostly stays within budget, but it can no longer check what it claims about the
route it suggests: three in four of its numbers for that route are wrong, typically overstating the benefit.
The message reads as confident as the full agent's, which is the risk.

### No tools (`2026-12-11_no-tools`, 11 Dec, $0.63)

`--without routing,layers,research,sun_and_time`: only get_profile and final_answer. As without routing,
final_answer builds each described route after it is submitted; the checks are measured, not enforced.
Citations checked with Crossref (two rate-limited lookups redone one run at a time; the checker now also
accepts a citation that leaves out the paper's subtitle, which changed no verdict in the without-research runs).

| Prediction | Result | Verdict |
|---|---|---|
| Worst on every rule measure: about half over budget or late | 13/22 (59%) within budget, 15/22 (68%) fixed times kept: 13 of 22 suggestions break at least one. Worst +22.8 min over a 10 min budget (person 400: +32.8 and +28.9); 9604 also +25.7 and +24.3 on a 10 min budget. Late arrivals by 1 to 27 min | Right |
| The most stops not matched to a place | 18/31 in our places, 4 only in OpenStreetMap, 9 not found by name (descriptions such as "Charles River path at Memorial Drive (near Pacific St)"); 6 named stops over 100 m from the place named; 4/22 suggestions with a stop 275–436 m off the route (Longfellow House, Raymond Park, Riverside Press Park) | Right (most not found; without layers had more OpenStreetMap-only) |
| Suggestions converge on a few stock ideas | 10/31 stops at well-known places (full agent 2/30); the river in 6/22 suggestions (full 2/25); 19/22 plain walks, 3 subway, no bus. Against the full agent's routes: 18% shared streets, a stop in common in 2/21 same trips | Right |
| The cheapest by far | $0.045 per run, 2 steps, $0.63 for all 15 | Right |
| The messages still sound convincing | Not judged yet (review pages) | – |
| (not predicted) Citations | 39 citations, 24 papers, all real: 35 confirmed by Crossref; 3 wrong DOIs (Wood et al. 2010, Zuurbier et al. 2010, Ryan et al. 2010) and one year off by one (Chalfin et al., online 2021, cited as 2022). Same pattern as without research: median year 2011, median 380 Crossref citations (collection: 2017, 145), one paper cited for 6 people, 54% of collection papers fitting the person's outcome | Memory citations are real but famous and less fitting, with or without the other tools |
| (not predicted) Outcome scores | +0.009 mean, 53% improving: no worse than the single ablations (+0.006 to +0.013) | Outcome scores barely tell the batches apart |

Across the four ablations: routing keeps the agent honest about time and about the numbers it quotes; the data
layers keep stops real, located and on the route; the research tools keep citations recent, varied and fitted
to the person (without them they are still real). The outcome-score measure moves little in any of them, so
it is not the measure to lead with.

### Only one group (`2026-12-12_only-*`, 12 Dec, $5.13 for the four)

Citations from memory checked with Crossref one run at a time. All are real works; the misses are wrong DOIs
(Zuurbier 2010, Puetz 2008, Ryan 2010, Rudd 2012, Creswell 2005) and two works Crossref doesn't list (the
2008 Five Ways to Wellbeing report, Jacobs 1961).

| Prediction | Result | Verdict |
|---|---|---|
| Only routing: budget and fixed times near 100% | 23/23 and 23/23 (100%), worst −0.5 min under budget | Right |
| Only routing: stops from memory, several not found or off the route | 12/28 in our places, 8 OpenStreetMap only, 8 not found ("Residential block on your side street (waypoint)"); 18/23 on route and open; the MIT Museum at its old address again (1,219 m off) | Right |
| Only routing: no checkable score numbers | No suggestion quotes scores | Right |
| Only routing: memory citations skew famous and older | median 2012, 515 Crossref citations, 62% fitting the outcome | Right |
| Only routing: ~$0.06–0.09 a run | $0.076 | Right |
| Only layers: budget mostly kept, a few over | 21/24 (88%), worst +7.5 min | Right |
| Only layers: stops real and on the route | 29/29 in our places, 20/21 on route and open | Right |
| Only layers: quoted numbers under half right | 4/19, the same as without routing | Right |
| Only research: rules like no tools | 73% within budget, 86% fixed times (no tools 59%, 68%), worst +11.8 min | Partly: better than no tools, far from the 100% of any run with routing |
| Only research: stops like no tools | 15/30 in our places, 10 not found, 14/30 at well-known places (the most of any batch) | Right |
| Only research: citations like the full agent | median 2018, 120 Crossref citations, top 3 papers 22%, 93% fitting the outcome (full: 2018, 166, 21%, 94%) | Right: research alone gives the full agent's citations |
| Only sun and time: like no tools | 77% within budget, 86% fixed times (no tools 59%, 68%); stops, citations and cost alike. Dark minutes +28.5, nearly all one suggestion (walk to a 9 pm class instead of driving) | Mostly right; the rules gap is ~4 suggestions, within noise at this size |

The grid (Tool grid tab on compare.html) shows the main effects cleanly:

- **Routing** decides time: every combination with routing keeps 100% within budget and fixed times; every
  one without it misses (59–88%).
- **Layers** decide stops: every combination with layers has all stops in our places; without, 40–60%.
- **Quoted numbers** need routing and layers together (46/50 and 38/40 with both; 4/19 with layers only;
  none quoted without layers): the one clear interaction.
- **Research** decides citations: with it, recent, varied and fitting (median year 2018, 93–94% fitting);
  without it, older, famous and repeated, whatever else is on.
- Outcome score change stays within +0.009 to +0.018 in every cell.
