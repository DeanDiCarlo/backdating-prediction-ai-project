"""Dictionary and year-over-year change features from Risk Factors, with no language model."""
from collections import Counter
import csv
import gzip
from datetime import date, datetime
from functools import cache
import json
from math import log, sqrt
import re

SECTION = "risk_factors"
MINIMUM_WORDS = 500
MAXIMUM_AGE_DAYS = 460  # an annual report older than this has been superseded or the issuer stopped filing
PRIOR_GAP_DAYS = (300, 430)
TEXT = ["rf_log_words", "rf_negative_share", "rf_uncertainty_share", "rf_similarity", "rf_length_change",
        "rf_negative_change", "filing_age_days"]
LEXICON_URL = "https://raw.githubusercontent.com/nickderobertis/pysentiment/master/pysentiment2/static/LM.csv"  # Loughran-McDonald
WORD = re.compile(r"[a-z]{2,}")


def lexicon(path):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    return {name: {row["Word"].lower() for row in rows if row[name] not in ("", "0")}
            for name in ("Negative", "Uncertainty")}


def cosine(left, right):
    dot = sum(count * right[word] for word, count in left.items() if word in right)
    return dot / sqrt(sum(c * c for c in left.values()) * sum(c * c for c in right.values()))


def select(filings, cutoff):
    """Newest eligible annual report and the one for the fiscal year before it."""
    known = [f for f in filings if datetime.fromisoformat(f["first_eligible_at"]) <= cutoff]
    if not known:
        return None, None
    current = max(known, key=lambda f: (f["report_period"], f["first_eligible_at"]))
    period = date.fromisoformat(current["report_period"])
    prior = [f for f in known
             if PRIOR_GAP_DAYS[0] <= (period - date.fromisoformat(f["report_period"])).days <= PRIOR_GAP_DAYS[1]]
    return current, max(prior, key=lambda f: f["first_eligible_at"]) if prior else None


def build(output, root, universe_path, lexicon_path):
    words = lexicon(lexicon_path)
    universe = json.loads(universe_path.read_text(encoding="utf-8"))
    by_cik = {}
    for record in json.loads((root / "filings.json").read_text(encoding="utf-8"))["filings"]:
        if record["status"] == "usable" and record["words"][SECTION] >= MINIMUM_WORDS:
            by_cik.setdefault(record["cik"], []).append(record)

    @cache
    def stats(accession):
        body = json.loads((root / "sections" / f"{accession}.json").read_text(encoding="utf-8"))["sections"][SECTION]
        counts = Counter(WORD.findall(body.lower()))
        total = sum(counts.values())
        return counts, total, {name: sum(counts[w] for w in group if w in counts) / total for name, group in words.items()}

    @cache
    def industry(cik):  # two-digit SIC group from the cached SEC submissions record
        record = json.loads(gzip.decompress((root / "submissions" / f"CIK{cik}.json.gz").read_bytes()))
        return (record.get("sic") or "")[:2]

    fields = ["quarter", "cik", "sic2", "accession", "prior_accession", *TEXT]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        for decision in universe["decisions"]:
            cutoff = datetime.fromisoformat(decision["cutoff"])
            for member in decision["members"]:
                current, prior = select(by_cik.get(member["cik"], []), cutoff)
                if current is None:
                    continue
                age = (cutoff - datetime.fromisoformat(current["first_eligible_at"])).days
                if age > MAXIMUM_AGE_DAYS:
                    continue
                counts, total, shares = stats(current["accession_number"])
                row = {"quarter": decision["quarter"], "cik": member["cik"], "sic2": industry(member["cik"]), "accession": current["accession_number"],
                       "rf_log_words": log(total), "rf_negative_share": shares["Negative"],
                       "rf_uncertainty_share": shares["Uncertainty"], "filing_age_days": age}
                if prior:
                    before, before_total, before_shares = stats(prior["accession_number"])
                    row |= {"prior_accession": prior["accession_number"], "rf_similarity": cosine(counts, before),
                            "rf_length_change": log(total / before_total),
                            "rf_negative_change": shares["Negative"] - before_shares["Negative"]}
                writer.writerow({k: f"{v:.8g}" if isinstance(v, float) else v for k, v in row.items()})
