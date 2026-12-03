import csv
from datetime import datetime
import json

import pytest

from finsight.sp500 import filings, text, universe


def test_membership_uses_list_strictly_before_decision():
    listing = (["2016-01-04", "2016-01-10"], [["A"], ["B"]])
    assert universe.members(listing, "2016-01-10") == ("2016-01-04", ["A"])
    assert universe.members(listing, "2016-01-11") == ("2016-01-10", ["B"])
    with pytest.raises(ValueError):
        universe.members(listing, "2016-01-04")


def test_universe_maps_renames_and_reports_unmapped(tmp_path):
    (tmp_path / "c.csv").write_text('date,tickers\n2015-12-01,"BRK.B,FB,GONE,GOOG,GOOGL"\n', encoding="utf-8")
    (tmp_path / "t.json").write_text(json.dumps({str(i): {"ticker": t, "cik_str": c} for i, (t, c) in enumerate(
        [("BRK-B", 1), ("META", 2), ("GOOG", 3), ("GOOGL", 3)])}), encoding="utf-8")
    universe.build(tmp_path / "u.json", tmp_path / "c.csv", tmp_path / "t.json", first=2016, last=2016)
    first = json.loads((tmp_path / "u.json").read_text(encoding="utf-8"))["decisions"][0]
    assert [m["ticker"] for m in first["members"]] == ["BRK-B", "META", "GOOG"]
    assert first["unmapped"] == ["GONE"]


def test_section_extraction_skips_table_of_contents():
    body = "<p>Item 1A. Risk Factors</p><p>Item 1B. Unresolved</p>" \
           "<p>Item 1A. Risk Factors</p><p>Demand may fall sharply.</p><p>Item 1B. Unresolved Staff Comments</p>" \
           "<p>Item 7. Management's Discussion and Analysis</p><p>Revenue rose.</p><p>Item 7A. Market risk</p>"
    found = filings.extract(body.encode())
    assert found["risk_factors"] == "Demand may fall sharply."
    assert "Revenue rose." in found["management_discussion"] and "Market risk" not in found["management_discussion"]


def record(period, eligible):
    return {"report_period": period, "first_eligible_at": eligible, "accession_number": period}


def test_select_ignores_filings_after_cutoff():
    rows = [record("2020-12-31", "2021-02-10T14:30:00+00:00"), record("2021-12-31", "2022-02-10T14:30:00+00:00"),
            record("2022-12-31", "2023-02-10T14:30:00+00:00")]
    current, prior = text.select(rows, datetime.fromisoformat("2023-01-03T09:30:00-05:00"))
    assert (current["accession_number"], prior["accession_number"]) == ("2021-12-31", "2020-12-31")
    assert text.select(rows, datetime.fromisoformat("2021-01-04T09:30:00-05:00")) == (None, None)


def test_text_features_measure_change(tmp_path):
    (tmp_path / "lm.csv").write_text("Word,Negative,Uncertainty\nLOSS,2009,0\nMAY,0,2009\nGAIN,0,0\n", encoding="utf-8")
    bodies = {"old": "gain " * 600, "new": "gain " * 300 + "loss may " * 300}
    rows = []
    for name, period, eligible in (("old", "2020-12-31", "2021-02-10T14:30:00+00:00"),
                                   ("new", "2021-12-31", "2022-02-10T14:30:00+00:00")):
        rows.append({"cik": "0000000001", "accession_number": name, "report_period": period, "first_eligible_at": eligible,
                     "status": "usable", "words": {"risk_factors": len(bodies[name].split())}})
        (tmp_path / "sections").mkdir(exist_ok=True)
        (tmp_path / "sections" / f"{name}.json").write_text(json.dumps({"sections": {"risk_factors": bodies[name]}}))
    (tmp_path / "filings.json").write_text(json.dumps({"filings": rows}))
    (tmp_path / "submissions").mkdir()
    (tmp_path / "submissions" / "CIK0000000001.json.gz").write_bytes(__import__("gzip").compress(b'{"sic": "3571"}'))
    (tmp_path / "u.json").write_text(json.dumps({"decisions": [
        {"quarter": q, "cutoff": c, "members": [{"cik": "0000000001"}]}
        for q, c in (("2022Q1", "2022-01-03T09:30:00-05:00"), ("2022Q2", "2022-04-01T09:30:00-04:00"))]}))
    text.build(tmp_path / "text.csv", tmp_path, tmp_path / "u.json", tmp_path / "lm.csv")
    with (tmp_path / "text.csv").open() as stream:
        before, after = csv.DictReader(stream)
    assert before["sic2"] == "35" and before["accession"] == "old" and before["rf_similarity"] == ""
    assert after["accession"] == "new" and float(after["rf_negative_share"]) == pytest.approx(1 / 3)
    assert 0 < float(after["rf_similarity"]) < 1 and float(after["rf_negative_change"]) == pytest.approx(1 / 3)


def synthetic_prices(path, bump=1.0):
    pd = pytest.importorskip("pandas")
    days = pd.bdate_range("2014-12-01", "2018-06-29").strftime("%Y-%m-%d")
    with path.open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["ticker", "date", "open", "close", "adj_close", "volume"])
        for ticker, drift in (("SPY", 1.0002), ("UP", 1.001), ("DOWN", 0.9995)):
            for index, day in enumerate(days):
                level = 100 * drift ** index * (bump if ticker == "UP" and day > "2016-01-04" else 1)
                writer.writerow([ticker, day, level, level, level, 1000 + index])


def test_features_ignore_prices_after_decision(tmp_path):
    pd = pytest.importorskip("pandas")
    from finsight.sp500 import features

    (tmp_path / "u.json").write_text(json.dumps({"decisions": [{"quarter": "2016Q1", "cutoff": "2016-01-04T09:30:00-05:00",
        "members": [{"ticker": "UP", "cik": "1"}, {"ticker": "DOWN", "cik": "2"}]}]}))
    panels = []
    for bump in (1.0, 3.0):
        synthetic_prices(tmp_path / "p.csv", bump)
        features.build(tmp_path / "panel.csv", tmp_path / "u.json", tmp_path / "p.csv")
        panels.append(pd.read_csv(tmp_path / "panel.csv").set_index("ticker"))
    plain, bumped = panels
    assert plain[features.QUANT].equals(bumped[features.QUANT])
    assert plain.complete.all() and plain.loc["UP", "mom_12m"] > 0 > plain.loc["DOWN", "mom_12m"]
    assert plain.loc["UP", "excess_3m"] > 0 > plain.loc["DOWN", "excess_3m"]
    assert bumped.loc["UP", "excess_3m"] > plain.loc["UP", "excess_3m"] + 1
    assert plain.loc["UP", "exit_12m"] == "2017-01-04"


def test_walk_forward_trains_only_on_closed_outcomes(monkeypatch):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("sklearn")
    from finsight.sp500 import model

    quarters = [("2017Q1", "2017-01-03", "2017-04-03"), ("2018Q4", "2018-10-01", "2019-01-02"),
                ("2019Q1", "2019-01-02", "2019-04-01")]
    frame = pd.DataFrame([{"quarter": q, "date": d, "exit_3m": e, "ticker": f"T{i}", "x": i, "excess_3m": i - 1.5}
                          for q, d, e in quarters for i in range(4)])
    seen = []

    class Spy:
        def fit(self, matrix, labels):
            seen.append(sorted(frame.loc[matrix.index, "quarter"].unique()))
            return self

        def predict_proba(self, matrix):
            return __import__("numpy").full((len(matrix), 2), 0.5)

    monkeypatch.setattr(model, "learner", lambda name: Spy())
    scores = model.walk_forward(frame, model.prepare(frame, ["x"]), 3, "logistic")
    assert seen == [["2017Q1"]]  # 2018Q4 exits on the 2019Q1 decision day, so it is not yet known
    assert scores.notna().sum() == 4


def test_llm_passages_are_changed_text_and_masked():
    from finsight.sp500 import llm

    kept = "Competition in our markets is intense and may reduce prices margins and share. " * 6
    fresh = "In 2023 Acme Widgets suffered a ransomware attack that halted production at ACME plants for weeks. " * 4
    passages = llm.changed(kept + "\n" + fresh, kept)
    assert [text[:7] for _, text in passages] == ["In 2023"]
    masked = llm.mask(passages[0][1], llm.aliases("ACME WIDGETS INC", "ACME"))
    assert masked.startswith("In [YEAR] the Company suffered") and "ACME" not in masked.upper()


def test_llm_answers_must_cite_shown_passages():
    from finsight.sp500 import llm

    good = '{"outlook": "worse", "severity": 2, "citations": [1], "reason": "attack"}'
    assert llm.validate(good, 2)[0]["outlook"] == "worse"
    assert llm.validate(good.replace("[1]", "[3]"), 2)[1] == "citation to a passage that was not shown"
    assert llm.validate(good.replace("[1]", "[]"), 2)[1] == "judgment without a citation"
    assert llm.validate('{"outlook": "same", "severity": 0, "citations": []}', 2)[1] is None
    assert llm.validate("worse", 2)[1] == "not the requested JSON object"


def test_second_reading_keeps_supported_parts_and_names_what_it_drops():
    from finsight.sp500 import llm2

    def answer(risk, **scores):
        blank = {"score": None, "cite": []}
        return json.dumps({"risk": [{"id": i, "kind": k} for i, k in enumerate(risk, 1)],
                           **{name: scores.get(name, blank) for name in llm2.DIMENSIONS}, "reason": "r"})

    good, error = llm2.validate(answer(["hypothetical", "adverse_event"], revenue={"score": 1, "cite": [2]}), 2, 3)
    assert error is None and good["risk"] == ["hypothetical", "adverse_event"] and good["revenue"]["score"] == 1 and not good["dropped"]
    part, error = llm2.validate(answer(["boilerplate"], revenue={"score": 0, "cite": []}, outlook={"score": -1, "cite": [9]},
                                       liquidity={"score": 2, "cite": [1]}), 2, 3)
    assert error is None and part["risk"] is None and part["revenue"]["score"] is None and part["outlook"]["score"] is None
    assert part["liquidity"]["score"] == 2 and len(part["dropped"]) == 3
    assert llm2.validate(answer(["boilerplate"], revenue={"score": 1, "cite": []}), 2, 3)[0] is None
    assert llm2.validate("not json", 1, 1) == (None, "not the requested JSON object")
    assert "There are 1 R passages and 2 M passages" in llm2.prompt({"risk": ["a"], "mda": ["b", "c"]})
    assert llm2.discussion("Revenue increased 12% compared to the prior year on higher demand across all of our segments " * 3
                           + "\n\nThis report contains forward-looking statements about revenue growth and other matters " * 3)


def test_portfolio_path_holds_equal_weight_from_open_to_open():
    import pandas as pd

    from finsight.sp500 import portfolio

    days = ["d0", "d1", "d2"]
    opens = pd.DataFrame({"A": [10.0, 11, 12], "B": [10.0, 10, 5], "C": [10.0, None, None]}, index=days)
    close = pd.DataFrame({"A": [11.0, 12, 12], "B": [10.0, 8, 5], "C": [9.0, None, None]}, index=days)
    values, final = portfolio.path(opens, close, ["A", "B", "C"], 0, 2)
    assert list(values.round(4)) == [1.0, 0.9667, 0.8667]  # C stops trading and keeps its last price, 9
    assert list(final) == [1.2, 0.5, 0.9]


def test_review_compares_blind_answers_with_the_model(tmp_path):
    from finsight.sp500 import review

    packet = [{"accession": f"a{n}", "masked": {"mda": ["Revenue rose."], "risk": ["A plant closed."]}} for n in range(40)]
    reading = {"risk": ["adverse_event"], **{name: {"score": 1, "cite": [1]} for name in review.DIMENSIONS}}
    reading["liquidity"] = {"score": None, "cite": []}
    (tmp_path / "p.jsonl").write_text("\n".join(map(json.dumps, packet)), encoding="utf-8")
    (tmp_path / "r.jsonl").write_text("\n".join(json.dumps({"accession": row["accession"], "variant": "masked", "answer": reading})
                                                for row in packet), encoding="utf-8")
    review.sample(tmp_path / "out", tmp_path / "p.jsonl", tmp_path / "r.jsonl")
    assert "adverse_event" not in (tmp_path / "out" / "packet-dean.md").read_text(encoding="utf-8")  # the packet is blind
    for reviewer, score in (("dean", "1"), ("nick", "-1")):
        sheet = tmp_path / "out" / f"sheet-{reviewer}.csv"
        rows = list(csv.reader(sheet.open(encoding="utf-8")))
        for row in rows[1:]:
            row[3] = {"liquidity": "none", "R1": "hypothetical"}.get(row[2], score)
        with sheet.open("w", newline="", encoding="utf-8") as file:
            csv.writer(file).writerows(rows)
    found = review.compare(tmp_path / "out")
    assert found["mda"] == {"answers": 200, "exact_agreement_with_model": 125, "shared_answers": 40, "reviewers_agree": 10,
                            "within_one_point": 75, "opposite_sign": 75, "both_scored": 150, "same_direction": 75}
    assert found["risk"]["exact_agreement_with_model"] == 0 and found["risk"]["reviewers_agree"] == 10


def test_fundamentals_use_only_values_filed_before_the_decision():
    from finsight.sp500 import fundamentals

    def year(end, value, filed):
        return {"start": f"{int(end[:4]) - 1}-12-31" if end.endswith("12-30") else f"{end[:4]}-01-01", "end": end, "val": value,
                "filed": filed}

    facts = {"Revenues": [year("2020-12-31", 100, "2021-02-10"), year("2021-12-31", 150, "2022-02-10"),
                          year("2020-12-31", 90, "2022-02-10"),  # the restated prior year arrives with the next report
                          {"start": "2021-10-01", "end": "2021-12-31", "val": 40, "filed": "2022-02-10"}],
             "Assets": [{"end": "2020-12-31", "val": 500, "filed": "2021-02-10"},
                        {"end": "2021-12-31", "val": 600, "filed": "2022-02-10"}]}
    early = fundamentals.snapshot(facts, "2022-01-03")
    assert (early["end"], early["revenue"], early["revenue_prior"], early["assets"]) == ("2020-12-31", 100, None, 500)
    late = fundamentals.snapshot(facts, "2022-04-01")
    assert (late["end"], late["revenue"], late["revenue_prior"], late["assets_prior"]) == ("2021-12-31", 150, 90, 500)
    assert fundamentals.snapshot(facts, "2022-02-10")["end"] == "2020-12-31"  # the filing day itself is too late
    assert fundamentals.snapshot({}, "2022-04-01") is None
