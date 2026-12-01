"""Resolve dated S&P 500 membership to current tickers and SEC CIKs."""
from bisect import bisect_left
import csv
import json

from finsight.corpus import quarterly_cutoffs
from scripts.study.retrieval import hash_file, write_json

FIRST, LAST = 2016, 2024
COMPONENTS_URL = ("https://raw.githubusercontent.com/fja05680/sp500/master/"
                  "S%26P%20500%20Historical%20Components%20%26%20Changes%20(Updated).csv")
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
# Hand-entered ticker changes of continuing issuers. Applied only when the new ticker is in the SEC file.
RENAMES = {
    "FB": "META", "ANTM": "ELV", "BLL": "BALL", "ABC": "COR", "HRS": "LHX", "JEC": "J", "UTX": "RTX",
    "FBHS": "FBIN", "PKI": "RVTY", "RE": "EG", "WLTW": "WTW", "TMK": "GL", "CTL": "LUMN", "HCP": "DOC",
    "PEAK": "DOC", "COG": "CTRA", "SYMC": "GEN", "NLOK": "GEN", "KORS": "CPRI", "FLT": "CPAY", "CDAY": "DAY",
    "MYL": "VTRS", "HFC": "DINO", "GPS": "GAP", "BHGE": "BKR", "ADS": "BFH", "ARNC": "HWM", "WYND": "TNL",
}


def components(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = sorted((row["date"], sorted(row["tickers"].split(","))) for row in csv.DictReader(stream))
    return [day for day, _ in rows], [tickers for _, tickers in rows]


def members(listing, day):
    days, tickers = listing
    index = bisect_left(days, day) - 1  # strictly before the decision day
    if index < 0:
        raise ValueError(f"No membership list before {day}")
    return days[index], tickers[index]


def build(output, components_path, tickers_path, *, first=FIRST, last=LAST):
    listing = components(components_path)
    sec = {row["ticker"]: str(row["cik_str"]).zfill(10)
           for row in json.loads(tickers_path.read_text(encoding="utf-8")).values()}
    decisions = []
    for quarter, cutoff in quarterly_cutoffs(first, last).items():
        # The list in force on the last calendar day before the decision.
        listed, tickers = members(listing, cutoff[:10])
        rows, unmapped, seen = [], [], set()
        for listed_ticker in tickers:
            symbol = listed_ticker.replace(".", "-")
            current = symbol if symbol in sec else RENAMES.get(symbol)
            if current not in sec:
                unmapped.append(listed_ticker)
            elif sec[current] not in seen:  # one row per issuer when share classes are both listed
                seen.add(sec[current])
                rows.append({"listed_ticker": listed_ticker, "ticker": current, "cik": sec[current]})
        decisions.append({"quarter": quarter, "cutoff": cutoff, "list_date": listed, "listed": len(tickers),
                          "members": rows, "unmapped": unmapped})
    write_json(output, {"components_sha256": hash_file(components_path), "tickers_sha256": hash_file(tickers_path),
                        "components_url": COMPONENTS_URL, "tickers_url": TICKERS_URL, "renames": RENAMES,
                        "decisions": decisions})
