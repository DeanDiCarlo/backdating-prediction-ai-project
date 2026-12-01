from datetime import datetime, timedelta
import json

import pytest

from scripts.study.generate import validate
from scripts.study.retrieval import eligible, gold_groups, rrf


OPEN = datetime.fromisoformat("2022-03-18T13:30:00+00:00")
PASSAGE = {"first_eligible_at": OPEN.isoformat(), "id": "a", "filing": "fy22",
           "section": "management_discussion", "text": "announced the termination"}


def test_eligibility_uses_exact_exchange_open():
    assert not eligible(PASSAGE, OPEN - timedelta(microseconds=1))
    assert eligible(PASSAGE, OPEN)
    assert not eligible({}, OPEN)
    assert not eligible({"first_eligible_at": "2022-03-18T13:30:00"}, OPEN)


def test_fusion_places_ties_in_stable_chunk_order():
    assert rrf(["b", "a"], ["a", "b"]) == ["a", "b"]


def test_gold_requires_an_eligible_source_span():
    case = {"id": "example", "gold": [["fy22", "management_discussion", "termination"]]}
    assert gold_groups(case, [PASSAGE], OPEN) == [[{"id": "a", "start": 14, "end": 25}]]
    with pytest.raises(ValueError, match="no eligible gold evidence"):
        gold_groups(case, [PASSAGE], OPEN - timedelta(seconds=1))
    with pytest.raises(ValueError, match="no eligible gold evidence"):
        gold_groups(case, [{**PASSAGE, "text": "pending"}], OPEN)


def test_citations_are_validated_against_prompt_and_cutoff():
    answer = {"status": "answer", "claims": [{"text": "Terminated", "citations": ["P1"]}]}
    text = json.dumps(answer)
    assert validate(text, {"P1": PASSAGE}, OPEN) == (answer, None)
    assert validate(text, {}, OPEN)[1] == "citation_not_in_prompt"
    assert validate(text, {"P1": PASSAGE}, OPEN - timedelta(seconds=1))[1] == "ineligible_citation"
    assert validate("not JSON", {}, OPEN)[1] == "invalid_json"
    assert validate('{"status":"abstain","claims":[]}', {}, OPEN)[1] is None
    assert validate('{"status":"answer","claims":[]}', {}, OPEN)[1] == "status_claims_mismatch"


def test_wrong_company_is_excluded():
    from scripts.study.retrieval import candidate_passages

    context = [{**PASSAGE, "ticker": "NVDA"}, {**PASSAGE, "ticker": "AAPL"}]
    assert candidate_passages(context, "NVDA", OPEN) == context[:1]
    answer = '{"status":"answer","claims":[{"text":"Terminated","citations":["P1"]}]}'
    assert validate(answer, {"P1": context[1]}, OPEN, ticker="NVDA")[1] == "ineligible_citation"


def test_fixture_zip_has_inline_citations(tmp_path):
    import subprocess
    import sys
    from zipfile import ZipFile

    output = tmp_path / "fixture"
    subprocess.run([sys.executable, "-m", "finsight", "demo", "--fixture", "--output", str(output)], check=True)
    archive = tmp_path / "fixture.zip"
    subprocess.run([sys.executable, "-m", "zipfile", "-c", str(archive), str(output)], check=True)
    with ZipFile(archive) as zipped:
        zipped.extractall(tmp_path / "offline")
    restored = tmp_path / "offline" / output.name
    html = (restored / "replay.html").read_text(encoding="utf-8")
    assert "Offline fixture demo" in html
    assert '<script src=' not in html
    assert "'#source-' + citation" in html and "card.id = 'source-' + id" in html
    entries = json.loads((restored / "replay.json").read_text(encoding="utf-8"))
    assert {entry["ticker"] for entry in entries} == {"EXA", "EXB"}
    for entry in entries:
        for claim in entry["answer"]["claims"]:
            for citation in claim["citations"]:
                assert entry["passages"][citation]["ticker"] == entry["ticker"]
