"""Second filing reading: per-passage risk labels and scored MD&A dimensions instead of one risk verdict.

The first prompt (`llm.py`) returned 'worse, severity 2' for 82% of filings. This one asks questions whose answers
differ between companies: which changed risk passages report something that already happened, and how management
describes revenue, profitability, liquidity and outlook. Stages mirror `llm.py`.
"""
import csv
import json
from random import Random
import re
from urllib.request import Request, urlopen

from finsight.sp500.llm import ISSUERS, SEED, aliases, changed, mask, paragraphs
from scripts.study.retrieval import hash_file, write_json

MDA_PASSAGES = 6
MDA_WORDS = 180
VARIANTS = ("masked", "named")
KINDS = ("adverse_event", "favorable_event", "hypothetical", "boilerplate")
DIMENSIONS = ("revenue", "profitability", "liquidity", "outlook")
SCORES = (-2, -1, 0, 1, 2)
RESULT = re.compile(r"\b(revenues?|net sales|sales|income|earnings|margins?|cash flows?|demand|orders|backlog)\b", re.I)
CHANGE = re.compile(r"\b(increased?|decreased?|declined?|grew|growth|higher|lower|improved?|compared (?:to|with)|expect)", re.I)
DISCLAIMER = re.compile(r"forward-looking statements|safe harbor|critical accounting", re.I)
SYSTEM = (
    "You are an equity analyst reading a company's newest annual report. Use only the passages shown. "
    "Do not use any knowledge of the company, or of what happened to it or the market afterwards.\n"
    "Part 1. Passages R1, R2, ... are Risk Factors paragraphs that are new or rewritten since last year's report. "
    "Label each one: 'adverse_event' if it reports something bad that has already happened or is under way at this "
    "company (a lawsuit filed, an investigation, a lost customer, a closed plant, an impairment, a breach, new debt "
    "taken on under pressure); 'favorable_event' if it reports something good that already happened; 'hypothetical' "
    "if it only describes something that could happen; 'boilerplate' if it is generic wording that could appear in "
    "any company's report. Most passages are hypothetical or boilerplate; use the event labels only when the passage "
    "states that the thing has occurred.\n"
    "Part 2. Passages M1, M2, ... are from Management's Discussion and Analysis. Score how the year went compared "
    "with the prior year, as described: revenue, profitability, liquidity (cash, debt, financing) and outlook "
    "(management's stated expectations). Use -2 for a large decline, -1 a decline, 0 roughly flat or mixed, "
    "1 an improvement, 2 a large improvement; reserve -2 and 2 for changes of about 10% or more or explicitly strong "
    "language. Use null when the passages do not discuss that dimension. Cite the M passage numbers that support "
    "each score.\n"
    'Answer with one JSON object: {"risk": [{"id": 1, "kind": "..."}, ...one entry per R passage], '
    '"revenue": {"score": -2..2 or null, "cite": [M numbers]}, "profitability": {...}, "liquidity": {...}, '
    '"outlook": {...}, "reason": "one sentence"}.'
)
SCORE = {"type": "object", "properties": {"score": {"enum": [*SCORES, None]}, "cite": {"type": "array", "items": {"type": "integer"}}},
         "required": ["score", "cite"]}
SCHEMA = {"type": "object", "required": ["risk", *DIMENSIONS, "reason"],
          "properties": {"risk": {"type": "array", "items": {"type": "object", "required": ["id", "kind"], "properties": {
              "id": {"type": "integer"}, "kind": {"enum": list(KINDS)}}}},
              **{name: SCORE for name in DIMENSIONS}, "reason": {"type": "string"}}}


def discussion(body):
    """The first MD&A paragraphs that pair a results term with a change term, in document order."""
    chosen = [p for p in paragraphs(body) if RESULT.search(p) and CHANGE.search(p) and not DISCLAIMER.search(p)]
    return [" ".join(p.split()[:MDA_WORDS]) for p in chosen[:MDA_PASSAGES]]


def packet(output, root, text_path, tickers_path, *, rest=False):
    """The first packet's 100 issuers, or with `rest` every other issuer (the held-out sample)."""
    titles = {str(row["cik_str"]).zfill(10): row for row in json.loads(tickers_path.read_text(encoding="utf-8")).values()}
    with text_path.open(encoding="utf-8", newline="") as stream:
        pairs = sorted({(row["cik"], row["accession"], row["prior_accession"])
                        for row in csv.DictReader(stream) if row["prior_accession"]})
    chosen = set(Random(SEED).sample(sorted({cik for cik, _, _ in pairs}), ISSUERS))  # the issuers of the first packet
    count = 0
    with output.open("w", encoding="utf-8", newline="\n") as stream:
        for cik, accession, prior in pairs:
            if (cik in chosen) == rest:
                continue
            now, before = (json.loads((root / "sections" / f"{a}.json").read_text(encoding="utf-8"))["sections"]
                           for a in (accession, prior))
            named = {"risk": [text for _, text in changed(now["risk_factors"], before["risk_factors"])],
                     "mda": discussion(now.get("management_discussion", ""))}
            names = aliases(titles[cik]["title"], titles[cik]["ticker"])
            stream.write(json.dumps({"cik": cik, "ticker": titles[cik]["ticker"], "accession": accession, "prior_accession": prior,
                                     "named": named, "masked": {k: [mask(t, names) for t in v] for k, v in named.items()}},
                                    ensure_ascii=False) + "\n")
            count += 1
    write_json(output.with_suffix(".json"), {"sha256": hash_file(output), "pairs": count, "sample": "rest" if rest else "first", "first_issuers": ISSUERS, "seed": SEED,
               "mda_passages": MDA_PASSAGES, "mda_words": MDA_WORDS, "system": SYSTEM})


def validate(content, risks, mdas):
    """Each part stands alone: a bad risk list or an unsupported score is dropped and named, the rest is kept."""
    try:
        answer = json.loads(content)
        labels = {entry["id"]: entry["kind"] for entry in answer["risk"]}
        scores = {name: (answer[name]["score"], answer[name]["cite"]) for name in DIMENSIONS}
    except (ValueError, KeyError, TypeError):
        return None, "not the requested JSON object"
    dropped, kept = [], {}
    risk = [labels[i] for i in range(1, risks + 1)] if sorted(labels) == list(range(1, risks + 1)) else None
    if risk is None or len(labels) != len(answer["risk"]) or any(kind not in KINDS for kind in risk):
        risk = None
        dropped.append("risk: labels do not match the passages shown")
    for name, (score, cited) in scores.items():
        kept[name] = {"score": None, "cite": []}
        if score is None:
            continue
        if type(score) is not int or score not in SCORES:
            dropped.append(f"{name}: score out of range")
        elif not isinstance(cited, list) or any(type(c) is not int or not 1 <= c <= mdas for c in cited):
            dropped.append(f"{name}: citation to a passage that was not shown")
        elif not cited:
            dropped.append(f"{name}: score without a citation")
        else:
            kept[name] = {"score": score, "cite": cited}
    if risk is None and all(v["score"] is None for v in kept.values()):
        return None, "; ".join(dropped) or "nothing scored"
    return {"risk": risk, **kept, "dropped": dropped, "reason": str(answer.get("reason", ""))[:500]}, None


def schema(risks):
    return {**SCHEMA, "properties": {**SCHEMA["properties"], "risk": {**SCHEMA["properties"]["risk"], "minItems": risks, "maxItems": risks}}}


def prompt(shown):
    counts = (f"There are {len(shown['risk'])} R passages and {len(shown['mda'])} M passages. Give exactly {len(shown['risk'])} risk "
              f"entries. Cite only M1 to M{len(shown['mda'])}." if shown["mda"] else
              f"There are {len(shown['risk'])} R passages and no M passages; every score is null.")
    return "\n\n".join([counts] + [f"[R{i}] {t}" for i, t in enumerate(shown["risk"], 1)] + [f"[M{i}] {t}" for i, t in enumerate(shown["mda"], 1)])


def read(packet_path, output, base, model, *, limit=None, variants=VARIANTS):
    """Resumable: one line per (accession, variant); rerunning skips lines already written."""
    done = set()
    if output.exists():
        with output.open(encoding="utf-8") as stream:
            done = {(row["accession"], row["variant"]) for row in map(json.loads, stream)}
    with packet_path.open(encoding="utf-8") as source, output.open("a", encoding="utf-8", newline="\n") as sink:
        for number, row in enumerate(map(json.loads, source)):
            if limit is not None and number >= limit:
                break
            for variant in variants:
                shown = row[variant]
                if (row["accession"], variant) in done or not (shown["risk"] or shown["mda"]):
                    continue
                body = {"model": model, "temperature": 0, "seed": SEED, "max_tokens": 500,
                        "response_format": {"type": "json_schema", "json_schema": {"name": "reading", "schema": schema(len(shown["risk"]))}},
                        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt(shown)}]}
                request = Request(base.rstrip("/") + "/chat/completions", json.dumps(body).encode(),
                                  {"Content-Type": "application/json", "Authorization": "Bearer local"})
                try:
                    with urlopen(request, timeout=600) as response:
                        content = json.loads(response.read())["choices"][0]["message"]["content"]
                except OSError as exc:
                    raise SystemExit(f"Model endpoint failed at {row['accession']}: {exc}") from exc
                answer, error = validate(content, len(shown["risk"]), len(shown["mda"]))
                sink.write(json.dumps({"accession": row["accession"], "variant": variant, "model": model,
                                       "answer": answer, "error": error, "raw": content}, ensure_ascii=False) + "\n")
                sink.flush()
            print(number + 1, row["ticker"], row["accession"], flush=True)


def features(output, readings_path, text_path, *, variant="masked", only=None):
    """One row per decision and issuer; an invalid answer is missing, an undiscussed dimension is blank."""
    with readings_path.open(encoding="utf-8") as stream:
        answers = {row["accession"]: row["answer"] for row in map(json.loads, stream) if row["variant"] == variant and row["answer"]}
    columns = ["llm_adverse_events", "llm_favorable_events", "llm_hypothetical", "llm_boilerplate",
               *(f"llm_{name}" for name in DIMENSIONS), "llm_mda_mean"]
    with text_path.open(encoding="utf-8", newline="") as source, output.open("w", encoding="utf-8", newline="") as sink:
        writer = csv.writer(sink)
        keep = [i for i, c in enumerate(columns) if only is None or c in only]
        writer.writerow(["quarter", "cik", "accession", *(columns[i] for i in keep)])
        for row in csv.DictReader(source):
            answer = answers.get(row["accession"])
            if answer is None:
                continue
            scores = [answer[name]["score"] for name in DIMENSIONS]
            known = [s for s in scores if s is not None]
            values = [*(answer["risk"].count(kind) if answer["risk"] is not None else "" for kind in KINDS),
                      *("" if s is None else s for s in scores), round(sum(known) / len(known), 4) if known else ""]
            writer.writerow([row["quarter"], row["cik"], row["accession"], *(values[i] for i in keep)])
