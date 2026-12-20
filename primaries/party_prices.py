"""Prices of every traded candidate at each party contest's snapshot, saved to party_prices.csv.

    python3 party_prices.py

Run after list_party_contests.py. For each market in data/party_markets.json:
  Kalshi      best YES bid and ask at the snapshot, and the last trade in the day before, with the
              repo's own functions (../calendar_and_prices/kalshi_prices.py).
  Polymarket  the last trade at or before the snapshot, if it was in the day before, with a trade of
              the "No" side counted as 1 minus its price; and the price Polymarket's history records
              at the snapshot. The minute-by-minute history the paper used was retired in November
              2026; its replacement only returns, for a past moment, the price of a 3- to 12-hour
              bucket that ends before it, so it is kept only as a fallback for long shots.
Finished markets are kept in data/party_prices_done.jsonl, so a run that stops can be started again.
Every API response is kept in data/party_responses.jsonl.gz. Standard library only.
"""

import csv
import gzip
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from itertools import zip_longest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "calendar_and_prices"))
import kalshi_prices as kalshi  # noqa: E402
import polymarket_prices as polymarket  # noqa: E402

DATA = HERE / "data"
MARKETS = DATA / "party_markets.json"
DONE = DATA / "party_prices_done.jsonl"
RAW = DATA / "party_responses.jsonl.gz"
OUT = HERE / "party_prices.csv"
TRADE_WINDOW = timedelta(days=1)
FIELDS = ["platform", "contest_id", "market_id", "candidate", "basket", "won", "snapshot_utc", "yes_bid", "yes_ask",
          "quote_utc", "quote_age_minutes", "last_trade_utc", "last_trade_price", "minutes_since_trade",
          "recorded_price", "recorded_price_utc", "recorded_price_age_minutes", "error"]
DONE_LOCK = threading.Lock()
kalshi.GAP = 0.07  # the repo's 0.15 s is well inside Kalshi's read limit; 429 answers still pause every thread


def minutes_before(snapshot, moment):
    return round((snapshot - moment).total_seconds() / 60, 1)


def kalshi_row(option, snapshot, cutoff):
    settled_early = bool(option.get("settled")) and kalshi.stamp(option["settled"]) < cutoff["markets"]
    market = {"ticker": option["market_id"], "series_ticker": option["series_ticker"]}
    out = {}
    quote = kalshi.quote_at(market, snapshot, settled_early)
    if quote:
        out.update(yes_bid=quote["yes_bid"], yes_ask=quote["yes_ask"], quote_utc=kalshi.utc_text(quote["quote_utc"]),
                   quote_age_minutes=minutes_before(snapshot, quote["quote_utc"]))
    trade = kalshi.last_trade(option["market_id"], snapshot, snapshot < cutoff["trades"])
    if trade:
        out.update(last_trade_utc=kalshi.utc_text(trade[0], seconds=True), last_trade_price=trade[1],
                   minutes_since_trade=minutes_before(snapshot, trade[0]))
    return out


def polymarket_last_trade(option, snapshot):
    """Newest trade at or before the snapshot, as a YES price. The feed runs newest first and ignores time limits."""
    cutoff, earliest = int(snapshot.timestamp()), int((snapshot - TRADE_WINDOW).timestamp())
    filters = {"condition": option["condition_id"], "limit": polymarket.TRADE_PAGE, "taker_only": "true"}
    cursor = None
    for _ in range(polymarket.MAX_TRADE_PAGES):
        try:
            body = polymarket.get(f"{polymarket.DATA_API}/v2/trades", dict(filters, cursor=cursor) if cursor else filters) or {}
        except polymarket.NotFound:
            return None
        trades = [t for t in body.get("data") or [] if t.get("timestamp") is not None and t.get("price") is not None]
        before = [t for t in trades if polymarket.epoch(t["timestamp"]) <= cutoff]
        if before:
            newest = max(before, key=lambda t: polymarket.epoch(t["timestamp"]))
            moment = polymarket.epoch(newest["timestamp"])
            if moment < earliest:
                return None
            price = float(newest["price"])
            if str(newest.get("token_id")) != str(option["token_id"]):
                price = 1 - price
            return datetime.fromtimestamp(moment, timezone.utc), price
        cursor = (body.get("pagination") or {}).get("next_cursor")
        if not cursor or not trades:
            return None
    raise RuntimeError(f"more than {polymarket.MAX_TRADE_PAGES} pages of trades for {option['condition_id']}")


def polymarket_row(option, snapshot):
    out = {}
    try:
        body = polymarket.get(f"{polymarket.DATA_API}/v2/prices-history",
                              {"token_id": option["token_id"], "as_of": int(snapshot.timestamp())})
        points = [p for p in body.get("data") or [] if p.get("price") is not None]
    except polymarket.NotFound:
        points = []
    if points:
        point = max(points, key=lambda p: p["timestamp"])
        moment = datetime.fromtimestamp(polymarket.epoch(point["timestamp"]), timezone.utc)
        out.update(recorded_price=float(point["price"]), recorded_price_utc=polymarket.utc_text(moment),
                   recorded_price_age_minutes=minutes_before(snapshot, moment))
    trade = polymarket_last_trade(option, snapshot)
    if trade:
        out.update(last_trade_utc=polymarket.utc_text(trade[0], seconds=True), last_trade_price=round(trade[1], 6),
                   minutes_since_trade=minutes_before(snapshot, trade[0]))
    return out


def price(job, cutoff, done_log):
    platform, contest_id, snapshot_text, option = job
    snapshot = kalshi.stamp(snapshot_text)
    row = {"platform": platform, "contest_id": contest_id, "market_id": option["market_id"],
           "candidate": option["candidate"], "basket": str(option["basket"]).lower(),
           "won": str(option["won"]).lower(), "snapshot_utc": snapshot_text, "error": ""}
    try:
        row.update(kalshi_row(option, snapshot, cutoff) if platform == "Kalshi" else polymarket_row(option, snapshot))
    except Exception as exc:  # keep going; the row records the error and is tried again next run
        row["error"] = repr(exc)[:300]
    if not row["error"]:
        with DONE_LOCK:
            done_log.write(json.dumps(row) + "\n")
            done_log.flush()
    return row


def main():
    contests = json.loads(MARKETS.read_text())
    done = {}
    if DONE.exists():
        for line in DONE.read_text().splitlines():
            row = json.loads(line)
            done[(row["platform"], row["contest_id"], row["market_id"], row["snapshot_utc"])] = row
    jobs = []
    for key, contest in contests.items():
        platform, contest_id = key.split("|", 1)
        for option in contest["options"]:
            if (platform, contest_id, option["market_id"], contest["snapshot_utc"]) not in done:
                jobs.append((platform, contest_id, contest["snapshot_utc"], option))
    by_platform = [[j for j in jobs if j[0] == p] for p in ("Kalshi", "Polymarket")]
    jobs = [j for pair in zip_longest(*by_platform) for j in pair if j]  # the two APIs are paced separately
    print(f"{sum(len(c['options']) for c in contests.values())} markets in {len(contests)} contests; "
          f"{len(done)} already priced, {len(jobs)} to go", flush=True)

    raw = gzip.open(RAW, "at")
    kalshi.raw_log = polymarket.raw_log = raw
    try:
        try:
            body = kalshi.get("/historical/cutoff", None)
            cutoff = {"markets": kalshi.stamp(body["market_settled_ts"]), "trades": kalshi.stamp(body["trades_created_ts"])}
        except Exception:
            now = datetime.now(timezone.utc)
            cutoff = {"markets": now, "trades": now}
        rows = []
        with DONE.open("a") as done_log, ThreadPoolExecutor(10) as pool:
            for i, row in enumerate(pool.map(lambda job: price(job, cutoff, done_log), jobs), 1):
                rows.append(row)
                if i % 100 == 0 or i == len(jobs):
                    print(f"  {i}/{len(jobs)}", flush=True)
    finally:
        raw.close()

    rows = list(done.values()) + rows
    rows.sort(key=lambda r: (r["platform"], r["contest_id"], r["market_id"]))
    with OUT.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    errors = sum(bool(r["error"]) for r in rows)
    print(f"{len(rows)} markets -> {OUT.name}; {errors} errors" + (" (run again)" if errors else ""))


if __name__ == "__main__":
    main()
