"""Model C: a local LLM reads the Risk Factors passages that changed since the prior annual report.

`packet` runs where the filings are. `read` needs only the packet, the standard library and an
OpenAI-compatible chat endpoint (Ollama, llama-server, LM Studio). `features` turns readings into model inputs.
"""
import csv
import json
from random import Random
import re
from urllib.request import Request, urlopen

from scripts.study.retrieval import hash_file, write_json

SEED = 20261201
ISSUERS = 100
PASSAGES = 8
PASSAGE_WORDS = 220
MINIMUM_PARAGRAPH_WORDS = 40
CHANGED_BELOW = 0.5  # word-set Jaccard overlap with the closest paragraph in the prior report
VARIANTS = ("named", "masked")
OUTLOOKS = {"worse": -1, "same": 0, "better": 1}
WORD = re.compile(r"[a-z]{3,}")
SUFFIX = re.compile(r"[\s,]+(inc|corp|corporation|co|company|ltd|plc|llc|lp|holdings|group|n\.?v|s\.?a|the)\.?$", re.I)
SYSTEM = (
    "You are an equity analyst. You are shown numbered passages from the Risk Factors section of a company's "
    "newest annual report. Each passage is new or substantially rewritten compared with the prior year's report. "
    "Using only these passages, judge whether the company's risk profile got worse, stayed the same, or got better "
    "compared with the prior year. Boilerplate, reordering and routine legal updates count as 'same'. "
    "Do not use any knowledge of what happened to the company or the market afterwards. "
    'Answer with one JSON object: {"outlook": "worse"|"same"|"better", "severity": 0-3, '
    '"citations": [passage numbers that support the judgment], "reason": "one sentence"}. '
    "Severity 0 means immaterial and 3 means a threat to the core business. Cite at least one passage unless the outlook is 'same'."
)


def paragraphs(body):
    return [p.strip() for p in body.split("\n") if len(p.split()) >= MINIMUM_PARAGRAPH_WORDS]


def changed(current, prior):
    """Paragraphs of the current report ordered from least to most similar to anything in the prior report."""
    before = [set(WORD.findall(p.lower())) for p in paragraphs(prior)]
    rows = []
    for position, paragraph in enumerate(paragraphs(current)):
        words = set(WORD.findall(paragraph.lower()))
        overlap = max((len(words & other) / len(words | other) for other in before), default=0.0)
        if overlap < CHANGED_BELOW:
            rows.append((overlap, position, paragraph))
    return [(round(overlap, 3), " ".join(text.split()[:PASSAGE_WORDS])) for overlap, _, text in sorted(rows)[:PASSAGES]]


def mask(text, names):
    for name in sorted(names, key=len, reverse=True):
        text = re.sub(rf"\b{re.escape(name)}\b(?:'s|’s)?", "the Company", text, flags=re.I)
    return re.sub(r"\b(?:19|20)\d{2}\b", "[YEAR]", text)


def aliases(title, ticker):
    short = title
    while SUFFIX.search(short):
        short = SUFFIX.sub("", short)
    return {name for name in (title, short, short.replace("&", "and"), ticker) if len(name) >= 3}


def packet(output, root, text_path, tickers_path):
    titles = {str(row["cik_str"]).zfill(10): row for row in json.loads(tickers_path.read_text(encoding="utf-8")).values()}
    with text_path.open(encoding="utf-8", newline="") as stream:
        pairs = sorted({(row["cik"], row["accession"], row["prior_accession"])
                        for row in csv.DictReader(stream) if row["prior_accession"]})
    chosen = set(Random(SEED).sample(sorted({cik for cik, _, _ in pairs}), ISSUERS))
    count = 0
    with output.open("w", encoding="utf-8", newline="\n") as stream:
        for cik, accession, prior in pairs:
            if cik not in chosen:
                continue
            body, before = (json.loads((root / "sections" / f"{a}.json").read_text(encoding="utf-8"))["sections"]["risk_factors"]
                            for a in (accession, prior))
            passages = changed(body, before)
            names = aliases(titles[cik]["title"], titles[cik]["ticker"])
            row = {"cik": cik, "ticker": titles[cik]["ticker"], "accession": accession, "prior_accession": prior,
                   "overlaps": [overlap for overlap, _ in passages],
                   "named": [text for _, text in passages], "masked": [mask(text, names) for _, text in passages]}
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            count += 1
    write_json(output.with_suffix(".json"), {"sha256": hash_file(output), "pairs": count, "issuers": ISSUERS, "seed": SEED,
               "passages": PASSAGES, "passage_words": PASSAGE_WORDS, "changed_below": CHANGED_BELOW, "system": SYSTEM})


def validate(content, shown):
    try:
        answer = json.loads(content)
        outlook, severity, cited = answer["outlook"], answer["severity"], answer["citations"]
    except (ValueError, KeyError, TypeError):
        return None, "not the requested JSON object"
    if outlook not in OUTLOOKS or severity not in (0, 1, 2, 3):
        return None, "outlook or severity out of range"
    if not isinstance(cited, list) or any(type(c) is not int or not 1 <= c <= shown for c in cited):
        return None, "citation to a passage that was not shown"
    if outlook != "same" and not cited:
        return None, "judgment without a citation"
    return {"outlook": outlook, "severity": severity, "citations": cited, "reason": str(answer.get("reason", ""))[:500]}, None


def read(packet_path, output, base, model, *, limit=None):
    """Resumable: one line per (accession, variant); rerunning skips lines already written."""
    done = set()
    if output.exists():
        with output.open(encoding="utf-8") as stream:
            done = {(row["accession"], row["variant"]) for row in map(json.loads, stream)}
    with packet_path.open(encoding="utf-8") as source, output.open("a", encoding="utf-8", newline="\n") as sink:
        for number, row in enumerate(map(json.loads, source)):
            if limit is not None and number >= limit:
                break
            for variant in VARIANTS:
                if (row["accession"], variant) in done or not row[variant]:
                    continue
                user = "\n\n".join(f"[{i}] {text}" for i, text in enumerate(row[variant], 1))
                body = {"model": model, "temperature": 0, "seed": SEED, "max_tokens": 300,
                        "response_format": {"type": "json_object"},
                        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]}
                request = Request(base.rstrip("/") + "/chat/completions", json.dumps(body).encode(),
                                  {"Content-Type": "application/json", "Authorization": "Bearer local"})
                try:
                    with urlopen(request, timeout=600) as response:
                        content = json.loads(response.read())["choices"][0]["message"]["content"]
                    answer, error = validate(content, len(row[variant]))
                except OSError as exc:
                    raise SystemExit(f"Model endpoint failed at {row['accession']}: {exc}") from exc
                sink.write(json.dumps({"accession": row["accession"], "variant": variant, "model": model,
                                       "answer": answer, "error": error, "raw": content}, ensure_ascii=False) + "\n")
                sink.flush()
            print(number + 1, row["ticker"], row["accession"], flush=True)


def features(output, packet_path, readings_path, text_path, *, variant="named"):
    """One row per decision and issuer. No changed passage is a deterministic 'same'; an invalid answer is missing."""
    with readings_path.open(encoding="utf-8") as stream:
        answers = {row["accession"]: row["answer"] for row in map(json.loads, stream) if row["variant"] == variant}
    with packet_path.open(encoding="utf-8") as stream:
        shown = {row["accession"]: len(row[variant]) for row in map(json.loads, stream)}
    with text_path.open(encoding="utf-8", newline="") as source, output.open("w", encoding="utf-8", newline="") as sink:
        writer = csv.writer(sink)
        writer.writerow(["quarter", "cik", "accession", "llm_direction", "llm_signed_severity", "llm_changed_passages"])
        for row in csv.DictReader(source):
            accession = row["accession"]
            if accession not in shown:
                continue
            answer = answers.get(accession) if shown[accession] else {"outlook": "same", "severity": 0}
            if answer is None:
                continue
            sign = OUTLOOKS[answer["outlook"]]
            writer.writerow([row["quarter"], row["cik"], accession, sign, sign * answer["severity"], shown[accession]])
