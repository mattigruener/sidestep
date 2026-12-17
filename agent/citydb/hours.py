"""Opening hours: is_open() for the common OSM forms, and city_hours() for the food-permit texts.

Weekday is 0 = Monday ... 6 = Sunday; minute is minutes after midnight. Handled: "24/7";
rules split by ";" (a later rule replaces earlier ones for its days, as in OSM); day lists and
ranges ("Mo-Fr", "Sa,Su", "Fr-Mo"); several ranges ("08:00-12:00,13:00-18:00"); past midnight
("18:00-02:00"); "off"/"closed"; "18:00+" (to midnight); rules without days (every day); PH rules
ignored; "dawn"/"sunrise"/"sunset"/"dusk" read as fixed clock times for the profiles' date (the autumn
equilux, Wed 25 Sep 2030). Anything else (months, week numbers, comments) gives None.
"""
import re

DAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
SUN = {"dawn": 6 * 60 + 7, "sunrise": 6 * 60 + 35, "sunset": 18 * 60 + 37, "dusk": 19 * 60 + 5}   # civil twilight and sun, 25 Sep 2030
DAY = r"(?:Mo|Tu|We|Th|Fr|Sa|Su)"
DAYSEL = re.compile(rf"^{DAY}(?:-{DAY})?(?:,{DAY}(?:-{DAY})?)*$")
TIME = r"(\d{1,2}:\d{2}|dawn|sunrise|sunset|dusk)"
RANGE = re.compile(rf"^{TIME}(?:-{TIME}|(\+))$")


def _minutes(t):
    if t in SUN:
        return SUN[t]
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def _days(sel):
    out = set()
    for part in sel.split(","):
        a, _, b = part.partition("-")
        i = j = DAYS.index(a)
        if b:
            j = DAYS.index(b)
        while True:
            out.add(i)
            if i == j:
                break
            i = (i + 1) % 7
    return out


def week(oh):
    """7 lists of (start, end) minutes (end may pass 1440), or None if the form is unknown."""
    s = (oh or "").strip().strip(";")
    if s == "24/7":
        return [[(0, 1440)]] * 7
    days = [None] * 7
    for rule in re.split(rf";|(?<=[\d+]),\s*(?={DAY}\b|PH\b)", s):
        rule = re.sub(r",PH\b|\bPH,", "", rule.strip())
        if not rule or rule.startswith(("PH", "SH")):
            continue
        sel, _, rest = rule.partition(" ")
        if DAYSEL.match(sel):
            on, spec = _days(sel), rest.replace(" ", "") or "00:00-24:00"
        else:
            on, spec = set(range(7)), rule.replace(" ", "")
        if spec in ("off", "closed"):
            ranges = []
        else:
            ranges = []
            for part in ("00:00-24:00" if spec == "24/7" else spec).split(","):
                m = RANGE.match(part)
                if not m:
                    return None
                a = _minutes(m.group(1))
                b = 1440 if m.group(3) else _minutes(m.group(2))
                ranges.append((a, b if b > a else b + 1440))
        for d in on:
            days[d] = ranges
    if all(d is None for d in days):
        return None
    return [d or [] for d in days]


def is_open(opening_hours, weekday, minute_of_day):
    """True / False, or None when the hours are missing or in a form we don't read."""
    w = week(opening_hours) if opening_hours else None
    if w is None:
        return None
    m = minute_of_day
    return (any(a <= m < b for a, b in w[weekday % 7])
            or any(a <= m + 1440 < b for a, b in w[(weekday - 1) % 7]))


# Food permits give one free-text field per day: "7am-8pm", "6:30 AM - 1:30 PM", "8-6", "Closed", "24 hours".
CITY = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*([ap])?m?\s*(?:-|to)\s*(\d{1,2})(?::(\d{2}))?\s*([ap])?m?$")


def _h24(h, ap):
    h = int(h)
    return h % 12 + 12 if ap == "p" else h % 12 if ap == "a" else h      # bare "12" is noon


def _city_day(text):
    t = str(text).strip().lower().replace(".", "")
    if t in ("closed", "close"):
        return "off"
    if t.startswith("24"):
        return "00:00-24:00"
    m = CITY.match(t)
    if not m:
        return None
    h1, m1, p1, h2, m2, p2 = m.groups()
    a, b = _h24(h1, p1), _h24(h2, p2)
    if not p1 and not p2 and b <= a:
        b += 12                                           # "8-6": morning to evening
    a, b = a * 60 + int(m1 or 0), b * 60 + int(m2 or 0)
    if a == b or a >= 1440 or b > 1440:
        return None
    return f"{a // 60:02d}:{a % 60:02d}-{(b // 60) or 24:02d}:{b % 60:02d}"


def city_hours(per_day):
    """[Monday text, ..., Sunday text] -> "Mo-Fr 07:00-20:00; Sa,Su off", or None if any day fails."""
    parts = [_city_day(t) for t in per_day]
    if None in parts or all(p == "off" for p in parts):
        return None
    out, d = [], 0
    while d < 7:
        e = d
        while e + 1 < 7 and parts[e + 1] == parts[d]:
            e += 1
        sel = DAYS[d] if e == d else f"{DAYS[d]},{DAYS[e]}" if e == d + 1 else f"{DAYS[d]}-{DAYS[e]}"
        out.append(f"{sel} {parts[d]}")
        d = e + 1
    return "; ".join(out)
