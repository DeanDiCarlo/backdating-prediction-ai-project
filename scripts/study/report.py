"""Verify saved study runs and generate the evidence package."""
import argparse
from collections import Counter
import csv
from datetime import datetime
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from statistics import median

from scripts.study.generate import METHODS, labels, messages, validate
from scripts.study.retrieval import ROOT, eligible, hash_file, write_json

NAMES = {"bm25": "BM25", "minilm": "MiniLM", "fusion": "Rank fusion", "rerank": "Fusion + reranker"}
SECOND_REVIEW = {"S02", "S05", "C02", "C05", "N01", "N05"}


def make_review(root, cases, passages, responses, *, secondary=SECOND_REVIEW):
    packets, key = {}, {}
    for pair, response in responses.items():
        case_id, method = pair
        packet_id = sha256(f"finsight-review:{case_id}:{method}".encode()).hexdigest()[:12]
        case = cases[case_id]
        raw = response.get("raw") or {}
        choices = raw.get("choices", [])
        packets[packet_id] = {
            "case": case_id, "cutoff": case["cutoff"], "question": case["question"],
            "expected": case["expected"], "type": case["type"], "gold": case["gold_groups"],
            "raw_answer": choices[0]["message"]["content"] if choices else None,
            "validation_error": response["error"], "answer": response["parsed"],
            "passages": labels([passages[cid] for cid in response["top5"]]),
        }
        key[packet_id] = method
    write_json(root / "review-packets.json", dict(sorted(packets.items())))
    write_json(root / "review-method-key.json", key)
    for filename, selected in [
        ("review-primary.csv", set(cases)), ("review-secondary.csv", secondary),
    ]:
        path = root / filename
        packet_ids = [pid for pid in sorted(packets) if packets[pid]["case"] in selected]
        with path.open("a+", newline="") as stream:
            stream.seek(0)
            existing = {row["packet_id"] for row in csv.DictReader(stream)}
            writer = csv.writer(stream)
            if not stream.tell():
                writer.writerow(["packet_id", "case", "reviewer", "correct_and_fully_supported",
                                 "supported_claims", "total_factual_claims", "notes"])
            for pid in packet_ids:
                if pid not in existing:
                    writer.writerow([pid, packets[pid]["case"], "", "", "", "", ""])
    return key


def human_scores(root, key, cases, packets):
    reviews = {}
    for role in ("primary", "secondary"):
        path = root / f"review-{role}.csv"
        with path.open(newline="") as stream:
            rows = list(csv.DictReader(stream))
        reviewed = {}
        for row in rows:
            if not row["reviewer"].strip():
                continue
            pid = row["packet_id"]
            if pid in reviewed or pid not in key:
                raise ValueError(f"Bad or duplicate review ID {pid} in {path}")
            if row["case"] != packets[pid]["case"] or row["case"] not in cases:
                raise ValueError(f"Review case mismatch for {pid}")
            if row["correct_and_fully_supported"] not in {"0", "1"}:
                raise ValueError(f"Expected a 0 or 1 judgment for {pid}")
            supported, total = int(row["supported_claims"]), int(row["total_factual_claims"])
            if not 0 <= supported <= total:
                raise ValueError(f"Invalid claim counts for {pid}")
            reviewed[pid] = {"pass": int(row["correct_and_fully_supported"]), "supported": supported, "total": total}
        reviews[role] = reviewed
    overlap = set(reviews["primary"]) & set(reviews["secondary"])
    disagreements = sum(reviews["primary"][pid] != reviews["secondary"][pid] for pid in overlap)
    per_method = {}
    for method in METHODS:
        selected = [v for pid, v in reviews["primary"].items() if key[pid] == method]
        per_method[method] = {"reviewed": len(selected), "correct": sum(v["pass"] for v in selected),
                              "supported_claims": sum(v["supported"] for v in selected),
                              "total_claims": sum(v["total"] for v in selected)}
    return {"primary_reviewed": len(reviews["primary"]), "secondary_reviewed": len(reviews["secondary"]),
            "double_reviewed": len(overlap), "disagreements": disagreements,
            "disagreement_details": [{"packet_id": pid, "primary": reviews["primary"][pid],
                                      "secondary": reviews["secondary"][pid]} for pid in sorted(overlap)
                                     if reviews["primary"][pid] != reviews["secondary"][pid]],
            "by_method": per_method}


def svg_chart(root, score):
    rows = []
    for i, (method, name) in enumerate(NAMES.items()):
        y = 120 + i * 58
        single = score["retrieval"][method]["single"]["covered"]
        cross = score["retrieval"][method]["cross"]["covered"]
        rows.append(f'<text x="24" y="{y+20}">{escape(name)}</text>')
        rows.append(f'<rect x="225" y="{y}" width="{single*40}" height="28" fill="#536e86"/>')
        rows.append(f'<rect x="{225+single*40}" y="{y}" width="{cross*40}" height="28" fill="#057b66"/>')
        rows.append(f'<text x="{235+(single+cross)*40}" y="{y+20}">{single+cross}/12</text>')
    (root / "evidence-coverage.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="800" height="426" font-family="sans-serif" font-size="18" fill="#132638">'
        '<rect width="800" height="426" fill="#f7f9fa"/>'
        '<text x="24" y="42" font-size="28" font-weight="bold">Complete evidence in the top five</text>'
        '<text x="24" y="76">12 answerable questions across three NVIDIA filings</text>'
        + "".join(rows)
        + '<rect x="24" y="369" width="18" height="18" fill="#536e86"/>'
        '<text x="50" y="384">Single-filing cases</text>'
        '<rect x="250" y="369" width="18" height="18" fill="#057b66"/>'
        '<text x="276" y="384">Cross-filing cases</text></svg>'
    )


def svg_timeline(root):
    entries = [
        (108, "FY2021 10-K", "Mar 1, 2021", "Arm agreement pending"),
        (294, "FY2022 Q3 10-Q", "Nov 22, 2021", "Arm agreement pending"),
        (480, "January cutoff", "Jan 3, 2022", "Two filings eligible"),
        (666, "FY2022 10-K", "Mar 18, 2022", "Termination disclosed"),
        (852, "March cutoff", "Mar 21, 2022", "Three filings eligible"),
    ]
    rows = []
    for x, title, date, detail in entries:
        rows.append(f'<circle cx="{x}" cy="126" r="8" fill="#057b66"/>')
        rows.append(f'<text x="{x}" y="100" font-weight="bold">{title}</text>')
        rows.append(f'<text x="{x}" y="158">{date}</text><text x="{x}" y="183" font-size="15">{detail}</text>')
    (root / "filing-timeline.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="970" height="230" font-family="sans-serif" font-size="17" fill="#132638">'
        '<rect width="970" height="230" fill="#f7f9fa"/>'
        '<text x="24" y="40" font-size="28" font-weight="bold">When each filing became eligible</text>'
        '<line x1="108" y1="126" x2="852" y2="126" stroke="#a9bcc7" stroke-width="2"/>'
        '<g text-anchor="middle">' + "".join(rows) + '</g></svg>'
    )


def run(root):
    corpus = json.loads((root / "corpus.json").read_text())
    benchmark = json.loads((root / "frozen-benchmark.json").read_text())
    retrieval = json.loads((root / "retrieval.json").read_text())
    if (benchmark["corpus_sha256"] != hash_file(root / "corpus.json")
            or retrieval["benchmark_sha256"] != hash_file(root / "frozen-benchmark.json")):
        raise ValueError("Corpus or benchmark digest mismatch")
    cases = {case["id"]: case for case in benchmark["cases"]}
    passages = {chunk["id"]: chunk for chunk in corpus["chunks"]}
    for filing in corpus["filings"]:
        if hash_file(root / filing["path"]) != filing["sha256"]:
            raise ValueError("Local filing hash mismatch")
    rankings = {(row["case"], row["method"]): row for row in retrieval["records"]}
    if set(rankings) != {(case, method) for case in cases for method in NAMES} or len(rankings) != len(retrieval["records"]):
        raise ValueError("Missing or duplicate retrieval results")
    responses = {}
    for path in sorted((root / "responses").glob("*.json")):
        row = json.loads(path.read_text())
        pair = (row["case"], row["method"])
        if pair in responses or row["method"] not in METHODS or row["top5"] != rankings[pair]["top5"]:
            raise ValueError("Unexpected or mismatched response")
        responses[pair] = row
    for pair, ranking in rankings.items():
        case = cases[pair[0]]
        cutoff = datetime.fromisoformat(case["cutoff"])
        if (any(not eligible(passages[cid], cutoff) for cid in ranking["ranked"])
                or len(set(ranking["top5"])) != 5 or ranking["ranked"][:5] != ranking["top5"]):
            raise ValueError(f"Invalid or ineligible results for {pair}")
        response = responses.get(pair)
        if response is None:
            continue
        context = labels([passages[cid] for cid in ranking["top5"]])
        if messages(case["question"], case["cutoff"], context) != response["messages"]:
            raise ValueError(f"Saved prompt does not match eligible context for {pair}")
        if response["parsed"] is not None:
            saved = response["raw"]["choices"][0]["message"]["content"]
            parsed, error = validate(saved, context, cutoff)
            if error or parsed != response["parsed"]:
                raise ValueError("Saved citation validation mismatch")

    score = {"filings": len(corpus["filings"]), "chunks": len(passages), "cases": len(cases),
             "retrieval_runs": len(rankings), "retrieval_future_violations": 0,
             "answers_attempted": len(responses), "answers_expected": len(cases)*len(METHODS),
             "retrieval": {}, "generation_checks": {}}
    for method in NAMES:
        subset = [row for pair, row in rankings.items() if pair[1] == method]
        result = {}
        for group in ("single", "cross", "answerable"):
            measured = [row for row in subset if row["gold_required"] and
                        (group == "answerable" or cases[row["case"]]["type"] == group)]
            result[group] = {"covered": sum(row["gold_covered"] == row["gold_required"] for row in measured),
                             "cases": len(measured)}
        score["retrieval"][method] = {**result, "median_seconds": median(x["seconds"] for x in subset)}
    for method in METHODS:
        subset = [row for pair, row in responses.items() if pair[1] == method]
        count = Counter(row["error"] or row["parsed"]["status"] for row in subset)
        score["generation_checks"][method] = {
            "statuses": count, "attempted": len(subset),
            "abstained_on_unanswerable": sum(row["parsed"] is not None and row["parsed"]["status"] == "abstain"
                                            for row in subset if cases[row["case"]]["type"] == "unanswerable"),
            "unanswerable_attempted": sum(cases[row["case"]]["type"] == "unanswerable" for row in subset),
            "median_seconds": median(row["seconds"] for row in subset) if subset else None,
        }
    key = make_review(root, cases, passages, responses)
    packets = json.loads((root / "review-packets.json").read_text())
    score["human_review"] = human_scores(root, key, cases, packets)
    write_json(root / "scorecard.json", score)
    svg_chart(root, score)
    svg_timeline(root)
    examples = {}
    arm_change = cases["C02"]["gold_groups"]
    arm_charge = cases["S06"]["gold_groups"]
    for case_id in ("N01", "C02"):
        case = cases[case_id]
        source_events = [
            ("Pending acquisition", arm_change[0][0]),
            ("Termination announced", arm_change[1][0]),
            ("Intended write-off", arm_charge[0][0]),
        ]
        disclosures = []
        for title, span in source_events:
            chunk = passages[span["id"]]
            if eligible(chunk, datetime.fromisoformat(case["cutoff"])):
                disclosures.append({"title": title, "chunk": chunk,
                                    "excerpt": chunk["text"][span["start"]:span["end"]]})
        examples[case["date"]] = {"case": case, "methods": {}, "disclosures": disclosures}
        for method in NAMES:
            ranking = rankings[case_id, method]
            response = responses.get((case_id, method))
            examples[case["date"]]["methods"][method] = {
                "passages": labels([passages[cid] for cid in ranking["top5"]]),
                "answer": response["parsed"] if response else None,
                "status": response["error"] if response else "No answer recorded for this method",
            }
    replay = {"filings": corpus["filings"], "replay": examples, "names": NAMES}
    template = Path(__file__).with_name("replay.html").read_text()
    data = json.dumps(replay, ensure_ascii=True).replace("<", "\\u003c")
    (root / "replay.html").write_text(template.replace("<!-- STUDY_DATA -->", data))
    print(json.dumps(score, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT)
    run(parser.parse_args().output)


if __name__ == "__main__":
    main()
