"""Freeze the pilot rule and selections before evaluating forward returns."""
from collections import Counter
from datetime import datetime

from finsight.benchmark import read
from finsight.corpus import UNIVERSE, quarterly_cutoffs
from finsight.portfolio import COST, MOMENTUM_WEIGHT, NEUTRAL, compare, outcome_cohorts, pilot_decision, signal_coverage
from scripts.study.retrieval import hash_file, write_json
from src.common.dates import next_execution_open
from src.genai.sec_ingestion import SEC_TZ


RULE = {
    "version": 1, "universe": list(UNIVERSE), "development_years": [2021], "gap_years": [2022],
    "holdout_years": [2023, 2024], "minimum_price_names": 4, "top_n": 2, "momentum_months": 12,
    "filing_pair_age_days": [350, 380], "momentum_weight": MOMENTUM_WEIGHT, "missing_filing_score": NEUTRAL,
    "tie_break": "alphabetical", "exposure": "equal_weight", "execution": "next_regular_open",
    "cost_per_dollar_traded": COST, "benchmark": "SPY", "cohort_months": 12, "liquidation": "2025Q1 next regular open",
}


def inputs():
    return [(quarter, value, ticker) for quarter, value in quarterly_cutoffs().items()
            if not quarter.startswith("2022") for ticker in UNIVERSE]


def verified_snapshot(prices):
    meta = read(prices.with_suffix(".json"))
    digest = hash_file(prices)
    if meta["sha256"] != digest:
        raise ValueError("Price snapshot differs from the frozen provider manifest")
    return digest


def freeze(output, prices, signals):
    import pandas as pd

    if output.exists():
        raise ValueError("Choose a new frozen-run output path")
    digest = verified_snapshot(prices)
    features = read(signals)
    indexed = {(r["ticker"], r["as_of_date"]): r for r in features}
    expected = {(ticker, datetime.fromisoformat(cutoff).astimezone(SEC_TZ).date().isoformat())
                for _, cutoff, ticker in inputs()}
    if len(indexed) != len(features) or set(indexed) != expected:
        raise ValueError("Expected one filing feature or explicit abstention for each pilot observation")
    data = pd.read_csv(prices, usecols=["ticker", "date", "adj_close"], dtype={"date": str})
    decisions = {}
    for quarter, value in quarterly_cutoffs().items():
        year = int(quarter[:4])
        if year in RULE["gap_years"]:
            continue
        cutoff = datetime.fromisoformat(value)
        local_day = cutoff.astimezone(SEC_TZ).date().isoformat()
        decision = pilot_decision(data[data.date < local_day], UNIVERSE, cutoff, indexed)
        decisions[quarter] = {**decision, "split": "development" if year in RULE["development_years"] else "holdout"}
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, {"rule": RULE, "price_sha256": digest, "signals_sha256": hash_file(signals), "decisions": decisions})


def evaluate(output, prices, frozen):
    import pandas as pd

    if output.exists():
        raise ValueError("Choose a new evaluated-run output path")
    config = read(frozen)
    if config["rule"] != RULE or config["price_sha256"] != verified_snapshot(prices):
        raise ValueError("Frozen experiment rule or price snapshot mismatch")
    data = pd.read_csv(prices, usecols=["ticker", "date", "adj_open"], dtype={"date": str})
    if data.duplicated(["ticker", "date"]).any():
        raise ValueError("Duplicate outcome price")
    levels = {(row.ticker, row.date): row.adj_open for row in data.itertuples(index=False)}
    decisions = [row for row in config["decisions"].values() if row["split"] == "holdout"]
    decisions.sort(key=lambda row: row["execution"])
    cutoff = datetime.fromisoformat(quarterly_cutoffs(2025, 2025)["2025Q1"])
    liquidation = next_execution_open(cutoff).astimezone(SEC_TZ).date().isoformat()
    coverage = signal_coverage(decisions)
    output.parent.mkdir(parents=True, exist_ok=True)
    write_json(output, {"rule": RULE, "frozen_sha256": hash_file(frozen), "holdout_decision_status": Counter(
        row["status"] for row in decisions), "signal_coverage": coverage,
        "signal_comparison": "no_cited_signals" if coverage["missing_scores"] == coverage["eligible_observations"]
        else "signals_present", "liquidation": liquidation, "primary": compare(decisions, levels, liquidation),
        "forward_12_month_cohorts": outcome_cohorts(decisions, levels)})
