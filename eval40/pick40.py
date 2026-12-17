"""Pick a 40-person evaluation set from the 248 non-car commuters.

Rules:
- Age band x children shares match the 248 exactly (largest-remainder rounding).
- No NHTS diary is used more than twice.
- People whose day has zero-distance work->work trips (a pipeline bug) are left out.
- Of many random draws meeting those rules, keep the one closest to the 248 on
  commute mode, household cars, home and work neighbourhood, extra stops and
  first departure time.

Usage: python3 -I eval40/pick40.py  -> eval40/sample40.csv (kept in git: it defines the evaluation set)
"""
import collections
import csv
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))  # python3 -I leaves the script folder off the path
from paths import HERE, OUT, RAW, REPO, SYN, ENV  # noqa: E402,F401

N, CAP, DRAWS, SEED = 40, 2, 20000, 40

people = [r for r in csv.DictReader(open(SYN / "sample_persons.csv")) if r["mode"] != "car"]
trips = list(csv.DictReader(open(SYN / "sample_journeys_r5.csv")))
first = {r["pid"]: float(r["depart_min"]) for r in trips if r["seq"] == "0"}
bad = {r["pid"] for r in trips if r["purpose_from"] == "work" and r["purpose_to"] == "work"}
for p in people:
    t = first[p["pid"]]
    p["depart"] = "before 7am" if t < 420 else "7-9am" if t < 540 else "after 9am"
    p["cell"] = (p["age_band"], p["kids"])

BALANCE = ["mode", "veh", "home_hood", "work_hood", "stops", "depart"]


def shares(rows, col):
    c = collections.Counter(r[col] for r in rows)
    return {k: v / len(rows) for k, v in c.items()}


target = {c: shares(people, c) for c in BALANCE}


def gap(s):
    total = 0
    for c in BALANCE:
        a = shares(s, c)
        total += sum(abs(a.get(k, 0) - target[c].get(k, 0)) for k in set(a) | set(target[c])) / 2
    return total


# quotas per age x kids cell, from the 248 (largest remainder)
cells = collections.Counter(p["cell"] for p in people)
raw = {k: v * N / len(people) for k, v in cells.items()}
quota = {k: int(v) for k, v in raw.items()}
for k in sorted(raw, key=lambda k: raw[k] - quota[k], reverse=True)[: N - sum(quota.values())]:
    quota[k] += 1

pool = collections.defaultdict(list)
for p in people:
    if p["pid"] not in bad:
        pool[p["cell"]].append(p)

rng = random.Random(SEED)


def draw():
    used, out = collections.Counter(), []
    for cell, q in quota.items():
        cand = pool[cell][:]
        rng.shuffle(cand)
        got = 0
        for p in cand:
            if got == q:
                break
            if used[p["nhts_donor"]] < CAP:
                used[p["nhts_donor"]] += 1
                out.append(p)
                got += 1
        if got < q:
            return None
    return out


draws = [d for d in (draw() for _ in range(DRAWS)) if d]
best = min(draws, key=gap)
cols = ["pid", "age_band", "kids", "veh", "mode", "stops", "depart", "home_hood", "work_hood", "work_note", "nhts_donor"]
with open(HERE / "sample40.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(sorted(best, key=lambda r: int(r["pid"])))

print(f"quotas {quota}")
print(f"valid draws {len(draws)} of {DRAWS}; best gap {gap(best):.3f}; "
      f"distinct diaries {len({p['nhts_donor'] for p in best})}; left out for work->work bug: {len(bad & {p['pid'] for p in people})}")
for c in ["age_band", "kids", *BALANCE]:
    a, b = shares(best, c), shares(people, c)
    print(c)
    for k in sorted(set(a) | set(b)):
        print(f"   {k:24s} {round(a.get(k, 0) * N):3d}  {a.get(k, 0):5.0%}  vs 248: {b.get(k, 0):5.0%}")
