"""Price the Polymarket midterm contests that were not priced on 10 November, and merge them with the 10 November prices.

    python3 polymarket_prices_v2.py

Why: Polymarket retired the CLOB price-history endpoint (it answers 410 Gone), so polymarket_prices.py can no longer
price anything. The replacement is the Data API's /v2/prices-history. It keeps 1-minute prices for about 7 days and
5-minute prices for about 60 days, so a snapshot from 3 November can only be priced in 5-minute buckets now.

What it does
  Reads   midterm_polymarket_prices_nov10.csv   the committed 10 November prices (1-minute, from the old endpoint)
          midterm_calendar.csv, ../cleaning/midterm_polymarket_binary.json   as polymarket_prices.py --midterms does
  Prices  only the contests missing from the 10 November file (they had not settled then), with the same rules as
          polymarket_prices.py, except that the price is the last 5-minute bucket starting at or before the snapshot
          (then hourly over 2 days). A bucket's price is the price at its start. price_minutes is 5 for these rows.
          The point stamped at the end of the window (resolution 0) is the current price, not history: it is dropped.
  Writes  midterm_polymarket_prices.csv   10 November rows unchanged, plus the newly priced contests
          raw/midterm_polymarket_responses_v2.jsonl.gz   every API response of this run
Writes nothing if any new row has an error; run it again. Standard library only.
"""

import csv
import gzip
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

if "--midterms" not in sys.argv:
    sys.argv.append("--midterms")
import polymarket_prices as pp

HERE = Path(__file__).resolve().parent
OLD = HERE / "midterm_polymarket_prices_nov10.csv"
RAW_V2 = HERE / "raw" / "midterm_polymarket_responses_v2.jsonl.gz"
V2 = f"{pp.DATA_API}/v2/prices-history"
PRICE_SEARCH_V2 = [(300, timedelta(hours=6)), (3600, timedelta(days=2))]  # (bucket seconds, how far back)


def price_at_v2(token, snapshot):
    cutoff = pp.unix(snapshot)
    for bucket, lookback in PRICE_SEARCH_V2:
        try:
            body = pp.get(V2, {"token_id": token, "start": pp.unix(snapshot - lookback),
                               "end": cutoff + bucket, "bucket_seconds": bucket})
        except pp.NotFound:
            continue
        points = []
        for p in body.get("data") or []:
            seconds = p.get("resolution_seconds")
            seconds = bucket if seconds is None else seconds
            price = pp.number(p.get("price"))
            if p.get("timestamp") is None or price is None or seconds <= 0:  # resolution 0 = current price: skip
                continue
            if int(p["timestamp"]) <= cutoff:
                points.append((int(p["timestamp"]), price))
        if points:
            moment, price = max(points)
            return datetime.fromtimestamp(moment, timezone.utc), price, bucket // 60
    return None


def main():
    with OLD.open(newline="") as handle:
        old_rows = list(csv.DictReader(handle))
    done = {r["contest_id"] for r in old_rows}
    with pp.CALENDAR.open(newline="") as handle:
        snapshots = {r["contest_id"]: pp.stamp(r["snapshot_utc"]) for r in csv.DictReader(handle)
                     if r["platform"] == "Polymarket"}
    events = [e for e in json.loads(pp.EVENTS.read_text()) if str(e["id"]) in snapshots and str(e["id"]) not in done]
    missing = set(snapshots) - done - {str(e["id"]) for e in events}
    if missing:
        raise SystemExit(f"{len(missing)} calendar contests are not in {pp.EVENTS.name}, e.g. {sorted(missing)[:3]}")
    jobs = [(str(e["id"]), snapshots[str(e["id"])], e) for e in events]
    print(f"{len(done)} contests already priced on 10 November; pricing {len(jobs)} new ones")

    pp.price_at = price_at_v2  # contest_rows looks the function up in the module
    RAW_V2.parent.mkdir(exist_ok=True)
    pp.raw_log = gzip.open(RAW_V2, "wt")
    new_rows = []
    try:
        with ThreadPoolExecutor(4) as pool:
            for contest in pool.map(pp.contest_rows, jobs):
                new_rows += contest
    finally:
        pp.raw_log.close()

    errors = [r for r in new_rows if r["error"]]
    if errors:
        raise SystemExit(f"{len(errors)} new rows have errors, e.g. {errors[0]['error']}; nothing written, run again")
    rows = old_rows + new_rows
    order = {"candidate": 0, "basket": 1}
    rows.sort(key=lambda r: (int(r["contest_id"]) if r["contest_id"].isdigit() else 0, r["contest_id"],
                             order[r["role"]], r["market_id"], r["candidate"]))
    with pp.OUT.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=pp.FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    priced = sum(1 for r in new_rows if r.get("price") is not None)
    print(f"{len(rows)} options -> {pp.OUT.name} ({len(old_rows)} from 10 November, {len(new_rows)} new, "
          f"{priced} of the new ones with a 5-minute price)")


if __name__ == "__main__":
    main()
