"""Prepare matched keyword and MiniLM question packets from the NVDA filing."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re

from src.genai.chunking import chunk_document
from src.genai.filing_parser import extract_sections
from src.genai.retrieval import FilingIndex, LocalEmbedder

AUDIT = Path("docs/evidence/live-retrieval-audit.json")
QUESTIONS = Path("docs/evidence/midpoint-question-set.json")
MODEL = "sentence-transformers/all-MiniLM-L6-v2"
PDF_URL = "https://d18rn0p25nwr6d.cloudfront.net/CIK-0001045810/0ec16816-55e2-4812-8f77-75cab5909247.pdf"
PDF_SHA256 = "a9b562ceebfcc8e59869c66625409de01329753e9750da57984c946f2bd08eb7"


def pdf_sections(path, accession):
    from pypdf import PdfReader

    reader = PdfReader(path)
    if reader.metadata.title != accession:
        raise ValueError("PDF metadata does not match the filing accession")
    pages = [page.extract_text().replace("\xa0", " ") for page in reader.pages[:40]]
    text = "\n".join(pages)
    headings = {
        "risk_factors": ("ITEM 1A. RISK FACTORS", "ITEM 1B. UNRESOLVED STAFF COMMENTS"),
        "management_discussion": (
            "ITEM 7. MANAGEMENT’S DISCUSSION AND ANALYSIS",
            "ITEM 7A. QUANTITATIVE AND QUALITATIVE DISCLOSURES",
        ),
    }
    sections = {}
    for section, (start, end) in headings.items():
        start_at = text.index(start)
        body = text.index("\n", start_at)
        end_at = text.index(end, body)
        sections[section] = "\n".join(
            line for line in text[body:end_at].splitlines()
            if line.strip() != "Table of Contents" and not line.strip().isdigit()
        ).strip()
    return sections


def tokens(text):
    return re.findall(r"[a-z0-9]+", text.lower())


def keyword_search(chunks, question, count):
    if not chunks:
        return []
    terms = set(tokens(question))
    frequencies = [Counter(tokens(chunk["text"])) for chunk in chunks]
    lengths = [sum(freq.values()) for freq in frequencies]
    average_length = sum(lengths) / len(lengths)
    weights = {}
    for term in terms:
        found = sum(term in freq for freq in frequencies)
        weights[term] = math.log1p((len(chunks) - found + 0.5) / (found + 0.5))
    scores = []
    for chunk, freq, length in zip(chunks, frequencies, lengths):
        normalizer = 1.2 * (0.25 + 0.75 * length / average_length)
        score = sum(weights[t] * freq[t] * 2.2 / (freq[t] + normalizer) for t in sorted(terms))
        scores.append((-score, chunk["id"], chunk))
    return [chunk for _, _, chunk in sorted(scores)[:count]]


def eligible(chunks, ticker, cutoff):
    return [
        chunk for chunk in chunks
        if chunk["ticker"] == ticker and datetime.fromisoformat(chunk["first_eligible_at"]) <= cutoff
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("filing", type=Path)
    parser.add_argument("--output", type=Path, default=Path("outputs/presentation"))
    parser.add_argument("--issuer-pdf", action="store_true")
    args = parser.parse_args()
    audit = json.loads(AUDIT.read_text())
    spec = json.loads(QUESTIONS.read_text())
    settings = spec["settings"]
    cutoff = datetime.fromisoformat(settings["cutoff"])
    raw = args.filing.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    expected_hash = PDF_SHA256 if args.issuer_pdf else audit["raw_sha256"]
    if digest != expected_hash:
        raise ValueError("Filing bytes do not match the verified source hash")
    sections = pdf_sections(args.filing, audit["accession"]) if args.issuer_pdf else extract_sections(raw, "10-K")
    if set(sections) != {"management_discussion", "risk_factors"} or not all(sections.values()):
        raise ValueError("Expected two nonempty filing sections")
    record = {
        "ticker": "NVDA", "accession_number": audit["accession"],
        "filing_date": audit["accepted_at"][:10], "source_url": audit["source_url"],
        "first_eligible_at": audit["eligible_at"], "sections": sections,
    }
    chunks = chunk_document(record, chunk_words=settings["chunk_words"], overlap_words=settings["overlap_words"])
    candidates = eligible(chunks, "NVDA", cutoff)
    if not candidates or (not args.issuer_pdf and len(candidates) != audit["chunk_count"]):
        raise ValueError("Unexpected eligible chunk coverage")
    embedder = LocalEmbedder(MODEL)
    index = FilingIndex(args.output / "index" / digest, embedder, model_id=MODEL)
    index.upsert(chunks)
    query_options = {"top_k": settings["top_k"], "lookback_months": 24}
    for ticker, test_cutoff in [("MSFT", cutoff), ("NVDA", datetime.fromisoformat(audit["accepted_at"]))]:
        if keyword_search(eligible(chunks, ticker, test_cutoff), "growth", settings["top_k"]):
            raise ValueError("Keyword retrieval returned ineligible passages")
        if index.search("growth", ticker=ticker, cutoff=test_cutoff, **query_options):
            raise ValueError("Embedding retrieval returned ineligible passages")

    by_passage = {(chunk["section"], chunk["text"]): chunk for chunk in candidates}
    packets = []
    for number, question in enumerate(spec["questions"], 1):
        hits = index.search(question, ticker="NVDA", cutoff=cutoff, **query_options)
        methods = {
            "keyword": keyword_search(candidates, question, settings["top_k"]),
            "embedding": [by_passage[(hit["metadata"]["section"], hit["text"])] for hit in hits],
        }
        for method, passages in methods.items():
            if len(passages) != settings["top_k"]:
                raise ValueError("Incomplete passage packet")
            evidence = "\n\n".join(f"P{i} {p['text']}" for i, p in enumerate(passages, 1))
            packets.append({
                "question_number": number, "method": method, "question": question,
                "passages": [{"citation": f"P{i}", "rank": i, **p} for i, p in enumerate(passages, 1)],
                "prompt": f"{spec['prompt']}\n\nQuestion: {question}\n\n{evidence}",
            })
    revision = getattr(embedder.model[0].auto_model.config, "_commit_hash", None)
    hub = Path(os.environ.get("HF_HUB_CACHE", Path(os.environ.get("HF_HOME", Path.home() / ".cache/huggingface")) / "hub"))
    ref = hub / "models--sentence-transformers--all-MiniLM-L6-v2/refs/main"
    if revision is None and ref.is_file():
        revision = ref.read_text().strip()
    result = {
        "run_at": datetime.now(timezone.utc).isoformat(), "sha256": digest,
        "source_format": "issuer_pdf" if args.issuer_pdf else "sec_html",
        "download_url": PDF_URL if args.issuer_pdf else audit["source_url"],
        "accepted_at": audit["accepted_at"], "settings": settings, "model": MODEL,
        "chunk_count": len(chunks),
        "section_words": {name: len(section.split()) for name, section in sections.items()},
        "model_revision": revision,
        "packets": packets,
    }
    (args.output / "retrieval.json").write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
