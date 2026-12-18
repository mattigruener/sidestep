# Sidestep: New Routes in Familiar Places

Sidestep is an LLM agent that looks at someone's everyday commute in Cambridge, MA and suggests one to three small
changes, each adding at most 10 minutes, aimed at a quality-of-life outcome they care about: a street under trees, a
pause by the river, a café where they might start to see familiar faces.

By Matti Grüner, Eitan Wolf and Om Zugo, MIT (MAS.S60, fall 2026).

[![Watch the Sidestep demo video (1 min 38 s)](media/sidestep-demo-thumbnail.jpg)](https://mattigruener.github.io/sidestep/media/sidestep-demo.mp4)

### [Report](report/sidestep.pdf) · [Presentation](report/final-presentation.pdf) · [Demo Video](https://mattigruener.github.io/sidestep/media/sidestep-demo.mp4) · [User Study Signup](https://docs.google.com/forms/d/e/1FAIpQLScfbYk5HilOb_c48KoT1BLojRXbfjHZQZgsackn2aex9VzfsQ/viewform)

[Open the interactive guide](https://mattigruener.github.io/sidestep/docs/guide/)

> **Everyone in this repository is synthetic.** Names, homes and daily trips are generated from census and travel-survey
> statistics. They don't describe real people.

## Start with the guide

The guide shows the whole project in one place. Use the link above, or clone the repository and open
`docs/guide/index.html`. Each tab is also a page of its own:

| To see | Open |
|---|---|
| The 40 synthetic commuters and their day on a map | [People & routes](https://mattigruener.github.io/sidestep/data/out/eval40/map_eval40.html) |
| The 41 outcomes and their scenarios | [Goals & scenarios](https://mattigruener.github.io/sidestep/docs/outcomes/viewer.html) |
| How the agent works | [The agent](https://mattigruener.github.io/sidestep/docs/agent-architecture.html) |
| The 14 tools and the ablations | [Tools](https://mattigruener.github.io/sidestep/docs/tools/) |
| The 15 street scores, with methods and caveats | [Street data](https://mattigruener.github.io/sidestep/docs/layers/) |
| Which research links city features to outcomes | [Research](https://mattigruener.github.io/sidestep/docs/review/feature_map.html) |
| Results of the 960 evaluation runs | [Results](https://mattigruener.github.io/sidestep/runs/eval40/compare-all-sessions-plus.html) |
| Findings, and what we can't claim | [Findings](https://mattigruener.github.io/sidestep/docs/results/findings.html) |
| How the synthetic people were made | [How the data was built](https://mattigruener.github.io/sidestep/docs/pipeline_diagrams.html) |
| Paper-style 3D model of Cambridge (31 MB) | [3D model](https://mattigruener.github.io/sidestep/paper-cutout/) |

## Run the agent

You need Python 3.12. The data the agent uses is included.

```sh
git clone https://github.com/mattigruener/sidestep.git
cd sidestep
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python agent/citydb/build.py        # builds the local database (about 105 MB)
```

Test the setup with a scripted stand-in for the model (free, no API key):

```sh
.venv/bin/python agent/run.py --person 4561 --dry-run
```

For a real run, set an Anthropic API key. Each run stops once it passes $2.

```sh
export ANTHROPIC_API_KEY=...
.venv/bin/python agent/run.py --person 4561
.venv/bin/python agent/run.py --person 4561 --without research   # or: routing, layers
```

Person ids are the file names in `agent/profiles/`. Each run gets its own folder under `runs/eval40/`. Open `review.html`
there to see the suggestions, or `trace.jsonl` for every step the agent took.

## How it fits together

```
census + travel survey -> synthetic people ---+
open city data -> 15 street scores, places ---+-> agent -> suggestions -> checks
125 well-being studies -> evidence links -----+
```

| Folder | Contents |
|---|---|
| [`agent/`](agent/README.md) | The agent, its tools, prompt, router and checks |
| [`synth/`](synth/README.md) | Builds the synthetic people and their days |
| [`scores/`](scores/README.md) | Builds the 15 street scores |
| [`place_data/`](place_data/README.md) | Catalog of the open datasets |
| [`docs/sweep/`](docs/sweep/README.md) | The research collection |
| [`eval40/`](eval40/README.md), [`practice15/`](practice15/README.md) | The evaluation and practice sets |
| [`rating/`](rating/README.md) | Rubrics and agreement results for our own ratings |
| `runs/` | Results of the evaluation runs, and the practice runs the guide links to |

## What you can and can't reproduce

- **Run the agent:** works from this repository, with the version used in the evaluation. Model output varies between runs.
- **Recompute our results:** `agent/compare_sessions.py` rebuilds the comparison pages from the included run files. Full
  model traces are not included.
- **Rebuild the data:** the scripts are here, but the raw data (over 1 GB) has to be downloaded. The population pipeline
  also needs a building table from a separate 3D city model that isn't published here.

## Limits

The people are synthetic, and the street scores are modelled, not measured. The evaluation tests whether suggestions are
feasible and grounded, not whether they improve anyone's well-being. See [the assumptions](docs/ASSUMPTIONS.md).

## Data sources

City of Cambridge, US Census Bureau (LODES, ACS), FHWA (NHTS), MBTA, MassGIS, eBird via GBIF, and Cambridge Local First.
Map data © OpenStreetMap contributors. Every dataset is listed in `place_data/catalog/datasets.yaml`.
