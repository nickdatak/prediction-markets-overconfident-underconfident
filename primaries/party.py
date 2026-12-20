"""Rules and fits for contests inside a party, shared by primaries.ipynb.

The paper keeps contests with exactly two traded candidates. Most primaries and leadership votes have
more, so here a contest is reduced to its favourite against the field: p is the favourite's share of the
candidates' summed prices, and won is whether the favourite won. That is the paper's p when there are
two candidates, so the paper's stretch b (fit/stretch.py) applies unchanged:

    chance the favourite wins = p^b / (p^b + (1 - p)^b)

A second fit uses every candidate's price at once (the multinomial stretch): candidate i wins with
chance p_i^b / sum_j p_j^b. With two candidates it is the same model.

Price of one candidate at the snapshot (no rule looks at who won):
  Kalshi      the midpoint of the best YES bid and ask when they are at most 10 cents apart (a missing
              bid counts as 0, a missing ask as 1); otherwise the last trade, if it was in the hour
              before; otherwise, for a long shot whose ask is at most 10 cents, the midpoint anyway.
  Polymarket  the last trade, if it was in the day before (the paper's rule that a Polymarket contest
              must have traded in that day; the minute-by-minute price it used is no longer served);
              otherwise, for a long shot whose recorded price is at most 10 cents, that price; a
              placeholder candidate that never traded counts as 0.
A contest is dropped when a candidate has no price, the "other" basket is above 5%, all prices add up
to more than 10 cents away from 1, the winner is not one of the priced candidates, or the favourite's
share is above 95%. Needs numpy and pandas only.
"""

import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "fit"))
import stretch  # noqa: E402

CALENDAR = HERE / "party_calendar.csv"
PRICES = HERE / "party_prices.csv"
MAX_SPREAD = 0.10
MAX_TRADE_MINUTES = 60
LONG_SHOT = 0.10
MAX_BASKET = 0.05
MAX_TOTAL_GAP = 0.10
TOP = 0.95
EPS = 1e-9


def kalshi_price(row):
    bid = 0.0 if pd.isna(row["yes_bid"]) else float(row["yes_bid"])
    ask = 1.0 if pd.isna(row["yes_ask"]) else float(row["yes_ask"])
    if 0 <= ask - bid <= MAX_SPREAD + EPS:
        return (bid + ask) / 2, "midpoint"
    if pd.notna(row["minutes_since_trade"]) and row["minutes_since_trade"] <= MAX_TRADE_MINUTES:
        return float(row["last_trade_price"]), "last trade"
    if ask <= LONG_SHOT + EPS:
        return (bid + ask) / 2, "long shot"
    return None, None


def polymarket_price(row, max_trade_minutes=24 * 60):
    if pd.notna(row["minutes_since_trade"]) and row["minutes_since_trade"] <= max_trade_minutes:
        return float(row["last_trade_price"]), "last trade"
    if pd.isna(row["last_trade_price"]) and pd.isna(row["recorded_price"]):
        return 0.0, "never traded"
    price = row["last_trade_price"] if pd.notna(row["last_trade_price"]) else row["recorded_price"]
    if price <= LONG_SHOT + EPS:
        return float(price), "long shot"
    return None, None


def contests(max_total_gap=MAX_TOTAL_GAP, polymarket_trade_minutes=24 * 60):
    """One row per contest found by list_party_contests.py, with the rule that dropped it or the prices kept."""
    calendar = pd.read_csv(CALENDAR, dtype={"contest_id": str})
    prices = pd.read_csv(PRICES, dtype={"contest_id": str, "market_id": str})
    if prices["error"].notna().any():
        raise RuntimeError(f"{prices['error'].notna().sum()} markets have errors; run party_prices.py again")
    by_contest = dict(list(prices.groupby(["platform", "contest_id"])))
    rows = []
    for contest in calendar[calendar["kept"]].to_dict("records"):
        row = dict(contest, reason="kept", n_candidates=np.nan, price=np.nan, won=np.nan)
        rows.append(row)
        options = by_contest.get((contest["platform"], contest["contest_id"]))
        if options is None:
            row["reason"] = "error: not priced"
            continue
        pick = (kalshi_price if contest["platform"] == "Kalshi"
                else lambda o: polymarket_price(o, polymarket_trade_minutes))
        priced = [(o["candidate"], o["won"], o["basket"], *pick(o)) for o in options.to_dict("records")]
        candidates = [p for p in priced if not p[2]]
        baskets = [p for p in priced if p[2]]
        if any(p[3] is None for p in candidates):
            row["reason"] = "drop: a candidate has no usable price"
            continue
        total = sum(p[3] for p in candidates)
        basket_prices = [p[3] for p in baskets if p[3] is not None]
        if basket_prices:
            basket, row["total"] = sum(basket_prices), total + sum(basket_prices)
        else:  # as in the paper, 1 minus the candidates stands in for an unpriced basket
            basket, row["total"] = (max(0.0, 1 - total) if baskets else None), total
        if basket is not None and basket > MAX_BASKET + EPS:
            row["reason"] = "drop: another candidate priced above 5%"
            continue
        if abs(row["total"] - 1) > max_total_gap + EPS:
            row["reason"] = "drop: prices of all options add up to too far from 1"
            continue
        candidates = [p for p in candidates if p[3] > 0]
        if len(candidates) < 2:
            row["reason"] = "drop: fewer than two candidates with a price above zero"
            continue
        if not any(p[1] for p in candidates):
            row["reason"] = "drop: the winner is not among the priced candidates"
            continue
        shares = np.array([p[3] for p in candidates]) / total
        order = np.argsort(-shares, kind="stable")
        shares = shares[order]
        won = np.array([bool(candidates[i][1]) for i in order])
        hows = [candidates[i][4] for i in order]
        row.update(n_candidates=len(candidates), price=shares[0], won=int(won[0]), favourite=candidates[order[0]][0],
                   runner_up_price=shares[1], winner_rank=int(np.flatnonzero(won)[0]) + 1,
                   winner_price=float(shares[won][0]), priced_by=hows[0],
                   long_shots=sum(h == "long shot" for h in hows), shares=shares, basket_price=basket)
        if shares[0] > TOP + EPS:
            row["reason"] = "drop: favourite above 95% (scaled)"
    out = pd.DataFrame(rows)
    out["included"] = out["reason"] == "kept"
    out["log_odds"] = np.log(out["price"] / (1 - out["price"]))
    out["year"] = out["election_date"].str[:4]
    out["candidates"] = pd.cut(out["n_candidates"], [1, 2, 3, 100], labels=["2", "3", "4 or more"])
    return out


def fit(log_odds, won, b_max=50.0):
    """Maximum-likelihood stretch by bisection (as in paper/results_figures.ipynb), so it never overshoots."""
    x, y = np.asarray(log_odds, float), np.asarray(won, float)
    if len(x) == 0:
        return np.nan
    x, y = x[x != 0], y[x != 0]
    if np.all(y == 1):
        return np.inf
    if np.all(y == 0):
        return -np.inf
    slope = lambda b: np.sum(x * (y - 1 / (1 + np.exp(-b * x))))
    low, high = -b_max, b_max
    if slope(low) <= 0:
        return low
    if slope(high) >= 0:
        return high
    for _ in range(100):
        middle = (low + high) / 2
        low, high = (middle, high) if slope(middle) > 0 else (low, middle)
    return (low + high) / 2


def fit_multinomial(shares, winner_rank, b_max=50.0):
    """b maximising sum over contests of log(p_w^b / sum_j p_j^b). The log-likelihood is concave in b, so
    its slope, sum of (log p_w - the p^b-weighted mean of log p_j), falls as b rises and crosses zero once."""
    logs = [np.log(np.clip(np.asarray(s, float), 1e-12, None)) for s in shares]
    winners = [lp[int(r) - 1] for lp, r in zip(logs, winner_rank)]

    def slope(b):
        total = 0.0
        for lp, lw in zip(logs, winners):
            w = np.exp(b * (lp - lp.max()))
            total += lw - np.sum(w * lp) / np.sum(w)
        return total

    if not logs:
        return np.nan
    low, high = 1e-6, b_max
    if slope(high) >= 0:
        return np.inf
    if slope(low) <= 0:
        return 0.0
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if slope(middle) > 0 else (low, middle)
    return (low + high) / 2


def bootstrap(df, by="day", statistic=None, resamples=stretch.RESAMPLES, seed=stretch.SEED):
    """`statistic` (default the favourite-field b) on resampled data. `by` is "day" (whole election days,
    which keeps the two platforms' copies of one vote together) or "contest"."""
    statistic = statistic or (lambda d: fit(d["log_odds"], d["won"]))
    rng = np.random.default_rng(seed)
    units = df["election_key"].to_numpy() if by == "day" else np.arange(len(df))
    rows_of = [np.flatnonzero(units == u) for u in pd.unique(units)]
    out = np.empty(resamples)
    for i in range(resamples):
        rows = np.concatenate([rows_of[j] for j in rng.integers(0, len(rows_of), len(rows_of))])
        out[i] = statistic(df.iloc[rows])
    return out


def summary(df, name, by="day", multinomial=False):
    """One row: contests, upsets against what the prices implied, b with its 95% interval, scores."""
    row = {"group": name, "contests": len(df), "votes": df["election_key"].nunique(),
           "favourite won": int(df["won"].sum()), "mean price": df["price"].mean() if len(df) else np.nan,
           "upsets": int((1 - df["won"]).sum()), "upsets implied": float((1 - df["price"]).sum())}
    if len(df) >= 5:
        row["b"] = fit(df["log_odds"], df["won"])
        units = df["election_key"].nunique() if by == "day" else len(df)
        if units > 2:
            row["low"], row["high"] = stretch.interval(bootstrap(df, by))
        row["brier"] = stretch.brier(df["price"], df["won"])
        row["log loss"] = stretch.log_loss(df["price"], df["won"])
        if multinomial:
            row["b (all candidates)"] = fit_multinomial(df["shares"], df["winner_rank"])
    return row
