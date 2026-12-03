"""Point-in-time fundamentals from SEC XBRL company facts: a value counts only after the filing that reported it."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import json

from finsight.sp500.filings import cached, get
from scripts.study.retrieval import write_json
from src.genai.sec_ingestion import DATA_BASE

# Each item is read from the first tag that has a value; issuers change tags over time.
FLOWS = {
    "revenue": ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
                "RevenueFromContractWithCustomerIncludingAssessedTax", "RevenuesNetOfInterestExpense"],
    "net_income": ["NetIncomeLoss", "ProfitLoss"],
    "operating_income": ["OperatingIncomeLoss"],
    "operating_cash": ["NetCashProvidedByUsedInOperatingActivities",
                       "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"],
    "capex": ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"],
    "shares": ["WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"],
}
STOCKS = {
    "assets": ["Assets"],
    "equity": ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"],
    "liabilities": ["Liabilities"],
}
TAGS = {tag for tags in (FLOWS | STOCKS).values() for tag in tags}
FUND = ["fund_revenue_growth", "fund_asset_growth", "fund_income_change", "fund_net_margin", "fund_operating_margin",
        "fund_return_on_assets", "fund_leverage", "fund_earnings_yield", "fund_cash_flow_yield", "fund_book_to_market",
        "fund_sales_to_price", "fund_age_days"]
YEAR = (350, 380)  # days in an annual period
MINIMUM_SHARES = 1e6  # a smaller count was filed in thousands or millions, so market value is left missing


def trim(raw):
    """Keep annual-report facts for the tags used here."""
    facts = json.loads(raw).get("facts", {}).get("us-gaap", {})
    kept = {}
    for tag in TAGS & set(facts):
        for unit, rows in facts[tag]["units"].items():
            if unit in ("USD", "shares"):
                kept[tag] = [{k: row[k] for k in ("start", "end", "val", "filed") if k in row}
                             for row in rows if row["form"].startswith("10-K")]
    return json.dumps(kept).encode()


def download(root, universe_path, agent):
    universe = json.loads(universe_path.read_text(encoding="utf-8"))
    ciks = sorted({row["cik"] for d in universe["decisions"] for row in d["members"]})
    failures = {}

    def one(cik):
        try:
            cached(root / "facts" / f"{cik}.json.gz",
                   lambda: trim(get(f"{DATA_BASE}/api/xbrl/companyfacts/CIK{cik}.json", agent, delay=0.15)))
        except Exception as exc:  # recorded per issuer; the batch continues
            failures[cik] = f"{type(exc).__name__}: {exc}"[:200]

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, ciks))
    write_json(root / "facts.json", {"issuers": len(ciks), "failures": failures})


def days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def latest(facts, tags, before, *, flow, end=None, largest=False):
    """Newest annual value filed strictly before `before`, or the value for the period ending about `end`."""
    rows = [(row["end"], row["filed"], row["val"] if largest else -rank, row) for rank, tag in enumerate(tags) for row in facts.get(tag, [])
            if row["filed"] < before
            and (not flow or ("start" in row and YEAR[0] <= days(row["start"], row["end"]) <= YEAR[1]))
            and (end is None or abs(days(row["end"], end)) <= 15)]
    # Newest period first; then a restatement known by then replaces the original; then the preferred tag, or for
    # revenue the largest value, because some issuers also file a partial revenue line under a preferred tag.
    return max(rows, key=lambda row: row[:3])[3] if rows else None


def snapshot(facts, before):
    """Items from the newest fiscal year reported before `before`, with the year before it for growth."""
    found = {name: latest(facts, tags, before, flow=name in FLOWS, largest=name == "revenue") for name, tags in (FLOWS | STOCKS).items()}
    anchor = found["assets"] or found["net_income"]
    if anchor is None:
        return None
    end = anchor["end"]
    prior = date.fromisoformat(end).replace(year=int(end[:4]) - 1, day=min(int(end[8:]), 28)).isoformat()
    values = {"end": end, "filed": max(row["filed"] for row in found.values() if row and row["end"] == end)}
    for name, tags in (FLOWS | STOCKS).items():
        row = found[name]
        values[name] = row["val"] if row and abs(days(row["end"], end)) <= 15 else None  # all items from one fiscal year
        before_that = latest(facts, tags, before, flow=name in FLOWS, end=prior, largest=name == "revenue")
        values[f"{name}_prior"] = before_that["val"] if before_that else None
    return values


def ratio(top, bottom):
    return top / bottom if top is not None and bottom and bottom > 0 else None


def build(output, root, panel_path, prices_path, splits_path):
    import pandas as pd

    panel = pd.read_csv(panel_path, dtype={"cik": str}, usecols=["quarter", "date", "ticker", "cik"])
    prices = pd.read_csv(prices_path, usecols=["ticker", "date", "close"])
    close = prices.pivot(index="date", columns="ticker", values="close")
    splits = pd.read_csv(splits_path)
    rows = []
    for cik, group in panel.groupby("cik"):
        source = root / "facts" / f"{cik}.json.gz"
        facts = json.loads(cached(source, lambda: b"{}")) if source.exists() else {}
        for row in group.itertuples():
            values = snapshot(facts, row.date)
            record = {"quarter": row.quarter, "cik": cik}
            if values:
                # Yahoo closes are in today's share units, so the reported share count is restated for every later split.
                later = splits[(splits.ticker == row.ticker) & (splits.date > values["end"])].ratio.prod()
                price = close[row.ticker][:row.date].iloc[:-1].dropna()
                shares = values["shares"]
                value = shares * later * price.iloc[-1] if shares and shares >= MINIMUM_SHARES and len(price) else None
                income, assets = values["net_income"], values["assets"]
                free = values["operating_cash"] - (values["capex"] or 0) if values["operating_cash"] is not None else None
                change = lambda name: ratio(values[name] - values[f"{name}_prior"], values[f"{name}_prior"]) \
                    if None not in (values[name], values[f"{name}_prior"]) else None
                record |= {
                    "fund_period_end": values["end"], "fund_filed": values["filed"],
                    "fund_revenue_growth": change("revenue"), "fund_asset_growth": change("assets"),
                    "fund_income_change": ratio(income - values["net_income_prior"], assets)
                    if None not in (income, values["net_income_prior"]) else None,
                    "fund_net_margin": ratio(income, values["revenue"]),
                    "fund_operating_margin": ratio(values["operating_income"], values["revenue"]),
                    "fund_return_on_assets": ratio(income, assets),
                    "fund_leverage": ratio(values["liabilities"] if values["liabilities"] is not None else
                                           (assets - values["equity"] if None not in (assets, values["equity"]) else None), assets),
                    "fund_earnings_yield": ratio(income, value), "fund_cash_flow_yield": ratio(free, value),
                    "fund_book_to_market": ratio(values["equity"], value), "fund_sales_to_price": ratio(values["revenue"], value),
                    "fund_age_days": days(values["filed"], row.date)}
            rows.append(record)
    pd.DataFrame(rows).to_csv(output, index=False, float_format="%.6g")
