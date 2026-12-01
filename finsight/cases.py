"""Prespecified questions and evidence requirements for the fixed cohort."""
from datetime import datetime
import re

from finsight.corpus import UNIVERSE
from scripts.study.retrieval import candidate_passages, eligible, hash_file, write_json


TOPICS = {
    "AAPL": (
        ("outsourced manufacturing", "Apple relies on outsourcing partners for manufacturing",
         r"(?:outsourc\w*|third.party).{0,130}(?:manufactur\w*|assembl\w*)"),
        ("foreign exchange exposure", "Changes in exchange rates can affect reported results",
         r"(?:foreign exchange|foreign currenc\w*).{0,135}(?:adverse\w*|impact\w*|affect\w*)")),
    "MSFT": (
        ("data center capacity", "Cloud operations depend on data center capacity",
         r"(?:data center\w*|datacenter\w*).{0,160}(?:capacit\w*|availab\w*|operation\w*)"),
        ("competition", "Microsoft faces competition across its products or services",
         r"(?:competit\w*|compet\w*).{0,140}(?:products|services|cloud)")),
    "NVDA": (
        ("third-party fabrication", "NVIDIA relies on third parties to manufacture its products",
         r"(?:third.part\w*|foundr\w*).{0,145}(?:fabricat\w*|manufactur\w*|assembl\w*)"),
        ("export controls", "Export controls can restrict NVIDIA's ability to sell products",
         r"(?:export control\w*|licens\w* requirement\w*).{0,160}(?:sell\w*|sale\w*|product\w*|restrict\w*)")),
    "JPM": (
        ("cybersecurity incidents", "Cyber incidents can disrupt operations or compromise data",
         r"(?:cyber\w*|security breach\w*).{0,160}(?:disrupt\w*|operation\w*|data|loss\w*)"),
        ("credit losses", "Borrower or counterparty default exposes the firm to losses",
         r"(?:borrower\w*|counterpart\w*).{0,160}(?:default\w*|loss\w*|obligat\w*)")),
    "XOM": (
        ("commodity price volatility", "Changes in oil or gas prices can materially affect results",
         r"(?:oil and gas|crude oil|natural gas|commodity).{0,135}(?:prices|volatility)"),
        ("climate regulation", "Climate policies can increase costs or affect the business",
         r"(?:climate change|greenhouse gas\w*).{0,160}(?:regulat\w*|cost\w*|polic\w*)")),
    "JNJ": (
        ("product liability claims", "Product liability can result in litigation or financial exposure",
         r"(?:product liability|product.liability).{0,145}(?:litigat\w*|claims|damages|loss\w*)"),
        ("health care pricing", "Pricing or reimbursement measures can affect product sales or results",
         r"(?:reimbursement|pricing pressure\w*).{0,150}(?:revenue\w*|sales|results|product\w*)")),
    "COST": (
        ("supplier dependence", "Supplier issues can affect merchandise availability or costs",
         r"(?:suppliers|vendors|supply chain).{0,160}(?:merchandise|inventory|cost\w*|product\w*)"),
        ("membership renewals", "Member renewals affect revenue or profitability",
         r"(?:renewal\w*|renew\w*).{0,130}(?:membership|profit\w*|revenue\w*|fees)")),
    "CAT": (
        ("dealer network", "Caterpillar depends on its dealers for distribution or service",
         r"(?:dealers|dealer network).{0,155}(?:distribut\w*|servic\w*|sell\w*|sales)"),
        ("input costs", "Material or component costs can affect margins or results",
         r"(?:raw material\w*|component\w*).{0,135}(?:cost\w*|price\w*|margin\w*)")),
}


def specifications():
    cases = []
    for ticker in UNIVERSE:
        for number, (topic, fact, pattern) in enumerate(TOPICS[ticker], 1):
            def requirement(year):
                return {"report_year": year, "form": "10-K", "section": "risk_factors",
                        "expected_fact": fact, "pattern": pattern}

            prior, recent = (2023, 2024) if ticker == "NVDA" else (2022, 2023)
            for kind, years, question in [
                ("single", [recent], f"What risk mechanism involving {topic} does the 10-K for the annual period ending in {recent} describe?"),
                ("cross", [prior, recent], f"How do the 10-Ks for the annual periods ending in {prior} and {recent} describe {topic}? Identify the disclosure in each filing."),
            ]:
                cases.append({"id": f"{ticker}-{kind}-{number}", "ticker": ticker, "type": kind,
                              "quarter": "2024Q2", "question": question,
                              "requirements": [requirement(year) for year in years]})
        cases.extend([
            {"id": f"{ticker}-future", "ticker": ticker, "type": "future", "quarter": "2022Q4",
             "question": "What did the 10-K for the annual period ending in 2023 disclose about the most significant operations risk?",
             "requirements": [], "future_report_year": 2023},
            {"id": f"{ticker}-gap", "ticker": ticker, "type": "gap", "quarter": "2024Q2",
             "question": "What was the exact total US-dollar value of purchase orders canceled by this company's three largest suppliers in March 2024?",
             "requirements": []},
        ])
    return cases


def freeze(root, corpus):
    frozen = []
    for spec in specifications():
        cutoff = datetime.fromisoformat(corpus["cutoffs"][spec["quarter"]])
        candidates = candidate_passages(corpus["chunks"], spec["ticker"], cutoff, lookback=True)
        groups = []
        reasons = []
        if len(candidates) < 5:
            reasons.append("Fewer than five eligible passages")
        for requirement in spec["requirements"]:
            spans = []
            for chunk in candidates:
                if (chunk["form"] != requirement["form"] or chunk["section"] != requirement["section"]
                        or int(chunk["report_period"][:4]) != requirement["report_year"]):
                    continue
                for match in re.finditer(requirement["pattern"], chunk["text"], re.IGNORECASE):
                    spans.append({"id": chunk["id"], "start": match.start(), "end": match.end()})
            if not spans:
                reasons.append(f"No eligible source span for {requirement['report_year']} {requirement['form']}")
            groups.append(spans)
        if "future_report_year" in spec:
            future_filings = [record for record in corpus["filings"] if record["ticker"] == spec["ticker"]
                              and record["form"] == "10-K"
                              and int(record["report_period"][:4]) == spec["future_report_year"]]
            if not future_filings or any(eligible(record, cutoff) for record in future_filings):
                reasons.append("Future filing not verified")
        expected = "Evidence-supported answer" if groups else "Abstain because the requested evidence is unavailable"
        case = {**spec, "cutoff": cutoff.isoformat(), "gold_groups": groups, "expected": expected,
                "status": "blocked" if reasons else "ready", "blocked_reasons": reasons}
        frozen.append(case)
    manifest = {"corpus_sha256": hash_file(root / "corpus.json"), "cases": frozen}
    write_json(root / "frozen-benchmark.json", manifest)
    return manifest
