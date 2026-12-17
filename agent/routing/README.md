# agent/routing

Walking, cycling and transit routes for the detour agent, on the road-score segments, so every walk can be scored.
Points are `(lat, lon)`, times are minutes after midnight.

```python
from agent.routing import walk, transit_options, stops_near, baseline, score_route, compare, sun_times, RouteStore

store = RouteStore()
r = walk((42.3734, -71.1190), (42.3842, -71.1492), depart_min=600, prefer={"green": 2}, avoid={"noise": 0.2})
calm = walk((42.3734, -71.1190), (42.3842, -71.1492), depart_min=600, prefer={"people": -1}, avoid_above={"people": 0.8})
store.add(r)                                   # -> "r1"
opts = transit_options(home, work, 420, alight_stop="Central", modes=["subway"])
score_route(r, ["green", "lighting"], depart_min=21 * 60)
compare(store.get("r1"), opts[0], ["green", "canopy"])
```

| Call | What |
| --- | --- |
| `walk(from_pt, to_pt, via=(), prefer=None, avoid=None, period=None, depart_min=None, speed_kmh=4.8, avoid_above=None)` | Shortest walk, one leg per stretch between via points (in order). Built on `edge_cost(prefer, avoid, period, avoid_above)`. `prefer={score: weight}`: cost per edge `len × (1 + Σ weight × badness)`, badness `1 − v`; a negative weight means "prefer low v" (badness `v`): `{"people": -1}` favours fewer people, `{"people": 1}` busier streets. No score has a better end; the sign picks one. `avoid={score: threshold}`: segments with v below it cost 10×; `avoid_above={score: threshold}`: segments with v above it cost 10× (e.g. `{"people": 0.8}` to keep off very busy segments). Unknown v counts as 0.5 for prefer and is never avoided. `period`: a period id or minutes; default the departure time, else midday |
| `bike(from_pt, to_pt, via=(), prefer=None, avoid=None, period=None, depart_min=None, avoid_above=None)` | Cycling route on the walking graph, options as `walk`. 14 km/h plus 2 min once per trip for unlocking and parking (`BIKE_FIXED_MIN`, in the first leg's `wait_min`). `bike_factor` multiplies the cost of footpaths and pedestrian streets (×3, unless OSM allows bikes) and of steps and paths closed to bikes (×50). See Cycling |
| `transit_options(from_pt, to_pt, depart_min, board_stop=None, alight_stop=None, modes=None, max_options=5, access_m=1500)` | Distinct options (one per line combination), best first, from stops within `access_m` crow-fly. `board_stop`/`alight_stop`: stop id, parent station id (`place-cntsq`) or exact stop name (`"Central"`), any distance away. `modes`: `subway`, `bus`, `commuter rail` |
| `stops_near(pt, radius_m=800)` | Stops with id, name, station, modes, routes, crow-fly `dist_m` |
| `baseline(trip)` | The person's current trip rebuilt, from a `sample_journeys_r5.csv` row or a profile trip (`from_pt`, `to_pt`, `depart`, `mode`, `how`). `args.match` says whether the transit option is on the same lines as eval40 |
| `score_route(route, score_ids=None, depart_min=None, date="2030-09-25", stops=None, con=None)` | Per score: `mean` weighted by **minutes**, and `unknown_share` (share of those minutes with no data). A walking segment counts its metres / 4.8 km/h, a cycling one / 14 km/h (so without stops this is the old length-weighted mean); each leg uses the period of its middle minute. `stops` (as in final_answer: `{"place_id", "minutes"}` or `{"name", "pt", "minutes"}`) each count their minutes at the mean v of the segments within 40 m of the place's point or entrances (else the nearest segment), in the period of the minute the stop starts; later legs move on by the stop's minutes. With stops, each score also has `stop_min` (stop minutes counted). `applies: dark` scores (lighting) count only legs and stops whose minute is after sunset or before sunrise, else `"not applicable (daylight)"`. Example: 5 min walking at green 0.2 + 3 min stopped at 0.8 → (5 × 0.2 + 3 × 0.8) / 8 = 0.425; on a 20 min walk 0.278 |
| `compare(a, b, score_ids, date="2030-09-25", stops=None, con=None)` | Scores only: `{"scores": {id: {a, b, diff}}}`, `diff` = b − a. `stops` are on b (the candidate), counted as in `score_route`; then each score also has `stop_min`. Minutes and metres come from the routes themselves |
| `sun_times(date, lat, lon)` | Sunrise and sunset by the NOAA solar calculator formulas, Eastern time with US DST (by date) |
| `Route`, `RouteStore` | `Route`: `kind` (walk, bike, transit; car only from `baseline`), `legs`, `minutes`, `metres`, `depart_min`, `arrive_min`, `args` (how it was made), `id`. A leg has `mode, minutes, metres, seg_ids, seg_m` (metres on each segment, partial at the ends), `coords` (lat/lon, simplified to 1.5 m), `route_name, board_stop(_id), alight_stop(_id), depart_min, arrive_min, wait_min` and for rides `timetable`. `RouteStore.add/get/all/to_json` |

Run the checks: `.venv/bin/python -m agent.routing.selftest`.

## How it works

**Walking graph** (`graph.py`). The 20,720 segments of `data/out/scores/segments.geojson`: ends within 2 m
become one node; a node within 2 m of the inside of another segment splits it there (the id stays on both
pieces); a dangling end gets a connector (≤ 15 m) to the nearest other segment that doesn't share a node with
its own. OpenStreetMap's 14,510 crossing ways (`footway=crossing`) are read from `data/raw/osm/cambridge.osm.pbf`
and each one whose ends lie within 15 m of two different segments becomes a connector (2,698 do): the city's
sidewalk layer leaves out some crosswalks, e.g. Main St at Kendall. Points join the largest component at the nearest segment, projected onto it (the partial lengths
count). Dijkstra is scipy's. Cached in `data/out/routing/walk_graph.pkl`, rebuilt when the segments file
or the OSM extract changes (a few seconds).

| | |
| --- | --- |
| Ends snapped only | 3,609 components |
| + 2,610 mid-segment splits, 94 near-end connectors, 3,313 dangling-end connectors (682 from OSM paths, 2,631 from sidewalk ends; median 7 m) | 140 components; the largest holds 97.5% of the 618 km |
| + 2,698 OSM crossings | 132 components; the largest holds 97.7% |
| Not in the largest component | 1,601 segments, unreachable for routing |
| Dropped edges | 1,699 loops and parallel edges, almost all segments under 2 m that collapse into one node (5.8 km in all) |

Without connectors the largest component holds 88% of the length; with 8 m, 95%.

**Cycling** (`routes.py`, `bike`). The walking graph again, at bike speed: a sidewalk stands for its street, so every
ride can be scored and can favour a score like a walk. It answers "along which streets", not turn by turn: the graph
knows no one-way streets, bike lanes or traffic stress. R5 was tried and left out (12 Dec 2026): kept to traffic stress
3 or below it walks the bike along stretches of most trips (median 1.62 × Google's minutes at 16.2 km/h), because it doesn't read the OSM tags
of most of Cambridge's separated lanes and rates those streets level 4; and it can't route by our scores.

**Transit** (`routes.py`). The candidates come from `synth/route.py`'s `Transit` (imported as is): its weekday
patterns (one representative stop sequence per route and direction), the rule that a ride stays inside
Cambridge, stops within 900 m crow-fly (1,500 m in `transit_options`, and for a usual trip whose lines aren't found within 900 m), at most one transfer (stops within 250 m), and its generalised cost
(street walk ≈ crow × 1.3, half the headway ≤ 10 min waiting, 25 km/h rapid transit and 13 km/h bus, 5 min per
transfer). The best ride per line combination is kept. Each one is then built for the given departure: walking
legs on the walking graph, and **wait and ride minutes from the timetable** (`gtfs_20261104_cambridge.zip`, Wed
4 Nov 2026): the first trip of that route and direction leaving the stop after you get there that also stops
where you get off (`timetable: false` on a leg means none was found and the pattern averages were used). The
3 × `max_options` cheapest are built. **Departure window**, as in R5 and eval40: a rider may leave up to 10 min
after the asked time (`WINDOW_MIN`); each option leaves at the minute in that window that makes its trip shortest
(the earliest of equals), and its `depart_min` is that minute (`args.asked_depart_min` keeps the asked one). The
options are then sorted by arrival (+5 min per transfer), and an option that is a better
one plus a feeder ride saving under 2 min of walking is dropped.

**Scores** (`score.py`) are read straight from `data/out/scores/<id>.json` into per-segment arrays (cached per
process); `null` or missing values are unknown.

**Stops** (`places.py`). `locate` finds a stop's place (by id, or by name near the given point: our places, then
OpenStreetMap names, else the point itself), its distance from the route's walking or cycling legs and where along them it
is reached. `score_route` and the answer checks (`agent/checks.py`, `reach_places`) both use it. Without `con`,
`score_route` opens `data/out/city.sqlite` itself. A stop of some minutes on a cycling leg has `lock_min` (1): the answer
checks add it to the trip's time.

## Accuracy (selftest, against eval40's R5 routes)

The agent's profiles are routed with this router (`agent/build_profiles.py`), so the day and the agent's
routes agree; the comparison with R5 is a sanity check.

- **Walking, all 71 walk trips of the 40 people**: minutes ours − R5 median +0.3, mean +0.4, mean |diff| 0.7
  (ours/R5 median 1.014; metres 1.037). Before the OSM crossings: +0.5, +1.2, 1.4.
- **Transit, 14 trips**: same lines as eval40 in 13. Minutes ours − R5 median −1.0, mean |diff| 1.5 (before the
  departure window and crossings: +5.4, 5.6). The exception, 23327 seq 0: R5 boards the Red Line at Davis, in
  Somerville, which our rule (rides inside Cambridge) doesn't allow; ours takes bus 77 to Porter, then the Red
  Line (35.5 min, R5 37.0).

- **Cycling, 13 trips, riding minutes against Google's cached routes**: ours/Google median 1.03 (0.70–1.18), metres 0.89.
  Ours are more direct, often on other streets.

## Caveats

- Bike routes may go the wrong way down a one-way street or along a sidewalk-only path, and say nothing about safety.
  The scores describe the sidewalk; a cyclist on the road meets more noise and traffic air.
- Stops join the walking network at their coordinates; underground stations have one point, so the walk
  ignores which entrance is nearer.
- Some cut-through paths R5 uses are not in the segments (e.g. person 145's walk to Porter: 970 m vs R5's 843 m).
- Transit legs have no segment scores (only walking and cycling legs are scored). The ride geometry is the pattern's shape.
- Only the representative pattern per route and direction is searched; branches and short-turns are found only if
  the timetable trip also serves both stops.
- Times past midnight are not wrapped; the day is one weekday.
- Period of a leg = period of its middle minute; dark = middle minute outside sunrise–sunset at the leg's start.
- A stop's score is that of the streets around the place (within 40 m), not of the place itself: a bench deep
  inside a large park gets the paths near its point or entrances. A stop whose nearby segments all lack data
  counts as unknown for its minutes.
