"""The 248 people who walk, bike or take transit to work (the 300-person sample minus its
52 car commuters), each with an age-appropriate illustrative name and their weekday.
Feeds the dashboard and the map, and gives the names used everywhere.

Names: a first name drawn from popular US names for the age band's birth years (gender
is not in the data, so it is random) and a common surname. Fixed seed: the same names
on every run.

Usage: python3 -I eval40/build_people.py  -> data/out/eval40/people.json
"""
import csv
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python3 -I leaves the script folder off the path
from paths import OUT as OUTDIR, SYN  # noqa: E402

OUT = OUTDIR / "people.json"

# Popular US first names for each age band's birth years (SSA national lists, from memory).
# Ages 16-29 in 2024 = born ~1995-2008; 30-54 = ~1970-1994; 55+ = ~1950-1969.
F = {
 "29_or_younger": "Emily Madison Hannah Ashley Sarah Alexis Samantha Jessica Elizabeth Taylor Lauren Alyssa Kayla Abigail Brianna Olivia Emma Megan Grace Victoria Rachel Anna Sydney Morgan Jasmine Haley Julia Kaitlyn Nicole Natalie Hailey Isabella Sophia Chloe Ava Mia Maya Gabriela Priya Aaliyah".split(),
 "30_to_54": "Jennifer Jessica Amanda Ashley Sarah Melissa Nicole Stephanie Elizabeth Heather Michelle Amy Kimberly Lisa Angela Rebecca Emily Rachel Laura Lauren Megan Christina Kelly Erin Andrea Danielle Katherine Maria Julie Shannon Tiffany Kristen Samantha Erica Allison Natalie Monica Karen Wei Anjali".split(),
 "55_or_older": "Mary Patricia Linda Barbara Susan Deborah Karen Nancy Donna Cynthia Sandra Pamela Sharon Kathleen Carol Diane Brenda Debra Janet Elizabeth Cheryl Laura Teresa Denise Margaret Gail Joyce Judith Kathy Christine Anne Lori Maria Martha Ellen Rebecca Joan Ruth Helen Carmen".split(),
}
M = {
 "29_or_younger": "Michael Jacob Matthew Joshua Christopher Nicholas Andrew Joseph Daniel Tyler William Ryan Brandon John Zachary David Anthony James Justin Alexander Jonathan Christian Austin Dylan Ethan Benjamin Noah Samuel Nathan Kevin Jose Logan Aidan Gabriel Caleb Jordan Kyle Luke Arjun Kenji".split(),
 "30_to_54": "Michael Christopher Matthew Joshua David James Daniel Robert John Joseph Jason Justin Andrew Ryan William Brian Jonathan Brandon Nicholas Anthony Eric Adam Kevin Steven Thomas Timothy Jeffrey Benjamin Aaron Mark Richard Scott Sean Patrick Gregory Jeremy Paul Carlos Rahul Min".split(),
 "55_or_older": "James Michael Robert John David William Richard Thomas Mark Charles Steven Gary Joseph Donald Ronald Kenneth Paul Larry Daniel Stephen Dennis Timothy Edward Jeffrey George Gregory Kevin Douglas Anthony Bruce Peter Frank Raymond Keith Roger Philip Walter Francis Manuel Luis".split(),
}
SUR = ("Smith Johnson Williams Brown Jones Garcia Miller Davis Rodriguez Martinez Hernandez Lopez Gonzalez Wilson "
       "Anderson Thomas Taylor Moore Jackson Martin Lee Perez Thompson White Harris Sanchez Clark Ramirez Lewis "
       "Robinson Walker Young Allen King Wright Scott Torres Nguyen Hill Flores Green Adams Nelson Baker Hall "
       "Rivera Campbell Mitchell Carter Roberts Chen Kim Patel Wang Singh Li Zhang Shah Cohen Murphy Sullivan "
       "O'Brien Kelly Walsh Silva Pereira Santos Costa Joseph Pierre Mendes Ali Khan Park Liu Tran Gupta Rossi "
       "Russo Ferreira Fitzgerald Doyle Reyes Cruz Morales Ortiz Gomez Diaz Huang Wu Yang Kaur Das Okafor "
       "Mensah Haddad Nakamura Sato Levine Katz Goldberg Ryan Brennan Byrne Medeiros").split()

PURPOSE = {"work": "work", "home": "home", "shop": "shopping", "meal": "a meal", "drop_off": "drop-off",
           "recreation": "recreation", "exercise": "exercise", "health": "a health visit",
           "work_related": "a work errand", "visit": "a visit", "errand": "an errand", "care": "caregiving",
           "community": "a community event"}


def hm(m):
    m = int(round(float(m)))
    h, mm = divmod(m, 60)
    return f"{(h - 1) % 12 + 1}:{mm:02d} {'am' if h < 12 else 'pm'}"


def main():
    rng = random.Random(20261125)
    people = [r for r in csv.DictReader(open(SYN / "sample_persons.csv")) if r["mode"] != "car"]
    days = defaultdict(list)
    for r in csv.DictReader(open(SYN / "sample_journeys_r5.csv")):
        days[r["pid"]].append(r)
    used, out = set(), []
    for p in sorted(people, key=lambda r: int(r["pid"])):
        band = p["age_band"]
        while True:
            first = rng.choice(F[band] if rng.random() < 0.5 else M[band])
            name = f"{first} {rng.choice(SUR)}"
            if name not in used:
                used.add(name)
                break
        note = p["work_note"]
        employer = "Harvard" if note.startswith("harvard") else "MIT" if note.startswith("mit") else ""
        trips = []
        for j in sorted(days[p["pid"]], key=lambda r: int(r["seq"])):
            mins = j.get("r5_minutes") or ""
            trips.append({"t": hm(j["depart_min"]), "to": PURPOSE.get(j["purpose_to"], j["purpose_to"]),
                          "how": j["segments"], "min": round(float(mins)) if mins else None})
        out.append({"id": int(p["pid"]), "name": name, "age": band, "kids": p["kids"], "veh": p["veh"],
                    "mode": p["mode"], "home": p["home_hood"], "work": p["work_hood"], "employer": employer,
                    "km": round(float(p["commute_km"]), 1), "stops": p["stops"], "trips": trips})
    json.dump(out, open(OUT, "w"), separators=(",", ":"))
    print(len(out), "people,", sum(len(o["trips"]) for o in out), "trips")


main()
