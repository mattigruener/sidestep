# Detour agent: PRD and design (v0, 6 Dec 2026)

## 1. Goal

Pass in one eval40 person and get back one to three small changes to their day's trips that
serve their personal outcome, with the agent's reasons, plus a full log and trace of what it did.
It is a benchmark system, not a product. Evaluation comes later; this version only has to run
end to end, be easy to inspect, and be easy to take tools away from (ablation).

## 2. Decisions so far

| Topic | Decision |
| --- | --- |
| What may change | Walking legs (route, via points, a stop on the way) and transit legs: another stop to board or get off at (e.g. one stop early), bus instead of train or the reverse, walking instead of a short ride. On a trip recorded as bike, also the bike route. No other new modes (no car; no bike for someone who doesn't cycle that day) |
| Detour budget | From the person's profile (`detour_budget_min`, default 10 extra minutes per trip, compared with their current trip). Fixed appointments and work start times stay fixed: a detour may mean leaving earlier, not arriving later |
| Number of suggestions | One to three for the day, at most one per trip. Set in the agent's instructions (`agent/prompts/`), not in code |
| Scope | One weekday: the person's one day of trips as eval40 has it. No memory across days |
| Evaluation | Not now. But every run logs every candidate the agent looked at, so search quality can be scored later |
| Ablation | Every tool except the core (profile, routing, final answer) can be switched off by config, without code changes |
| Stack | Python, smolagents (`ToolCallingAgent`), Claude through the Anthropic API (via LiteLLM). Model set in the config |
| Data access | One SQLite file holds places, road scores and research evidence. The agent reaches it only through tools |

## 3. Layout

```
agent/
  PRD.md                 this file
  citydb/                builds data/out/city.sqlite (places, segments, scores, evidence)
  routing/               walking graph on the score segments; transit options; route store
  tools/                 one smolagents Tool per file, thin wrappers over citydb/ and routing/
  prompts/system.md      the agent's instructions (number of suggestions, style, rules)
  profiles/<pid>.json    the 40 inputs (committed); built by agent/build_profiles.py
  configs/default.json   model, tools on, limits
  run.py                 CLI: one person in, one run folder out
runs/<date>_<time>_<pid>_<config>/      (gitignored)
```

## 4. Inputs: the profile

`agent/profiles/<pid>.json`, built from `data/out/eval40/people.json`, `data/out/synth/sample_journeys_r5.csv`,
`data/out/eval40/sample_routes_r5_fixed.geojson` and `eval40/scenarios40.json`:

```json
{
  "pid": 4561, "name": "...", "age_band": "...", "kids": "...", "vehicles": "...",
  "home": {"lat": ..., "lon": ..., "hood": "..."}, "work": {...},
  "outcome": {"id": "O01", "area": "Physical", "outcome": "...", "subgoal": "...", "scenario": "..."},
  "detour_budget_min": 10,
  "fixed": ["work start 07:31 (trip 0)", "work end 16:35 (trip 1)"],  // readable list of what can't move
  "date": "2030-09-25", "weekday": "Wednesday",       // the autumn equilux; weekday used for sun/daylight; overridable
  "trips": [ {"seq": 0, "from": "home", "to": "work", "purpose": "work", "depart": "07:00", "arrive": "07:31",
              "minutes": 31.0, "mode": "transit", "how": "walk > subway Red Line > walk",
              "from_pt": [lat, lon], "to_pt": [lat, lon], "km": 3.9,
              "limits": {"arrive_by": "07:31", "next_depart": "16:35"},   // what the answer checks enforce
              "legs": [{"mode": "walk", "minutes": 10.7, "metres": 843}, {"mode": "subway", "route": "Red Line", "board": "...", "alight": "...", ...}]} ]
}
```

As built: `fixed` and `limits` come from trip purposes, not from parsing the fit/edits text: arriving at
work, a health visit, a drop-off, an evening activity or a meal out is `arrive_by` (its recorded arrival);
leaving one of those is `depart_not_before`; every trip but the last has `next_depart`. A few scenario
notes are added to `fixed` by hand (`EXTRA_FIXED` in `build_profiles.py`). The outcome block also carries
`fit` and `edits`. Leg `board`/`alight` are the nearest GTFS stop (within 400 m) to the leg's ends, as the
routes geojson has no stop names. Bike trips (13 of 104) are routed with our router and get a
`note`; what may change on them depends on the setup, and the prompt says it. Car trips (6) keep the diary's times; their
`note` says only walking or transit can be suggested.

Anything personal the agent may use is in here; changing the budget or the date is an edit to this file.

## 5. Data layers (city.sqlite)

Built by `agent/citydb/build.py` from committed outputs (`data/out/scores/`) and raw data. Not
committed itself (rebuildable); the places it extracts are also written to `data/out/places/places.geojson`
(committed, small) so others can rebuild without the raw downloads.

| Table | What |
| --- | --- |
| `segments` | id, src, kind, len_m, midpoint lon/lat, coords (JSON), plus an R*Tree `segments_rtree` on the bounding box |
| `scores_meta` | one row per score: the `scores_meta.json` entry as JSON plus id, label, kind, unit, high_means (what 1 means, not which end is better), applies |
| `segment_scores` | seg_id, score_id, period (`all` for static, else the period id), v, raw |
| `periods` | id, label, start hour, end hour |
| `places` | id, name, category, subcategory, lon, lat, source, source_id, opening_hours, hours_source (`osm`, `city`, `rule`, `assumed`), attrs (JSON), seg_id (nearest segment), seg_dist_m; R*Tree `places_rtree` |
| `place_entrances` | place_id, lon, lat, seg_id: for parks and other areas (route to an entrance, not the middle) |
| `categories` | category, subcategory, label, description (the list the evidence and the agent use) |
| `outcomes` | the 41 outcomes from `docs/sweep/data.json` |
| `papers` | key, doi, title, authors, year, venue, abstract |
| `evidence_links` | id, paper key, outcome ids, feature, group, effect, dose, small_dose, design, n, effect_size, strength, note |
| `link_outcomes` | link id, outcome id |
| `paper_reviews` | paper key, reviewer, verdict, note, outcomes (from `docs/sweep/notes-*.json`) |
| `feature_map` | evidence group or feature → score ids and place categories (hand-made, small, committed as CSV) |

The wellbeing study results go in here too once we know their shape (open question).

Place categories (first cut): rest (bench, picnic table, shelter), water (drinking fountain), toilets,
park, playground, garden, waterfront, viewpoint, nature (wetland, woods), food (cafe, bakery, restaurant,
ice cream), groceries, culture (library, museum, gallery, artwork, mural, public bookcase, theatre,
historic), social (community centre, place of worship, pub), exercise (gym, sports field, track,
fitness station), health (pharmacy, clinic), errands (post office, bank), transit (station, stop, Bluebikes).

## 6. Routing

`agent/routing/`:

- **Walking graph**: the score segments (`data/out/scores/segments.geojson`), joined where their ends meet
  (within ~2 m), plus short connectors where a path ends near a sidewalk. Edges carry segment ids, so every
  walking route is a list of segment ids and can be scored exactly.
- `walk(from_pt, to_pt, via=[], prefer={score_id: weight}, avoid={score_id: threshold},
  avoid_above={score_id: threshold}, period=None)`: shortest path, or shortest by a weighted cost
  `len × (1 + Σ weight × badness)` when `prefer` is given, badness `1 − v` for a positive weight and `v` for a
  negative one. No score has a better end: `{"people": -1}` favours streets with fewer people, `{"people": 1}`
  busier ones. `avoid` costs segments with v below the threshold 10×, `avoid_above` those with v above it
  (e.g. `{"people": 0.8}` to keep off very busy segments). Unknown v counts as 0.5 and is never avoided.
  Via points are visited in order.
- `transit_options(from_pt, to_pt, depart, board_stop=None, alight_stop=None, modes=None, max_options=5, access_m=1500)`:
  built on `synth/route.py`'s pattern router (weekday GTFS, buses included, at most one transfer); walking
  legs routed on the walking graph.
- **Route store**: every route made in a run gets an id (`r1`, `r2`, ...) and is kept with its legs,
  segment ids, minutes, metres and the arguments that made it. Tools pass route ids, not geometry.
  The store is the candidate log.
- `score_route(route, scores, depart_min, stops=None)`: per score the mean weighted by **minutes** and
  `unknown_share` (share of those minutes with no data). Walking counts each segment's metres at walking
  speed (so without stops it equals the length-weighted mean); each optional stop (`{"place_id", "minutes"}`
  as in `final_answer`) counts its minutes at the mean of the segments within 40 m of the place, and then
  `stop_min` says how many stop minutes were counted. Time-of-day scores use the period of each leg's (or
  stop's) minute; `applies: dark` scores count only after sunset. `compare(a, b, scores, stops=None)` gives
  both means and the difference b − a, with the stops on b.

## 7. Tools

Core (always on): `get_profile`, `walk_route`, `transit_route`, `final_answer`. `bike_route` only for people with a
trip recorded as bike (12 Dec 2026).
Optional (ablation): `list_scores`, `score_route`, `compare_routes`, `segment_scores_near`,
`find_places`, `places_along_route`, `search_evidence`, `evidence_for_outcome`, `sun_and_time`.

- Each tool is one file in `agent/tools/`, a smolagents `Tool` subclass with a clear description and
  typed inputs, returning compact JSON text (lists capped, numbers rounded).
- `agent/tools/__init__.py` has `REGISTRY = {name: ToolClass}` and `build_tools(names, ctx)`; `ctx` holds
  the run's database connection, route store, profile and logger.
- `final_answer` takes the suggestions once and ends the run (smolagents ends a run on a tool called
  `final_answer`; this replaces `submit_suggestions`). Since 12 Dec 2026 it checks nothing and returns only
  "Submitted.": the answer's shape is a strict JSON schema per setup, sent with `strict: true`
  (`agent/model.py`), and the only answer ever sent back is a wrongly shaped one (`format_check`, a
  `final_answer_check`). After the run `agent/checks.py measure` records each suggestion that can't be used
  as failed, with its reason (route not built, unknown id, route for another trip, part of the trip only, the
  usual route, a second one for a trip, past 1 to N, cycling on a trip not recorded as bike, leaving the bike where a
  later bike trip needs it), and measures the others: extra minutes from the store
  against the budget, the trip's `limits`, stops, evidence ids.

## 8. Output and logging

`runs/<date>_<time>_<pid>_<config>/`:

| File | What |
| --- | --- |
| `input.json` | the profile, the config, git commit, model, tool list, baseline route ids, the rendered system prompt and task |
| `trace.jsonl` | one line per agent step: model input messages (first step in full, later as deltas), model output, tool calls with arguments, observations, token counts, time |
| `tool_calls.jsonl` | every tool call made: name, arguments, full result, duration, error |
| `routes.json` | the route store: every candidate route with its legs, segments and scores |
| `result.json` | the submitted suggestions (schema below) and run stats (steps, tokens, cost, time) |
| `result.md` | the same, readable |

Suggestion schema:

```json
{"suggestions": [{"trip_seq": 1, "route_id": "r7", "baseline_route_id": "r1", "change": "Get off at Porter
  and walk through ...", "extra_min": 6.5, "why": "...", "evidence": ["envi-00"], "scores": {"green": [0.21, 0.58]},
  "when": "after work, 4:35 pm", "caveats": "..."}],
 "failed_suggestions": [{"index": 1, "trip_seq": 2, "kind": "same_as_usual", "reason": "...", "suggestion": {...}}],
 "considered": "short note on what else was tried and why not"}
```

The agent gives `scores` as `[{"score", "baseline", "new"}]` (strict schemas allow no free-form keys); they are
stored as above. After the run, `measure` fills in `baseline_route_id`, `extra_min` (computed from the store),
`depart` and `arrive` for each usable suggestion; the rest go to `failed_suggestions`.
`trace.jsonl` is written by a smolagents step callback; `tool_calls.jsonl` by the tools themselves
(`CityTool` in `agent/tools/__init__.py`), so it does not depend on smolagents' memory.

## 9. Config

```json
{"name": "default", "model": "anthropic/claude-sonnet-5-5",
 "model_kwargs": {"max_tokens": 16000, "reasoning_effort": "high",
                  "cache_control_injection_points": [{"location": "message", "role": "system"}, {"location": "message", "index": -1}]},
 "max_steps": 40,
 "tools": ["get_profile", "walk_route", "transit_route", "bike_route", "final_answer", "list_scores", "score_route",
           "compare_routes", "segment_scores_near", "find_places", "places_along_route",
           "search_evidence", "evidence_for_outcome", "sun_and_time"],
 "prompt": "system.md", "min_suggestions": 1, "max_suggestions": 3}
```

`model_kwargs` go to LiteLLM as they are. No `temperature`: Claude Sonnet 5.5 rejects non-default
sampling parameters; thinking depth is set with `reasoning_effort` (LiteLLM turns it into adaptive
thinking plus `output_config.effort`). The cache points put a prompt-cache breakpoint on the system
prompt and on the last message, so each step re-reads the history from cache. `run.py` also passes
`tool_choice=None` (Claude chooses), because smolagents' default `required` becomes a forced tool
choice, which Sonnet 5.5 rejects.

`run.py --person 4561 [--config default] [--without find_places,search_evidence] [--model ...] [--max-steps N] [--dry-run]`.

## 10. Open questions

- The wellbeing study results: what they are and how they should be stored and offered to the agent.
- The 10-minute budget and one-to-three suggestions are placeholders.
- Places' opening hours: OSM has them for few places; the rest are rules (parks) or assumed by category.
- Evaluation: later.
