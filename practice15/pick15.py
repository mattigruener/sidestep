"""Pick a 15-person practice set from the 248 non-car commuters, disjoint from the evaluation 40.

Why: to try the detour agent end to end (and see what a rater will face) without running it on, or
looking at, the 40 that raters will judge. Same rules as eval40/pick40.py, plus:
- nobody from eval40/sample40.csv;
- no NHTS diary that the 40 use, where the age x kids quotas allow it (else that cell may reuse one),
  so the practice days don't look like days a rater will later see.

Usage: python3 -I practice15/pick15.py  -> practice15/sample15.csv
"""
import collections
import csv
import random
from pathlib import Path

HERE = Path(__file__).parent
REPO = HERE.parent
SYN = REPO / "data/out/synth"
N, CAP, DRAWS, SEED = 15, 2, 20000, 15

eval40 = {r["pid"]: r for r in csv.DictReader(open(REPO / "eval40/sample40.csv"))}
diaries40 = {r["nhts_donor"] for r in eval40.values()}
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


cells = collections.Counter(p["cell"] for p in people)
raw = {k: v * N / len(people) for k, v in cells.items()}
quota = {k: int(v) for k, v in raw.items()}
for k in sorted(raw, key=lambda k: raw[k] - quota[k], reverse=True)[: N - sum(quota.values())]:
    quota[k] += 1

pool = collections.defaultdict(list)
for p in people:
    if p["pid"] not in bad and p["pid"] not in eval40:
        pool[p["cell"]].append(p)
for cell in quota:
    fresh = [p for p in pool[cell] if p["nhts_donor"] not in diaries40]
    if len({p["nhts_donor"] for p in fresh}) * CAP >= quota[cell] and len(fresh) >= quota[cell]:
        pool[cell] = fresh
    else:
        print(f"cell {cell}: too few diaries outside the 40's, reusing theirs")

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
with open(HERE / "sample15.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(sorted(best, key=lambda r: int(r["pid"])))

print(f"quotas {quota}")
print(f"valid draws {len(draws)} of {DRAWS}; best gap {gap(best):.3f}; distinct diaries "
      f"{len({p['nhts_donor'] for p in best})}; shared with the 40: {len({p['nhts_donor'] for p in best} & diaries40)}")
for c in ["age_band", "kids", *BALANCE]:
    a, b = shares(best, c), shares(people, c)
    print(c)
    for k in sorted(set(a) | set(b)):
        print(f"   {k:24s} {round(a.get(k, 0) * N):3d}  {a.get(k, 0):5.0%}  vs 248: {b.get(k, 0):5.0%}")
