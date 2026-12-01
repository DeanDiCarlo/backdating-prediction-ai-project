"""Build cited risk directions from point-in-time filing pairs."""
from dataclasses import asdict
from datetime import date, datetime
import json
import re

from scripts.presentation.retrieval import keyword_search
from scripts.study.generate import labels, messages, validate
from scripts.study.retrieval import eligible, hash_file, write_json
from src.common.schemas import QualFeature
from src.genai.sec_ingestion import SEC_TZ

DIMENSIONS = {
    "operational": "operational risk (supply, production, service delivery or business continuity)",
    "liquidity": "liquidity risk (cash resources, funding, refinancing or ability to meet obligations)",
}
DIRECTIONS = {"improved": 1, "unchanged": 0, "worsened": -1}
CLAIM = re.compile(r'(improved|unchanged|worsened)\s*\|\s*"([^"]+)"\s*\|\s*"([^"]+)"', re.I)


def report_pair(filings, ticker, cutoff):
    eligible_reports = [row for row in filings if row["ticker"] == ticker and eligible(row, cutoff)]
    if not eligible_reports:
        return None, None
    recent = max(eligible_reports, key=lambda row: (row["report_period"], row["accepted_at"], row["accession_number"]))
    recent_day = date.fromisoformat(recent["report_period"])
    prior = []
    for row in eligible_reports:
        age = (recent_day - date.fromisoformat(row["report_period"])).days
        if row["form"] == recent["form"] and 350 <= age <= 380:
            prior.append((abs(age - 365), row))
    earlier = min(prior, key=lambda item: (item[0], item[1]["accession_number"]))[1] if prior else None
    return recent, earlier


def prepare(root, corpus_path, decisions):
    if root.exists():
        raise ValueError("Choose a new signal workspace")
    root.mkdir(parents=True)
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    filings, chunks = corpus["filings"], corpus["chunks"]
    cases, records, observations = [], [], []
    used_passages = {}
    for quarter, value, ticker in decisions:
        cutoff = datetime.fromisoformat(value)
        recent, earlier = report_pair(filings, ticker, cutoff)
        accession_ids = tuple(row["accession_number"] for row in (recent, earlier) if row)
        observation = {"quarter": quarter, "cutoff": value, "ticker": ticker, "accessions": accession_ids, "dimensions": {}}
        observations.append(observation)
        for dimension, topic in DIMENSIONS.items():
            cid = f"{quarter}-{ticker}-{dimension}"
            observation["dimensions"][dimension] = {"case": cid, "reason": None}
            if not recent or not earlier or any(row.get("status") != "usable" for row in (recent, earlier)):
                observation["dimensions"][dimension]["reason"] = "Eligible same-form comparison unavailable"
                continue
            query = f"How did disclosed {topic} change from the earlier report to the recent report?"
            passages = []
            for accession in accession_ids:
                candidates = [chunk for chunk in chunks if chunk["ticker"] == ticker
                              and chunk["accession_number"] == accession and eligible(chunk, cutoff)]
                passages.extend(keyword_search(candidates, query, 2))
            if {p["accession_number"] for p in passages} != set(accession_ids):
                observation["dimensions"][dimension]["reason"] = "Missing comparable passages"
                continue
            question = (
                f"{query} Earlier accession {accession_ids[1]}. Recent accession {accession_ids[0]}. "
                "Use a single claim formatted exactly as direction | \"prior quote\" | \"recent quote\". "
                "Direction must be improved, unchanged, or worsened. Each quote must be copied verbatim from "
                "its cited excerpt and substantiate the direction. Cite exactly one excerpt from each filing. "
                "Abstain unless both reports directly support the comparison."
            )
            cases.append({"id": cid, "ticker": ticker, "cutoff": value, "question": question})
            for passage in passages:
                used_passages[passage["id"]] = passage
            records.append({"case": cid, "method": "bm25", "top5": [p["id"] for p in passages]})
    write_json(root / "observations.json", observations)
    write_json(root / "corpus.json", {"source_sha256": hash_file(corpus_path), "chunks": list(used_passages.values())})
    write_json(root / "frozen-benchmark.json", {"cases": cases, "corpus_sha256": hash_file(root / "corpus.json")})
    write_json(root / "retrieval.json", {"records": records,
               "benchmark_sha256": hash_file(root / "frozen-benchmark.json")})


def direction(response, passages, cutoff, ticker, accessions, dimension):
    raw = response.get("raw") or {}
    if response.get("error") or not raw.get("choices"):
        return None, (), response.get("error") or "No model answer"
    text = raw["choices"][0]["message"]["content"]
    answer, error = validate(text, passages, cutoff, ticker=ticker)
    if error or answer != response["parsed"] or answer["status"] != "answer" or len(answer["claims"]) != 1:
        return None, (), error or "No supported direction"
    claim, = answer["claims"]
    parsed = CLAIM.fullmatch(claim["text"].strip())
    references = {passages[label]["accession_number"]: passages[label] for label in claim["citations"]}
    if not parsed or len(claim["citations"]) != 2 or set(references) != set(accessions):
        return None, (), "Requires one citation to each comparison filing"
    word, earlier_quote, recent_quote = parsed.groups()
    evidence = []
    for accession, quote in zip(reversed(accessions), (earlier_quote, recent_quote)):
        passage = references[accession]
        source, quoted = " ".join(passage["text"].split()), " ".join(quote.split())
        if len(quoted.split()) < 5 or quoted not in source:
            return None, (), "Quote did not match cited passage"
        evidence.append({"dimension": dimension, "accession_number": accession, "ticker": ticker,
                         "first_eligible_at": passage["first_eligible_at"], "source_url": passage["source_url"],
                         "section": passage["section"], "locator": passage.get("locator"),
                         "pages": passage.get("pages"), "chunk_id": passage["id"], "quote": quoted,
                         "direction": word.lower()})
    return DIRECTIONS[word.lower()], tuple(evidence), None


def assemble(root):
    observations = json.loads((root / "observations.json").read_text(encoding="utf-8"))
    retrieval = json.loads((root / "retrieval.json").read_text(encoding="utf-8"))
    spec = json.loads((root / "frozen-benchmark.json").read_text(encoding="utf-8"))
    if (retrieval["benchmark_sha256"] != hash_file(root / "frozen-benchmark.json")
            or spec["corpus_sha256"] != hash_file(root / "corpus.json")):
        raise ValueError("Signal study inputs changed after freeze")
    cases = {case["id"]: case for case in spec["cases"]}
    records = retrieval["records"]
    contexts = {r["case"]: r["top5"] for r in records}
    chunks = {p["id"]: p for p in json.loads((root / "corpus.json").read_text(encoding="utf-8"))["chunks"]}
    features = []
    for item in observations:
        cutoff = datetime.fromisoformat(item["cutoff"])
        directions, evidence, abstentions = {}, [], {}
        for dimension, detail in item["dimensions"].items():
            cid, issue = detail["case"], detail["reason"]
            path = root / "responses" / f"{cid}-bm25.json"
            value = None
            sources = ()
            if not issue:
                if not path.exists():
                    raise ValueError(f"Missing generation for {cid}. Run the signal generation stage first.")
                response = json.loads(path.read_text(encoding="utf-8"))
                ids = contexts[cid]
                passages = labels([chunks[pid] for pid in ids])
                if (response["top5"] != ids or response["case"] != cid
                        or response["messages"] != messages(cases[cid]["question"], item["cutoff"], passages)):
                    raise ValueError(f"Signal context mismatch for {cid}")
                value, sources, issue = direction(response, passages,
                                                   cutoff, item["ticker"], item["accessions"], dimension)
            if value is None:
                abstentions[dimension] = issue
            else:
                directions[dimension] = value
                evidence.extend(sources)
        score = (1 + sum(directions.values()) / len(directions)) / 2 if directions else None
        features.append(QualFeature(item["ticker"], cutoff.astimezone(SEC_TZ).date(), score,
                                   tuple(item["accessions"]), tuple(evidence),
                                   {"quarter": item["quarter"], "cutoff": item["cutoff"],
                                    "directions": directions, "abstentions": abstentions}))
    return [{**asdict(feature), "as_of_date": feature.as_of_date.isoformat()} for feature in features]
