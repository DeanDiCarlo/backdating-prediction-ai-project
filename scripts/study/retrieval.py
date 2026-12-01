"""Freeze a verified NVIDIA corpus and run matched local retrieval comparisons."""
import argparse
from bisect import bisect_right
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from time import perf_counter
from zoneinfo import ZoneInfo

from scripts.presentation.retrieval import MODEL, keyword_search
from src.genai.chunking import chunk_document
from src.genai.sec_ingestion import first_eligible_open

SPEC = Path(__file__).with_name("benchmark.json")
ROOT = Path("outputs/study")
EASTERN = ZoneInfo("America/New_York")
RERANKER = "cross-encoder/ms-marco-MiniLM-L6-v2"
CDN = "https://d18rn0p25nwr6d.cloudfront.net/CIK-0001045810/"
FILINGS = {
    "fy21": ("0001045810-21-000010", "10-K", "2021-01-31", "2021-02-26T17:03:14",
             "0ec16816-55e2-4812-8f77-75cab5909247", "a9b562ceebfcc8e59869c66625409de01329753e9750da57984c946f2bd08eb7"),
    "q3": ("0001045810-21-000163", "10-Q", "2021-10-31", "2021-11-19T21:16:20",
           "420f1223-6131-4b97-b09d-3e9935257ed2", "d815b1e5345cb3fcd409d2500d9c84d6e3f7499b8763857a44237025ea287a04"),
    "fy22": ("0001045810-22-000036", "10-K", "2022-01-30", "2022-03-17T20:33:34",
             "ca04d49f-caab-436f-9e6f-e8493c8e8515", "61ce01bbcd3886fa512dce61613a242a95c081d60b2f8bc0583b2f89ccad40eb"),
}


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pdf_corpus(path, accession, form):
    from pypdf import PdfReader

    reader = PdfReader(path)
    if reader.metadata.title != accession:
        raise ValueError(f"Unexpected accession in {path}")
    text = ""
    page_starts = []
    for page in reader.pages:
        page_starts.append(len(text))
        page_text = page.extract_text().replace("\xa0", " ")
        lines = page_text.splitlines()
        cleaned = "\n".join(
            "" if line.strip() == "Table of Contents" or re.fullmatch(r"\d{1,3}", line.strip()) else line
            for line in lines
        )
        text += cleaned + "\n"
    quarterly = form == "10-Q"
    headings = {
        "management_discussion": (
            f"ITEM {2 if quarterly else 7}. MANAGEMENT’S DISCUSSION AND ANALYSIS",
            f"ITEM {'3' if quarterly else '7A'}. QUANTITATIVE AND QUALITATIVE DISCLOSURES",
        ),
        "risk_factors": (
            "ITEM 1A. RISK FACTORS",
            "ITEM 2. UNREGISTERED SALES" if quarterly else "ITEM 1B. UNRESOLVED STAFF COMMENTS",
        ),
    }
    sections = {}
    locators = {}
    for name, (heading, next_heading) in headings.items():
        start = text.index("\n", text.index(heading))
        end = text.index(next_heading, start)
        if end <= start:
            raise ValueError(f"Empty {name} in {path}")
        matches = list(re.finditer(r"\S+", text[start:end]))
        locators[name] = [bisect_right(page_starts, start + m.start()) for m in matches]
        sections[name] = " ".join(m.group() for m in matches)
    return sections, locators


def eligible(chunk, cutoff):
    timestamp = chunk.get("first_eligible_at")
    try:
        date = datetime.fromisoformat(timestamp)
    except (TypeError, ValueError):
        return False
    return date.tzinfo is not None and cutoff.tzinfo is not None and date <= cutoff


def prepare(root):
    chunks = []
    manifests = []
    for name, (accession, form, report, wall_time, file_id, digest) in FILINGS.items():
        path = root / "raw" / f"{name}.pdf"
        if hash_file(path) != digest:
            raise ValueError(f"Unverified bytes in {path}")
        sections, locators = pdf_corpus(path, accession, form)
        accepted = datetime.fromisoformat(wall_time).replace(tzinfo=EASTERN)
        index = f"https://www.sec.gov/Archives/edgar/data/1045810/{accession.replace('-', '')}/{accession}-index.htm"
        record = {
            "filing": name, "ticker": "NVDA", "accession_number": accession, "form": form,
            "report_period": report, "filing_date": ("2021-11-22" if name == "q3" else "2022-03-18" if name == "fy22" else "2021-02-26"),
            "accepted_at": accepted.isoformat(), "first_eligible_at": first_eligible_open(accepted.isoformat()),
            "sec_index": index, "source_url": f"{CDN}{file_id}.pdf", "sha256": digest,
            "path": str(path.relative_to(root)), "sections": {},
        }
        record_chunks = chunk_document({**record, "sections": sections}, chunk_words=350, overlap_words=50)
        for section, pages in locators.items():
            selected = [chunk for chunk in record_chunks if chunk["section"] == section]
            record["sections"][section] = {"words": len(pages), "pages": [pages[0], pages[-1]], "chunks": len(selected)}
            for offset, chunk in enumerate(selected):
                start = offset * 300
                end = start + len(chunk["text"].split())
                chunk.update(filing=name, form=form, report_period=report, pages=[pages[start], pages[end-1]],
                             token_span=[start, end], accepted_at=accepted.isoformat())
        manifests.append(record)
        chunks.extend(record_chunks)
    write_json(root / "corpus.json", {"filings": manifests, "chunks": chunks})
    print(f"Verified {len(manifests)} filings, {len(chunks)} chunks")


def gold_groups(case, chunks, cutoff):
    matches = []
    for filing, section, pattern in case["gold"]:
        spans = []
        for chunk in chunks:
            if chunk["filing"] == filing and chunk["section"] == section and eligible(chunk, cutoff):
                for found in re.finditer(pattern, chunk["text"], re.IGNORECASE):
                    spans.append({"id": chunk["id"], "start": found.start(), "end": found.end()})
        if not spans:
            raise ValueError(f"{case['id']} has no eligible gold evidence for {pattern}")
        matches.append(spans)
    return [[span for group in matches for span in group]] if case.get("alternatives") else matches


def freeze(root):
    corpus = json.loads((root / "corpus.json").read_text())
    spec = json.loads(SPEC.read_text())
    for case in spec["cases"]:
        cutoff = datetime.fromisoformat(spec["cutoffs"][case["date"]])
        case["cutoff"] = cutoff.isoformat()
        case["gold_groups"] = gold_groups(case, corpus["chunks"], cutoff)
    spec["corpus_sha256"] = hash_file(root / "corpus.json")
    spec["spec_sha256"] = hash_file(SPEC)
    write_json(root / "frozen-benchmark.json", spec)
    print(f"Froze {len(spec['cases'])} cases")


def rrf(first, second):
    scores = {}
    for rankings in (first, second):
        for rank, chunk_id in enumerate(rankings, 1):
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (60 + rank)
    return sorted(scores, key=lambda cid: (-scores[cid], cid))


def candidate_passages(chunks, ticker, cutoff, *, lookback=False):
    from src.common.dates import shift_months

    beginning = shift_months(cutoff.astimezone(EASTERN).date(), -24)
    return [
        chunk for chunk in chunks
        if chunk.get("ticker") == ticker and eligible(chunk, cutoff)
        and (not lookback or datetime.fromisoformat(chunk["first_eligible_at"]).astimezone(EASTERN).date() >= beginning)
    ]


MODEL_LOCK = {
    MODEL: ("1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
            "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db"),
    RERANKER: ("233902d25c440f23af6f7d6e94d2946bac0bee0a",
               "821d1aa69520101d6e0737f78a042ae25b19e5cb9160701909d10434f4aeb0ae"),
}


def model_snapshots():
    import os

    if not os.environ.get("HF_HOME"):
        raise ValueError("Set HF_HOME to the local directory containing the pinned Hugging Face cache")
    cache = Path(os.environ["HF_HOME"]) / "hub"
    paths = {}
    for model, (revision, digest) in MODEL_LOCK.items():
        snapshot = cache / ("models--" + model.replace("/", "--")) / "snapshots" / revision
        weights = snapshot / "model.safetensors"
        if not weights.is_file():
            raise ValueError(f"Missing pinned local model weights: {weights}")
        if hash_file(weights) != digest:
            raise ValueError(f"Unexpected SHA-256 for {weights}")
        paths[model] = snapshot
    return paths


def retrieve(root):
    from importlib.metadata import version

    import numpy as np
    import torch
    from sentence_transformers import CrossEncoder, SentenceTransformer

    torch.set_num_threads(1)
    corpus = json.loads((root / "corpus.json").read_text())
    spec = json.loads((root / "frozen-benchmark.json").read_text())
    if hash_file(root / "corpus.json") != spec["corpus_sha256"]:
        raise ValueError("Corpus has changed since benchmark freeze")
    chunks = sorted(corpus["chunks"], key=lambda row: row["id"])
    snapshots = model_snapshots()
    revisions = {model: path.name for model, path in snapshots.items()}
    embedder = SentenceTransformer(str(snapshots[MODEL]), device="cpu", local_files_only=True)
    reranker = CrossEncoder(str(snapshots[RERANKER]), device="cpu", local_files_only=True)
    initial = perf_counter()
    legacy = all("ticker" not in case for case in spec["cases"])
    vectors = embedder.encode([chunk["text"] for chunk in chunks], normalize_embeddings=True) if legacy else None
    candidate_vectors = {}
    index_seconds = perf_counter() - initial
    positions = {chunk["id"]: i for i, chunk in enumerate(chunks)}
    records = []
    for case in spec["cases"]:
        if case.get("status") == "blocked":
            continue
        cutoff = datetime.fromisoformat(case["cutoff"])
        candidates = candidate_passages(chunks, case.get("ticker", "NVDA"), cutoff, lookback=bool(case.get("ticker")))
        indices = [positions[chunk["id"]] for chunk in candidates]
        by_id = {chunk["id"]: chunk for chunk in candidates}
        if len(candidates) < 5:
            raise ValueError(f"{case['id']} has fewer than five eligible passages")
        key = tuple(by_id)
        if vectors is None and key not in candidate_vectors:
            candidate_vectors[key] = embedder.encode([p["text"] for p in candidates], normalize_embeddings=True)
        query = case["question"]
        start = perf_counter()
        bm25 = [chunk["id"] for chunk in keyword_search(candidates, query, 20)]
        keyword_seconds = perf_counter() - start
        start = perf_counter()
        query_vec = embedder.encode(query, normalize_embeddings=True)
        eligible_vectors = vectors[indices] if vectors is not None else candidate_vectors[key]
        similarities = np.asarray(eligible_vectors) @ query_vec
        dense = sorted(zip(similarities, by_id), key=lambda row: (-row[0], row[1]))
        dense_ids = [cid for _, cid in dense[:20]]
        dense_seconds = perf_counter() - start
        start = perf_counter()
        fused = rrf(bm25, dense_ids)
        fusion_seconds = perf_counter() - start
        start = perf_counter()
        inputs = [(query, by_id[cid]["text"]) for cid in fused[:20]]
        scores = reranker.predict(inputs, show_progress_bar=False)
        reranked = [cid for _, cid in sorted(zip(scores, fused[:20]), key=lambda row: (-row[0], row[1]))]
        rerank_seconds = perf_counter() - start
        times = keyword_seconds + dense_seconds + fusion_seconds
        variants = (("bm25", bm25, keyword_seconds), ("minilm", dense_ids, dense_seconds),
                    ("fusion", fused, times), ("rerank", reranked, times + rerank_seconds))
        for method, ranking, elapsed in variants:
            top = ranking[:5]
            if len(top) != 5 or any(cid not in by_id for cid in ranking):
                raise ValueError("Invalid candidate ranking")
            groups = case["gold_groups"]
            covered = sum(any(span["id"] in top for span in group) for group in groups)
            records.append({"case": case["id"], "method": method, "ranked": ranking, "top5": top,
                            "eligible_count": len(indices), "candidate_sha256": hashlib.sha256("\n".join(by_id).encode()).hexdigest(), "seconds": elapsed,
                            "gold_covered": covered, "gold_required": len(groups)})
        print(f"{case['id']} complete", flush=True)
    write_json(root / "retrieval.json", {"records": records, "index_seconds": index_seconds,
               "benchmark_sha256": hash_file(root / "frozen-benchmark.json"), "revisions": revisions,
               "versions": {package: version(package) for package in ["sentence-transformers", "torch", "numpy"]}})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("prepare", "freeze", "retrieve"))
    parser.add_argument("--output", type=Path, default=ROOT)
    args = parser.parse_args()
    {"prepare": prepare, "freeze": freeze, "retrieve": retrieve}[args.stage](args.output)


if __name__ == "__main__":
    main()
