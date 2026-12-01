"""Matched strategy selection and costed, marked-to-market portfolio paths."""
from collections import Counter
from datetime import date, datetime, timedelta
from math import isfinite

from src.common.dates import next_execution_open, shift_months
from src.common.schemas import QualFeature, join_features
from src.genai.sec_ingestion import SEC_TZ
from src.quant.pilot import price, rank, session_on_or_after, session_on_or_before

COST = 0.001
MOMENTUM_WEIGHT = 0.75
NEUTRAL = 0.5


def target_scores(scored, count):
    momentum = sorted(scored, key=lambda row: (-row["quant_score"], row["ticker"]))
    hybrid = sorted(scored, key=lambda row: (-row["hybrid_score"], row["ticker"]))
    return {name: {row["ticker"]: 1 / count for row in rows[:count]}
            for name, rows in (("momentum", momentum), ("hybrid", hybrid))}


def pilot_decision(data, tickers, cutoff, qualitative):
    local = cutoff.astimezone(SEC_TZ)

    end = session_on_or_before(local.date() - timedelta(days=1))
    start = session_on_or_before(shift_months(end, -12))
    # Price eligibility and ranking receive only data available before the cutoff.
    closes = data.loc[data.date <= end.isoformat(), ["ticker", "date", "adj_close"]]
    names, excluded = [], {}
    for ticker in tickers:
        try:
            for day in (end, start):
                price(closes, ticker, day, "adj_close")
        except (ValueError, TypeError) as exc:
            excluded[ticker] = str(exc)
        else:
            names.append(ticker)
    result = {"cutoff": cutoff.isoformat(), "execution": next_execution_open(cutoff).astimezone(SEC_TZ).date().isoformat(),
              "universe": sorted(names), "excluded": excluded}
    if len(names) < 4:
        return {**result, "status": "excluded", "reason": "Fewer than four price-eligible names", "scores": []}
    scored = []
    for feature in rank(closes, names, cutoff):
        key = (feature.ticker, feature.as_of_date.isoformat())
        q = qualitative.get(key, {"qualitative_score": None, "filing_accessions": (), "evidence": (),
                                  "metadata": {"abstentions": {"operational": "missing", "liquidity": "missing"}}})
        q = QualFeature(feature.ticker, feature.as_of_date, q["qualitative_score"],
                        tuple(q["filing_accessions"]), tuple(q["evidence"]), q["metadata"])
        joined = join_features(feature, q, cutoff)
        quality = q.qualitative_score
        filing = NEUTRAL if quality is None else quality
        scored.append({**joined, "momentum": feature.metadata["momentum"],
                       "filing_accessions": q.filing_accessions, "evidence": q.evidence,
                       "abstentions": q.metadata.get("abstentions", {}),
                       "hybrid_score": MOMENTUM_WEIGHT * feature.quant_score + (1 - MOMENTUM_WEIGHT) * filing})
    return {**result, "status": "included", "scores": scored, "targets": target_scores(scored, 2)}


def trade(positions, cash, weights, rate):
    """Solve for target positions after cost, charging both buys and sells."""
    nav = sum(positions.values()) + cash

    def turnover(value):
        return sum(abs(weights.get(ticker, 0) * value - positions.get(ticker, 0))
                   for ticker in sorted(positions.keys() | weights.keys()))

    if rate and nav:
        lo, hi = 0.0, nav
        for _ in range(56):
            trial = (lo + hi) / 2
            if trial + rate * turnover(trial) > nav:
                hi = trial
            else:
                lo = trial
        value = (lo + hi) / 2
    else:
        value = nav
    traded = turnover(value)
    return {ticker: weight * value for ticker, weight in weights.items()}, value * (1 - sum(weights.values())), traded


def backtest(targets, levels, sessions, *, rate=COST, delistings=None):
    positions, cash, prior = {}, 1.0, {}
    curve, trades = [], []
    peaks, drawdown = 1.0, 0.0
    delistings = delistings or set()
    for session in sessions:
        allocation = targets.get(session)
        mark = {}
        # Validate every held session and the entry day for any fresh holding.
        for ticker in sorted(positions.keys() | (allocation or {}).keys()):
            mark[ticker] = levels.get((ticker, session))
            if mark[ticker] is None or not isfinite(mark[ticker]) or mark[ticker] < 0 or (
                mark[ticker] == 0 and (ticker not in positions or (ticker, session) not in delistings)
            ):
                return {"status": "unevaluable", "reason": f"Missing or invalid {ticker} level on {session}",
                        "gross_return": None, "net_return": None, "drawdown": None, "turnover": None}
        for ticker in positions:
            positions[ticker] *= mark[ticker] / prior[ticker]
        for ticker in sorted(set(positions)):
            if (ticker, session) in delistings:
                cash += positions.pop(ticker)
        if allocation is not None:
            nav = sum(positions.values()) + cash
            positions, cash, traded = trade(positions, cash, allocation, rate)
            trades.append({"session": session, "dollars_per_initial_dollar": traded,
                           "turnover": traded / nav if nav else 0, "cost": rate * traded})
        prior = mark
        nav = sum(positions.values()) + cash
        peaks = max(peaks, nav)
        drawdown = min(drawdown, nav / peaks - 1)
        curve.append((session, nav))
    return {"status": "evaluated", "return": curve[-1][1] - 1, "turnover": sum(item["turnover"] for item in trades),
            "drawdown": drawdown, "trades": trades, "curve": curve}


def matched_path(targets, levels, sessions, *, delistings=None):
    net = backtest(targets, levels, sessions, delistings=delistings)
    if net["status"] != "evaluated":
        return net
    gross = backtest(targets, levels, sessions, rate=0, delistings=delistings)
    return {**{key: value for key, value in net.items() if key != "return"}, "net_return": net["return"],
            "gross_return": gross["return"], "gross_drawdown": gross["drawdown"]}


def trading_sessions(start, end):
    import exchange_calendars as xc

    return [timestamp.date().isoformat() for timestamp in xc.get_calendar("XNYS").sessions_in_range(start, end)]


def missing_windows(schedule, levels, *, delistings=None):
    failures = []
    items = list(schedule.items())
    delistings = delistings or set()
    for (start, weights), (end, _) in zip(items, items[1:]):
        for ticker in weights:
            for date in trading_sessions(start, end):
                mark = levels.get((ticker, date))
                terminal = (ticker, date) in delistings
                if mark is None or not isfinite(mark) or mark < 0 or (mark == 0 and not terminal):
                    failures.append({"entry": start, "exit": end, "ticker": ticker, "date": date,
                                     "reason": "Missing or invalid adjusted return path"})
                    break
                if terminal:
                    break
    return failures


def compare(decisions, levels, liquidation, *, delistings=None):
    included = [row for row in decisions if row["status"] == "included"]
    if not included:
        return {"status": "unavailable", "decisions": 0, "strategies": {}}
    entry = included[0]["execution"]
    sessions = trading_sessions(entry, liquidation)
    schedules = {name: {row["execution"]: row["targets"][name] for row in included}
                 for name in ("momentum", "hybrid")}
    schedules["SPY"] = {entry: {"SPY": 1.0}}
    for schedule in schedules.values():
        schedule[liquidation] = {}
    strategies = {name: matched_path(schedule, levels, sessions, delistings=delistings)
                  for name, schedule in schedules.items()}
    for name, strategy in strategies.items():
        strategy["unevaluable_windows"] = missing_windows(schedules[name], levels, delistings=delistings)
    return {"status": "evaluated" if all(r["status"] == "evaluated" for r in strategies.values()) else "unevaluable",
            "decisions": len(included), "strategies": strategies}


def outcome_cohorts(decisions, levels):
    outcomes = []
    for decision in decisions:
        if decision["status"] != "included":
            continue
        entry = decision["execution"]
        exit_day = session_on_or_after(shift_months(date.fromisoformat(entry), 12)).isoformat()
        sessions = trading_sessions(entry, exit_day)
        targets = {**decision["targets"], "SPY": {"SPY": 1.0}}
        results = {name: matched_path({entry: weights, exit_day: {}}, levels, sessions)
                   for name, weights in targets.items()}
        for name in ("momentum", "hybrid"):
            row, spy = results[name], results["SPY"]
            row["gross_excess"] = row["gross_return"] - spy["gross_return"] if (
                row["status"] == spy["status"] == "evaluated") else None
            row["net_excess"] = row["net_return"] - spy["net_return"] if (
                row["status"] == spy["status"] == "evaluated") else None
        outcomes.append({"decision": decision["cutoff"], "entry": entry, "exit": exit_day, "strategies": results})
    return outcomes


def signal_coverage(decisions):
    rows = [row for decision in decisions for row in decision["scores"]]
    gaps = Counter(dimension for row in rows for dimension in row["abstentions"])
    return {"eligible_observations": len(rows), "missing_scores": sum(row["qualitative_score"] is None for row in rows),
            "abstentions_by_dimension": gaps}
