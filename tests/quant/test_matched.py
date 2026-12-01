from datetime import datetime
import json

import pandas as pd
import pytest

from finsight.filing_signal import direction, report_pair
from finsight.portfolio import backtest, matched_path, pilot_decision, target_scores


def test_filing_pair_ignores_future_and_uses_report_period():
    cutoff = datetime.fromisoformat("2024-10-01T13:30:00+00:00")
    latest = {"ticker": "A", "first_eligible_at": "2024-09-01T13:30:00+00:00",
              "form": "10-Q", "report_period": "2024-06-30", "accession_number": "new",
              "accepted_at": "2024-09-01T13:00:00+00:00"}
    earlier = {**latest, "report_period": "2023-06-30", "accession_number": "old",
               "first_eligible_at": "2023-09-01T13:30:00+00:00"}
    future = {**latest, "report_period": "2024-09-30", "first_eligible_at": "2024-11-01T13:30:00+00:00"}
    assert report_pair([future, latest, {**earlier, "form": "10-K"}, earlier], "A", cutoff) == (latest, earlier)


def test_extractive_direction_checks_both_citations_and_their_times():
    cutoff = datetime.fromisoformat("2024-10-01T13:30:00+00:00")
    old = {"ticker": "A", "first_eligible_at": "2023-09-01T13:30:00+00:00", "section": "risk_factors",
           "source_url": "fixture", "accession_number": "old", "id": "1", "text": "Cash resources covered expected obligations."}
    new = {**old, "first_eligible_at": "2024-09-01T13:30:00+00:00", "accession_number": "new",
           "id": "2", "text": "Cash resources no longer covered expected obligations."}
    answer = {"status": "answer", "claims": [
        {"text": 'worsened | "Cash resources covered expected obligations." | "Cash resources no longer covered expected obligations."',
         "citations": ["P1", "P2"]}]}
    response = {"parsed": answer, "raw": {"choices": [{"message": {"content": json.dumps(answer)}}]}}
    assert direction(response, {"P1": old, "P2": new}, cutoff, "A", ("new", "old"), "liquidity")[0] == -1
    future = {**new, "first_eligible_at": "2024-11-01T13:30:00+00:00"}
    assert direction(response, {"P1": old, "P2": future}, cutoff, "A", ("new", "old"), "liquidity")[2] == "ineligible_citation"
    unquoted = {**new, "text": "Expected obligations declined."}
    assert direction(response, {"P1": old, "P2": unquoted}, cutoff, "A", ("new", "old"), "liquidity")[0] is None


def test_matched_ranking_remains_blind_to_outcomes_and_keeps_missing_signals():
    cutoff = datetime.fromisoformat("2024-01-02T14:30:00+00:00")
    data = pd.DataFrame([{"ticker": ticker, "date": date, "adj_close": close} for ticker in "ABCD"
                         for date, close in [("2022-12-29", 10), ("2023-12-29", 12), ("2024-01-02", 100)]])
    first = pilot_decision(data, list("DCBA"), cutoff, {})
    data.loc[data.date == "2024-01-02", "adj_close"] = 0
    assert first == pilot_decision(data, list("DCBA"), cutoff, {})
    assert first["universe"] == list("ABCD")
    assert first["targets"] == {"momentum": {"A": 0.5, "B": 0.5}, "hybrid": {"A": 0.5, "B": 0.5}}
    assert all(row["qualitative_score"] is None for row in first["scores"])
    assert first["scores"][0]["hybrid_score"] == 0.875
    ties = [{"ticker": ticker, "quant_score": 0.5, "hybrid_score": 0.5} for ticker in "BA"]
    assert target_scores(ties, 1)["hybrid"] == {"A": 1}


def test_exact_entry_switch_and_exit_costs():
    levels = {(ticker, session): 100 for ticker in ("A", "B") for session in (1, 2, 3)}
    result = matched_path({1: {"A": 1}, 2: {"B": 1}, 3: {}}, levels, [1, 2, 3])
    assert result["gross_return"] == 0
    assert 1 + result["net_return"] == pytest.approx((1 - 0.001) ** 2 / (1 + 0.001) ** 2)
    assert result["turnover"] == pytest.approx(2 + 1.999 / 1.001)
    assert result["drawdown"] == pytest.approx(result["net_return"])


def test_adjusted_levels_count_splits_and_distributions_once_and_flag_missing_paths():
    # A 2-for-1 split and reinvested distribution are both already reflected by the provider.
    levels = {("A", 1): 50, ("A", 2): 50, ("A", 3): 55}
    targets = {1: {"A": 1}, 3: {}}
    assert backtest(targets, levels, [1, 2, 3], rate=0)["return"] == pytest.approx(0.10)
    levels.pop(("A", 2))
    result = matched_path(targets, levels, [1, 2, 3])
    assert result["status"] == "unevaluable"
    assert "A level on 2" in result["reason"]
