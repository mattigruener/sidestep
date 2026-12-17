"""Step 00: download every raw input of the synthetic-travel pipeline into
data/raw/. Files already present are skipped, so it is safe to rerun.

    python3 synth/fetch.py            # everything (~1.1 GB download)
    python3 synth/fetch.py --list     # what would be fetched, and from where
    python3 synth/fetch.py --docs     # also the reference PDFs (not read by any script)

All sources are public and need no key. Versions are pinned where the source
allows it (MBTA GTFS archive, LODES 2024, ACS 2020-2024, NHTS 2022, assessor
year 2026); the Cambridge GIS layers on GitHub and the MassGIS schools layer
are read as they are today.

One input is not downloaded here: data/out/tiles/*/buildings.json of the
Cambridge 3D model (a separate repository; common.MODEL3D, or set
CAMBRIDGE_3D), which buildings.py reads. In the 3D model's folder:

    python3 source/pipeline/fetch.py --all
    python3 source/pipeline/build_tile.py --all
"""
import argparse
import json
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from common import MODEL3D, RAW

GH = "https://raw.githubusercontent.com/cambridgegis/cambridgegis_data/main"
LODES = "https://lehd.ces.census.gov/data/lodes/LODES8/ma"
ACS = "https://www2.census.gov/programs-surveys/acs"
SF = f"{ACS}/summary_file/2024/table-based-SF/data/5YRData"
SOCRATA = "https://data.cambridgema.gov/resource/eey2-rv59.json"
SCHOOLS = ("https://arcgisserver.digital.mass.gov/arcgisserver/rest/services/AGOL/"
           "Massachusetts_PK_to_12_Schools/FeatureServer/0/query")
TILE_GRID = ("https://services1.arcgis.com/WnzC35krSYGuYov4/arcgis/rest/services/"
             "Metro3d_Tilegrid_Poly_Cambridge_shp/FeatureServer/0/query")


def q(url, **params):
    return url + "?" + urllib.parse.urlencode(params)


# destination (under data/raw) -> source URL, grouped by dataset
FILES = {
    "LODES 2024 (Census LEHD), all jobs": {
        "lodes/ma_od_main_JT00_2024.csv.gz": f"{LODES}/od/ma_od_main_JT00_2024.csv.gz",
        "lodes/ma_od_aux_JT00_2024.csv.gz": f"{LODES}/od/ma_od_aux_JT00_2024.csv.gz",
        "lodes/ma_wac_S000_JT00_2024.csv.gz": f"{LODES}/wac/ma_wac_S000_JT00_2024.csv.gz",
        "lodes/ma_rac_S000_JT00_2024.csv.gz": f"{LODES}/rac/ma_rac_S000_JT00_2024.csv.gz",
        "lodes/ma_xwalk.csv.gz": f"{LODES}/ma_xwalk.csv.gz",
    },
    "ACS 2020-2024 5-year: PUMS (Massachusetts) and tract tables": {
        "acs/csv_pma.zip": f"{ACS}/data/pums/2024/5-Year/csv_pma.zip",
        "acs/csv_hma.zip": f"{ACS}/data/pums/2024/5-Year/csv_hma.zip",
        "acs/acsdt5y2024-b08014.dat": f"{SF}/acsdt5y2024-b08014.dat",  # vehicles available, workers
        "acs/acsdt5y2024-b11004.dat": f"{SF}/acsdt5y2024-b11004.dat",  # families by age of children
    },
    "NHTS 2022 (FHWA) public-use CSV files": {
        "nhts/nhts2022_csv.zip": "https://nhts.ornl.gov/media/2022/download/csv.zip",
    },
    "MBTA GTFS, feed 'Fall 2026, 2026-10-27, version D' (archived)": {
        "transit/MBTA_GTFS.zip": "https://cdn.mbtace.com/archive/20261020.zip",
    },
    "Cambridge GIS (github.com/cambridgegis/cambridgegis_data, PDDL 1.0)": {
        "vector/city_boundary.geojson": f"{GH}/Boundary/City_Boundary/BOUNDARY_CityBoundary.geojson",
        "vector/neighborhoods.geojson": f"{GH}/Boundary/CDD_Neighborhoods/BOUNDARY_CDDNeighborhoods.geojson",
        "vector/street_centerlines.geojson": f"{GH}/Trans/Street_Centerlines/TRANS_Centerlines.geojson",
        "vector/buildings_2d.geojson": f"{GH}/Basemap/Buildings/BASEMAP_Buildings.geojson",
        "vector_extra/CDD_LandUseFY2026.geojson": f"{GH}/CDD/Land_Use_FY2026/CDD_LandUseFY2026.geojson",
        "vector_extra/LANDMARK_DayCareFacilities.geojson": f"{GH}/Landmark/Day_Care_Facilities/LANDMARK_DayCareFacilities.geojson",
        "vector_extra/DEMOGRAPHICS_Blocks2020.geojson": f"{GH}/Demographics/Census_2020/2020_Blocks/DEMOGRAPHICS_Blocks2020.geojson",
        "vector_extra/HYDRO_WaterBodies.geojson": f"{GH}/Hydro/Water_Bodies/HYDRO_WaterBodies.geojson",  # eval40 map: the Charles
    },
    "MassGIS PK-12 schools, Greater Boston": {
        "vector_extra/ma_schools_pk12.geojson": q(
            SCHOOLS, where="1=1", geometry="-71.40,42.20,-70.85,42.55", geometryType="esriGeometryEnvelope",
            inSR="4326", outSR="4326", outFields="NAME,TOWN,GRADES,TYPE,TYPE_DESC", f="geojson"),
    },
    "Cambridge assessor FY2026: parcels owned by Harvard and MIT (institutional owners only)": {
        "institutions/owners_2026.json": q(
            SOCRATA,
            **{"$select": "pid,map_lot,gisid,address,propertyclass,exterior_occupancy,owner_name,landarea,exterior_numstories",
               "$where": "yearofassessment='2026' AND (upper(owner_name) like '%FELLOWS OF HARVARD%' "
                         "OR upper(owner_name) like 'MASSACHUSETTS INSTITUTE OF TECH%')",
               "$limit": "5000"}),
    },
}

# References for the numbers written into population.py and buildings.py
# (Harvard and MIT headcounts on campus, academic floor area); no script reads them.
DOCS = {
    "Harvard, MIT and the city's institutional figures": {
        "institutions/harvard_hr_location_fall2023.pdf": "https://oira.harvard.edu/files/2024/02/hr_location-8d4357899a5c97e4.pdf",
        "institutions/towngown2025summary.pdf": "https://www.cambridgema.gov/-/media/Files/CDD/Planning/TownGown/tg2025/towngown2025summary.pdf",
    },
    "Codebooks": {
        "nhts/codebook.pdf": "https://nhts.ornl.gov/assets/2022/doc/codebook.pdf",
        "nhts/derived.pdf": "https://nhts.ornl.gov/assets/2022/doc/2022%20NextGen%20NHTS%20Derived%20Variables-PubUse.pdf",
        "acs/ACS20245YR_Table_Shells.txt": f"{ACS}/summary_file/2024/table-based-SF/documentation/ACS20245YR_Table_Shells.txt",
    },
}

# zip -> (folder to extract into, files that must come out of it)
UNZIP = {
    "acs/csv_pma.zip": ("acs/pums", ["psam_p25.csv"]),
    "acs/csv_hma.zip": ("acs/pums", ["psam_h25.csv"]),
    "nhts/nhts2022_csv.zip": ("nhts/csv", ["tripv2pub.csv", "perv2pub.csv", "hhv2pub.csv"]),
}


def download(url, dest: Path):
    if dest.exists() and dest.stat().st_size > 0:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (research data download)"})
    for i in range(4):  # large files over a flaky connection: retry from scratch
        try:
            with urllib.request.urlopen(req, timeout=180) as r, open(tmp, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            break
        except Exception as e:
            if i == 3:
                raise
            print(f"    retry ({e.__class__.__name__}: {e})", flush=True)
    tmp.rename(dest)
    return True


def tile_grid():
    """data/raw/tiles.json: the 16 3D-model tiles (State Plane feet), as the 3D pipeline writes it."""
    path = RAW / "tiles.json"
    if path.exists():
        return
    with urllib.request.urlopen(q(TILE_GRID, where="1=1", outFields="grid_col,grid_row",
                                  returnGeometry="true", outSR="2249", f="json"), timeout=120) as r:
        feats = json.load(r)["features"]
    tiles = {}
    for f in feats:
        a, ring = f["attributes"], f["geometry"]["rings"][0]
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        tiles[f"{a['grid_col']}-{a['grid_row']}"] = [round(min(xs)), round(min(ys)), round(max(xs)), round(max(ys))]
    path.write_text(json.dumps(dict(sorted(tiles.items())), indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true", help="print sources and exit")
    ap.add_argument("--docs", action="store_true", help="also fetch reference PDFs and codebooks")
    a = ap.parse_args()
    groups = {**FILES, **(DOCS if a.docs or a.list else {})}
    for group, files in groups.items():
        print(group)
        for rel, url in files.items():
            if a.list:
                print(f"  data/raw/{rel}\n      {url}")
                continue
            got = download(url, RAW / rel)
            print(f"  {'got ' if got else 'have'} data/raw/{rel}", flush=True)
    if a.list:
        print("Cambridge 3D tile grid\n  data/raw/tiles.json\n      " + TILE_GRID)
        return
    tile_grid()
    for rel, (into, need) in UNZIP.items():
        if all((RAW / into / n).exists() for n in need):
            continue
        with zipfile.ZipFile(RAW / rel) as z:
            for m in z.namelist():
                if Path(m).name in need:
                    (RAW / into).mkdir(parents=True, exist_ok=True)
                    (RAW / into / Path(m).name).write_bytes(z.read(m))
        print(f"  unzipped {rel} -> data/raw/{into}")
    missing = list((MODEL3D / "data/out/tiles").glob("*/buildings.json"))
    if len(missing) < 16:
        print(f"\nnote: {len(missing)} of 16 data/out/tiles/*/buildings.json present in {MODEL3D}; buildings.py needs all 16."
              "\n      Build them in the 3D model folder: python3 source/pipeline/fetch.py --all && "
              "python3 source/pipeline/build_tile.py --all", file=sys.stderr)


if __name__ == "__main__":
    main()
