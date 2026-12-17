# place_data: what a walk feels like in Cambridge

Open data about the *qualities* of Cambridge streets: art, trees, water, quiet,
sunlight, liveliness, air, accessibility, and independent local businesses.
It lets an agent suggest routes that are humane and nourishing, not just short.

Official sources come first: the City of Cambridge, the MBTA, and federal
agencies. Nonprofit, crowdsourced and team-collected data fill the gaps, and
every dataset is labeled with its `tier` so you can tell which is which.

**Agents: read [`AGENTS.md`](AGENTS.md) first.**

## Layout

| Path | What it is | In git? |
|---|---|---|
| [`catalog/datasets.yaml`](catalog/datasets.yaml) | **Index of every dataset**: source, tier, license, signals, size, how to use it | yes |
| [`curated/`](curated/) | Small cleaned datasets we built (Cambridge Local First guide) | yes |
| [`docs/SIGNALS.md`](docs/SIGNALS.md) | For each route quality: which datasets and a way to score it | yes |
| [`docs/GAPS.md`](docs/GAPS.md) | What the data can't tell you, and the proxies to use | yes |
| [`scripts/`](scripts/) | `fetch.py` (download), `geocode.py` (address → lat/lon) | yes |
| `data/raw/place_data/` (repo root) | Downloaded files | **no**, ignored like the rest of `data/` |

## Quick start (from the repository root)

```bash
pip install -r requirements.txt
python place_data/scripts/fetch.py --list         # 108 datasets
python place_data/scripts/fetch.py --check        # every source still responds?
python place_data/scripts/fetch.py --skip-large   # ~185 MB (skips files over 30 MB)
python place_data/scripts/fetch.py                # everything, ~260 MB
python place_data/scripts/fetch.py --signal art   # one theme only
```

The curated file is already in the repo and need no download.

## Safety and responsibility

- **No raw data in git.** Downloads are large (the street-tree file alone is 38 MB,
  and the raw traffic table has 55M rows) and change daily. `fetch.py` pulls fresh
  copies and logs the source URL, time and SHA-256 of each file in
  `data/raw/place_data/_provenance.json`.
- **No keys or accounts.** Every automated source is public. If you add a keyed API
  (e.g. Google Places), read the key from `.env` (already ignored), and don't commit
  its results: their terms forbid storing them.
- **Licenses travel with the data.** City data is public domain (PDDL). OpenStreetMap
  is ODbL: credit "© OpenStreetMap contributors" in anything shown to users. The
  Cambridge Local First guide was given to us in print; its descriptions are left out here.

## Relation to the rest of the repo

`synth/` builds synthetic people and their routes. `place_data/` describes what those
routes pass through. They share conventions: downloads under `data/raw/`, pinned
versions where the source allows it (the MBTA GTFS entry uses the same archived feed
as `synth/fetch.py`), and the same Cambridge GIS repository.
