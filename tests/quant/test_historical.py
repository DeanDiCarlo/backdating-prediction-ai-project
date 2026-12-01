from datetime import date

import pytest

from finsight import historical
from finsight.portfolio import compare, trading_sessions


MEMBERSHIP = """security_id,membership_start,membership_end,mapping_start,mapping_end,ticker,cik,source_version
100,2015-01-01,2016-12-31,2015-01-01,2016-06-30,OLD,10,fixture-1
100,2015-01-01,2016-12-31,2016-07-01,,NEW,10,fixture-1
200,2016-07-01,,2016-01-01,,ADD,20,fixture-1
300,2015-01-01,,2015-01-01,,FIX,30,fixture-1
400,2015-01-01,,2015-01-01,,APPLE_ALIAS,320193,fixture-1
"""


def test_historical_import_screen_and_delisting_end_to_end(tmp_path):
    membership = tmp_path / "membership.csv"
    membership.write_text(MEMBERSHIP, encoding="utf-8")
    imported = historical.import_membership(membership)
    assert imported[2] == "fixture-1"
    assert historical.members_as_of(imported, date(2016, 1, 4))[0]["100"] == ("OLD", "0000000010")
    assert "200" not in historical.members_as_of(imported, date(2016, 6, 30))[0]
    assert historical.members_as_of(imported, date(2016, 7, 1))[0]["100"] == ("NEW", "0000000010")
    assert "200" in historical.members_as_of(imported, date(2016, 7, 1))[0]
    assert "100" not in historical.members_as_of(imported, date(2017, 1, 3))[0]

    sessions = trading_sessions("2015-01-02", "2017-01-05")
    series = tmp_path / "daily.csv"
    rows = ["security_id,date,total_return,dollar_volume,delisted"]
    for day in sessions:
        for security, daily_return in [("100", 0.001), ("200", 0.0001), ("300", 0), ("400", 0), ("SPY", 0)]:
            if security == "100" and day > "2016-11-01":
                continue
            delisting = security == "100" and day == "2016-11-01"
            rows.append(f"{security},{day},{-0.5 if delisting else daily_return},100000,{int(delisting)}")
    series.write_text("\n".join(rows) + "\n", encoding="utf-8")
    known, _ = historical.daily(series)
    cutoffs = {q: t for q, t in historical.quarterly_cutoffs(2016, 2016).items() if q in {"2016Q3", "2016Q4"}}
    decisions = historical.screen(imported, known, cutoffs)
    assert decisions[0]["execution"] == "2016-07-05"
    assert decisions[0]["execution_at"] == "2016-07-05T20:00:00+00:00"
    assert decisions[0]["excluded"]["400"] == "Pilot issuer"
    assert {r["ticker"] for r in decisions[0]["eligible"]} == {"NEW", "ADD", "FIX"}

    signals = [{"ticker": cik, "as_of_date": value[:10], "qualitative_score": None,
                "filing_accessions": [], "evidence": [], "metadata": {}}
               for _, value, cik in historical.signal_inputs({"decisions": decisions})]
    matched = historical.match({"decisions": decisions}, signals)
    assert matched[0]["targets"] == {"momentum": {"100": 1}, "hybrid": {"100": 1}}
    terminal_returns, terminal = historical.daily(series, outcomes=True)
    assert terminal == {("100", "2016-11-01")}
    end = "2017-01-05"
    periods = trading_sessions(matched[0]["execution"], end)
    levels = historical.close_levels(terminal_returns, terminal, periods, {"100", "SPY"})
    results = compare(matched, levels, end, delistings=terminal)
    assert results["status"] == "evaluated"
    result = results["strategies"]["hybrid"]
    assert result["gross_return"] == pytest.approx(1.001 ** periods.index("2016-11-01") / 1.001 * 0.5 - 1)
    assert not result["unevaluable_windows"]


def test_rejects_overlapping_dated_mappings(tmp_path):
    path = tmp_path / "membership.csv"
    path.write_text(MEMBERSHIP.replace("2016-06-30", "2016-07-01"), encoding="utf-8")
    with pytest.raises(ValueError, match="Overlapping historical intervals"):
        historical.import_membership(path)
