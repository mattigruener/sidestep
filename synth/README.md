# Synthetic weekday travel

A sample of 300 people who live and work in Cambridge, each with a full weekday of trips. No real person is modelled. Diagrams of every step: [`docs/pipeline_diagrams.html`](../docs/pipeline_diagrams.html).

## Run

From this folder. Raw data goes to `data/raw/`, everything built to
`data/out/`; neither is in git. Each script documents its method at the top.

| step | command | what it does |
|---|---|---|
| 00 | `python3 synth/fetch.py` | download all inputs (~1.1 GB); `--list` shows every source URL |
| 0 | `python3 synth/gtfs.py` | MBTA weekday service: stop frequencies, route patterns |
| 1 | `python3 synth/buildings.py` | Cambridge buildings with dwellings, floor area, Harvard/MIT academic space |
| 2 | `python3 synth/population.py` | every Cambridge resident's job (LODES 2024), home/work on real buildings, Harvard/MIT payroll blocks spread |
| 3 | `python3 synth/attributes.py` | children and vehicles from ACS PUMS, raked to each home tract (ACS B08014, B11004) |
| 4 | `python3 synth/mode.py` | commute mode model calibrated to Cambridge PUMS, checked against residents working in Middlesex |
| 5 | `python3 synth/days.py` | NHTS 2022 day patterns, destinations, transit-inside-Cambridge rule, boundary cut |
| 6 | `python3 synth/sample.py --n 300` | reweight the kept people to the full population, balanced sample, routes, `validation.md` |
| 7 | `python3 synth/lodes_sample.py` then `python3 synth/maps.py` | LODES samples for the overview map; build the two map pages |

Every step has a fixed random seed, so a rerun on the same data gives the
same people, days and sample. Steps 1-6 take about six minutes.

**Step 1 needs the building table of a separate Cambridge 3D model, which is not published with this repository** (`data/out/tiles/*/buildings.json`
in the 3D model's own repository), which is not downloaded but built by its pipeline.
The scripts look for the model at `../cambridge-3d-inman`; set
`CAMBRIDGE_3D=/path/to/cambridge-3d-inman` if it is elsewhere. In that folder:

    python3 source/pipeline/fetch.py --all
    python3 source/pipeline/build_tile.py --all

The overview map also shows per-tile counts from the model's `data/out/city.json`
when it is there.

## Outputs (`data/out/synth/`)

- `sample_persons.csv`, `sample_journeys.csv`, `sample_routes.geojson`: the 300 people, their journeys, and the routed lines
- `validation.md`: the sample against LODES, ACS/PUMS and NHTS, margin by margin
- `maps/overview.html`: tiles, LODES samples, transit, and all routed days
- `maps/people.html`: one dot per home; click for that person's day
- the intermediate tables of each step (`persons_*.csv`, `days_*.csv`, ...)

The map pages load Leaflet and Esri basemap tiles from the web; open the files
directly in a browser.

## Data sources

| data | used for | source |
|---|---|---|
| LODES 2024 (OD, WAC, RAC, crosswalk) | where residents work, job and resident counts by block, age bands | Census LEHD |
| ACS 2020-2024 PUMS, tables B08014, B11004 | children, vehicles, commute mode calibration | Census Bureau |
| NHTS 2022 | day patterns, trip purposes and distances | FHWA / ORNL |
| MBTA GTFS (Fall 2026, 27 Oct 2026 version D, archived) | transit routing, stop frequencies | MBTA |
| Cambridge GIS layers | city boundary, neighbourhoods, streets, buildings, land use, daycares, 2020 blocks | github.com/cambridgegis/cambridgegis_data |
| MassGIS PK-12 schools | school destinations | MassGIS |
| Assessor FY2026, Harvard- and MIT-owned parcels only | locating Harvard and MIT buildings | data.cambridgema.gov |
| Harvard HR headcount by location, Town-Gown 2025, MIT Facts | splitting the Harvard and MIT payroll blocks (figures written into `population.py`) | Harvard OIRA, City of Cambridge, MIT |

`fetch.py --docs` also downloads the reference PDFs and codebooks.
