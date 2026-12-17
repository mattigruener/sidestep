---
id: lighting
summary: How much of each sidewalk segment is within reach of a street or park light. Stored once, counted only between sunset and sunrise. A coverage model from the city's light inventories, not measured brightness.
---

## What it measures

Whether the sidewalk is lit after dark: the share of each ~50 m segment's length that lies within
reach of a street light, a park light or a light the city lists as not its own. The score is that
share as 0–1: **1 = the whole segment is within reach of a light**, **0 = none of it is**. `raw` is
the same number in per cent.

Light coverage doesn't change through the day, so the score is stored once (`kind: static`) with
`applies: dark`: the agent's route scorer only counts it between sunset and sunrise, from the trip's
date and time. In Cambridge that means after about 8 pm in May and after about 4:15 pm in December;
a 7 pm walk counts lighting in winter and ignores it in summer.

It serves the outcomes about feeling safe and comfortable walking at night. The agent will use it
to compare a detour with the direct route after dark: how many metres of the walk are out of reach
of any light, and the longest dark stretch.

Each segment also carries `extra`:

- `n100`: lights within 25 m of the segment per 100 m of it (segments under 20 m count as 20 m).
- `gap`: the longest unlit stretch in the segment, in metres.
- `src`: the type of the nearest light for most of the lit length (e.g. `Cobrahead A3`).
- `unsure`: only on segments under 50% lit where the light layers probably miss lights:
  `state road`, `off-street path` or `outside Cambridge` (see Known gaps). These segments have
  **no score** (`v` is empty, drawn grey on the map); `raw` still holds the computed percentage.

## How the datasets were used

{{datasets}}

- **Street lights (city-owned)**: 6,117 points. `Description` gives the fixture (Cobrahead,
  1907, Acorn, Selux, Shoebox, ornamental, floods) and, for cobraheads, `FixtureType` A1/A2/A3.
  The classes follow the streets: A1 is almost all Mass Ave, A2 the arterials (Broadway, Mt Auburn,
  Huron, Concord, Garden, Brattle), A3 the residential streets. They are read as size classes and
  given a longer reach for bigger ones. 163 points have no type. Nearly all (5,949) are marked LED.
- **Street lights (not city-owned)**: 1,590 points with only an elevation field, no type. Most sit
  around MIT, Kendall, East Cambridge and North Cambridge; none in Harvard Yard. All get the
  reach of a pedestrian post-top light. 44 of them are within 3 m of a city light, so a few are
  probably the same pole counted twice; that does no harm here because two lights don't count
  more than one.
- **Park lights**: 858 points with `Description` and `ParkName`. The 93 sports floods are left
  out (they light the field, and only during games); the rest are bollards, post-tops, shoeboxes
  and security floods.
- **Street centerlines** (not a light source): to name the street beside each segment, to flag
  segments on state parkways and segments far from any street.
- **City boundary**: to flag segments outside Cambridge.

## The method

- Each light gets a **reach**: the horizontal distance within which it lights a sidewalk well
  enough to see the ground and faces. The reach depends on the fixture type (table below).
- Points every 5 m along each segment, ends included. A point is **lit** if any light is within its
  reach. Lights across the street count: on most Cambridge streets the far-side light still reaches
  the sidewalk.
- `raw` = % of the segment's length that is lit (each 5 m step counts by its lit ends);
  `v` = `raw` / 100.
- Brightness beyond "lit or not" is not modelled: a point next to three lights scores the same as a
  point next to one. `n100` keeps the density for anyone who wants it.

## Assumptions

| Assumption | Value | Why |
| --- | --- | --- |
| Reach of a cobrahead | A1 30 m, A2 25 m, A3 20 m, unknown class 22 m | Arm-mounted at ~8–9 m; a usable pool of light about 2–3 times the mounting height. The A1 lights on Mass Ave are the biggest, A3 on side streets the smallest |
| Reach of shoebox, Selux, floods, high bays | 20 m | Pole-mounted area lights, similar to a mid-size cobrahead |
| Reach of post-top pedestrian lights (1907, Acorn, ornamental, park post-tops) | 15 m | Mounted at ~4 m; light falls off fast past ~3–4 times that |
| Reach of bollards (Bega) | 6 m | Knee height; they light the path beside them and little else |
| Reach of lights with no type (city "None", not-city-owned layer) | 15 m | The cautious end: assume a pedestrian-scale light |
| Sports floods | Left out | They point at the field and are on only during games |
| Sample spacing | 5 m | Small next to every reach, so the lit share is accurate to a few per cent |
| Lights that work | All of them, every night | No outage data used |
| Trees, buildings | No blocking | No height data for lamps or canopy in this score |
| Scale | Linear, 0% → 0, 100% → 1 | The lit share is already a plain, comparable number |

## Checks so far

- **Away from the data holes, the city reads as well lit**: 90% of the length of unflagged segments
  is within reach of a light, and 57% of all segments are fully lit. That fits a city with a
  dense, recently converted LED street-light network.
- Residential streets come out as you'd expect from their spacing: Fayerweather St 97%,
  Linnaean St 91%, Berkshire St and Brattle St 85%, Hurley St 84%. Hubbard Park Rd (a private way
  with 3 city lights) is the dimmest of the examples at 73% and 2.5 lights per 100 m.
- Mass Ave (81%), Cambridge St (75%) and Oxford St (51%) look **worse than they are**, and the major
  roads overall (55%) worse than the local streets (78%). Almost all of the dark segments "beside"
  them are paths inside Harvard Yard, Harvard's science area and MIT's Killian Court, whose
  nearest street is Mass Ave, Cambridge St or Oxford St. Harvard's own lights are in none of the
  three layers. These segments are flagged `off-street path`.
- **Memorial Drive reads 31% lit**, which is wrong: the parkway and riverside paths are lit by the
  state (DCR), and the city layer has only 4 lights on it. Fresh Pond Parkway, Greenough Blvd and
  Alewife Brook Parkway have the same problem. Flagged `state road`.
- **Fresh Pond Reservation** (Concord Ave, Grove St, Blanchard Rd, Huron Ave by the reservoir):
  its loop paths come out dark. Mostly flagged `off-street path`; the reservation is closed at
  dusk anyway, and unlit in reality.
- **Beacon St and Elm St North** are on the Somerville line: the sidewalks across the border have no
  lights in Cambridge's data. Flagged `outside Cambridge` where the segment is outside the boundary.
- Unflagged oddities, about 300 segments of 20 m or more under 25% lit: **Line St** (Inman
  Square) has 1 light in the city layer and 19 dark segments, almost certainly a hole in the data;
  Cowperthwaite St and Divinity Ave (Harvard) and Amherst St (MIT) have no city lights, probably
  university-lit; Morgan Ave, Rogers St and Sidney St in East Cambridge and Kendall are newer
  private streets.
- Not yet checked on the ground. A walk along a few A3 residential streets after dark would tell
  whether 20 m is the right reach.

{{stats}}

## Known gaps

- **Lights not in the city's layers**: DCR parkways and riverside paths (Memorial Drive, Fresh Pond
  Parkway, Greenough Blvd, Alewife Brook Parkway), Harvard's campus, some private streets, and
  everything across the Somerville, Arlington, Belmont and Boston lines. `extra.unsure` marks
  4,713 segments (24%) under 50% lit for these reasons; they get no score (unknown, grey on the
  map), not a low one, so the agent can't mistake missing data for a dark street.
- **Light from open shops, restaurants, porches and building entrances** is not counted. Busy
  streets in the evening are brighter than this score says; shuttered streets late at night are
  not.
- **Park closing hours**: city parks close at dusk or 11 pm depending on the park. Park paths are
  segments now, but a lit path in a closed park isn't a real option at night; opening hours aren't
  modelled.
- **Broken lights**: every light counts as working. The 311 Streetlight Defect reports
  (`service_requests_311`) could knock out lights with open reports.
- **Brightness and shadows**: reach is a fixed radius per type, not lux; mature street trees in
  summer shade the pools of light under them, and A1/A2/A3 are read as size classes without a
  data dictionary saying so.
- The not-city-owned layer has no fixture type, so all 1,590 get a modest 15 m reach.

## On the map

{{images}}

## Changelog

- **0.2 (4 Dec 2026)**: rebuilt on the new segment network: 933 OpenStreetMap path segments (35 km of park
  and riverside paths, pedestrian streets and shared-use paths the city layer doesn't have) added to the
  19,787 sidewalk segments. Method unchanged.
  Most new park paths have no score (unknown): the city's light layers rarely cover off-street paths.
- **0.1.1 (4 Dec 2026)**: segments flagged `unsure` get no score instead of their low computed one,
  so the map shows them grey ("unknown") rather than dark.
- **0.1 (4 Dec 2026)**: first version. City street lights, not-city-owned lights and park lights
  (sports floods left out), reach by fixture type, points every 5 m, `extra` with lights per
  100 m, longest unlit stretch, nearest light type and a flag where the data probably misses lights.
