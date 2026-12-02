"""Stages of the S&P 500 three-model study. Run as `python -m finsight.sp500 <stage>`."""
import argparse
import os
from pathlib import Path
from urllib.request import Request, urlopen

RAW = Path("data/raw/sp500")
OUT = Path("outputs/sp500")


def fetch(url, path):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urlopen(Request(url, headers={"User-Agent": os.environ["SEC_USER_AGENT"]}), timeout=60) as response:
            path.write_bytes(response.read())
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["universe", "prices", "filings", "features", "text", "fundamentals", "model", "portfolio", "review-sample", "review-compare",
                                          "llm-packet", "llm-read", "llm-features",
                                          "llm2-packet", "llm2-read", "llm2-features"])
    parser.add_argument("--endpoint", default="http://localhost:11434/v1", help="OpenAI-compatible base URL")
    parser.add_argument("--model", default="qwen2.5:7b-instruct")
    parser.add_argument("--variant", choices=["named", "masked"], default="named")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--sample", choices=["first", "rest"], default="first",
                        help="llm2 only: the first 100 issuers, or the held-out rest scored on llm_mda_mean alone")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if args.stage == "universe":
        from finsight.sp500 import universe
        universe.build(RAW / "universe.json", fetch(universe.COMPONENTS_URL, RAW / "components.csv"),
                       fetch(universe.TICKERS_URL, RAW / "tickers.json"))
    elif args.stage == "prices":
        from finsight.sp500 import prices
        prices.download(RAW / "prices.csv", RAW / "universe.json")
    elif args.stage == "filings":
        from finsight.sp500 import filings
        filings.acquire(RAW, RAW / "universe.json", os.environ["SEC_USER_AGENT"], workers=args.workers)
    elif args.stage == "features":
        from finsight.sp500 import features
        features.build(OUT / "panel.csv", RAW / "universe.json", RAW / "prices.csv")
    elif args.stage == "text":
        from finsight.sp500 import text
        text.build(OUT / "text.csv", RAW, RAW / "universe.json", fetch(text.LEXICON_URL, RAW / "lm.csv"))
    elif args.stage == "model":
        from finsight.sp500 import model
        model.run(OUT / "results.json", OUT / "panel.csv", OUT / "text.csv")
        if (OUT / "fundamentals.csv").exists():
            model.run(OUT / "results-fund.json", OUT / "panel.csv", OUT / "text.csv", fundamentals_path=OUT / "fundamentals.csv")
        if (OUT / f"llm-{args.variant}.csv").exists():
            model.run(OUT / f"results-llm-{args.variant}.json", OUT / "panel.csv", OUT / "text.csv",
                      OUT / f"llm-{args.variant}.csv")
        for stem in ("llm2", "llm2-rest"):
            if (OUT / f"{stem}-{args.variant}.csv").exists():
                model.run(OUT / f"results-{stem}-{args.variant}.json", OUT / "panel.csv", OUT / "text.csv",
                          OUT / f"{stem}-{args.variant}.csv")
    elif args.stage == "fundamentals":
        from finsight.sp500 import fundamentals, prices
        fundamentals.download(RAW, RAW / "universe.json", os.environ["SEC_USER_AGENT"])
        if not (RAW / "splits.csv").exists():
            prices.splits(RAW / "splits.csv", RAW / "universe.json")
        fundamentals.build(OUT / "fundamentals.csv", RAW, OUT / "panel.csv", RAW / "prices.csv", RAW / "splits.csv")
    elif args.stage == "portfolio":
        from finsight.sp500 import portfolio
        rates = RAW / "dtb3.csv"
        if not rates.exists():
            rates.write_bytes(urlopen(portfolio.RISK_FREE_URL, timeout=60).read())
        for scores in sorted(OUT.glob("scores*.csv")):
            portfolio.run(OUT / scores.name.replace("scores", "portfolio").replace(".csv", ".json"), scores,
                          RAW / "prices.csv", rates)
    elif args.stage.startswith("review"):
        from finsight.sp500 import review
        folder = Path("docs/evidence/review")
        if args.stage == "review-sample":
            review.sample(folder, OUT / "llm2-rest-packet.jsonl", OUT / "llm2-rest-readings.jsonl")
        else:
            print(review.compare(folder))
    elif args.stage.startswith("llm2"):
        from finsight.sp500 import llm2
        rest = args.sample == "rest"
        stem = OUT / ("llm2-rest" if rest else "llm2")
        packet, readings = stem.with_name(stem.name + "-packet.jsonl"), stem.with_name(stem.name + "-readings.jsonl")
        if args.stage == "llm2-packet":
            llm2.packet(packet, RAW, OUT / "text.csv", RAW / "tickers.json", rest=rest)
        elif args.stage == "llm2-read":
            llm2.read(packet, readings, args.endpoint, args.model, limit=args.limit, variants=(args.variant,))
        else:
            llm2.features(stem.with_name(f"{stem.name}-{args.variant}.csv"), readings, OUT / "text.csv", variant=args.variant,
                          only={"llm_mda_mean"} if rest else None)
    else:
        from finsight.sp500 import llm
        if args.stage == "llm-packet":
            llm.packet(OUT / "llm-packet.jsonl", RAW, OUT / "text.csv", RAW / "tickers.json")
        elif args.stage == "llm-read":
            llm.read(OUT / "llm-packet.jsonl", OUT / "llm-readings.jsonl", args.endpoint, args.model, limit=args.limit)
        else:
            llm.features(OUT / f"llm-{args.variant}.csv", OUT / "llm-packet.jsonl", OUT / "llm-readings.jsonl",
                         OUT / "text.csv", variant=args.variant)


if __name__ == "__main__":
    main()
