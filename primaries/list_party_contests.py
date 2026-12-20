"""Every settled contest inside a party (primaries, caucuses, leadership votes), with a snapshot time.

    python3 list_party_contests.py

Reads   ../pull/data/kalshi_elections.json, ../pull/data/polymarket_elections.json   the repo's pulls
        data/kalshi_extra.json, data/polymarket_extra.json                         from pull_extra.py
        party_votes.csv                       hand-dated contests: abroad, leadership votes, US primaries
                                              before 2026 and 2026 special primaries, plus explicit drops
        ../calendar_and_prices/us_primary_dates_2026.csv   FEC table of 2026 primary and runoff dates
Writes  party_calendar.csv    one row per contest found, kept or not, with the reason
        data/party_markets.json   the markets of each kept contest, for party_prices.py

A contest is a set of markets with exactly one winner where every option is a candidate (or an
"other" basket). US primaries are found by title ("... be the Democratic nominee for ...",
"... Republican Primary Winner"); markets about margins, rounds, turnout, matchups or several
nominees are left out, as are top-two and top-four primaries (two or more winners) and presidential
nominations (no single vote day). Contests outside US primaries come only from party_votes.csv.

Snapshot (the moment each contest is priced):
  US primaries   as in the paper: 17:00 in the easternmost time zone among the states voting that day.
                 2026 primaries take the latest FEC primary or runoff date in the state on or before
                 the day the winner's market closed, as in the paper.
  Party votes    12:00 local time on the day before the result was announced (votes by members,
                 delegates or legislators, which have no polls closing), or 12:00 on the last voting
                 day for direct primaries abroad (France, Likud), whose results come that evening.
Standard library only.
"""

import collections
import csv
import json
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "calendar_and_prices"))
from build_calendar import OTHER_STATES_VOTING, STATE_TZ, STATES, TICKER_STATE, snapshot_us, state_of  # noqa: E402

DATA = HERE / "data"
FEC = ROOT / "calendar_and_prices" / "us_primary_dates_2026.csv"
MAX_DAYS_TO_RESOLVE = 60  # a 2026 market that closed longer after the last vote is left undated

NOMINEE = re.compile(r"\b(?:democratic|republican|gop|dem)\w*\s+(?:nominee|nomination|primary|mayoral nominee)\b"
                     r"|\bnominee for\b|\bprimary winner\b|\bprimary\?$|runoff primary for", re.I)
NOT_A_WINNER_MARKET = re.compile(
    r"first round|1st round|\bMOV\b|margin|outright|concede|recount|flip|borough|top-two|top-four|top two|"
    r"primary winners|final round|second place|third|get second|turnout|total vote|drop out|AIPAC|lose their|"
    r"percent|% of|matchup|\bAND\b|be the nominees|VP|vice|presiden|\[single|placement|win the most|"
    r"first primary|combo|beat|place first|finish \d|finishing order|advanc|county|vote share", re.I)
NOT_A_WINNER_TICKER = re.compile(r"MATCHUP|COMBO|OUTCOME|TURNOUT|DIFF|CONCEDE|1ROUND|FIRSTROUND|THIRDPLACE|"
                                 r"SECOND|LOSEPRIMARY|PRIMARYSTATE|OUTRIGHT|DROPOUT|AIPAC|^KXMOV|VOTEPRIMARY|"
                                 r"VOTEPERCENT|^PRES|PRESNOM|NOMINEE-|PLACE|FIRST\d|EXACT|TOP3|2ND|3RD|ADVANCE|^KXAKSEN1")
BASKET = re.compile(r"^(?:other|another|someone else|any other|none of|field|no one|nobody)", re.I)
COUNTRY_CODE = {"United States": "US", "United Kingdom": "UK", "Japan": "JP", "Taiwan": "TW", "Canada": "CA",
                "Germany": "DE", "South Korea": "KR", "France": "FR", "Israel": "IL"}

OFFICES = [  # first match wins
    (r"governor", "Governor", r"lt\.? governor|lieutenant"),
    (r"lt\.? governor|lieutenant|attorney general|secretary of state|treasurer|superintendent|commissioner|"
     r"auditor|comptroller|controller|labor|insurance|public service", "Other statewide", None),
    (r"senate", "Senate", r"state senate"),
    (r"\b[A-Z]{2}-(?:\d+|AL)\b|congressional|house", "House", None),
    (r"mayor|council|state senate|state house|county|district attorney", "Local", None),
]


def read_csv(path):
    with Path(path).open(newline="") as handle:
        return list(csv.DictReader(handle))


def stamp(text):
    text = text.strip().replace("Z", "+00:00").replace(" ", "T", 1)
    if re.search(r"[+-]\d\d$", text):
        text += ":00"
    text = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], text)
    moment = datetime.fromisoformat(text)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def traded(option):
    """Polymarket leaves the volume out for many markets that did trade; only a recorded 0 counts as untraded."""
    return option["volume"] is None or option["volume"] > 0


def as_list(value):
    return json.loads(value) if isinstance(value, str) else list(value or [])


def utc_text(moment):
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def kalshi_contests():
    markets = {}
    for path in (ROOT / "pull" / "data" / "kalshi_elections.json", DATA / "kalshi_extra.json"):
        for market in json.loads(path.read_text()):
            markets[market["ticker"]] = market
    events = collections.defaultdict(list)
    for market in markets.values():
        if market.get("result") in ("yes", "no"):
            events[market["event_ticker"]].append(market)
    for ticker, group in events.items():
        options = [{
            "market_id": m["ticker"], "series_ticker": m.get("series_ticker", ""), "candidate": m.get("yes_sub_title") or m["ticker"],
            "won": m["result"] == "yes", "volume": number(m.get("volume_fp")), "opened": m["open_time"],
            "closed": m.get("close_time"), "settled": m.get("settlement_ts") or m.get("close_time"),
            "basket": bool(BASKET.match(m.get("yes_sub_title") or "")),
        } for m in group]
        yield {"platform": "Kalshi", "contest_id": ticker, "title": group[0]["title"].strip(), "options": options,
               "volume": sum(o["volume"] or 0 for o in options if not o["basket"])}


def polymarket_contests():
    events = {}
    for path in (ROOT / "pull" / "data" / "polymarket_elections.json", DATA / "polymarket_extra.json"):
        for event in json.loads(path.read_text()):
            events[str(event["id"])] = event
    for event_id, event in events.items():
        if not event.get("closed") or not event.get("markets"):
            continue
        options = []
        for m in event["markets"]:
            outcomes = [o.lower() for o in as_list(m.get("outcomes"))]
            if "yes" not in outcomes or not m.get("clobTokenIds"):
                continue
            yes = outcomes.index("yes")
            prices = as_list(m.get("outcomePrices"))
            name = m.get("groupItemTitle") or m.get("question") or ""
            options.append({
                "market_id": str(m["id"]), "candidate": name, "won": number(prices[yes]) == 1 if prices else False,
                "volume": number(m.get("volumeNum")), "opened": m.get("startDate") or m.get("createdAt"),
                "closed": m.get("closedTime"), "settled": m.get("closedTime"),
                "token_id": as_list(m["clobTokenIds"])[yes], "condition_id": m["conditionId"],
                "basket": bool(BASKET.match(name)),
            })
        yield {"platform": "Polymarket", "contest_id": event_id, "title": event["title"].strip(), "options": options,
               "volume": number(event.get("volume")) or sum(o["volume"] or 0 for o in options)}


def us_state(contest):
    """The ticker first: Kalshi event titles name a candidate, and some names are city names (Charlotte)."""
    for pattern in TICKER_STATE:
        found = re.match(pattern, contest["contest_id"])
        if found and found.group(1) in STATES:
            return found.group(1)
    title = contest["title"].replace("M0-", "MO-")
    if re.search(r"\bD\.?C\.?\b|\bDC Delegate", title):
        return "DC"
    return state_of(title, contest["contest_id"]) or ""


def office_of(text):
    for pattern, office, unless in OFFICES:
        if re.search(pattern, text, re.I) and not (unless and re.search(unless, text, re.I)):
            return office
    return "Other"


def party_of(contest):
    """From the title, else from a Kalshi ticker part ending in D or R (KXSENATETXD-26, KXTXPRIMARY-38D26)."""
    if re.search(r"democrat|\bdem\b", contest["title"], re.I):
        return "Democratic"
    if re.search(r"republican|\bGOP\b|\brep\b", contest["title"], re.I):
        return "Republican"
    for part in contest["contest_id"].split("-")[:2]:
        found = re.search(r"[0-9A-Z]([DR])(?:\d\d)?$", part)
        if found:
            return {"D": "Democratic", "R": "Republican"}[found.group(1)]
    return ""


def is_us_primary(contest):
    if contest["platform"] == "Kalshi" and NOT_A_WINNER_TICKER.search(contest["contest_id"]):
        return False
    return bool(NOMINEE.search(contest["title"])) and not NOT_A_WINNER_MARKET.search(contest["title"])


def main():
    hand = {(r["platform"], r["contest_id"]): r for r in read_csv(HERE / "party_votes.csv")}
    fec = collections.defaultdict(list)
    for row in read_csv(FEC):
        fec[row["state"]].append((date.fromisoformat(row["date"]), f"{row['type']} {row['note']}".strip()))

    rows, kept = [], {}
    for contest in [*kalshi_contests(), *polymarket_contests()]:
        key = (contest["platform"], contest["contest_id"])
        info = hand.get(key)
        if info is None and not is_us_primary(contest):
            continue
        options = contest["options"]
        winners = [o for o in options if o["won"]]
        traded_options = [o for o in options if traded(o)]
        winner_close = stamp(winners[0]["closed"]) if len(winners) == 1 and winners[0]["closed"] else None
        row = {"platform": contest["platform"], "contest_id": contest["contest_id"], "title": contest["title"],
               "group": "US primary", "selectorate": "Primary voters", "country": "United States",
               "state": us_state(contest), "party": party_of(contest),
               "office": office_of(contest["title"]), "election_key": "", "election_date": "", "snapshot_utc": "",
               "how_dated": "", "source": "", "markets": len(options), "traded_markets": len(traded_options),
               "volume": round(contest["volume"], 2),
               "winner": winners[0]["candidate"] if len(winners) == 1 else "",
               "winner_market_closed": utc_text(winner_close) if winner_close else "", "kept": "false", "reason": ""}
        rows.append(row)

        if info and info["group"] == "drop":
            row["reason"] = f"drop: {info['note']}"
            continue
        if len(winners) != 1:
            row["reason"] = f"drop: {len(winners)} winners (top-two or top-four primary, or unresolved)"
            continue
        if len([o for o in traded_options if not o["basket"]]) < 2:
            row["reason"] = "drop: fewer than two candidates traded"
            continue

        if info:
            row.update({k: info[k] for k in ("group", "selectorate", "country", "party", "office") if info[k]})
            row["state"] = info["state"] or (row["state"] if row["country"] == "United States" else "")
            row.update(election_date=info["vote_date"], how_dated=f"listed: {info['note']}", source=info["source"])
            if info["snapshot_local"]:
                local = datetime.fromisoformat(info["snapshot_local"]).replace(tzinfo=ZoneInfo(info["timezone"]))
                row["snapshot_utc"] = utc_text(local)
        else:
            state = row["state"]
            if state not in fec or winner_close is None:
                row["reason"] = "drop: no state or primary date found"
                continue
            dates = sorted((d, note) for d, note in fec[state] if d <= winner_close.date())
            if not dates or (winner_close.date() - dates[-1][0]).days > MAX_DAYS_TO_RESOLVE:
                row["reason"] = "drop: market resolved before any 2026 primary vote in the state"
                continue
            chosen, note = dates[-1]
            row.update(election_date=str(chosen), source=FEC.name,
                       how_dated=f"FEC 2026 {state} {note}; latest vote before the winner's market closed")
        code = COUNTRY_CODE[row["country"]]
        row["election_key"] = f"{code}-{row['election_date']}"
        kept[key] = (row, contest)

    # US snapshots need every state voting that day.
    states_by_day = collections.defaultdict(set)
    for row, _ in kept.values():
        if row["group"] == "US primary" and row["state"] in STATE_TZ:
            states_by_day[row["election_date"]].add(row["state"])
    for state, entries in fec.items():
        for d, _ in entries:
            states_by_day[str(d)].add(state)
    for d, states in OTHER_STATES_VOTING.items():
        states_by_day[d].update(states.split())

    markets_out = {}
    for key, (row, contest) in kept.items():
        if row["group"] == "US primary":
            if row["state"] not in STATE_TZ:
                row["reason"] = "drop: no US state"
                continue
            _, local = snapshot_us(date.fromisoformat(row["election_date"]), states_by_day[row["election_date"]])
            row["snapshot_utc"] = utc_text(local)
        snapshot = stamp(row["snapshot_utc"])
        winner_close = stamp(row["winner_market_closed"])
        if winner_close <= snapshot:
            row["reason"] = "drop: the winner's market closed before the snapshot"
            continue
        priced = [o for o in contest["options"] if traded(o) and stamp(o["opened"]) <= snapshot
                  and not (o["settled"] and stamp(o["settled"]) <= snapshot)]
        if len([o for o in priced if not o["basket"]]) < 2:
            row["reason"] = "drop: fewer than two traded candidates open at the snapshot"
            continue
        row["kept"], row["reason"] = "true", "kept"
        markets_out[f"{row['platform']}|{row['contest_id']}"] = {"snapshot_utc": row["snapshot_utc"], "options": priced}

    fields = list(rows[0])
    rows.sort(key=lambda r: (r["kept"] != "true", r["group"], r["election_date"], r["platform"], r["contest_id"]))
    with (HERE / "party_calendar.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    (DATA / "party_markets.json").write_text(json.dumps(markets_out))

    kept_rows = [r for r in rows if r["kept"] == "true"]
    print(f"{len(rows)} party contests found, {len(kept_rows)} dated and kept "
          f"({sum(len(v['options']) for v in markets_out.values())} markets to price)")
    for (group, platform), n in sorted(collections.Counter((r["group"], r["platform"]) for r in kept_rows).items()):
        print(f"  {group:22s} {platform:10s} {n}")
    print("dropped:")
    for reason, n in collections.Counter(r["reason"] for r in rows if r["kept"] != "true").most_common():
        print(f"  {n:4d}  {reason}")
    missing = set(hand) - {(r["platform"], r["contest_id"]) for r in rows}
    if missing:
        print("in party_votes.csv but not found in the pulls:", sorted(missing))


if __name__ == "__main__":
    main()
