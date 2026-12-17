"""Step 1: one row per Cambridge building, with what's needed to place homes,
workplaces and destinations on real buildings.

    python3 synth/buildings.py   -> data/out/synth/buildings.csv

Columns: model_id (links to the 3D model), lat, lon, block (2020 census
block), parcel, floor_area_m2, res_units (dwellings, from the city's FY2026
land use, split over the parcel's buildings by floor area), nonres_m2
(non-residential floor area), owner (harvard / mit / ''), academic_m2
(floor area usable for spreading Harvard/MIT jobs: institution-owned,
institutional property class, not dormitory), use_category.

Sources: <3D model>/data/out/tiles/*/buildings.json (the 3D model's buildings with
height, storeys, parcel, assessor class), the 2D building footprints, the
city's FY2026 land use, 2020 census blocks, and the assessor's owner names
(data.cambridgema.gov, property database eey2-rv59, 2026 assessment).
"""
import glob
import json

import numpy as np
import pandas as pd

from common import MODEL3D, OUT, RAW, assign_points_to_polygons, load_geojson, ring_area_m2, rings

# share of a building's floor area that is dwellings, by the city's land-use category
RES_SHARE = {
    "Residential": 1.0, "Education Residential": 1.0, "Boarding House/Assisted Living": 1.0,
    "Residential with Ground Floor Commercial": None,  # all but the ground floor
    "Residential with Commercial": 0.7, "Commercial with Residential": 0.3,
}
# assessor classes counted as academic space for Harvard/MIT jobs
# (tax-exempt institutional classes only: MIT's taxable offices in Kendall are leased to companies)
ACADEMIC_CLASSES = {"Private College, University", "Other- Scientific", "Libraries, Museums"}
# assessor building styles that are housing or parking, not workplaces
NON_ACADEMIC_STYLES = {"DORMITORY", "HISTORIC DORM", "APARTMENTS", "APARTMENT", "MULT-RESDNCE", "COLONIAL",
                       "CONVENTIONAL", "DECKER", "TOWNHOUSE", "OLD STYLE THREE FAM", "OLD STYLE TWO FAM",
                       "VICTORIAN", "CONTEMPORARY", "PARKG-STRUCT", "MIX NBHD CTR W/RES", "ROW-END", "ROW-MID",
                       "CAPE COD", "BUNGALOW", "RANCH", "SPLIT-LEVEL", "MANSARD", "GAMBREL", "ITALIANATE",
                       "QUEEN ANNE", "FEDERAL", "GREEK REVIVAL", "SECOND EMPIRE", "COTTAGE"}
FT2_PER_M2 = 10.7639


def main():
    rows = []
    for f in sorted(glob.glob(str(MODEL3D / "data/out/tiles/*/buildings.json"))):
        for b in json.load(open(f)):
            if b.get("kind", "building") != "building" or "lat" not in b:
                continue
            rows.append({k: b.get(k) for k in ("model_id", "lat", "lon", "parcel", "height_ft",
                                               "storeys", "property_class", "occupancy", "style", "address")})
    b = pd.DataFrame(rows).drop_duplicates("model_id").reset_index(drop=True)
    print("buildings", len(b))

    # footprint area from the 2D layer (the polygon containing the model's point)
    f2d = load_geojson(RAW / "vector/buildings_2d.geojson")
    area = {i: sum(ring_area_m2(r) for r in rings(g["geometry"])) for i, g in enumerate(f2d)}
    hit = assign_points_to_polygons(b.lat, b.lon, [g["geometry"] for g in f2d], list(range(len(f2d))))
    # the 3D model splits a building into parts: share each footprint among its parts
    parts = pd.Series([h for h in hit if h is not None]).value_counts()
    b["footprint_m2"] = [area[h] / parts[h] if h is not None else np.nan for h in hit]
    b["footprint_m2"] = b.footprint_m2.fillna(b.footprint_m2.median())
    # floors from each part's own height (the assessor's storeys are per parcel), storeys as fallback
    floors = (pd.to_numeric(b.height_ft, errors="coerce") / 12).round()
    storeys = pd.to_numeric(b.storeys, errors="coerce")
    floors = floors.where(floors > 0, storeys.where(storeys > 0))
    b["floors"] = floors.fillna(1).clip(1, 60)
    # a footprint's floor area = its area x the mean floors of the parts on it, shared among those parts
    b["fp"] = hit
    mean_floors = b.groupby("fp").floors.transform("mean").where(b.fp.notna(), b.floors)
    b["floor_area_m2"] = (b.footprint_m2 * mean_floors).round(1)

    # 2020 census block
    blocks = load_geojson(RAW / "vector_extra/DEMOGRAPHICS_Blocks2020.geojson")
    b["block"] = assign_points_to_polygons(b.lat, b.lon, [g["geometry"] for g in blocks],
                                           [g["properties"]["GEOID20"] for g in blocks])

    # land use by parcel
    lu = pd.DataFrame([g["properties"] for g in load_geojson(RAW / "vector_extra/CDD_LandUseFY2026.geojson")])
    lu = lu.drop_duplicates("ml").set_index("ml")
    b["use_category"] = b.parcel.map(lu.use_category).fillna("")
    share = b.use_category.map(lambda c: RES_SHARE.get(c, 0.0))
    gf = b.use_category == "Residential with Ground Floor Commercial"
    share[gf] = ((b.floors[gf] - 1) / b.floors[gf]).clip(0, 1)
    b["res_m2"] = b.floor_area_m2 * share.astype(float)
    b["nonres_m2"] = (b.floor_area_m2 - b.res_m2).round(1)
    units = pd.to_numeric(b.parcel.map(lu.residential_units), errors="coerce").fillna(0)
    parcel_res = b.groupby("parcel").res_m2.transform("sum")
    b["res_units"] = np.where(parcel_res > 0, units * b.res_m2 / parcel_res.replace(0, np.nan), 0)
    b["res_units"] = b.res_units.fillna(0).round(3)

    # Harvard / MIT ownership and academic space
    own = json.load(open(RAW / "institutions/owners_2026.json"))
    owner = {}
    for r in own:
        o = "mit" if r["owner_name"].upper().startswith("MASSACHUSETTS INSTITUTE") else "harvard"
        owner[r["map_lot"]] = o
        owner[r.get("gisid")] = o
    b["owner"] = b.parcel.map(owner).fillna("")
    academic = ((b.owner != "") & b.property_class.isin(ACADEMIC_CLASSES)
                & (b.use_category != "Education Residential") & ~b["style"].isin(NON_ACADEMIC_STYLES))
    b["academic_m2"] = np.where(academic, b.nonres_m2, 0.0).round(1)

    cols = ["model_id", "lat", "lon", "block", "parcel", "address", "use_category", "property_class",
            "style", "floors", "floor_area_m2", "res_units", "nonres_m2", "owner", "academic_m2"]
    b[cols].to_csv(OUT / "buildings.csv", index=False)
    print("in a block:", b.block.notna().mean().round(3), " with land use:", (b.use_category != "").mean().round(3))
    print("dwelling units placed:", round(b.res_units.sum()), " of", round(units.groupby(b.parcel).first().sum()))
    for o in ("harvard", "mit"):
        s = b[b.owner == o]
        print(f"{o}: {len(s)} buildings, academic floor area {s.academic_m2.sum() * FT2_PER_M2 / 1e6:.2f}M sq ft "
              f"in {int((s.academic_m2 > 0).sum())} buildings")
    print("wrote", OUT / "buildings.csv")


if __name__ == "__main__":
    main()
