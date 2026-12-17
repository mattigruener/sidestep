# Instructions for agents using place_data

You are probably here to suggest or score walking routes in Cambridge, MA by how
they *feel*: art, nature, quiet, shade, liveliness, local businesses, and so on.

## Where to start

1. **Read `catalog/datasets.yaml`.** It's the index. Each entry has `id`, `signals`
   (which qualities it informs), `tier` (how official), `fetch` (where the file is),
   `license`, and `notes` (how to use it, joins, caveats). Filter by `signals` to
   find what's relevant to a user's need.
2. **Find the file.**
   - `fetch.method: local` → committed file at `place_data/<fetch.path>`.
   - anything else → `data/raw/place_data/<id>.<ext>` at the repo root (urls keep
     their filename: `<id>__<name>`). If missing, run
     `python place_data/scripts/fetch.py --only <id>`.
   - `manual` → a person has to do a step first. Tell the user; don't guess.
3. **Read `docs/SIGNALS.md`** for a suggested way to turn each dataset into a
   per-segment score, and **`docs/GAPS.md`** for what the data cannot support.

## Rules when making claims to a user

- **Say where a fact comes from** when it matters ("the city's public art
  collection", "Cambridge Local First's guide").
- **Trust order:** `city`/`state`/`federal` > `nonprofit` > `team` (verified) >
  `crowdsourced` > `team` (unverified). When sources disagree, prefer the higher
  tier and the more recent date.
- **Local businesses:** "independent" or "locally owned" is fine for anything in
  `cambridge_local_first_*` or `business_diversity_directory`. Say **"family-owned"**
  only if the source text says so (several CLF descriptions do). A business with a
  `brand` tag in `osm_pois`, or a name match in `name_suggestion_index`, is a chain.
  If nothing is known, say nothing rather than guess.
- **Noise and air are estimates.** No measured street-level data exists. Say
  "likely quieter" (it's based on traffic and road type), not "quiet".
- **Time of day matters:**
  - Art and nature need daylight to be seen.
  - Unlit park paths (see `park_lights`) aren't comfortable after dark.
  - Only suggest a stop if it's open at the arrival time (`osm_pois.opening_hours`;
    many places have no hours, so say so).
- **Stale entries:** check `updated` in the catalog. Some sources are years old.
- **Accessibility is a constraint, not a preference.** For wheelchair users, stairs
  or a missing curb ramp rule a segment out.

## Coordinates

- City GeoJSON (GitHub layers, address points): WGS84 lon/lat.
- Shapefiles from `gis.cambridgema.gov` (tree canopy): Massachusetts State Plane,
  EPSG:2249, US feet. Reproject before joining.
- Curated CSVs: `lat`/`lon` columns in WGS84.

## Changing things

- Adding a dataset: add a catalog entry (copy a similar one), then run
  `python place_data/scripts/fetch.py --check --only <id>`.
- Don't commit anything under `data/` or API keys.
