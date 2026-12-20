"""Settled party-leadership and caucus contests that the repo's election pulls missed, saved to data/.

    python3 pull_extra.py

The election pulls in ../pull/ kept markets tagged as elections. Leadership votes in Congress and some
party leadership races abroad were tagged as politics instead, so they are fetched here by series
(Kalshi) or event id (Polymarket). Writes
    data/kalshi_extra.json       a list of Kalshi markets, the fields of ../pull/data/kalshi_elections.json
    data/polymarket_extra.json   a list of Polymarket events with their markets
Standard library only.
"""

import gzip
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "data"
KALSHI = "https://api.elections.kalshi.com/trade-api/v2"
GAMMA = "https://gamma-api.polymarket.com"
HEADERS = {"User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
           "Accept": "application/json", "Accept-Encoding": "gzip"}

KALSHI_SERIES = ["KXSENMAJORITY", "KXSENMINORITY", "KXHOUSEMINORITY", "KXONTLIBLEAD"]
POLYMARKET_EVENTS = [
    "14366",    # House Republican Conference chair, November 2024
    "14577",    # DNC chair, February 2025
    "16424",    # Liberal Party of Canada leader, March 2025
    "22821",    # Democratic Party of Korea presidential candidate, April 2025
    "22453",    # People Power Party presidential candidate, May 2025
    "10570",    # Baltimore mayoral Democratic primary, May 2024
    "10229",    # Maryland Senate Democratic primary, May 2024
    "942438",   # Ontario Liberal Party leader, November 2026
    "1071160",  # Senate Republican leader of the next Congress, November 2026
    "1274386",  # House Republican leader of the next Congress, November 2026
    "1303557",  # House Democratic leader of the next Congress, November 2026
]


def get(url, params=None):
    url += f"?{urllib.parse.urlencode(params)}" if params else ""
    for attempt in range(8):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=60) as response:
                body = response.read()
            return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)
        except urllib.error.HTTPError as exc:
            if exc.code not in (403, 429, 500, 502, 503, 504) or attempt == 7:
                raise
        except (OSError, ValueError):
            if attempt == 7:
                raise
        time.sleep(min(60, 2 ** attempt))


def kalshi_markets(series):
    """Settled markets of a series; markets settled long ago are only on the historical endpoint."""
    for path, status in (("/markets", {"status": "settled"}), ("/historical/markets", {})):
        markets, cursor = [], None
        while True:
            params = {"series_ticker": series, "limit": 1000, **status}
            if cursor:
                params["cursor"] = cursor
            body = get(f"{KALSHI}{path}", params)
            markets += [dict(m, series_ticker=series) for m in body.get("markets") or []
                        if m.get("result") in ("yes", "no")]
            cursor = body.get("cursor")
            if not cursor or not body.get("markets"):
                break
        if markets:
            return markets
    return []


def main():
    DATA.mkdir(exist_ok=True)
    kalshi = [m for series in KALSHI_SERIES for m in kalshi_markets(series)]
    (DATA / "kalshi_extra.json").write_text(json.dumps(kalshi))
    events = [get(f"{GAMMA}/events/{event_id}") for event_id in POLYMARKET_EVENTS]
    (DATA / "polymarket_extra.json").write_text(json.dumps(events))
    print(f"{len(kalshi)} Kalshi markets in {len({m['event_ticker'] for m in kalshi})} events, "
          f"{len(events)} Polymarket events -> data/")


if __name__ == "__main__":
    main()
