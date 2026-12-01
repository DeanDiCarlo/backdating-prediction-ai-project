"""Summarize benchmark coverage and package blind review and offline replay."""
from collections import Counter
from html import escape
from statistics import median
import json

from finsight.replay import render
from scripts.study.generate import METHODS, labels, messages, validate
from scripts.study.report import NAMES, human_scores, make_review
from scripts.study.retrieval import candidate_passages, hash_file, write_json
from datetime import datetime


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def heatmap(coverage):
    tickers = list(dict.fromkeys(row["ticker"] for row in coverage))
    quarters = list(dict.fromkeys(row["quarter"] for row in coverage))
    cells = {(row["ticker"], row["quarter"]): row for row in coverage}
    table = '<style>table{border-collapse:collapse;font-size:.8rem}th,td{padding:.35em;text-align:center}</style>'
    table += "<h2>Filing coverage</h2><p>Usable / known filings in the 24-month lookback. ? indicates incomplete SEC submissions.</p>"
    table += "<div style='overflow:auto'><table><tr><th>Company</th>"
    table += "".join(f"<th>{escape(q)}</th>" for q in quarters) + "</tr>"
    for ticker in tickers:
        table += f"<tr><th>{escape(ticker)}</th>"
        for quarter in quarters:
            row = cells[ticker, quarter]
            n, total = row["usable"], row["known"]
            color = "#e1e6ec" if not total else f"hsl(161 38% {95 - int(24*n/total)}%)"
            suffix = "" if row["submissions_complete"] else "?"
            table += f"<td style='background:{color}'>{n}/{total}{suffix}</td>"
        table += "</tr>"
    return table + "</table></div>"


def publish(root):
    corpus = read(root / "corpus.json")
    spec_path = root / "frozen-benchmark.json"
    spec = read(spec_path)
    if spec["corpus_sha256"] != hash_file(root / "corpus.json"):
        raise ValueError("Benchmark does not match the frozen corpus")
    for filing in corpus["filings"]:
        if filing["status"] == "usable" and hash_file(root / filing["path"]) != filing["sha256"]:
            raise ValueError(f"Filing digest mismatch for {filing['accession_number']}")
    all_cases = {c["id"]: c for c in spec["cases"]}
    cases = {cid: case for cid, case in all_cases.items() if case["status"] == "ready"}
    chunks = {p["id"]: p for p in corpus["chunks"]}
    rankings_path = root / "retrieval.json"
    rankings = read(rankings_path) if rankings_path.exists() else {"records": []}
    if rankings_path.exists() and rankings["benchmark_sha256"] != hash_file(spec_path):
        raise ValueError("Ranking does not match the frozen benchmark")
    records = {}
    responses = {}
    entries = [{**c, "method": "Blocked", "passages": {}, "answer": None,
                "error": "; ".join(c["blocked_reasons"])} for c in all_cases.values() if c["id"] not in cases]
    for row in rankings["records"]:
        cid, method = pair = (row["case"], row["method"])
        case = cases[cid]
        cutoff = datetime.fromisoformat(case["cutoff"])
        allowed = {p["id"] for p in candidate_passages(corpus["chunks"], case["ticker"], cutoff, lookback=True)}
        if (pair in records or method not in NAMES or row["top5"] != row["ranked"][:5]
                or len(set(row["top5"])) != 5 or not set(row["ranked"]) <= allowed):
            raise ValueError(f"Invalid ranking for {pair}")
        records[pair] = row
        passages = labels([chunks[pid] for pid in row["top5"]])
        file = root / "responses" / f"{cid}-{method}.json"
        response = read(file) if file.exists() and method in METHODS else None
        if response:
            if (response["case"], response["method"], response["top5"], response["messages"]) != (
                cid, method, row["top5"], messages(case["question"], case["cutoff"], passages)
            ):
                raise ValueError(f"Invalid saved context for {pair}")
            if response["parsed"] is not None:
                text = response["raw"]["choices"][0]["message"]["content"]
                if validate(text, passages, cutoff, ticker=case["ticker"]) != (response["parsed"], None):
                    raise ValueError(f"Saved response did not validate for {pair}")
            responses[pair] = response
        entries.append({**case, "method": NAMES[method], "passages": passages,
                        "answer": response["parsed"] if response else None, "error": response["error"] if response else None})
    score = {"candidate_company_dates": len(corpus["coverage"]), "planned_cases": len(all_cases),
             "ready_cases": len(cases), "blocked_cases": len(all_cases) - len(cases),
             "retrieval_planned": len(all_cases) * len(NAMES), "retrieval_completed": len(records),
             "answers_planned": len(all_cases) * len(METHODS), "answers_attempted": len(responses),
             "retrieval": {}, "structural_validation": {}}
    if rankings_path.exists() and len(records) != len(cases) * len(NAMES):
        raise ValueError("Missing rankings for one or more ready cases")
    for method in NAMES:
        score["retrieval"][method] = {}
        for kind in ("single", "cross", "future", "gap"):
            subset = [r for (cid, m), r in records.items() if m == method and cases[cid]["type"] == kind]
            complete = sum(all(any(span["id"] in r["top5"] for span in group)
                               for group in cases[r["case"]]["gold_groups"]) for r in subset)
            score["retrieval"][method][kind] = {"evaluated": len(subset),
                 "complete_evidence": complete if kind in ("single", "cross") else None,
                 "median_seconds": median(r["seconds"] for r in subset) if subset else None}
    for method in METHODS:
        subset = [r for (_, m), r in responses.items() if m == method]
        abstention = [r for r in subset if cases[r["case"]]["type"] in ("future", "gap")]
        score["structural_validation"][method] = {
            "attempted": len(subset), "valid": sum(r["parsed"] is not None for r in subset),
            "errors": Counter(r["error"] for r in subset if r["error"]),
            "abstention_cases_attempted": len(abstention),
            "abstained": sum((r["parsed"] or {}).get("status") == "abstain" for r in abstention),
        }
    secondary = set()
    seen = set()
    for cid, case in sorted(cases.items()):
        kind = case["type"] if case["type"] in ("single", "cross") else "abstention"
        group = (case["ticker"], kind)
        if group not in seen:
            seen.add(group)
            secondary.add(cid)
    review_cases = {cid: {**c, "expected": [r["expected_fact"] for r in c["requirements"]] or c["expected"]}
                    for cid, c in cases.items()}
    key = make_review(root, review_cases, chunks, responses, secondary=secondary)
    score["human_review"] = human_scores(root, key, review_cases, read(root / "review-packets.json"))
    write_json(root / "scorecard.json", score)
    write_json(root / "replay.json", entries)
    render(root / "replay.html", "FinSight eight-company benchmark",
           f"{len(records)} of {score['retrieval_planned']} planned retrieval runs and {len(responses)} of "
           f"{score['answers_planned']} planned answers. {score['blocked_cases']} blocked cases.",
           entries, heading_extra=heatmap(corpus["coverage"]) + '<p><a href="scorecard.json">Benchmark scorecard</a></p>')
