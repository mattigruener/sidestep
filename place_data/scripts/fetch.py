#!/usr/bin/env python3
"""Download the datasets listed in place_data/catalog/datasets.yaml.

Files go to data/raw/place_data/ at the repository root, which the repo's
.gitignore already excludes (like synth/fetch.py's downloads). Set
PLACE_DATA_RAW to put them elsewhere.

Usage (from the repository root):
    python place_data/scripts/fetch.py --list              # show the catalog
    python place_data/scripts/fetch.py --check             # check every source responds
    python place_data/scripts/fetch.py                     # everything except manual/optional
    python place_data/scripts/fetch.py --skip-large        # skip downloads over 30 MB
    python place_data/scripts/fetch.py --signal art        # everything tagged with a signal
    python place_data/scripts/fetch.py --only street_trees,sidewalk_poetry
    python place_data/scripts/fetch.py --include-optional  # also entries marked optional

Each download is recorded in data/raw/place_data/_provenance.json (source URL,
time, size, sha256) so anyone can tell exactly which snapshot they're working from.
Entries with fetch method `local` are committed files in place_data/ and are
only checked, never downloaded.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    import yaml
except ImportError:
    sys.exit("Missing dependency: pip install -r requirements.txt")

ROOT = Path(__file__).resolve().parent.parent          # place_data/
REPO = ROOT.parent                                     # repository root
CATALOG = ROOT / "catalog" / "datasets.yaml"
RAW = Path(os.environ.get("PLACE_DATA_RAW", REPO / "data" / "raw" / "place_data"))
PROVENANCE = RAW / "_provenance.json"
USER_AGENT = "place-data/0.1"
# Main Overpass server first; the mirror is used when the main one is at capacity
# (the mirror's data can lag OpenStreetMap by weeks — check osm3s.timestamp_osm_base).
OVERPASS_URLS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
LARGE_MB = 30
SOCRATA_PAGE = 50_000

EXT = {"geojson": "geojson", "csv": "csv", "json": "json"}


def load_catalog() -> dict:
    with open(CATALOG, encoding="utf-8") as f:
        return yaml.safe_load(f)


def request(url: str, data: bytes | None = None, method: str | None = None, retries: int = 5):
    """GET/POST with exponential backoff (Overpass and Socrata both rate-limit)."""
    delay = 5
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": USER_AGENT})
        try:
            return urllib.request.urlopen(req, timeout=300)
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 504) and attempt < retries - 1:
                print(f"    server busy ({e.code}); retrying in {delay}s")
                time.sleep(delay)
                delay *= 2
                continue
            raise
        except urllib.error.URLError:
            if attempt < retries - 1:
                time.sleep(delay)
                delay *= 2
                continue
            raise


def render_soql(soql: dict) -> dict:
    """Fill {days_ago:N} placeholders with an ISO timestamp."""
    out = {}
    for k, v in soql.items():
        v = str(v)
        while "{days_ago:" in v:
            start = v.index("{days_ago:")
            end = v.index("}", start)
            days = int(v[start + 10 : end])
            stamp = (dt.datetime.now() - dt.timedelta(days=days)).strftime("%Y-%m-%dT00:00:00")
            v = v[:start] + stamp + v[end + 1 :]
        out[k] = v
    return out


def source_urls(entry: dict, sources: dict) -> list[str]:
    """Return the URL(s) used to fetch an entry (Socrata queries are paged)."""
    f = entry["fetch"]
    m = f["method"]
    if m == "github":
        return [sources["github"] + urllib.parse.quote(f["path"])]
    if m == "url":
        return [f["url"]]
    if m == "socrata":
        if "soql" not in f:
            return [f"{sources['socrata']}api/views/{f['id']}/rows.csv?accessType=DOWNLOAD"]
        return [f"{sources['socrata']}resource/{f['id']}.csv"]
    if m == "overpass":
        return list(OVERPASS_URLS)
    return []


def out_path(entry: dict) -> Path:
    f = entry["fetch"]
    if f["method"] == "url":
        if "?" in f["url"]:  # a query (e.g. an ArcGIS FeatureServer) has no usable file name
            return RAW / f"{entry['id']}.{EXT.get(entry['format'], 'dat')}"
        name = f["url"].rsplit("/", 1)[-1]
        return RAW / f"{entry['id']}__{name}"
    if f["method"] == "socrata":
        return RAW / f"{entry['id']}.csv"
    if f["method"] == "overpass":
        return RAW / f"{entry['id']}.json"
    return RAW / f"{entry['id']}.{EXT.get(entry['format'], 'dat')}"


def stream_to(resp, dest: Path, mode: str = "wb", skip_first_line: bool = False) -> int:
    n = 0
    with open(dest, mode) as fh:
        first = True
        for chunk in iter(lambda: resp.read(1 << 20), b""):
            if skip_first_line and first:
                nl = chunk.find(b"\n")
                chunk = chunk[nl + 1 :] if nl >= 0 else b""
            first = False
            fh.write(chunk)
            n += len(chunk)
    return n


def fetch_socrata_query(base_url: str, soql: dict, dest: Path) -> int:
    """Page through a SoQL query, concatenating CSV pages (header kept once)."""
    params = render_soql(soql)
    offset, total = 0, 0
    tmp = dest.with_suffix(".part")
    tmp.unlink(missing_ok=True)
    while True:
        q = dict(params, **{"$limit": SOCRATA_PAGE, "$offset": offset})
        url = base_url + "?" + urllib.parse.urlencode(q)
        with request(url) as resp:
            page = resp.read()
        lines = page.count(b"\n") - 1  # minus header
        if offset > 0:
            page = page[page.find(b"\n") + 1 :]
        with open(tmp, "ab") as fh:
            fh.write(page)
        total += len(page)
        if lines < SOCRATA_PAGE:
            break
        offset += SOCRATA_PAGE
        print(f"    fetched {offset:,} rows…")
    tmp.replace(dest)
    return total


def fetch(entry: dict, sources: dict) -> dict:
    f = entry["fetch"]
    dest = out_path(entry)
    url = source_urls(entry, sources)[0]
    if f["method"] == "socrata" and "soql" in f:
        size = fetch_socrata_query(url, f["soql"], dest)
    elif f["method"] == "overpass":
        body = urllib.parse.urlencode({"data": f["query"]}).encode()
        for i, url in enumerate(OVERPASS_URLS):
            try:
                with request(url, data=body, method="POST", retries=3) as resp:
                    size = stream_to(resp, dest)
                if dest.read_bytes()[:1] == b"{":
                    break
            except urllib.error.HTTPError:
                if i == len(OVERPASS_URLS) - 1:
                    raise
            print("    main Overpass server unavailable; trying mirror")
        else:
            raise RuntimeError("no Overpass server returned JSON")
    else:
        with request(url) as resp:
            size = stream_to(resp, dest)
    sha = hashlib.sha256(dest.read_bytes()).hexdigest()
    return {
        "file": dest.name,
        "source": url,
        "fetched_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "bytes": size,
        "sha256": sha,
        "license": entry.get("license"),
        "tier": entry.get("tier"),
    }


def check(entry: dict, sources: dict) -> str:
    """Lightweight reachability check (HEAD, or 1-row query) without downloading."""
    f = entry["fetch"]
    if f["method"] == "manual":
        return "manual"
    if f["method"] == "local":
        path = ROOT / f["path"]
        return f"ok  (committed: place_data/{f['path']})" if path.exists() else f"FAIL missing place_data/{f['path']}"
    url = source_urls(entry, sources)[0]
    try:
        if f["method"] == "socrata":
            with request(f"{sources['socrata']}api/views/{f['id']}.json") as r:
                meta = json.load(r)
            return f"ok  (updated {dt.datetime.fromtimestamp(meta.get('rowsUpdatedAt', 0)):%Y-%m-%d})"
        if f["method"] == "overpass":
            with request("https://overpass-api.de/api/status") as r:
                return "ok  (overpass status reachable)"
        with request(url, method="HEAD") as r:
            mb = int(r.headers.get("Content-Length", 0)) / 1e6
            return f"ok  ({mb:.1f} MB)"
    except Exception as e:  # noqa: BLE001
        return f"FAIL {e}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", help="comma-separated dataset ids")
    ap.add_argument("--signal", help="fetch datasets tagged with this signal")
    ap.add_argument("--tier", help="city,state,federal,nonprofit,crowdsourced (comma-separated)")
    ap.add_argument("--skip-large", action="store_true")
    ap.add_argument("--include-optional", action="store_true")
    args = ap.parse_args()

    cat = load_catalog()
    sources, entries = cat["sources"], cat["datasets"]

    if args.only:
        wanted = set(args.only.split(","))
        unknown = wanted - {e["id"] for e in entries}
        if unknown:
            sys.exit(f"Unknown ids: {', '.join(sorted(unknown))}")
        entries = [e for e in entries if e["id"] in wanted]
    else:
        if args.signal:
            entries = [e for e in entries if args.signal in e["signals"]]
        if args.tier:
            tiers = set(args.tier.split(","))
            entries = [e for e in entries if e["tier"] in tiers]
        if not args.include_optional:
            entries = [e for e in entries if not e.get("optional")]

    if args.list:
        for e in entries:
            flag = " (optional)" if e.get("optional") else ""
            print(f"{e['id']:<36} {e['tier']:<12} {e['fetch']['method']:<9} {str(e.get('size_mb', '?')):>6} MB  {','.join(e['signals'])}{flag}")
        print(f"\n{len(entries)} datasets")
        return

    if args.check:
        bad = 0
        for e in entries:
            status = check(e, sources)
            bad += status.startswith("FAIL")
            print(f"{e['id']:<36} {status}")
        sys.exit(1 if bad else 0)

    RAW.mkdir(parents=True, exist_ok=True)
    prov = json.loads(PROVENANCE.read_text()) if PROVENANCE.exists() else {}
    manual, failed = [], []
    for e in entries:
        if e["fetch"]["method"] == "manual":
            manual.append(e)
            continue
        if e["fetch"]["method"] == "local":
            continue  # committed in place_data/, nothing to download
        size = e.get("size_mb") or 0
        if args.skip_large and isinstance(size, (int, float)) and size > LARGE_MB:
            print(f"skip  {e['id']} (~{size} MB, --skip-large)")
            continue
        print(f"fetch {e['id']} …")
        try:
            prov[e["id"]] = fetch(e, sources)
            print(f"      → {RAW / prov[e['id']]['file']} ({prov[e['id']]['bytes'] / 1e6:.1f} MB)")
        except Exception as ex:  # noqa: BLE001
            failed.append(e["id"])
            print(f"      FAILED: {ex}")
        PROVENANCE.write_text(json.dumps(prov, indent=2, sort_keys=True))

    if manual:
        print("\nThese need a manual step (see catalog `fetch.instructions`):")
        for e in manual:
            print(f"  - {e['id']}: {e['page']}")
    if failed:
        print(f"\nFailed: {', '.join(failed)} — rerun with --only {','.join(failed)}")
        sys.exit(1)


if __name__ == "__main__":
    main()
