from datetime import datetime
import json

from finsight import benchmark, cases, corpus
from scripts.study.generate import labels, messages, validate
from scripts.study.retrieval import candidate_passages


def test_empty_acquisition_preserves_all_blocked_cases_and_resume_history(tmp_path):
    class Denied:
        def get_json(self, url):
            raise OSError("fixture: unavailable")

    for _ in range(2):
        corpus.acquire(tmp_path, Denied())
    frozen = cases.freeze(tmp_path, benchmark.read(tmp_path / "corpus.json"))
    benchmark.publish(tmp_path)
    assert len(frozen["cases"]) == 48
    assert all(c["status"] == "blocked" for c in frozen["cases"])
    assert len((tmp_path / "acquisition-events.jsonl").read_text().splitlines()) == 16
    score = benchmark.read(tmp_path / "scorecard.json")
    assert score["candidate_company_dates"] == 128
    assert (score["retrieval_planned"], score["answers_planned"]) == (192, 144)
    assert (score["retrieval_completed"], score["answers_attempted"]) == (0, 0)
    assert score["human_review"]["primary_reviewed"] == 0


def test_future_filing_cannot_change_candidates_prompt_or_citation():
    cutoff = datetime.fromisoformat("2024-01-02T14:30:00+00:00")
    existing = {"ticker": "NVDA", "first_eligible_at": "2023-11-15T14:30:00+00:00",
                "form": "10-Q", "report_period": "2023-09-30", "accession_number": "a",
                "section": "risk_factors", "text": "A risk was disclosed"}
    future = {**existing, "first_eligible_at": "2024-02-05T14:30:00+00:00", "accession_number": "b"}
    before = labels(candidate_passages([existing], "NVDA", cutoff, lookback=True))
    after = labels(candidate_passages([future, existing], "NVDA", cutoff, lookback=True))
    assert before == after
    assert messages("What risk?", cutoff.isoformat(), before) == messages("What risk?", cutoff.isoformat(), after)
    answer = json.dumps({"status": "answer", "claims": [{"text": "risk", "citations": ["P1"]}]})
    assert validate(answer, before, cutoff, ticker="NVDA") == validate(answer, after, cutoff, ticker="NVDA")
    assert validate(answer, labels([future]), cutoff, ticker="NVDA")[1] == "ineligible_citation"


def test_edgar_manifest_records_source_hash_and_locator(tmp_path, monkeypatch):
    monkeypatch.setattr(corpus, "UNIVERSE", {"AAPL": "0000320193"})
    table = {"accessionNumber": ["0000320193-23-000016"], "form": ["10-K"],
             "filingDate": ["2023-11-03"], "reportDate": ["2023-09-30"],
             "acceptanceDateTime": ["2023-11-03T13:00:00Z"], "primaryDocument": ["report.htm"]}

    class SEC:
        def get_json(self, url):
            return {"filings": {"recent": table}}

        def get(self, url):
            return b"<p>Item 1A. Risk Factors</p><p>Possible shutdown.</p><p>Item 1B. Comments</p>"

    corpus.acquire(tmp_path, SEC())
    result = benchmark.read(tmp_path / "corpus.json")
    row, = result["filings"]
    chunk, = result["chunks"]
    assert row["status"] == "usable"
    assert row["first_eligible_at"] == "2023-11-03T13:30:00+00:00"
    assert row["sha256"] == corpus.hash_file(tmp_path / row["path"])
    assert chunk["locator"] == {"section": "risk_factors", "word_span": [0, 2]}
