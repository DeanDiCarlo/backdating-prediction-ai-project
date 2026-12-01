"""Point-in-time historical membership and next-session-close replication."""
from collections import Counter, defaultdict
import csv
from datetime import date, datetime, timedelta
from itertools import pairwise
from math import ceil, isfinite, prod
from statistics import median

from finsight.benchmark import read
from finsight.corpus import UNIVERSE, quarterly_cutoffs
from finsight.portfolio import MOMENTUM_WEIGHT, NEUTRAL, compare, signal_coverage, target_scores, trading_sessions
from scripts.study.retrieval import hash_file, write_json
from src.common.dates import next_execution_open, shift_months
from src.common.schemas import QualFeature, QuantFeature, join_features
from src.genai.sec_ingestion import SEC_TZ
from src.quant.pilot import session_on_or_before

FIRST, LAST = 2016, 2024
REPLICATION_RULE = {
    "first_decision_year": FIRST, "last_decision_year": LAST, "liquidity_sessions": 60, "maximum_names": 50,
    "selection": "ceil_top_quartile", "execution": "next_session_close", "return_field": "provider_daily_total_return",
    "momentum_weight": MOMENTUM_WEIGHT, "missing_filing_score": NEUTRAL, "cost_per_dollar_traded": 0.001,
}


def interval(row, prefix):
    start = date.fromisoformat(row[prefix + "_start"])
    end = date.fromisoformat(row[prefix + "_end"]) if row[prefix + "_end"] else date.max
    if start > end:
        raise ValueError(f"Inverted {prefix} interval for {row['security_id']}")
    return start, end


def import_membership(path):
    memberships, mappings = defaultdict(set), defaultdict(set)
    versions = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            sid = row["security_id"].strip()
            ticker = row["ticker"].strip().upper()
            cik = row["cik"].strip()
            version = row["source_version"].strip()
            if not sid or not ticker or not (cik.isascii() and cik.isdecimal()) or not 1 <= len(cik) <= 10 or not version:
                raise ValueError(f"Invalid historical security mapping: {sid}")
            member = interval(row, "membership")
            mapping = interval(row, "mapping")
            memberships[sid].add(member)
            mappings[sid].add((*mapping, ticker, cik.zfill(10)))
            versions.add(version)
    if len(versions) != 1:
        raise ValueError("Expected one nonempty historical source version")
    for groups in (memberships, mappings):
        for sid, spans in groups.items():
            if any(left[1] >= right[0] for left, right in pairwise(sorted(spans))):
                raise ValueError(f"Overlapping historical intervals for {sid}")
    return memberships, mappings, versions.pop()


def members_as_of(imported, day):
    memberships, mappings, _ = imported
    active, unmapped = {}, []
    for sid, spans in memberships.items():
        if not any(start <= day <= end for start, end in spans):
            continue
        match = next(((ticker, cik) for start, end, ticker, cik in mappings[sid] if start <= day <= end), None)
        if match is None:
            unmapped.append(sid)
        else:
            active[sid] = match
    return active, sorted(unmapped)


def optional_float(value, minimum):
    if not value.strip():
        return None
    number = float(value)
    if not isfinite(number) or number < minimum:
        raise ValueError(f"Invalid normalized daily value {value}")
    return number


def daily(path, *, outcomes=False):
    rows = {}
    terminal = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            sid, day = row["security_id"].strip(), date.fromisoformat(row["date"]).isoformat()
            key = sid, day
            if not sid or key in rows:
                raise ValueError(f"Missing security ID or duplicate historical daily key {key}")
            if outcomes:
                if row["delisted"] not in {"0", "1"}:
                    raise ValueError(f"Expected delisted to be 0 or 1 for {key}")
                if row["delisted"] == "1":
                    terminal.add(key)
                rows[key] = optional_float(row["total_return"], -1)
            else:
                rows[key] = (optional_float(row["total_return"], -1), optional_float(row["dollar_volume"], 0))
    return rows, terminal


def screen(imported, rows, cutoffs):
    from exchange_calendars import get_calendar

    excluded_ciks = set(UNIVERSE.values())
    decisions = []
    nyse = get_calendar("XNYS")
    for quarter, value in cutoffs.items():
        cutoff = datetime.fromisoformat(value)
        day = cutoff.astimezone(SEC_TZ).date()
        end = session_on_or_before(day - timedelta(days=1))
        start = session_on_or_before(shift_months(end, -12))
        sessions = trading_sessions(start.isoformat(), end.isoformat())
        liquidity = sessions[-60:]
        current, unmapped = members_as_of(imported, day)
        candidates, excluded = [], dict.fromkeys(unmapped, "Missing dated mapping")
        for sid, (ticker, cik) in current.items():
            if ticker in UNIVERSE or cik in excluded_ciks:
                excluded[sid] = "Pilot issuer"
                continue
            volumes = [rows.get((sid, date), (None, None))[1] for date in liquidity]
            if len(volumes) != 60 or any(v is None for v in volumes) or not median(volumes):
                excluded[sid] = "Incomplete prior 60-session dollar volume"
                continue
            candidates.append((median(volumes), sid, ticker, cik))
        selected = sorted(candidates, key=lambda item: (-item[0], item[2], item[1]))[:50]
        eligible = []
        for volume, sid, ticker, cik in selected:
            returns = [rows.get((sid, date), (None, None))[0] for date in sessions[1:]]
            if not returns or any(r is None or r == -1 for r in returns):
                excluded[sid] = "Incomplete trailing 12-month returns"
                continue
            eligible.append({"security_id": sid, "ticker": ticker, "cik": cik,
                             "median_dollar_volume": volume, "momentum": prod(1 + r for r in returns) - 1})
        execution = next_execution_open(cutoff).astimezone(SEC_TZ).date().isoformat()
        decisions.append({"quarter": quarter, "cutoff": value, "active_members": len(current) + len(unmapped),
                          "mapped_members": len(current), "excluded": excluded, "liquidity_screened": len(selected),
                          "execution": execution, "execution_at": nyse.session_close(execution).isoformat(),
                          "feature_available_at": nyse.session_close(end.isoformat()).isoformat(), "eligible": eligible})
    return decisions


def write_screen(output, membership, series):
    imported = import_membership(membership)
    rows, _ = daily(series)
    decisions = screen(imported, rows, quarterly_cutoffs(FIRST, LAST))
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise ValueError("Choose a new historical screen output path")
    write_json(output, {"rule": REPLICATION_RULE, "source_version": imported[2], "membership_sha256": hash_file(membership),
                "daily_sha256": hash_file(series), "decisions": decisions})


def signal_inputs(screened):
    return sorted({(row["quarter"], row["cutoff"], item["cik"])
                   for row in screened["decisions"] for item in row["eligible"]})


def match(screened, signals):
    indexed = {(row["ticker"], row["as_of_date"]): row for row in signals}
    keys = {(cik, datetime.fromisoformat(cutoff).astimezone(SEC_TZ).date().isoformat())
            for _, cutoff, cik in signal_inputs(screened)}
    if len(indexed) != len(signals) or set(indexed) != keys:
        raise ValueError("Supply a dated filing score or explicit abstention for every screened issuer")
    decisions = []
    for row in screened["decisions"]:
        cutoff = datetime.fromisoformat(row["cutoff"])
        day = cutoff.astimezone(SEC_TZ).date()
        ranked = sorted(row["eligible"], key=lambda item: (-item["momentum"], item["ticker"], item["security_id"]))
        scores = []
        for i, item in enumerate(ranked):
            quant_score = 1 - i / (len(ranked) - 1) if len(ranked) > 1 else 1
            cik = item["cik"]
            quant = QuantFeature(cik, day, quant_score, datetime.fromisoformat(row["feature_available_at"]), {})
            signal = indexed[(cik, day.isoformat())]
            qual = QualFeature(cik, day, signal["qualitative_score"], tuple(signal["filing_accessions"]),
                               tuple(signal["evidence"]), signal["metadata"])
            joined = join_features(quant, qual, cutoff)
            quality = NEUTRAL if qual.qualitative_score is None else qual.qualitative_score
            scores.append({**joined, **item, "abstentions": qual.metadata.get("abstentions", {}),
                           "hybrid_score": MOMENTUM_WEIGHT * quant_score + (1 - MOMENTUM_WEIGHT) * quality})
        count = ceil(len(scores) / 4)
        # Reuse the ranking and replace ticker keys with the date-resolved stable identifiers.
        keyed = [{**item, "ticker": f"{item['ticker']}:{item['security_id']}"} for item in scores]
        ids = {item["ticker"]: item["security_id"] for item in keyed}
        targets = {name: {ids[key]: weight for key, weight in holdings.items()}
                   for name, holdings in target_scores(keyed, count).items()} if count else {}
        decisions.append({**row, "scores": scores, "universe": [item["security_id"] for item in ranked],
                          "status": "included" if count else "excluded", "targets": targets})
    return decisions


def close_levels(returns, terminal, sessions, selected):
    levels = {}
    for sid in selected:
        value = 1.0
        for session in sessions:
            key = (sid, session)
            change = returns.get(key)
            if change is None:
                continue
            value *= 1 + change
            levels[key] = value
            if key in terminal:
                break
    return levels


def evaluate(output, screened_path, signals_path, series):
    screened, signals = read(screened_path), read(signals_path)
    if screened["rule"] != REPLICATION_RULE or screened["daily_sha256"] != hash_file(series):
        raise ValueError("Historical rule or frozen input digest differs")
    if output.exists():
        raise ValueError("Choose a new historical result directory")
    decisions = match(screened, signals)
    output.mkdir(parents=True)
    write_json(output / "frozen.json", {"screen_sha256": hash_file(screened_path), "signals_sha256": hash_file(signals_path),
                                       "rule": REPLICATION_RULE, "decisions": decisions})
    returns, terminal = daily(series, outcomes=True)
    cutoff = datetime.fromisoformat(quarterly_cutoffs(LAST + 1, LAST + 1)[f"{LAST + 1}Q1"])
    liquidation = next_execution_open(cutoff).astimezone(SEC_TZ).date().isoformat()
    sessions = trading_sessions(decisions[0]["execution"], liquidation)
    selected = {"SPY"} | {sid for row in decisions for weights in row["targets"].values() for sid in weights}
    levels = close_levels(returns, terminal, sessions, selected)
    result = compare(decisions, levels, liquidation, delistings=terminal)
    write_json(output / "results.json", {"rule": REPLICATION_RULE, "source_version": screened["source_version"],
               "first_decision": decisions[0]["cutoff"], "last_decision": decisions[-1]["cutoff"], "liquidation": liquidation,
               "frozen_sha256": hash_file(output / "frozen.json"), "filing_coverage": signal_coverage(decisions),
               "membership_coverage": [{key: row[key] for key in ("quarter", "active_members", "mapped_members",
                                       "liquidity_screened")} | {"price_eligible": len(row["eligible"])} for row in decisions],
               "excluded_periods": [row["quarter"] for row in decisions if row["status"] == "excluded"],
               "security_exclusions": Counter(reason for row in decisions for reason in row["excluded"].values()),
               "delistings_in_selected_universe": sum(sid in selected and sessions[0] <= day <= liquidation
                                                      for sid, day in terminal), "comparison": result})
