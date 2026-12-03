"""Download each member's 10-K filings and keep Risk Factors and MD&A text."""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from finsight.corpus import parse_table
from scripts.study.retrieval import write_json
from src.genai.filing_parser import readable_text
from src.genai.sec_ingestion import DATA_BASE

START, END = "2014-01-01", "2024-12-31"
MINIMUM_WORDS = 500
GAP = r"[\s.:\u2013\u2014-]*"
SECTIONS = {
    "risk_factors": (rf"(?im)^\s*item\s*1a{GAP}risk\s+factors", r"(?im)^\s*item\s*(?:1b|1c|2|3)\b"),
    "management_discussion": (rf"(?im)^\s*item\s*7{GAP}management.{{0,3}}s?\s+discussion", r"(?im)^\s*item\s*(?:7a|8)\b"),
}
_lock, _last = threading.Lock(), [0.0]


def get(url, agent, *, delay):
    """Fetch with a per-process request spacing and retries on transient errors."""
    for attempt in range(5):
        with _lock:
            wait = _last[0] + delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.monotonic()
        try:
            request = Request(url, headers={"User-Agent": agent, "Accept-Encoding": "gzip"})
            with urlopen(request, timeout=60) as response:
                data = response.read()
                return gzip.decompress(data) if response.headers.get("Content-Encoding") == "gzip" else data
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 4:
                raise
        except (URLError, TimeoutError, ConnectionError):
            if attempt == 4:
                raise
        time.sleep(2 ** attempt)


def cached(path, load):
    if path.exists():
        return gzip.decompress(path.read_bytes())
    data = load()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_bytes(gzip.compress(data, 6))
    temp.replace(path)
    return data


def extract(raw):
    """Longest span between a section heading and the next item heading; skips table-of-contents hits."""
    text = readable_text(raw).replace("\xa0", " ")
    found = {}
    for name, (start, end) in SECTIONS.items():
        ends = [m.start() for m in re.finditer(end, text)]
        best = ""
        for match in re.finditer(start, text):
            stop = next((at for at in ends if at > match.end()), len(text))
            if stop - match.end() > len(best):
                best = text[match.end():stop]
        found[name] = best.strip()
    return found


def listing(root, agent, ticker, cik):
    def load(name):
        return json.loads(cached(root / "submissions" / f"{name}.gz",
                                 lambda: get(f"{DATA_BASE}/submissions/{name}", agent, delay=0.15)))

    tables = [(filings := load(f"CIK{cik}.json")["filings"])["recent"]]
    tables += [load(a["name"]) for a in filings.get("files", []) if a["filingFrom"] <= END and a["filingTo"] >= START]
    rows, rejected = {}, []
    for table in tables:
        for row in parse_table(ticker, cik, table, rejected, start=START, end=END):
            if row["form"] == "10-K":
                rows.setdefault(row["accession_number"], row)
    return list(rows.values())


def process(task):
    root, agent, record, delay = task
    accession = record["accession_number"]
    target = Path(root) / "sections" / f"{accession}.json"
    if target.exists():
        return json.loads(target.read_text(encoding="utf-8"))["record"]
    try:
        raw = cached(Path(root) / "documents" / f"{accession}.html.gz",
                     lambda: get(record["source_url"], agent, delay=delay))
        sections = extract(raw)
    except Exception as exc:  # recorded per filing; the batch continues
        return {**record, "status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:200]}
    words = {name: len(body.split()) for name, body in sections.items()}
    record = {**record, "words": words,
              "status": "usable" if max(words.values()) >= MINIMUM_WORDS else "no_sections"}
    target.parent.mkdir(parents=True, exist_ok=True)
    write_json(target, {"record": record, "sections": sections})
    return record


def acquire(root, universe_path, agent, *, workers=6):
    if "@" not in agent:
        raise ValueError("SEC_USER_AGENT must include a contact email")
    universe = json.loads(universe_path.read_text(encoding="utf-8"))
    issuers = sorted({(row["cik"], row["ticker"]) for d in universe["decisions"] for row in d["members"]})
    records, failures = [], []

    def one(issuer):
        cik, ticker = issuer
        try:
            return listing(root, agent, ticker, cik)
        except Exception as exc:
            failures.append({"cik": cik, "ticker": ticker, "reason": f"{type(exc).__name__}: {exc}"[:200]})
            return []

    with ThreadPoolExecutor(4) as pool:
        for rows in pool.map(one, issuers):
            records.extend(rows)
    print(f"{len(issuers)} issuers, {len(records)} 10-K filings, {len(failures)} submissions failures", flush=True)
    done = []
    with ProcessPoolExecutor(workers) as pool:
        tasks = [(str(root), agent, record, workers * 0.15) for record in records]
        for count, record in enumerate(pool.map(process, tasks, chunksize=4), 1):
            done.append(record)
            if count % 250 == 0:
                print(count, flush=True)
    write_json(root / "filings.json", {"window": [START, END], "issuers": len(issuers), "filings": done,
                                        "submissions_failures": failures})
