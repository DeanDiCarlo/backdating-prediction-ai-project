"""Acquire and freeze accession-verified filing inputs for the cohort."""
from collections import Counter
from datetime import date, datetime
from pathlib import Path
import json

from scripts.study.retrieval import candidate_passages, hash_file, pdf_corpus, write_json
from src.common.dates import exchange_session_open, shift_months
from src.genai.chunking import chunk_document
from src.genai.filing_parser import extract_sections
from src.genai.sec_ingestion import DATA_BASE, first_eligible_open, parse_filings
from src.quant.pilot import session_on_or_after

UNIVERSE = {"AAPL": "0000320193", "MSFT": "0000789019", "NVDA": "0001045810",
            "JPM": "0000019617", "XOM": "0000034088", "JNJ": "0000200406",
            "COST": "0000909832", "CAT": "0000018230"}
START, END = "2019-01-01", "2024-12-31"
FORMS = {"10-K", "10-Q"}


def quarterly_cutoffs(first=2021, last=2024):
    return {
        f"{year}Q{quarter}": exchange_session_open(session_on_or_after(date(year, month, 1))).isoformat()
        for year in range(first, last + 1)
        for quarter, month in enumerate((1, 4, 7, 10), 1)
    }


def cache_bytes(path, load):
    if path.is_file():
        return path.read_bytes()
    data = load()
    if not data:
        raise ValueError("Empty download")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(data)
    temp.replace(path)
    return data


def submissions(client, root, cik, *, start=START, end=END):
    def load(name):
        path = root / "submissions" / name
        data = cache_bytes(path, lambda: json.dumps(client.get_json(f"{DATA_BASE}/submissions/{name}")).encode())
        return json.loads(data)

    filings = load(f"CIK{cik}.json")["filings"]
    yield filings["recent"]
    for archive in filings.get("files", []):
        if archive["filingFrom"] <= end and archive["filingTo"] >= start:
            name = archive["name"]
            if Path(name).name != name or not name.startswith(f"CIK{cik}-submissions-"):
                raise ValueError(f"Unexpected archive name {name}")
            yield load(name)


def parse_table(ticker, cik, table, rejections, *, start=START, end=END):
    periods = table.get("reportDate")
    if not isinstance(periods, list) or len(periods) != len(table.get("accessionNumber", [])):
        raise ValueError("Missing or inconsistent SEC report periods")
    rows = dict(zip(table["accessionNumber"], periods))
    for filing in parse_filings(ticker, cik, table, FORMS, rejections):
        if not start <= filing.filing_date <= end:
            continue
        try:
            period = date.fromisoformat(rows[filing.accession_number])
        except (TypeError, ValueError):
            period = None
        if period is None or period.isoformat() > filing.filing_date:
            rejections.append({"ticker": ticker, "accession_number": filing.accession_number,
                               "reason": "invalid_report_period"})
            continue
        yield {"ticker": ticker, "cik": cik, "accession_number": filing.accession_number,
               "filing": filing.accession_number, "form": filing.filing_type, "report_period": period.isoformat(),
               "filing_date": filing.filing_date, "accepted_at": filing.filing_available_at,
               "first_eligible_at": first_eligible_open(filing.filing_available_at), "source_url": filing.source_url}


def filing_chunks(root, client, record, fallback):
    accession = record["accession_number"]
    html = root / "documents" / f"{accession}.html"
    pages = {}
    try:
        raw = cache_bytes(html, lambda: client.get(record["source_url"]))
        if b"<html" not in raw[:4096].lower() and b"<html" not in raw.lower():
            if not raw.lstrip().startswith(b"<"):
                raise ValueError("SEC document is not HTML")
        sections = extract_sections(raw, record["form"])
        if not any(sections.values()):
            raise ValueError("No filing sections found")
        source, path, kind = record["source_url"], html, "edgar_html"
    except (OSError, ValueError) as exc:
        if accession not in fallback:
            raise
        local = fallback[accession]
        path = root / "documents" / f"{accession}.pdf"
        issuer = Path(local["path"])
        if not local["url"].startswith("https://") or hash_file(issuer) != local["sha256"]:
            raise ValueError(f"Unverified issuer PDF fallback for {accession}") from exc
        sections, pages = pdf_corpus(issuer, accession, record["form"])
        cache_bytes(path, issuer.read_bytes)
        if hash_file(path) != local["sha256"]:
            raise ValueError(f"Cached issuer PDF digest mismatch for {accession}")
        source, kind = local["url"], "issuer_pdf"
        record["html_failure"] = str(exc)
    record.update(edgar_url=record["source_url"], source_url=source,
                  path=path.relative_to(root).as_posix(), sha256=hash_file(path), source_type=kind)
    chunks = chunk_document({**record, "sections": sections}, chunk_words=350, overlap_words=50)
    counts = Counter()
    for chunk in chunks:
        section = chunk["section"]
        start = counts[section] * 300
        end = start + len(chunk["text"].split())
        counts[section] += 1
        locator = {"section": section, "word_span": [start, end]}
        if section in pages:
            chunk["pages"] = [pages[section][start], pages[section][end - 1]]
        chunk.update(filing=accession, form=record["form"], report_period=record["report_period"],
                     accepted_at=record["accepted_at"], locator=locator)
    record["section_chunks"] = dict(counts)
    return chunks


def acquire(root, client, *, fallback=None, universe=None, start=START, end=END, cutoffs=None):
    root.mkdir(parents=True, exist_ok=True)
    log = root / "acquisition-events.jsonl"
    statuses = []
    filings = {}
    chunks = []

    def record_event(**event):
        statuses.append(event)
        with log.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")

    universe = UNIVERSE if universe is None else universe
    for ticker, cik in universe.items():
        rejections = []
        try:
            for table in submissions(client, root, cik, start=start, end=end):
                for record in parse_table(ticker, cik, table, rejections, start=start, end=end):
                    accession = record["accession_number"]
                    if accession in filings:
                        continue
                    filings[accession] = record
                    try:
                        chunks.extend(filing_chunks(root, client, record, fallback or {}))
                    except (OSError, ValueError, TypeError) as exc:
                        state = "missing_download" if isinstance(exc, OSError) else "quarantined"
                        record.update(status=state, reason=str(exc))
                        record_event(ticker=ticker, accession_number=accession, status=state, reason=str(exc))
                    else:
                        record["status"] = "usable"
        except (OSError, ValueError, KeyError, TypeError) as exc:
            record_event(ticker=ticker, status="submissions_failure", reason=str(exc))
        for rejected in rejections:
            record_event(status="quarantined", **rejected)

    cutoffs = quarterly_cutoffs() if cutoffs is None else cutoffs
    coverage = []
    for ticker in universe:
        for quarter, value in cutoffs.items():
            cutoff = datetime.fromisoformat(value)
            start = shift_months(cutoff.date(), -24)
            known = {f["accession_number"] for f in filings.values()
                     if f["ticker"] == ticker and start <= datetime.fromisoformat(f["first_eligible_at"]).date()
                     and datetime.fromisoformat(f["first_eligible_at"]) <= cutoff}
            usable = {p["accession_number"] for p in candidate_passages(chunks, ticker, cutoff, lookback=True)}
            coverage.append({"ticker": ticker, "quarter": quarter, "known": len(known), "usable": len(usable),
                             "submissions_complete": not any(e["ticker"] == ticker and e["status"] == "submissions_failure"
                                                             for e in statuses)})
    write_json(root / "corpus.json", {"filings": list(filings.values()), "chunks": chunks,
                                     "status": statuses, "cutoffs": cutoffs, "coverage": coverage})
