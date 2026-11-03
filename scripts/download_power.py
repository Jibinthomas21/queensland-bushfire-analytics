"""
Download daily weather for every 0.5-degree grid cell over Queensland from the
NASA POWER API (https://power.larc.nasa.gov) and save one CSV per cell.

Run this ONCE on your laptop (or a small VM). It is resumable: cells that
already have a CSV are skipped, so you can stop and restart it safely.

Usage:
    # Default: 2018-10-01 to 2025-12-31 (3 months lead-in for 90-day rain features), output to data/raw/power/
    python download_power.py

    # Custom range / output folder / number of parallel requests
    python download_power.py --start 20181001 --end 20251231 --out data/raw/power --workers 4

    # Just print how many grid cells would be downloaded (no requests made)
    python download_power.py --dry-run

Output:
    data/raw/power/grid_cells.csv            -> cell_id, cell_lat, cell_lon for every cell
    data/raw/power/power_<cell_id>.csv       -> one file per cell:
        cell_id, cell_lat, cell_lon, date, T2M, T2M_MAX, T2M_MIN, RH2M,
        WS10M, WS10M_MAX, PRECTOTCORR, GWETTOP, ALLSKY_SFC_SW_DWN
    Missing values from POWER (-999) are written as empty cells.
"""

import argparse
import csv
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

# Grid resolution in degrees. 0.5 roughly matches POWER's native weather
# resolution, so finer cells would just repeat the same weather values.
GRID_RES = 0.5

# Weather variables to request (POWER "AG" community names).
#   T2M / T2M_MAX / T2M_MIN : air temperature at 2 m (deg C), daily mean/max/min
#   RH2M                    : relative humidity at 2 m (%)
#   WS10M / WS10M_MAX       : wind speed at 10 m (m/s), daily mean/max
#   PRECTOTCORR             : precipitation (mm/day)
#   GWETTOP                 : surface soil wetness (0 = dry, 1 = saturated)
#   ALLSKY_SFC_SW_DWN       : solar radiation at the surface (MJ/m^2/day)
PARAMETERS = [
    "T2M", "T2M_MAX", "T2M_MIN", "RH2M",
    "WS10M", "WS10M_MAX", "PRECTOTCORR", "GWETTOP", "ALLSKY_SFC_SW_DWN",
]

POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"

# Approximate outline of Queensland as (lon, lat) points, used to drop grid
# cells that are in the ocean or in other states. It is deliberately simple:
# accurate to roughly one grid cell, which is all we need here.
QLD_POLYGON = [
    (138.0, -16.5), (138.0, -26.0), (141.0, -26.0), (141.0, -29.0),
    (148.9, -29.0), (151.0, -28.6), (153.6, -28.2), (153.2, -26.0),
    (151.9, -24.0), (150.0, -22.0), (146.9, -19.2), (145.8, -16.9),
    (144.5, -14.5), (143.5, -12.5), (142.5, -10.7), (141.6, -12.0),
    (141.5, -15.0), (140.9, -17.4), (139.5, -17.5), (138.0, -16.5),
]


# ---------------------------------------------------------------------------
# Grid helpers
# ---------------------------------------------------------------------------

def point_in_polygon(lon, lat, polygon):
    """Ray-casting test: is (lon, lat) inside the polygon?"""
    inside = False
    n = len(polygon)
    for i in range(n):
        x1, y1 = polygon[i]
        x2, y2 = polygon[(i + 1) % n]
        if (y1 > lat) != (y2 > lat):
            x_cross = x1 + (lat - y1) * (x2 - x1) / (y2 - y1)
            if lon < x_cross:
                inside = not inside
    return inside


def cell_id(lat, lon):
    """Stable text id for a cell centre, e.g. 's27.25_e152.75' -> lat -27.25, lon 152.75."""
    return f"s{abs(lat):.2f}_e{lon:.2f}"


def build_grid():
    """Return a list of (cell_id, centre_lat, centre_lon) covering Queensland.

    Cell centres sit at x.25 / x.75. This MUST match the snapping formula
    used in build_dataset.py: floor(v / 0.5) * 0.5 + 0.25.
    """
    lons = [x for x in (p[0] for p in QLD_POLYGON)]
    lats = [y for y in (p[1] for p in QLD_POLYGON)]
    lat_min = math.floor(min(lats) / GRID_RES) * GRID_RES
    lat_max = math.ceil(max(lats) / GRID_RES) * GRID_RES
    lon_min = math.floor(min(lons) / GRID_RES) * GRID_RES
    lon_max = math.ceil(max(lons) / GRID_RES) * GRID_RES

    cells = []
    lat = lat_min + GRID_RES / 2
    while lat < lat_max:
        lon = lon_min + GRID_RES / 2
        while lon < lon_max:
            if point_in_polygon(lon, lat, QLD_POLYGON):
                cells.append((cell_id(lat, lon), round(lat, 2), round(lon, 2)))
            lon += GRID_RES
        lat += GRID_RES
    return cells


# ---------------------------------------------------------------------------
# Download
# ---------------------------------------------------------------------------

def fetch_cell(cid, lat, lon, start, end, out_dir, retries=5):
    """Download one cell's daily weather and write it as a CSV. Returns a status string."""
    out_path = os.path.join(out_dir, f"power_{cid}.csv")
    if os.path.exists(out_path):
        return f"skip {cid} (already downloaded)"

    query = urllib.parse.urlencode({
        "parameters": ",".join(PARAMETERS),
        "community": "AG",
        "latitude": lat,
        "longitude": lon,
        "start": start,
        "end": end,
        "format": "JSON",
        "time-standard": "LST",  # local solar time, so a "day" is a local day
    })
    url = f"{POWER_URL}?{query}"

    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(url, timeout=120) as resp:
                payload = json.load(resp)
            break
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            if attempt == retries:
                return f"FAIL {cid}: {exc}"
            time.sleep(5 * attempt)  # back off: 5s, 10s, 15s, ...

    data = payload["properties"]["parameter"]       # {param: {YYYYMMDD: value}}
    fill = payload.get("header", {}).get("fill_value", -999.0)
    dates = sorted(data[PARAMETERS[0]].keys())

    # Write to a temp file first, then rename, so a crash never leaves a
    # half-written CSV that would be skipped on the next run.
    tmp_path = out_path + ".part"
    with open(tmp_path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "cell_lat", "cell_lon", "date"] + PARAMETERS)
        for d in dates:
            row = [cid, lat, lon, f"{d[:4]}-{d[4:6]}-{d[6:]}"]
            for p in PARAMETERS:
                v = data[p].get(d)
                row.append("" if v is None or v == fill else v)
            w.writerow(row)
    os.replace(tmp_path, out_path)
    return f"ok   {cid} ({len(dates)} days)"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--start", default="20181001", help="first day, YYYYMMDD")
    ap.add_argument("--end", default="20251231", help="last day, YYYYMMDD")
    ap.add_argument("--out", default="data/raw/power", help="output folder")
    ap.add_argument("--workers", type=int, default=4,
                    help="parallel requests; keep this small to be polite to NASA's servers")
    ap.add_argument("--dry-run", action="store_true", help="only print the grid size")
    args = ap.parse_args()

    cells = build_grid()
    print(f"{len(cells)} grid cells at {GRID_RES} deg over Queensland")
    if args.dry_run:
        return

    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "grid_cells.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cell_id", "cell_lat", "cell_lon"])
        w.writerows(cells)

    failed = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(fetch_cell, cid, lat, lon, args.start, args.end, args.out)
                   for cid, lat, lon in cells]
        for i, fut in enumerate(as_completed(futures), 1):
            msg = fut.result()
            failed += msg.startswith("FAIL")
            print(f"[{i}/{len(cells)}] {msg}", flush=True)

    if failed:
        print(f"\n{failed} cells failed. Re-run the same command to retry only those.")
        sys.exit(1)
    print("\nAll cells downloaded.")


if __name__ == "__main__":
    main()
